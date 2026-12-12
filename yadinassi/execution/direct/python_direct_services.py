"""Finite canonical constructors for direct JSON, regex and HTTP/file protocols."""
from yadinassi.formats.xml.dom_io import BSLDOMBuilder, BSLDOMWriter
from yadinassi.formats.xml.dom_nodes import BSLDOMDocument
from yadinassi.formats.xml.dom_xpath import BSLDOMNamespaceResolver
from yadinassi.formats.xml.xml_io import BSLXMLReader, BSLXMLReaderSettings
from yadinassi.formats.xml.xml_writer import BSLXMLWriter, BSLXMLWriterSettings
from yadinassi.streams.file_io import (
    BSLFile, BSLBinaryData, BSLTextReader, BSLTextWriter, binary_from_string, find_files, temp_file_name,
    create_directory, copy_file, move_file, delete_files,
)
from yadinassi.streams.text_documents import BSLTextDocument
from . import python_direct_zip_reader as zip_reader
from . import python_direct_http_security as http_security
from .source import python_direct_source_resources as text_resources
from yadinassi.formats.storage.value_storage import BSLValueStorage
from yadinassi.streams.data_compression import BSLDeflation
from yadinassi.http.http_client import BSLHTTPConnection, BSLHTTPRequest
from yadinassi.streams.binary_streams import BSLBinaryDataBuffer, BSLMemoryStream, BSLFileStream
from yadinassi.streams.data_io import BSLDataReader, BSLDataWriter
from yadinassi.streams.data_hashing import BSLDataHashing
from yadinassi.formats.json.json_dates import BSLJSONSerializerSettings
from yadinassi.formats.json.json_processing import BSLJSONReader, BSLJSONWriter, BSLJSONWriterSettings, read_json, write_json, JSON_LINE_BREAKS
from . import python_direct_json_memory as json_memory
from yadinassi.types.unique_identifiers import BSLUUID
from yadinassi.types.values import HostFunction, BSLFixedArray, NULL, _DIRECT_TO_STRING_ABI
from yadinassi.db.query.query_packages import BSLTempTablesManager, TEMP_TABLE_MANAGER_NAMES
from yadinassi.db.query.queries import QUERY_CONSTRUCTOR_SERVICES
from yadinassi.collections.structures import BSLFixedStructure
from yadinassi.collections.maps import BSLFixedMap
from . import python_direct_fixed as fixed
from .python_direct_plain_array import PlainArray
from .python_direct_plain_map import PlainMap, _DIRECT_FIXED_MAP_STORAGE
from yadinassi.collections.plain_value_list import PlainValueList, PlainValueListItem
from yadinassi.types.type_descriptions import BSLTypeDescription
from yadinassi.collections.value_trees import BSLValueTree
from yadinassi.collections.value_tables import BSLValueTable
from yadinassi.collections.value_lists import BSLValueList
from yadinassi.types.type_qualifiers import BSLNumberQualifiers, BSLStringQualifiers, BSLDateQualifiers, BSLBinaryDataQualifiers
from yadinassi.formats.regex import regex_functions
from yadinassi.text import strings
from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation, _SCALAR_TYPE_IDS

from contextlib import contextmanager
from yadinassi.execution.codegen.direct_collections import _DIRECT_MAP_ENTRY_TYPE as _CanonicalMapEntry, _TypedMap as _DirectMapType
from yadinassi.execution.codegen.direct_structure import _DirectStructure as _DirectStructureType
from yadinassi.types.type_values import _DIRECT_TYPE_OF_ABI
from yadinassi.types.value_checks import _DIRECT_VALUE_IS_FILLED_ABI
from yadinassi.formats.storage.serialization import _DIRECT_VALUE_TO_STRING_ABI, _direct_value_to_string_internal
from yadinassi.runtime import _eval_marker
from . import python_direct_user_messages as user_messages
from yadinassi.application.callbacks import callback_description_marker, run_callback_marker
from . import python_direct_callback as callbacks
from .python_direct_names import VALUE_LIST_CONSTRUCTOR_ALIASES
from yadinassi.application.direct_callbacks import CallbackDescription as _CallbackDescription, construct as _new_callback, read as _callback_read

from .python_direct_numeric_calls import BIT_IMPLEMENTATIONS as _BIT_IMPLEMENTATIONS
from .python_direct_text_calls import native_presentation
from .python_direct_numbers import public_number

_FILE_EFFECTS = frozenset(map(id, (
    find_files, temp_file_name, create_directory, copy_file, move_file, delete_files,
)))

_FILE_CONSTRUCTORS = (BSLBinaryData, BSLFileStream)
_FILE_OR_BORROWED_STREAM_CONSTRUCTORS = (BSLTextReader, BSLTextWriter, BSLDataReader, BSLDataWriter)
_STREAM_CONSTRUCTORS = (*_FILE_CONSTRUCTORS, *_FILE_OR_BORROWED_STREAM_CONSTRUCTORS, BSLMemoryStream)
STREAM_SIGNATURES = {
    BSLBinaryData: (1, ('filename',), 0),
    BSLFileStream: (2, ('filename', 'mode', 'access', 'buffer_size'), 0),
    BSLTextReader: (0, ('filename', 'encoding', 'splitter', 'convertible', 'exclusive'), 0),
    BSLTextWriter: (0, ('filename', 'encoding', 'splitter', 'append', 'convertible'), 0),
    BSLDataReader: (1, ('source', 'encoding', 'order', 'splitter', 'convert'), 0),
    BSLDataWriter: (1, ('target', 'encoding', 'order', 'splitter'), 3),
    BSLMemoryStream: (0, ('source',), 0),
}
_STREAM_CONSTRUCTOR_COUNTS = {
    cls: (required, len(options) + tail_max) for cls, (required, options, tail_max) in STREAM_SIGNATURES.items()
    if cls is not BSLBinaryData
}


_REGEX_IMPLEMENTATIONS=tuple(regex_functions.FUNCTIONS)
_REGEX_IDENTITIES=frozenset(map(id,_REGEX_IMPLEMENTATIONS))

_TYPE_QUALIFIER_FAMILIES = (
    (('numberqualifiers','квалификаторычисла'),BSLNumberQualifiers),
    (('stringqualifiers','квалификаторыстроки'),BSLStringQualifiers),
    (('datequalifiers','квалификаторыдаты'),BSLDateQualifiers),
    (('binarydataqualifiers','квалификаторыдвоичныхданных'),BSLBinaryDataQualifiers),
)
TYPE_QUALIFIER_CONSTRUCTORS = {
    alias: factory for aliases,factory in _TYPE_QUALIFIER_FAMILIES for alias in aliases
}

CONSTRUCTORS = {
    alias: factory for aliases,factory in (
        (user_messages.NAMES,user_messages._FACTORY),
        (('callbackdescription','описаниеоповещения'),callback_description_marker),
        (('fixedmap','фиксированноесоответствие'),BSLFixedMap),
        (('fixedarray','фиксированныймассив'),BSLFixedArray),
        (('fixedstructure','фиксированнаяструктура'),BSLFixedStructure),
        (VALUE_LIST_CONSTRUCTOR_ALIASES,BSLValueList),
        (('valuelistitem','элементсписказначений'),None),
        (('valuetable','таблицазначений'),BSLValueTable),
        (('valuetablerow','строкатаблицызначений'),None),
        (('valuetablecolumn','колонкатаблицызначений'),None),
        (('valuetablecolumncollection','коллекцияколоноктаблицызначений'),None),
        (('typedescription','описаниетипов'),BSLTypeDescription),
        (TEMP_TABLE_MANAGER_NAMES,BSLTempTablesManager),
        *_TYPE_QUALIFIER_FAMILIES,
        (('textdocument','текстовыйдокумент'),BSLTextDocument),
        (('file','файл'),BSLFile),
        (('binarydata','двоичныеданные'),BSLBinaryData),
        (('binarydatabuffer','буфердвоичныхданных'),BSLBinaryDataBuffer),
        (('httpconnection','httpсоединение'),BSLHTTPConnection),
        (('httprequest','httpзапрос'),BSLHTTPRequest),
        (('dombuilder','построительdom'),BSLDOMBuilder),
        (('domwriter','записьdom'),BSLDOMWriter),
        (('domdocument','документdom'),BSLDOMDocument),
        (('domnamespaceresolver','разыменователь пространств имен dom xpath'),BSLDOMNamespaceResolver),
        (('xmlreader','чтениеxml'),BSLXMLReader),
        (('xmlwriter','записьxml'),BSLXMLWriter),
        (('xmlreadersettings','параметрычтенияxml'),BSLXMLReaderSettings),
        (('xmlwritersettings','параметрызаписиxml'),BSLXMLWriterSettings),
        (('jsonreader','чтениеjson'),BSLJSONReader),
        (('jsonwriter','записьjson'),BSLJSONWriter),
        (('jsonwritersettings','параметрызаписиjson'),BSLJSONWriterSettings),
        (('collectionindexes','индексыколлекции'),None),
        (('collectionindex','индексколлекции'),None),
        (('searchdirection','направлениепоиска'),None),
        (('resultofsearchbyregularexpression','результатпоискапорегулярномувыражению'),None),
        (('resultofsearchbyregularexpressiongroup','группарезультатапоискапорегулярномувыражению'),None),
    ) for alias in aliases
}

# Source/NoContext/Forms consume CONSTRUCTORS plus their own declarations.
# They do not inherit ordinary stream, compression or unrestricted Get contracts.
ORDINARY_CONSTRUCTORS = {
    **CONSTRUCTORS,
    'textreader': BSLTextReader, 'чтениетекста': BSLTextReader,
    'textwriter': BSLTextWriter, 'записьтекста': BSLTextWriter,
    'memorystream': BSLMemoryStream, 'потоквпамяти': BSLMemoryStream,
    'filestream': BSLFileStream, 'файловыйпоток': BSLFileStream,
    'datareader': BSLDataReader, 'чтениеданных': BSLDataReader,
    'datawriter': BSLDataWriter, 'записьданных': BSLDataWriter,
    'readdataresult': None, 'результатчтенияданных': None,
    'datahashing': BSLDataHashing, 'хешированиеданных': BSLDataHashing,
    'hashfunction': None, 'хешфункция': None,
    'jsonserializersettings': BSLJSONSerializerSettings,
    'настройкисериализацииjson': BSLJSONSerializerSettings,
    'valuestorage': BSLValueStorage, 'хранилищезначения': BSLValueStorage,
    'deflation': BSLDeflation, 'сжатиеданных': BSLDeflation,
    **zip_reader.CONSTRUCTORS,
    **http_security.CONSTRUCTORS,
    'xmlstringprocessingmanager': None, 'менеджеробработкистрокиxml': None,
    'chars': None, 'символы': None,
    # Authenticated UUID observation: this spelling is rejected, not an alias.
    'uniqueidentifier': None,
}
# Static standalone New can bind a built-in Python class at compilation. Only
# constructor operations that acquire resources, enroll ownership, or need
# BSL-specific construction stay on their respective runtime paths.
_CONSTRUCTOR_BOUNDARIES = (
    BSLTempTablesManager, *_FILE_CONSTRUCTORS, BSLDataReader, BSLDataWriter,
    BSLHTTPConnection, *http_security.CONSTRUCTORS.values(),
    *zip_reader.CONSTRUCTORS.values(), BSLValueStorage,
)


STATIC_CONSTRUCTORS = {
    alias: factory for alias, factory in ORDINARY_CONSTRUCTORS.items()
    if type(factory) is type and (factory not in _CONSTRUCTOR_BOUNDARIES or factory is BSLHTTPConnection)
}
STATIC_CONSTRUCTORS.update(
    uuid=BSLUUID, уникальныйидентификатор=BSLUUID,
    valuetree=BSLValueTree, деревозначений=BSLValueTree,
)


# These signatures already interpret None as their declared default and
# acquire no runtime resources. Keep the original argument positions.
_OPTIONAL_STATIC_SIGNATURES = {
    BSLJSONWriterSettings: 2,
    BSLXMLReaderSettings: 11,
    BSLXMLWriterSettings: 5,
    BSLTypeDescription: 7,
}


def static_constructor(alias, argument_count, *, has_omissions=False, source_scope=False):
    factory = STATIC_CONSTRUCTORS.get(alias)
    if has_omissions and not 1 <= argument_count <= _OPTIONAL_STATIC_SIGNATURES.get(factory, 0):
        return None
    # Supplying proxy/certificates changes resource ownership. With only
    # informational connection fields the class does not open a socket.
    if factory is BSLHTTPConnection and argument_count > 4:
        return None
    # The zero-argument overload creates an unopened object; supplying a
    # source may touch a file or borrow a stream and needs its own boundary.
    if factory in (BSLTextReader, BSLTextWriter) and argument_count != 0:
        return None
    # A new empty stream is issued to its interpreter for ZIP transport.
    if factory is BSLMemoryStream and argument_count == 0 and not source_scope:
        return None
    # The source resource path rejects invalid arity before evaluating arguments.
    if factory in (BSLTextDocument, BSLValueTree) and argument_count != 0:
        return None
    return factory


def static_constructor_operation(factory, argument_count):
    return fixed.SINGLE_ARGUMENT_CONSTRUCTORS.get(factory, factory) if argument_count == 1 else factory


OPTIONAL_STREAM_CONSTRUCTORS = frozenset(
    name for name,value in ORDINARY_CONSTRUCTORS.items() if value in _STREAM_CONSTRUCTOR_COUNTS)


def _string_callable(context,function,*,name=None,require_value=False,allow_references=False,**unused):
    if type(function) is not HostFunction or function.function is not _DIRECT_TO_STRING_ABI:return None
    if context._verify_context:context._check()
    context._validate_host_function(function,require_value,allow_references)
    key=name if name is not None else function.name.casefold()
    def stringify(value):
        context._before('call' if name is not None else 'call_value',key)
        foreign_presentation=False
        try:
            if function.function is not _DIRECT_TO_STRING_ABI:
                raise BoundaryViolation('String implementation changed during argument evaluation')
            native=native_presentation(value)
            if native is not None:return native
            kind=type(value)
            # Preserve the existing canonical service for all other values.
            # Non-scalar presentation may invoke an embedding value's __str__.
            foreign_presentation=id(kind) not in _SCALAR_TYPE_IDS
            if foreign_presentation and not context._verify_context:context._check_effect()
            return _DIRECT_TO_STRING_ABI(value)
        except PermissionError as error:raise BoundaryViolation(str(error)) from error
        finally:
            if foreign_presentation or context._verify_context:context._check_effect()
    if allow_references:stringify.requires_reference=lambda index:index in function.reference_parameters
    return stringify


# Either canonical entry may supply search defaults: the BSL kernel
# returns int, while an explicitly registered Python alias retains Decimal.
_TEXT_SEARCH_IMPLEMENTATIONS = (strings._DIRECT_STR_FIND_ABI, strings.str_find)
_TEXT_SEARCH_IDS = frozenset(map(id, _TEXT_SEARCH_IMPLEMENTATIONS))
_SEARCH_IDS = _TEXT_SEARCH_IDS | _REGEX_IDENTITIES


def plain_intrinsic_implementation(function):
    from .python_direct_type_calls import implementation as type_implementation
    from .python_direct_numeric_calls import bit_implementation
    from .python_direct_codec_calls import implementation as codec_implementation
    from .python_direct_text_calls import implementation as text_implementation

    return text_implementation(codec_implementation(bit_implementation(type_implementation(function))))


def builtin_binding(value, entry):
    return (entry is not None and type(value) is HostFunction and value is entry[0]
            and value.function is entry[1] and value.name is entry[2]
            and value.reference_parameters is entry[3] and value.returns_value is entry[4])


class StaticClassAdmission:
    """Confirm the binding to a compiler-selected class; never resolve a callable."""
    __slots__ = ('boundary', 'registry', 'alias', 'entry', 'cls')

    def __init__(self, boundary, alias, cls):
        registry = boundary.vm.types
        entry = registry.get(alias)
        if type(entry) is not HostFunction or entry.function is not cls:
            raise BoundaryViolation('static constructor requires canonical registration: '+alias)
        boundary._validate_host_function(entry, require_value=True)
        if boundary._verify_context:
            boundary._check()
        self.boundary, self.registry, self.alias, self.entry, self.cls = boundary, registry, alias, entry, cls

    def arguments(self, *actuals):
        boundary = self.boundary
        boundary._before('call_value', self.entry.name.casefold())
        if (boundary.vm.types is not self.registry or self.registry.get(self.alias) is not self.entry
                or self.entry.function is not self.cls):
            raise BoundaryViolation('static constructor changed during argument evaluation: '+self.alias)
        return actuals


def uses_detached_class(alias, cls, count):
    from yadinassi.streams.text_documents import BSLTextDocument
    return (ORDINARY_CONSTRUCTORS.get(alias) is cls
            and cls not in (BSLTextDocument, BSLHTTPConnection, BSLDeflation, *_STREAM_CONSTRUCTORS)
            and (cls is BSLFixedArray and count == 1 or static_constructor_operation(cls, count) is cls))


class ContextConstructorAdmission:
    """An embedding registration witness, never a callable constructor."""
    __slots__ = ('boundary', 'registry', 'alias', 'wrapper', 'implementation')

    def __init__(self, boundary, alias, abi):
        from types import MethodType

        boundary._check_effect()
        vm = boundary.vm
        registry = vm.types
        wrapper = registry.get(alias)
        implementation = wrapper.function if type(wrapper) is HostFunction else None
        if (type(implementation) is not MethodType or implementation.__self__ is not vm
                or implementation.__func__ is not abi):
            raise BoundaryViolation('context constructor requires canonical registration: ' + alias)
        boundary._validate_host_function(wrapper, require_value=True)
        self.boundary, self.registry, self.alias = boundary, registry, alias
        self.wrapper, self.implementation = wrapper, implementation

    def owner(self):
        boundary, wrapper = self.boundary, self.wrapper
        boundary._before('call_value', wrapper.name.casefold())
        vm = boundary.vm
        if (vm.types is not self.registry or self.registry.get(self.alias) is not wrapper
                or wrapper.function is not self.implementation):
            raise BoundaryViolation(self.alias + ' constructor changed during argument evaluation')
        return vm


class StreamContext:
    def __init__(self, boundary, alias, cls, *, file=False, zip_owner=False):
        vm = boundary.vm
        if not vm.allow_extensions:
            boundary._check_builtin_registry_entry(vm.types, vm._builtin_types, alias)
        factory = vm.types.get(alias)
        if type(factory) is not HostFunction or factory.function is not cls:
            raise BoundaryViolation('direct constructor requires canonical registration: ' + alias)
        boundary._validate_host_function(factory, True)
        if boundary._verify_context:
            boundary._check()
        self.boundary, self.alias, self.cls, self.factory = boundary, alias, cls, factory
        self.file, self.zip_owner = file, None
        if zip_owner:
            from .python_direct_zip_reader import constructor_family
            self.zip_owner = constructor_family(boundary, cls)

    def _verify_binding(self):
        if (self.boundary.vm.types.get(self.alias) is not self.factory
                or self.factory.function is not self.cls):
            raise BoundaryViolation('canonical constructor changed during argument evaluation')

    def binary_filename(self, filename):
        # A host callback evaluating the filename can replace the allocator.
        # Authenticate it after that callback, before calling the Python class.
        self._verify_binding()
        if type(filename) is str:
            from .python_direct_zip_reader import constructor_family
            self.zip_owner = constructor_family(self.boundary, self.cls)
        return filename

    @contextmanager
    def opening(self, source=None):
        boundary = self.boundary
        check = boundary._verify_context or self.file or source is not None
        if check:
            boundary._check_effect()
        self._verify_binding()
        boundary._before('call_value', self.factory.name.casefold())
        self._verify_binding()
        try:
            yield
        except PermissionError as error:
            raise BoundaryViolation(str(error)) from error
        finally:
            if check:
                boundary._check_effect()


class ServicesBoundary:
    _source_fixed_constructor = None

    def _check_extension_binding(self, key):
        if not getattr(self,'_restrict_python_extensions',False):
            return
        vm=self.vm
        if self._services is not vm.functions:
            raise BoundaryViolation('host registry changed during plain BSL execution')
        if key.startswith('new:'):
            key=key[4:]
            registry,snapshot=vm.types,vm._builtin_types
        else:
            registry,snapshot=vm.functions,vm._builtin_functions
        self._check_builtin_registry_entry(registry,snapshot,key)

    @staticmethod
    def _check_builtin_registry_entry(registry,snapshot,key):
        if key in registry and not builtin_binding(registry[key],snapshot.get(key)):
            raise BoundaryViolation('custom host registry entries require allow_extensions=True')

    def _before(self,operation,name):
        if operation=='call':self._check_extension_binding(name)
        return super()._before(operation,name)

    def get_member(self,value,name):
        if (value is JSON_LINE_BREAKS or type(value) is BSLJSONReader) and json_memory.active(self):
            found,result=json_memory.get(self,value,name)
            if found:return result
        if type(value) is user_messages.BSLUserMessage:return user_messages.get(self,value,name)
        if type(value) is fixed.PlainFixedMap:return fixed.get(self,value,name)
        if type(value) is _CallbackDescription:
            if self._verify_context:self._check()
            return _callback_read(value,name)
        if value is None or value is NULL:
            if self._verify_context:self._check()
            raise ValueError('Значение не является значением объектного типа')
        from .python_direct_error_info import owns, read
        if owns(value):return read(self,value,name)
        if type(value) is BSLTextDocument:return text_resources.get(self,value,name)
        return super().get_member(value,name)

    def resolve_member(self,value,name):
        if type(value) is BSLJSONReader or type(value) is BSLJSONWriter:
            bound=json_memory.resolve(self,value,name)
            if bound is not None:return bound
        if type(value) is user_messages.BSLUserMessage:return user_messages.resolve(self,value,name)
        if type(value) is fixed.PlainFixedMap:return fixed.resolve(self,value,name)
        if type(value) is _CallbackDescription:
            if self._verify_context:self._check()
            raise ValueError('Метод объекта не обнаружен: '+name)
        if value is None or value is NULL:
            if self._verify_context:self._check()
            raise ValueError('Значение не является значением объектного типа')
        from .python_direct_error_info import owns,resolve_query
        if owns(value):return resolve_query(self,value,name)
        if type(value) is BSLTextDocument:return text_resources.resolve(self,value,name)
        return super().resolve_member(value,name)

    def resolve_json_resource(self,value,name,require_value,call_syntax):
        if call_syntax:return super().resolve_member_call(value,name,require_value=require_value)
        return super().resolve_member(value,name)

    def resolve_member_call(self,value,name,*,require_value=False,omitted=()):
        if type(value) is BSLJSONReader or type(value) is BSLJSONWriter:
            bound=json_memory.resolve(self,value,name,require_value=require_value,omitted=omitted,call_syntax=True)
            if bound is not None:return bound
        if type(value) is PlainValueList:
            from .python_direct_import_collections import bind_plain_list
            verify=self._verify_context
            if verify:self._check_effect()
            function=bind_plain_list(value,name.casefold(),omitted)
            def invoke(*arguments):
                self._check_effect()
                try:return function(*arguments)
                finally:
                    if verify:self._check_effect()
            return invoke
        if type(value) is BSLValueStorage:
            from yadinassi.runtime import Interpreter
            if type(self.vm) is Interpreter:
                from .python_direct_value_storage import resolve_get
                return resolve_get(self,value,name,omitted=omitted)
        if type(value) is user_messages.BSLUserMessage:return user_messages.resolve(self,value,name,require_value=require_value,omitted=omitted)
        if type(value) is fixed.PlainFixedMap:
            if omitted:raise TypeError('FixedMap method argument omission is unsupported')
            return fixed.resolve(self,value,name,require_value=require_value)
        if value is None or value is NULL:
            if self._verify_context:self._check()
            raise ValueError('Значение не является значением объектного типа')
        from .python_direct_error_info import owns,resolve_query
        if owns(value):return resolve_query(self,value,name,require_value=require_value,omitted=omitted)
        if type(value) is not BSLTextDocument:
            return super().resolve_member_call(value,name,require_value=require_value,omitted=omitted)
        text_resources.check(self,value)
        if omitted and (name.casefold() not in ('read','прочитать','write','записать')
                or any(index not in (1,2) for index in omitted)):
            raise TypeError('TextDocument method required argument omitted')
        bound=text_resources.resolve(self,value,name,require_value=require_value)
        if not omitted:return bound
        def invoke(*arguments):
            values=list(arguments)
            for index in omitted:values[index]=None
            return bound(*values)
        return invoke

    def resolve_set_member(self, value, name):
        if type(value) is user_messages.BSLUserMessage:return user_messages.setter(self,value,name)
        if type(value) is fixed.PlainFixedMap:
            if self._verify_context:self._check()
            def readonly_fixed_map(new_value):
                if self._verify_context:self._check()
                raise ValueError('Фиксированная коллекция недоступна для записи')
            return readonly_fixed_map
        if type(value) is BSLTextDocument:
            text_resources.check(self,value)
            def unsupported(new_value):
                text_resources.check(self,value)
                raise ValueError('TextDocument property is not integrated: '+name)
            return unsupported
        # Passive values are not database receivers. Resolve before the RHS,
        # but report readonly only after evaluating it.
        from .python_direct_error_info import owns
        kind=type(value)
        if kind is not _CanonicalMapEntry and kind is not _CallbackDescription and not owns(value):
            return super().resolve_set_member(value, name)
        if self._verify_context:self._check()
        def readonly(new_value):
            if self._verify_context:self._check()
            raise ValueError('Свойство недоступно для записи: '+name)
        return readonly

    def resolve_callable(self,value,*,require_value=False,allow_references=False,_extension_value=False):
        if type(value) is callbacks.CapturedRunCallback:
            return callbacks.resolve_captured(self,value)
        if (type(value) is user_messages.HostFunction and type(value.function) is user_messages.MethodType
                and type(value.function.__self__) is user_messages.BSLUserMessage):
            return user_messages.captured(self,value,require_value=require_value,allow_references=allow_references)
        bound=_string_callable(self,value,require_value=require_value,allow_references=allow_references)
        if bound is not None:return bound
        if type(value) is HostFunction and value.function is _DIRECT_VALUE_TO_STRING_ABI:
            if self._verify_context:self._check()
            self._validate_host_function(value,require_value,allow_references)
            def serialize_captured(argument):
                self._before('call_value',value.name.casefold())
                try:
                    if value.function is not _DIRECT_VALUE_TO_STRING_ABI:
                        raise BoundaryViolation('serialization implementation changed during argument evaluation')
                    # Only native representations with a finite captured codec.
                    kind = type(argument)
                    if (kind is _CanonicalMapEntry or kind is PlainValueList
                            or kind is PlainValueListItem or kind is fixed.PlainFixedMap):
                        return _direct_value_to_string_internal(argument)
                    return _DIRECT_VALUE_TO_STRING_ABI(argument)
                except PermissionError as error:raise BoundaryViolation(str(error)) from error
                finally:
                    if self._verify_context:self._check()
            if allow_references:serialize_captured.requires_reference=lambda index:index in value.reference_parameters
            return serialize_captured
        from .python_direct_fill import resolve_fill
        bound=resolve_fill(self,value,require_value=require_value,allow_references=allow_references)
        if bound is not None:return bound
        # Only exact canonical TextDocument methods, not arbitrary host objects.
        from types import MethodType
        if (type(value) is HostFunction and type(value.function) is MethodType
                and type(value.function.__self__) is BSLTextDocument):
            return text_resources.captured(self,value,require_value=require_value,allow_references=allow_references)
        from yadinassi.application.temporary_storage import SourceTemporaryCall
        from yadinassi.configuration.common_templates import SourceTemplateCall
        if type(value) is HostFunction and type(value.function) is SourceTemporaryCall:
            raise ValueError('temporary storage belongs to another or closed source application')
        if type(value) is HostFunction and type(value.function) is SourceTemplateCall:
            raise ValueError('foreign or inactive source common template owner')
        return super().resolve_callable(value,require_value=require_value,allow_references=allow_references,_extension_value=_extension_value)

    def resolve_optional_service(self,name,*args,**kwargs):
        bound=super().resolve_optional_service(name,*args,**kwargs)
        from yadinassi.runtime import Interpreter
        key=name.casefold()
        vm=getattr(self,'vm',None)
        # This adapter is for the ordinary direct registry, not source-owned
        # services or persisted BSL routines that may shadow its names.
        if type(vm) is not Interpreter or key in getattr(vm,'_direct_routine_modules',{}):
            return bound
        if key.startswith('new:'):
            return self._optional_constructor(vm,key[4:],bound)
        function=self._services.get(key)
        if type(function) is not HostFunction:return bound
        implementation=function.function
        if implementation is read_json or implementation is write_json:
            returns_value=implementation is read_json
            required,maximum=(1,9) if returns_value else (2,6)
            def prepare_omissions(bound,positions,count):
                from yadinassi.execution.codegen.direct_collections import _host_omission_error
                if not required<=count<=maximum or any(not required<=i<count for i in positions):
                    _host_omission_error()
                def invoke(*values):
                    if (function.function is not implementation or function.returns_value is not returns_value
                            or type(function.reference_parameters) is not frozenset
                            or function.reference_parameters):
                        raise BoundaryViolation('canonical JSON service changed during argument evaluation')
                    return bound(*values)
                if hasattr(bound,'requires_reference'):
                    invoke.requires_reference=bound.requires_reference
                invoke.accepts_callback_module=getattr(bound,'accepts_callback_module',False)
                return invoke,dict.fromkeys(positions,None)
            bound.prepare_omissions=prepare_omissions
            return bound
        if implementation is not binary_from_string and implementation is not find_files:
            return bound

        external=implementation is find_files

        def canonical():
            return (function.function is implementation and function.returns_value is True
                    and type(function.reference_parameters) is frozenset and not function.reference_parameters)

        def prepare_omissions(bound,positions,count):
            from yadinassi.execution.codegen.direct_collections import _host_omission_error
            if self._verify_context:self._check()
            if not canonical() or not 1<=count<=3 or any(not 1<=index<count for index in positions):
                _host_omission_error()

            def invoke(*arguments):
                self._before('call',key)
                try:
                    if not canonical():
                        raise BoundaryViolation('optional file service implementation changed during argument evaluation')
                    # FindFiles still crosses a filesystem boundary with omitted arguments.
                    if external and not self._verify_context:self._check_effect()
                    return implementation(*arguments)
                except PermissionError as error:raise BoundaryViolation(str(error)) from error
                finally:
                    if external or self._verify_context:self._check_effect()

            invoke.requires_reference=lambda index:False
            return invoke,{index:None for index in positions}

        bound.prepare_omissions=prepare_omissions
        return bound

    def _optional_constructor(self, vm, alias, bound):
        if alias in OPTIONAL_STREAM_CONSTRUCTORS:
            required,maximum=_STREAM_CONSTRUCTOR_COUNTS[ORDINARY_CONSTRUCTORS[alias]]
            def prepare_omissions(bound,positions,count):
                if not required<=count<=maximum or any(not required<=index<count for index in positions):
                    from yadinassi.execution.codegen.direct_collections import _host_omission_error
                    _host_omission_error()
                return bound,dict.fromkeys(positions,None)
            bound.prepare_omissions=prepare_omissions
            return bound
        if alias in ('jsonwritersettings','параметрызаписиjson'):
            factory=vm.types.get(alias)
            if type(factory) is HostFunction and factory.function is BSLJSONWriterSettings:
                def prepare_omissions(bound,positions,count):
                    if self._verify_context:self._check()
                    if not 1<=count<=2 or any(not 0<=i<count for i in positions):
                        raise TypeError('ПараметрыЗаписиJSON ожидает от 0 до 2 аргументов')
                    def invoke(*values):
                        self._before('call_value',factory.name.casefold())
                        try:
                            if (vm.types.get(alias) is not factory
                                    or factory.function is not BSLJSONWriterSettings):
                                raise BoundaryViolation('canonical JSON constructor changed at call boundary')
                            return BSLJSONWriterSettings(*values)
                        except PermissionError as error:raise BoundaryViolation(str(error)) from error
                        finally:
                            if self._verify_context:self._check()
                    return invoke,dict.fromkeys(positions,None)
                bound.prepare_omissions=prepare_omissions
            return bound
        return bound

    def unavailable_constructor(self, alias):
        self._check_builtin_registry_entry(self.vm.types, self.vm._builtin_types, alias)
        self._unregistered_service('new:' + alias)

    def bind_registered_constructor(self, alias, expected, argument_count, *, optional=False):
        """Use a compiler-selected built-in, without dispatching a service name."""
        self._check_builtin_registry_entry(self.vm.types, self.vm._builtin_types, alias)
        bound = self._builtin_constructor(alias, expected, require_value=True, argument_count=argument_count)
        return self._optional_constructor(self.vm, alias, bound) if optional else bound

    def _builtin_constructor(self, alias, expected, **kwargs):
        if alias in text_resources.CONSTRUCTOR_NAMES:
            return text_resources.resolve_constructor(self,alias,**kwargs)
        if alias in zip_reader.NAMES:
            return zip_reader.constructor(self,alias,self.vm.types.get(alias),**kwargs)
        if alias in http_security.CONSTRUCTORS:
            return http_security.constructor(self,alias,self.vm.types.get(alias),**kwargs)
        if self._verify_context:self._check()
        if expected is None:
            raise ValueError('Тип не определен: '+alias)
        factory=self.vm.types.get(alias)
        if expected is BSLTempTablesManager:
            # The factory binds this interpreter's catalog metadata to the
            # manager, just like the owning Query constructor.
            if type(factory) is not HostFunction:
                raise BoundaryViolation('temporary tables constructor requires registered factory')
            return super().resolve_callable(factory)
        if factory is None and expected in (BSLDOMBuilder,BSLDOMWriter,BSLDOMDocument,
                BSLDOMNamespaceResolver,BSLXMLReader,BSLXMLReaderSettings,BSLXMLWriter,
                BSLXMLWriterSettings,BSLBinaryDataBuffer,BSLDataHashing):
            raise ValueError('Тип не определен: '+alias)
        if type(factory) is not HostFunction or factory.function is not expected:
            raise BoundaryViolation('direct constructor requires canonical registration: '+alias)
        if expected is BSLValueStorage or expected is BSLDeflation:
            from yadinassi.runtime import Interpreter
            if type(self.vm) is not Interpreter:
                raise BoundaryViolation('direct ValueStorage/Deflation requires an ordinary interpreter')
            from .python_direct_value_storage import constructor
            return constructor(self,alias,factory,**kwargs)
        if zip_reader.owns_producer(expected):
            producer=zip_reader.producer(self,alias,factory,expected,
                allow_references=kwargs.get('allow_references',False))
            if producer is not None:return producer
        bound=super().resolve_callable(factory)
        if expected in (BSLDOMBuilder,BSLDOMWriter,BSLDOMDocument,BSLDOMNamespaceResolver,BSLXMLReader,BSLXMLWriter,BSLXMLReaderSettings,BSLXMLWriterSettings,BSLHTTPConnection,BSLHTTPRequest,BSLFile,BSLBinaryDataBuffer,BSLDataHashing,BSLJSONSerializerSettings,*_STREAM_CONSTRUCTORS,BSLValueList,BSLValueTable,BSLTypeDescription,BSLNumberQualifiers,BSLStringQualifiers,BSLDateQualifiers,BSLBinaryDataQualifiers):
            original=bound
            def guarded(*values):
                external = (not self._verify_context and (expected in _FILE_CONSTRUCTORS
                            or (expected in _FILE_OR_BORROWED_STREAM_CONSTRUCTORS
                                and values and values[0] is not None)))
                if self._verify_context or external:self._check_effect()
                if (factory.function is not expected
                        or values and self.vm.allow_extensions and self.vm.types.get(alias) is not factory):
                    raise BoundaryViolation('canonical constructor changed during argument evaluation')
                if expected is BSLHTTPConnection and len(values) > 4:
                    http_security.check_connection_settings(self, values[4], values[6] if len(values) > 6 else None)
                try:return original(*values)
                finally:
                    if external:self._check_effect()
            bound=guarded
        if expected in fixed.FACTORIES:
            factory_name=factory.name.casefold()
            source_constructor=self._source_fixed_constructor
            def fixed_constructor(*values):
                if self._verify_context:self._check()
                if factory.function is not expected:
                    raise BoundaryViolation('canonical fixed constructor changed during argument evaluation')
                self._before('call_value',factory_name)
                if factory.function is not expected:
                    raise BoundaryViolation('canonical fixed constructor changed at policy boundary')
                constructor=fixed.construct if source_constructor is None else source_constructor
                try:return constructor(expected,values)
                except PermissionError as error:raise BoundaryViolation(str(error)) from error
                finally:
                    if self._verify_context:self._check()
            bound=fixed_constructor
        if expected is callback_description_marker:
            if getattr(self,'_server_side',False):
                raise ValueError('ОписаниеОповещения поддерживается только на клиенте')
            def callback_constructor(*values):
                if self._verify_context:self._check()
                if factory.function is not expected:
                    raise BoundaryViolation('canonical callback constructor changed')
                self._before('call_value',factory.name.casefold())
                if factory.function is not expected:
                    raise BoundaryViolation('canonical callback constructor changed at policy boundary')
                try:return _new_callback(*values)
                finally:
                    if self._verify_context:self._check()
            def prepare_omissions(bound,positions,count):
                if self._verify_context:self._check()
                if count>5:raise TypeError('ОписаниеОповещения ожидает от 0 до 5 аргументов')
                return bound,{index:None for index in positions}
            callback_constructor.prepare_omissions=prepare_omissions
            callback_constructor.accepts_callback_module=True
            bound=callback_constructor
        if expected in (BSLTypeDescription,BSLXMLReaderSettings,BSLXMLWriterSettings):
            def prepare_omissions(bound,positions,count):
                if self._verify_context:self._check()
                return bound,{index:None for index in positions}
            bound.prepare_omissions=prepare_omissions
        if expected in (BSLHTTPConnection,BSLHTTPRequest):
            limit=8 if expected is BSLHTTPConnection else 2
            def prepare_omissions(bound,positions,count):
                if self._verify_context:self._check()
                if count>limit or any(index<1 or index>=limit for index in positions):
                    raise TypeError('HTTP constructor argument omission is not supported')
                return bound,{index:None for index in positions}
            bound.prepare_omissions=prepare_omissions
        return bound

    def resolve_service(self,name,*args,**kwargs):
        key=name.casefold()
        self._check_extension_binding(key)
        if key.startswith('new:') and key[4:] in user_messages.NAMES:
            return user_messages.constructor(self,key,**kwargs)
        from yadinassi.application.temporary_storage import SourceTemporaryCall
        from yadinassi.configuration.common_templates import SourceTemplateCall
        function=self._services.get(key)
        if type(function) is HostFunction:
            implementation=function.function
            if id(implementation) in _BIT_IMPLEMENTATIONS:
                operation=super().resolve_service(name,*args,**kwargs)
                def invoke_bits(*actuals):
                    if function.function is not implementation:
                        raise BoundaryViolation('bit operation changed during argument evaluation')
                    return operation(*map(public_number,actuals))
                if kwargs.get('allow_references',False):
                    invoke_bits.requires_reference=operation.requires_reference
                return invoke_bits
        if function is None and key not in self._services:
            captured = callbacks.captured_argument(self, key, args)
            if captured is not None:
                return callbacks.resolve_captured(self,captured,argument_count=kwargs.get('argument_count'))
        if (key in callbacks.NAMES and type(function) is HostFunction and function.function is run_callback_marker):
            return callbacks.bind(self,key,function,argument_count=kwargs.get('argument_count'))
        if key in ('readjson','прочитатьjson','writejson','записатьjson'):
            count=kwargs.get('argument_count')
            if count is not None and type(function) is HostFunction:
                implementation=function.function
                if implementation is read_json or implementation is write_json:
                    from .python_direct_json_handlers import JSON_CALLBACK_ARGUMENTS, bind
                    minimum, maximum = JSON_CALLBACK_ARGUMENTS[implementation]
                    if minimum <= count <= maximum:
                        original=super().resolve_service(name,*args,**kwargs)
                        return bind(self,key,function,original,implementation)
        if (type(function) is user_messages.HostFunction and type(function.function) is user_messages.MethodType
                and type(function.function.__self__) is user_messages.BSLUserMessage):
            return user_messages.captured(self,function,operation='call',**kwargs)
        from .python_direct_fill import resolve_fill
        bound=resolve_fill(self,function,name=key,**kwargs)
        if bound is not None:return bound
        if type(function) is HostFunction and type(function.function) is SourceTemporaryCall:
            raise ValueError('temporary storage belongs to another or closed source application')
        if type(function) is HostFunction and type(function.function) is SourceTemplateCall:
            raise ValueError('foreign or inactive source common template owner')
        if key.startswith('new:') and key[4:] in ORDINARY_CONSTRUCTORS:
            return self._builtin_constructor(key[4:],ORDINARY_CONSTRUCTORS[key[4:]],**kwargs)
        function=self._services.get(key)
        if type(function) is HostFunction and function.function is _DIRECT_TYPE_OF_ABI:
            from .python_direct_type_calls import type_of
            def direct_type_of(value):
                if function.function is not _DIRECT_TYPE_OF_ABI:
                    raise BoundaryViolation('TypeOf implementation changed during argument evaluation')
                return type_of(value)
            if self._verify_context:self._check()
            self._validate_host_function(function,kwargs.get('require_value',False),kwargs.get('allow_references',False))
            def invoke(*arguments):
                self._before('call',key)
                try:return direct_type_of(*arguments)
                except PermissionError as error:raise BoundaryViolation(str(error)) from error
                finally:
                    if self._verify_context:self._check()
            if kwargs.get('allow_references',False):invoke.requires_reference=lambda index:index in function.reference_parameters
            return invoke
        if (key in ('valueisfilled','значениезаполнено') and type(function) is HostFunction
                and function.function is _DIRECT_VALUE_IS_FILLED_ABI):
            # The canonical service knows boxed values. Its direct adapter
            # observes native storage only; it never asks a payload for truth.
            original=super().resolve_service(name,*args,**kwargs)
            def filled(*arguments):
                if len(arguments)!=1:return original(*arguments)
                value=arguments[0];kind=type(value)
                if kind is int:
                    return original(public_number(value))
                if kind is list or kind is PlainArray:
                    length=list.__len__
                elif kind is _DirectStructureType or kind is PlainMap or kind is _DirectMapType:
                    length=dict.__len__
                elif kind is fixed.PlainFixedMap:
                    length=None  # Read the canonical snapshot slot below.
                else:return original(*arguments)
                self._before('call',key)
                if not self._verify_context:self._check_effect()
                try:
                    if function.function is not _DIRECT_VALUE_IS_FILLED_ABI:
                        raise BoundaryViolation('ValueIsFilled implementation changed during argument evaluation')
                    if length is None:
                        storage=_DIRECT_FIXED_MAP_STORAGE.__get__(value,fixed.PlainFixedMap)
                        return dict.__len__(storage)!=0
                    return length(value)!=0
                finally:self._check_effect()
            if kwargs.get('allow_references',False):filled.requires_reference=original.requires_reference
            return filled
        if (not self._verify_context and type(function) is HostFunction
                and id(function.function) in _FILE_EFFECTS):
            operation=function.function
            original=super().resolve_service(name,*args,**kwargs)
            def file_effect(*values):
                self._check_effect()
                if function.function is not operation:
                    raise BoundaryViolation('file service changed during argument evaluation')
                try:return original(*values)
                finally:self._check_effect()
            if kwargs.get('allow_references',False):
                file_effect.requires_reference=original.requires_reference
            return file_effect
        bound=_string_callable(self,function,name=key,**kwargs)
        if bound is not None:return bound
        if type(function) is HostFunction and function.function is _DIRECT_VALUE_TO_STRING_ABI:
            if self._verify_context:self._check()
            self._validate_host_function(function,kwargs.get('require_value',False),kwargs.get('allow_references',False))
            def serialize(value):
                self._before('call',key)
                try:
                    if function.function is not _DIRECT_VALUE_TO_STRING_ABI:
                        raise BoundaryViolation('serialization implementation changed during argument evaluation')
                    return _direct_value_to_string_internal(value)
                except PermissionError as error:raise BoundaryViolation(str(error)) from error
                finally:
                    if self._verify_context:self._check()
            if kwargs.get('allow_references',False):serialize.requires_reference=lambda index:index in function.reference_parameters
            return serialize
        if key.startswith('new:') and self.vm.allow_extensions and key not in QUERY_CONSTRUCTOR_SERVICES:
            alias = key[4:]
            registry = self.vm.types
            factory = registry.get(alias)
            if type(factory) is HostFunction and getattr(factory,'_python_extension_factory',False) is True:
                implementation = factory.function
                constructor = super().resolve_callable(factory,require_value=True)

                def build(*actuals):
                    if (self.vm.types is not registry or registry.get(alias) is not factory
                            or factory.function is not implementation
                            or getattr(factory,'_python_extension_factory',False) is not True):
                        raise BoundaryViolation('registered Python constructor changed during argument evaluation')
                    from .python_direct_embedded_objects import remember
                    return remember(self.vm, constructor(*map(public_number,actuals)))
                return build
        bound=super().resolve_service(name,*args,**kwargs)
        function=self._services.get(key)
        if type(function) is HostFunction and function.function is _eval_marker:
            if kwargs.get('argument_count') is not None and kwargs['argument_count']!=1:
                raise TypeError('Вычислить ожидает 1 аргумент')
            from .python_direct_eval import eval_capability
            bound.bind_eval=eval_capability(self,function,key)
        # Only canonical search implementations opt in, never a matching name.

        function=self._services.get(key)
        if type(function) is HostFunction and (id(function.function) in _SEARCH_IDS):
            implementation=function.function
            required=3 if implementation is regex_functions.str_replace else 2
            maximum=5 if id(implementation) in _TEXT_SEARCH_IDS else 7 if implementation is regex_functions.str_find else 5 if required==3 else 4
            count=kwargs.get('argument_count')
            if count is not None and not required<=count<=maximum:
                raise TypeError('Регулярное выражение: неверное количество аргументов')
            def prepare_omissions(bound,positions,count):
                from yadinassi.execution.codegen.direct_collections import _host_omission_error
                if self._verify_context:self._check()
                implementation=function.function
                if id(implementation) not in _SEARCH_IDS:
                    _host_omission_error()
                required=3 if implementation is regex_functions.str_replace else 2
                maximum=5 if id(implementation) in _TEXT_SEARCH_IDS else 7 if implementation is regex_functions.str_find else 5 if required==3 else 4
                if not required<=count<=maximum:
                    raise TypeError('Регулярное выражение: неверное количество аргументов')
                if any(index<required for index in positions):_host_omission_error()
                def guarded(*arguments):
                    if self._verify_context:self._check()
                    if function.function is not implementation:
                        raise BoundaryViolation('regex implementation changed during argument evaluation')
                    return bound(*arguments)
                if hasattr(bound,'requires_reference'):
                    guarded.requires_reference=bound.requires_reference
                return guarded,{index:strings._OMITTED for index in positions}
            bound.prepare_omissions=prepare_omissions
        return bound
