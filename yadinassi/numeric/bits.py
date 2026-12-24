"""Documented unsigned 32-bit logical operations (1C 8.3.11 and later).

Only the documented Number/Boolean argument types are accepted. Coercion and
native error wording are intentionally not inferred from unrelated builtins.
"""

from decimal import Decimal

_MAX = 2**32 - 1


def _integer(value: object, maximum: int = _MAX) -> int:
    kind = type(value)
    if kind is int:
        if 0 <= value <= maximum:
            return value
    elif kind is Decimal and value.is_finite():
        # Check the documented domain before converting a Decimal exponent.
        if 0 <= value <= maximum:
            result = int(value)
            if value != result:
                raise ValueError("Побитовая операция: ожидается целое число")
            return result
    else:
        raise TypeError("Побитовая операция: ожидается конечное число")
    raise ValueError(f"Побитовая операция: число должно быть от 0 до {maximum}")


# Registered BSL operations accept their native integer representation.
def _bitwise_and(first, second, *, integer=_integer) -> int:
    return integer(first) & integer(second)


def _bitwise_or(first, second, *, integer=_integer) -> int:
    return integer(first) | integer(second)


def _bitwise_xor(first, second, *, integer=_integer) -> int:
    return integer(first) ^ integer(second)


def _bitwise_not(value, *, integer=_integer) -> int:
    return _MAX ^ integer(value)


def _bitwise_and_not(first, second, *, integer=_integer) -> int:
    return integer(first) & (_MAX ^ integer(second))


def _check_bit(value, position, *, integer=_integer) -> bool:
    return bool(integer(value) & (1 << integer(position, 31)))


def _check_by_bit_mask(value, mask, *, integer=_integer) -> bool:
    number, mask = integer(value), integer(mask)
    return number & mask == mask


def _set_bit(value, position, enabled, *, integer=_integer) -> int:
    number, bit = integer(value), 1 << integer(position, 31)
    if type(enabled) is not bool:
        raise TypeError("УстановитьБит: значение бита должно иметь тип Булево")
    return number | bit if enabled else number & (_MAX ^ bit)


def _bitwise_shift_right(value, offset, *, integer=_integer) -> int:
    return integer(value) >> integer(offset, 31)


def _bitwise_shift_left(value, offset, *, integer=_integer) -> int:
    # Owner 8.3.27.2342 evidence: overflowing high bits are discarded.
    return (integer(value) << integer(offset, 31)) & _MAX


# Python-facing helpers retain the Decimal-only input/output ABI. The
# conversion is not part of a generated BSL call.
def _decimal_integer(value: object, maximum: int = _MAX) -> int:
    if type(value) is not Decimal:
        raise TypeError("Побитовая операция: ожидается конечное число")
    return _integer(value, maximum)


def bitwise_and(first: object, second: object) -> Decimal:
    return Decimal(_bitwise_and(first, second, integer=_decimal_integer))


def bitwise_or(first: object, second: object) -> Decimal:
    return Decimal(_bitwise_or(first, second, integer=_decimal_integer))


def bitwise_xor(first: object, second: object) -> Decimal:
    return Decimal(_bitwise_xor(first, second, integer=_decimal_integer))


def bitwise_not(value: object) -> Decimal:
    return Decimal(_bitwise_not(value, integer=_decimal_integer))


def bitwise_and_not(first: object, second: object) -> Decimal:
    return Decimal(_bitwise_and_not(first, second, integer=_decimal_integer))


def check_bit(value: object, position: object) -> bool:
    return _check_bit(value, position, integer=_decimal_integer)


def check_by_bit_mask(value: object, mask: object) -> bool:
    return _check_by_bit_mask(value, mask, integer=_decimal_integer)


def set_bit(value: object, position: object, enabled: object) -> Decimal:
    return Decimal(_set_bit(value, position, enabled, integer=_decimal_integer))


def bitwise_shift_right(value: object, offset: object) -> Decimal:
    return Decimal(_bitwise_shift_right(value, offset, integer=_decimal_integer))


def bitwise_shift_left(value: object, offset: object) -> Decimal:
    return Decimal(_bitwise_shift_left(value, offset, integer=_decimal_integer))


BUILTINS = (
    ("ПобитовоеИ", _bitwise_and, "BitwiseAnd"),
    ("ПобитовоеИли", _bitwise_or, "BitwiseOr"),
    ("ПобитовоеИсключительноеИли", _bitwise_xor, "BitwiseXor"),
    ("ПобитовоеНе", _bitwise_not, "BitwiseNot"),
    ("ПобитовоеИНе", _bitwise_and_not, "BitwiseAndNot"),
    ("ПроверитьБит", _check_bit, "CheckBit"),
    ("ПроверитьПоБитовойМаске", _check_by_bit_mask, "CheckByBitMask"),
    ("УстановитьБит", _set_bit, "SetBit"),
    ("ПобитовыйСдвигВправо", _bitwise_shift_right, "BitwiseShiftRight"),
    ("ПобитовыйСдвигВлево", _bitwise_shift_left, "BitwiseShiftLeft"),
)
