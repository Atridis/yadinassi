"""Runtime differences in BSL member, index, and iteration protocols."""
from decimal import Decimal

from yadinassi.collections.maps import BSLMap, BSLFixedMap
from yadinassi.collections.structures import BSLStructure, BSLFixedStructure, BSLKeyAndValue
from yadinassi.execution.direct.python_direct_plain_array import PlainArray
from yadinassi.execution.direct.python_direct_plain_map import PlainFixedMap, PlainMap
from yadinassi.temporal.dates import BSLDate, _DIRECT_EQUALITY_DATE_STATE
from yadinassi.collections.value_lists import BSLValueList, BSLValueListItem
from yadinassi.types.array_index import array_offset
from yadinassi.types.values import BSLObject, _DIRECT_FIXED_COLLECTION_TYPE
from .direct_boundaries import BoundaryViolation
from .direct_structure import _DirectStructure
from .direct_scalar_semantics import _raise_unproven_date_range, opaque_boolean_pair


_TYPE_MRO = vars(type)["__mro__"]
_TYPE_DICT = vars(type)["__dict__"]
# Dates use the existing member policy even though they are not BSLObjects.
_BRACKET_RECEIVER_TYPES = (BSLObject, BSLDate)


_DATE_TYPE, _DATE_BOUNDARY_SLOT = _DIRECT_EQUALITY_DATE_STATE
_IDENTITY_COMPARISONS = frozenset(map(id, (
    list, PlainArray, PlainMap, BSLValueList, BSLValueListItem,
)))


def _require_known_date(value):
    if _DATE_BOUNDARY_SLOT.__get__(value, _DATE_TYPE):
        _raise_unproven_date_range()


def equal_arrays(left, right):
    left_type, right_type = type(left), type(right)
    # Fixed collections, including objects injected by a host subclass, use
    # identity on both sides. Comparing them does not grant method access.
    if left_type is right_type and (left_type is int or left_type is str or left_type is Decimal):
        return left == right
    if (left_type is bool or right_type is bool) and opaque_boolean_pair(left_type, right_type):
        return False
    if (id(left_type) in _IDENTITY_COMPARISONS or id(right_type) in _IDENTITY_COMPARISONS
            or issubclass(left_type, _DIRECT_FIXED_COLLECTION_TYPE)
            or issubclass(right_type, _DIRECT_FIXED_COLLECTION_TYPE)):
        if left_type is _DATE_TYPE:
            _require_known_date(left)
        if right_type is _DATE_TYPE:
            _require_known_date(right)
        return left is right
    return left == right


def unequal_arrays(left, right):
    left_type, right_type = type(left), type(right)
    if left_type is right_type and (left_type is int or left_type is str or left_type is Decimal):
        return left != right
    if (left_type is bool or right_type is bool) and opaque_boolean_pair(left_type, right_type):
        return True
    if (id(left_type) in _IDENTITY_COMPARISONS or id(right_type) in _IDENTITY_COMPARISONS
            or issubclass(left_type, _DIRECT_FIXED_COLLECTION_TYPE)
            or issubclass(right_type, _DIRECT_FIXED_COLLECTION_TYPE)):
        if left_type is _DATE_TYPE:
            _require_known_date(left)
        if right_type is _DATE_TYPE:
            _require_known_date(right)
        return left is not right
    return left != right


def owned_index(context,receiver):
    kind=type(receiver)
    if kind is list or kind is PlainArray:
        return lambda key: receiver[array_offset(receiver,key)]
    if kind is PlainMap or kind is _DirectStructure:
        return receiver.__getitem__
    return context.resolve_member(receiver,'__getitem__')


def read_bracket(context, receiver, key):
    kind=type(receiver)
    if kind is list or kind is PlainArray:
        if type(key) is int and key >= 0:
            try:
                return list.__getitem__(receiver, key)
            except IndexError:
                raise IndexError(f'Индекс массива вне границ: {key}') from None
        return receiver[array_offset(receiver,key)]
    if kind is dict:
        return receiver.get(key)
    if kind is not BSLMap and kind is not BSLFixedMap and issubclass(kind,_BRACKET_RECEIVER_TYPES):
        return context.resolve_member(receiver,'__getitem__')(key)
    return receiver[key]


def write_bracket(context, receiver, key, value):
    kind=type(receiver)
    if kind is list or kind is PlainArray:
        if type(key) is int and key >= 0:
            try:
                list.__setitem__(receiver, key, value)
            except IndexError:
                raise IndexError(f'Индекс массива вне границ: {key}') from None
            return
        key=array_offset(receiver,key)
    elif kind is not BSLMap and kind is not BSLFixedMap and issubclass(kind,_BRACKET_RECEIVER_TYPES):
        context.resolve_member(receiver,'__setitem__')(key,value)
        return
    receiver[key]=value


def owned_set_index(context,value,receiver,key):
    kind=type(receiver)
    if kind is list or kind is PlainArray:
        write_bracket(context, receiver, key, value)
    elif kind is PlainMap or kind is _DirectStructure:
        receiver[key] = value
    else:
        context.resolve_member(receiver,'__setitem__')(key,value)


def owned_iterable(context, iterable):
    kind=type(iterable)
    if kind is list or kind is PlainArray or kind is _DirectStructure:
        return iter(iterable)
    if kind is PlainMap:
        return iterable.bsl_entries()
    return context.resolve_member(iterable,'__iter__')()


def bsl_iterable(context, iterable):
    # PlainMap implements the Python mapping protocol for host callers. Only
    # BSL's loop enumerates its logical pairs instead of its keys.
    kind=type(iterable)
    if kind is list or kind is _DirectStructure:
        return iterable
    if kind is PlainArray:
        return list.__iter__(iterable)
    if kind is PlainMap:
        return iterable.bsl_entries()
    if kind is PlainFixedMap:
        return PlainFixedMap.__iter__(iterable)
    if kind is dict:
        # Host dictionaries already use BSL lookup at the bracket boundary.
        # A BSL loop over that same storage observes pairs, not Python keys.
        return (BSLKeyAndValue(key, value) for key, value in dict.items(iterable))
    if issubclass(kind,BSLObject):
        return context.resolve_member(iterable,'__iter__')()
    # Exact Python values retain their existing data/error behavior. A
    # foreign object must not run __iter__ or the sequence-protocol fallback.
    if any(kind is native for native in (bytes,bytearray,range,
                                         set,frozenset,type(None),bool,int,Decimal,float)):
        return iterable
    # Inspect slots without invoking user metaclass attributes. For passive
    # values, preserve Python's catchable non-iterable error.
    for cls in _TYPE_MRO.__get__(kind):
        namespace = _TYPE_DICT.__get__(cls)
        if '__iter__' in namespace or '__getitem__' in namespace:
            raise BoundaryViolation('For Each requires an admitted BSL iterator')
    return iterable


def metered(context, iterable):
    iterator=iter(owned_iterable(context,iterable))
    while True:
        context.checkpoint()
        try:
            value=next(iterator)
        except StopIteration:
            return
        yield value


def owns_property_output(receiver):
    kind = type(receiver)
    return kind is _DirectStructure or kind is BSLStructure or kind is BSLFixedStructure
