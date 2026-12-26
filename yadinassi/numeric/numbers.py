"""Decimal numeric helpers; no binary floats or ambient-context rounding."""

from decimal import Context, Decimal, MAX_EMAX, MIN_EMIN, ROUND_DOWN, getcontext, localcontext

from yadinassi.types.values import number
from .round_modes import BSLRoundMode
from yadinassi.text.collation import string_key

_INTEGER_QUANTUM = Decimal(1)


def _number(value: object) -> int | Decimal:
    kind = type(value)
    if kind is int:
        return value
    if kind is bool:
        return int(value)
    result = number(value)
    # Preserve the sign of zero, fractional scale and compact exponents;
    # only exponent-zero coefficients use the native integer lane.
    if result.same_quantum(_INTEGER_QUANTUM):
        whole = int(result)
        if whole or not result.is_signed():
            return whole
    return result


def integer_part(value: object) -> Decimal:
    value = number(value)
    # Unlike quantize or unary +, this preserves arbitrarily long integer
    # coefficients and ignores host precision, rounding, Inexact/Rounded traps.
    return value.to_integral_value(rounding=ROUND_DOWN)


def _integer_part(value: object) -> int | Decimal:
    kind = type(value)
    if kind is int:
        return value
    if kind is not Decimal or not value.is_finite():
        value = number(value)
    result = value.to_integral_value(rounding=ROUND_DOWN)
    # Signed zero and compact scientific coefficients retain their existing
    # Decimal representation; do not expand a positive exponent into digits.
    if result.same_quantum(_INTEGER_QUANTUM):
        whole = int(result)
        if whole or not result.is_signed():
            return whole
    return result


def _round_number(value: object, precision: object = 0,
                  mode: object = BSLRoundMode.ROUND15_AS20, *, native_int=True) -> int | Decimal:
    """Round coefficients exactly, with native integer arithmetic when possible.

    Native PR25 confirms truncation of precision/numeric mode and symmetric
    tie rules. This does not impose inferred platform precision limits. Huge
    precision/mode inputs are compared as Decimal, never expanded to integers.
    """
    integer = native_int and type(value) is int
    if not integer:
        value = number(value)
    if type(precision) is not int:
        precision = number(precision).to_integral_value(rounding=ROUND_DOWN)
    if type(mode) is BSLRoundMode:
        increase_tie = mode is BSLRoundMode.ROUND15_AS20
    elif type(mode) is int:
        increase_tie = mode != 0
    elif type(mode) is Decimal and mode.is_finite():
        increase_tie = not mode.to_integral_value(rounding=ROUND_DOWN).is_zero()
    else:
        raise TypeError("Окр: ожидается число или значение РежимОкругления")
    if integer:
        if not value or precision >= 0:
            return value
        magnitude = abs(value)
        # A decimal place beyond the operand's binary width cannot round it
        # up, even in the half-away mode. Do not allocate that huge power.
        if precision < -magnitude.bit_length():
            return 0
        scale = 10 ** -int(precision)
        quotient, remainder = divmod(magnitude, scale)
        twice = remainder * 2
        if twice > scale or (increase_tie and twice == scale):
            quotient += 1
        result = quotient * scale
        return -result if value < 0 else result
    if value.is_zero():
        return 0 if native_int else Decimal(0)
    sign, digits, exponent = value.as_tuple()
    if precision >= -exponent:
        # No padding or allocation proportional to requested precision.
        return int(value) if native_int and exponent == 0 else value
    if precision < -value.adjusted() - 1:
        return 0 if native_int else Decimal(0)
    # Now conversion is bounded by the actual stored exponent, not user input.
    target_exponent = -int(precision)
    retained = len(digits) - (target_exponent - exponent)
    result = list(digits[:retained])
    first_discarded = digits[retained]
    increase = (first_discarded > 5 or
                (first_discarded == 5 and
                 (increase_tie or any(digits[retained + 1:]))))
    if increase:
        index = len(result) - 1
        while index >= 0 and result[index] == 9:
            result[index] = 0
            index -= 1
        if index < 0:
            result.insert(0, 1)
        else:
            result[index] += 1
    if not any(result):
        return 0 if native_int else Decimal(0)
    # Exact construction ignores host precision, rounding, exponent limits,
    # traps and flags. Applying the sign arithmetically would not be exact.
    value = Decimal((sign, tuple(result), target_exponent))
    return int(value) if native_int and target_exponent == 0 else value


def round_number(value: object, precision: object = Decimal(0),
                 mode: object = BSLRoundMode.ROUND15_AS20) -> Decimal:
    """Explicit Python helper retains Decimal coefficient and quantum."""
    return _round_number(value, precision, mode, native_int=False)


def _extreme(first: object, rest: tuple[object, ...], *, maximum: bool) -> object:
    values = (first, *rest)
    if all(type(value) is str for value in values):
        # min/max retain the original first argument on equal collation keys.
        return (max if maximum else min)(values, key=string_key)
    numeric = all(type(value) in (Decimal, int, bool) for value in values)
    if not numeric:
        raise TypeError("Значения несовместимы для сравнения")
    if any(isinstance(value, Decimal) and not value.is_finite() for value in values):
        raise ValueError("Ожидается конечное число")
    result = first
    for value in rest:
        # Decimal compares exactly with bool (False=0, True=1). Return the
        # original winning object and retain the first object on equality.
        better = value > result if maximum else value < result
        if better:
            result = value
    return result


def minimum(first: object, *rest: object) -> object:
    return _extreme(first, rest, maximum=False)


def maximum(first: object, *rest: object) -> object:
    return _extreme(first, rest, maximum=True)


def _number_from_radix(value: object, *, base: int, prefix: str,
                       digits: str, name: str) -> int:
    if type(value) is not str:
        raise TypeError(f"{name}: ожидается строка")
    if not value.startswith(prefix) or len(value) == 2:
        raise ValueError(f"{name}: недопустимое представление числа")
    # Do not use Python's permissive int grammar: reject signs, whitespace,
    # underscores, Unicode digits and uppercase prefixes before conversion.
    payload = value[2:]
    if payload.strip(digits):
        raise ValueError(f"{name}: недопустимое представление числа")
    # Preserve all digits of the owner-confirmed uint128 and wider local inputs.
    return int(payload, base)


def _number_from_binary_string(value: object) -> int:
    return _number_from_radix(value, base=2, prefix="0b", digits="01",
                              name="ЧислоИзДвоичнойСтроки")


def _number_from_hex_string(value: object) -> int:
    return _number_from_radix(value, base=16, prefix="0x",
                              digits="0123456789abcdefABCDEF",
                              name="ЧислоИзШестнадцатеричнойСтроки")


def number_from_binary_string(value: object) -> Decimal:
    return Decimal(_number_from_binary_string(value))


def number_from_hex_string(value: object) -> Decimal:
    return Decimal(_number_from_hex_string(value))


BUILTINS = (("Число", _number, "Number"), ("Цел", _integer_part, "Int"), ("Мин", minimum, "Min"),
            ("Макс", maximum, "Max"), ("Окр", _round_number, "Round"),
            ("ЧислоИзДвоичнойСтроки", _number_from_binary_string, "NumberFromBinaryString"),
            ("ЧислоИзШестнадцатеричнойСтроки", _number_from_hex_string, "NumberFromHexString"))


def exact_sum(values, *, rounding=None, native_int=False):
    if not values:
        return 0 if native_int else Decimal(0)
    if all(type(value) is int for value in values):
        total = sum(values)
        return total if native_int else Decimal(total)
    terms = [Decimal(value) if type(value) is int else value for value in values]
    if any(type(value) is not Decimal or not value.is_finite() for value in terms):
        raise ValueError("Ожидается конечное число")
    if len(terms) == 1:
        return terms[0]
    # Required precision follows the actual coefficient span and possible carry.
    precision = (max(value.adjusted() for value in terms)
                 - min(value.as_tuple().exponent for value in terms)
                 + 1 + len(str(len(terms))))
    # Exact cancellation retains the operation's signed-zero policy.
    context = Context(prec=max(1, precision), Emax=MAX_EMAX, Emin=MIN_EMIN,
                      rounding=getcontext().rounding if rounding is None else rounding)
    with localcontext(context):
        return sum(terms[1:], terms[0])
