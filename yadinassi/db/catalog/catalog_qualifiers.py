"""Bounded metadata assignment conversion, not a permissive storage decoder.

The half-up checkpoint is shared with TypeDescription/ValueTable observations;
CatalogObject assignment/Write still needs its own native measurement. The
refusal of split UTF-16 surrogates is required by strict UTF-8 storage.
"""
from decimal import Decimal

from yadinassi.numeric.numbers import round_number


def _check_string(value, length):
    if type(value) is not str:
        raise TypeError('catalog String required')
    if type(length) is not int or not 0 <= length <= 65536:
        raise ValueError('unsupported catalog String qualifier')


def normalize_string(value, length):
    _check_string(value, length)
    if value.isascii():
        return value[:length]
    # Strict encoding rejects even a surrogate in the discarded suffix.
    encoded = value.encode('utf-16-le')
    if len(encoded) <= length * 2:
        return value
    # Strict decode deliberately refuses an otherwise native split surrogate:
    # the result cannot be represented in our strict UTF-8 SQLite storage.
    return encoded[:length * 2].decode('utf-16-le')


def validate_string(value, length):
    """Strict read/codec boundary: no truncation of persisted data."""
    _check_string(value, length)
    units = len(value) if value.isascii() else len(value.encode('utf-16-le')) // 2
    if units > length:
        raise ValueError('catalog String length')


def bound_number(value):
    if type(value) is not Decimal:
        raise TypeError('catalog Number required')
    if not value.is_finite():
        raise ValueError('finite catalog Number required')


def validate_exact_number(value, qualifiers):
    """Validate an admitted fixed-precision Number without rounding it."""
    bound_number(value)
    digits, scale, sign = qualifiers
    if value.is_zero():
        return
    if value.adjusted() >= digits - scale or (sign == 'Nonnegative' and value.is_signed()):
        raise ValueError('Query Number is outside output qualifiers')
    _, coefficient, exponent = value.as_tuple()
    # A nonzero fractional tail beyond the declared scale cannot be stored
    # exactly. No Decimal context, scaling or large exponent expansion needed.
    power = exponent + scale
    if power < 0 and any(coefficient[power:]):
        raise ValueError('Query Number is outside output qualifiers')


def normalize_number(value, qualifiers):
    bound_number(value)
    if (type(qualifiers) is not tuple or len(qualifiers) != 3
            or type(qualifiers[0]) is not int or not 1 <= qualifiers[0] <= 38
            or type(qualifiers[1]) is not int or not 0 <= qualifiers[1] <= qualifiers[0]
            or type(qualifiers[2]) is not str or qualifiers[2] not in ('Any', 'Nonnegative')):
        raise ValueError('unsupported catalog Number qualifiers')
    digits, scale, sign = qualifiers
    if sign == 'Nonnegative' and value < 0:
        return Decimal(0)
    # Preserve the sign of already valid zero for historical canonical receipts.
    # Its exponent is bounded without expanding a tiny/huge exponent into text.
    if value.is_zero():
        return Decimal((int(value.is_signed()), (0,), -scale))
    maximum = Decimal((0, (9,) * digits, -scale))
    if value.copy_abs() > maximum:
        return maximum.copy_negate() if value.is_signed() else maximum
    rounded = round_number(value, Decimal(scale))
    if rounded.copy_abs() > maximum:
        return maximum.copy_negate() if rounded.is_signed() else maximum
    return rounded


def normalize_field(value, field):
    if field.kind == 'string':
        if type(field.qualifiers) is not tuple or len(field.qualifiers) != 1:
            raise ValueError('unsupported catalog String qualifiers')
        return normalize_string(value, field.qualifiers[0])
    if field.kind == 'number':
        return normalize_number(value, field.qualifiers)
    # Dates/references/Booleans keep their existing exact-type validation.
    return value
