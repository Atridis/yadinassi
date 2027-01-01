"""Fixed UCA 10 DUCET ordering, not a claim of complete 1C locale parity.

Keep exact BSL equality separate. Canonically equivalent spellings can have
equal collation keys without being identical strings. No per-string cache is
retained; the single lazily loaded, read-only table is shared by all callers.
"""

from collections import deque
from functools import lru_cache
from hashlib import sha256
from operator import itemgetter
from pathlib import Path
import unicodedata

from pyuca.collator import Collator_10_0_0
import pyuca


TABLE_NAME = "allkeys-10.0.0.txt"
TABLE_SHA256 = "d4c477aaeb59e026f34688ffb48096c7505aa48ce044757977ace647d0429a17"


@lru_cache(maxsize=1)
def _collator() -> Collator_10_0_0:
    path = Path(pyuca.__file__).with_name(TABLE_NAME)
    try:
        if sha256(path.read_bytes()).hexdigest() != TABLE_SHA256:
            raise ValueError("Изменена таблица сравнения строк UCA 10.0.0")
        return Collator_10_0_0(str(path))
    except OSError as error:
        raise ValueError("Недоступна таблица сравнения строк UCA 10.0.0") from error


def normalized_sort_key(collator, normalized: str, *, caseless=False) -> tuple[int, ...]:
    """Read the pinned trie by cursor without copying each remaining suffix."""
    pending = deque(map(ord, normalized))
    root = collator.table.root
    elements = []
    while pending:
        node = match = root
        end, selected = 0, None
        for length, point in enumerate(pending, 1):
            if node.children is None or (node := node.children.get(point)) is None:
                break
            if node.value:
                end, selected, match = length, node.value, node
        for _ in range(end):
            pending.popleft()

        # A combining mark can extend the match across earlier marks of
        # distinct classes. Discard only the mark that joins the contraction.
        previous = 0
        if match.children:
            for index, point in enumerate(pending):
                current = unicodedata.combining(chr(point))
                if not current or current == previous:
                    break
                previous = current
                descendant = match.children.get(point)
                if descendant is not None and descendant.value:
                    del pending[index]
                    selected = descendant.value
                    break
        if selected is None:
            selected = collator.implicit_weight(pending.popleft())
        elements.extend(selected)
    if caseless:
        # The pinned tables and implicit weights have three components.
        # Only primary/secondary weights participate in caseless comparisons.
        key = list(filter(None, map(itemgetter(0), elements)))
        key.append(0)
        key.extend(filter(None, map(itemgetter(1), elements)))
        return tuple(key)
    return collator.sort_key_from_collation_elements(elements)


def string_key(value: str) -> tuple[int, ...]:
    return normalized_sort_key(_collator(), unicodedata.normalize("NFD", value))


# Definition-time pure kernel identity for the direct relational adapter.
_DIRECT_STRING_KEY_ABI = string_key


def caseless_string_key(value: str) -> tuple[int, ...]:
    """Primary and secondary UCA weights; native-backed subset, not locale ICU.

    Tertiary weights distinguish case (and other variants). Keep secondary
    weights: sharp-s/SS and dotted-I/i are unequal in the owner's native probes.
    Reuse the pinned table and NFD without case expansion.
    """
    return normalized_sort_key(_collator(), unicodedata.normalize("NFD", value), caseless=True)
