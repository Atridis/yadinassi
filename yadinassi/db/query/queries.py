"""Bounded single-catalog Query over the logical read port, never SQL text.

!todo General regional string collation and other query profiles. Native
Query24 calibrates cursor boundaries, Code label and nullable scalar metadata.
Relational joins/aggregates use the separate backend-independent executor.
No data modification or implicit casts.
Dynamic-reference projections are available in cursors; Unload refuses them
until truthful dynamic column TypeDescription support exists.
"""
from yadinassi.db.database_transactions import query_view as _transaction_query_view

from dataclasses import dataclass
from yadinassi.execution.direct.posting_activation import ACTIVE_POSTING
from decimal import Context, Decimal, InvalidOperation, ROUND_HALF_EVEN
from uuid import UUID
import sys

from yadinassi.db.catalog.catalog_backend import (CatalogOrder,
                              CatalogScanRequest, CatalogValuePage, CatalogValueRow,
                              CatalogKey, CatalogSectionPage, CatalogSectionRecord, TabularRow, BackendError)
from yadinassi.db.catalog.catalog_qualifiers import bound_number, validate_string
from yadinassi.db.catalog.catalog_types import BSLCatalogReference
from yadinassi.db.document.document_types import BSLDocumentReference
from yadinassi.db.metadata.enum_types import BSLEnumReference
from yadinassi.temporal.dates import BSLDate
from yadinassi.types.values import BSLObject, HostFunction, BSLArray, BSLFixedArray
from yadinassi.collections.value_tables import BSLValueTable
from yadinassi.types.type_descriptions import BSLTypeDescription, _query_nullable_description
from yadinassi.types.type_qualifiers import (BSLStringQualifiers, BSLNumberQualifiers,
                              BSLDateQualifiers, BSLAllowedSign, BSLAllowedLength, BSLDateFractions)

QUERY_CONSTRUCTOR_NAMES = ('query', 'запрос')
QUERY_CONSTRUCTOR_SERVICES = tuple('new:' + name for name in QUERY_CONSTRUCTOR_NAMES)

_MAX_PARAMETERS = 128
_MAX_CELLS = 100000
_MAX_RESULT_TEXT = 8000000
_STANDARD = {'ref':'ref', 'ссылка':'ref', 'code':'code', 'код':'code',
             'description':'description', 'наименование':'description',
             'parent':'parent','родитель':'parent','isfolder':'is_folder','этогруппа':'is_folder',
             'deletionmark':'deletion_mark', 'пометкаудаления':'deletion_mark'}


@dataclass(frozen=True, slots=True)
class _Column:
    name: str
    field: str | UUID
    kind: str
    qualifiers: tuple
    custom: object = None
    explicit_alias: bool = False
    reference_identity: object = None
    enum_descriptor: object = None
    reference_binding: object = None


def _field(manager, field, source_alias, section=None):
    if len(field.parts) == 2 and field.parts[0].casefold() != source_alias.casefold():
        raise ValueError('Unknown query source qualifier')
    name = field.parts[-1].casefold()
    standard = _STANDARD.get(name)
    if standard in ("parent","is_folder") and manager._schema.hierarchy=="none": standard=None
    if section is not None and name in ('linenumber', 'номерстроки'):
        raise ValueError('Query section line numbers are unsupported')
    if section is not None and standard not in (None, 'ref'):
        raise ValueError('Query section does not inherit owner fields')
    if standard is not None:
        kind = {'ref':'catalog_ref', 'code':'string', 'description':'string',
                'deletion_mark':'boolean','parent':'catalog_ref','is_folder':'boolean'}[standard]
        qualifiers = ((manager._schema.code_length,) if standard == 'code' else
                      (manager._schema.description_length,) if standard == 'description' else ())
        return _Column('', standard, kind, qualifiers)
    schema_fields = manager._schema.fields if section is None else section.fields
    fields = [item for item in schema_fields if item.name.casefold() == name]
    if len(fields) != 1:
        raise ValueError('Unknown query field')
    item = fields[0]
    return _Column('', item.identity, item.kind, item.qualifiers, item)


def _parameter_value(value):
    kind = type(value)
    if kind is str:
        if len(value) > 4096:
            raise ValueError('Query parameter string limit exceeded')
    elif kind is Decimal:
        if sys.implementation.name != 'cpython' or Decimal.__sizeof__ is object.__sizeof__:
            raise ValueError('Query numeric implementation is unsupported')
        if (not value.is_finite() or value.__sizeof__() > 2048
                or len(value.as_tuple().digits) > 38 or abs(value.adjusted()) > 38):
            raise ValueError('Query parameter number limit exceeded')
    elif kind is BSLDate:
        value.require_known()
    elif kind is not bool and kind is not BSLCatalogReference and kind is not BSLDocumentReference and kind is not BSLEnumReference:
        raise TypeError('Unsupported query parameter type')
    return value


def _stored(manager, column, value):
    _parameter_value(value)
    if column.custom is not None:
        return manager._stored(column.custom, value)
    if column.field in ('ref','parent'):
        if (type(value) is not BSLCatalogReference
                or value.value_type.snapshot is not manager._catalogs._metadata
                or value.value_type.metadata_uuid != manager._schema.identity):
            raise TypeError('Query reference requires same database and catalog')
        return manager._key(value.reference_uuid)
    expected = bool if column.field in ('deletion_mark','is_folder') else str
    if type(value) is not expected:
        raise TypeError('Query comparison requires exact field type')
    return value


def _logical(manager, column, value):
    if column.custom is not None:
        return manager._logical(column.custom, value)
    if column.field in ('ref','parent'):
        if (type(value) is not CatalogKey
                or any(type(item) is not UUID for item in (value.database_id,value.catalog_id,value.record_id))
                or value.database_id != manager._key(UUID(int=0)).database_id
                or value.catalog_id != manager._schema.identity or type(value.record_id) is not UUID):
            raise BackendError('integrity')
        return manager._ref(value.record_id)
    if column.field in ('code', 'description'):
        if type(value) is not str or len(value) > column.qualifiers[0]: raise BackendError('integrity')
    elif type(value) is not bool: raise BackendError('integrity')
    return value


def _section_value(manager, field, value):
    """Validate the logical port independently of any particular backend."""
    try:
        if field.kind == 'string':
            validate_string(value, field.qualifiers[0])
        elif field.kind == 'number':
            bound_number(value)
            digits, scale, sign = field.qualifiers
            # A hostile ambient/default Decimal context cannot alter validation.
            context = Context(prec=80, rounding=ROUND_HALF_EVEN, Emin=-999999,
                              Emax=999999, capitals=1, clamp=0, flags=[],
                              traps=[InvalidOperation])
            quantum = Decimal((0, (1,), -scale))
            ceiling = Decimal((0, (1,), digits - scale))
            if (context.quantize(value, quantum) != value
                    or value.copy_abs() >= ceiling
                    or (sign == 'Nonnegative' and value < 0)):
                raise BackendError('integrity')
        elif field.kind == 'catalog_ref':
            if (type(value) is not CatalogKey
                    or any(type(identity) is not UUID for identity in
                           (value.database_id, value.catalog_id, value.record_id))):
                raise BackendError('integrity')
        # This also enforces exact scalar/date types and database/target scope.
        return manager._logical(field, value)
    except (ValueError, TypeError, InvalidOperation):
        raise BackendError('integrity') from None


def _section_row(manager, section, record, columns, view, seen):
    if (type(record) is not CatalogSectionRecord or type(record.owner) is not CatalogKey
            or any(type(identity) is not UUID for identity in
                   (record.owner.database_id, record.owner.catalog_id, record.owner.record_id))
            or record.owner.database_id != view.database_id
            or record.owner.catalog_id != manager._schema.identity
            or not record.owner.record_id.int
            or type(record.section_id) is not UUID or record.section_id != section.identity
            or type(record.row) is not TabularRow
            or type(record.row.identity) is not UUID or not record.row.identity.int
            or type(record.row.values) is not tuple
            or len(record.row.values) != len(section.fields)):
        raise BackendError('integrity')
    identity = (record.owner, record.section_id, record.row.identity)
    if identity in seen:
        raise BackendError('integrity')
    seen.add(identity)
    # Unprojected values must be checked too: a narrow projection cannot hide
    # corrupt scalars, wrong reference scopes or malformed record identities.
    values = {field.identity: _section_value(manager, field, value)
              for field, value in zip(section.fields, record.row.values)}
    return tuple(manager._ref(record.owner.record_id) if column.field == 'ref'
                 else values[column.field] for column in columns)


def _description(column):
    if not column.explicit_alias and column.field in ('description', 'deletion_mark'):
        raise ValueError('Query unaliased standard column label is not yet supported by Unload')
    if column.kind == 'string':
        allowed = BSLAllowedLength.FIXED if column.qualifiers[1:] == ('Fixed',) else BSLAllowedLength.VARIABLE
        return BSLTypeDescription('String', None, BSLStringQualifiers(Decimal(column.qualifiers[0]), allowed))
    if column.kind == 'number':
        digits, scale, sign = column.qualifiers
        allowed = BSLAllowedSign.NONNEGATIVE if sign == 'Nonnegative' else BSLAllowedSign.ANY
        return BSLTypeDescription('Number', BSLNumberQualifiers(Decimal(digits), Decimal(scale), allowed))
    if column.kind == 'boolean':
        return BSLTypeDescription('Boolean')
    if column.kind == 'datetime':
        fraction = {'Date': BSLDateFractions.DATE, 'Time': BSLDateFractions.TIME,
                    'DateTime': BSLDateFractions.DATE_TIME}[column.qualifiers[0]]
        return BSLTypeDescription('Date', None, None, BSLDateQualifiers(fraction))
    raise ValueError('Query Unload dynamic reference column metadata is not supported')


class BSLQuery(BSLObject):
    def __init__(self, catalogs, text='', documents=None, information_registers=None, *,
                 _posting=None, _direct_admission=None):
        if _direct_admission is not None:
            vm = _direct_admission.owner()
            catalogs, documents, information_registers = vm._catalogs, vm._documents, vm._information_registers
        if documents is not None and documents._catalogs is not catalogs:
            raise ValueError('Query sources require one interpreter metadata snapshot')
        if information_registers is not None and information_registers._catalogs is not catalogs:
            raise ValueError('Query sources require one interpreter metadata snapshot')
        self._catalogs = catalogs
        self._documents = documents
        self._information_registers = information_registers
        self._parameters = {}
        self._temp_tables_manager = None
        self.set_member('Text', text)
        if _posting is not None:
            _posting._check(); _posting._adopt(self)

    def __str__(self):
        return 'Запрос'

    def get_member(self, name):
        if name.casefold() in ('temptablesmanager', 'менеджервременныхтаблиц'):
            return self._temp_tables_manager
        if name.casefold() in ('text', 'текст'):
            return self._text
        return self.get_method(name)

    def set_member(self, name, value):
        if name.casefold() in ('temptablesmanager', 'менеджервременныхтаблиц'):
            from .query_packages import BSLTempTablesManager
            if value is not None and type(value) is not BSLTempTablesManager:
                raise TypeError('Query.TempTablesManager requires TempTablesManager or Undefined')
            self._temp_tables_manager = value
            return
        if name.casefold() not in ('text', 'текст'):
            return super().set_member(name, value)
        if type(value) is not str:
            raise TypeError('Query.Text requires String')
        from . import query_parser as syntax
        if len(value) > syntax.MAX_TEXT:
            raise ValueError('Query text limit exceeded')
        self._text = value

    def get_method(self, name):
        key = name.casefold()
        if key in ('setparameter', 'установитьпараметр'):
            return HostFunction(name, self.set_parameter, returns_value=False)
        if key in ('executebatch', 'выполнитьпакет'):
            return HostFunction(name, self.execute_batch)
        if key in ('execute', 'выполнить'):
            return HostFunction(name, self.execute)
        return super().get_member(name)

    def set_parameter(self, name, value):
        from . import query_parser as syntax
        if not syntax.identifier(name):
            raise ValueError('Invalid query parameter name')
        key = name.casefold()
        if key not in self._parameters and len(self._parameters) >= _MAX_PARAMETERS:
            raise ValueError('Query parameter count limit exceeded')
        from yadinassi.types.values import NULL
        if value is NULL:
            from yadinassi.configuration.demos.inventory_enum_runtime import query_binding
            if query_binding(self._catalogs) is None:
                raise TypeError('NULL query parameters require the explicit inventory enum profile')
            self._parameters[key] = value
            return
        from yadinassi.execution.direct.python_direct_plain_array import PlainArray
        kind = type(value)
        if (kind is not BSLValueTable and kind is not BSLArray and kind is not BSLFixedArray
                and kind is not list and kind is not PlainArray):
            value = _parameter_value(value)
        self._parameters[key] = value

    def _require_standalone(self):
        from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
        from yadinassi.execution.direct.python_direct_transactions import require_manager_family
        if type(self) is not BSLQuery:
            raise BoundaryViolation('unregistered or foreign query receiver')
        require_manager_family(self._catalogs, documents=self._documents)

    def _bsl_proc_setparameter(self, name, value):
        posting = ACTIVE_POSTING.get()
        if posting is None:
            self._require_standalone()
        else:
            posting._receiver(self)
        self.set_parameter(name, Decimal(value) if type(value) is int else value)

    def _bsl_value_execute(self):
        posting = ACTIVE_POSTING.get()
        if posting is None:
            self._require_standalone()
        else:
            posting._receiver(self)
        manager = self._temp_tables_manager
        if manager is not None:
            self._require_temp_manager(manager)
        result = self.execute()
        return result if posting is None else posting._adopt(result, self)

    _bsl_proc_execute = _bsl_value_execute

    def _bsl_value_executebatch(self):
        self._require_standalone()
        manager = self._temp_tables_manager
        if manager is not None:
            self._require_temp_manager(manager)
        return self.execute_batch()

    _bsl_proc_executebatch = _bsl_value_executebatch

    def __getitem__(self, name):
        key = name.casefold()
        if key in ('text', 'текст'):
            return self._text
        if key in ('temptablesmanager', 'менеджервременныхтаблиц'):
            return self._temp_tables_manager
        raise ValueError('Query property not found: '+name)

    def _require_temp_manager(self, manager):
        from .query_packages import BSLTempTablesManager
        from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
        if type(manager) is not BSLTempTablesManager or manager._owner is not self._catalogs._metadata:
            raise BoundaryViolation('unregistered or foreign temporary-table manager')

    def __setitem__(self, name, value):
        if name.casefold() in ('temptablesmanager', 'менеджервременныхтаблиц') and value is not None:
            self._require_temp_manager(value)
        self.set_member(name, value)

    def execute_batch(self):
        from . import query_parser as syntax
        from yadinassi.configuration.demos.inventory_enum_runtime import query_owner
        owner = query_owner(self._catalogs)
        if owner is not None:
            from .query_packages import execute_owned_package
            return execute_owned_package(owner, syntax.execution_package(self._text), self._catalogs, dict(self._parameters),
                                  self._temp_tables_manager, self._documents, self._information_registers)
        from .query_packages import execute_package
        return execute_package(syntax.execution_package(self._text), self._catalogs,
                               dict(self._parameters), self._temp_tables_manager, self._documents, self._information_registers)

    def execute(self):
        from . import query_parser as syntax
        statements = syntax.execution_package(self._text)
        query = statements[0]
        from yadinassi.configuration.demos.inventory_enum_runtime import query_owner
        owner = query_owner(self._catalogs)
        if owner is not None:
            from .query_packages import execute_owned_package
            return execute_owned_package(owner, statements, self._catalogs, dict(self._parameters),
                                  self._temp_tables_manager, self._documents,
                                  self._information_registers).items[-1]
        if (len(statements) != 1 or type(query) is not syntax.Select or query.into is not None
                or syntax.extended_filters(query)
                or query.temporary or query.external
                or any(join.source.temporary or join.source.external for join in query.joins)
                or self._temp_tables_manager is not None):
            from yadinassi.configuration.demos.inventory_enum_runtime import query_binding
            if query_binding(self._catalogs) is not None:raise ValueError('Enum inventory query packages are outside this profile')
            from .query_packages import execute_package
            return execute_package(statements, self._catalogs, dict(self._parameters),
                                   self._temp_tables_manager, self._documents, self._information_registers).items[-1]
        from . import relational_queries
        # One immutable parameter snapshot per direct Execute, never at
        # SetParameter and never again per virtual source. Ordinary IN retains
        # its separate package/enum refusal path above.
        parameters = dict(self._parameters)
        if any(type(node) is syntax.VirtualMembership for node in syntax.walk_nodes(query)):
            parameters = relational_queries.snapshot_parameters(parameters)
        if relational_queries.required(query):
            return relational_queries.execute(query, self._catalogs, parameters, self._documents, self._information_registers)
        # The fast scan and relational/package paths share the exact same binder.
        plan = relational_queries._Plan(query, self._catalogs, parameters, documents=self._documents,
                                        information_registers=self._information_registers)
        if plan.enum_binding is not None or plan.dereference is not None:return plan.execute()
        manager, section = plan.managers[0], plan.sections[0]
        columns = plan.columns
        predicate = plan.storage_predicate(plan.predicate, 0, allow_or=True)
        if plan.predicate is not None and predicate is None:
            return plan.execute()
        order = tuple(CatalogOrder(expression.column.field, descending)
                      for expression, descending in plan.orders)
        rows = []
        text_units = 0
        continuation = None
        seen = set()
        seen_continuations = set()
        size = min(1000, query.limit) if query.limit is not None else 1000
        view = _transaction_query_view(manager)
        try:
            from .query_pushdown import try_ordered_select
            pushed = try_ordered_select(plan, view)
            if pushed is not None: return pushed
            while query.limit is None or len(rows) < query.limit:
                request = CatalogScanRequest(predicate, order, size, continuation,
                                             string_comparison='casefold_v1')
                if section is None:
                    page = view.scan_catalog_values(manager._schema.identity, request,
                        tuple(column.field for column in columns))
                    if type(page) is not CatalogValuePage:
                        raise BackendError('integrity')
                    records = page.rows
                else:
                    page = view.scan_catalog_section(manager._schema.identity, section.identity, request)
                    if type(page) is not CatalogSectionPage:
                        raise BackendError('integrity')
                    records = page.rows
                if (type(records) is not tuple or len(records) > size
                        or (page.continuation is not None and
                            (type(page.continuation) is not str or len(page.continuation) != 32
                             or page.continuation in seen_continuations))):
                    raise BackendError('integrity')
                # Validate the full supplied page, including any tail beyond TOP.
                for projected in records:
                    if section is not None:
                        row = _section_row(manager, section, projected, columns, view, seen)
                    else:
                        if (type(projected) is not CatalogValueRow or type(projected.key) is not CatalogKey
                                or any(type(item) is not UUID for item in (projected.key.database_id,projected.key.catalog_id,projected.key.record_id))
                                or projected.key.database_id != view.database_id
                                or projected.key.catalog_id != manager._schema.identity
                                or type(projected.key.record_id) is not UUID or projected.key.record_id.int == 0
                                or type(projected.values) is not tuple or len(projected.values) != len(columns)
                                or projected.key.record_id in seen):
                            raise BackendError('integrity')
                        for column, value in zip(columns,projected.values):
                            if column.field == 'ref' and (type(value) is not CatalogKey
                                    or any(type(item) is not UUID for item in (value.database_id,value.catalog_id,value.record_id))
                                    or value != projected.key):
                                raise BackendError('integrity')
                        seen.add(projected.key.record_id)
                        row = tuple(_logical(manager, column, value) for column,value in zip(columns,projected.values))
                    if query.limit is not None and len(rows) >= query.limit:
                        continue
                    text_units += sum(len(value) for value in row if type(value) is str)
                    rows.append(row)
                    if len(rows) * len(columns) > _MAX_CELLS or text_units > _MAX_RESULT_TEXT:
                        raise ValueError('Query result resource limit exceeded')
                if page.continuation is None:
                    break
                if not records:
                    raise BackendError('integrity')
                seen_continuations.add(page.continuation)
                continuation = page.continuation
        finally:
            view.close()
        return BSLQueryResult(tuple(columns), tuple(rows))


class BSLQueryResult(BSLObject):
    def __init__(self, columns, rows):
        self._columns, self._rows = columns, rows

    def __str__(self):
        return 'Результат запроса'

    def get_member(self, name):
        return self.get_method(name)

    def get_method(self, name):
        methods = {'select':self.select, 'выбрать':self.select,
                   'unload':self.unload, 'выгрузить':self.unload,
                   'isempty':lambda:not self._rows, 'пустой':lambda:not self._rows}
        method = methods.get(name.casefold())
        if method is None:
            return super().get_member(name)
        return HostFunction(name, method)

    def select(self):
        return BSLQueryResultSelection(self)

    def _bsl_value_select(self):
        posting = ACTIVE_POSTING.get()
        if posting is None:
            return self.select()
        posting._receiver(self)
        return posting._adopt(self.select(), self)

    _bsl_proc_select = _bsl_value_select

    def _bsl_value_isempty(self):
        return not self._rows

    _bsl_proc_isempty = _bsl_value_isempty

    def unload(self):
        # Refuse the whole operation before creating an incorrectly untyped
        # dynamic column. Scalar descriptions derive from the admitted schema.
        if any(column.reference_binding is not None for column in self._columns):
            from .query_reference_tables import unload
            return unload(self._columns, self._rows)
        from .query_table_materialization import materialize
        descriptions = tuple(_query_nullable_description(_description(column))
                             for column in self._columns)
        return materialize(self._columns, descriptions, self._rows)

    def _bsl_value_unload(self):
        posting = ACTIVE_POSTING.get()
        if posting is None:
            return self.unload()
        posting._receiver(self)
        if (BSLQueryResult.unload is not _DIRECT_QUERY_RESULT_UNLOAD
                or _DIRECT_QUERY_RESULT_UNLOAD.__code__ is not _DIRECT_QUERY_RESULT_UNLOAD_CODE):
            from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
            raise BoundaryViolation('query result unload binding changed')
        table = _DIRECT_QUERY_RESULT_UNLOAD(self)
        posting._owned[id(table)] = table
        return table

    _bsl_proc_unload = _bsl_value_unload


# Definition-time target for a posting boundary's detached-table publication.
_DIRECT_QUERY_RESULT_UNLOAD = BSLQueryResult.unload
_DIRECT_QUERY_RESULT_UNLOAD_CODE = _DIRECT_QUERY_RESULT_UNLOAD.__code__


class BSLQueryResultSelection(BSLObject):
    def __init__(self, result):
        self._result = result
        self._position = -1
        self._exhausted = False

    def __str__(self):
        return 'Выборка из результата запроса'

    def next(self):
        if self._exhausted:
            return False
        if self._position + 1 >= len(self._result._rows):
            self._exhausted = True
            return False
        self._position += 1
        return True

    _bsl_value_next = _bsl_proc_next = next

    def __getitem__(self, name):
        key = name.casefold()
        for index, column in enumerate(self._result._columns):
            if (column.name.casefold() == key or
                    (not column.explicit_alias and column.field == 'code'
                     and key in ('code', 'код'))):
                # Native Query24: Undefined before positioning, retained last
                # row after exhaustion (including another false Next call).
                if self._position < 0:
                    return None
                return self._result._rows[self._position][index]
        raise ValueError('Query result column not found: '+name)

    def get_member(self, name):
        if name.casefold() not in ('next', 'следующий'):
            return self[name]
        return self.get_method(name)

    def get_method(self, name):
        if name.casefold() in ('next', 'следующий'):
            return HostFunction(name, self.next)
        return super().get_member(name)


# Capture exact public methods before any lazy compiler import or host
# registration can replace the class protocol.
_DIRECT_METHODS = tuple(
    tuple((kind,name,method,method.__code__) for kind,names in group
          for name in names for method in (getattr(kind,name),))
    for group in (((BSLQuery,('execute','get_method')),),
                  ((BSLQueryResult,('select','get_method')),
                   (BSLQueryResultSelection,('next','get_method','__init__')))))
_DIRECT_SELECTION_MEMBER = BSLQueryResultSelection.get_member, BSLQueryResultSelection.get_member.__code__
_DIRECT_SELECTION_BASE_MEMBER = BSLObject.get_member, BSLObject.get_member.__code__
