"""String builtins, with positions measured in UTF-16 code units.

The public Python API still uses str. A temporary code-unit string keeps searches
aligned and lets slicing preserve individual surrogate halves without depending
on the host platform's wchar_t width. See features.md for compatibility limits.
"""

from decimal import Decimal, ROUND_DOWN
from itertools import islice
from sys import byteorder
import re

from .collation import caseless_string_key
from yadinassi.collections.search_directions import BSLSearchDirection
from yadinassi.execution.direct.python_direct_plain_array import _DIRECT_PLAIN_ARRAY_TYPE
from yadinassi.types.values import BSLArray, BSLFixedArray, NULL, boolean, number, to_string


# Unicode White_Space, explicitly listed instead of Python's wider isspace()
# predicate (which also accepts the C0 separators U+001C through U+001F).
_WHITESPACE = (" \t\n\v\f\r\u0085\u00a0\u1680\u2000\u2001\u2002\u2003\u2004"
               "\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000")
_OMITTED = object()
_NATIVE_UTF16 = "utf-16-le" if byteorder == "little" else "utf-16-be"

# Complete nonidentity simple-case alternatives where full casing expands,
# from UnicodeData 15.1 fields 12/13 (also unchanged in Unicode 16.0).
# https://www.unicode.org/Public/15.1.0/ucd/UnicodeData.txt
# Other expansions have no simple mapping and preserve the original character.
_SIMPLE_UPPER_ALTERNATIVES = {
    chr(code): chr(code + 8)
    for start in (0x1f80, 0x1f90, 0x1fa0)
    for code in range(start, start + 8)
}
_SIMPLE_UPPER_ALTERNATIVES.update({"\u1fb3": "\u1fbc", "\u1fc3": "\u1fcc", "\u1ff3": "\u1ffc"})
_SIMPLE_LOWER_ALTERNATIVES = {"\u0130": "\u0069"}


def _units(value: object) -> str:
    text = value if type(value) is str else to_string(value)
    if str.isascii(text):
        return text
    data = str.encode(text, _NATIVE_UTF16, errors="surrogatepass")
    # BMP characters (including isolated surrogate units) already occupy one
    # UTF-16 unit. Only astral characters require a temporary unit string.
    if len(data) == 2 * len(text):
        return text
    # Native-endian unsigned 16-bit view preserves every code unit, including
    # surrogate halves. No per-unit Python bit arithmetic or generator.
    return "".join(map(chr, memoryview(data).cast("H")))


def normalize_utf16_pairs(text: str) -> str:
    """Combine adjacent surrogate code units for Python text consumers."""
    if str.isascii(text):
        return text
    try:
        str.encode(text, "utf-16-le")
    except UnicodeEncodeError:
        return str.encode(text, "utf-16-le", errors="surrogatepass").decode(
            "utf-16-le", errors="surrogatepass")
    return text


def concatenate(left: str, right: str) -> str:
    """Rejoin surrogate halves as well as ordinary strings (also used by +)."""
    return normalize_utf16_pairs(left + right)


def _index(value: object, minimum: int, maximum: int) -> int:
    if type(value) is not int:
        value = number(value)
    # Clamp while still a Decimal: int(Decimal("1e1000000")) would allocate
    # an enormous integer for a position whose result is already determined.
    if value <= minimum:
        return minimum
    if value >= maximum:
        return maximum
    # Decimal -> int truncates toward zero, without a float round trip.
    return value if type(value) is int else int(value)


def _string_length_units(value: object) -> int:
    if type(value) is str:
        # CPython stores both this flag and the code-point count on the string.
        if value.isascii():
            return len(value)
        text = value
    else:
        text = to_string(value)
    return len(text.encode("utf-16-le", errors="surrogatepass")) // 2


def string_length(value: object) -> Decimal:
    return Decimal(_string_length_units(value))


# Unlike Python splitlines(), 1C's observed separators are CRLF, CR and LF.
_LINE_BREAK = re.compile(r"\r\n|\r|\n")


def _line_count_units(value: object) -> int:
    text = to_string(value)
    count = str.count(text, "\r") + str.count(text, "\n") - str.count(text, "\r\n")
    return count if text.endswith(("\r", "\n")) else count + 1


def line_count(value: object) -> Decimal:
    return Decimal(_line_count_units(value))


def get_line(value: object, position: object) -> str:
    text = value if type(value) is str else to_string(value)
    # Bound before integer conversion: enormous Decimals cannot allocate huge ints.
    index = _index(position, 0, len(text) + 1)
    if index < 1:
        return ""
    boundaries = _LINE_BREAK.finditer(text)
    start = 0
    if index > 1:
        # Advance the native iterator without a Python loop or allocating
        # all line contents. Keep only the two boundaries of this line.
        if index > 2:
            boundaries = islice(boundaries, index - 2, None)
        previous = next(boundaries, None)
        if previous is None:
            return ""
        start = previous.end()
    boundary = next(boundaries, None)
    return normalize_utf16_pairs(text[start:boundary.start() if boundary is not None else None])


def character(value: object) -> str:
    # Truncate without host-context rounding or expanding enormous exponents.
    # Native Char returns an empty string outside the UTF-16 code-unit range.
    code = value if type(value) is int else number(value).to_integral_value(rounding=ROUND_DOWN)
    if code < 0 or code > 0xffff:
        return ""
    return chr(code if type(code) is int else int(code))


def _character_code_units(value: object, position: object = 1) -> int:
    text = value if type(value) is str else to_string(value)
    if not str.isascii(text):
        data = str.encode(text, _NATIVE_UTF16, errors="surrogatepass")
        if len(data) != 2 * len(text):
            # Read only the requested UTF-16 unit instead of materializing
            # a surrogate string for every character.
            units = memoryview(data).cast("H")
            index = _index(position, 0, len(units) + 1)
            return units[index - 1] if 1 <= index <= len(units) else -1
    index = _index(position, 0, len(text) + 1)
    if index < 1 or index > len(text):
        return -1
    return ord(text[index - 1])


def character_code(value: object, position: object = Decimal(1)) -> Decimal:
    return Decimal(_character_code_units(value, position))


def _astral_bytes(text: str) -> bytes | None:
    data = str.encode(text, _NATIVE_UTF16, errors="surrogatepass")
    return data if len(data) != 2 * len(text) else None


def left(value: object, count: object) -> str:
    text = value if type(value) is str else to_string(value)
    if not str.isascii(text):
        data = _astral_bytes(text)
        if data is not None:
            return data[:2 * _index(count, 0, len(data) // 2)].decode(
                _NATIVE_UTF16, errors="surrogatepass")
    return normalize_utf16_pairs(text[:_index(count, 0, len(text))])


def right(value: object, count: object) -> str:
    text = value if type(value) is str else to_string(value)
    if not str.isascii(text):
        data = _astral_bytes(text)
        if data is not None:
            units = len(data) // 2
            count = _index(count, 0, units)
            return data[2 * (units - count):].decode(_NATIVE_UTF16, errors="surrogatepass")
    count = _index(count, 0, len(text))
    # A zero count must not become Python's [-0:] (the entire string).
    return normalize_utf16_pairs(text[max(0, len(text) - count):])


def mid(value: object, start: object, count: object = _OMITTED) -> str:
    text = value if type(value) is str else to_string(value)
    if not str.isascii(text):
        data = _astral_bytes(text)
        if data is not None:
            units = len(data) // 2
            offset = _index(start, 1, units + 1) - 1
            length = -1 if count is _OMITTED else _index(count, -1, units)
            end = units if length < 0 else offset + length
            return data[2 * offset:2 * end].decode(_NATIVE_UTF16, errors="surrogatepass")
    offset = _index(start, 1, len(text) + 1) - 1
    length = -1 if count is _OMITTED else _index(count, -1, len(text))
    return normalize_utf16_pairs(text[offset:] if length < 0 else text[offset:offset + length])


def _ordinary_bmp_needle(needle: str) -> bool:
    # Strict encoding rules out isolated surrogate units; the length
    # check rules out astral characters. Both can match differently in UTF-16.
    try:
        return len(needle.encode(_NATIVE_UTF16)) == 2 * len(needle)
    except UnicodeEncodeError:
        return False


def _find_units(value: object, needle: object) -> int:
    if type(value) is str and type(needle) is str and (
            needle.isascii() or _ordinary_bmp_needle(needle)):
        position = value.find(needle)
        if position <= 0 or value.isascii():
            return position + 1
        # Translate only the prefix before the match to its UTF-16 length.
        return _string_length_units(value[:position]) + 1
    return _units(value).find(_units(needle)) + 1


def find(value: object, needle: object) -> Decimal:
    return Decimal(_find_units(value, needle))


def _str_find_units(value: object, needle: object, direction: object = _OMITTED,
                    start: object = _OMITTED, occurrence: object = _OMITTED) -> int:
    """Native PR53 search with UTF-16 positions and nonoverlapping matches.

    Empty matches use the owner-observed initial result of one. Subsequent
    zero-width matches retain the normalized start; this closed form avoids
    iterating an arbitrarily large occurrence count.
    """
    if direction is _OMITTED:
        direction = BSLSearchDirection.FROM_BEGIN
    if type(direction) is not BSLSearchDirection:
        raise TypeError("СтрНайти: ожидается НаправлениеПоиска")
    text, search = _units(value), _units(needle)
    backward = direction is BSLSearchDirection.FROM_END
    default_start = start is _OMITTED or start is None
    if default_start:
        position = max(1, len(text)) if backward else 1
    else:
        raw = start if type(start) is int else number(start).to_integral_value(rounding=ROUND_DOWN)
        # Compare before integer conversion; enormous decimal exponents cannot
        # allocate integers whose position is already known to be out of range.
        if raw < 1 or raw > max(1, len(text)):
            raise ValueError("СтрНайти: неверная начальная позиция")
        position = raw if type(raw) is int else int(raw)
    if occurrence is _OMITTED:
        count = 1
    elif type(occurrence) is int:
        count = occurrence
    else:
        count = number(occurrence).to_integral_value(rounding=ROUND_DOWN)
    if count == 0:
        raise ValueError("СтрНайти: номер вхождения не может быть равен нулю")
    if count < 0:
        return 0
    if not search:
        # Native probes distinguish occurrence 1 from 2 and confirm that a
        # zero-width match does not advance at occurrence 3. The closed form
        # generalizes that recurrence; higher combinations are not new goldens.
        return 1 if count == 1 else position
    # At most this many disjoint matches exist in the entire input. Comparing
    # as Decimal bounds both the conversion and loop independently of the
    # requested occurrence (including enormous positive exponents).
    width = len(search)
    if count > len(text) // width:
        return 0
    count = count if type(count) is int else int(count)
    if backward:
        # Native start is the latest allowed match START, not its final unit.
        stop = min(len(text), position + width - 1)
        for _ in range(count):
            found = text.rfind(search, 0, stop)
            if found < 0:
                return 0
            stop = found
    else:
        offset = position - 1
        for _ in range(count):
            found = text.find(search, offset)
            if found < 0:
                return 0
            offset = found + width
    return found + 1


def str_find(value: object, needle: object, direction: object = _OMITTED,
             start: object = _OMITTED, occurrence: object = _OMITTED) -> Decimal:
    return Decimal(_str_find_units(value, needle, direction, start, occurrence))


def starts_with(value: object, needle: object) -> bool:
    if type(value) is str and type(needle) is str and needle:
        if value.startswith(needle):
            return True
        if str.isascii(needle) or str.isascii(value) or len(needle) > 2 * len(value):
            return False
        # Surrogate halves and astral characters can have different Python
        # representations of the same UTF-16 units. Only inspect the requested
        # boundary: each source character occupies at least one code unit.
        search = str.encode(needle, _NATIVE_UTF16, errors="surrogatepass")
        boundary = value[:len(search) // 2]
        return str.encode(boundary, _NATIVE_UTF16, errors="surrogatepass").startswith(search)
    text, search = _units(value), _units(needle)
    if not search:
        raise ValueError("СтрНачинаетсяС: строка поиска не должна быть пустой")
    return text.startswith(search)


def ends_with(value: object, needle: object) -> bool:
    if type(value) is str and type(needle) is str and needle:
        if value.endswith(needle):
            return True
        if str.isascii(needle) or str.isascii(value) or len(needle) > 2 * len(value):
            return False
        # Surrogate halves and astral characters can have different Python
        # representations of the same UTF-16 units. Only inspect the requested
        # boundary: each source character occupies at least one code unit.
        search = str.encode(needle, _NATIVE_UTF16, errors="surrogatepass")
        boundary = value[-(len(search) // 2):]
        return str.encode(boundary, _NATIVE_UTF16, errors="surrogatepass").endswith(search)
    text, search = _units(value), _units(needle)
    if not search:
        raise ValueError("СтрЗаканчиваетсяНа: строка поиска не должна быть пустой")
    return text.endswith(search)


def replace(value: object, needle: object, replacement: object) -> str:
    if type(value) is str and type(needle) is str and type(replacement) is str and (
            needle.isascii() or _ordinary_bmp_needle(needle)):
        return normalize_utf16_pairs(value.replace(needle, replacement) if needle else value)
    text, old, new = _units(value), _units(needle), _units(replacement)
    # An empty needle is a no-op, not Python's insertion at every boundary.
    return normalize_utf16_pairs(text.replace(old, new) if old else text)


def trim_left(value: object) -> str:
    return to_string(value).lstrip(_WHITESPACE)


def trim_right(value: object) -> str:
    return to_string(value).rstrip(_WHITESPACE)


def trim_all(value: object) -> str:
    return to_string(value).strip(_WHITESPACE)


def is_blank(value: object) -> bool:
    return not trim_all(value)


def _simple_upper(character: str) -> str:
    mapped = character.upper()
    return mapped if len(mapped) == 1 else _SIMPLE_UPPER_ALTERNATIVES.get(character, character)


def _simple_lower(character: str) -> str:
    mapped = character.lower()
    return mapped if len(mapped) == 1 else _SIMPLE_LOWER_ALTERNATIVES.get(character, character)


def upper(value: object) -> str:
    text = value if type(value) is str else to_string(value)
    if str.isascii(text):
        return str.upper(text)
    mapped = str.upper(text)
    if len(mapped) == len(text):
        return mapped
    # Full uppercase only differs from the existing simple mapping when it
    # expands. Apply that exact mapping for this operation, preserving length.
    return "".join(_simple_upper(character) for character in text)


def lower(value: object) -> str:
    text = value if type(value) is str else to_string(value)
    if str.isascii(text):
        return str.lower(text)
    # Simple lowercase neither expands dotted I nor chooses a contextual final
    # sigma. Preserve an existing lowercase final sigma and combining marks.
    return str.lower(str.replace(str.replace(text, "İ", "i"), "Σ", "σ"))


def split(value: object, separators: object, include_empty: object = True) -> BSLArray:
    if type(value) is str and type(separators) is str and (
            separators.isascii() or _ordinary_bmp_needle(separators)):
        # Ordinary delimiters cannot match half of an astral character.
        # Split the native source directly; normalize raw pairs in each result.
        text, delimiters = value, separators
    else:
        text, delimiters = _units(value), _units(separators)
    # Explicit Undefined is false in the native StrSplit result; omission still
    # uses the True default. Do not broaden global Boolean conversion here.
    include_empty = False if include_empty is None else boolean(include_empty)
    ascii_text = str.isascii(text)
    if not delimiters:
        parts = [text[:]]
    elif len(delimiters) == 1:
        parts = str.split(text, delimiters)
    elif ascii_text:
        # ASCII translate uses the native byte-sized character table.
        delimiter = delimiters[0]
        table = str.maketrans(delimiters, delimiter * len(delimiters))
        parts = str.split(str.translate(text, table), delimiter)
    else:
        # A native literal character-class split avoids the per-character
        # translation dictionary lookups for non-ASCII UTF-16 units.
        parts = re.split("[" + re.escape("".join(set(delimiters))) + "]", text)
    if not include_empty:
        parts = list(filter(None, parts))
    if not ascii_text:
        parts = [normalize_utf16_pairs(part) for part in parts]
    result = BSLArray()
    result.items = parts
    return result


def join(values: object, separator: object = "") -> str:
    kind = type(values)
    native_list = kind is list or kind is _DIRECT_PLAIN_ARRAY_TYPE
    if not native_list and not isinstance(values, (BSLArray, BSLFixedArray)):
        raise TypeError("СтрСоединить ожидает массив или фиксированный массив")
    from yadinassi.execution.codegen.direct_collections import _TypedMap
    from yadinassi.execution.codegen.direct_structure import _DirectStructure
    from yadinassi.execution.direct.python_direct_plain_map import _DIRECT_PLAIN_MAP_FIND_TYPES
    plain_map = _DIRECT_PLAIN_MAP_FIND_TYPES[0]
    def convert(value):
        kind = type(value)
        if kind is list or kind is _DIRECT_PLAIN_ARRAY_TYPE: return "Массив"
        if kind is _TypedMap or kind is plain_map: return "Соответствие"
        if kind is _DirectStructure: return "Структура"
        return to_string(value)
    delimiter = convert(separator)
    items = list.__iter__(values) if native_list else values
    return normalize_utf16_pairs(delimiter.join(
        [value if type(value) is str else convert(value) for value in items]))


def _occurrence_count_units(value: object, substring: object) -> int:
    """Count non-overlapping UTF-16 matches; an empty needle has no matches."""
    if type(value) is str and type(substring) is str and (
            substring.isascii() or _ordinary_bmp_needle(substring)):
        return value.count(substring) if substring else 0
    text, needle = _units(value), _units(substring)
    return text.count(needle) if needle else 0


def occurrence_count(value: object, substring: object) -> Decimal:
    return Decimal(_occurrence_count_units(value, substring))


def template(value: object, *values: object) -> str:
    """Numbered substitution; inserted presentations are never parsed again."""
    if len(values) > 10:
        raise ValueError("СтрШаблон: очень много параметров")
    text = to_string(value)
    parts: list[str | int] = []
    required = 0
    position = 0
    while position < len(text):
        marker = text.find("%", position)
        if marker < 0:
            parts.append(text[position:])
            break
        parts.append(text[position:marker])
        position = marker + 1
        if position < len(text) and text[position] == "%":
            parts.append("%")
            position += 1
            continue
        parenthesized = position < len(text) and text[position] == "("
        if parenthesized:
            position += 1
        start = position
        while position < len(text) and "0" <= text[position] <= "9":
            position += 1
        # Check length before int(): malformed huge markers must not construct
        # giant integers or depend on Python's decimal-string conversion limit.
        digits = text[start:position]
        if (len(digits) not in (1, 2) or digits[0] == "0"
                or (len(digits) == 2 and digits != "10")
                or (parenthesized and (position == len(text) or text[position] != ")"))):
            raise ValueError("СтрШаблон: недопустимый формат маркера подстановки")
        if parenthesized:
            position += 1
        index = int(digits)
        required = max(required, index)
        parts.append(index)
    if len(values) > required:
        raise ValueError("СтрШаблон: очень много параметров")
    presentations: dict[int, str] = {}
    for part in parts:
        if isinstance(part, int) and part not in presentations:
            presentations[part] = to_string(values[part - 1]) if part <= len(values) else ""
    return normalize_utf16_pairs("".join(presentations[part] if isinstance(part, int) else part
                         for part in parts))


def _compare_units(first: object, second: object) -> int:
    # Do not invent coercion rules for unprobed non-string arguments.
    if type(first) is not str or type(second) is not str:
        raise TypeError("СтрСравнить: аргументы должны иметь тип Строка")
    left, right = caseless_string_key(first), caseless_string_key(second)
    return (left > right) - (left < right)



def compare(first: object, second: object) -> Decimal:
    return Decimal(_compare_units(first, second))


# Deliberate standalone compatibility policy, not an observed configuration
# metadata value or a universal native default. No environment/locale lookup.
_NSTR_DEFAULT_LANGUAGE = "ru"
_NSTR_SPACE = " \t"
def _nstr_scalar(value: object) -> str:
    kind = type(value)
    # Class equality/membership can invoke a hostile metaclass __eq__. Identity
    # checks must precede every conversion, including primitive subclasses.
    if (value is not None and value is not NULL
            and kind is not str and kind is not Decimal and kind is not bool):
        raise TypeError("НСтр: поддержаны только Строка, Число, Булево, Неопределено и Null")
    # Never call arbitrary objects' __str__. Number presentation retains its
    # existing independent bounds; this is not a general native coercion claim.
    return to_string(value)


def _nstr_letter(character: str) -> bool:
    # Explicit bounded alphabet: no host Unicode identifier/casefold expansion.
    return ("a" <= character <= "z" or "A" <= character <= "Z"
            or "а" <= character <= "я" or "А" <= character <= "Я"
            or character in "ёЁ")


def nstr(value: object, language: object = _OMITTED) -> str:
    """Multilingual selection; see docs/nstr-runtime.md for policy.

    Parse the whole input even after finding the first matching key. A malformed
    later entry invalidates the earlier selection. No template/output table,
    dynamic evaluation, recursive grammar or locale-dependent fallback is used.
    """
    text = _nstr_scalar(value)
    code = "" if language is _OMITTED else _nstr_scalar(language)
    if not code:
        code = _NSTR_DEFAULT_LANGUAGE
    # Numeric presentations are not language codes in this bounded grammar.
    # The native Number/String(Number) control was empty, not conversion proof.
    selected_code = code.lower() if all(_nstr_letter(c) for c in code) else None
    position, length = 0, len(text)
    selected = None
    while position < length:
        while position < length and text[position] in _NSTR_SPACE + ";":
            position += 1
        if position == length:
            break
        start = position
        while position < length and _nstr_letter(text[position]):
            position += 1
        if position == start:
            return ""
        capture = selected is None and text[start:position].lower() == selected_code
        while position < length and text[position] in _NSTR_SPACE:
            position += 1
        if position == length or text[position] != "=":
            return ""
        position += 1
        while position < length and text[position] in _NSTR_SPACE:
            position += 1
        if position < length and text[position] == "'":
            position += 1
            start = position
            parts = [] if capture else None
            while True:
                position = text.find("'", position)
                if position < 0:
                    return ""  # No closing quote, including a final doubled quote.
                if position + 1 < length and text[position + 1] == "'":
                    if parts is not None:
                        parts.extend((text[start:position], "'"))
                    position += 2
                    start = position
                    continue
                if parts is not None:
                    parts.append(text[start:position])
                position += 1
                break
            while position < length and text[position] in _NSTR_SPACE:
                position += 1
            if position < length and text[position] != ";":
                return ""
            if parts is not None:
                selected = "".join(parts)
        else:
            start = position
            position = text.find(";", start)
            if position < 0:
                position = length
            if text.find("'", start, position) >= 0:
                return ""
            if capture:
                selected = text[start:position].strip(_NSTR_SPACE)
        if position < length:
            position += 1  # The verified separator; every loop moves forward.
    return "" if selected is None else normalize_utf16_pairs(selected)


def _bsl_nstr(value: object, language: object = _OMITTED) -> str:
    # The direct emitter represents integers as int. Keep the Python-facing
    # nstr contract, and pass BSL Number through the existing bounded renderer.
    return nstr(Decimal(value) if type(value) is int else value,
                Decimal(language) if type(language) is int else language)


BUILTINS = (
    ("НСтр", _bsl_nstr, "NStr"),
    ("СтрСравнить", _compare_units, "StrCompare"),
    ("СтрЧислоВхождений", _occurrence_count_units, "StrOccurrenceCount"),
    ("СтрЧислоСтрок", _line_count_units, "StrLineCount"),
    ("СтрПолучитьСтроку", get_line, "StrGetLine"),
    ("СтрШаблон", template, "StrTemplate"),
    ("СтрДлина", _string_length_units, "StrLen"),
    ("Символ", character, "Char"),
    ("КодСимвола", _character_code_units, "CharCode"),
    ("Лев", left, "Left"),
    ("Прав", right, "Right"),
    ("Сред", mid, "Mid"),
    ("Найти", _find_units, "Find"),
    ("СтрНайти", _str_find_units, "StrFind"),
    ("СтрЗаменить", replace, "StrReplace"),
    ("СтрНачинаетсяС", starts_with, "StrStartsWith"),
    ("СтрЗаканчиваетсяНа", ends_with, "StrEndsWith"),
    ("СокрЛ", trim_left, "TrimL"),
    ("СокрП", trim_right, "TrimR"),
    ("СокрЛП", trim_all, "TrimAll"),
    ("ПустаяСтрока", is_blank, "IsBlankString"),
    ("ВРег", upper, "Upper"),
    ("НРег", lower, "Lower"),
    ("СтрРазделить", split, "StrSplit"),
    ("СтрСоединить", join, "StrConcat"),
)

# Stable identity for direct optional-argument admission.
_DIRECT_STR_FIND_ABI = _str_find_units
