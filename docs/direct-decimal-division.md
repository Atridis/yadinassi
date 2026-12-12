# Direct Decimal division and signs

The direct translator formerly emitted Python `/`, which uses Decimal context
precision rather than the existing measured BSL division model. It now lowers
`/` to a pure exact-Decimal adapter calling `values.divide`: the
nine-digit-block model with measured away-from-zero half ties (PR83). This is
shared scalar code, not an interpreter or legacy backend fallback. Finite-number checks remain in force. The former 4096-digit Yadinassi work
limit no longer rejects ordinary division.

Unary `+` preserves the Decimal, and unary `-` uses `copy_negate`; neither operation
rounds a long operand to the process Decimal context. This is necessary for
signed division to preserve the native-observed operands. Unknown host objects,
Decimal subclasses, and Boolean operands are rejected without arithmetic hooks.
Both operands are evaluated once, left to right, before admission. Ordinary
source-aware errors, catchability, and assignment atomicity remain unchanged.

The isolated experiment keeps its raw policy unless `decimal_division` repair
is selected. Public direct entries select it. Addition, multiplication, remainder,
string collation and unrelated scalar comparisons are not changed.

Validation distinguishes measured native observations from model extrapolation:
all 71 saved native division suffix records pass, plus saved quotient values,
exact rational model probes and context tests, including operands above 4096 digits. The entire numbers output
still differs in pre-existing string comparison records; this slice does not
claim full numbers parity or universal 1C numeric precision.

Compatibility/performance tradeoff: direct division now incurs the exact integer
coefficient/rounding algorithm cost instead of a raw C Decimal division; no speedup
is claimed.
Python3.10 retains its existing diagnostic column limitation (statement column1
rather than expression column12 in the zero-division test); line and message are
preserved. The independent Python3.12 review reran35 tests:34 pass, one known
string-collation failure in full native numbers prefix.

For an exact `Decimal` whose normalized coefficient contains one digit, the
division helper reads that existing integer digit instead of allocating
an intermediate Decimal and converting it back to an integer. No cache is
added. If a scaled denominator is long enough to prove a zero result without
materializing a power of ten, the helper returns that signed zero at the same
scale. Scale, sign, divmod and rounding otherwise stay
unchanged. Decimal subclasses retain the original coefficient-constructor path,
including validation of invalid/custom digits; the direct adapter continues to
reject subclasses. This optimization targets small coefficients, not arbitrary
division or overall application performance.
