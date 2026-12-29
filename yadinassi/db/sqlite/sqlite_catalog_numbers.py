"""Exact catalog SQL operators over metadata-scaled numeric fields."""
from decimal import Context, Decimal, InvalidOperation, ROUND_FLOOR, ROUND_HALF_EVEN

from yadinassi.db.catalog.catalog_backend import BackendError
from .sqlite_typed_rows import _encode_coefficient, _number_domain, raw_number_coefficient


def _decimal(coefficient, scale):
    return Decimal(f'{coefficient}e-{scale}')


def comparison(column, field, operator, operand):
    """Translate a validated Decimal predicate without rounding the operand."""
    precision, scale, sign = field.qualifiers
    maximum = 10**precision - 1
    minimum = 0 if sign == 'Nonnegative' else -maximum
    upper = Decimal((0, (9,) * precision, -scale))
    lower = 0 if minimum == 0 else upper.copy_negate()
    if operand < lower:
        floor, fraction = minimum - 1, True
    elif operand > upper:
        floor, fraction = maximum + 1, True
    else:
        # The result, unlike the operand's integer ratio, has only field-sized
        # precision even for very small values. Do not use ambient rounding.
        context = Context(prec=precision, rounding=ROUND_FLOOR, Emin=-999999,
                          Emax=999999, capitals=1, clamp=0, flags=[],
                          traps=[InvalidOperation])
        rounded = context.quantize(operand, Decimal((0, (1,), -scale)))
        floor = int(context.scaleb(rounded, scale))
        fraction = rounded != operand
    if operator in ('eq', 'ne'):
        if fraction or not minimum <= floor <= maximum:
            return ('0' if operator == 'eq' else '1'), ()
        symbol = '=' if operator == 'eq' else '!='
        pivot = floor
    else:
        # Convert strict lower and inclusive upper comparisons to an integer
        # threshold; this preserves half steps and negative operands exactly.
        if operator in ('lt', 'le'):
            pivot = floor - (operator == 'lt' and not fraction)
            if pivot < minimum: return '0', ()
            if pivot >= maximum: return '1', ()
            symbol = '<='
        else:
            pivot = floor + (operator == 'gt' or bool(fraction))
            if pivot <= minimum: return '1', ()
            if pivot > maximum: return '0', ()
            symbol = '>='
    # Keep the field validation previously performed by encode_number.
    # Every remaining pivot is already an in-range scaled integer.
    _number_domain(field)
    return f'({column} {symbol} ?)', (_encode_coefficient(pivot, precision),)


class _SumCoefficients:
    """SQLite callbacks see only raw int/16-byte sortable signed coefficients."""
    def __init__(self):
        self.total = 0

    def step(self, raw):
        self.total += raw_number_coefficient(raw)

    def finalize(self):
        # More than 64 bits even for narrow fields; no SQLite REAL or TEXT
        # accumulator. 24 bytes covers Number(38) times the admitted row count.
        return self.total.to_bytes(24, 'big', signed=True)


def register_aggregates(connection):
    connection.create_aggregate('yadinassi_sum_coefficients_v1', 1, _SumCoefficients)


def aggregate_result(raw, count, operation, field):
    if not count:
        if raw is not None: raise BackendError('integrity')
        return None
    if type(raw) is not bytes or len(raw) != 24: raise BackendError('integrity')
    value = _decimal(int.from_bytes(raw, 'big', signed=True), field.qualifiers[1])
    if operation == 'avg':
        # Match relational AVG exactly: high precision division then a
        # single half-even quantization to the guest-visible ten places.
        context = Context(prec=80, rounding=ROUND_HALF_EVEN, Emin=-999999, Emax=999999,
                          traps=[InvalidOperation])
        value = context.quantize(context.divide(value, Decimal(count)), Decimal('0.0000000001'))
    return value
