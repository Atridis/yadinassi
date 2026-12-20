"""Owned document section buffers with explicit actual-caller authorization."""
from decimal import Decimal
from yadinassi.types.values import BSLObject,HostFunction,equal
from yadinassi.db.metadata.source_constant_store import _encode, source_assigned_value
from yadinassi.db.tabular_row_positions import pop_row
from yadinassi.numeric.numbers import exact_sum
from yadinassi.text.sort_keys import text_sort_key

_METHODS={'add':'add','добавить':'add','get':'get','получить':'get','count':'count','количество':'count','clear':'clear','очистить':'clear','delete':'delete','удалить':'delete',
          'find':'find','найти':'find','findrows':'findrows','найтистроки':'findrows','unload':'unload','выгрузить':'unload',
          'load':'load','загрузить':'load','total':'total','итог':'total','sort':'sort','сортировать':'sort'}

def _index(value,length):
    if type(value) is int:
        if 0 <= value < length:return value
        raise ValueError('section index requires bounded integer Number')
    if type(value) is not Decimal or not value.is_finite() or not 0<=value<length or value!=value.to_integral_value():raise ValueError('section index requires bounded integer Number')
    return int(value)

class SourceDocumentRow(BSLObject):
    def __init__(self,section,values,position):
        self.section,self.values,self.live=section,dict(values),True
        self._position=position
    def authorize(self,caller):
        self.section.authorize(caller)
        rows,position=self.section.rows,self._position
        if not self.live or type(position) is not int or not 0<=position<len(rows) or rows[position] is not self:
            raise ValueError('detached section row unavailable')
    def property_read(self,caller,name):
        self.authorize(caller);key=name.casefold()
        if key in ('linenumber','номерстроки'):return Decimal(self._position+1)
        if key not in self.section.fields:raise ValueError('unknown section field')
        if key not in self.values:raise ValueError('section field requires explicit assignment')
        return self.values[key]
    def property_write(self,caller,name,value):
        self.authorize(caller);key=name.casefold()
        if key not in self.section.fields:raise ValueError('section field readonly or unknown')
        self.values[key]=source_assigned_value(value,self.section.fields[key])


class SourceDocumentSection(BSLObject):
    def __init__(self,owner,definition,rows=()):
        self.owner,self.definition,self.live=owner,definition,True
        self.fields={f.name.casefold():f for f in definition.fields}
        self.rows=[SourceDocumentRow(self,row,index) for index,row in enumerate(rows)];self.version=0
    def authorize(self,caller):
        self.owner.authorize(caller)
        if not self.live or self.owner.sections.get(self.definition.name.casefold()) is not self:raise ValueError('detached document section unavailable')
    def invalidate(self):
        self.live=False
        for row in self.rows:row.live=False
        self.version+=1
    def property_read(self,caller,name):
        self.authorize(caller);return self.get_member(name)
    def property_write(self,caller,name,value):
        self.authorize(caller);raise ValueError('section properties readonly')
    def get_member(self,name):
        if name.casefold() not in _METHODS:raise ValueError('unsupported document section method')
        operation = _METHODS[name.casefold()]
        return HostFunction(name, SourceDocumentSectionCall(self, operation), returns_value=operation not in ('load', 'sort'))
    def get_index(self,caller,index):
        self.authorize(caller);return self.rows[_index(index,len(self.rows))]

    def _bsl_value_add(self):
        self.authorize(_section_caller(self))
        return self._add_row()

    _bsl_proc_add = _bsl_value_add

    @property
    def _bsl_value_add_args(self):
        self.authorize(_section_caller(self))
        raise TypeError('section method takes no arguments')

    _bsl_proc_add_args = _bsl_value_add_args

    def _bsl_value_get(self, index):
        return self.get_index(_section_caller(self), index)

    _bsl_proc_get = _bsl_value_get

    def _bsl_value_find(self, value, columns=''):
        self.authorize(_section_caller(self))
        return self._find(value, columns)

    _bsl_proc_find = _bsl_value_find

    def _find(self, value, columns=''):
        if type(columns) is not str:
            raise TypeError('section Find columns must be String')
        keys = self.fields
        if columns:
            keys = tuple(name.strip().casefold() for name in columns.split(','))
            if any(key not in self.fields for key in keys):
                raise ValueError('unknown section column')
        for row in self.rows:
            for key in keys:
                if _filter_equal(row.values[key], value):
                    return row
        return None

    def _bsl_value_findrows(self, filters):
        self.authorize(_section_caller(self))
        return self._find_rows(filters)

    _bsl_proc_findrows = _bsl_value_findrows

    def _find_rows(self, filters):
        from yadinassi.collections.structures import BSLStructure
        from yadinassi.execution.codegen.direct_structure import _DirectStructure
        from yadinassi.execution.direct.python_direct_plain_array import PlainArray

        if type(filters) is _DirectStructure:
            entries = dict.items(filters)
        elif type(filters) is BSLStructure:
            entries = filters._items.items()
        else:
            raise TypeError('section FindRows requires a Structure')
        selected = [(key, entry[1]) for key, entry in entries]
        for key, _ in selected:
            if key not in self.fields:
                raise ValueError('unknown section filter field: ' + key)
        if not selected:
            return PlainArray()
        return PlainArray(row for row in self.rows if all(
            _filter_equal(row.values[key], value) for key, value in selected
        ))

    def _bsl_value_total(self, column):
        self.authorize(_section_caller(self))
        return self._total(column)

    _bsl_proc_total = _bsl_value_total

    def _total(self, column):
        if type(column) is not str:
            raise TypeError('section Total column must be String')
        key = column.casefold()
        field = self.fields.get(key)
        if field is None:
            raise ValueError('unknown section column')
        if field.kind != 'number':
            raise ValueError('section Total currently supports Number columns')
        return exact_sum([row.values[key] for row in self.rows])

    def _bsl_proc_sort(self, specification):
        self.authorize(_section_caller(self))
        self._sort(specification)

    def _sort(self, specification):
        if type(specification) is not str:
            raise TypeError('section Sort specification must be String')
        columns = []
        for entry in specification.split(','):
            parts = entry.casefold().split()
            if not 1 <= len(parts) <= 2:
                raise ValueError('section Sort requires a column and optional direction')
            key = parts[0]
            direction = parts[1] if len(parts) == 2 else 'asc'
            if direction not in ('asc', 'desc', 'возр', 'убыв'):
                raise ValueError('unknown section Sort direction')
            field = self.fields.get(key)
            if field is None:
                raise ValueError('unknown section column')
            columns.append((_section_sort_key(key, field.kind), direction in ('desc', 'убыв')))

        # Stable passes from least to most significant; no change to live rows
        # until all keys, including those in the last pass, have been read.
        ordered = self.rows
        for sort_key, descending in reversed(columns):
            ordered = sorted(ordered, key=sort_key, reverse=descending)
        if any(row._position != index for index, row in enumerate(ordered)):
            self.rows[:] = ordered
            for index, row in enumerate(ordered):
                row._position = index
            self.version += 1

    def _bsl_value_count(self):
        self.authorize(_section_caller(self))
        return Decimal(len(self.rows))

    _bsl_proc_count = _bsl_value_count

    def _bsl_proc_clear(self):
        self.authorize(_section_caller(self))
        self._clear_rows()

    def _bsl_proc_delete(self, value):
        caller = _section_caller(self)
        self.authorize(caller)
        self._delete_row(caller, value)

    def _bsl_value_unload(self):
        return _unload(self, _section_caller(self))

    _bsl_proc_unload = _bsl_value_unload

    def _bsl_value_unload_columns_only(self, columns):
        return _unload(self, _section_caller(self), columns=columns)

    _bsl_proc_unload_columns_only = _bsl_value_unload_columns_only

    def _bsl_proc_load(self, table):
        _load(self, _section_caller(self), table)

    def _add_row(self):
        row = SourceDocumentRow(self, {}, len(self.rows))
        self.rows.append(row)
        self.version += 1
        return row

    def _clear_rows(self):
        for row in self.rows:
            row.live = False
        self.rows.clear()
        self.version += 1

    def _delete_row(self, caller, value):
        if type(value) is SourceDocumentRow:
            value.authorize(caller)
            if value.section is not self:
                raise ValueError('row belongs to another section')
            index = value._position
        else:
            index = _index(value, len(self.rows))
        pop_row(self.rows, index).live = False
        self.version += 1

    def iterate(self,caller):
        self.authorize(caller);version=self.version
        for row in tuple(self.rows):
            self.authorize(caller)
            if version!=self.version:raise ValueError('section changed during iteration')
            yield row


def _section_sort_key(key, kind):
    if kind == 'number':
        return lambda row: row.values[key]
    if kind == 'datetime':
        return lambda row: row.values[key].ticks
    if kind == 'string':
        return lambda row: text_sort_key(row.values[key])
    raise ValueError('section Sort currently supports Number, Date and String columns')


def _filter_equal(actual, expected):
    # Stored Numbers reopen as Decimal, while integral BSL literals are int.
    if type(actual) is not type(expected) and type(actual) in (int, Decimal) and type(expected) in (int, Decimal):
        return actual == expected
    return equal(actual, expected)


def _section_caller(section):
    from yadinassi.execution.direct.source.python_direct_source_storage import section_caller
    return section_caller(section)


class SourceDocumentSectionCall:
    def __init__(self,section,operation):self.section,self.operation=section,operation
    def __call__(self,*args):raise ValueError('section methods require interpreter invocation')
    def invoke(self,caller,values):
        section=self.section;section.authorize(caller);op=self.operation
        if op == 'find':
            if len(values) not in (1, 2):
                raise TypeError('section Find requires one or two arguments')
            return section._find(*values)
        if op in ('get','delete','findrows','load','total','sort'):
            if len(values)!=1:raise TypeError('section method requires one argument')
        elif values:raise TypeError('section method takes no arguments')
        if op == 'unload':
            return _unload(section, caller)
        if op == 'load':
            return _load(section, caller, values[0])
        if op=='count':return Decimal(len(section.rows))
        if op=='get':return section.get_index(caller,values[0])
        if op=='findrows':return section._find_rows(values[0])
        if op=='total':return section._total(values[0])
        if op=='sort':return section._sort(values[0])
        if op=='add':return section._add_row()
        if op=='clear':return section._clear_rows()
        if op=='delete':return section._delete_row(caller, values[0])
        raise ValueError('unsupported section operation')


def _reference_type(field):
    if field.kind == 'enum_ref':
        return field.enum_namespace.get_member(field.qualifiers[1])._value_type
    if field.kind == 'object_ref':
        family, _, name = field.qualifiers
        return field.reference_scope.definition(family, name)[1]
    return None


def _unload(section, caller, *, columns=None):
    from yadinassi.db.query.queries import _Column, _description
    from yadinassi.db.query.query_table_materialization import materialize
    from yadinassi.types.type_descriptions import _reference_description

    section.authorize(caller)
    if columns is None:
        keys = tuple(section.fields)
    else:
        if type(columns) is not str:
            raise TypeError('section column selection must be String')
        keys = tuple(part.strip().casefold() for part in columns.split(',')) if columns else tuple(section.fields)
        if any(key not in section.fields for key in keys):
            raise ValueError('unknown section column')
        if len(set(keys)) != len(keys):
            raise ValueError('duplicate section column')
    fields = tuple(section.fields[key] for key in keys)
    columns = tuple(_Column(f.name, f.identity, f.kind, f.qualifiers, explicit_alias=True) for f in fields)
    descriptions = []
    for field, column in zip(fields, columns):
        reference = _reference_type(field)
        descriptions.append(_reference_description(reference) if reference is not None else _description(column))
    rows = [tuple(row.values[key] for key in keys) for row in section.rows]
    return materialize(columns, descriptions, rows)


def _load(section, caller, table):
    from yadinassi.collections.plain_table_storage import validate_row
    from yadinassi.collections.plain_value_table_runtime import BSLValueTable, BSLValueTableRow
    from yadinassi.types.type_descriptions import _reference_description_kind

    section.authorize(caller)
    if type(table) is not BSLValueTable:
        raise TypeError('document section Load requires a ValueTable')
    schema = table._storage.schema
    selected = []
    for position, column in enumerate(table.columns):
        key = column.name.casefold()
        field = section.fields.get(key)
        if field is not None:
            reference = _reference_description_kind(column.value_type)
            if reference is not None and reference is not _reference_type(field):
                raise TypeError('document section Load reference column type differs')
            selected.append((position, key, field))

    replacement = []
    for i, row in enumerate(table):
        validate_row(row, schema, table, row_type=BSLValueTableRow)
        values = {}
        for position, key, field in selected:
            value = list.__getitem__(row, position)
            _encode(value, field)
            values[key] = value
        replacement.append(SourceDocumentRow(section, values, i))
    for row in section.rows:
        row.live = False
    section.rows = replacement
    section.version += 1
