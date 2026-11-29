"""Admit passive native storage to generated Python property access.

Unported receivers fail closed. Do not fall back to context-wide member
resolution or invoke an arbitrary Python receiver's protocol.
"""
from decimal import Decimal
from yadinassi.execution.direct.python_direct_plain_map import PlainFixedMap, PlainMap
from yadinassi.temporal.dates import BSLDate
from yadinassi.collections.value_lists import BSLValueList, BSLValueListItem
from yadinassi.collections.structures import BSLFixedStructure, BSLKeyAndValue, BSLStructure
from yadinassi.collections.value_tables import (BSLValueTable, BSLValueTableColumn,
    BSLValueTableColumnCollection, BSLValueTableRow)

from yadinassi.collections.search_directions import BSLSearchDirections
from yadinassi.collections.sort_directions import BSLSortDirections
from yadinassi.formats.json.json_processing import BSLJSONLineBreaks, BSLJSONValueTypes, BSLJSONReader, BSLJSONWriter
from yadinassi.formats.regex.regex_functions import BSLRegexGroup, BSLRegexResult
from yadinassi.formats.xml.xml_io import BSLXMLReader, XML_NODE_TYPES
from yadinassi.numeric.round_modes import ROUND_MODES
from yadinassi.streams.file_io import BSLFile, TEXT_ENCODINGS
from yadinassi.forms.form_model import (
    BSLClientApplicationForm, BSLFormAttribute, BSLFormButton, BSLFormCommand,
    BSLFormField, BSLFormTable, BSLFormGroup, BSLFormItems, BSLFormCommands, FORM_FIELD_VIEWS,
)
from yadinassi.text.chars import CHARS
from yadinassi.types.error_info import ERROR_CATEGORIES, _DIRECT_SNAPSHOT_ABI
from yadinassi.types.type_descriptions import BSLTypeDescription
from yadinassi.types.values import BSLFixedArray, NULL
from yadinassi.runtime import _Module
from yadinassi.db.catalog.catalogs import BSLCatalogObject, BSLCatalogs
from yadinassi.db.catalog.catalog_types import BSLCatalogReference
from yadinassi.db.catalog.catalog_sections import BSLCatalogSectionRow
from yadinassi.db.document.documents import BSLDocumentObject, BSLDocuments
from yadinassi.db.document.document_types import BSLDocumentReference
from yadinassi.db.document.document_lines import BSLDocumentLine
from yadinassi.db.document.document_posting_values import DOCUMENT_WRITE_MODES
from yadinassi.db.query.queries import BSLQuery, BSLQueryResultSelection
from yadinassi.db.metadata.enumerations import BSLEnumerations, BSLEnumManager
from yadinassi.execution.direct.python_direct_database import CatalogBoundary, _REGISTER_TYPES
from yadinassi.execution.direct.python_direct_live_metadata import (
    TYPE_IDS as LIVE_METADATA_TYPES, owns_unconfigured, require_standalone as require_live_metadata, UnconfiguredField,
)
from yadinassi.db.registers.information_registers import BSLInformationRegisters
from yadinassi.configuration.source_manager_modules import SourceManagers
from yadinassi.db.metadata.source_constants_runtime import SourceConstants
from yadinassi.types.type_qualifiers import (
    BSLAllowedSigns, BSLAllowedLengths, BSLDateFractionsNamespace,
    BSLNumberQualifiers, BSLStringQualifiers, BSLDateQualifiers, BSLBinaryDataQualifiers,
)

from .direct_boundaries import BoundaryViolation
from .direct_structure import _DirectStructure


_FORM_PROPERTY_TYPES = frozenset(map(id, (
    BSLClientApplicationForm, BSLFormAttribute, BSLFormButton, BSLFormCommand,
    BSLFormField, BSLFormTable, BSLFormGroup, BSLFormItems, BSLFormCommands,
)))

_LOCAL_PROPERTY_TYPES = frozenset(map(id, (
    BSLValueTable, BSLValueTableColumnCollection, BSLValueTableColumn,
    BSLValueTableRow, BSLFixedStructure, BSLStructure, BSLValueListItem,
    BSLSortDirections, BSLJSONLineBreaks, BSLJSONValueTypes,
    BSLTypeDescription,
    BSLAllowedSigns, BSLAllowedLengths, BSLDateFractionsNamespace,
    BSLNumberQualifiers, BSLStringQualifiers, BSLDateQualifiers, BSLBinaryDataQualifiers,
)))

_QUALIFIER_PROPERTY_TYPES = frozenset(map(id, (
    BSLAllowedSigns, BSLAllowedLengths, BSLDateFractionsNamespace,
    BSLNumberQualifiers, BSLStringQualifiers, BSLDateQualifiers, BSLBinaryDataQualifiers,
)))


def property_receiver(context, value, *, write=False, key=None):
    kind = type(value)
    if value is None or value is NULL:
        raise ValueError("Значение не является значением объектного типа")
    if kind is int or kind is Decimal or kind is bool or kind is str or kind is BSLDate:
        raise TypeError("Значение не имеет методов или свойств")
    if kind is PlainMap:
        raise ValueError('Поле объекта не обнаружено')
    if kind is BSLXMLReader:
        if getattr(context, '_verify_context', True):
            context._check()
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
    if value is XML_NODE_TYPES and not write and getattr(context, '_verify_context', True) is False:
        return value
    if value is CHARS or kind is _DirectStructure or kind is BSLKeyAndValue:
        return value
    if kind is BSLRegexGroup or kind is BSLRegexResult or kind is BSLSearchDirections:
        if getattr(context, '_verify_context', True):
            context._check()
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
    # Explicit Python embedding can use the same concrete immutable metadata
    # values. No other verified mode receives an additional property protocol.
    if id(kind) in _QUALIFIER_PROPERTY_TYPES:
        vm = getattr(context, 'vm', None)
        if vm is not None and vm.allow_extensions and vm.database_context is None:
            context._check()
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
    if getattr(context, '_known_method_local', False) and context.policy is None:
        from yadinassi.execution.direct import python_direct_value_tree as tree
        if tree.owns(value) and tree._ordinary_read(context):
            return tree.TreeProperties(context, value, write=write)
    from yadinassi.execution.direct.python_direct_names import OPAQUE_ENUM_IDS
    if id(value) in OPAQUE_ENUM_IDS and getattr(context, '_verify_context', True) is False:
        raise ValueError('У значения перечисления нет свойств')
    # Fixed arrays and maps have no dot properties; bracket entries and
    # concrete methods are separate. Do not admit any Python attribute read.
    if (kind is BSLFixedArray or kind is PlainFixedMap) and getattr(context, "_verify_context", True) is False:
        raise ValueError('Поле объекта не обнаружено')
    if kind is SourceManagers or kind is SourceConstants:
        from yadinassi.execution.direct.python_direct_source import SourceBoundary
        if isinstance(context, SourceBoundary):
            from yadinassi.execution.direct.source.python_direct_source_storage import NamespaceField
            return NamespaceField(context, value, write=write)
    if ((kind is BSLCatalogs or kind is BSLDocuments)
            and isinstance(context, CatalogBoundary) and context.vm.database_context is not None):
        return _StandaloneManagerField(context, value, write=write)
    if id(kind) in _REGISTER_TYPES and getattr(context, '_known_method_db', False) and context.policy is None:
        if kind is BSLInformationRegisters:
            return _StandaloneManagerField(context, value, write=write)
        return _RegisterFields(context, value, key if write else None)
    if ((kind is BSLCatalogReference or kind is BSLDocumentReference)
            and getattr(context, '_known_method_db', False) and context.policy is None):
        if write:
            value._require_reference_owner()
            raise ValueError('Поля ссылки недоступны для записи')
        return value
    if ((kind is BSLCatalogObject or kind is BSLDocumentObject)
            and getattr(context, '_known_method_db', False) and context.policy is None):
        context._catalog_owner(value, verify=False)
        return value
    if ((kind is BSLCatalogSectionRow or kind is BSLDocumentLine)
            and getattr(context, '_known_method_db', False) and context.policy is None):
        value._section._require_direct_owner()
        return value
    if kind is BSLQueryResultSelection and not write and getattr(context, '_known_method_db', False):
        return value
    if kind is BSLQuery and getattr(context, '_known_method_db', False):
        value._require_standalone()
        return value
    if id(kind) in LIVE_METADATA_TYPES:
        if getattr(context, '_known_method_db', False) and context.policy is None:
            if write:
                require_live_metadata(value)
                raise ValueError('metadata is read-only')
            return value
        if owns_unconfigured(context, value):
            if write:
                raise ValueError('metadata is read-only')
            return UnconfiguredField(value)
    if ((value is DOCUMENT_WRITE_MODES or kind is BSLEnumerations or kind is BSLEnumManager)
            and getattr(context, '_known_method_db', False) and context.policy is None):
        context._catalog_owner(value, verify=False)
        if write:
            raise ValueError('enumeration property is read-only')
        return value
    if kind is _Module:
        from yadinassi.execution.direct.python_direct_imports import ImportBoundary
        if isinstance(context, ImportBoundary):
            if write:
                return _ModuleFieldWrite(context.bind_module_field(value, key))
            return _ModuleFieldRead(context, value)
    from yadinassi.execution.direct.python_direct_catalog_preparation import CatalogPreparationBoundary
    from yadinassi.execution.direct.python_direct_form_events import ProductEventBoundary
    if type(context) is CatalogPreparationBoundary or type(context) is ProductEventBoundary:
        return context.preparation_properties(value, write=write)
    source_field = getattr(context, '_source_storage_field', None)
    if source_field is not None:
        record = source_field(value)
        if record is not None:
            return record
    raise BoundaryViolation('direct property receiver is not integrated')

class _RegisterFields:
    """Typed standalone register properties keep ownership on lookup and write."""

    __slots__ = ('context', 'value', 'write')

    def __init__(self, context, value, key):
        self.context = context
        self.value = value
        self.write = context.resolve_set_member(value, key) if key is not None else None

    def __getitem__(self, key):
        return self.context.get_member(self.value, key)

    def __setitem__(self, key, value):
        self.write(value)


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


class _ModuleFieldWrite:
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
