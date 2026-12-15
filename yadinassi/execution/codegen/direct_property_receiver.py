"""Admit passive native storage to generated Python property access.

Unported receivers fail closed. Do not fall back to context-wide member
resolution or invoke an arbitrary Python receiver's protocol.
"""
from decimal import Decimal
from weakref import ReferenceType
from yadinassi.application.async_runtime import Promise
from yadinassi.application.direct_callbacks import CallbackDescription, read as read_callback_field
from yadinassi.application.source_system_info import SourceSystemInfo
from yadinassi.application.source_host_session import SourceHostSession
from yadinassi.application.session_parameters import BSLSessionParameters
from yadinassi.application.user_messages import BSLUserMessage
from yadinassi.forms.form_dialogs import QUESTION_DIALOG_MODES, DIALOG_RETURN_CODES
from yadinassi.execution.direct.python_direct_plain_map import PlainFixedMap, PlainMap
from yadinassi.execution.direct.python_direct_plain_array import PlainArray
from yadinassi.temporal.dates import BSLDate
from yadinassi.collections.value_lists import BSLValueList, BSLValueListItem
from yadinassi.collections.value_trees import (
    BSLValueTree, BSLValueTreeColumn, BSLValueTreeColumnCollection,
    BSLValueTreeRow, BSLValueTreeRowCollection,
)
from yadinassi.collections.structures import BSLFixedStructure, BSLKeyAndValue, BSLStructure
from yadinassi.collections.value_tables import (BSLValueTable, BSLValueTableColumn,
    BSLValueTableColumnCollection, BSLValueTableRow)

from yadinassi.collections.search_directions import SEARCH_DIRECTIONS
from yadinassi.collections.sort_directions import SORT_DIRECTIONS
from yadinassi.formats.json.json_processing import (
    BSLJSONReader, BSLJSONWriter, BSLJSONWriterSettings, JSON_LINE_BREAKS, JSON_VALUE_TYPES,
)
from yadinassi.formats.json.json_dates import BSLJSONSerializerSettings, JSON_DATE_FORMATS, JSON_DATE_WRITING_VARIANTS
from yadinassi.formats.regex.regex_functions import BSLRegexGroup, BSLRegexResult
from yadinassi.formats.xml.dom_nodes import DOM_NODE_FIELD_IDS, DOM_NODE_TYPES
from yadinassi.formats.xml.dom_xpath import BSLDOMXPathResult
from yadinassi.formats.xml.xml_io import BSLXMLReader, XML_NODE_TYPES
from yadinassi.formats.xml.xml_writer import BSLXMLWriter
from yadinassi.formats.xml.xml_processing import XML_STRING_PROCESSING
from yadinassi.formats.xml.xdto_io import BSLXDTOFactory, XML_FORMS
from yadinassi.formats.xml.xdto_values import (
    BSLXDTOValueType, BSLXDTODataValue, BSLXDTOObjectType, BSLXDTODataObject,
    BSLXDTOList, BSLXDTOProperty, BSLXDTOPropertyCollection, BSLXDTOPackageCollection, BSLXDTOPackage,
)
from yadinassi.numeric.round_modes import ROUND_MODES
from yadinassi.formats.storage.value_storage import BSLValueStorage
from yadinassi.streams.file_io import BSLFile, TEXT_ENCODINGS
from yadinassi.streams.text_documents import BSLTextDocument
from yadinassi.execution.direct.python_direct_http_security import TYPE_IDS as _HTTP_SETTING_TYPES
from yadinassi.http.http_client import BSLHTTPRequest, BSLHTTPResponse, BSLHTTPConnection, BYTE_ORDER_MARK_USE
from yadinassi.streams.zip_archives import BSLZipFileReader, BSLZipFileWriter, BSLZipFileEntries, BSLZipFileEntry
from yadinassi.streams.binary_streams import (
    _Namespace as _StreamEnumNamespace, BSLBinaryDataBuffer, BSLStream, BSLMemoryStream, BSLFileStream,
)
from yadinassi.streams.data_io import BSLReadDataResult, BSLDataReader, BSLDataWriter
from yadinassi.streams.data_hashing import BSLDataHashing
from yadinassi.forms.form_model import (
    BSLClientApplicationForm, BSLFormAttribute, BSLFormButton, BSLFormCommand,
    BSLFormField, BSLFormTable, BSLFormGroup, BSLFormLabelDecoration, BSLFormItems, BSLFormCommands, FORM_FIELD_VIEWS,
)
from yadinassi.text.chars import CHARS
from yadinassi.types.error_info import ERROR_CATEGORIES, _DIRECT_SNAPSHOT_ABI
from yadinassi.types.type_descriptions import BSLTypeDescription
from yadinassi.types.values import BSLFixedArray, NULL
from yadinassi.types.values import BSLPicture, PICTURE_KINDS
from yadinassi.runtime import _Module
from yadinassi.db.document.document_posting_values import BSLRecorderCollection, BSLRecorderSet, BSLRecorderRow
from yadinassi.db.registers.accumulation_posting_values import BSLAccumulationCollection, BSLAccumulationSet, BSLAccumulationRow, ACCUMULATION_RECORD_TYPES
from yadinassi.configuration.configuration_source_metadata import SourceMetadataRoot, SourceMetadataObject
from yadinassi.db.metadata.source_references import SourceReferenceManager
from yadinassi.configuration.metadata import _DeclaredMetadataCollection
from yadinassi.configuration.source_metadata_properties import SourceObjectProperties, _SCRIPT_VARIANT, _COMPATIBILITY
from yadinassi.db.catalog.catalogs import BSLCatalogObject, BSLCatalogs, BSLCatalogSelection
from yadinassi.db.catalog.catalog_types import BSLCatalogReference
from yadinassi.db.catalog.catalog_sections import BSLCatalogSectionRow
from yadinassi.db.document.documents import BSLDocumentObject, BSLDocuments, BSLDocumentSelection
from yadinassi.db.document.document_types import BSLDocumentReference
from yadinassi.db.document.document_lines import BSLDocumentLine, BSLDocumentLines
from yadinassi.db.document.document_posting_values import DOCUMENT_WRITE_MODES
from yadinassi.db.query.queries import BSLQuery, BSLQueryResult, BSLQueryResultSelection
from yadinassi.db.metadata.enumerations import BSLEnumerations, BSLEnumManager, EnumMetadata, EnumValueMetadata
from yadinassi.db.metadata.enum_types import BSLEnumReference
from yadinassi.execution.direct.python_direct_database import CatalogBoundary, _REGISTER_TYPES
from yadinassi.execution.direct.python_direct_configuration_metadata import is_reader as is_configuration_reader
from yadinassi.execution.direct.python_direct_live_metadata import (
    TYPE_IDS as LIVE_METADATA_TYPES, owns_unconfigured, require_standalone as require_live_metadata, UnconfiguredField,
)
from yadinassi.db.registers.information_registers import BSLInformationRegisters
from yadinassi.configuration.source_manager_modules import SourceManagers
from yadinassi.configuration.source_extensions import SourceExtensions, SourceExtensionSources
from yadinassi.db.source_transactions import _current as _source_transaction
from yadinassi.db.metadata.source_constants_runtime import SourceConstants, SourceConstantSet
from yadinassi.types.type_qualifiers import (
    BSLAllowedSigns, BSLAllowedLengths, BSLDateFractionsNamespace,
    BSLNumberQualifiers, BSLStringQualifiers, BSLDateQualifiers, BSLBinaryDataQualifiers,
)

from .direct_boundaries import BoundaryViolation, SOURCE_FRAME
from .direct_structure import _DirectStructure


from yadinassi.forms.form_tables import BSLFormDataCollectionItem

_MOVEMENT_TYPES = frozenset(map(id, (
    BSLRecorderCollection, BSLRecorderSet, BSLRecorderRow,
    BSLAccumulationCollection, BSLAccumulationSet, BSLAccumulationRow,
)))

_POSTING_PROPERTY_TYPES = frozenset(map(id, (
    BSLDocumentObject, BSLDocumentLines, BSLDocumentLine, BSLStructure, BSLQuery,
    BSLQueryResult, BSLQueryResultSelection, BSLValueTable, BSLValueTableRow,
    BSLValueTableColumn, BSLValueTableColumnCollection,
)))

_XDTO_FIELD_TYPES = frozenset(map(id, (
    BSLXDTOFactory, BSLXDTOValueType, BSLXDTODataValue, BSLXDTOObjectType,
    BSLXDTODataObject, BSLXDTOList, BSLXDTOProperty, BSLXDTOPropertyCollection,
    BSLXDTOPackageCollection, BSLXDTOPackage,
)))

_FORM_PROPERTY_TYPES = frozenset(map(id, (
    BSLFormDataCollectionItem, BSLClientApplicationForm, BSLFormAttribute, BSLFormButton, BSLFormCommand,
    BSLFormField, BSLFormTable, BSLFormGroup, BSLFormLabelDecoration, BSLFormItems, BSLFormCommands,
)))

_LOCAL_PROPERTY_TYPES = frozenset(map(id, (
    BSLPicture, type(PICTURE_KINDS),
    BSLValueTable, BSLValueTableColumnCollection, BSLValueTableColumn,
    BSLFixedStructure, BSLStructure,
    BSLJSONSerializerSettings,
    BSLTypeDescription,
    BSLAllowedSigns, BSLAllowedLengths, BSLDateFractionsNamespace,
    BSLNumberQualifiers, BSLStringQualifiers, BSLDateQualifiers, BSLBinaryDataQualifiers,
)))

_ZIP_PROPERTY_TYPES = frozenset(map(id, (BSLZipFileReader, BSLZipFileWriter, BSLZipFileEntries, BSLZipFileEntry)))
_TREE_PROPERTY_TYPES = frozenset(map(id, (
    BSLValueTree, BSLValueTreeColumn, BSLValueTreeColumnCollection,
    BSLValueTreeRow, BSLValueTreeRowCollection,
)))


_QUALIFIER_PROPERTY_TYPES = frozenset(map(id, (
    BSLAllowedSigns, BSLAllowedLengths, BSLDateFractionsNamespace,
    BSLNumberQualifiers, BSLStringQualifiers, BSLDateQualifiers, BSLBinaryDataQualifiers,
)))


def _explicit_sqlite_extension(context):
    # Attached SQLite stays attached when the caller deliberately enables
    # Python extensions. The admitted native classes still own their operations.
    return (isinstance(context, CatalogBoundary)
            and getattr(context, '_register_root', None) is not None
            and getattr(context, '_direct_transaction_owner', None) is not None
            and context.vm.allow_extensions)


def property_receiver(context, value, *, write=False, key=None, embedded=False):
    kind = type(value)
    if kind is _DirectStructure:
        return value
    # The two row/item types already return the receiver unchanged in the
    # local property lane. Do it before checking unrelated runtime classes.
    if (kind is BSLValueTableRow or kind is BSLValueListItem) and getattr(context, '_verify_context', True) is False:
        return value
    if value is None or value is NULL:
        raise ValueError("Значение не является значением объектного типа")
    if kind is int or kind is Decimal or kind is bool or kind is str or kind is BSLDate:
        raise TypeError("Значение не имеет методов или свойств")
    if kind is PlainArray and not write:
        from yadinassi.execution.direct.python_direct_plain_array import capture_array_method
        return _TypedFieldReader(capture_array_method, context, value)
    if kind is BSLFixedArray and not write:
        from yadinassi.execution.direct.python_direct_fixed_find import capture
        return _TypedFieldReader(capture, context, value)
    if kind is PlainMap or kind is Promise:
        raise ValueError('Поле объекта не обнаружено')
    if kind is CallbackDescription:
        return _CallbackFields(value)
    if kind in (BSLXMLReader, BSLXMLWriter, BSLJSONReader, BSLJSONWriter):
        from yadinassi.execution.direct.python_direct_source import SourceBoundary
        if isinstance(context, SourceBoundary):
            if write:
                raise ValueError('source string codec properties are read-only')
            if kind is BSLXMLReader or kind is BSLXMLWriter:
                from yadinassi.execution.direct.source.python_direct_source_xdto_xml import get
            else:
                from yadinassi.execution.direct.source.python_direct_source_xdto_json import get
            return _TypedFieldReader(get, context, value)
    if id(kind) in DOM_NODE_FIELD_IDS or kind is BSLDOMXPathResult or value is DOM_NODE_TYPES:
        if isinstance(context, CatalogBoundary) and context.policy is None and context.vm.database_context is None:
            if write and (kind is BSLDOMXPathResult or value is DOM_NODE_TYPES):
                raise ValueError('Результат XPath доступен только для чтения')
            return value
    if kind is BSLXMLReader:
        if getattr(context, '_verify_context', True):
            context._check()
        return value
    if kind is _StreamEnumNamespace:
        from yadinassi.execution.direct.python_direct_names import STREAM_ENUM_NAMESPACE_IDS
        if id(value) in STREAM_ENUM_NAMESPACE_IDS:
            if write:
                raise ValueError('Свойство недоступно для записи: ' + key)
            return value
    if kind is BSLStream or kind is BSLMemoryStream or kind is BSLFileStream or kind is BSLReadDataResult:
        if write:
            raise ValueError('Свойство недоступно для записи: ' + key)
        return value
    if kind is BSLDataReader or kind is BSLDataWriter:
        return value
    if kind is BSLTextDocument:
        from yadinassi.execution.direct.python_direct_services import ServicesBoundary
        if isinstance(context, ServicesBoundary):
            from yadinassi.execution.direct.source import python_direct_source_resources as resources
            if write:
                return _BoundFieldWrite(context.resolve_set_member(value, key))
            return _TypedFieldReader(resources.get, context, value)
    if kind is BSLDataHashing or kind is BSLBinaryDataBuffer:
        if write and (kind is BSLDataHashing or key.casefold() not in ('byteorder', 'порядокбайтов')):
            raise ValueError('Свойство недоступно для записи: ' + key)
        return value
    if kind is BSLFile or value is TEXT_ENCODINGS:
        if getattr(context, '_verify_context', True):
            context._check()
        if write:
            raise ValueError('Свойство недоступно для записи: ' + key)
        return value
    if value is ERROR_CATEGORIES or kind is _DIRECT_SNAPSHOT_ABI[0]:
        if getattr(context, '_verify_context', True):
            context._check()
        return value
    if value is ROUND_MODES and getattr(context, "_verify_context", True) is False:
        if write:
            raise ValueError("Свойство недоступно для записи: " + key)
        return value
    if value is XML_STRING_PROCESSING:
        raise ValueError('XML string processing exposes no properties: ' + (key or ''))
    if value is XML_NODE_TYPES and not write:
        if getattr(context, '_verify_context', True) is False:
            return value
        if (isinstance(context, CatalogBoundary) and context.policy is None
                and context.vm.allow_extensions and context.vm.database_context is None):
            return value
    if value is CHARS or value is SORT_DIRECTIONS or kind is BSLKeyAndValue:
        return value
    if kind is BSLRegexGroup or kind is BSLRegexResult or value is SEARCH_DIRECTIONS:
        if getattr(context, '_verify_context', True):
            context._check()
        return value
    if (value is JSON_DATE_FORMATS or value is JSON_DATE_WRITING_VARIANTS
            or value is JSON_LINE_BREAKS or value is JSON_VALUE_TYPES or kind is BSLJSONWriterSettings):
        if write:
            raise ValueError('JSON settings or constants are read-only')
        return value
    if kind is BSLJSONReader or kind is BSLJSONWriter:
        # The classes expose only passive fields; resource operations and
        # private Python fields are never part of this property path.
        if getattr(context, '_verify_context', True):
            context._check()
        return value
    # These are passive local operations only. Foreign/crossing contexts
    # cannot acquire a new property capability through this admission rule.
    if (id(kind) in _LOCAL_PROPERTY_TYPES
            and getattr(context, '_verify_context', True) is False):
        return value
    if kind is BSLValueListItem:
        from yadinassi.execution.direct.python_direct_forms import FormBoundary
        if isinstance(context, FormBoundary):
            context._check()
            return value
        if (isinstance(context, CatalogBoundary) and context.policy is None
                and context.vm.allow_extensions and context.vm.database_context is None
                and type(value._owner_ref) is ReferenceType):
            # Passive fields are distinct from borrowing an address from the
            # list. A Python RHS may close the VM before the later store.
            context._check_effect()
            if write:
                BSLValueListItem.get_member(value, key)
                owner_ref = value._owner_ref
                def store(item):
                    context._check_effect()
                    if value._owner_ref is not owner_ref:
                        raise BoundaryViolation('ValueList item owner changed during assignment')
                    BSLValueListItem.set_member(value, key, item)
                return _BoundFieldWrite(store)
            return value
    if kind is BSLFixedStructure:
        from yadinassi.execution.direct.python_direct_source import SourceBoundary
        if isinstance(context, SourceBoundary):
            if write:
                raise ValueError(f'Свойство фиксированной структуры недоступно для записи: {key}')
            return value
        from yadinassi.execution.direct.python_direct_forms import FormBoundary
        if not write and isinstance(context, FormBoundary) and value is context.session._parameters:
            return value
    if (kind is BSLStructure or kind is BSLFixedStructure) and isinstance(context, CatalogBoundary):
        if context.vm.allow_extensions and context.vm.database_context is None and context.policy is None:
            context._catalog_owner(value)
            return value
    # Explicit Python embedding can use the same concrete immutable metadata
    # values. No other verified mode receives an additional property protocol.
    if kind is BSLTypeDescription or id(kind) in _QUALIFIER_PROPERTY_TYPES:
        from yadinassi.execution.direct.python_direct_source import SourceBoundary
        if isinstance(context, SourceBoundary):
            if write:
                raise ValueError('source type qualifiers are read-only')
            return value
        vm = getattr(context, 'vm', None)
        if (vm is not None and vm.allow_extensions and vm.database_context is None
                and (kind is not BSLTypeDescription or not write)):
            context._check()
            return value
    if value is QUESTION_DIALOG_MODES or value is DIALOG_RETURN_CODES:
        if write:
            raise ValueError('dialog constants are read-only')
        return value
    if id(kind) in _FORM_PROPERTY_TYPES or value is FORM_FIELD_VIEWS:
        from yadinassi.execution.direct.python_direct_forms import FormBoundary
        if isinstance(context, FormBoundary):
            from yadinassi.execution.direct.python_direct_form_objects import ControlProperty
            return ControlProperty(context, value, key=key if write else None)
    if kind is BSLValueList and getattr(context, '_verify_context', True) is False:
        if write:
            if key.casefold() in ('valuetype', 'типзначения', 'availablevalues', 'доступныезначения'):
                raise ValueError('Свойство недоступно для записи: ' + key)
            raise ValueError('Поле объекта не обнаружено: ' + key)
        return _ValueListDefaultProperties(value.value_type)
    if id(kind) in _TREE_PROPERTY_TYPES and context.policy is None:
        from yadinassi.execution.direct import python_direct_value_tree as tree
        if tree.accepts_properties(context):
            return tree.TreeProperties(context, value, write=write)
    from yadinassi.execution.direct.python_direct_names import OPAQUE_ENUM_IDS
    if id(value) in OPAQUE_ENUM_IDS:
        if getattr(context, '_verify_context', True):
            context._check()
        raise ValueError('У значения перечисления нет свойств')
    # Fixed arrays and maps have no dot properties; bracket entries and
    # concrete methods are separate. Do not admit any Python attribute read.
    if (kind is BSLFixedArray or kind is PlainFixedMap) and getattr(context, "_verify_context", True) is False:
        raise ValueError('Поле объекта не обнаружено')
    # Only configured tokens and read-only enums use their command scope.
    configuration_reader = is_configuration_reader(value)
    if configuration_reader or kind in (BSLEnumerations, BSLEnumManager, BSLEnumReference,
                                        EnumMetadata, EnumValueMetadata, _DeclaredMetadataCollection):
        from yadinassi.execution.direct.python_direct_configuration import ConfigurationBoundary
        configuration_context = type(context) is ConfigurationBoundary
        if not configuration_context and getattr(context, '_storage_activation', None) is context:
            from yadinassi.execution.direct.python_direct_configuration_sqlite import SQLiteReadRoutine
            configuration_context = type(context) is SQLiteReadRoutine
        if configuration_context and context._command_scope is not None:
            if write:
                if configuration_reader:
                    context._command_scope.metadata.record(context, value)
                else:
                    context._enums().check(value)
                raise ValueError('metadata is read-only')
            return _ConfigurationDeclaration(context, value)
    if kind is EnumMetadata and SOURCE_FRAME.get() is context:
        from yadinassi.execution.direct.source import python_direct_source_enums as enums
        if write:
            raise ValueError('enumeration metadata is read-only')
        return _TypedFieldReader(enums.get, context, value)
    if kind is BSLEnumerations or kind is BSLEnumManager:
        if SOURCE_FRAME.get() is context:
            root = context.app.enumerations
            if not (value is root or root._owns_manager(value)):
                raise BoundaryViolation('foreign source enumeration receiver')
            if write:
                raise ValueError('enumerations are read-only')
            return value
        if (isinstance(context, CatalogBoundary) and context.policy is None
                and context.vm.database_context is not None):
            context._catalog_owner(value, verify=False)
            if write:
                raise ValueError('enumerations are read-only')
            return value
    if kind is BSLUserMessage:
        from yadinassi.execution.direct import python_direct_user_messages as messages
        from yadinassi.execution.direct.python_direct_services import ServicesBoundary
        from yadinassi.execution.direct.python_direct_forms import FormBoundary
        from yadinassi.execution.direct.python_direct_configuration import ConfigurationBoundary
        if (isinstance(context, (ServicesBoundary, FormBoundary))
                or type(context) is ConfigurationBoundary and context.routine is not None):
            return messages.Fields(context, value, key if write else None)
    if id(kind) in _HTTP_SETTING_TYPES:
        if write:
            raise ValueError('HTTP settings field is read-only')
        from yadinassi.execution.direct.python_direct_http_security import get
        return _TypedFieldReader(get, context, value)
    if kind is BSLHTTPRequest:
        return value
    if kind is BSLHTTPResponse or kind is BSLHTTPConnection or value is BYTE_ORDER_MARK_USE:
        if write:
            raise ValueError('HTTP field is read-only')
        return value
    if id(kind) in _ZIP_PROPERTY_TYPES:
        if write:
            raise ValueError('ZIP fields are read-only')
        from yadinassi.execution.direct.python_direct_zip_reader import get
        return _TypedFieldReader(get, context, value)
    if kind is SourceExtensions or kind is SourceExtensionSources:
        from yadinassi.execution.direct.python_direct_source import SourceBoundary
        if isinstance(context, SourceBoundary):
            if write:
                raise ValueError('source extension declarations are read-only')
            from yadinassi.execution.direct.source.python_direct_source_extensions import get
            return _TypedFieldReader(get, context, value)
    if kind is SourceSystemInfo or kind is SourceHostSession:
        from yadinassi.execution.direct.python_direct_source import SourceBoundary
        if isinstance(context, SourceBoundary):
            from yadinassi.execution.direct.source import python_direct_source_host_info as host_info
            if write:
                return _BoundFieldWrite(host_info.set_member(context, value, key))
            return _TypedFieldReader(host_info.get, context, value)
    if kind is BSLSessionParameters:
        from yadinassi.execution.direct.python_direct_source import SourceBoundary
        if isinstance(context, SourceBoundary):
            if value is not context.app.session_parameters:
                raise ValueError('session parameters belong to another or closed application')
            from yadinassi.execution.direct.source import python_direct_source_sessions as sessions
            if write:
                return _BoundSessionWrite(sessions.set_member(context, value, key))
            return _TypedFieldReader(sessions.get, context, value)
        from yadinassi.execution.direct.python_direct_configuration_sessions import SessionServer, SessionStartup
        if (type(context) is SessionServer or type(context) is SessionStartup) and value is context.store:
            if write:
                return _BoundSessionWrite(context.resolve_set_member(value, key))
            return _TypedFieldReader(type(context).get_member, context, value)
        raise ValueError('session parameters belong to another or closed application')
    if id(kind) in _XDTO_FIELD_TYPES or value is XML_FORMS:
        from yadinassi.execution.direct.python_direct_source import SourceBoundary
        if isinstance(context, SourceBoundary):
            if write:
                if kind is not BSLXDTODataObject and kind is not BSLXDTOList:
                    raise ValueError('XDTO declaration is read-only')
                from yadinassi.execution.direct.source.python_direct_source_xdto_objects import set_member
                return _BoundFieldWrite(set_member(context, value, key))
            from yadinassi.execution.direct.source.python_direct_source_xdto import get
            return _TypedFieldReader(get, context, value)
        if kind is BSLXDTODataObject:
            from yadinassi.formats.xml.xdto_io import is_file_factory
            if is_file_factory(value._factory):
                return value
        if not write:
            from yadinassi.formats.xml.xdto_io import is_file_factory
            from yadinassi.formats.xml.xdto_values import file_metadata_field
            if value is XML_FORMS:
                return _TypedFieldReader(file_metadata_field, None, value)
            if kind is BSLXDTOFactory:
                owner = value
            elif kind is BSLXDTOValueType or kind is BSLXDTOObjectType or kind is BSLXDTODataValue:
                owner = value._factory
            elif kind is BSLXDTOProperty:
                owner = value._type._factory
            elif kind is BSLXDTOPackage:
                owner = getattr(value, '_file_owner', None)
            else:
                owner = None
            if is_file_factory(owner):
                return _TypedFieldReader(file_metadata_field, None, value)
    if kind is SourceReferenceManager and not write:
        from yadinassi.execution.direct.python_direct_source import SourceBoundary
        if isinstance(context, SourceBoundary):
            from yadinassi.execution.direct.source import python_direct_source_storage as storage
            return _TypedFieldReader(storage.get, context, value)
    if kind is BSLValueStorage and not write:
        from yadinassi.execution.direct.python_direct_source import SourceBoundary
        if isinstance(context, SourceBoundary):
            from yadinassi.execution.direct.source import python_direct_source_value_storage as stored
            return _TypedFieldReader(stored.get, context, value)
    if kind is BSLQueryResultSelection and not write:
        from yadinassi.execution.direct.python_direct_source import SourceBoundary
        if isinstance(context, SourceBoundary):
            # ObjectModule handlers own their boundary without replacing the
            # outer frame. Selection columns are read through that boundary.
            from yadinassi.execution.direct.source import python_direct_source_query as query
            return _TypedFieldReader(query.get_member, context, value)
    source_frame = SOURCE_FRAME.get() is context
    if source_frame or _source_transaction.get() is not None:
        from yadinassi.db.metadata.source_constant_managers import SourceConstantValueManager
        if kind is SourceConstantValueManager or kind is SourceConstantSet:
            from yadinassi.execution.direct.source import python_direct_source_constants as constants
            # An initializer owns its entered boundary, not the caller's frame.
            if source_frame or (kind is SourceConstantValueManager and type(context) is constants.SourceConstantBoundary):
                from yadinassi.execution.direct.source import python_direct_source_storage as storage
                if write:
                    return _BoundFieldWrite(storage.set_member(context, value, key))
                return _TypedFieldReader(storage.get, context, value)
    if source_frame:
        from yadinassi.db.query.source_constant_queries import SourceConstantQuery
        if kind is SourceConstantQuery or kind is BSLQueryResultSelection or kind is BSLValueTableRow:
            from yadinassi.execution.direct.source import python_direct_source_query as query
            if write:
                return _BoundFieldWrite(query.resolve_set_member(context, value, key))
            return _TypedFieldReader(query.get_member, context, value)
    if kind is SourceManagers or kind is SourceConstants:
        from yadinassi.execution.direct.python_direct_source import SourceBoundary
        if isinstance(context, SourceBoundary):
            from yadinassi.execution.direct.source.python_direct_source_storage import NamespaceField
            return NamespaceField(context, value, write=write)
    if ((kind is BSLCatalogs or kind is BSLDocuments)
            and isinstance(context, CatalogBoundary) and context.vm.database_context is not None):
        return _StandaloneManagerField(context, value, write=write)
    if id(kind) in _MOVEMENT_TYPES:
        from yadinassi.execution.direct.python_direct_movements import MovementFields
        from yadinassi.execution.direct.posting_activation import ACTIVE_POSTING
        if isinstance(context, CatalogBoundary) or ACTIVE_POSTING.get() is context:
            return MovementFields(context, value, write=write)
    if value is ACCUMULATION_RECORD_TYPES:
        if write:
            raise ValueError('Вид движения доступен только для чтения')
        return value
    if (kind is BSLCatalogObject or kind is BSLDocumentObject
            or kind is BSLQuery or kind is BSLQueryResultSelection):
        # Logical server crossings already established their exact database
        # activation. No new authority goes to ordinary detached values.
        if isinstance(context, CatalogBoundary) and getattr(context, '_storage_activation', None) is not None:
            context._catalog_owner(value)
            return value
    if (kind is BSLDocumentObject or kind is BSLDocumentLines or kind is BSLDocumentLine
            or kind is BSLQueryResultSelection or kind is BSLTypeDescription or kind is BSLValueTable or kind is BSLValueTableColumn or kind is BSLValueTableRow
            or kind is BSLValueTableColumnCollection):
        if isinstance(context, CatalogBoundary) and getattr(context, '_direct_transaction_owner', None) is not None and context._verify_context:
            return _VerifiedDatabaseFields(context, value, key if write else None)
    if id(kind) in _POSTING_PROPERTY_TYPES:
        from yadinassi.execution.direct.posting_activation import ACTIVE_POSTING
        if ACTIVE_POSTING.get() is context:
            return _VerifiedDatabaseFields(context, value, key if write else None)
    if id(kind) in _QUALIFIER_PROPERTY_TYPES and isinstance(context, CatalogBoundary) and getattr(context, '_direct_transaction_owner', None) is not None:
        return _VerifiedDatabaseFields(context, value, key if write else None)
    if id(kind) in _REGISTER_TYPES and getattr(context, '_known_method_db', False) and context.policy is None:
        if kind is BSLInformationRegisters:
            return _StandaloneManagerField(context, value, write=write)
        return _VerifiedDatabaseFields(context, value, key if write else None)
    if id(kind) in _REGISTER_TYPES:
        from yadinassi.execution.direct.python_direct_configuration_sqlite import SQLiteReadRoutine
        if type(context) is SQLiteReadRoutine and context._register_access(value):
            return _VerifiedDatabaseFields(context, value, key if write else None)
    if ((kind is BSLCatalogSelection or kind is BSLDocumentSelection)
            and getattr(context, '_known_method_db', False) and context.policy is None):
        if write:
            value._require_standalone()
            raise ValueError('Поля выборки недоступны для записи')
        return value
    if kind is BSLCatalogs or kind is BSLCatalogObject or kind is BSLCatalogSectionRow:
        from yadinassi.execution.direct.python_direct_form_catalog import PackageCatalogBoundary
        if type(context) is PackageCatalogBoundary:
            return _VerifiedDatabaseFields(context, value, key if write else None)
    if ((kind is BSLCatalogReference or kind is BSLDocumentReference)
            and context.policy is None
            and (getattr(context, '_known_method_db', False)
                 or getattr(context, '_storage_activation', None) is not None
                 or _explicit_sqlite_extension(context))):
        if write:
            value._require_reference_owner()
            raise ValueError('Поля ссылки недоступны для записи')
        return value
    if (kind is BSLCatalogObject or kind is BSLDocumentObject) and context.policy is None:
        fast = getattr(context, '_known_method_db', False)
        if fast or _explicit_sqlite_extension(context):
            context._catalog_owner(value, verify=not fast)
            return value
    if ((kind is BSLCatalogSectionRow or kind is BSLDocumentLine)
            and context.policy is None
            and (getattr(context, '_known_method_db', False) or _explicit_sqlite_extension(context))):
        value._section._require_direct_owner()
        return value
    if kind is BSLQueryResultSelection and not write and getattr(context, '_known_method_db', False):
        return value
    if kind is BSLQuery:
        if getattr(context, '_known_method_db', False):
            value._require_standalone()
            return value
        if _explicit_sqlite_extension(context) and context.policy is None:
            return _VerifiedDatabaseFields(context, value, key if write else None)
    if (kind is SourceMetadataRoot or kind is SourceMetadataObject or kind is _DeclaredMetadataCollection
            or kind is SourceObjectProperties or value is _SCRIPT_VARIANT or value is _COMPATIBILITY):
        if getattr(context, '_source_storage_field', None) is not None:
            if not context._metadata(value):
                raise BoundaryViolation('foreign source metadata receiver')
            return _VerifiedDatabaseFields(context, value, key if write else None)
        from yadinassi.execution.direct.source.python_direct_source_nocontext import NoContextBoundary
        if type(context) is NoContextBoundary:
            if write:
                raise ValueError('source NoContext metadata is read-only')
            return _TypedFieldReader(NoContextBoundary.get_member, context, value)
        if (kind is SourceMetadataRoot or kind is SourceMetadataObject or kind is _DeclaredMetadataCollection):
            from yadinassi.execution.direct.python_direct_detached_metadata import DetachedMetadataBoundary
            if isinstance(context, DetachedMetadataBoundary) and context.vm.database_context is None:
                if write:
                    raise ValueError('detached metadata is read-only')
                return _TypedFieldReader(DetachedMetadataBoundary.get_member, context, value)
    if id(kind) in LIVE_METADATA_TYPES:
        from yadinassi.execution.direct import python_direct_live_metadata as live
        if live.nested_storage(context):
            if write:
                require_live_metadata(value)
                raise ValueError('metadata is read-only')
            return value
        if _explicit_sqlite_extension(context) and context.policy is None:
            if write:
                return _BoundFieldWrite(live.LiveMetadataBoundary.resolve_set_member(context, value, key))
            # Saved methods are rebound to the next activation by the
            # live metadata boundary, not closed over this execution.
            return _TypedFieldReader(live._read, context, value)
        if getattr(context, '_known_method_db', False) and context.policy is None:
            if write:
                require_live_metadata(value)
                raise ValueError('metadata is read-only')
            return value
        if owns_unconfigured(context, value):
            if write:
                raise ValueError('metadata is read-only')
            return UnconfiguredField(value)
    if value is DOCUMENT_WRITE_MODES and isinstance(context, CatalogBoundary) and getattr(context, '_direct_transaction_owner', None) is not None:
        if write:
            raise ValueError('document write mode is read-only')
        return value
    if ((value is DOCUMENT_WRITE_MODES or kind is BSLEnumerations or kind is BSLEnumManager)
            and getattr(context, '_known_method_db', False) and context.policy is None):
        context._catalog_owner(value, verify=False)
        if write:
            raise ValueError('enumeration property is read-only')
        return value
    if kind is _Module:
        from yadinassi.execution.direct.python_direct_imports import ImportBoundary
        from yadinassi.execution.direct.python_direct_server import ServerBoundary
        if type(context) is ServerBoundary:
            context.require_module_storage()
        if isinstance(context, ImportBoundary):
            if write:
                return _BoundFieldWrite(context.bind_module_field(value, key))
            return _ModuleFieldRead(context, value)
    from yadinassi.execution.direct.python_direct_catalog_preparation import CatalogPreparationBoundary
    from yadinassi.execution.direct.python_direct_form_events import ProductEventBoundary, ScalarEventBoundary
    if type(context) is ScalarEventBoundary and context._owned.get(id(value)) is value:
        if write:
            return _BoundFieldWrite(context.resolve_set_member(value, key))
        return _TypedFieldReader(ScalarEventBoundary.get_member, context, value)
    if type(context) is ProductEventBoundary:
        if write and value is context.receiver:
            return _BoundFieldWrite(context.resolve_set_member(value, key))
        if not write and context._controls.get(id(value)) is value:
            return _TypedFieldReader(ProductEventBoundary.get_member, context, value)
    if type(context) is CatalogPreparationBoundary or type(context) is ProductEventBoundary:
        return context.preparation_properties(value, write=write)
    from yadinassi.collections import plain_value_table_runtime as table
    if kind is table.BSLCollectionIndex or kind is table.BSLCollectionIndexes:
        raise ValueError('Поле объекта не обнаружено')
    if kind in (table.BSLValueTable, table.BSLValueTableColumn,
                table.BSLValueTableColumnCollection, table.BSLValueTableRow):
        return value
    source_field = getattr(context, '_source_storage_field', None)
    if source_field is not None:
        record = source_field(value)
        if record is not None:
            return record
    if embedded:
        from yadinassi.execution.direct.python_direct_embedded_objects import Fields, owns
        if owns(context, value):
            return Fields(context, value)
    raise BoundaryViolation('direct property receiver is not integrated')

class _VerifiedDatabaseFields:
    """An admitted exact database receiver uses its current owning boundary."""

    __slots__ = ('context', 'value', 'write')

    def __init__(self, context, value, key):
        self.context = context
        self.value = value
        self.write = context.resolve_set_member(value, key) if key is not None else None

    def __getitem__(self, key):
        return self.context.get_member(self.value, key)

    def __setitem__(self, key, value):
        self.write(value)


class _TypedFieldReader:
    __slots__ = ('getter', 'context', 'value')

    def __init__(self, getter, context, value):
        self.getter, self.context, self.value = getter, context, value

    def __getitem__(self, name):
        return self.getter(self.context, self.value, name)


class _BoundSessionWrite:
    __slots__ = ('assign',)

    def __init__(self, assign):
        self.assign = assign

    def __setitem__(self, key, value):
        self.assign(value)


class _ConfigurationDeclaration:
    __slots__ = ('context', 'value')

    def __init__(self, context, value):
        self.context, self.value = context, value

    def __getitem__(self, key):
        return self.context.read_declaration(self.value, key)


class _StandaloneManagerField:
    """Read metadata-defined names on standalone manager namespaces."""

    __slots__ = ('value',)

    def __init__(self, context, value, *, write):
        context._catalog_owner(value, verify=context._verify_context)
        if write:
            raise ValueError('Свойство недоступно для записи')
        self.value = value

    def __getitem__(self, key):
        return self.value.get_index(key)


class _ModuleFieldRead:
    __slots__ = ('context', 'module')

    def __init__(self, context, module):
        self.context = context
        self.module = module

    def __getitem__(self, key):
        return self.context.read_module_field(self.module, key)


class _CallbackFields:
    """Dot access is passive; descriptions still have no item or method protocol."""

    __slots__ = ('value',)

    def __init__(self, value):
        self.value = value

    def __getitem__(self, key):
        return read_callback_field(self.value, key)

    def __setitem__(self, key, value):
        raise ValueError('Свойство недоступно для записи: ' + key)


class _BoundFieldWrite:
    __slots__ = ('write',)

    def __init__(self, write):
        self.write = write

    def __setitem__(self, key, value):
        self.write(value)


class _ValueListDefaultProperties:
    __slots__ = ('value_type',)

    def __init__(self, value_type):
        self.value_type = value_type

    def __getitem__(self, key):
        folded = key.casefold()
        if folded in ('valuetype', 'типзначения'):
            return self.value_type
        if folded in ('availablevalues', 'доступныезначения'):
            return None
        raise ValueError('Поле объекта не обнаружено: ' + key)
