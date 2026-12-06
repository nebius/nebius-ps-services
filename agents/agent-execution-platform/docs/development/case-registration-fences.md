# Case registration denial fences

`ai_support.deployment_control.case_registration.invalidate_case_registration`
clears one existing Case registration head through the application database's
privileged migration identity. It accepts exact tenant, project, deployment and
environment identities, the expected positive head revision, and the existing
protected recovery-generation file. The supplied connection must be idle and
remains caller-owned.

The operation validates the connected migration identity and owner role, sets
transaction-local tenant/project scope, and acquires the exclusive tenant guard
before reading the head. It verifies the retained canonical bytes, digest, scope
and revision. One compare-and-set update advances the revision, records the
protected recovery pin and database time, and clears both observation fields.
The function returns only after commit. Missing heads, stale revisions, exhausted
safe integers and malformed retained records fail without changes. Immutable
registration observations remain untouched. A head already cleared can receive
another explicit fence with its current expected revision.

A lost response does not permit a blind retry with a new revision. Read the exact
head through the existing owner before deciding on a new operation; repeating the
old revision is a conflict. The operation creates no receipt or public route and
does not change the HTTP runtime's SELECT-only authority.

The recovery file is a protected input snapshot. This function neither advances
that file nor coordinates deployment-wide recovery. The recovery owner must clear
or advance every affected head before intake resumes. Clearing a head denies new
intake even in an old process holding its previous pin; existing Case history and
exact receipts still follow their separate current authorization rules.

The existing Case HTTP adapter keeps two distinct refusal paths. A cleared head
with the current recovery pin returns `503`. A head whose recovery pin differs
from the API process's protected pin fails the authority check and returns `404`.
Both refuse new intake. Native assertions retain these exact statuses and report
only the observed status code on failure, without response content.

This is a denial operation, not a positive registration publisher. It does not
verify workers, create activation evidence, restore an observation, start Temporal
work, read credentials or perform provider I/O. Successful publication still
requires the C10 current configuration and independent worker qualification owners
specified in [the Case boundary](../contracts/behavior/asa-aep-api-boundary.md#c10-registration-observation-and-current-head).

Focused unit tests exercise closed inputs, role checks, retained-byte integrity,
transaction rollback, CAS and timeout behavior. The native tests use the existing
HTTPS/PostgreSQL fixture with explicitly seeded predecessor registration records;
the product operation performs every tested head change. Those tests cover
runtime privilege refusal, reader/writer serialization, independent stored-state
checks and unchanged authorized history. Fixture predecessor records do not
qualify a real deployment, worker or positive C10 publisher.
