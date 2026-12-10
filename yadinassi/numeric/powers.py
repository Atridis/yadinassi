"""Exact integral powers.

The owner's native observations retain decimal coefficients for integral
exponents and use the existing division precision for Pow(3, -1). Fractional
exponents belong to the separate floating-point math implementation.
"""

from decimal import Decimal, MAX_EMAX, MIN_ETINY
from sys import maxsize

from yadinassi.types.values import divide


def _components(value: Decimal) -> tuple[int, tuple[int, ...], int]:
    """Remove trailing coefficient zeroes without consulting Decimal context."""
    sign, digits, exponent = value.as_tuple()
    end = len(digits)
    while end > 1 and digits[end - 1] == 0:
        end -= 1
        exponent += 1
    return sign, digits[:end], exponent


def integral_power(base: Decimal, exponent: Decimal) -> Decimal:
    """Use Python integer power and preserve the Decimal coefficient and scale.

    Negative powers use divide()'s nine-digit-block precision. Only Python's
    maximum object size and Decimal's exponent range restrict this operation.
    """
    if not isinstance(base, Decimal) or not isinstance(exponent, Decimal):
        raise TypeError("Pow: ожидаются числа")
    if not base.is_finite() or not exponent.is_finite():
        raise ValueError("Pow: ожидаются конечные числа")
    if exponent.is_zero():
        return Decimal(1)

    negative, exponent_digits, exponent_scale = _components(exponent)
    if exponent_scale < 0:
        raise ValueError("Pow: ожидается целый показатель степени")
    # Parity can be read even from an exponent such as 1E+1000000, without
    # expanding its million zeroes into a Python integer.
    odd = exponent_scale == 0 and exponent_digits[-1] % 2 == 1
    if base.is_zero():
        if negative:
            raise ValueError("Pow: ноль в отрицательной степени")
        return Decimal(0)
    if base == 1 or base == -1:
        return Decimal(-1 if base.is_signed() and odd else 1)

    sign, digits, scale = _components(base)
    coefficient = Decimal((0, digits, 0)).as_integer_ratio()[0]
    magnitude = exponent.copy_abs()
    # If even one bit per multiplication cannot fit in a Python object, do not
    # materialize the exponent or ask pow() to construct an impossible result.
    if coefficient > 1 and magnitude > maxsize * 8 // (coefficient.bit_length() - 1):
        raise ValueError("Pow: результат вне диапазона Python")
    if scale and magnitude > (MAX_EMAX if scale > 0 else -MIN_ETINY) // abs(scale):
        raise ValueError("Pow: показатель результата вне диапазона Decimal")
    power = int(magnitude)
    result_scale = scale * power
    coefficient = pow(coefficient, power)
    result = Decimal((int(bool(sign and odd)),
                      Decimal(coefficient).as_tuple().digits, result_scale))
    return divide(Decimal(1), result) if negative else result
