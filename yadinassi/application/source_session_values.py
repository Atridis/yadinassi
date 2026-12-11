"""Immutable source session values, without object-reference grants."""
from decimal import Decimal
from yadinassi.temporal.dates import BSLDate
from yadinassi.collections.maps import BSLFixedMap
from yadinassi.collections.structures import BSLFixedStructure
from yadinassi.types.values import BSLFixedArray, BSLType
from yadinassi.types.unique_identifiers import BSLUUID
from yadinassi.formats.storage.value_storage import BSLValueStorage
from yadinassi.types.type_descriptions import BSLTypeDescription

def validate_session_value(value):
    pending = [(value, False)]
    active = set()
    checked = set()
    while pending:
        item, leaving = pending.pop()
        kind = type(item)
        if leaving:
            active.remove(id(item))
            checked.add(id(item))
        elif item is None or kind in (bool, BSLUUID, str, int):
            continue
        elif kind is Decimal:
            if not item.is_finite():
                raise TypeError('source session value must be finite')
        elif kind is BSLDate:
            item.require_known()
        elif kind is BSLTypeDescription:
            if any(type(t) is not BSLType for t in item.types):
                raise TypeError('source session reference type descriptions are not supported')
        elif kind is BSLValueStorage:
            if id(item) not in checked:
                _validate_storage(item)
                checked.add(id(item))
        elif kind in (BSLFixedArray, BSLFixedMap, BSLFixedStructure):
            identity = id(item)
            if identity in checked:
                continue
            if identity in active:
                raise ValueError('source session value cycle')
            active.add(identity)
            pending.append((item, True))
            children = (item.items if kind is BSLFixedArray
                        else (x for pair in item._items.values() for x in pair))
            pending.extend((child, False) for child in children)
        else:
            raise TypeError('mutable or unsupported value in source session parameter')


def _validate_storage(storage):
    from yadinassi.formats.storage.value_storage import Snapshot
    snapshot = object.__getattribute__(storage, '_snapshot')
    if type(snapshot) is not Snapshot:
        raise TypeError('invalid source session ValueStorage snapshot')
    pending = [object.__getattribute__(snapshot, '_root')]
    seen = set()
    while pending:
        item = pending.pop()
        kind = type(item)
        if kind is tuple:
            identity = id(item)
            if identity not in seen:
                seen.add(identity)
                pending.extend(item)
        elif kind is Decimal:
            if not item.is_finite():
                raise TypeError('invalid source session snapshot number')
        elif item is not None and kind not in (bool, int, str, bytes):
            raise TypeError('invalid source session snapshot payload')
