"""Bounded Date foundation grounded in the owner's Windows 8.3.27 checkpoint.

Dates retain 100-microsecond ticks. Construction, arithmetic and the lossy
internal stream are deliberately separate operations, not host datetime casts.
"""
from calendar import monthrange
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

TICKS_PER_SECOND = 10000
_TICKS_PER_MINUTE = 60 * TICKS_PER_SECOND
_TICKS_PER_HOUR = 60 * _TICKS_PER_MINUTE
_TICKS_PER_DAY = 24 * _TICKS_PER_HOUR
_TICKS_PER_WEEK = 7 * _TICKS_PER_DAY
_EPOCH = datetime(1, 1, 1)
MAX_TICKS = ((datetime(9999, 12, 31, 23, 59, 59) - _EPOCH).days * 86400
             + 86399) * TICKS_PER_SECOND
_UNKNOWN_RANGE = ("Дата: после выхода за диапазон известно только скалярное "
                  "внутреннее представление; дальнейшая операция пока не поддерживается")


class UnsupportedDateRange(ValueError):
    """A native Date result is not established in this implementation envelope."""


@dataclass(frozen=True, slots=True, eq=False)
class BSLDate:
    ticks: int
    boundary: bool = False

    def __post_init__(self):
        if type(self.ticks) is not int or not 0 <= self.ticks <= MAX_TICKS:
            raise ValueError("Дата: значение вне поддержанного диапазона")
        if type(self.boundary) is not bool or (self.boundary and self.ticks not in (0, MAX_TICKS)):
            raise ValueError("Дата: недопустимое граничное состояние")

    def require_known(self):
        if self.boundary:
            raise UnsupportedDateRange(_UNKNOWN_RANGE)
        return self

    def __eq__(self, other):
        self.require_known()
        if type(other) is not BSLDate:
            return NotImplemented
        other.require_known()
        return self.ticks == other.ticks

    def __lt__(self, other):
        return _require_date(self).ticks < _require_date(other).ticks

    def __le__(self, other):
        return _require_date(self).ticks <= _require_date(other).ticks

    def __gt__(self, other):
        return _require_date(self).ticks > _require_date(other).ticks

    def __ge__(self, other):
        return _require_date(self).ticks >= _require_date(other).ticks

    def __add__(self, other):
        # Direct generated Python uses the same pure tick arithmetic as the
        # reference backend, without routing ordinary numeric operations here.
        return _shift_date(self, other)

    def __radd__(self, other):
        # Number + Date remains invalid; ordinary numeric addition pays nothing.
        if type(other) is Decimal or type(other) is int:
            raise TypeError("Ожидается число")
        return NotImplemented

    def __sub__(self, other):
        if type(other) is BSLDate:
            return date_difference(self, other)
        if type(other) is int:
            return _shift_date(self, -other)
        if type(other) is not Decimal:
            raise TypeError("Арифметика даты: ожидается число секунд")
        return _shift_date(self, other.copy_negate())

    def __hash__(self):
        self.require_known()
        return hash(self.ticks)

    def __str__(self):
        return _format_known_ticks(_require_date(self).ticks)


# Canonical slot access for direct collection equality's date-boundary gate.
# Capture at definition time; do not dispatch a mutable require_known hook.
_DIRECT_EQUALITY_DATE_STATE = (BSLDate, vars(BSLDate)['boundary'])
_DIRECT_ORDER_DATE_TICKS = (vars(BSLDate)['ticks'], MAX_TICKS)


def _sort_date_ticks(value, _ticks=_DIRECT_ORDER_DATE_TICKS[0],
                     _boundary=_DIRECT_EQUALITY_DATE_STATE[1], _maximum=MAX_TICKS):
    """Return a checked inert sort key for an already selected exact Date."""
    try:
        ticks = _ticks.__get__(value)
        boundary = _boundary.__get__(value)
    except AttributeError:
        raise ValueError('invalid sort date payload') from None
    if type(ticks) is not int or not 0 <= ticks <= _maximum or type(boundary) is not bool:
        raise ValueError('invalid sort date payload')
    if boundary:
        raise NotImplementedError('sorting unknown dates is not supported')
    return ticks


def _format_known_ticks(ticks):
    value = _EPOCH + timedelta(seconds=ticks // TICKS_PER_SECOND)
    return f"{value.day:02}.{value.month:02}.{value.year:04} {value.hour}:{value.minute:02}:{value.second:02}"


def _exact_date_text(value):
    """Format already selected exact Dates without calling their Python hooks."""
    try:
        ticks = _sort_date_ticks(value)
    except NotImplementedError:
        raise UnsupportedDateRange(_UNKNOWN_RANGE) from None
    except ValueError:
        raise ValueError('Дата: недопустимое внутреннее значение') from None
    return _format_known_ticks(ticks)


def _require_date(value):
    if type(value) is not BSLDate:
        raise TypeError("Ожидается дата")
    return value.require_known()


def _parts(value):
    value = _require_date(value)
    return _EPOCH + timedelta(seconds=value.ticks // TICKS_PER_SECOND)


def _from_parts(parts):
    value = datetime(*parts)
    delta = value - _EPOCH
    return BSLDate((delta.days * 86400 + delta.seconds) * TICKS_PER_SECOND)


def _canonical(text, lengths):
    if len(text) not in lengths or not text.isascii() or not text.isdigit():
        raise ValueError("Дата: ожидается каноническая запись даты")
    text = text.ljust(14, '0')
    return _from_parts((int(text[:4]), int(text[4:6]), int(text[6:8]),
                        int(text[8:10]), int(text[10:12]), int(text[12:14])))


def literal_date(text: str) -> BSLDate:
    if type(text) is not str:
        raise TypeError("Литерал даты должен быть строкой")
    return _canonical(''.join(char for char in text if char in '0123456789'), (8, 12, 14))


def date(*args) -> BSLDate:
    if len(args) == 1 and type(args[0]) is str:
        # Locale-dependent formats and undocumented string lengths are excluded.
        return _canonical(args[0], (8, 14))
    if len(args) not in (3, 6):
        raise TypeError("Дата: ожидается строка или 3 либо 6 числовых компонентов")
    parts = []
    for index, value in enumerate(args):
        kind=type(value)
        if kind is Decimal:
            if not value.is_finite():
                raise TypeError("Дата: компоненты должны быть конечными числами")
        elif kind is not int:
            raise TypeError("Дата: компоненты должны быть конечными числами")
        low, high = ((1, 9999), (1, 12), (1, 31), (0, 23), (0, 59), (0, 60))[index]
        if value < low or (value >= high if index == 5 else value > high):
            raise ValueError("Дата: компонент вне диапазона")
        if index != 5 and kind is Decimal and value != value.to_integral_value():
            raise ValueError("Дата: дробные компоненты кроме секунды пока не поддерживаются")
        # The native Date(...,56.9) discards fractions; tick arithmetic does not.
        parts.append(int(value))
    return _from_parts(tuple(parts + [0] * (6 - len(parts))))


def _delta_ticks(value: Decimal) -> int:
    if type(value) is not Decimal or not value.is_finite():
        raise TypeError("Арифметика даты: ожидается конечное число секунд")
    if value.is_zero():
        return 0
    max_seconds = MAX_TICKS // TICKS_PER_SECOND + 1
    if not -max_seconds <= value <= max_seconds:
        raise UnsupportedDateRange("Дата: выход более чем на одну секунду за границу пока не поддерживается")
    # The number of significant coefficient digits before the tick boundary
    # follows directly from the adjusted exponent, regardless of scale.
    retained = value.adjusted() + 5
    if retained < 0:
        return 0
    coefficient = format(value, 'e').partition('e')[0].lstrip('-').replace('.', '')
    # The supported Date range already bounds retained to at most 16 digits.
    # Round the magnitude at the first discarded digit, then apply the sign.
    result = int(coefficient[:retained].ljust(retained, '0') or '0')
    if retained < len(coefficient) and coefficient[retained] >= '5':
        result += 1
    return -result if value.is_signed() else result


def _shift_date(value: BSLDate, seconds: int | Decimal) -> BSLDate:
    kind = type(seconds)
    if kind is int:
        value = _require_date(value)
        # BSL whole seconds and stored ticks already use Python integers.
        delta = seconds * TICKS_PER_SECOND
    elif kind is Decimal:
        value = _require_date(value)
        delta = _delta_ticks(seconds)
    else:
        raise TypeError("Арифметика даты: ожидается число секунд")
    ticks = value.ticks + delta
    if 0 <= ticks <= MAX_TICKS:
        return BSLDate(ticks)
    # Owner probes establish only the endpoint stream for whole-second range
    # crossings, not a saturated internal Date. Keep that uncertainty explicit.
    if (value.ticks % TICKS_PER_SECOND or delta % TICKS_PER_SECOND
            or (kind is Decimal and seconds != seconds.to_integral_value())):
        raise UnsupportedDateRange("Дата: дробная арифметика у границы диапазона пока не поддерживается")
    if ticks < -TICKS_PER_SECOND or ticks > MAX_TICKS + TICKS_PER_SECOND:
        raise UnsupportedDateRange("Дата: выход более чем на одну секунду за границу пока не поддерживается")
    return BSLDate(0 if ticks < 0 else MAX_TICKS, boundary=True)


def shift_date(value: BSLDate, seconds: Decimal) -> BSLDate:
    """Explicit Python helper retains its Decimal-only argument contract."""
    if type(seconds) is not Decimal:
        raise TypeError("Арифметика даты: ожидается конечное число секунд")
    return _shift_date(value, seconds)


def date_difference(left: BSLDate, right: BSLDate) -> Decimal:
    difference = _require_date(left).ticks - _require_date(right).ticks
    return Decimal(f"{difference}e-4")


def _component_int(value: BSLDate, name: str) -> int:
    if name == "hour":
        return _require_date(value).ticks // _TICKS_PER_HOUR % 24
    if name == "minute":
        return _require_date(value).ticks // _TICKS_PER_MINUTE % 60
    if name == "second":
        return _require_date(value).ticks // TICKS_PER_SECOND % 60
    return getattr(_parts(value), name)


def component(value: BSLDate, name: str) -> Decimal:
    return Decimal(_component_int(value, name))


def codec_text(value: BSLDate, *, nested=False) -> str:
    if type(value) is not BSLDate:
        raise TypeError("Ожидается дата")
    if nested:
        value.require_known()
    # Only scalar boundary records were observed. Fractional normal dates
    # intentionally lose subsecond ticks, exactly as the owner's stream does.
    part = _EPOCH + timedelta(seconds=value.ticks // TICKS_PER_SECOND)
    return f"{part.year:04}{part.month:02}{part.day:02}{part.hour:02}{part.minute:02}{part.second:02}"


def read_codec(text: str) -> BSLDate:
    return _canonical(text, (14,))


def add_month(value: BSLDate, months: Decimal | int) -> BSLDate:
    value = _require_date(value)
    kind = type(months)
    if kind is not int and (kind is not Decimal or not months.is_finite()):
        raise TypeError("ДобавитьМесяц: ожидается конечное число месяцев")
    # Bound before int(): an enormous positive exponent must not allocate a
    # huge integer. No shift this large can yield a supported Gregorian date.
    if months < -120000 or months > 120000:
        raise UnsupportedDateRange("ДобавитьМесяц: сдвиг за пределы диапазона пока не поддерживается")
    count = int(months)  # Truncation toward zero, independent of Decimal context.
    part = _parts(value)
    target = (part.year - 1) * 12 + part.month - 1 + count
    if not 0 <= target < 9999 * 12:
        # The native probes expose only scalar D records, not hidden tick state.
        # Both exact endpoint shifts serialize as the minimum date; do not
        # infer saturation, wraparound, or ordinary Date semantics from that.
        if ((value.ticks == 0 and months == -1)
                or (value.ticks == MAX_TICKS and months == 1)):
            return BSLDate(0, boundary=True)
        raise UnsupportedDateRange("ДобавитьМесяц: непроверенный выход за диапазон даты")
    year, month = divmod(target, 12)
    year, month = year + 1, month + 1
    day = min(part.day, monthrange(year, month)[1])
    # Even a zero-month shift discards fractional ticks in the native result.
    return _from_parts((year, month, day, part.hour, part.minute, part.second))


def _fixed_period_width(unit):
    # The Gregorian epoch 0001-01-01 is a Monday, so all four of these
    # periods are exact multiples of a fixed number of ticks from the epoch.
    if unit == "minute":
        return _TICKS_PER_MINUTE
    if unit == "hour":
        return _TICKS_PER_HOUR
    if unit == "day":
        return _TICKS_PER_DAY
    if unit == "week":
        return _TICKS_PER_WEEK
    return None


def _period_start(part, unit):
    if unit == "month":
        month = part.month
    elif unit == "quarter":
        month = (part.month - 1) // 3 * 3 + 1
    elif unit == "year":
        month = 1
    else:
        raise ValueError("Неизвестный календарный период")
    return part.replace(month=month, day=1, hour=0, minute=0, second=0)


def _date_from_datetime(part):
    return _from_parts((part.year, part.month, part.day,
                        part.hour, part.minute, part.second))


def begin_period(value: BSLDate, unit: str) -> BSLDate:
    width = _fixed_period_width(unit)
    if width is not None:
        ticks = _require_date(value).ticks
        return BSLDate(ticks - ticks % width)
    return _date_from_datetime(_period_start(_parts(value), unit))


def end_period(value: BSLDate, unit: str) -> BSLDate:
    width = _fixed_period_width(unit)
    if width is not None:
        ticks = _require_date(value).ticks
        end = ticks - ticks % width + width - TICKS_PER_SECOND
        # Only the last partial week can cross the supported Date range.
        if end > MAX_TICKS:
            if ticks == MAX_TICKS:
                return BSLDate(MAX_TICKS, boundary=True)
            raise UnsupportedDateRange("КонецНедели: непроверенный выход за диапазон даты")
        return BSLDate(end)
    part = _parts(value)
    if unit in ("month", "quarter", "year"):
        month = (part.month if unit == "month" else
                 (part.month - 1) // 3 * 3 + 3 if unit == "quarter" else 12)
        end = part.replace(month=month, day=monthrange(part.year, month)[1],
                           hour=23, minute=59, second=59)
    else:
        raise ValueError("Неизвестный календарный период")
    return _date_from_datetime(end)


def _day_of_year_int(value: BSLDate) -> int:
    part = _parts(value)
    return part.toordinal() - datetime(part.year, 1, 1).toordinal() + 1


def day_of_year(value: BSLDate) -> Decimal:
    return Decimal(_day_of_year_int(value))


def _week_day_int(value: BSLDate) -> int:
    return _require_date(value).ticks // _TICKS_PER_DAY % 7 + 1


def week_day(value: BSLDate) -> Decimal:
    return Decimal(_week_day_int(value))


def _week_of_year_int(value: BSLDate) -> int:
    part = _parts(value)
    first = datetime(part.year, 1, 1)
    # First partial week is week 1, and each Monday begins the next week.
    # This is deliberately not ISO week numbering (2016-01-04 is week 2).
    return (part.toordinal() - first.toordinal() + first.weekday()) // 7 + 1


def week_of_year(value: BSLDate) -> Decimal:
    return Decimal(_week_of_year_int(value))


def _period_function(unit, end=False):
    def apply(value):
        return end_period(value, unit) if end else begin_period(value, unit)
    return apply


def _extractor(part):
    def extract(value):
        return _component_int(value, part)
    return extract


BUILTINS = (("Дата", date, "Date"),) + tuple(
    (ru, _extractor(part), en)
    for ru, en, part in (("Год", "Year", "year"), ("Месяц", "Month", "month"),
                         ("День", "Day", "day"), ("Час", "Hour", "hour"),
                         ("Минута", "Minute", "minute"), ("Секунда", "Second", "second")))


BUILTINS += (("ДобавитьМесяц", add_month, "AddMonth"),
             ("ДеньГода", _day_of_year_int, "DayOfYear"),
             ("ДеньНедели", _week_day_int, "WeekDay"),
             ("НеделяГода", _week_of_year_int, "WeekOfYear"))
BUILTINS += tuple(
    (russian + suffix, _period_function(unit, end), english + name)
    for unit, suffix, name in (("minute", "Минуты", "Minute"),
                               ("hour", "Часа", "Hour"), ("day", "Дня", "Day"),
                               ("week", "Недели", "Week"), ("month", "Месяца", "Month"),
                               ("quarter", "Квартала", "Quarter"), ("year", "Года", "Year"))
    for russian, english, end in (("Начало", "BegOf", False), ("Конец", "EndOf", True)))
