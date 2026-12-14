"""Object and namespace behavior outside the ordinary Python value lane."""
from yadinassi.execution.direct.python_direct_error_info import BSLErrorInfo, _CategoryQuery
from yadinassi.syntax import ast as b
from yadinassi.types.values import NULL
from ..direct_python_ast import _node, attr, call, literal, name
from .direct_reference_lowering import SELF_NAMES
from . import direct_user_message_calls
from . import direct_member_omissions, direct_named_routine_call
import ast as p


def standalone_metadata_read(emit, key):
    # Without a DB, only a *read* of an unbound Metadata alias gets the
    # detached namespace. Ordinary assignments and local declarations win.
    bound = p.Compare(left=literal(key), ops=[p.In()], comparators=[name('_S')])
    return p.IfExp(test=bound, body=emit.var(key), orelse=emit.read_external(key))


def index(self,x):
    receiver,key=self.expr(x.object),self.expr(x.index)
    target=x.object
    while type(target) is b.Group:target=target.expression
    null_literal=type(target) is b.Literal and target.value is NULL
    if null_literal or self.meter_loops or self.source_dispatch or self.configuration_dispatch:
        return _node(call(call('_OwnedIndex',name('_C'),receiver),key),x.token)
    return _node(call('_ReadBracket',name('_C'),receiver,key),x.token)


def index_assignment(emit, target, value):
    receiver, key = emit.expr(target.object), emit.expr(target.index)
    if emit.meter_loops or emit.source_dispatch or emit.configuration_dispatch:
        return [p.Expr(value=call('_OwnedSetIndex',name('_C'),value,receiver,key))]
    operation = call('_WriteBracket', name('_C'), receiver, key, value)
    # A plain value does not run user code; the normal store reports Date
    # as unsupported. Preserve native operand order for computed RHS only.
    if type(value) not in (p.Name, p.Constant):
        emit.date_index_writes.append(operation)
    return [p.Expr(value=operation)]


def guard_dynamic_date_index_writes(emit):
    # Native 1C evaluates the index of an exact Date, then rejects before
    # evaluating the RHS. Add the guard after ordinary object specialization.
    for operation in emit.date_index_writes:
        if getattr(operation, 'bsl_non_date_target', False):
            continue
        receiver, value = operation.args[1], operation.args[3]
        slot = emit.temp()
        operation.args[1] = p.NamedExpr(target=name(slot, True), value=receiver)
        date = p.Compare(left=call('_ValueType', name(slot)), ops=[p.Is()],
                         comparators=[name('_DateIndexReceiver')])
        operation.args[3] = p.IfExp(test=date, body=call('_RejectDateIndexWrite'), orelse=value)


def field(emit, node):
    receiver = emit.expr(node.object)
    # Only the resolved language singleton is direct; a variable with the
    # same spelling, a write and a checked context keep their own behavior.
    if not getattr(receiver, 'bsl_direct_field_namespace', False):
        emit.uses_property_receiver = True
        receiver = call('_PropertyReceiver', name('_C'), receiver)
    if type(receiver) is p.Call and _field_name(receiver.func) == '_PropertyReceiver':
        key = node.name.casefold()
        receiver.bsl_passive_text = key in ('text', 'текст')
        receiver.bsl_query_field = key in ('text', 'текст', 'temptablesmanager', 'менеджервременныхтаблиц')
    return p.Subscript(value=receiver, slice=literal(node.name), ctx=p.Load())


def field_assignment(emit, node, value):
    emit.uses_property_receiver = True
    # Bind the receiver before evaluating RHS, as for other BSL lvalues.
    slot = emit.temp()
    receiver = call('_PropertyReceiver', name('_C'), emit.expr(node.object), write=literal(True), key=literal(node.name))
    key = node.name.casefold()
    if type(value) is p.Constant and type(value.value) is str and key in ('text', 'текст'):
        receiver.bsl_passive_text = receiver.bsl_query_field = True
    elif type(value) in (p.Name, p.Constant) and key in ('temptablesmanager', 'менеджервременныхтаблиц'):
        receiver.bsl_query_field = True
    target = p.Subscript(value=name(slot), slice=literal(node.name), ctx=p.Store())
    return [p.Assign(targets=[name(slot, True)], value=receiver),
            p.Assign(targets=[target], value=value)]


_ALIASES = {
    'найтипокоду': 'findbycode', 'получитьобъект': 'getobject', 'пустая': 'isempty',
    'получитьссылку': 'getref', 'найтипономеру': 'findbynumber', 'найтипонаименованию': 'findbydescription',
    'уникальныйидентификатор': 'uuid',
    'сообщить': 'message', 'установитьданные': 'setdata',
    'получитьфоновоезадание': 'getbackgroundjob',
    'установитьпараметр': 'setparameter', 'выполнить': 'execute', 'выполнитьпакет': 'executebatch',
    'выбрать': 'select', 'следующий': 'next',
    'установитьдействие': 'setaction', 'получитьдействие': 'getaction',
    'размер': 'size', 'существует': 'exists', 'этофайл': 'isfile', 'этокаталог': 'isdirectory',
    'перейти': 'seek', 'текущаяпозиция': 'currentposition', 'перевернуть': 'reverse',
    'установитьтолькочтение': 'setreadonly', 'установитьразмер': 'setsize', 'копироватьв': 'copyto',
    'получитьпотоктолькодлячтения': 'getreadonlystream', 'открытьпотокдлячтения': 'openstreamforread',
    'добавитьфайл': 'appendfile', 'записатьбайт': 'writebyte',
    'получитьсрез': 'getslice', 'соединить': 'concat', 'сброситьбуферы': 'flush',
    'закрытьиполучитьдвоичныеданные': 'closeandgetbinarydata', 'получитьдвоичныеданные': 'getbinarydata',
    'получитьбуфердвоичныхданных': 'getbinarydatabuffer', 'прочитатьбайт': 'readbyte',
    'прочитатьвбуфердвоичныхданных': 'readintobinarydatabuffer', 'исходныйпоток': 'sourcestream',
    'разделитьначастипо': 'splitinpartsof', 'записатьсимволы': 'writechars',
    'целевойпоток': 'targetstream',
    'записатьбуфердвоичныхданных': 'writebinarydatabuffer',
    'прочитатьцелое16': 'readint16', 'прочитатьцелое32': 'readint32', 'прочитатьцелое64': 'readint64',
    'записатьцелое16': 'writeint16', 'записатьцелое32': 'writeint32', 'записатьцелое64': 'writeint64',
    'извлечь': 'extract', 'извлечьвсе': 'extractall',
    'установитьтелоизстроки': 'setbodyfromstring',
    'установитьтелоиздвоичныхданных': 'setbodyfrombinarydata', 'установитьимяфайлатела': 'setbodyfilename',
    'получитьимяфайлатела': 'getbodyfilename', 'получитьтелокакстроку': 'getbodyasstring',
    'получитьтелокакдвоичныеданные': 'getbodyasbinarydata', 'получитьтелокакпоток': 'getbodyasstream',
    'вызватьhttpметод': 'callhttpmethod', 'отправитьдляобработки': 'post',
    'изменить': 'patch', 'получитьзаголовки': 'head',
    'порт': 'port', 'сервер': 'server', 'пользователь': 'user', 'пароль': 'password',
    'использоватьаутентификациюос': 'useosauthentication',
    'открыть': 'open', 'открытьпоток': 'openstream', 'открытьфайл': 'openfile',
    'прочитатьстроку': 'readline', 'записатьстроку': 'writeline',
    'прочитатьдо': 'readto', 'пропуститьдо': 'skipto', 'разделить': 'split', 'прочитатьсимволы': 'readchars',
    'пустой': 'isempty', 'выгрузить': 'unload', 'загрузить': 'load',
    'записать': 'write', 'этоновый': 'isnew', 'содержит': 'contains',
    'найтипотипу': 'findbytype', 'найтипополномуимени': 'findbyfullname', 'полноеимя': 'fullname',
    'пустаяссылка': 'emptyref', 'создатьэлемент': 'createitem',
    'создатьдокумент': 'createdocument',
    'создатьгруппу': 'createfolder', 'метаданные': 'metadata',
    'создатьменеджерзначения': 'createvaluemanager', 'создатьнабор': 'createset',
    'установитьссылкунового': 'setnewobjectref',
    'создатьменеджерзаписи': 'createrecordmanager', 'создатьнаборзаписей': 'createrecordset',
    'срезпоследних': 'slicelast', 'срезпервых': 'slicefirst', 'получитьпоследнее': 'getlast',
    'получитьпервое': 'getfirst', 'выбран': 'selected',
    'количество': 'count', 'вграница': 'ubound', 'добавить': 'add',
    'очистить': 'clear', 'получить': 'get', 'установить': 'set',
    'получитьгруппы': 'getgroups',
    'привестизначение': 'adjustvalue', 'скопироватьколонки': 'copycolumns',
    'содержиттип': 'containstype',
    'прочитатьxml': 'readxml',
    'записатьxml': 'writexml',
    'прочитатьjson': 'readjson',
    'записатьjson': 'writejson',
    'создать': 'create',
    'добавитьдочерний': 'appendchild', 'узелидентичен': 'issamenode',
    'получитьатрибут': 'getattribute', 'установитьатрибут': 'setattribute',
    'установитьсоответствиепространстваимен': 'setnamespacemapping',
    'тип': 'type', 'фабрика': 'factory', 'свойства': 'properties', 'владеющеесвойство': 'owningproperty',
    'установлено': 'isset', 'получитьсписок': 'getlist', 'получитьxdto': 'getxdto',
    'проверить': 'validate', 'сбросить': 'unset', 'этопотомок': 'isdescendant',
    'получитьтекст': 'gettext', 'количествострок': 'linecount', 'получитьстроку': 'getline',
    'установитьтекст': 'settext', 'добавитьстроку': 'addline',
    'вставитьстроку': 'insertline', 'заменитьстроку': 'replaceline', 'удалитьстроку': 'deleteline',
    'заполнитьзначения': 'fillvalues', 'загрузитьколонку': 'loadcolumn', 'свернуть': 'groupby',
    'установитьстроку': 'setstring', 'закрыть': 'close', 'количествоатрибутов': 'attributecount',
    'записатьначалоэлемента': 'writestartelement', 'записатьконецэлемента': 'writeendelement',
    'записатьатрибут': 'writeattribute', 'записатьтекст': 'writetext',
    'прочитатьатрибут': 'readattribute', 'первыйатрибут': 'firstattribute',
    'следующийатрибут': 'nextattribute', 'перейтиксодержимому': 'movetocontent',
    'записатьначалоатрибута': 'writestartattribute', 'записатьконецатрибута': 'writeendattribute',
    'записатьобъявлениеxml': 'writexmldeclaration', 'записатьсекциюcdata': 'writecdatasection',
    'записатькомментарий': 'writecomment', 'записатьинструкциюобработки': 'writeprocessinginstruction',
    'записатьсоответствиепространстваимен': 'writenamespacemapping', 'найтипрефикс': 'lookupprefix',
    'записатьбезобработки': 'writeraw', 'записатьтекущий': 'writecurrent',
    'записатьначаломассива': 'writestartarray', 'записатьконецмассива': 'writeendarray',
    'записатьзначение': 'writevalue', 'прочитать': 'read', 'пропустить': 'skip',
    'записатьначалообъекта': 'writestartobject', 'записатьконецобъекта': 'writeendobject',
    'записатьимясвойства': 'writepropertyname',
    'показатьвыборэлемента': 'showchooseitem',
    'индекс': 'indexof', 'найтипоидентификатору': 'findbyid',
    'найтипозначению': 'findbyvalue', 'получитьидентификатор': 'getid',
    'скопировать': 'copy', 'выгрузитьзначения': 'unloadvalues',
    'загрузитьзначения': 'loadvalues', 'сдвинуть': 'move',
    'заполнитьпометки': 'fillchecks', 'сортироватьпозначению': 'sortbyvalue',
    'сортироватьпопредставлению': 'sortbypresentation', 'владелец': 'owner', 'типы': 'types',
    'вставить': 'insert', 'удалить': 'delete', 'найти': 'find', 'найтистроки': 'findrows', 'выгрузитьколонку': 'unloadcolumn', 'итог': 'total', 'сортировать': 'sort', 'свойство': 'property',
}


def member_call(self, x, c, want_value):
    omitted = self.omissions(x.arguments)
    root = c.object
    while type(root) is b.Group:
        root = root.expression
    if (self.current_module and not self.owned and type(root) is b.Name
            and root.name.casefold() in SELF_NAMES
            and root.name.casefold() not in self.locals
            and root.name.casefold() not in self.module_declarations):
        options = {'require_value': literal(want_value), 'argument_count': literal(len(x.arguments))}
        if omitted:
            options['local_omissions'] = literal(True)
        bound = call(attr(name('_C'), 'resolve_public_module_call'), self.expr(root), literal(c.name), **options)
        return self.bound_call(bound, x.arguments, omitted, references=True)
    manager_export = direct_named_routine_call.lower_indexed_manager_export(self, root, c.name, x.arguments, omitted, want_value)
    if manager_export is not None:
        return manager_export
    qualifier = root
    while type(qualifier) in (b.Group, b.Attribute):
        qualifier = qualifier.expression if type(qualifier) is b.Group else qualifier.object
    if self.source_dispatch and type(qualifier) is b.Name and self.external(qualifier.name.casefold()):
        bound = call(attr(name('_C'), 'resolve_source_member'), self.expr(c.object), literal(c.name),
                     require_value=literal(want_value), argument_count=literal(len(x.arguments)),
                     allow_references=literal(True))
        return self.bound_call(bound, x.arguments, omitted, references=True, crossing=True, shapes=True)
    if (self.configuration_modules and type(root) is b.Name
            and (module := root.name.casefold()) in self.configuration_modules and self.external(module)):
        # Calls to declared modules are the command's real binding boundary.
        # Other member calls still go directly to the concrete Python methods.
        if self.source_scopes:
            bound = call(attr(name('_C'), 'resolve_source_member'), self.expr(root), literal(c.name),
                         require_value=literal(want_value), argument_count=literal(len(x.arguments)),
                         allow_references=literal(True))
            return self.bound_call(bound, x.arguments, omitted, references=True, crossing=True, shapes=True)
        bound = call(attr(name('_C'), 'resolve_configuration_member_call'), self.expr(root), literal(c.name),
                     require_value=literal(want_value), omitted=literal(tuple(omitted)),
                     argument_count=literal(len(x.arguments)), declared_module=literal(module))
        # The bound module already owns the omission positions; Python
        # receives None as a placeholder, not a second omission protocol.
        return call(bound, *(literal(None) if i in omitted else self.expr(arg)
                             for i, arg in enumerate(x.arguments)))
    if self.configuration_dispatch and not omitted:
        # Configuration metadata reads use scope-issued tokens, not ordinary
        # Python objects. Other methods are still emitted as concrete calls.
        declaration = root
        while type(declaration) in (b.Group, b.Attribute, b.Index, b.Call):
            if type(declaration) is b.Group:
                declaration = declaration.expression
            elif type(declaration) is b.Call:
                declaration = declaration.callee
            else:
                declaration = declaration.object
        if (type(declaration) is b.Name
                and declaration.name.casefold() in ('metadata', 'метаданные', 'enums', 'перечисления')
                and self.external(declaration.name.casefold())):
            bound = call(attr(name('_C'), 'bind_declaration_call'), self.expr(c.object), literal(c.name))
            return call(bound, *(self.expr(arg) for arg in x.arguments))
    if self.shadows:
        shadow = direct_named_routine_call.lower_shadowed_manager_export(
            self, root, c.name, x.arguments, omitted, want_value,
            lambda: _concrete_member_call(self, x, c, want_value, omitted))
        if shadow is not None:
            return shadow
    folded = c.name.casefold()
    if folded in self.record_module_exports:
        # Only names declared Export in this source configuration get a bind.
        # Ordinary receivers with the same spelling keep the normal Python call.
        receiver, bound = self.temp(), self.temp()
        record = p.NamedExpr(target=name(receiver, True), value=self.expr(c.object))
        binding = call(attr(name('_C'), 'bind_declared_record_export'), record, literal(folded),
                       literal(want_value), literal(len(x.arguments)))
        resolved = p.NamedExpr(target=name(bound, True), value=binding)
        return p.IfExp(test=p.Compare(left=resolved, ops=[p.IsNot()], comparators=[literal(None)]),
                       body=self.bound_call(name(bound), x.arguments, omitted, references=True),
                       orelse=_concrete_member_call(self, x, c, want_value, omitted, name(receiver)))
    return _concrete_member_call(self, x, c, want_value, omitted)


def _concrete_member_call(self, x, c, want_value, omitted, receiver_ast=None):
    def receiver_expr():
        return self.expr(c.object) if receiver_ast is None else receiver_ast

    folded = c.name.casefold()
    operation = _ALIASES.get(folded, folded)
    prefix = '_bsl_value_' if want_value else '_bsl_proc_'
    message = direct_user_message_calls.member(self, c.object, operation, x.arguments, want_value, omitted, receiver_ast=receiver_ast)
    if message is not None:
        return message
    if omitted:
        return direct_member_omissions.lower_omissions(self, c.object, x.arguments, omitted, prefix, operation, receiver_ast=receiver_ast)
    # Canonical error records store read-only snapshots. Direct attribute
    # lookup here can invoke a patched Python hook; see
    # test_snapshot_and_category_queries_do_not_call_python_hooks. Bind this
    # operation from the snapshot, and leave other receivers to Python.
    if (operation in ('iserrorofcategory', 'являетсяошибкойкатегории') and len(x.arguments) == 1
            and not (self.owned or self.source_dispatch or self.configuration_dispatch
                     or self.host_extensions or self.embedded_factory_methods)):
        slot = self.temp()
        receiver = p.NamedExpr(target=name(slot, True), value=receiver_expr())
        bound = p.IfExp(
            test=p.Compare(left=call('_ValueType', receiver), ops=[p.Is()],
                           comparators=[name('_ErrorSnapshotType')]),
            body=call('_BindErrorCategoryQuery', name(slot)),
            orelse=attr(name(slot), prefix + operation))
        return call(bound, self.expr(x.arguments[0]))
    if operation == 'showchooseitem':
        # An exact form-command entry point, not an ordinary list method.
        bound = call('_BindValueListChoice', name('_C'), receiver_expr(),
                     literal(len(x.arguments)), literal(want_value))
        return call(bound, *(self.expr(arg) for arg in x.arguments))
    receiver = direct_member_omissions.bind_receiver_arity(self, operation, receiver_expr(), len(x.arguments))
    if self.source_dispatch and (
            (x.arguments and operation in (
                'write', 'read', 'isnew', 'getobject', 'next', 'execute', 'executebatch',
                'clear', 'count'))
            or (len(x.arguments) != 1 and operation in ('get', 'delete'))):
        # Preserve source storage rejection before evaluating invalid actuals.
        receiver = call(attr(name('_C'), 'source_storage_call_receiver'), receiver,
                        literal(operation), literal(len(x.arguments)))
    if self.catalog_budget and not x.arguments:
        # BeforeWrite's references read through its existing writer view;
        # its tabular section is the candidate buffer, not a root receiver.
        if operation == 'getobject':
            return call(attr(name('_C'), 'preparation_read_object'), receiver)
        if operation == 'count':
            return call(attr(name('_C'), 'preparation_count'), receiver)
    if self.catalog_budget and operation == 'unloadcolumn' and len(x.arguments) == 1:
        return call(attr(name('_C'), 'preparation_unload_column'), receiver, self.expr(x.arguments[0]))
    property_output = operation == 'property' and len(x.arguments) == 2
    if property_output:
        slot = self.temp()
        receiver = p.NamedExpr(target=name(slot, True), value=receiver)
    # Add with supplied arguments is still a concrete method lookup. A source
    # section refuses that slot before Python starts evaluating the arguments.
    method = 'add_args' if self.source_dispatch and operation == 'add' and x.arguments else operation
    if operation in ('openstream', 'openfile'):
        method = operation + '_io'
    if self.embedded_factory_methods and not property_output:
        # Only interpreters with explicit factory registration lower this bind.
        registered = self.temp()
        bind_registered = call('_BindEmbeddedObject', name('_C'),
                               p.NamedExpr(target=name(registered, True), value=receiver),
                               literal(c.name), literal(prefix + method), literal(want_value))
        receiver = name(registered)
    else:
        bind_registered = None
    bound = attr(receiver, prefix + method)
    if bind_registered is not None:
        bound = p.BoolOp(op=p.Or(), values=[bind_registered, bound])
    if property_output:
        native = call('_OwnsPropertyOutput', name(slot))
        return call(bound, self.expr(x.arguments[0]), self.actual_address(x.arguments[1], native))
    return call(bound, *(self.expr(arg) for arg in x.arguments))


HELPERS = {'_BindErrorCategoryQuery': _CategoryQuery, '_ErrorSnapshotType': BSLErrorInfo}


def _native_field_factories(constructors):
    from yadinassi.collections.structures import BSLFixedStructure
    from yadinassi.collections.maps import BSLFixedMap
    from yadinassi.types.values import BSLFixedArray
    from yadinassi.collections.value_tables import BSLValueTable
    from yadinassi.formats.json.json_dates import BSLJSONSerializerSettings
    from yadinassi.formats.json.json_processing import BSLJSONWriterSettings
    from yadinassi.http.http_client import BSLHTTPRequest
    from yadinassi.streams.file_io import BSLFile
    from yadinassi.streams.binary_streams import BSLBinaryDataBuffer, BSLFileStream, BSLMemoryStream
    from yadinassi.streams.data_io import BSLDataReader, BSLDataWriter
    from yadinassi.types.type_descriptions import BSLTypeDescription
    from yadinassi.types.type_qualifiers import (
        BSLBinaryDataQualifiers, BSLDateQualifiers, BSLNumberQualifiers, BSLStringQualifiers,
    )
    from yadinassi.execution.direct.python_direct_fixed import SINGLE_ARGUMENT_CONSTRUCTORS
    from yadinassi.execution.direct.python_direct_plain_map import PlainFixedMap

    # These detached types already implement dot access in their string
    # subscription. Immutable properties keep the old early write rejection.
    from yadinassi.collections.value_lists import BSLValueList
    from yadinassi.db.query.queries import BSLQuery
    from yadinassi.db.query.source_constant_queries import SourceConstantQuery

    # For these types the object already implements its complete read
    # protocol. Stream reads still pass through their own open/authority
    # checks; the intermediate property receiver returned the same object.
    _PASSIVE_READ = (
        BSLFile, BSLJSONWriterSettings,
        BSLBinaryDataQualifiers, BSLDateQualifiers, BSLNumberQualifiers, BSLStringQualifiers,
    )
    _STREAM_READ = (BSLBinaryDataBuffer, BSLFileStream, BSLMemoryStream, BSLDataReader, BSLDataWriter)
    _WRITE = (BSLHTTPRequest, BSLJSONSerializerSettings)
    result = {'_Structure': 'structure', '_Array': 'array', '_EmptyArray': 'array',
              '_Map': 'map', '_MapFrom': 'map'}
    for name, factory in constructors.items():
        if any(factory is cls for cls in _WRITE):
            result[name] = 'field'
        elif any(factory is cls for cls in _STREAM_READ):
            result[name] = 'stream_read'
        elif any(factory is cls for cls in _PASSIVE_READ):
            result[name] = 'passive_read'
        elif factory is BSLTypeDescription:
            result[name] = 'read'
        elif factory is BSLFixedStructure:
            result[name] = 'fixed_structure'
        elif factory is BSLFixedArray or factory is SINGLE_ARGUMENT_CONSTRUCTORS.get(BSLFixedArray):
            result[name] = 'fixed_array'
        elif (factory is BSLFixedMap or factory is PlainFixedMap
              or factory is SINGLE_ARGUMENT_CONSTRUCTORS.get(BSLFixedMap)):
            result[name] = 'fixed_map'
        elif factory is BSLValueTable:
            result[name] = 'table'
        elif factory is BSLValueList:
            result[name] = 'list'
        elif factory is BSLQuery:
            result[name] = 'query'
        elif factory is SourceConstantQuery:
            result[name] = 'source_query'
    return result


def _field_name(node):
    return node.id if type(node) is p.Name else None


class _NativeFields(p.NodeTransformer):
    def __init__(self, constructors, *, checked_detached, embedded=False):
        self.checked_detached = checked_detached
        self.embedded = embedded
        self.constructors = constructors
        self.factories = _native_field_factories(constructors)
        if embedded:
            # Only self-contained storage whose own brackets already implement
            # the complete BSL protocol. Owned fields still need their boundary.
            detached = ('array', 'map', 'structure', 'fixed_array', 'fixed_map', 'fixed_structure', 'query',
                        'passive_read', 'stream_read')
            self.factories = {name: kind for name, kind in self.factories.items() if kind in detached}
        self.bound = {}

    def capability(self, node):
        if type(node) is p.Call:
            direct = self.factories.get(_field_name(node.func))
            if direct is not None:
                return direct
            if type(node.func) is p.Attribute:
                receiver = self.capability(node.func.value)
                if receiver == 'table' and node.func.attr in ('_bsl_value_add', '_bsl_value_get', 'get'):
                    return 'row'
                if receiver == 'list' and node.func.attr in ('_bsl_value_add', '_bsl_value_get'):
                    return 'item'
                if receiver == 'query' and node.func.attr == '_bsl_value_execute':
                    return 'query_result'
                if receiver == 'query_result' and node.func.attr == '_bsl_value_select':
                    return 'query_selection'
        if type(node) is p.Subscript:
            receiver = self.capability(node.value)
            if getattr(node, 'bsl_native_bracket', False):
                return {'table': 'row', 'list': 'item'}.get(receiver)
            if receiver == 'table' and type(node.slice) is p.Constant and type(node.slice.value) is str:
                if node.slice.value.casefold() in ('columns', 'колонки'):
                    return 'columns'
        return self.bound.get(_field_name(node))

    def field_receiver(self, node):
        if _field_name(node.func) != '_PropertyReceiver':
            return None
        receiver = node.args[1]
        capability = self.capability(receiver)
        if self.checked_detached:
            if capability == 'source_query' and getattr(node, 'bsl_query_field', False):
                # The object's subscript authorizes the current application.
                # The field marker is set for reads and for passive RHS only.
                return receiver
            if capability == 'structure' or (capability in ('fixed_structure', 'passive_read', 'stream_read') and not node.keywords):
                return receiver
            return None
        if capability == 'query' and getattr(node, 'bsl_passive_text', False):
            return receiver
        if capability in ('structure', 'field', 'row', 'item'):
            return receiver
        if capability in ('read', 'passive_read', 'stream_read', 'table', 'query_selection', 'fixed_structure') and not node.keywords:
            return receiver
        return None

    def preserves_bindings(self, node):
        if (_field_name(node.func) in self.factories
                or self.checked_detached and _field_name(node.func) == '_PublicNumber'):
            return True
        if type(node.func) is p.Attribute:
            receiver = self.capability(node.func.value)
            return ((receiver == 'structure' and node.func.attr in (
                         '_bsl_proc_insert','_bsl_proc_clear','_bsl_proc_delete','_bsl_value_count'))
                    or (receiver == 'columns' and node.func.attr in (
                         '_bsl_proc_add', '_bsl_proc_add_column_defaults', '_bsl_value_count'))
                    or (receiver in ('table', 'list') and node.func.attr in (
                         '_bsl_value_add', '_bsl_value_get', '_bsl_value_count', '_bsl_proc_add'))
                    or (receiver in ('map', 'array') and node.func.attr in (
                         '_bsl_proc_insert', '_bsl_proc_add', '_bsl_proc_set', '_bsl_value_get',
                         '_bsl_proc_clear', '_bsl_value_count'))
                    or (receiver, node.func.attr) in (
                        ('query','_bsl_value_execute'), ('query_result','_bsl_value_select'),
                        ('query_selection','_bsl_value_next'), ('query_selection','_bsl_proc_next')))
        return False

    def _detached_index(self, receiver, key, *, read=False):
        kind = self.capability(receiver)
        # Source-owned indexing excludes Python slices. Only emit the array
        # protocol where a generated scalar key is already known.
        return kind in ('map', 'structure') or (
            (kind == 'array' or read and kind == 'fixed_array')
            and type(key) is p.Constant and type(key.value) is int
        )

    def drop_stream_bindings(self):
        # The direct stream-field rule requires a still-current builtin
        # receiver. A raw Python operator can execute an injected operand's
        # hook, so only the stream shortcut is disabled after such an edge.
        self.bound = {key: kind for key, kind in self.bound.items() if kind != 'stream_read'}

    def visit_BinOp(self, node):
        self.generic_visit(node)
        if getattr(node, 'bsl_may_rebind', False):
            self.drop_stream_bindings()
        return node

    visit_Compare = visit_BinOp

    def visit_Call(self, node):
        if (self.checked_detached and type(node.func) is p.Call
                and _field_name(node.func.func) == '_OwnedIndex'
                and self._detached_index(node.func.args[1], node.args[0], read=True)):
            receiver, key = self.visit(node.func.args[1]), self.visit(node.args[0])
            return p.copy_location(p.Subscript(value=receiver, slice=key, ctx=p.Load()), node)
        self.generic_visit(node)
        if not self.checked_detached and _field_name(node.func) == '_freeze_map':
            from .direct_constructor_lowering import native_snapshot
            snapshot = native_snapshot(node, self.capability, self.constructors)
            if snapshot is not None:
                self.factories[snapshot.func.id] = 'fixed_map'
                return snapshot
        receiver = self.field_receiver(node)
        if receiver is not None:
            return receiver
        if not self.checked_detached and _field_name(node.func) == '_ReadBracket':
            receiver = self.capability(node.args[1])
            if receiver == 'table':
                # The table's string subscription is its member protocol
                # (Columns/Indexes), not its positional row protocol.
                # The same source brackets must not expose those fields.
                return p.copy_location(call(attr(node.args[1], 'get'), node.args[2]), node)
            if receiver not in ('array', 'map', 'structure', 'list',
                                'fixed_array', 'fixed_map', 'fixed_structure'):
                self.bound.clear()
                return node
            subscript = p.Subscript(value=node.args[1], slice=node.args[2], ctx=p.Load())
            subscript.bsl_native_bracket = True
            return p.copy_location(subscript, node)
        if not self.preserves_bindings(node):
            self.bound.clear()
        return node

    def visit_Expr(self, node):
        value = node.value
        if self.checked_detached:
            if (type(value) is p.Call and _field_name(value.func) == '_OwnedSetIndex'
                    and self._detached_index(value.args[2], value.args[3])
                    and all(type(arg) in (p.Name, p.Constant) for arg in value.args[1:])):
                _, actual, receiver, key = value.args
                return p.copy_location(p.Assign(
                    targets=[p.Subscript(value=receiver, slice=key, ctx=p.Store())], value=actual), node)
            return self.generic_visit(node)
        if (type(value) is p.Call and _field_name(value.func) == '_WriteBracket'
                and self.capability(value.args[1]) in ('array', 'map', 'structure')):
            _, receiver, key, actual = value.args
            value.bsl_non_date_target = True
            if all(type(arg) in (p.Name, p.Constant) for arg in (receiver, key, actual)):
                return p.copy_location(p.Assign(
                    targets=[p.Subscript(value=receiver, slice=key, ctx=p.Store())],
                    value=actual), node)
        return self.generic_visit(node)

    def visit_Assign(self, node):
        node.value = self.visit(node.value)
        capability = self.capability(node.value)
        for target in node.targets:
            self.visit(target)
            for leaf in p.walk(target):
                if type(leaf) is p.Name and isinstance(leaf.ctx, p.Store):
                    self.bound.pop(leaf.id, None)
        if len(node.targets) == 1 and capability is not None:
            name = _field_name(node.targets[0])
            if name is not None:
                self.bound[name] = capability
        return node

    def visit_If(self, node):
        node.test = self.visit(node.test)
        entry = self.bound.copy()
        node.body = self.block(node.body)
        completed = self.bound
        self.bound = entry
        node.orelse = self.block(node.orelse)
        self.bound = {name: capability for name, capability in completed.items()
                      if self.bound.get(name) is capability}
        return node

    def drop_repeated_bindings(self, parts):
        parts = tuple(parts)
        for child in parts:
            if type(child) is p.Name and isinstance(child.ctx, p.Store):
                self.bound.pop(child.id, None)
        if any(getattr(child, 'bsl_may_rebind', False) for child in parts):
            self.drop_stream_bindings()
        if any(type(child) is p.Call and not self.preserves_bindings(child)
               and self.field_receiver(child) is None
               and not (_field_name(child.func) in ('_ReadBracket', '_WriteBracket')
                        and self.capability(child.args[1]) in ('map','array','structure','table','list'))
               for child in parts):
            self.bound.clear()

    def visit_While(self, node):
        self.drop_repeated_bindings(p.walk(node))
        survivors = self.bound.copy()
        node.test = self.visit(node.test)
        node.body = self.block(node.body)
        self.bound = survivors  # A loop may not enter, or may break before a store.
        node.orelse = self.block(node.orelse)
        return node

    def visit_For(self, node):
        iterable = node.iter
        # In embedding, the established iterable operation selects the BSL
        # iterator even if Python has replaced a collection's __iter__.
        native = (not self.checked_detached and not self.embedded and type(iterable) is p.Call
                  and _field_name(iterable.func) == '_BSLIterable'
                  and self.capability(iterable.args[1]) in ('array', 'map', 'structure'))
        if not native:
            # A dynamic iterator may rebind a module slot.
            self.bound.clear()
            node.iter = self.visit(iterable)
            self.bound.clear()
        else:
            obj = self.visit(iterable.args[1])
            # A Map's Python mapping iterator yields keys; its BSL protocol
            # yields entries. Both belong to the object, not the dispatcher.
            node.iter = (call(attr(obj, 'bsl_entries')) if self.capability(obj) == 'map' else obj)
            self.drop_repeated_bindings(
                child for statement in (node.target, *node.body) for child in p.walk(statement)
            )
        survivors = self.bound.copy()
        node.body = self.block(node.body)
        self.bound = survivors
        node.orelse = self.block(node.orelse)
        return node

    def visit_Try(self, node):
        self.bound.clear()
        for block in (node.body, *(h.body for h in node.handlers), node.orelse, node.finalbody):
            block[:] = self.block(block)
            self.bound.clear()
        return node

    def visit_FunctionDef(self, node):
        outer, self.bound = self.bound, {}
        node.body = self.block(node.body)
        self.bound = outer
        return node

    def visit_NamedExpr(self, node):
        node.value = self.visit(node.value)
        self.bound.pop(_field_name(node.target), None)
        return node

    def block(self, statements):
        result = []
        for statement in statements:
            field_write = (type(statement) is p.Assign and len(statement.targets) == 1
                           and type(statement.value) is p.Call
                           and bool(statement.value.keywords)
                           and self.field_receiver(statement.value) is not None)
            statement = self.visit(statement)
            if field_write:
                statement.bsl_native_field_capture = True
            if (result and getattr(result[-1], 'bsl_native_field_capture', False)
                    and type(statement) is p.Assign and len(statement.targets) == 1
                    and type(statement.targets[0]) is p.Subscript
                    and type(statement.value) in (p.Name, p.Constant)):
                capture = result[-1]
                target = statement.targets[0]
                if (type(capture.value) is p.Name and _field_name(target.value) == _field_name(capture.targets[0])):
                    target.value = capture.value
                    result.pop()
            result.append(statement)
        return result


def lower_native_fields(fields, constructors, *, checked_detached=False, embedded=False):
    return _NativeFields(constructors, checked_detached=checked_detached, embedded=embedded).block(fields)
