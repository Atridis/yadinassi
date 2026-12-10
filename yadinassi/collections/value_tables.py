"""Shared ValueTable helpers and canonical collection exports."""
from decimal import Decimal, ROUND_DOWN

from yadinassi.numeric.numbers import exact_sum

from yadinassi.types.type_descriptions import BSLTypeDescription, _number_value
from yadinassi.types.type_qualifiers import BSLAllowedLength
from yadinassi.types.values import (BSLFixedCollection, BSLObject, BSLType, HostFunction, NULL)

_MAX_FIXED_STRING_ALLOCATION = 1_000_000
_DESCRIPTION_STATE = vars(BSLObject)["__dict__"]


def _integer(value):
    # Native table indices truncate, unlike Array indices. Keep Decimal
    # compact until the collection bounds are known.
    kind = type(value)
    if kind is int:
        return value
    if kind is Decimal and value.is_finite():
        return value.to_integral_value(rounding=ROUND_DOWN)
    raise TypeError("ТаблицаЗначений: ожидается конечное число")


def _width(value):
    # Column width has its own unsigned representation, unlike a row index.
    whole = _integer(value)
    if not -(2 ** 32) <= value <= 2 ** 32:
        raise ValueError("ТаблицаЗначений: число вне поддерживаемых границ")
    return Decimal(int(whole) % (2 ** 32))


def _text(value):
    if type(value) is not str:
        raise TypeError("Ожидается строка")
    return value



def _column_total(description, cells):
    """Native scalar Total semantics, with no ambient Decimal rounding."""
    if type(description) is not BSLTypeDescription:
        raise TypeError("Ожидается ОписаниеТипов")
    state = _DESCRIPTION_STATE.__get__(description, BSLTypeDescription)
    if type(state) is not dict or any(type(key) is not str for key in state):
        raise TypeError("Некорректное описание типов колонки")
    types = state.get('types')
    if type(types) is not tuple:
        raise TypeError("Некорректный состав типов колонки")
    if len(types) > 1 and not any(kind is BSLType.NUMBER for kind in types):
        return None
    single = len(types) == 1 and type(types[0]) is BSLType
    integer = 0
    for value in cells():
        kind = type(value)
        if kind is int:
            integer += value
        elif kind is Decimal or (single and (kind is str or kind is bool)):
            break
    else:
        return Decimal(integer)
    # Only the mixed/Decimal lane needs operand ranges and carry precision.
    # Re-read the raw cells to retain each integer's range and Decimal quantum.
    numeric = []
    for value in cells():
        kind = type(value)
        if kind is Decimal:
            numeric.append(value)
        elif kind is int:
            numeric.append(Decimal(value))
        elif single and (kind is str or kind is bool):
            numeric.append(_number_value(value))
    return exact_sum(numeric)


def _default(description):
    if description.types == (BSLType.STRING,):
        q = description.string_qualifiers
        if q.allowed_length is BSLAllowedLength.FIXED:
            if q.length > _MAX_FIXED_STRING_ALLOCATION:
                raise ValueError("ТаблицаЗначений: превышен предел ресурсов Yadinassi")
            return " " * int(q.length)
    return description.adjust_value()


def _adjust(description, value):
    if not description.types:
        return value  # Native untyped cells retain nested collections by identity.
    if description.types == (BSLType.NUMBER,) and value is NULL:
        return Decimal(0)
    if description.types == (BSLType.BOOLEAN,) and type(value) is str and value == "Истина":
        return True
    return description._adjust_bsl_value(value)


def _method(name, methods):
    method = methods.get(name.casefold())
    if method is None:
        raise ValueError(f"Метод не найден: {name}")
    return HostFunction(name, method)


def _index_token(value):
    """Hashable typed equality tokens, without calling arbitrary host hooks.

    Keys retain their scalar values. Native object collections use identity;
    unknown host equality is deliberately not approximated by identity.
    """
    from yadinassi.temporal.dates import BSLDate
    kind = type(value)
    if value is None or value is NULL or kind is bool or kind is BSLType:
        return kind, value
    if kind is str:
        return str, _text(value)
    if kind is Decimal:
        _number_value(value)
        if abs(value.adjusted()) > 4096:
            raise ValueError("Индексы: число вне ресурсных границ Yadinassi")
        return Decimal, value
    if kind is BSLDate:
        return BSLDate, value.require_known().ticks
    from yadinassi.types.unique_identifiers import BSLUUID
    if kind is BSLUUID:
        return BSLUUID, value.text
    if kind is BSLTypeDescription:
        return BSLTypeDescription, value
    if issubclass(kind, BSLFixedCollection):
        return object, id(value)
    # These exact built-in types have identity equality. Avoid type equality,
    # arbitrary hash methods, and hostile metaclass attribute hooks.
    from yadinassi.types.type_values import _VALUE_TYPES
    if any(kind is known for known, _, _ in _VALUE_TYPES):
        return object, id(value)
    raise ValueError("Индексы: тип ключа пока не поддерживается в Yadinassi")


def _index_key_units(key):
    # Conservative logical content, including repeated scalar references.
    return sum(len(value) if kind is str else len(value.as_tuple().digits)
               if kind is Decimal else 1 for kind, value in key)


# One collection implementation; shared helpers above serve the tree and codecs.
from .plain_value_table_runtime import (BSLValueTable, BSLValueTableRow,
    BSLValueTableColumn, BSLValueTableColumnCollection, BSLCollectionIndexes, BSLCollectionIndex)

# Definition-time receiver identities/raw storage for direct read iteration.
_DIRECT_ITERATION_TYPES = (BSLValueTable, BSLValueTableColumnCollection,
                          BSLValueTableRow, BSLValueTableColumn)
_DIRECT_ITERATION_DICT = vars(BSLObject)['__dict__']

# Property objects are stable while their accessor code can be replaced. Pin
# both levels before lazy direct bridges import the schema protocol.
_DIRECT_SCHEMA_ACCESSOR_ABI = tuple(
    (fn, fn.__code__, fn.__defaults__, tuple((fn.__kwdefaults__ or {}).items()))
    for cls in (BSLValueTableColumn, BSLValueTableColumnCollection)
    for value in vars(cls).values() if type(value) is property
    for fn in (value.fget, value.fset, value.fdel) if fn is not None)

# New reference capabilities pin their receiver protocol at definition time,
# never at first lazy import after a host has replaced a method/descriptor.
_DIRECT_REFERENCE_ABI = tuple((cls, cls.__mro__, tuple(
    (name, value) for name, value in vars(cls).items() if name != '__slotnames__'))
    for cls in (BSLValueTableRow, BSLValueTableColumn, BSLValueTable,
                BSLValueTableColumnCollection, BSLObject))
_DIRECT_REFERENCE_WRITE_TYPES = (BSLCollectionIndexes, BSLTypeDescription)
_DIRECT_REFERENCE_WRITE_ABI = tuple((cls, cls.__mro__, tuple(
    (name, value) for name, value in vars(cls).items() if name != '__slotnames__'))
    for cls in _DIRECT_REFERENCE_WRITE_TYPES)
_DIRECT_REFERENCE_ADJUST = _adjust

# Eager collection-region lowering may bypass only dynamic routing. Pin the
# canonical implementation and its global dependencies at definition time.
_DIRECT_REGION_ABI = tuple((cls, cls.__mro__, tuple(vars(cls).items())) for cls in
    (BSLValueTable, BSLValueTableRow, BSLValueTableColumnCollection,
     BSLValueTableColumn, BSLCollectionIndexes, BSLTypeDescription, BSLObject))
_DIRECT_REGION_LIMITS = tuple((name,value) for name,value in tuple(globals().items()) if name.startswith('_MAX_'))
_DIRECT_REGION_FUNCTIONS = tuple(
    (fn,fn.__code__,fn.__defaults__,tuple((fn.__kwdefaults__ or {}).items()))
    for fn in [*globals().values(), *(getattr(value,'__func__',value)
                for cls,mro,entries in _DIRECT_REGION_ABI for name,value in entries)]
    if type(fn) is type(lambda:None)) + _DIRECT_SCHEMA_ACCESSOR_ABI
_DIRECT_REGION_GLOBALS = tuple((name,value) for name,value in tuple(globals().items()) if not name.startswith('__'))
_DIRECT_REGION_KEYS = frozenset(globals()) | {'_DIRECT_REGION_GLOBALS','_DIRECT_REGION_KEYS'}
