# Stable ValueTree Rows.Sort

## Authenticated evidence and scope

Linux 1C 8.3.27.1508 run **40966832988**, attempt 1, PR151 head
`c460c127e76571e6b7930e60d074c19e7373a295`, tree
`02225abeed780d76cfdb16e148d69f144fb8c02d` supplied the unchanged 21-case
[observer](value-tree-sort-measurement.md). Independent audit verified source,
server/client module identity, positive EN/RU controls, identical 6,443-byte
captures and cleanup. Native capture SHA256:
`63264e3a24c6b3381e300f22766c11eecbffb20e17a03fadc95745aec6594871`.
The acquisition failed runtime parity because Sort was then absent; this must
not be rewritten as historical runtime acceptance. The literal capture and
minimal provenance are retained in `tests/fixtures/value_tree_sort/`.

Numeric Sort uses one stable ordering on both interpreter semantic targets,
independent of the Python host OS. This is a local policy, not Windows native
evidence.

## Observed behavior reproduced

`Rows.Sort / Строки.Сортировать` is a procedure with one through three arguments.
The measured calls use a column selector string, optional Boolean recursion
(default False) and optional comparator. Omission and explicit Undefined of the
comparator reproduce the successful numeric case; real CompareValues instances
are unavailable and remain deferred. Expression use rejects before mutation.

Default/False reorders only the receiver's immediate rows. True also sorts its
descendant collections. A child receiver never sorts ancestors or siblings.
Root/row/column/schema identities, per-row cells, Parent, Owner and Level remain
unchanged in all 21 native cases. Existing rows are reordered in their existing
`items` lists; `_all_rows` remains a liveness registry, not traversal order.

Numeric primary/secondary keys, EN ASC/DESC and RU Возр/Убыв reproduce the
observed multikey results. Both 18-row duplicate-key native cases are unstable:
ASC `rcoflibqnkhejmgpda`, DESC `adpgmjbqnkheilfocr`. Yadinassi intentionally
preserves input order for equal keys in both directions: cases 8 and 9 now
produce `cfilorbehknqadgjmp` and `adgjmpbehknqcfilor` respectively.
Replay expects unchanged bytes everywhere except the row permutation in these
two named cases. The native comparison still reports a mismatch rather than
claiming byte parity; its `stable_tie_order_only` field identifies this exact
difference. It is false for a different native permutation, a different
interpreter permutation, or any other change to the capture. Strict acceptance
and the standalone measurement's failing exit on mismatches are unchanged.

Observed invalid selectors (including a missing first/second field and empty
selector), numeric selector, Array recursion, numeric comparator, wrong arity
and expression use leave the tree unchanged. The observer's coarse `A/O`
categories are reproduced; these are not exact localized exception text claims.

## Local safety policy and deferred behavior

Numeric keys accept exact int and finite Decimal, including in untyped columns.
Columns declared as singleton Date or String also sort: Date uses known ticks
(including an ordinary empty date), and String uses the project-wide text
sort key. Types are selected once per column, and a row's keys are computed
once before sorting. Case and trailing-space ties retain input order. This
typed extension is covered by local BSL tests; the authenticated native
observer above is still the original numeric matrix.

An untyped selected column also uses its first reached scalar's Number, Date
or String ordering when all reached keys have that same family. Mixed families
are rejected before changing any collection; a non-recursive call does not
inspect descendant keys. This extends the project stable ordering policy, not
the native observation matrix. Mixed-type declarations with Date/String,
Boolean/Undefined/Null keys, objects and CompareValues remain unsupported. Unsupported flag/key types are rejected
without host conversion, equality or ordering hooks. Numeric subclasses are
not implicitly admitted. Direction tokens outside the four named forms,
repeated selector names, empty comma chunks and optional comma holes are also
conservatively unsupported rather than assigned guessed native semantics.

Iterative validation checks receiver ancestry, exact key types, liveness,
ownership and cell-key identity. Numeric keys are compared without converting
their coefficient to a tuple. Permutations are computed privately before any
list is committed, so invalid input does not partially reorder this tree.

No identity is normalized, cloned, or inferred from cell equality. The observer
still accepts newly observed valid row identities independently of runtime
identity preservation.

The fixed `tree-sort-v1` CI lane checks the stable-order policy using the
original, validated native capture from the same run. Only TS-8/TS-9
may differ, and only in the post-sort order of whole rows. The report
retains both hashes and the strict parity result. Running the probe
without `--require-stable-tree-sort-policy` still requires byte parity.
