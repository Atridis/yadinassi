"""Read-only catalog identities scoped to one interpreter metadata snapshot.

Metadata UUID identifies the catalog; record UUID identifies an item in it. No
native type GUID or codec representation is inferred from either identifier.
Cross-snapshot identity/transport is deliberately outside this offline profile.
"""
from dataclasses import dataclass, field
from uuid import UUID

from yadinassi.types.unique_identifiers import BSLUUID
from yadinassi.types.values import BSLObject, HostFunction


@dataclass(frozen=True, slots=True, eq=False)
class BSLCatalogType(BSLObject):
    metadata_uuid: UUID
    name: str
    snapshot: object = field(repr=False)
    family: str = "ref"

    def __post_init__(self):
        if type(self.family) is not str or self.family not in ("ref", "manager", "selection", "object"):
            raise ValueError("unsupported catalog type family")
        if type(self.metadata_uuid) is not UUID:
            raise TypeError('catalog metadata identity requires UUID')
        if type(self.name) is not str or not self.name or len(self.name) > 256:
            raise ValueError('catalog type requires a bounded metadata name')

    def __eq__(self, other):
        return (type(other) is BSLCatalogType and self.snapshot is other.snapshot
                and self.metadata_uuid == other.metadata_uuid and self.family == other.family)

    def __hash__(self):
        return hash((id(self.snapshot), self.metadata_uuid, self.family))

    def __str__(self):
        # Native41214218572: presentation is not the Type lookup name.
        return {'ref': self.name, 'manager': 'Справочник менеджер: ' + self.name,
                'selection': 'Справочник выборка: ' + self.name, 'object': 'Справочник объект: ' + self.name}[self.family]


@dataclass(frozen=True, slots=True)
class BSLCatalogReference(BSLObject):
    value_type: BSLCatalogType
    reference_uuid: UUID
    metadata: object = field(default=None, compare=False, hash=False, repr=False)
    read_member: object = field(default=None, compare=False, hash=False, repr=False)

    get_object: object = field(default=None, compare=False, hash=False, repr=False)

    def __post_init__(self):
        if type(self.value_type) is not BSLCatalogType or type(self.reference_uuid) is not UUID:
            raise TypeError('catalog reference requires catalog type and record UUID')
        if self.value_type.family != 'ref':
            raise TypeError('catalog reference requires reference type family')
        if self.get_object is not None and not callable(self.get_object):
            raise TypeError('catalog object reader must be callable')
        if self.read_member is not None and not callable(self.read_member):
            raise TypeError('catalog reference reader must be callable')

    def is_empty(self):
        return self.reference_uuid.int == 0

    def _standalone_object_reader(self):
        from types import MethodType
        from yadinassi.db.catalog.catalogs import BSLCatalogManager, _DIRECT_CATALOG_OBJECT_READER
        from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation

        if type(self) is not BSLCatalogReference:
            raise BoundaryViolation('unregistered or foreign database receiver')
        reader = self.get_object
        if type(reader) is not MethodType:
            raise BoundaryViolation('unregistered or foreign database receiver')
        manager = reader.__self__
        if (type(manager) is not BSLCatalogManager or reader.__func__ is not _DIRECT_CATALOG_OBJECT_READER
                or self.value_type is not manager._value_type or self.metadata is not manager._metadata):
            raise BoundaryViolation('unregistered or foreign database receiver')
        manager._require_standalone()
        return reader

    def _bsl_value_getobject(self):
        if type(self) is BSLCatalogReference and self.get_object is None and self.read_member is None:
            from yadinassi.db.catalog.source_catalog_runtime import direct_source_reference_object
            return direct_source_reference_object(self)
        return self._standalone_object_reader()(self)

    _bsl_proc_getobject = _bsl_value_getobject

    def _bsl_value_isempty(self):
        # The enrolled package gets an emptiness witness without a live reader.
        if type(self) is BSLCatalogReference and self.get_object is None and self.read_member is None:
            from yadinassi.execution.direct.python_direct_form_catalog import admit_package_reference
            if admit_package_reference(self):
                return self.is_empty()
        self._require_reference_owner()
        return self.is_empty()

    _bsl_proc_isempty = _bsl_value_isempty

    def unique_identifier(self):
        return BSLUUID(str(self.reference_uuid))

    def _bsl_value_uuid(self):
        self._require_reference_owner()
        return self.unique_identifier()

    _bsl_proc_uuid = _bsl_value_uuid

    def _require_reference_owner(self):
        if type(self) is BSLCatalogReference and self.get_object is None and self.read_member is None:
            from yadinassi.db.catalog.source_catalog_runtime import direct_source_reference_owner
            direct_source_reference_owner(self)
        else:
            self._standalone_object_reader()

    def __getitem__(self, name):
        from types import MethodType
        from .catalogs import _DIRECT_CATALOG_FIELD_READER
        from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation

        manager = self._standalone_object_reader().__self__
        field_reader = self.read_member
        if (type(field_reader) is not MethodType or field_reader.__self__ is not manager
                or field_reader.__func__ is not _DIRECT_CATALOG_FIELD_READER):
            raise BoundaryViolation('unregistered or foreign database field reader')
        return self.get_member(name)

    def get_metadata(self):
        if self.metadata is None:
            raise ValueError('catalog reference metadata is unavailable')
        return self.metadata

    def _bsl_value_metadata(self):
        self._require_reference_owner()
        return self.get_metadata()

    _bsl_proc_metadata = _bsl_value_metadata

    def get_member(self, name):
        key = name.casefold()
        if key in ('ref', 'ссылка'):
            return self
        if key in ('isempty', 'пустая'):
            return HostFunction(name, self.is_empty)
        if key in ('uuid', 'уникальныйидентификатор'):
            return HostFunction(name, self.unique_identifier)
        if key in ('getobject', 'получитьобъект'):
            if self.get_object is None:raise ValueError('catalog object reader unavailable')
            return HostFunction(name, lambda:self.get_object(self))
        if key in ('metadata', 'метаданные'):
            return HostFunction(name, self.get_metadata)
        if self.read_member is not None:
            return self.read_member(self, name)
        return super(BSLCatalogReference, self).get_member(name)

    def __str__(self):
        if self.is_empty():
            return ''
        # Never expose a Python dataclass repr or substitute the record UUID for
        # native presentation. The owning catalog adapter supplies Description.
        if self.read_member is None:
            raise ValueError('catalog reference presentation is unavailable')
        value = self.read_member(self, 'Description')
        if type(value) is not str:
            raise ValueError('catalog reference presentation is unsupported')
        return value

# Definition-time type identities inspected by live Metadata.FindByType.
_DIRECT_LIVE_METADATA_TYPE=BSLCatalogType
_DIRECT_LIVE_METADATA_TYPE_ABI=tuple((cls,cls.__mro__,tuple(vars(cls).items())) for cls in BSLCatalogType.__mro__)
