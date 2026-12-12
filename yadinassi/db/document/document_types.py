"""Read-only document identities scoped to one interpreter metadata snapshot.

Metadata UUID identifies the document; record UUID identifies an item in it. No
native type GUID or codec representation is inferred from either identifier.
Cross-snapshot identity/transport is deliberately outside this offline profile.
"""
from dataclasses import dataclass, field
from uuid import UUID

from yadinassi.types.unique_identifiers import BSLUUID
from yadinassi.types.values import BSLObject, HostFunction


@dataclass(frozen=True, slots=True, eq=False)
class BSLDocumentType(BSLObject):
    metadata_uuid: UUID
    name: str
    snapshot: object = field(repr=False)
    family: str = "ref"

    def __post_init__(self):
        if type(self.family) is not str or self.family not in ("ref", "manager", "selection", "object"):
            raise ValueError("unsupported document type family")
        if type(self.metadata_uuid) is not UUID:
            raise TypeError('document metadata identity requires UUID')
        if type(self.name) is not str or not self.name or len(self.name) > 256:
            raise ValueError('document type requires a bounded metadata name')

    def __eq__(self, other):
        return (type(other) is BSLDocumentType and self.snapshot is other.snapshot
                and self.metadata_uuid == other.metadata_uuid and self.family == other.family)

    def __hash__(self):
        return hash((id(self.snapshot), self.metadata_uuid, self.family))

    def __str__(self):
        # Object type presentation is outside the observed neutral identities.
        if self.family == 'object': raise ValueError('document object type presentation is unsupported')
        # Native41256261065: presentation is not the Type lookup name.
        return {'ref': self.name, 'manager': 'Документ менеджер: ' + self.name,
                'selection': 'Документ выборка: ' + self.name}[self.family]


@dataclass(frozen=True, slots=True)
class BSLDocumentReference(BSLObject):
    value_type: BSLDocumentType
    reference_uuid: UUID
    metadata: object = field(default=None, compare=False, hash=False, repr=False)
    read_member: object = field(default=None, compare=False, hash=False, repr=False)

    get_object: object = field(default=None, compare=False, hash=False, repr=False)

    def __post_init__(self):
        if self.get_object is not None and not callable(self.get_object):
            raise TypeError('document object reader must be callable')
        if type(self.value_type) is not BSLDocumentType or type(self.reference_uuid) is not UUID:
            raise TypeError('document reference requires document type and record UUID')
        if self.value_type.family != 'ref':
            raise TypeError('document reference requires reference type family')
        if self.read_member is not None and not callable(self.read_member):
            raise TypeError('document reference reader must be callable')

    def is_empty(self):
        return self.reference_uuid.int == 0

    def _standalone_object_reader(self):
        from types import MethodType
        from yadinassi.db.document.documents import BSLDocumentManager, _DIRECT_DOCUMENT_OBJECT_READER
        from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation

        if type(self) is not BSLDocumentReference:
            raise BoundaryViolation('unregistered or foreign database receiver')
        reader = self.get_object
        if type(reader) is not MethodType or reader.__func__ is not _DIRECT_DOCUMENT_OBJECT_READER:
            raise BoundaryViolation('unregistered or foreign database receiver')
        manager = reader.__self__
        if (type(manager) is not BSLDocumentManager or self.value_type is not manager._value_type
                or self.metadata is not manager._metadata):
            raise BoundaryViolation('unregistered or foreign database receiver')
        manager._require_standalone()
        return reader

    def _bsl_value_getobject(self):
        if type(self) is BSLDocumentReference and self.get_object is None and self.read_member is None:
            from yadinassi.db.document.source_document_runtime import direct_source_reference_object
            return direct_source_reference_object(self)
        return self._standalone_object_reader()(self)

    _bsl_proc_getobject = _bsl_value_getobject

    def _require_reference_owner(self):
        if type(self) is BSLDocumentReference and self.get_object is None and self.read_member is None:
            from yadinassi.db.document.source_document_runtime import direct_source_reference_owner
            direct_source_reference_owner(self)
        else:
            self._standalone_object_reader()

    def _bsl_value_isempty(self):
        self._require_reference_owner()
        return self.is_empty()

    _bsl_proc_isempty = _bsl_value_isempty

    def _bsl_value_uuid(self):
        self._require_reference_owner()
        return self.unique_identifier()

    _bsl_proc_uuid = _bsl_value_uuid

    def unique_identifier(self):
        return BSLUUID(str(self.reference_uuid))

    def __getitem__(self, name):
        from types import MethodType
        from .documents import _DIRECT_DOCUMENT_FIELD_READER
        from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation

        manager = self._standalone_object_reader().__self__
        field_reader = self.read_member
        if (type(field_reader) is not MethodType or field_reader.__self__ is not manager
                or field_reader.__func__ is not _DIRECT_DOCUMENT_FIELD_READER):
            raise BoundaryViolation('unregistered or foreign database field reader')
        return self.get_member(name)

    def get_metadata(self):
        if self.metadata is None:
            raise ValueError('document reference metadata is unavailable')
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
            if self.get_object is None: raise ValueError('document object reader unavailable')
            return HostFunction(name, lambda:self.get_object(self))
        if key in ('metadata', 'метаданные'):
            return HostFunction(name, self.get_metadata)
        if self.read_member is not None:
            return self.read_member(self, name)
        return super(BSLDocumentReference, self).get_member(name)

    def __str__(self):
        if self.is_empty():
            return ''
        # !todo Native document presentation depends on configuration; measure
        # before exposing anything, never leak a Python repr or invent a format.
        raise ValueError('document reference presentation is unsupported')

# Definition-time type identities inspected by live Metadata.FindByType.
_DIRECT_LIVE_METADATA_TYPE=BSLDocumentType
_DIRECT_LIVE_METADATA_TYPE_ABI=tuple((cls,cls.__mro__,tuple(vars(cls).items())) for cls in BSLDocumentType.__mro__)
