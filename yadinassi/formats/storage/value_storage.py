"""Bounded ValueStorage snapshot; not a platform codec or interchange format.

Shared children are copied per occurrence; cycles fail
closed. Only two shared-array shapes were measured on 8.3.27.1508. No database
support is implied. Optional Deflation compresses string/binary leaves
without introducing a platform interchange format.
"""
from dataclasses import dataclass, field
from decimal import Decimal
import sys

try:
    from _decimal import Decimal as _CDecimal
except ImportError:
    _CDecimal = None

from yadinassi.temporal.dates import BSLDate
from yadinassi.streams import data_compression as _direct_compression
from yadinassi.streams.data_compression import BSLDeflation, compression_degree, compress_payload, expand_payload
from yadinassi.streams.file_io import BSLBinaryData
from yadinassi.collections.maps import BSLFixedMap, BSLMap, _key as map_key
from yadinassi.collections.structures import BSLFixedStructure, BSLStructure, _key as structure_key
from yadinassi.types.unique_identifiers import BSLUUID
from yadinassi.collections.value_tables import BSLValueTable
from .value_storage_table import TableSnapshotError, restore_table, take_table
from yadinassi.types.values import BSLArray, BSLFixedArray, BSLObject, HostFunction, NULL
from yadinassi.execution.direct.python_direct_plain_array import PlainArray as _PlainArray
from yadinassi.execution.direct.python_direct_plain_map import (
    PlainMap as _PlainMap, PlainFixedMap as _PlainFixedMap, _DIRECT_FIXED_MAP_STORAGE,
    native_map_items, native_map_storage_key,
)

_NATIVE_TRUE_KEY = native_map_storage_key(True)
_NATIVE_FALSE_KEY = native_map_storage_key(False)

class SnapshotError(ValueError):
    """Unsupported type, graph, or source state."""


def _required_field(value, name):
    # Used only after exact-type admission. Bypass per-instance hooks and
    # normalize only a genuinely missing field, not unrelated exceptions.
    try:
        return object.__getattribute__(value, name)
    except AttributeError:
        raise SnapshotError("missing internal snapshot field") from None


def _snapshot_text(text):
    if type(text) is not str:
        raise SnapshotError("snapshot expects exact strings")
    return text


def _validate_decimal(value):
    # Exact built-in Decimal validation, without copying the coefficient.
    if sys.implementation.name != "cpython" or Decimal is not _CDecimal or not value.is_finite():
        raise SnapshotError("unsupported number")


@dataclass(frozen=True, slots=True, repr=False)
class Snapshot:
    # The payload consists only of immutable builtin primitives and tuples.
    # This is a private, trusted in-process value, not an external format.
    _root: tuple = field(repr=False)


def _native_map_key(kind):
    return kind is str or kind is Decimal or kind is bool or kind is int or kind is type(None)


class _Capture:
    def __init__(self, root, degree=0, *, source_direct=False, source_no_nested_storage=False):
        self.source_no_nested_storage = source_no_nested_storage
        self.source_direct = source_direct
        self.direct_structure = None
        self.direct_map = None
        if source_direct:
            from yadinassi.execution.codegen.direct_structure import _DirectStructure
            self.direct_structure = _DirectStructure
            from yadinassi.execution.codegen.direct_collections import _TypedMap
            self.direct_map = _TypedMap
        self.degree = degree
        # Active recursion path detects cycles; sibling aliases are copied.
        self.active = set()

    def remember(self, value):
        identity = id(value)
        if identity in self.active:
            raise SnapshotError("cyclic values are not supported")
        self.active.add(identity)

    def compressed(self, tag, data):
        packed = compress_payload(data, self.degree)
        return (tag, packed, len(data))

    def take(self, value):
        kind = type(value)
        identity_bearing = (kind is BSLArray or kind is BSLFixedArray
                            or kind is BSLStructure or kind is BSLFixedStructure
                            or kind is BSLMap or kind is BSLFixedMap
                            or kind is BSLBinaryData or kind is BSLValueStorage
                            or kind is BSLValueTable
                            or self.source_direct and (kind is list or kind is _PlainArray or kind is _PlainMap
                                                       or kind is _PlainFixedMap or kind is self.direct_structure
                                                       or kind is self.direct_map))
        if identity_bearing:
            self.remember(value)
        try:
            return self._take(value)
        finally:
            if identity_bearing:
                self.active.remove(id(value))

    def _take(self, value):
        kind = type(value)
        if value is None:
            return ("undefined",)
        if value is NULL:
            return ("null",)
        if kind is bool:
            return ("boolean", value)
        if kind is int and self.source_direct:
            value, kind = Decimal(value), Decimal
        if kind is Decimal:
            _validate_decimal(value)
            return ("number", value)
        if kind is str:
            text = _snapshot_text(value)
            return (self.compressed('string_zlib', text.encode('utf-8', errors='surrogatepass'))
                    if self.degree else ('string', text))
        if kind is BSLDate:
            ticks = _required_field(value, "ticks")
            boundary = _required_field(value, "boundary")
            if type(ticks) is not int or type(boundary) is not bool:
                raise SnapshotError("invalid date state")
            # Check internal consistency before publishing the snapshot.
            BSLDate(ticks, boundary)
            return ("date", ticks, boundary)
        if kind is BSLUUID:
            text = _snapshot_text(_required_field(value, "text"))
            if BSLUUID(text).text != text:
                raise SnapshotError("invalid UUID state")
            return ("uuid", text)
        if kind is BSLBinaryData:
            data = _required_field(value, "_data")
            if type(data) is not bytes:
                raise SnapshotError("invalid binary data state")
            return self.compressed('binary_zlib', data) if self.degree else ('binary', data)
        if kind is BSLValueStorage:
            if self.source_no_nested_storage:
                raise SnapshotError("nested ValueStorage is not integrated in the direct source constructor")
            # Capture the nested payload with the same type and graph rules.
            return ("storage", self.take(BSLValueStorage.get(value)))
        if kind is BSLValueTable:
            try:
                return take_table(value, encode=self.take,
                                  charge_text=_snapshot_text)
            except TableSnapshotError:
                raise SnapshotError("unsupported or invalid table snapshot") from None
        if self.source_direct:
            if kind is list or kind is _PlainArray:
                return ("array", tuple(self.take(item) for item in list.__iter__(value)))
            if kind is _PlainMap:
                entries = []
                for key, item in native_map_items(value):
                    if not _native_map_key(type(key)):
                        raise SnapshotError("invalid native map key")
                    entries.append((self.take(key), self.take(item)))
                # Preserve direct-map numeric equivalence and the distinct
                # Boolean domain. The existing map tag restores BSLMap.
                return ("native_map", tuple(entries))
            if kind is _PlainFixedMap:
                # The existing fixed-map tag restores the same BSL type. Read
                # only the retained backing slot, not mutable receiver hooks.
                try:
                    backing = _DIRECT_FIXED_MAP_STORAGE.__get__(value, _PlainFixedMap)
                except AttributeError:
                    raise SnapshotError("missing internal snapshot field") from None
                if type(backing) is not dict:
                    raise SnapshotError("invalid map backing")
                entries = []
                for key, item in dict.items(backing):
                    # Decode only canonical Boolean sentinels. No dict probes
                    # or unwrap of identity/value-key objects from the backing.
                    if key is _NATIVE_TRUE_KEY:
                        key = True
                    elif key is _NATIVE_FALSE_KEY:
                        key = False
                    elif type(key) is bool or not _native_map_key(type(key)):
                        raise SnapshotError("invalid native map key")
                    entries.append((self.take(key), self.take(item)))
                return ("fixed_map", tuple(entries))
            if kind is self.direct_map:
                captured = []; canonical_keys = set()
                for token, pair in dict.items(value):
                    if (type(token) is not tuple or len(token) != 2
                            or type(pair) is not tuple or len(pair) != 2):
                        raise SnapshotError("invalid map entry")
                    key, item = pair
                    encoded_key = self.take(key)
                    encoded_item = self.take(item)
                    expected = ((type(key), key) if type(key) in (Decimal, bool, str, type(None))
                                else (object, id(key)))
                    if (token[0] is not expected[0] or type(token[1]) is not type(expected[1])
                            or token[1] != expected[1]):
                        raise SnapshotError("inconsistent direct map key")
                    canonical = map_key(key)
                    if canonical in canonical_keys:
                        raise SnapshotError("colliding direct map keys")
                    canonical_keys.add(canonical)
                    captured.append((encoded_key, encoded_item))
                return ("map", tuple(captured))
            if kind is self.direct_structure:
                captured = []
                for key, pair in dict.items(value):
                    if type(key) is not str or type(pair) is not tuple or len(pair) != 2:
                        raise SnapshotError("invalid structure entry")
                    name, item = pair
                    _snapshot_text(name)
                    if key != structure_key(name):
                        raise SnapshotError("inconsistent structure key")
                    captured.append((name, self.take(item)))
                return ("structure", tuple(captured))
        if kind is BSLArray or kind is BSLFixedArray:
            items = _required_field(value, "items")
            expected = list if kind is BSLArray else tuple
            if type(items) is not expected:
                raise SnapshotError("invalid array backing")
            tag = "array" if kind is BSLArray else "fixed_array"
            return (tag, tuple(self.take(item) for item in items))
        if kind is BSLStructure or kind is BSLFixedStructure:
            entries = _required_field(value, "_items")
            if type(entries) is not dict:
                raise SnapshotError("invalid structure backing")
            captured = []
            for key, pair in entries.items():
                if type(key) is not str or type(pair) is not tuple or len(pair) != 2:
                    raise SnapshotError("invalid structure entry")
                name, item = pair
                _snapshot_text(name)
                if key != structure_key(name):
                    raise SnapshotError("inconsistent structure key")
                captured.append((name, self.take(item)))
            tag = "structure" if kind is BSLStructure else "fixed_structure"
            return (tag, tuple(captured))
        if kind is BSLMap or kind is BSLFixedMap:
            entries = _required_field(value, "_items")
            if type(entries) is not dict:
                raise SnapshotError("invalid map backing")
            captured = []
            for token, pair in entries.items():
                if (type(token) is not tuple or len(token) != 2
                        or type(pair) is not tuple or len(pair) != 2):
                    raise SnapshotError("invalid map entry")
                key, item = pair
                # Admission happens before map_key so no extension object hooks
                # or arbitrary host objects can influence reconstruction.
                encoded_key = self.take(key)
                encoded_item = self.take(item)
                expected = map_key(key)
                if (token[0] is not expected[0]
                        or type(token[1]) is not type(expected[1])):
                    raise SnapshotError("inconsistent map key")
                if type(token[1]) is Decimal:
                    _validate_decimal(token[1])
                if token[1] != expected[1]:
                    raise SnapshotError("inconsistent map key")
                captured.append((encoded_key, encoded_item))
            tag = "map" if kind is BSLMap else "fixed_map"
            return (tag, tuple(captured))
        raise SnapshotError("unsupported snapshot type")


def capture(value, *, compression=None, _source_direct=False, _source_no_nested_storage=False):
    """Build a bounded immutable snapshot, or fail without publishing one."""
    return Snapshot(_Capture(value, compression_degree(compression), source_direct=_source_direct is True,
                             source_no_nested_storage=_source_no_nested_storage is True).take(value))


class _Restore:
    """Validate private snapshots before restoring their values."""
    def __init__(self, expand):
        self.expand = expand

    def take(self, node):
        if type(node) is not tuple or not node or type(node[0]) is not str:
            raise SnapshotError("invalid internal snapshot")
        tag = node[0]
        if tag == "undefined" and len(node) == 1:
            return None
        if tag == "null" and len(node) == 1:
            return NULL
        if tag == "boolean" and len(node) == 2 and type(node[1]) is bool:
            return node[1]
        if tag == "number" and len(node) == 2 and type(node[1]) is Decimal:
            _validate_decimal(node[1])
            return node[1]
        if tag == "string" and len(node) == 2:
            return _snapshot_text(node[1])
        if tag in ('string_zlib', 'binary_zlib') and len(node) == 3:
            try:
                data = self.expand(tag, node[1], node[2])
                if tag == 'string_zlib':
                    return _snapshot_text(data.decode('utf-8', errors='surrogatepass'))
            except (ValueError, UnicodeError):
                raise SnapshotError('invalid compressed snapshot payload') from None
            return BSLBinaryData.from_bytes(data)
        if tag == "date" and len(node) == 3:
            return BSLDate(node[1], node[2])
        if tag == "uuid" and len(node) == 2:
            text = _snapshot_text(node[1])
            result = BSLUUID(text)
            if result.text != text:
                raise SnapshotError("invalid UUID state")
            return result
        if tag == "binary" and len(node) == 2 and type(node[1]) is bytes:
            return BSLBinaryData.from_bytes(node[1])
        if tag == "value_table":
            try:
                return restore_table(node, decode=self.take,
                                     charge_text=_snapshot_text)
            except TableSnapshotError:
                raise SnapshotError("unsupported or invalid table snapshot") from None
        if tag == "storage" and len(node) == 2:
            # Validate the complete immutable child tree before returning it.
            self.take(node[1])
            return BSLValueStorage._from_snapshot(Snapshot(node[1]))
        if (tag in ("array", "fixed_array", "structure", "fixed_structure", "map", "fixed_map", "native_map")
                and len(node) == 2 and type(node[1]) is tuple):
            body = node[1]
            if tag in ("array", "fixed_array"):
                items = [self.take(item) for item in body]
                if tag == "array":
                    result = BSLArray()
                    result.items = items
                else:
                    result = object.__new__(BSLFixedArray)
                    result.items = tuple(items)
                return result
            if tag in ("structure", "fixed_structure"):
                result = BSLStructure()
                for pair in body:
                    if type(pair) is not tuple or len(pair) != 2:
                        raise SnapshotError("invalid structure snapshot")
                    name = _snapshot_text(pair[0])
                    normalized = structure_key(name)
                    if normalized in result._items:
                        raise SnapshotError("duplicate structure key")
                    result.insert(name, self.take(pair[1]))
                return result if tag == "structure" else BSLFixedStructure(result)
            if tag == "native_map":
                result = _PlainMap()
                for pair in body:
                    if type(pair) is not tuple or len(pair) != 2:
                        raise SnapshotError("invalid map snapshot")
                    key = self.take(pair[0])
                    if not _native_map_key(type(key)):
                        raise SnapshotError("invalid native map key")
                    key = native_map_storage_key(key)
                    if dict.__contains__(result, key):
                        raise SnapshotError("duplicate map key")
                    dict.__setitem__(result, key, self.take(pair[1]))
                return result
            result = BSLMap()
            for pair in body:
                if type(pair) is not tuple or len(pair) != 2:
                    raise SnapshotError("invalid map snapshot")
                key = self.take(pair[0])
                item = self.take(pair[1])
                old_count = len(result._items)
                result.insert(key, item)
                if len(result._items) != old_count + 1:
                    raise SnapshotError("duplicate map key")
            return result if tag == "map" else BSLFixedMap(result)
        raise SnapshotError("invalid internal snapshot")


def restore(snapshot, *, _expand=expand_payload):
    """Validate and restore an in-process snapshot, including nested storage."""
    if type(snapshot) is not Snapshot:
        raise SnapshotError("expected an internal snapshot")
    return _Restore(_expand).take(_required_field(snapshot, "_root"))


class BSLValueStorage(BSLObject):
    """Immutable private snapshot, optionally compressing leaf payloads."""
    __slots__ = ("_snapshot",)

    def __init__(self, value, compression=None, *, _direct_storage_context=None):
        if _direct_storage_context is None:
            self._snapshot = capture(value, compression=compression)
            return
        from yadinassi.execution.direct.python_direct_value_storage import capture_for_storage, check_created_storage
        self._snapshot = capture_for_storage(_direct_storage_context, value, compression)
        check_created_storage(_direct_storage_context, self)

    @classmethod
    def _from_snapshot(cls, snapshot):
        result = object.__new__(cls)
        result._snapshot = snapshot
        return result

    def get(self):
        if type(self) is not BSLValueStorage:
            raise SnapshotError("expected exact ValueStorage")
        return restore(_required_field(self, "_snapshot"))

    _bsl_value_get = _bsl_proc_get = get

    def get_method(self, name):
        if name.casefold() in {"получить", "get"}:
            return HostFunction(name, lambda: BSLValueStorage.get(self))
        return super().get_method(name)

    def __str__(self):
        raise ValueError("ХранилищеЗначения: строковое представление не измерено")


# Definition-time hooks used only by the finite source ValueStorage adapter.
_DIRECT_VALUE_STORAGE_ABI=tuple((cls,name,getattr(cls,name)) for cls,names in (
    (BSLValueStorage,('__new__','__init__','__getattribute__','__setattr__','get','get_method')),
    (Snapshot,('__new__','__init__','__getattribute__','__setattr__')),
    (_Capture,('__new__','__getattribute__','__setattr__','__init__','take','_take','remember','compressed')),
    (_Restore,('__new__','__getattribute__','__setattr__','__init__','take')),
    (BSLDate,('__new__','__init__','__post_init__','__getattribute__','__setattr__','__eq__','__hash__','require_known')),
    (BSLUUID,('__new__','__init__','__getattribute__','__setattr__','__eq__','__hash__')),
) for name in names)
_DIRECT_VALUE_STORAGE_FROM_SNAPSHOT=vars(BSLValueStorage)['_from_snapshot']
_DIRECT_VALUE_STORAGE_FIELDS=((BSLValueStorage,'_snapshot',vars(BSLValueStorage)['_snapshot']),
                              (Snapshot,'_root',vars(Snapshot)['_root']),
                              (_PlainFixedMap,'_snapshot',_DIRECT_FIXED_MAP_STORAGE),
                              (BSLDate,'ticks',vars(BSLDate)['ticks']),
                              (BSLDate,'boundary',vars(BSLDate)['boundary']),
                              (BSLUUID,'text',vars(BSLUUID)['text']))
_DIRECT_VALUE_STORAGE_FUNCTIONS=tuple((name,globals()[name]) for name in (
    'capture','restore','_required_field','_snapshot_text','_validate_decimal','_native_map_key','native_map_items','native_map_storage_key','compression_degree',
    'compress_payload','expand_payload','map_key','structure_key','take_table','restore_table'))

_DIRECT_VALUE_STORAGE_CLASSES=tuple((name,globals()[name]) for name in ('_Capture','_Restore','BSLValueStorage','Snapshot','BSLDate','BSLUUID','_PlainFixedMap'))

_DIRECT_VALUE_STORAGE_DYNAMIC_FIELDS=(
    (_Capture,('source_no_nested_storage','source_direct','direct_structure','direct_map',
               'degree','active')),
    (_Restore,('expand',)),
)

# Source admission seals the finite canonical capture receiver graph, including
# table schema/row/index objects. Full dictionaries also detect newly installed
# data descriptors, which object.__getattribute__ deliberately does not bypass.
from . import value_storage_table as _direct_table_snapshot
_DIRECT_VALUE_STORAGE_RECEIVER_BINDINGS=tuple(
    (module,name,value)
    for module in (sys.modules[__name__],_direct_table_snapshot,_direct_compression)
    for name,value in tuple(vars(module).items())
    if (name.startswith('BSL') or name in ('_PlainArray','_PlainMap') or (module is _direct_table_snapshot and name in ('Schema','TableStorage','SearchIndexes'))) and isinstance(value,type)
)
_DIRECT_VALUE_STORAGE_RECEIVER_CLASSES=tuple(
    (cls,tuple(vars(cls).items()),cls.__mro__)
    for cls in dict.fromkeys(base
        for _,_,receiver in _DIRECT_VALUE_STORAGE_RECEIVER_BINDINGS
        for base in receiver.__mro__)
)

from types import FunctionType as _DirectSnapshotFunctionType
_DIRECT_VALUE_STORAGE_TABLE_FUNCTIONS=tuple(
    (name,value) for name,value in tuple(vars(_direct_table_snapshot).items())
    if type(value) is _DirectSnapshotFunctionType or name == '_INDEX_FIELDS'
)
