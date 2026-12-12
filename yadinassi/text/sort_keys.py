"""Stable text sort weights, independent of string equality or host locale."""

import re
from string import ascii_uppercase
from unicodedata import normalize

_RUSSIAN_ALPHABET = 'абвгдеёжзийклмнопрстуфхцчшщъыьэюя'
_CASE_WEIGHTS = str.maketrans(ascii_uppercase, ascii_uppercase.lower())
_RUSSIAN_CASES = _RUSSIAN_ALPHABET + _RUSSIAN_ALPHABET.upper()
_CASE_WEIGHTS.update(str.maketrans(
    _RUSSIAN_CASES, ''.join(sorted(_RUSSIAN_CASES)[:len(_RUSSIAN_ALPHABET)]) * 2,
))


def _latin_accents():
    # Canonical variants of ASCII letters in the Latin blocks. Do not equate
    # ligatures, sharp s, or unrelated Unicode scripts with ASCII spellings.
    accents = {}
    for start, stop in ((0xC0, 0x250), (0x1E00, 0x1F00)):
        for code in range(start, stop):
            letter = chr(code)
            parts = normalize('NFD', letter)
            if len(parts) > 1 and parts[0].isascii() and parts[0].isalpha():
                lower = letter.lower()
                if len(lower) == 1:
                    _CASE_WEIGHTS[code] = ord(lower)
                accents[code] = ord(parts[0].lower())
    return accents


_PRIMARY = _latin_accents()
_CASE = tuple(_CASE_WEIGHTS.get(code, code) for code in range(max(_CASE_WEIGHTS) + 1))
_REKEY = re.compile('[' + re.escape(''.join(map(chr, _PRIMARY))) +
                    '\ue000-\uf8ff\U0010ffff]')
# Move BMP private-use characters after assigned supplementary letters,
# as in both captures. Escape the marker so two input keys cannot collide.
_PRIVATE_MARKER = '\U0010ffff'
_PRIMARY.update(
    (code, _PRIVATE_MARKER + chr(code)) for code in range(0xe000, 0xf900)
)
_PRIMARY[ord(_PRIVATE_MARKER)] = _PRIVATE_MARKER * 2


def text_sort_key(value: str) -> str:
    """Keep case and trailing-space ties; retain accents as secondary weights."""
    value = value.rstrip(' ') or value
    if value.isascii():
        return value.lower().replace('\0', '\0\1')
    letters = normalize('NFC', value).translate(_CASE)
    if _REKEY.search(letters) is None:
        return letters.replace('\0', '\0\1')
    # Encode a primary/secondary pair as one string. Escaping literal NUL
    # keeps extensions of a primary key above its accented variants.
    primary = letters.translate(_PRIMARY).replace('\0', '\0\1')
    return primary + '\0\0' + letters
