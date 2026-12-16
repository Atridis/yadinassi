"""Explicit experimental startup of admitted sources, without storage grants.

This is a source-host execution attempt, not an activation of arbitrary metadata.
Only reached modules are compiled. Unsupported platform services fail normally;
source admission and the existing database/profile path remain independent.
"""
from dataclasses import fields, is_dataclass
from functools import cached_property, partial
from types import MappingProxyType
from weakref import WeakKeyDictionary
import xml.etree.ElementTree as ET

from .configuration_source import ConfigurationSource
from .configuration_xml import MD
from .source_instances import SourceInstances
from yadinassi.types.errors import BSLError, BSLRuntimeError
from yadinassi.types.values import NULL
from yadinassi.text.strings import _bsl_nstr
from yadinassi.runtime import Interpreter
from yadinassi.collections.structures import BSLStructure
from yadinassi.syntax import ast
from yadinassi.syntax.parser import parse


def _decoded_common_module_properties(xml):
    # Cache decoding only, by immutable input. Every lookup still validates
    # current caller, current definition and all grants against current bytes.
    root = ET.fromstring(xml)
    node = root[0].find('{' + MD + '}Properties')
    return MappingProxyType({element.tag.rsplit('}', 1)[-1]: element.text
                             for element in node})


_COMMON_MODULE_PROPERTIES = WeakKeyDictionary()


def _common_module_properties(app, key, path):
    xml = app.files[path]
    if type(xml) is not bytes:
        return _decoded_common_module_properties(xml)
    latest = _COMMON_MODULE_PROPERTIES.setdefault(app, {})
    entry = latest.get(key)
    if entry is not None and entry[0] == xml:
        return entry[1]
    properties = _decoded_common_module_properties(xml)
    latest[key] = xml, properties
    return properties


class _SourceInterpreter(Interpreter):
    def __init__(self, application, *args, **kwargs):
        selected = kwargs.setdefault('compilation_profile', application.compilation_profile)
        if selected != application.compilation_profile:
            raise ValueError('source interpreter compilation profile mismatch')
        super().__init__(*args, output=kwargs.pop('output', application.output), **kwargs)
        self.application = application
        self._register_platform_function("NStr", application._nstr, "НСтр")
        self._register_platform_function("CurrentLanguage", application.current_language, "ТекущийЯзык")
        if application._locale_code is not None:
            self._register_platform_function("CurrentLocaleCode", application.current_locale_code,
                                             "ТекущийКодЛокализации")
        if application._session_zone is not None:
            from yadinassi.temporal.clocks import current_session_date
            self._register_platform_function("CurrentSessionDate",
                                             partial(current_session_date, application._session_zone),
                                             "ТекущаяДатаСеанса")
        from .common_templates import SourceTemplateCall
        self._register_platform_function("GetCommonTemplate", SourceTemplateCall(application.common_templates), "ПолучитьОбщийМакет")
        from yadinassi.application import temporary_storage as temporary
        for operation, english, russian in (
                (temporary.put_marker, 'PutToTempStorage', 'ПоместитьВоВременноеХранилище'),
                (temporary.get_marker, 'GetFromTempStorage', 'ПолучитьИзВременногоХранилища'),
                (temporary.delete_marker, 'DeleteFromTempStorage', 'УдалитьИзВременногоХранилища'),
                (temporary.recognize_marker, 'IsTempStorageURL', 'ЭтоАдресВременногоХранилища')):
            self._register_platform_function(english, temporary.SourceTemporaryCall(application.temporary_storage, operation),
                                   russian, returns_value=operation is not temporary.delete_marker)
        self._metadata._enumerations = application.enumerations
        self._source_reusable_runtime = application
        from yadinassi.application.source_system_info import SourceSystemInfoFactory
        self._register_platform_type('SystemInfo', SourceSystemInfoFactory(application), 'СистемнаяИнформация')
        from yadinassi.application.source_host_session import SourceSessionCall
        self._register_platform_function('GetCurrentInfoBaseSession', SourceSessionCall(application.host_session, True),
                               'ПолучитьТекущийСеансИнформационнойБазы')
        self._register_platform_function('InfoBaseConnectionString', SourceSessionCall(application.host_session, 'connection'),
                               'СтрокаСоединенияИнформационнойБазы')
        self._register_platform_function('CurrentRunMode', application.current_run_mode)
        self._register_platform_function('ТекущийРежимЗапуска', application.current_run_mode)
        self._register_platform_function('RefreshReusableValues', lambda: application.reusable_values.refresh(self),
                                         'ОбновитьПовторноИспользуемыеЗначения', returns_value=False)
        self._register_platform_function('SetSafeMode', lambda enabled: application.safe_mode.set(enabled),
                               'УстановитьБезопасныйРежим', returns_value=False)
        self._register_platform_function('SafeMode', lambda: application.safe_mode.get(), 'БезопасныйРежим')
        from yadinassi.db.source_transactions import SourceTransactionCall
        for operation, english, russian in (
                ('begin', 'BeginTransaction', 'НачатьТранзакцию'),
                ('commit', 'CommitTransaction', 'ЗафиксироватьТранзакцию'),
                ('rollback', 'RollbackTransaction', 'ОтменитьТранзакцию'),
                ('active', 'TransactionActive', 'ТранзакцияАктивна')):
            self._register_platform_function(english, SourceTransactionCall(application, operation),
                                   russian, returns_value=operation == 'active')
        self._direct_source_host_bindings = tuple(
            (registry, tuple((name, wrapper, wrapper.function, wrapper.name, wrapper.reference_parameters, wrapper.returns_value)
                             for name, wrapper in registry.items()))
            for registry in (self.functions, self.types))


    def _activation_interpreter(self):
        # A logical ServerCall must retain the admitted source environment,
        # not silently fall back to a standalone Interpreter. The base call
        # engine still owns packet copying and side/transaction/safe-mode gates.
        self.application.require_open()
        return _SourceInterpreter(self.application, output=self.output,
            encoding=self.encoding, native_target=self.native_target,
            compilation_profile=self.compilation_profile,
            family_owner=self._family_owner)

    def execute_program(self, program):
        from yadinassi.db.source_transactions import execution
        with execution(self.application), self.application.safe_mode.execution():
            from yadinassi.execution.direct.python_direct_source import execute
            return execute(self, program)

    def execute(self, text, source='<строка>'):
        return self.execute_program(parse(text, source, compilation_profile=self.compilation_profile))


    def _new_query(self, text=""):
        from yadinassi.db.query.source_constant_queries import SourceConstantQuery
        return SourceConstantQuery(self, self.application, text)


    # Configuration exports can hold live references to the variable.
    def set_variable(self, name, value):
        from yadinassi.execution.source_application_exports import variable
        reference = variable(self, name)
        if reference is not None:
            reference.set(value)
            return
        return super().set_variable(name, value)


# Exact supported source-host hooks. Subclasses and per-instance replacements
# remain outside direct admission; source scopes are not generic VM authority.
_DIRECT_SOURCE_ABI = tuple((name, getattr(_SourceInterpreter, name)) for name in (
    '__new__', '__init__',
    'set_variable',
    'execute', 'execute_program', '_activation_interpreter',
    '_new_query', '_new_temp_tables_manager', '_new_type_description'))


_DIRECT_SOURCE_FACTORY_ABI = tuple((name, getattr(Interpreter, name)) for name in (
    '__init__', 'register_function', 'register_type',
    '_register_platform_function', '_register_platform_type',
    '_register_function', '_register_type', '_record_platform_binding', '_bind_schema_scope'))

def _walk(value):
    if isinstance(value, ast.Node):
        yield value
    if is_dataclass(value):
        for field in fields(value):
            yield from _walk(getattr(value, field.name))
    elif isinstance(value, (tuple, list)):
        for item in value:
            yield from _walk(item)


class SourceApplication:
    """One explicit source-only startup attempt; no implicit database or UI."""

    def __init__(self, source, *, locale_code=None, session_timezone=None, output=print, compilation_profile='standalone', scratch_database=None, existing_scratch_database=None, compatibility_target=None, source_catalog_records=False, source_document_records=False, source_document_sections=False, allow_extensions=False):
        if type(source) is not ConfigurationSource:
            raise TypeError('admitted ConfigurationSource required')
        if locale_code is not None:
            from re import fullmatch
            if type(locale_code) is not str or not fullmatch(r'[a-z]{2}_[A-Z]{2}', locale_code):
                raise ValueError('source locale must have the form ll_CC (e.g. ru_RU)')
        self._locale_code = locale_code
        self._session_zone = None
        if session_timezone is not None:
            from yadinassi.temporal.timezones import load_iana_zone
            self._session_zone = load_iana_zone(session_timezone)
        from yadinassi.syntax.preprocessor import validate_compilation_profile
        compilation_profile = validate_compilation_profile(compilation_profile)
        from yadinassi.application.source_system_info import validate_target
        self.compatibility_target = validate_target(compatibility_target)
        from yadinassi.application.source_host_session import SourceHostSession
        self.host_session = SourceHostSession(self)
        from yadinassi.application.temporary_storage import SourceTemporaryStorage
        self.temporary_storage = SourceTemporaryStorage(self)
        self.source = source
        self.output = output
        self._compilation_profile = compilation_profile
        self.files = {item.path: item.content for item in source.files}
        from .configuration_source_metadata import SourceMetadataRoot
        self.metadata = SourceMetadataRoot(source)
        from yadinassi.db.metadata.source_references import SourceReferences
        self.references = SourceReferences(source, self.metadata)
        self.modules = {item.name.casefold(): item for item in source.metadata
                        if item.family == 'CommonModule'}
        from .configuration_source_enums import source_enum_definitions
        from yadinassi.db.metadata.enumerations import BSLEnumerations
        enum_definitions, unsupported_enums, _ = source_enum_definitions(source)
        self.enumerations = BSLEnumerations(enum_definitions, unsupported=unsupported_enums)
        from .source_extensions import SourceExtensions
        self.extensions = SourceExtensions(self)
        from yadinassi.formats.xml.source_xdto_packages import SourceXDTOPackages
        self.xdto = SourceXDTOPackages(self)
        from .common_templates import SourceCommonTemplates
        self.common_templates = SourceCommonTemplates(self)
        self._instances = SourceInstances()
        self._reuse_routines = {}
        self._direct_source_reuse_entries = {}
        self._global_exports = {}
        self.side = None
        self.state = 'prepared'
        self.interpreter = _SourceInterpreter(self, compilation_profile=compilation_profile,
                                              allow_extensions=allow_extensions)
        from .configuration_source_session import source_session_definitions
        from yadinassi.application.session_parameters import BSLSessionParameters
        definitions, unsupported = source_session_definitions(source)
        self.session_parameters = BSLSessionParameters(self, definitions,
            source_family=self.interpreter, unsupported=unsupported)
        from yadinassi.application.reusable_values import ApplicationReusableValues
        self.reusable_values = ApplicationReusableValues(self, source_family=self.interpreter)
        self._direct_source_reusable = (self.reusable_values, self.reusable_values._session,
                                        self.reusable_values._request_key)
        from yadinassi.execution.safe_mode import SourceSafeMode
        self.safe_mode = SourceSafeMode(self)
        if type(source_catalog_records) is not bool or type(source_document_records) is not bool or type(source_document_sections) is not bool:
            raise TypeError("source record profile flags require Boolean")
        self.constant_store = None
        if scratch_database is not None and existing_scratch_database is not None:
            raise ValueError('create and reopen scratch database are mutually exclusive')
        if scratch_database is not None or existing_scratch_database is not None:
            from yadinassi.db.metadata.source_constant_store import SourceConstantStore
            if source_catalog_records:
                from yadinassi.db.catalog.source_catalog_store import SourceCatalogStore
                SourceConstantStore = SourceCatalogStore
            if source_document_records:
                from yadinassi.db.document.source_document_store import SourceDocumentStore
                SourceConstantStore = SourceDocumentStore
            if source_document_sections:
                from yadinassi.db.document.source_document_section_store import SourceDocumentSectionStore
                SourceConstantStore = SourceDocumentSectionStore
            try:
                self.constant_store = (SourceConstantStore.create(scratch_database, source, enum_namespace=self.enumerations, reference_scope=self.references)
                                       if scratch_database is not None else
                                       SourceConstantStore.reopen(existing_scratch_database, source, enum_namespace=self.enumerations, reference_scope=self.references))
            except BaseException:
                self.close()
                raise
        self._record_module_exports = frozenset(
            name
            for family in ("catalog_definitions", "document_definitions")
            for definition in getattr(self.constant_store, family, {}).values()
            for name in definition.exported_methods
        )
        self._constant_module_exports = None
        self._session_owner = None
        self._session_handler = None

    def record_module_exports(self):
        """Index declared exports; never start or compile an unused value manager."""
        if self._constant_module_exports is None:
            from .source_global_declarations import exported_names
            from yadinassi.db.metadata.source_constant_managers import _STANDARD_METHODS
            names = set()
            for definition in getattr(self.constant_store, 'definitions', ()):
                path = 'Constants/' + definition.name + '/Ext/ValueManagerModule.bsl'
                content = self.files.get(path)
                if not content or not content.strip():
                    continue
                try:
                    names.update(name.casefold() for name in exported_names(
                        content, path, 'server', self.compilation_profile, common=False))
                except (BSLError, ValueError):
                    # Creating this manager still compiles its full module and
                    # reports the error then, as it does without any export call.
                    continue
            self._constant_module_exports = self._record_module_exports | (names - _STANDARD_METHODS)
        return self._constant_module_exports

    @property
    def compilation_profile(self):
        return self._compilation_profile

    def _program(self, path):
        program = parse(self.files.get(path, b'').decode('utf-8-sig'),
                        '<configuration:' + path + '>',
                        compilation_profile=self.compilation_profile)
        for node in _walk(program):
            if isinstance(node, ast.Import):
                raise BSLRuntimeError('Файловые импорты недоступны в загруженной конфигурации',
                                      node.token.source, node.token.line, node.token.column)
        return program

    def module(self, key, caller, *, global_call=False):
        self.require_open()
        caller._require_family()
        if (caller._family_owner is not self.interpreter
                or caller._scheduler is not self.interpreter._scheduler):
            raise ValueError('foreign source common-module caller')
        caller_side = caller.execution_context
        definition = self.modules[key]
        properties = _common_module_properties(self, key, definition.path)
        path = 'CommonModules/' + definition.name + '/Ext/Module.bsl'
        client = properties.get('ClientManagedApplication') == 'true'
        server = properties.get('Server') == 'true'
        crossing = (caller_side == 'client' and not client and server
                    and properties.get('ServerCall') == 'true' and not global_call)
        side = 'server' if crossing else caller_side
        # A reusable ServerCall module has one closed scalar contract on both
        # caller sides. Never let a same-side receiver bypass its admission.
        scalar_server_reuse = (properties.get('ServerCall') == 'true'
                               and properties.get('ReturnValuesReuse', 'DontUse') != 'DontUse')
        if scalar_server_reuse and (client or not server or global_call
                or properties.get('ClientOrdinaryApplication') == 'true'
                or properties.get('ExternalConnection') == 'true'):
            raise ValueError('source reusable ServerCall requires a server-only non-global module')
        if ((properties.get('Global') == 'true') != global_call
                or (global_call and properties.get('ReturnValuesReuse', 'DontUse') != 'DontUse')
                or properties.get('Privileged') == 'true'
                or properties.get('ClientManagedApplication' if side == 'client' else 'Server') != 'true'
                or properties.get('ReturnValuesReuse', 'DontUse') not in ('DontUse', 'DuringSession', 'DuringRequest')):
            raise ValueError('Режим общего модуля пока не поддержан при запуске источника: ' + definition.name)
        if path not in self.files:
            raise ValueError('Отсутствует исходный текст общего модуля: ' + path)
        instance_key = (key, side, global_call)
        if instance_key in self._instances:
            return self._instances[instance_key]._self_module
        child = _SourceInterpreter(self, family_owner=self.interpreter,
                                   compilation_profile=self.compilation_profile)
        try:
            from .configuration_modules import compile_module
            program = compile_module(self.files[path], path, side, common=True,
                                     compilation_profile=self.compilation_profile)
            if scalar_server_reuse and any(
                    not r.is_function or r.is_async
                    or any(not p.by_value or p.default is not None for p in r.parameters)
                    for r in program):
                raise ValueError('source ServerCall reuse requires explicit by-value scalar functions')
            child._logical_side = side
            child._direct_source_scalar_reuse = scalar_server_reuse
            child._application_exports_enabled = not global_call
            if any(not isinstance(node, ast.Routine) for node in program):
                raise ValueError('Общий модуль содержит неподдерживаемую инициализацию: ' + path)
            child.execute_program(program)
            reuse = properties.get('ReturnValuesReuse', 'DontUse')
            if reuse != 'DontUse':
                for routine in program:
                    if routine.is_async:
                        raise ValueError('Асинхронные повторно используемые модули пока не поддержаны')
                    self._reuse_routines[id(routine)] = (routine, child, definition.identity, reuse, scalar_server_reuse)
                    self._direct_source_reuse_entries[id(routine)] = self._reuse_routines[id(routine)]
                child._direct_source_reuse_seal = (definition, self.files[definition.path], self.files[path])
            from yadinassi.types.values import BSLType
            child._self_module._platform_type = BSLType.COMMON_MODULE
            child._self_module.ready = True
            self._instances[instance_key] = child
            return child._self_module
        except BaseException:
            child.close()
            raise

    def resolve_global(self, name, caller):
        """Discover real exported routines, without executing unrelated modules."""
        self.require_open()
        side = caller.execution_context
        if side not in self._global_exports:
            from .source_global_declarations import exported_names
            exports = {}
            for key, definition in self.modules.items():
                properties = _common_module_properties(self, key, definition.path)
                if (properties.get('Global') != 'true'
                        or properties.get('ClientManagedApplication' if side == 'client' else 'Server') != 'true'):
                    continue
                path = 'CommonModules/' + definition.name + '/Ext/Module.bsl'
                if path not in self.files:
                    raise ValueError('Missing global module source: ' + path)
                names = exported_names(self.files[path], path, side, self.compilation_profile)
                for exported in names:
                    exports.setdefault(exported.casefold(), []).append(key)
            self._global_exports[side] = exports
        candidates = self._global_exports[side].get(name.casefold(), [])
        if not candidates:
            from yadinassi.execution.source_application_exports import routine
            return routine(caller, name)
        if len(candidates) != 1:
            raise ValueError('Ambiguous global source routine: ' + name)
        receiver = self.module(candidates[0], caller, global_call=True)
        return receiver.routine(name), receiver.interpreter

    def require_manager_context(self, caller):
        """Source exports do not grant storage or client-side manager access."""
        self.require_open()
        caller._require_family()
        if (caller._family_owner is not self.interpreter
                or caller._scheduler is not self.interpreter._scheduler
                or caller.execution_context != 'server'
                or caller._scheduler._active_task is not None):
            raise ValueError('source manager modules require owning synchronous server context')

    def manager_module(self, family, name, caller):
        """Execute declared manager code, never synthesize storage operations."""
        self.require_manager_context(caller)
        definition = next((item for item in self.source.metadata
                           if item.family == family and item.name.casefold() == name.casefold()), None)
        if definition is None:
            raise ValueError('Unknown source manager: ' + family + '.' + name)
        key = ('manager', family, definition.name.casefold())
        if key in self._instances:
            return self._instances[key]._self_module
        path = definition.path[:-4] + '/Ext/ManagerModule.bsl'
        if path not in self.files:
            raise ValueError('Source manager module unavailable; storage operations are not activated: ' + path)
        from .configuration_modules import compile_module
        program = compile_module(self.files[path], path, 'server', common=False,
                                 compilation_profile=self.compilation_profile)
        if any(type(node) is not ast.Routine for node in program):
            raise ValueError('Source manager module initialization is not supported: ' + path)
        child = _SourceInterpreter(self, family_owner=self.interpreter,
                                   compilation_profile=self.compilation_profile)
        try:
            child._logical_side = 'server'
            child.execute_program(program)
            child._self_module.ready = True
            self._instances[key] = child
            return child._self_module
        except BaseException:
            child.close()
            raise

    @staticmethod
    def _event(owner, aliases, arguments=()):
        registry = owner.server_routines if owner.execution_context == 'server' else owner.routines
        routines = [registry[name] for name in aliases if name in registry]
        if not routines:
            return
        if len(routines) != 1:
            raise ValueError('Неоднозначный обработчик запуска: ' + '/'.join(aliases))
        routine = routines[0]
        if routine.is_function or routine.is_async or len(routine.parameters) > len(arguments):
            raise ValueError('Неподдерживаемая сигнатура обработчика: ' + routine.name)
        arguments = arguments[:len(routine.parameters)]
        if arguments and routine.parameters[0].by_value:
            raise ValueError('Параметр обработчика должен передаваться по ссылке: ' + routine.name)
        from yadinassi.execution.direct.python_direct_source import event
        return event(owner, routine, arguments)

    def start(self):
        if self.state != 'prepared':
            raise ValueError('Повторный запуск приложения недопустим')
        self.state = 'starting'
        try:
            # A session initializer is not silently skipped. It needs the same
            # configuration services as the application and fails on actual use.
            session_path = 'Ext/SessionModule.bsl'
            if self.files.get(session_path, b'').strip():
                session = _SourceInterpreter(self, family_owner=self.interpreter,
                                             compilation_profile=self.compilation_profile)
                self._instances['<session>'] = session
                session._logical_side = 'server'
                from .configuration_modules import compile_session_module
                program, self._session_handler = compile_session_module(
                    self.files[session_path], compilation_profile=self.compilation_profile,
                    allow_omitted_parameters=True)
                self._session_owner = session
                session.execute_program(program)
                handlers = ('sessionparameterssetting', 'установкапараметровсеанса')
                selected = next((session.server_routines[name] for name in handlers if name in session.server_routines), None)
                if selected:
                    session._context_stack.append('server')
                    try:
                        self._event(session, handlers, (ast.Literal(selected.token, None),))
                    finally:
                        session._context_stack.pop()
            path = 'Ext/ManagedApplicationModule.bsl'
            if path not in self.files:
                raise ValueError('Нет модуля управляемого приложения: ' + path)
            self.interpreter.execute_program(self._program(path))
            cancel = BSLStructure('Cancel', False)
            aliases = ('beforestart', 'передначаломработысистемы')
            selected = next((self.interpreter.routines[name] for name in aliases if name in self.interpreter.routines), None)
            if selected:
                self._event(self.interpreter, aliases, (ast.Attribute(selected.token,
                            ast.Literal(selected.token, cancel), 'Cancel'),))
            if type(cancel.get_member('Cancel')) is not bool:
                raise ValueError('Отказ запуска должен быть булевым значением')
            if cancel.get_member('Cancel'):
                self.close()
                self.state = 'cancelled'
                return False
            self._event(self.interpreter, ('onstart', 'приначалеработысистемы'))
            self.interpreter.ensure_complete()
            self.state = 'running'
            return True
        except BaseException:
            self.close()
            self.state = 'failed'
            raise

    def is_scalar_server_reuse(self, routine):
        entry = self._reuse_routines.get(id(routine))
        return entry is not None and entry[0] is routine and entry[4]

    def current_run_mode(self):
        """No managed/ordinary client is hosted by this headless source runner.

        This is the actual host context, not an emulated native client mode.
        The source host has no native ordinary/managed client mode, including when
        its optional supported-form renderer is attached.
        """
        self.require_open()
        return None

    def current_locale_code(self):
        return self._locale_code

    def current_language(self):
        return self.metadata.default_language()

    @cached_property
    def _default_language_code(self):
        language = self.metadata.default_language(optional=True)
        return None if language is None else language.get_member('LanguageCode')

    def _nstr(self, value, language=None):
        if language is None or language is NULL or (type(language) is str and not language):
            language = self._default_language_code
        return _bsl_nstr(value, language)

    def require_open(self):
        if self.state not in ('starting', 'running'):
            raise ValueError('source application is not running')

    def initialize_session_parameters(self, caller, names):
        self.session_parameters._authorize(caller)
        if self._session_handler is not None:
            routine = self._session_handler
            from yadinassi.execution.direct.python_direct_source import invoke,check_owner
            from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
            owner=self._session_owner
            if (type(routine) is not ast.Routine or type(owner) is not _SourceInterpreter
                    or owner.application is not self
                    or self._instances.get('<session>') is not owner
                    or owner.server_routines.get(routine.name.casefold()) is not routine
                    or routine.execution_context!='server' or routine.is_function
                    or routine.is_async or routine.is_dual or not routine.module_context
                    or len(routine.parameters)>1):
                raise BoundaryViolation('source session initializer binding changed')
            check_owner(owner)
            owner._context_stack.append('server');owner._module_context_stack.append(True)
            try:
                arguments=[]
                if routine.parameters:
                    if routine.parameters[0].by_value:
                        arguments.append(names)
                    else:
                        from yadinassi.execution.codegen.direct_collections import _Cell
                        arguments.append(_Cell(names))
                invoke(owner,routine,arguments)
            finally:
                owner._module_context_stack.pop();owner._context_stack.pop()
        return ()

    def close(self):
        _COMMON_MODULE_PROPERTIES.pop(self, None)
        try:
            if self.constant_store is not None:
                self.constant_store.close()
            self.temporary_storage.close()
            self.session_parameters.close()
            self.reusable_values.close()
            self.interpreter.close()
            self.state = 'closed'
        finally:
            from yadinassi.execution.direct.source.python_direct_source_xdto_local import release_application
            release_application(self)
            from yadinassi.execution.direct.source.python_direct_source_xdto_objects import release_application as release_xdto_objects
            release_xdto_objects(self)
            from yadinassi.execution.direct.source.python_direct_source_xdto_xml import release_application as release_xdto_xml
            release_xdto_xml(self)
            from yadinassi.execution.direct.source.python_direct_source_xdto_json import release_application as release_xdto_json
            release_xdto_json(self)


# Definition-time initializer identity for direct session-store admission.
_DIRECT_SOURCE_SESSION_INITIALIZER=SourceApplication.initialize_session_parameters
