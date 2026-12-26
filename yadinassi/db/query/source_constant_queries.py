"""Read-only Constants query snapshot using the existing closed relational engine.

No user text is SQL. Only explicitly referenced scalar constants are read; no
invented catalog/register tables or guessed defaults are supplied.
"""
from dataclasses import replace, fields, is_dataclass
from decimal import Decimal
from .queries import BSLQuery, _Column
from yadinassi.types.values import HostFunction
from . import query_parser as syntax
from yadinassi.db.metadata.source_constants_runtime import SourceConstants


class SourceConstantQuery(BSLQuery):
    def __init__(self, caller, application, text=''):
        super().__init__(application.interpreter._catalogs, text)
        self._source_owner = SourceConstants(application)

    def get_method(self, name):
        key = name.casefold()
        if key in ('execute', 'выполнить'):
            return HostFunction(name, SourceQueryCall(self))
        if key in ('executebatch', 'выполнитьпакет'):
            return HostFunction(name, SourceQueryCall(self, batch=True))
        return super().get_method(name)

    def execute(self):
        raise ValueError('source constant queries require actual interpreter caller')

    def execute_batch(self):
        raise ValueError('source constant query packages require actual interpreter caller')

    def _direct_frame(self, *, form_field=False):
        from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
        from yadinassi.execution.direct.python_direct_source import _SOURCE_FRAME
        from yadinassi.execution.direct.source.python_direct_source_query import owns

        frame = _SOURCE_FRAME.get()
        if frame is None and form_field:
            from yadinassi.execution.direct.python_direct_form_objects import ACTIVE_EVENT
            event = ACTIVE_EVENT.get()
            if event is not None:
                from yadinassi.execution.direct.source.python_direct_source_forms import SourceFormBoundary
                if type(event) is SourceFormBoundary:
                    frame = event
        if type(self) is not SourceConstantQuery or frame is None or not owns(frame, self):
            raise BoundaryViolation('foreign source query')
        return frame

    def _bsl_value_execute(self):
        return self.read(self._direct_frame().vm)

    _bsl_proc_execute = _bsl_value_execute

    def _bsl_value_executebatch(self):
        return self.read(self._direct_frame().vm, batch=True)

    _bsl_proc_executebatch = _bsl_value_executebatch

    def _bsl_proc_setparameter(self, name, value):
        self._direct_frame()
        self.set_parameter(name, Decimal(value) if type(value) is int else value)

    def __getitem__(self, name):
        self._direct_frame(form_field=True)
        return super().__getitem__(name)

    def __setitem__(self, name, value):
        frame = self._direct_frame(form_field=True)
        if name.casefold() in ('temptablesmanager', 'менеджервременныхтаблиц') and value is not None:
            from .query_packages import BSLTempTablesManager
            from yadinassi.execution.direct.source.python_direct_source_query import owns
            if type(value) is not BSLTempTablesManager:
                raise TypeError('TempTablesManager required')
            owns(frame, value)
        self.set_member(name, value)

    def read(self, caller, *, batch=False):
        statements = syntax.execution_package(self._text)
        from .source_catalog_queries import has_catalog, has_source_inputs, read
        if has_catalog(statements) or has_source_inputs(self):
            return read(self, caller, statements, batch=batch)
        uses_constants = any(
            (node.temporary and node.catalog.casefold() in ('constants', 'константы'))
            for node in syntax.walk_nodes(statements) if type(node) in (syntax.Select, syntax.Source))
        if not uses_constants:
            # Preserve previously available in-memory/external-table Query behavior.
            # Its existing binder continues to reject unactivated DB sources.
            return BSLQuery.execute_batch(self) if batch else BSLQuery.execute(self)
        store = self._source_owner._store(caller)
        app = self._source_owner._application()
        if caller._scheduler.pending:
            raise ValueError('source constant queries require synchronous execution')
        if any(m.family == 'CommonAttribute' for m in app.source.metadata):
            raise ValueError('source constant query data separation unsupported')
        package_mode = (batch or len(statements) != 1 or self._temp_tables_manager is not None
                        or any(getattr(node, 'into', None) is not None or
                               (type(node) in (syntax.Select, syntax.Source) and node.external)
                               for node in syntax.walk_nodes(statements)))
        for node in syntax.walk_nodes(statements):
            target = node.name if type(node) is syntax.Destroy else getattr(node, 'into', None)
            if target is not None and target.casefold() in ('constants', 'константы'):
                raise ValueError('source Constants table name is reserved')
        query = statements[0]
        source_names = set()
        names = {}
        for arm in syntax.selects(statements):
            sources = (syntax.Source(arm.catalog, arm.source_alias, arm.section, arm.temporary,
                                      arm.external, arm.family, arm.period_boundary, arm.derived),
                       *(join.source for join in arm.joins))
            direct_aliases = set()
            for source in sources:
                if source.derived is not None:
                    continue
                if source.section is not None or not (source.temporary or source.external):
                    raise ValueError('only source Constants and in-memory query sources are supported')
                if source.external or source.catalog.casefold() not in ('constants', 'константы'):
                    package_mode = True
                    continue
                source_names.add(source.catalog.casefold())
                direct_aliases.add(source.alias.casefold())
            for node in _local_input_fields(arm):
                if len(node.parts) not in (1, 2):
                    raise ValueError('unknown source Constants query field qualifier')
                name = node.parts[-1]
                if len(node.parts) == 2 and node.parts[0].casefold() not in direct_aliases:
                    continue  # Derived names and invalid aliases are checked by the binder.
                if len(node.parts) == 1:
                    if not direct_aliases or not store._has_definition(name):
                        continue
                definition = store._definition_by_name(name)
                if definition.kind not in ('string', 'number', 'boolean', 'datetime'):
                    raise ValueError('source constant query supports only scalar fields: ' + name)
                names[name.casefold()] = definition
        if len(names) > 128:
            raise ValueError('source constant query field bound')
        definitions = tuple(names.values())
        columns = tuple(_Column(d.name, None, d.kind, d.qualifiers, explicit_alias=True) for d in definitions)
        if package_mode:
            return self._package(caller, statements, store, definitions, columns, batch)
        from .query_packages import _Table
        from .relational_queries import _Plan, snapshot_parameters
        from .query_sources import _UnionPlan
        # Bind and type-check all expressions before reading values. The same
        # closed plan later consumes precisely one immutable constants snapshot.
        translated = _translate(query)
        parameters = snapshot_parameters(dict(self._parameters))
        tables = {name: _Table(columns, ()) for name in source_names}
        plan_type = _UnionPlan if type(query) is syntax.Union else _Plan
        plan = plan_type(translated, self._catalogs, parameters, external_tables=tables)
        snapshot = store.get_many(tuple(d.name for d in definitions))
        frozen = _Table(columns, (tuple(snapshot[d.name.casefold()] for d in definitions),))
        for name in source_names:
            tables[name] = frozen
        self._source_owner._store(caller)
        return plan.execute()


    def _package(self, caller, statements, store, definitions, columns, batch):
        from .query_packages import execute_package
        from .queries import _description
        from yadinassi.collections.value_tables import BSLValueTable
        # Never let a missing user parameter accidentally address the injected
        # snapshot. Both declared and referenced names participate in selection.
        used = set(self._parameters)
        field_names = set()
        for node in syntax.walk_nodes(statements):
            if type(node) is syntax.Parameter:
                used.add(node.name.casefold())
            elif type(node) in (syntax.Select, syntax.Source) and node.external:
                used.add(node.catalog.casefold())
            elif type(node) is syntax.Field:
                field_names.add(node.parts[-1].casefold())
        parameter = _private_name(used, '__source_constants')
        table = BSLValueTable()
        for column in columns:
            table.columns.add(column.name, _description(column))
        if not columns:
            # External tables require at least one typed column; this inaccessible
            # carrier enables COUNT(*) without reading any undeclared constant.
            from yadinassi.types.type_descriptions import BSLTypeDescription
            table.columns.add(_private_name(field_names, '__source_row'), BSLTypeDescription('Boolean'))
        snapshot = store.get_many(tuple(d.name for d in definitions))
        row = table.add()
        for definition in definitions:
            row.set_member(definition.name, snapshot[definition.name.casefold()])
        if not columns:
            row.set_member(table.columns.items[0].name, True)
        parameters = dict(self._parameters)
        parameters[parameter] = table
        translated = _translate_package(statements, parameter)
        self._source_owner._store(caller)
        result = execute_package(translated, self._catalogs, parameters, self._temp_tables_manager)
        return result if batch else result.items[-1]


class SourceQueryCall:
    def __init__(self, query, batch=False):
        self.query, self.batch = query, batch

    def __call__(self, *values):
        raise ValueError('source query execution requires actual interpreter caller')

    def invoke(self, caller, values):
        if values:
            raise TypeError('Query.Execute takes no arguments')
        return self.query.read(caller, batch=self.batch)


def _local_input_fields(arm):
    """Input fields of one SELECT, excluding nested SELECTs and ORDER BY aliases."""
    aliases = {p.alias.casefold() for p in arm.projections}

    def walk(node):
        if type(node) in (syntax.Select, syntax.Union):
            return
        if type(node) is syntax.Field:
            yield node
        elif type(node) is syntax.Order:
            field = node.field
            # The query binder resolves an unqualified output alias before
            # source columns; its projection has already been visited.
            if type(field) is syntax.Field and len(field.parts) == 1 and field.parts[0].casefold() in aliases:
                return
            yield from walk(field)
        elif type(node) is tuple:
            for child in node:
                yield from walk(child)
        elif is_dataclass(node):
            for item in fields(node):
                yield from walk(getattr(node, item.name))
    for item in fields(arm):
        yield from walk(getattr(arm, item.name))


def _translate(node):
    if type(node) is tuple:
        return tuple(_translate(item) for item in node)
    if not is_dataclass(node):
        return node
    changes = {item.name:_translate(getattr(node,item.name)) for item in fields(node)}
    if type(node) in (syntax.Select, syntax.Source) and node.derived is None:
        changes.update(temporary=False, external=True)
    return replace(node, **changes)


def _private_name(used, prefix):
    name = prefix
    index = 0
    while name in used:
        index += 1
        name = prefix + str(index)
    return name


def _translate_package(node, parameter):
    if type(node) is tuple:
        return tuple(_translate_package(item, parameter) for item in node)
    if not is_dataclass(node):
        return node
    changes = {item.name:_translate_package(getattr(node,item.name), parameter) for item in fields(node)}
    if (type(node) in (syntax.Select, syntax.Source) and node.derived is None
            and node.temporary and node.catalog.casefold() in ('constants', 'константы')):
        changes.update(catalog=parameter, temporary=False, external=True)
    return replace(node, **changes)
