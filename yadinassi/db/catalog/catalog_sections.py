"""Bounded catalog tabular-section buffers; native parity is not yet measured.

Row UUIDs are internal backend identities, never BSL references or line numbers.
Only the owning CatalogObject.Write persists these detached buffers.
"""
from decimal import Decimal
from uuid import UUID, uuid4

from .catalog_backend import BackendError, TabularRow, TabularSectionRows, _TabularSectionChanges
from .catalog_types import BSLCatalogReference
from yadinassi.db.tabular_row_positions import pop_row
from yadinassi.temporal.dates import BSLDate
from yadinassi.types.values import BSLObject, HostFunction

_MAX_ROWS = 1000
_MAX_BUFFER_BYTES = 4 * 1024 * 1024


def _index(value, count):
    if type(value) is not Decimal or not value.is_finite():
        raise TypeError('tabular section index requires a finite Number')
    if value < 0 or value >= count:
        raise IndexError('tabular section index out of bounds')
    result = int(value)
    if value != result:
        raise ValueError('fractional tabular section index is unsupported')
    return result


def _direct_index(value, count):
    if type(value) is not int:
        return _index(value, count)
    if 0 <= value < count:
        return value
    raise IndexError('tabular section index out of bounds')


def _units(value):
    if type(value) is str:
        if len(value) > 65536: raise ValueError('tabular field text limit')
        return len(value.encode('utf-8'))
    if type(value) is Decimal:
        # Bound the coefficient before as_tuple materializes it. Do not format
        # fixed-point text here: an unbounded exponent could expand enormously.
        if value.__sizeof__() > 2048: raise ValueError('tabular field number limit')
        parts = value.as_tuple()
        return len(parts.digits) + len(str(parts.exponent)) + 3
    if type(value) is bool: return 1
    if type(value) is BSLDate: return 14
    if type(value) is BSLCatalogReference: return 36
    from yadinassi.db.metadata.enum_types import BSLEnumReference
    # Size accounting only, after the owning manager validated its field grant.
    if type(value) is BSLEnumReference: return 36
    raise TypeError('unsupported tabular field value')


def _changed_sections(sections):
    return _TabularSectionChanges(tuple(section._stored_rows() for section in sections if section._dirty))


class BSLCatalogSectionRow(BSLObject):
    def __init__(self, section, identity, values, position):
        self._section = section
        self._position = position
        self._identity = identity
        self._values = dict(values)
        self._attached = True
        self._bytes = 52 + sum(_units(value) for value in self._values.values())

    def _require(self, mutate=False):
        if not self._attached: raise ValueError('detached tabular row is unavailable')
        if mutate: self._section._mutable()

    def get_member(self, name):
        self._require()
        if type(name) is not str: raise TypeError('tabular field name requires String')
        key = name.casefold()
        if key in ('linenumber', 'номерстроки'):
            return Decimal(self._position + 1)
        if key not in self._values: return super().get_member(name)
        return self._values[key]

    def set_member(self, name, value):
        self._require(True)
        if type(name) is not str: raise TypeError('tabular field name requires String')
        key = name.casefold()
        field = self._section._fields.get(key)
        if field is None: raise ValueError('tabular field not found')
        value = self._section._owner._manager._assigned(field, value)
        delta = _units(value) - _units(self._values[key])
        if self._section._owner._section_buffer_bytes() + delta > _MAX_BUFFER_BYTES:
            raise ValueError('tabular section buffer limit')
        self._values[key] = value
        self._bytes += delta
        self._section._bytes += delta
        self._section._dirty = True

    __getitem__ = get_member
    __setitem__ = set_member

    def get_index(self, name): return self.get_member(name)
    def set_index(self, name, value): self.set_member(name, value)
    def __str__(self): raise ValueError('tabular row presentation is unsupported')


class BSLCatalogSection(BSLObject):
    _row_class = BSLCatalogSectionRow
    def __init__(self, owner, schema, rows=()):
        self._owner, self._schema = owner, schema
        self._fields = {f.name.casefold(): f for f in schema.fields}
        if len(self._fields) != len(schema.fields) or {'linenumber', 'номерстроки'} & self._fields.keys():
            raise BackendError('unsupported')
        self._rows = []; self._version = 0; self._dirty = False; self._bytes = 0
        if type(rows) is not tuple or len(rows) > _MAX_ROWS: raise BackendError('integrity')
        seen = set()
        for row in rows:
            if (type(row) is not TabularRow or type(row.identity) is not UUID or not row.identity.int
                    or row.identity in seen or type(row.values) is not tuple or len(row.values) != len(schema.fields)):
                raise BackendError('integrity')
            seen.add(row.identity)
            values = {f.name.casefold(): owner._manager._logical(f, v) for f, v in zip(schema.fields, row.values)}
            loaded = self._row_class(self, row.identity, values, len(self._rows))
            self._rows.append(loaded); self._bytes += loaded._bytes
            if self._bytes > _MAX_BUFFER_BYTES: raise BackendError('unsupported')

    def _mutable(self):
        if self._owner._uncertain_write or self._owner._pending_write is not None:
            raise BackendError('uncertain_commit')
        if not self._owner._manager._backend.capabilities().catalog_tabular_sections:
            raise BackendError('unsupported')

    def count(self): return Decimal(len(self._rows))
    def get(self, index): return self._rows[_index(index, len(self._rows))]
    def get_index(self, index): return self.get(index)
    def set_index(self, index, value):
        self._mutable()
        raise ValueError('tabular row replacement is unsupported')

    def add(self):
        self._mutable()
        if self._owner._section_row_count() >= _MAX_ROWS:
            raise ValueError('tabular section row limit')
        values = {f.name.casefold(): self._owner._manager._field_default(f) for f in self._schema.fields}
        row = self._row_class(self, uuid4(), values, len(self._rows))
        if self._owner._section_buffer_bytes() + row._bytes > _MAX_BUFFER_BYTES:
            raise ValueError('tabular section buffer limit')
        self._rows.append(row); self._bytes += row._bytes
        self._version += 1; self._dirty = True
        return row

    def clear(self):
        self._mutable()
        for row in self._rows: row._attached = False
        self._rows.clear(); self._bytes = 0
        self._version += 1; self._dirty = True

    def delete(self, value):
        self._delete(value, _index)

    def _delete(self, value, offset):
        self._mutable()
        if type(value) is self._row_class:
            if value._section is not self or not value._attached:
                raise ValueError('tabular row belongs to another section or is detached')
            index = value._position
        else:
            index = offset(value, len(self._rows))
        row = pop_row(self._rows, index)
        row._attached = False; self._bytes -= row._bytes
        self._version += 1; self._dirty = True

    def _require_direct_owner(self, *, package_add=False):
        from yadinassi.db.catalog.catalogs import BSLCatalogManager, BSLCatalogObject
        from yadinassi.db.document.document_lines import BSLDocumentLines
        from yadinassi.db.document.documents import BSLDocumentManager, BSLDocumentObject
        from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
        from yadinassi.execution.direct.python_direct_transactions import require_manager_family

        owner = self._owner
        if type(self) is BSLCatalogSection and type(owner) is BSLCatalogObject:
            manager_type = BSLCatalogManager
        elif type(self) is BSLDocumentLines and type(owner) is BSLDocumentObject:
            manager_type = BSLDocumentManager
        else:
            raise BoundaryViolation('unregistered or foreign database receiver')
        manager = owner._manager
        if (type(manager) is not manager_type
                or owner._sections.get(self._schema.name.casefold()) is not self):
            raise BoundaryViolation('unregistered or foreign database receiver')
        if manager_type is BSLCatalogManager:
            require_manager_family(manager._catalogs, package_manager=manager if package_add else None)
        else:
            if owner._posting_active is not None:
                from yadinassi.execution.direct.posting_activation import ACTIVE_POSTING
                posting = ACTIVE_POSTING.get()
                if posting is None or posting.document is not owner:
                    raise BoundaryViolation('unbound posting receiver')
                posting._receiver(self)
                return posting
            require_manager_family(manager._catalogs, documents=manager._documents)

    def _bsl_value_add(self):
        posting = self._require_direct_owner(package_add=True)
        row = self.add()
        return row if posting is None else posting._adopt(row, self)

    _bsl_proc_add = _bsl_value_add_args = _bsl_proc_add_args = _bsl_value_add

    def _bsl_value_count(self):
        self._require_direct_owner()
        return self.count()

    _bsl_proc_count = _bsl_value_count

    def _read_bsl_index(self, index):
        return self._rows[_direct_index(index, len(self._rows))]

    def _bsl_value_get(self, index):
        posting = self._require_direct_owner()
        row = self._read_bsl_index(index)
        return row if posting is None else posting._adopt(row, self)

    _bsl_proc_get = _bsl_value_get

    def _bsl_proc_clear(self):
        self._require_direct_owner()
        self.clear()

    def _bsl_proc_delete(self, index):
        self._require_direct_owner()
        self._delete(index, _direct_index)

    def __iter__(self):
        version = self._version
        def iterate():
            position = 0
            while True:
                if version != self._version:
                    raise ValueError('tabular collection changed during iteration')
                if position == len(self._rows): return
                row = self._rows[position]
                position += 1
                yield row
        return iterate()

    def _stored_rows(self):
        manager = self._owner._manager
        return TabularSectionRows(self._schema.identity, tuple(TabularRow(row._identity,
            tuple(manager._stored(f, row._values[f.name.casefold()]) for f in self._schema.fields)) for row in self._rows))

    def get_member(self, name):
        methods = {'add': self.add, 'добавить': self.add, 'count': self.count, 'количество': self.count,
                   'get': self.get, 'получить': self.get, 'clear': self.clear, 'очистить': self.clear,
                   'delete': self.delete, 'удалить': self.delete}
        method = methods.get(name.casefold())
        return HostFunction(name, method) if method else super().get_member(name)

    def __str__(self): raise ValueError('tabular section presentation is unsupported')
