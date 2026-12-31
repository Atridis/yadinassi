"""Numeric and numeric-mask Date Format; native witnesses are documented.

No host locale, binary float, or Decimal-context rounding is used. Decimal
fixed-point conversion is only needed for integers beyond the host str limit.
This is not the complete native date/Boolean/numeric format language.
"""
from decimal import Decimal

from yadinassi.temporal.dates import BSLDate, _parts as date_parts
from yadinassi.temporal.date_formatting import date_tokens as _date_tokens, local_date_tokens, render_date_tokens
from yadinassi.types.values import NULL, to_string

_ALIASES = {"NFD": "NFD", "ЧДЦ": "NFD", "NDS": "NDS", "ЧРД": "NDS",
            "NG": "NG", "ЧГ": "NG", "NGS": "NGS", "ЧРГ": "NGS",
            "NZ": "NZ", "ЧН": "NZ", "L": "L", "Л": "L",
            "ND": "ND", "ЧЦ": "ND", "NLZ": "NLZ", "ЧВН": "NLZ",
            "NN": "NN", "ЧО": "NN", "NS": "NS", "ЧС": "NS",
            "NF": "NF", "ЧФ": "NF", "BF": "BF", "БЛ": "BF",
            "BT": "BT", "БИ": "BT"}

# Recognized native families outside this bounded slice must not become no-ops.
_UNIMPLEMENTED = frozenset()
_EXTENDED = frozenset(("ND", "NLZ", "NN", "NS", "NF", "BF", "BT"))

def _unsupported():
    raise ValueError("Формат: формат вне поддержанного подмножества Yadinassi")


def _parameters(text, *, numeric=False):
    """Whole-input scanner with separate numeric and Date selection rules."""
    result = {}
    date_entries = {}
    extended_names = {}
    i = 0
    while i < len(text):
        if text[i] in " ;\t":
            i += 1
            continue
        start = i
        while i < len(text) and text[i] not in "=;":
            i += 1
        if i == len(text) or text[i] != "=":
            _unsupported()
        raw_name = text[start:i].strip(" \t")
        if (not raw_name or any(not ("A" <= c <= "Z" or "a" <= c <= "z"
                                     or "А" <= c <= "Я" or "а" <= c <= "я"
                                     or c in "Ёё") for c in raw_name)):
            _unsupported()
        folded = raw_name.upper()
        if folded in _UNIMPLEMENTED:
            _unsupported()
        # Numeric/locale names are exact-case; Date aliases are case-insensitive.
        date_key = folded if folded in {"DF", "ДФ", "DE", "ДП", "DLF", "ДЛФ"} else None
        key = _ALIASES.get(raw_name)
        i += 1
        while i < len(text) and text[i] in " \t":
            i += 1
        quote = text[i] if i < len(text) and text[i] in "'\"" else None
        if quote is not None:
            i += 1
            parts = []
            while i < len(text):
                if text[i] != quote:
                    parts.append(text[i])
                    i += 1
                elif i + 1 < len(text) and text[i + 1] == quote:
                    parts.append(quote)
                    i += 2
                else:
                    i += 1
                    break
            else:
                _unsupported()
            value = "".join(parts)
            while i < len(text) and text[i] in " \t":
                i += 1
            if i < len(text) and text[i] != ";":
                _unsupported()
        else:
            start = i
            while i < len(text) and text[i] != ";":
                if text[i] in "'\"":
                    _unsupported()
                i += 1
            value = text[start:i].strip(" \t")
        # Validate every entry, even one later overwritten: unsupported syntax
        # cannot hide behind a valid final duplicate.
        if key == "NFD":
            if not (value.isascii() and value.isdigit()):
                _unsupported()
        elif key == "NG":
            value = _grouping(value)
        elif key == "L" and value != "ru" and not (numeric and value == "en"):
            _unsupported()
        elif key == "NDS" and not value:
            _unsupported()
        elif key == "ND":
            # Zero and -1 are witnessed as disabling the length. Larger
            # negative values and unusually large widths remain unmeasured.
            if value not in ("0", "-1") and (not value.isascii() or not value.isdigit()
                    or len(value) > 2 or not 1 <= int(value) <= 32):
                _unsupported()
        elif key == "NS":
            magnitude = value.removeprefix("-")
            if not (magnitude.isascii() and magnitude.isdigit()):
                _unsupported()
        elif key == "NN" and value not in ("0", "1", "2", "3", "4"):
            _unsupported()
        elif key == "NLZ" and value not in ("", "0", "1"):
            _unsupported()
        elif key == "NF":
            value = _number_mask(value)
        if key in _EXTENDED:
            # Cross-alias precedence for these families has no witness yet.
            if key in extended_names and extended_names[key] != raw_name:
                _unsupported()
            extended_names[key] = raw_name
        if date_key is not None:
            if date_key in {"DF", "ДФ"}:
                if not value and quote is None:
                    _unsupported()
                tokens = _date_tokens(value)
                # Native bare multiword Date masks fall back to the default.
                value = None if quote is None and any(c in " \t" for c in value) else tokens
            elif date_key in {"DLF", "ДЛФ"}:
                value = local_date_tokens(value)
            date_entries.setdefault(date_key, value)
        elif key in {"BF", "BT"}:
            result.setdefault(key, value)
        elif key in _EXTENDED:
            # !todo: conflicting numeric duplicates lack a native witness.
            if key in result and result[key] != value:
                _unsupported()
            result[key] = value
        elif key is not None:
            result[key] = value
        if i < len(text):
            i += 1
    # First duplicate within an alias; Russian alias precedes English alias.
    for canonical, russian in (("DF", "ДФ"), ("DE", "ДП"), ("DLF", "ДЛФ")):
        if russian in date_entries:
            result[canonical] = date_entries[russian]
        elif canonical in date_entries:
            result[canonical] = date_entries[canonical]
    return result


def _number_mask(mask):
    """One number placeholder and literal text; reject other grammar.

    The quoted literal and one-placeholder forms are documented by 1C and
    witnessed in extended48. More elaborate template grammar is !todo.
    """
    before, after = [], []
    current = before
    found = False
    i = 0
    while i < len(mask):
        c = mask[i]
        if c == "'":
            end = mask.find("'", i + 1)
            if end < 0:
                _unsupported()
            current.append(mask[i + 1:end])
            i = end + 1
        elif c in "NЧ":
            if found:
                _unsupported()
            found = True
            current = after
            i += 1
        elif c.isalpha() or c.isdigit() or c in '"':
            _unsupported()
        else:
            current.append(c)
            i += 1
    if not found:
        _unsupported()
    return "".join(before), "".join(after)


def _format_date(value, parameters):
    parts = date_parts(value)  # Validates known state, including empty-date boundary.
    if value.ticks == 0:
        if "DE" not in parameters:
            return ""
        if parameters["DE"]:
            return parameters["DE"]
    tokens = parameters.get("DF", parameters.get("DLF"))
    if tokens is None:
        return str(value)
    return render_date_tokens(parts, tokens)


def _grouping(value):
    # One or two widths; primary 1C regional settings documentation describes
    # single A and A,B (B=0 repeats A). This subset rejects further fields.
    parts = value.split(",")
    if not 1 <= len(parts) <= 2:
        _unsupported()
    for part in parts:
        if not part or len(part) > 2 or not part.isascii() or not part.isdigit() or int(part) > 32:
            _unsupported()
    widths = tuple(int(part) for part in parts)
    if widths[0] == 0 and len(widths) != 1:
        _unsupported()
    return widths


def _check_decimal(value):
    if not value.is_finite():
        _unsupported()


def _decimal_parts(sign, text, exponent, places, zero):
    point = len(text) + exponent
    if zero:
        integer, fraction = "0", ""
    elif point <= 0:
        # Only digits through the first discarded digit can affect rounding.
        size = -point if places is None else min(-point, places + 1)
        tail = text if places is None else text[:max(0, places + 1 - size)]
        integer, fraction = "0", "0" * size + tail
    elif point >= len(text):
        integer, fraction = text + "0" * (point - len(text)), ""
    else:
        integer, fraction = text[:point], text[point:]
    if places is None:
        fraction = fraction.rstrip("0")
    else:
        kept = integer + fraction[:places].ljust(places, "0")
        if len(fraction) > places and fraction[places] >= "5":
            # Round magnitude half away from zero, without a context-sensitive
            # Decimal operation or a host integer-to-string digit limit.
            prefix = kept.rstrip("9")
            zeros = "0" * (len(kept) - len(prefix))
            kept = (prefix[:-1] + chr(ord(prefix[-1]) + 1) if prefix else "1") + zeros
        integer = kept[:-places] if places else kept
        fraction = kept[-places:] if places else ""
    integer = integer.lstrip("0") or "0"
    negative = bool(sign and (integer != "0" or fraction.strip("0")))
    return negative, integer, fraction


def _bsl_format(value, specification=""):
    """Format supported exact scalars; unsupported masks fail explicitly."""
    kind = type(value)
    numeric = kind is Decimal or kind is int
    if (value is not None and value is not NULL and not numeric
            and kind is not str and kind is not bool and kind is not BSLDate):
        raise TypeError("Формат: неподдержанный тип значения")
    if type(specification) is int:
        parameters = {}
    elif type(specification) is Decimal:
        # The numeric second-argument witness is a no-directive format. The
        # broader finite-Number behavior is an explicit local scalar policy.
        if not specification.is_finite():
            _unsupported()
        parameters = {}
    elif type(specification) is str:
        parameters = _parameters(specification, numeric=numeric)
    else:
        raise TypeError("Формат: формат должен быть строкой или числом")
    english = parameters.get("L") == "en"
    if not numeric:
        if kind is BSLDate:
            result = _format_date(value, parameters)
        elif kind is bool and ("BT" if value else "BF") in parameters:
            result = parameters["BT" if value else "BF"]
        else:
            result = to_string(value)
        return result
    width = int(parameters.get("ND", "0"))
    if "NLZ" in parameters and width <= 0:
        # !todo: leading zeros without a positive width are unmeasured.
        _unsupported()
    places = int(parameters["NFD"]) if "NFD" in parameters else (0 if width > 0 else None)
    if width > 0 and places >= width:
        # !todo: native width with no integer slots is unmeasured.
        _unsupported()
    shift = int(parameters.get("NS", "0"))
    if kind is int and not shift:
        zero = value == 0
        sign = value < 0
        magnitude = abs(value)
        try:
            text = str(magnitude)
        except ValueError:
            # Python's int-to-str digit restriction must not restrict Format's
            # exact numeric domain (e.g. a 5001-digit BSL integer).
            text = format(Decimal(magnitude), "f")
        exponent = 0
    else:
        if kind is int:
            # Explicit NS shifts the Decimal exponent; retain the exact
            # existing Decimal range/diagnostic at that operation.
            value = Decimal(value)
        _check_decimal(value)
        zero = value.is_zero()
        if width > 0 and not zero and value.adjusted() - shift + 1 > width - places:
            _unsupported()
        if shift:
            sign, digits, exponent = value.as_tuple()
            value = Decimal((sign, digits, exponent - shift))
            if not value.is_finite():
                _unsupported()
        # Native scientific formatting preserves the exact coefficient and
        # does not expand compact exponents or consult the Decimal context.
        sign = value.is_signed()
        text = format(value, "e").partition("e")[0].lstrip("-").replace(".", "")
        exponent = value.adjusted() - len(text) + 1
    negative, integer, fraction = _decimal_parts(sign, text, exponent, places, zero)
    if width > 0 and len(integer) > width - places:
        # Native overflow does not merely truncate (extended48 cases 07, 08).
        # !todo: measure its rule before rendering instead of inventing one.
        _unsupported()
    if "NLZ" in parameters:
        integer = integer.zfill(width - places)
    # NZ tests the original numeric zero, NOT the rounded or shifted magnitude.
    if zero and parameters.get("NZ") != "":
        return parameters.get("NZ", "")
    separator = parameters.get("NGS") or "\u00a0"
    widths = parameters.get("NG", (3, 0))
    first = widths[0]
    if first and len(integer) > first:
        if english and not parameters.get("NGS"):
            _unsupported()  # English default grouping separator is not measured.
        leading, last = integer[:-first], integer[-first:]
        if len(widths) == 2:
            repeat = widths[1] or first
            groups = [leading[max(0, end - repeat):end]
                      for end in range(len(leading), 0, -repeat)]
            leading = separator.join(reversed(groups))
        integer = leading + separator + last
    result = integer
    if fraction:
        result += parameters.get("NDS", "." if english else ",") + fraction
    if negative:
        appearance = parameters.get("NN", "1")
        if appearance == "0":
            result = "(" + result + ")"
        elif appearance == "1":
            result = "-" + result
        elif appearance == "2":
            result = "- " + result
        elif appearance == "3":
            result += "-"
        else:
            result += " -"
    if "NF" in parameters:
        prefix, suffix = parameters["NF"]
        result = prefix + result + suffix
    return result


def format_value(value, specification=""):
    # Explicit Python API retains its Decimal-only numeric contract.
    if type(value) is int:
        raise TypeError("Формат: неподдержанный тип значения")
    if type(specification) is int:
        raise TypeError("Формат: формат должен быть строкой или числом")
    return _bsl_format(value, specification)


BUILTINS = (("Формат", _bsl_format, "Format"),)
