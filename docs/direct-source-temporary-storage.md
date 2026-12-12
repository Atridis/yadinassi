# Direct source temporary storage

Source temporary storage admits the direct compiler's exact list, Structure
and typed Map forms. ValueStorage's snapshot contract is unchanged:
subclasses, malformed structures and cycles are rejected.

Snapshots validate only the value being put or fetched. Same-server Put/Get
retains the original collection and its aliases. Failed replacement leaves
the previous entry intact. ServerCall transfers its packets independently;
client arrays do not alias stored server arrays.

Exact SourceTemporaryCall markers are validated against the current application's
exact store, operation, wrapper and canonical hooks before argument effects and
again at invocation. A marker installed into a standalone interpreter is rejected
before argument evaluation, including a captured HostFunction value. This does
not grant source capabilities to a standalone interpreter. Ownership, closed
application checks, actual server context and transaction boundaries are unchanged.

The no-VM suite replays the existing source-storage tests and native evidence with
legacy dispatch poisoned. The source-only ValueStorage extension now also admits
bounded typed-map accounting, including native fixture case 14 with its unchanged
expected result. Canonical-key collisions reject. Other unsupported snapshot types
retain their existing failures.
