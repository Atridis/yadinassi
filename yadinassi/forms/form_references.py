"""Explicit form-only catalog identities. No generic invocation/native codec grant.

Bindings and descriptors are trusted Python infrastructure, never BSL constructors.
Client replicas have presentation/empty/equality only, not UUIDs or object readers.
"""
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from secrets import token_hex
from threading import get_ident
import re

from yadinassi.db.catalog.catalog_types import BSLCatalogReference, BSLCatalogType
from yadinassi.db.metadata.enum_types import BSLEnumReference
from yadinassi.db.metadata.enum_storage_binding import EnumStorageBinding
from uuid import UUID
from yadinassi.types.values import BSLObject, HostFunction

_MAX_TEXT = 1024
_MAX_IDENTITIES = 4096
_MISSING = object()
_READ_BATCH = ContextVar('owned_form_reference_read', default=None)


class _ReferenceRead:
    def __init__(self, scope, stack):
        self.scope, self._stack = scope, stack
        self.thread = get_ident()
        self.active = True
        self._view = None
        self.normalized, self.presentations = {}, {}
        self.checked_targets = set()
        self._enum_issuers = {}

    def revoke(self):
        self.active = False
        self._view = None
        self.normalized.clear()
        self.presentations.clear()
        self.checked_targets.clear()
        self._enum_issuers.clear()

    def enum_target(self, issuer, enum_id):
        # Canonical issuer identity maps are built only after the actual
        # owned view and the frozen namespace have both been admitted.
        issuer_key = id(issuer)
        targets = self._enum_issuers.get(issuer_key)
        if targets is None:
            issuer._form_namespace(self.view())
            targets = self._enum_issuers[issuer_key] = {}
        result = targets.get(enum_id)
        if result is None:
            references, identities = issuer._form_target(enum_id)
            members = {id(value): (value, identity.int) for identity, value in zip(identities, references)}
            result = targets[enum_id] = (
                references[0], members, {identity: value for value, identity in members.values()})
        return result

    def view(self):
        if not self.active or self.thread != get_ident():
            raise ValueError('expired form reference batch')
        if self._view is None:
            self._view = self._stack.enter_context(self.scope._batch_read())
        return self._view


def active_reference_read(scope):
    captured = _READ_BATCH.get()
    return (captured if captured is not None and captured.scope is scope
            and captured.active and captured.thread == get_ident() else None)


@contextmanager
def reference_batch(scope):
    """Only closed validation/encoding phases; never wrap a BSL or host effect."""
    if scope is None or scope._batch_read is None or active_reference_read(scope) is not None:
        yield
        return
    with ExitStack() as stack:
        batch = _ReferenceRead(scope, stack)
        token = _READ_BATCH.set(batch)
        try:
            yield
        finally:
            # Context copies retain the object. Revoke before releasing any
            # owned read lease so they cannot observe cached authority/labels.
            batch.revoke()
            _READ_BATCH.reset(token)


def _text(value):
    if type(value) is not str or len(value) > _MAX_TEXT or '\x00' in value:
        raise ValueError('bounded reference presentation required')
    return value


@dataclass(frozen=True)
class FormReferenceBinding:
    value_type: BSLCatalogType
    empty: BSLCatalogReference
    validate: object
    presentation: object

    def __post_init__(self):
        if (type(self.value_type) is not BSLCatalogType or self.value_type.family != 'ref'
                or type(self.empty) is not BSLCatalogReference or self.empty.value_type != self.value_type
                or not self.empty.is_empty() or not callable(self.validate) or not callable(self.presentation)):
            raise TypeError('host-owned catalog binding required')


@dataclass(frozen=True)
class FormEnumBinding:
    """Exact canonical storage issuer; no callback or BSL constructor grant."""
    storage: object
    enum_id: UUID
    sources: tuple = ()

    def __post_init__(self):
        if type(self.storage) is not EnumStorageBinding or type(self.enum_id) is not UUID:
            raise TypeError('canonical enum storage binding required')
        self.storage.value_type(self.enum_id)
        if type(self.sources) is not tuple or len(self.sources)>64:
            raise ValueError('bounded enrolled enum issuers required')
        for source in self.sources:
            if type(source) is not EnumStorageBinding or source._domain.database_id!=self.storage._domain.database_id:
                raise ValueError('foreign enum issuer')
            if source.value_type(self.enum_id).metadata_uuid!=self.value_type.metadata_uuid:
                raise ValueError('foreign enum target')

    @property
    def value_type(self): return self.storage.value_type(self.enum_id)
    @property
    def empty(self): return self.storage.assigned(None,self.enum_id)
    def validate(self,value):
        from yadinassi.db.catalog.catalog_backend import BackendError
        for source in (self.storage,*self.sources):
            try:key=source.key(value,self.enum_id)
            except BackendError as error:
                if error.code!='invalid_input':raise
                continue
            return self.storage.value(key,self.enum_id)
        raise ValueError('unregistered enum activation')
    def _adjust_in_batch(self, batch, value):
        empty, members, canonical = batch.enum_target(self.storage, self.enum_id)
        if value is _MISSING:
            return empty
        if type(value) is not BSLEnumReference:
            raise ValueError('foreign reference type/snapshot')
        member = members.get(id(value))
        if member is not None and member[0] is value:
            return value
        for source in self.sources:
            _, members, _ = batch.enum_target(source, self.enum_id)
            member = members.get(id(value))
            if member is not None and member[0] is value:
                return canonical[member[1]]
        raise ValueError('unregistered enum activation')

    def presentation(self,value): return str(self.validate(value))


@dataclass(frozen=True)
class FormEnumTarget:
    title: str

    def __post_init__(self): _text(self.title)


@dataclass(frozen=True, eq=False)
class FormCatalogReference(BSLObject):
    _scope: object = field(repr=False)
    target: int
    key: str | None
    presentation: str

    def __eq__(self, other):
        return (type(other) is type(self) and self._scope is other._scope
                and self.target == other.target and self.key == other.key)

    def __hash__(self):
        return hash((id(self._scope), self.target, self.key))

    def __str__(self):
        return self.presentation

    def is_empty(self):
        return self.key is None

    _bsl_value_isempty = _bsl_proc_isempty = is_empty

    def get_member(self, name):
        if name.casefold() in ("isempty", "пустая"):
            return HostFunction(name, self.is_empty)
        # No inherited reader, UUID, metadata snapshot or GetObject capability.
        raise ValueError('client form reference has no object or UUID access')


@dataclass(frozen=True, eq=False)
class FormEnumReference(FormCatalogReference):
    """Opaque form-local enum value, not a general enum codec."""


@dataclass(frozen=True)
class FormReferenceDescriptor:
    scope: object = field(repr=False)
    target: int

    def __post_init__(self):
        if type(self.scope) is not FormReferenceScope or self.target not in self.scope.targets:
            raise ValueError('registered form reference target required')

    def adjust_value(self, value=_MISSING):
        return self.scope.adjust(self.target, value)


class FormReferenceScope:
    def __init__(self, *, bindings=None, targets=None):
        self.server = bindings is not None
        source = bindings if self.server else targets
        if type(source) is not dict or not 1 <= len(source) <= 128:
            raise ValueError('bounded explicit reference inventory required')
        if any(type(k) is not int or not 1 <= k <= 128 for k in source):
            raise ValueError('numeric reference target required')
        if self.server and any(type(v) not in (FormReferenceBinding,FormEnumBinding) for v in source.values()):
            raise TypeError('host reference bindings required')
        if not self.server:
            for value in source.values():
                if type(value) is not FormEnumTarget: _text(value)
        self.targets = dict(source)
        self.identity = token_hex(16) if self.server else None
        self._issued = {}; self._keys = {}; self._client = {}; self._client_values = {}
        self._owner = None
        self._batch_read = None

    def attach(self, owner):
        if self._owner is not None and self._owner is not owner:
            raise ValueError('reference scope already belongs to another form')
        self._owner = owner

    def wire_type(self,target):
        value=self.targets[target]
        return 'FormEnumRef' if type(value) in (FormEnumBinding,FormEnumTarget) else 'FormCatalogRef'

    def descriptor(self, target):
        return FormReferenceDescriptor(self, target)

    def adjust(self, target, value=_MISSING):
        if target not in self.targets: raise ValueError('unknown reference target')
        if self.server:
            binding = self.targets[target]
            if type(binding) is FormEnumBinding:
                batch = active_reference_read(self)
                if batch is not None:
                    return binding._adjust_in_batch(batch, value)
            if value is _MISSING: value = binding.empty
            expected=BSLEnumReference if type(binding) is FormEnumBinding else BSLCatalogReference
            if type(value) is not expected:
                raise ValueError('foreign reference type/snapshot')
            canonical = binding.validate(value)
            if (type(canonical) is not expected or canonical.value_type != binding.value_type
                    or canonical.reference_uuid != value.reference_uuid):
                raise ValueError('reference ownership validation failed')
            return canonical
        if value is _MISSING:
            value = self._client.get((target, None))
        expected=FormEnumReference if self.wire_type(target)=='FormEnumRef' else FormCatalogReference
        if (type(value) is not expected or value._scope is not self
                or value.target != target or self._client_values.get(id(value)) is not value):
            raise ValueError('unissued client reference')
        return value

    def encode(self, target, value):
        value = self.adjust(target, value)
        if self.server:
            identity = (target, value.reference_uuid)
            if value.is_empty(): key = None
            elif identity in self._keys: key = self._keys[identity]
            else:
                if len(self._keys) >= _MAX_IDENTITIES: raise ValueError('reference identity limit')
                key = token_hex(16); self._keys[identity] = key
            binding = self.targets[target]
            # The batch adjustment has already proven this exact canonical
            # enum value; its presentation has no live callback.
            presentation = _text(str(value) if type(binding) is FormEnumBinding
                                 and active_reference_read(self) is not None else binding.presentation(value))
            if key is None and presentation != '':
                raise ValueError('empty reference presentation must be empty')
            self._issued[(target, key)] = value
        else: key, presentation = value.key, value.presentation
        return {'type':self.wire_type(target),'scope':self.identity,'target':target,'key':key,'text':presentation}

    def decode(self, target, packet):
        if (type(packet) is not dict or set(packet) != {'type','scope','target','key','text'}
                or target not in self.targets or packet['type'] != self.wire_type(target) or type(packet['target']) is not int
                or packet['target'] != target or target not in self.targets
                or type(packet['scope']) is not str or not re.fullmatch('[0-9a-f]{32}', packet['scope'])
                or packet['key'] is not None and (type(packet['key']) is not str or not re.fullmatch('[0-9a-f]{32}', packet['key']))):
            raise ValueError('invalid scoped reference packet')
        presentation = _text(packet['text'])
        if packet['key'] is None and presentation != '':
            raise ValueError('empty reference presentation must be empty')
        if self.identity is not None and packet['scope'] != self.identity:
            raise ValueError('foreign reference scope')
        if self.server:
            value = self._issued.get((target,packet['key']))
            if value is None or self.encode(target,value) != packet:
                raise ValueError('unissued or modified reference')
            return value
        self.identity = packet['scope']
        key = (target,packet['key'])
        old = self._client.get(key)
        if old is not None and old.presentation == presentation: return old
        if old is None and len(self._client) >= _MAX_IDENTITIES + len(self.targets):
            raise ValueError('reference identity limit')
        proxy=FormEnumReference if self.wire_type(target)=='FormEnumRef' else FormCatalogReference
        value = proxy(self,target,packet['key'],presentation)
        if len(self._client_values) >= _MAX_IDENTITIES * 2:
            raise ValueError("reference presentation allocation limit")
        self._client[key] = value
        self._client_values[id(value)] = value
        return value


def is_reference(kind):
    return type(kind) is FormReferenceDescriptor


def adjust(kind, value=_MISSING):
    if is_reference(kind): return kind.adjust_value(value)
    from .form_model import scalar
    return scalar(kind.adjust_value()) if value is _MISSING else scalar(kind.adjust_value(scalar(value)))


def encode(kind, value, scalar_encoder):
    return kind.scope.encode(kind.target,value) if is_reference(kind) else scalar_encoder(value)


def decode(kind, packet, scalar_decoder):
    return kind.scope.decode(kind.target,packet) if is_reference(kind) else scalar_decoder(packet)


def require_scope(kind, session):
    if is_reference(kind) and kind.scope is not session.reference_scope:
        raise ValueError('descriptor belongs to another form reference scope')
