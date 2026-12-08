"""Class and built-in construction rules, separate from ordinary calls."""

import ast as p

from yadinassi.execution.direct.python_direct import PythonDirectUnsupported
from yadinassi.syntax import ast as b
from ..direct_python_ast import attr, call, literal, name
from yadinassi.types.values import HostFunction


_NATIVE_CONSTRUCTORS = frozenset(('array','массив','map','соответствие','structure','структура'))
_VALUE_TYPE_NAMES = frozenset(('date','дата','sortdirection','направлениесортировки','promise','обещание'))
_NONCONSTRUCTIBLE = frozenset(('formdatacollection','данныеформыколлекция',
    'formdatacollectionitem','данныеформыэлементколлекции','formtable','таблицаформы',
    'collectionindex','индексколлекции','collectionindexes','индексыколлекции'))


def lower(self, x, want_value):
    if type(x) is b.DynamicNew:
        params=literal(None) if x.parameters is None else self.expr(x.parameters)
        return call('_Construct',name('_C'),self.expr(x.type_expression),params)
    if type(x) is b.New:
        key=x.name.casefold()
        if key in ('date','дата') and not x.arguments:
            return call('_Nonconstructible',literal(x.name),literal(True))
        if key in _NONCONSTRUCTIBLE or key in _VALUE_TYPE_NAMES and not x.arguments:
            return call('_Nonconstructible',literal(x.name))
        if (self.constructor_profile is not None and key not in _NATIVE_CONSTRUCTORS
                and key not in self.constructor_profile and key not in self.ordinary_constructors
                and key not in self.tree_constructors):
            raise PythonDirectUnsupported(
                f'constructor {x.name}; unavailable in this execution profile', token=x.token)
        if self.constructor_owner is not None:
            direct = _owned_constructor(self, x, key)
            if direct is not None:
                return direct
        if key in self.bound_constructors:return self.service_call('new:'+key,x.arguments,want_value)
        if key in ('callbackdescription', 'описаниеоповещения') and self.constructor_owner is None:
            return _static_callback_description(self, x, key)
        if (self.configuration_dispatch and key in ('uuid','уникальныйидентификатор')
                and all(type(arg) is b.Literal for arg in x.arguments)):
            from yadinassi.types.unique_identifiers import BSLUUID
            target = '_New_BSLUUID'
            self.constructor_bindings[target] = BSLUUID
            guard = call(attr(name('_C'), 'admit_uuid_constructor'), literal(key))
            return call(target, p.Starred(value=guard, ctx=p.Load()),
                        *(self.expr(arg) for arg in x.arguments))
        if key in ('array','массив','map','соответствие'):
            self.uses_native_collections = True
            if self.omissions(x.arguments):
                return call('_InvalidOmissions')
            if not x.arguments:
                return call('_EmptyArray') if key in ('array','массив') else call('_Map')
            actuals = [self.expr(arg) for arg in x.arguments]
            if key in ('array', 'массив'):
                return call('_Array', _dimensions=p.Tuple(elts=actuals, ctx=p.Load()))
            return call('_Map', *actuals, _copy_fixed=literal(True))
        if key in ('structure','структура'):
            if self.omissions(x.arguments):return call('_InvalidOmissions')
            self.uses_native_structure = True
            return call('_Structure',*(self.expr(arg) for arg in x.arguments))
        from yadinassi.execution.direct.python_direct_services import (
            ORDINARY_CONSTRUCTORS, builtin_binding, static_constructor, static_constructor_operation,
        )
        from yadinassi.db.query.queries import QUERY_CONSTRUCTOR_NAMES
        omitted = self.omissions(x.arguments)
        factory = static_constructor(key, len(x.arguments), has_omissions=bool(omitted),
                                     source_scope=self.source_dispatch)
        registry = self.direct_constructor_registry
        from yadinassi.streams.text_documents import BSLTextDocument
        if factory is BSLTextDocument and (self.host_extensions or self.source_dispatch):
            from yadinassi.execution.direct.source.python_direct_source_resources import admit_text_document
            target = '_New_BSLTextDocument'
            self.constructor_bindings[target] = factory
            self.constructor_bindings['_AdmitTextDocument'] = admit_text_document
            return call(target, p.Starred(value=call('_AdmitTextDocument', name('_C'), literal(key)), ctx=p.Load()))
        if factory is not None and registry is not None:
            if self.host_extensions:
                # Explicit Python callbacks can mutate a constructor entry
                # before or during argument evaluation; their admission is
                # different from an ordinary, closed BSL module.
                registered = registry.get(key)
                direct = (not self.python_functions and not self.embedded_factory_methods
                          and not self.import_roots and type(registered) is HostFunction
                          and registered.function is factory)
            else:
                binding = self.constructor_profile.get(key)
                direct = builtin_binding(registry.get(key), binding) and binding[1] is factory
            if direct:
                return _emit_class(self, x.arguments, omitted, factory, static_constructor_operation)
            if self.host_extensions:
                from yadinassi.execution.direct.python_direct_services import uses_detached_class
                if uses_detached_class(key, factory, len(x.arguments)):
                    return _emit_registered_class(self, x, key, omitted, factory)
        if registry is not None and key in ('httpconnection', 'httpсоединение'):
            result = _static_http_connection(self, x, key, omitted)
            if result is not None:
                return result
        if registry is not None and not omitted:
            archive = _static_zip_class(self, x, key)
            if archive is not None:
                return archive
        if registry is not None:
            stream = lower_static_stream(self, x, key, omitted, ORDINARY_CONSTRUCTORS.get(key))
            if stream is not None:
                return stream
            settings = _static_http_settings_class(self, x, key, omitted)
            if settings is not None:
                return settings
        if registry is not None or self.source_dispatch:
            storage = _static_storage_class(self, x, key, omitted)
            if storage is not None:
                return storage
        if self.source_dispatch:
            source_class = _source_owner_class(self, key, x.arguments)
            if source_class is not None:
                return source_class
            if key in QUERY_CONSTRUCTOR_NAMES and not omitted:
                from yadinassi.db.query.source_constant_queries import SourceConstantQuery
                if len(x.arguments) > 1:
                    return call('_InvalidCallArity', literal(x.name), literal('0 или 1'), literal(len(x.arguments)))
                context = name('_C')
                self.constructor_bindings['_New_SourceConstantQuery'] = SourceConstantQuery
                return call('_New_SourceConstantQuery', attr(context, 'vm'), attr(context, 'app'),
                            *(self.expr(arg) for arg in x.arguments))
            codec = _source_codec_class(key)
            if codec is not None:
                if x.arguments:
                    return call('_InvalidCallArity', literal(x.name), literal(0), literal(len(x.arguments)))
                concrete, admit, boundary_name = codec
                target = '_New_' + concrete.__name__
                self.constructor_bindings[target] = concrete
                self.constructor_bindings[boundary_name] = admit
                return call(target, _source_context=call(boundary_name, name('_C')))
        if self.source_dispatch and factory is not None:
            if _owns_detached_class(factory, len(x.arguments)):
                return _emit_class(self, x.arguments, omitted, factory, static_constructor_operation)
            if _registered_detached_source_class(factory):
                return _emit_registered_class(self, x, key, omitted, factory)
        if registry is not None and (self.plain_constructor_context or self.host_extensions):
            bound_class = _static_context_class(self, x, key, omitted)
            if bound_class is not None:
                return bound_class
        if self.plain_constructor_context:
            binding = self.constructor_profile.get(key)
            context = name('_C')
            if key in ORDINARY_CONSTRUCTORS:
                expected = ORDINARY_CONSTRUCTORS[key]
                if expected is None:
                    return call('_Nonconstructible', literal(x.name), literal(True))
                from yadinassi.streams.binary_streams import BSLMemoryStream
                if expected is BSLMemoryStream and not x.arguments:
                    from yadinassi.execution.direct.python_direct_zip_reader import memory_stream_owner
                    self.constructor_bindings['_New_BSLMemoryStream'] = BSLMemoryStream
                    self.constructor_bindings['_MemoryStreamOwner'] = memory_stream_owner
                    return call('_New_BSLMemoryStream', _zip_owner=call('_MemoryStreamOwner', context))
                target = literal(None)
                if expected is not None:
                    symbol = '_Constructor_' + expected.__name__
                    self.constructor_bindings[symbol] = expected
                    target = name(symbol)
                bound = call(attr(context, 'bind_registered_constructor'),
                             literal(key), target, literal(len(x.arguments)), optional=literal(bool(omitted)))
                # Callback descriptions may receive an imported module rather
                # than an ordinary evaluated value in their second slot.
                path = (self.import_path(x.arguments[1]) if self.import_roots and len(x.arguments) > 1
                        and key in ('callbackdescription', 'описаниеоповещения') else None)
                return self.bound_call(bound, x.arguments, omitted, callback=None if path is None else (1,path))
            if key in ('uuid', 'уникальныйидентификатор') and omitted:
                return call('_InvalidOmissions')
            if key in self.tree_constructors:
                if key not in ('valuetree', 'деревозначений'):
                    return call('_Nonconstructible', literal(x.name))
                if not omitted:
                    return call('_InvalidCallArity', literal(x.name), literal(0), literal(len(x.arguments)))
                return call('_InvalidOmissions')
            if binding is not None:
                # Preserve hard denial for explicitly unadmitted resources.
                return call(attr(context, 'unavailable_constructor'), literal(key))
        return self.service_call('new:'+key,x.arguments,want_value)


def _static_callback_description(emit, node, alias):
    from yadinassi.application.direct_callbacks import CallbackDescription
    from yadinassi.execution.direct.python_direct_callback import StaticCallbackAdmission

    args = node.arguments
    omitted = emit.omissions(args)
    context = name('_C')
    if emit.configuration_dispatch:
        from yadinassi.execution.direct.python_direct_callback import (
            ConfiguredCallbackAdmission, _ConfiguredCallback,
        )
        target, admit = '_New_ConfiguredCallback', '_AdmitConfiguredCallback'
        emit.constructor_bindings[target] = _ConfiguredCallback
        emit.constructor_bindings[admit] = ConfiguredCallbackAdmission
        admission = call(admit, context, literal(alias), literal(len(args)))
        actuals = [admission, *(literal(None) if i in omitted else emit.expr(arg)
                                for i, arg in enumerate(args))]
        return call(target, *actuals)
    emit.constructor_bindings['_New_CallbackDescription'] = CallbackDescription
    emit.constructor_bindings['_AdmitCallbackDescription'] = StaticCallbackAdmission
    admission = call('_AdmitCallbackDescription', context, literal(alias),
                     too_many_omissions=literal(bool(omitted) and len(args) > 5))
    actuals = []
    for i, arg in enumerate(args):
        imported = emit.import_path(arg) if i == 1 and emit.import_roots else None
        actuals.append(literal(None) if i in omitted else
                       call(attr(context, 'import_callback_module'), literal(imported))
                       if imported is not None else emit.expr(arg))
    actuals = call(attr(admission, 'arguments'), *actuals)
    return call('_New_CallbackDescription', p.Starred(value=actuals, ctx=p.Load()))


def _static_context_class(emit, node, key, omitted):
    from yadinassi.db.query.queries import BSLQuery, QUERY_CONSTRUCTOR_NAMES
    from yadinassi.db.query.query_packages import BSLTempTablesManager, TEMP_TABLE_MANAGER_NAMES
    from yadinassi.execution.direct import python_direct_user_messages as messages
    from yadinassi.execution.direct.python_direct_services import ContextConstructorAdmission
    from yadinassi.runtime import _DIRECT_QUERY_FACTORY_ABI

    args = node.arguments
    context = name('_C')
    vm = attr(context, 'vm')
    if key in QUERY_CONSTRUCTOR_NAMES:
        if omitted:
            return call('_InvalidOmissions')
        if len(args) > 1:
            return call('_InvalidCallArity', literal(node.name), literal('0 или 1'), literal(len(args)))
        target = '_New_BSLQuery'
        emit.constructor_bindings[target] = BSLQuery
        text = emit.expr(args[0]) if args else literal('')
        if emit.host_extensions:
            emit.constructor_bindings['_AdmitContextConstructor'] = ContextConstructorAdmission
            emit.constructor_bindings['_QueryRegistrationABI'] = _DIRECT_QUERY_FACTORY_ABI
            # Admission precedes the potentially effectful text. The actual
            # owner is obtained inside Query after the argument is evaluated.
            admission = call('_AdmitContextConstructor', context, literal(key), name('_QueryRegistrationABI'))
            return call(target, literal(None), _direct_admission=admission, text=text)
        return call(target, attr(vm, '_catalogs'), text,
                    attr(vm, '_documents'), attr(vm, '_information_registers'))
    if key in TEMP_TABLE_MANAGER_NAMES:
        if args:
            return call('_InvalidCallArity', literal(node.name), literal(0), literal(len(args)))
        target = '_New_BSLTempTablesManager'
        emit.constructor_bindings[target] = BSLTempTablesManager
        return call(target, attr(attr(vm, '_catalogs'), '_metadata'))
    if key in messages.NAMES:
        target = '_New_BSLUserMessage'
        emit.constructor_bindings[target] = messages.BSLUserMessage
        if emit.host_extensions:
            if omitted:
                return call('_InvalidOmissions')
            emit.constructor_bindings['_AdmitContextConstructor'] = ContextConstructorAdmission
            emit.constructor_bindings['_MessageRegistrationABI'] = messages._FACTORY
            emit.constructor_bindings['_MessageContextAfterArguments'] = messages.message_context_after_arguments
            admission = call('_AdmitContextConstructor', context, literal(key), name('_MessageRegistrationABI'))
            # Even invalid explicit operands run in embedding. A callback may
            # invalidate the registration before the arity error is reported.
            owner = call('_MessageContextAfterArguments', admission, *(emit.expr(arg) for arg in args))
            return call(target, owner)
        if args:
            return call('_InvalidCallArity', literal(node.name), literal(0), literal(len(args)))
        emit.constructor_bindings['_CheckedMessageContext'] = messages.message_context
        return call(target, call('_CheckedMessageContext', context))
    return None



def lower_static_stream(emit, node, alias, omitted, cls):
    from yadinassi.execution.direct.python_direct_services import STREAM_SIGNATURES, StreamContext
    from yadinassi.execution.direct.python_direct_zip_reader import canonical_constructor_wrapper
    from yadinassi.streams.binary_streams import BSLFileStream, BSLMemoryStream
    from yadinassi.streams.file_io import BSLBinaryData

    signature = STREAM_SIGNATURES.get(cls)
    if signature is None:
        return None
    required, options, tail_max = signature
    count = len(node.arguments)
    if not required <= count <= len(options) + tail_max:
        return None
    if any(i < required for i in omitted):
        return call('_InvalidOmissions')
    if not emit.host_extensions and cls is BSLMemoryStream and count == 0:
        # The ordinary empty stream already calls its class with its ZIP owner.
        return None
    if emit.host_extensions and not canonical_constructor_wrapper():
        # Explicit Python HostFunction instrumentation owns its own result.
        # test_custom_host_wrapper_operates_but_does_not_issue_zip_authority
        return None

    target = '_New_' + cls.__name__
    emit.constructor_bindings[target] = cls
    emit.constructor_bindings['_StreamContext'] = StreamContext
    context = call('_StreamContext', name('_C'), literal(alias), name(target),
                   file=literal(cls in (BSLBinaryData, BSLFileStream)),
                   zip_owner=literal(cls is BSLMemoryStream and not count))
    actuals = [literal(None) if i in omitted else emit.expr(arg) for i, arg in enumerate(node.arguments)]
    if cls is BSLBinaryData:
        temporary = emit.temp()
        context = p.NamedExpr(target=p.Name(id=temporary, ctx=p.Store()), value=context)
        actuals[0] = call(attr(name(temporary), 'binary_filename'), actuals[0])
    keywords = [p.keyword(arg='_direct_stream', value=context)]
    keywords.extend(p.keyword(arg=option, value=value) for option, value in zip(options, actuals))
    if len(actuals) > len(options):
        keywords.append(p.keyword(arg='_direct_tail',
                                  value=p.Tuple(elts=actuals[len(options):], ctx=p.Load())))
    return p.Call(func=name(target), args=[], keywords=keywords)



def _static_zip_class(emit, node, alias):
    from yadinassi.execution.direct import python_direct_zip_reader as zip_reader
    from yadinassi.streams.zip_archives import BSLZipFileReader
    factory = zip_reader.CONSTRUCTORS.get(alias)
    if factory is None:
        return None
    options = (('source', 'password') if factory is BSLZipFileReader else
               ('target', 'password', 'comment', 'method', 'level', 'encryption', 'encoding'))
    if len(node.arguments) > len(options):
        return None
    return _resource_class(emit, node, alias, factory, options, (),
                           '_direct_zip_context', '_ZIPContext', zip_reader.prepare_archive_context)


def _static_http_connection(emit, node, alias, omitted):
    from yadinassi.execution.direct.python_direct_http_security import ConnectionOptions
    from yadinassi.http.http_client import BSLHTTPConnection
    options = ('host', 'port', 'user', 'password', 'proxy', 'timeout',
               'secure_connection', 'use_os_authentication')
    if not 1 <= len(node.arguments) <= len(options):
        return None
    if 0 in omitted:
        return call('_InvalidOmissions')
    return _resource_class(emit, node, alias, BSLHTTPConnection, options, omitted,
                           '_connection_options', '_HTTPConnectionOptions', ConnectionOptions)


def _static_http_settings_class(emit, node, alias, omitted):
    from yadinassi.execution.direct import python_direct_http_security as http
    factory = http.CONSTRUCTORS.get(alias)
    if factory is None:
        return None
    if factory is http._TLS:
        options = ('client_certificate', 'certification_authority_certificates')
        if len(node.arguments) != 2 or tuple(omitted) not in ((), (0,)):
            return None
    elif factory is http._PROXY:
        options = ('default_proxy',)
        if omitted or len(node.arguments) > 1:
            return None
    else:
        options = ()
        if node.arguments:
            return None
    return _resource_class(emit, node, alias, factory, options, omitted,
                           '_direct_settings_context', '_HTTPSettingsContext', http.prepare_settings_context)


def _static_storage_class(emit, node, alias, omitted):
    if alias not in ('valuestorage', 'хранилищезначения'):
        return None
    from yadinassi.execution.direct import python_direct_value_storage as storage
    if emit.source_dispatch:
        if len(node.arguments) != 1 or omitted:
            return None
        return _resource_class(emit, node, alias, storage._STORAGE, ('value',), (),
                               '_direct_storage_context', '_SourceStorageContext',
                               storage.prepare_source_storage_context)
    if len(node.arguments) not in (1, 2) or tuple(omitted) not in ((), (1,)):
        return None
    return _resource_class(emit, node, alias, storage._STORAGE, ('value', 'compression'), omitted,
                           '_direct_storage_context', '_StorageContext', storage.prepare_storage_context)



def _resource_class(emit, node, alias, factory, options, omitted, context_keyword, admit_name, admit):
    target = '_New_' + factory.__name__
    emit.constructor_bindings[target] = factory
    emit.constructor_bindings[admit_name] = admit
    # Keyword evaluation order keeps admission before potentially effectful BSL
    # operands. The class gets that context, not a name-selected factory.
    keywords = [p.keyword(arg=context_keyword, value=call(
        admit_name, name('_C'), literal(alias), name(target)))]
    keywords.extend(p.keyword(arg=option, value=literal(None) if index in omitted else emit.expr(arg))
                    for index, (option, arg) in enumerate(zip(options, node.arguments)))
    return p.Call(func=name(target), args=[], keywords=keywords)


def _emit_class(emit, arguments, omitted, factory, constructor_operation):
    from yadinassi.collections.value_trees import BSLValueTree
    from yadinassi.types.values import BSLFixedArray
    if factory is BSLValueTree:
        from yadinassi.execution.direct.python_direct_value_tree import check_constructor_class
        emit.constructor_bindings['_New_BSLValueTree'] = BSLValueTree
        emit.constructor_bindings['_CheckValueTreeClass'] = check_constructor_class
        return p.Subscript(
            value=p.Tuple(elts=[call('_CheckValueTreeClass'), call('_New_BSLValueTree')], ctx=p.Load()),
            slice=literal(1), ctx=p.Load(),
        )
    if factory is BSLFixedArray and len(arguments) == 1:
        emit.constructor_bindings['_New_BSLFixedArray'] = BSLFixedArray
        return call('_New_BSLFixedArray', emit.expr(arguments[0]), _direct=literal(True))
    constructor = constructor_operation(factory, len(arguments))
    target = '_New_' + factory.__name__ if constructor is factory else '_' + constructor.__name__
    emit.constructor_bindings[target] = constructor
    return call(target, *(literal(None) if index in omitted else emit.expr(arg)
                          for index, arg in enumerate(arguments)))


def native_snapshot(node, capability, constructors):
    """An exact plain Map already has its own immutable Python class."""
    if (type(node.func) is p.Name and node.func.id == '_freeze_map'
            and len(node.args) == 1 and capability(node.args[0]) == 'map'):
        from yadinassi.execution.direct.python_direct_plain_map import PlainFixedMap
        target = '_New_PlainFixedMap'
        constructors[target] = PlainFixedMap
        return p.copy_location(call(target, node.args[0]), node)
    return None


def _emit_registered_class(emit, node, key, omitted, cls):
    from yadinassi.execution.direct.python_direct_services import StaticClassAdmission
    from yadinassi.types.values import BSLFixedArray
    target = '_New_' + cls.__name__
    emit.constructor_bindings[target] = cls
    emit.constructor_bindings['_AdmitStaticClass'] = StaticClassAdmission
    admission = call('_AdmitStaticClass', name('_C'), literal(key), name(target))
    args = [literal(None) if i in omitted else emit.expr(arg) for i, arg in enumerate(node.arguments)]
    actuals = call(attr(admission, 'arguments'), *args)
    options = {'_direct': literal(True)} if cls is BSLFixedArray else {}
    return call(target, p.Starred(value=actuals, ctx=p.Load()), **options)


def _registered_detached_source_class(cls):
    # Already available in source scopes. The object owns filesystem/network
    # effects at method boundaries; creating these handles does no I/O.
    from yadinassi.formats.json.json_dates import BSLJSONSerializerSettings
    from yadinassi.http.http_client import BSLHTTPRequest
    from yadinassi.streams.data_hashing import BSLDataHashing
    from yadinassi.streams.file_io import BSLFile
    from yadinassi.types.unique_identifiers import BSLUUID
    return cls in (BSLFile, BSLHTTPRequest, BSLJSONSerializerSettings, BSLDataHashing, BSLUUID)


def _owns_detached_class(factory, count):
    # Source scopes admit these self-contained values without file, borrowed
    # stream, or database authority. Initializing an unopened reader/writer
    # does not grant any of their later Open operations.
    from yadinassi.collections.value_lists import BSLValueList
    from yadinassi.collections.structures import BSLFixedStructure
    from yadinassi.types.values import BSLFixedArray
    from yadinassi.collections.value_tables import BSLValueTable
    from yadinassi.formats.json.json_processing import BSLJSONWriterSettings
    from yadinassi.streams.binary_streams import BSLBinaryDataBuffer, BSLMemoryStream
    from yadinassi.streams.file_io import BSLTextReader, BSLTextWriter
    from yadinassi.types.type_qualifiers import (
        BSLBinaryDataQualifiers, BSLDateQualifiers, BSLNumberQualifiers, BSLStringQualifiers,
    )
    return (
        count == 0 and factory in (BSLValueTable, BSLValueList, BSLMemoryStream, BSLTextReader, BSLTextWriter)
        or 1 <= count <= 2 and factory is BSLBinaryDataBuffer
        or count == 1 and factory is BSLFixedArray
        or factory is BSLFixedStructure
        or 0 <= count <= 2 and factory is BSLJSONWriterSettings
        or factory in (BSLBinaryDataQualifiers, BSLDateQualifiers,
                       BSLNumberQualifiers, BSLStringQualifiers)
    )


def _source_owner_class(emit, key, arguments):
    from yadinassi.execution.direct.source import python_direct_source_query as query
    if key in query.TYPE_DESCRIPTION_NAMES:
        if len(arguments) > 7:
            return call('_InvalidCallArity', literal(key), literal('0–7'), literal(len(arguments)))
        target, admission = '_New_BSLTypeDescription', '_SourceDescriptionArguments'
        emit.constructor_bindings[target] = query.BSLTypeDescription
        emit.constructor_bindings[admission] = query.SourceDescriptionArguments
        omitted = emit.omissions(arguments)
        values = [literal(None) if i in omitted else emit.expr(arg) for i, arg in enumerate(arguments)]
        prepare = call(attr(call(admission, name('_C'), literal(key)), 'arguments'), *values)
        return call(target, p.Starred(value=prepare, ctx=p.Load()))
    if arguments:
        return None
    from yadinassi.execution.direct.source import (
        python_direct_source_host_info as info, python_direct_source_xdto_local as xdto,
    )
    if key in info.CONSTRUCTORS:
        target, admit = '_New_SourceSystemInfo', '_SourceSystemInfoApplication'
        emit.constructor_bindings[target] = info.SourceSystemInfo
        emit.constructor_bindings[admit] = info.system_info_application
        return call(target, call(admit, name('_C'), literal(key)))
    if key in xdto.CONSTRUCTOR_NAMES:
        target, admit = '_New_BSLXDTOFactory', '_LocalXDTOContext'
        emit.constructor_bindings[target] = xdto._FACTORY
        emit.constructor_bindings[admit] = xdto.LocalFactoryContext
        return call(target, _source_local=call(admit, name('_C'), literal(key)))

    from yadinassi.db.query.query_packages import BSLTempTablesManager, TEMP_TABLE_MANAGER_NAMES
    if key in TEMP_TABLE_MANAGER_NAMES:
        from yadinassi.execution.direct.source.python_direct_source_query import temp_tables_metadata
        target, owner = '_New_BSLTempTablesManager', '_SourceTempTablesMetadata'
        emit.constructor_bindings[target] = BSLTempTablesManager
        emit.constructor_bindings[owner] = temp_tables_metadata
        return call(target, call(owner, name('_C'), literal(key)))
    return None


def _source_codec_class(key):
    from yadinassi.execution.direct.source import (
        python_direct_source_xdto_json as json, python_direct_source_xdto_xml as xml,
    )
    for bridge, name in ((json, '_BeforeSourceJSON'), (xml, '_BeforeSourceXML')):
        if key in bridge._READ_NAMES:
            return bridge._READER, bridge.source_codec_context, name
        if key in bridge._WRITE_NAMES:
            return bridge._WRITER, bridge.source_codec_context, name
    return None


def _owned_constructor(emit, node, key):
    """Direct Python classes at the three distinct managed lifetimes."""
    from yadinassi.db.query.queries import BSLQuery, QUERY_CONSTRUCTOR_NAMES
    from yadinassi.db.query.query_packages import BSLTempTablesManager, TEMP_TABLE_MANAGER_NAMES

    args = node.arguments
    context = name('_C')
    if emit.constructor_owner == 'before_write':
        if key == 'сообщениепользователю' and not args:
            from yadinassi.execution.direct.python_direct_catalog_preparation import _PreparationMessage
            emit.constructor_bindings['_New_PreparationMessage'] = _PreparationMessage
            return call('_New_PreparationMessage', context)
        if key in QUERY_CONSTRUCTOR_NAMES and len(args) == 1 and not emit.omissions(args):
            from yadinassi.execution.direct.python_direct_catalog_reference_query import ReferenceQuery
            emit.constructor_bindings['_New_ReferenceQuery'] = ReferenceQuery
            return call('_New_ReferenceQuery', emit.expr(args[0]), boundary=context)
    if emit.constructor_owner == 'posting':
        vm = attr(context, 'vm')
        if key in QUERY_CONSTRUCTOR_NAMES and len(args) <= 1 and not emit.omissions(args):
            emit.constructor_bindings['_New_BSLQuery'] = BSLQuery
            return call('_New_BSLQuery', attr(vm, '_catalogs'),
                        emit.expr(args[0]) if args else literal(''), attr(vm, '_documents'),
                        attr(vm, '_information_registers'), _posting=context)
        if key in TEMP_TABLE_MANAGER_NAMES and not args:
            emit.constructor_bindings['_New_BSLTempTablesManager'] = BSLTempTablesManager
            return call('_New_BSLTempTablesManager', attr(attr(vm, '_catalogs'), '_metadata'), _posting=context)
    if emit.constructor_owner == 'form':
        from yadinassi.execution.direct.python_direct_user_messages import NAMES as message_names
        if key in message_names and not args:
            from yadinassi.application.user_messages import BSLUserMessage
            emit.constructor_bindings['_New_BSLUserMessage'] = BSLUserMessage
            return call('_New_BSLUserMessage', attr(attr(context, 'vm'), 'user_messages'))
        from yadinassi.execution.direct.python_direct_services import TYPE_QUALIFIER_CONSTRUCTORS
        from yadinassi.execution.direct.python_direct_names import VALUE_LIST_CONSTRUCTOR_ALIASES
        from yadinassi.collections.value_lists import BSLValueList

        factory = TYPE_QUALIFIER_CONSTRUCTORS.get(key)
        if key in VALUE_LIST_CONSTRUCTOR_ALIASES:
            if args:
                return None
            factory = BSLValueList
        from yadinassi.types.type_descriptions import BSLTypeDescription
        from yadinassi.forms.form_model import BSLFormAttribute
        if key in ('typedescription', 'описаниетипов'):
            factory = BSLTypeDescription
        if key in ('formattribute', 'реквизитформы'):
            factory = BSLFormAttribute
        if factory is not None and not emit.omissions(args):
            target = '_New_' + factory.__name__
            emit.constructor_bindings[target] = factory
            guard = call(attr(context, 'admit_detached_constructor'), literal(key), name(target))
            extras = {'_form_session': attr(context, 'session')} if factory is BSLFormAttribute else {}
            return call(target, p.Starred(value=guard, ctx=p.Load()), *(emit.expr(arg) for arg in args), **extras)
    return None
