# Private MCP connection review correspondence

The original configuration database owner compares one reserved MCP connection
with the current imported configuration and protected project review history.
Its private observation identifies matching content and declarations at a bounded
transaction point. It does not enroll the connection or change its lifecycle.

## Inputs and authority

`observe_current_connection_review` accepts the current domain/request, explicit
tenant and application project, connection ID and canonical `ConnectionEnrollment`
bytes. The existing command supplies expected connection and authorization
generations, desired generation, review evidence ID and configuration digest.
The owner derives deployment, environment, database binding and schema from
original custody. Both current integration-management and credential-management
grants are required, including for an anonymous connection.

The original transaction checks schema, original lineage, recovery identity and
the unset mutation seal. It requires Read Committed isolation and refuses an
inherited different setting. It locks the desired head before taking a shared lock
on the reservation. A separate subsequent query checks the sticky disconnect
fence, so a disconnect that committed before the lock was obtained is visible.
Current authority and custody are rechecked after reads and waits. SQL bounds
limit identity JSON before client decoding; schema and digest checks follow.

## Exact correspondence

The complete immutable reserved record must match its canonical creation request
and stored digest. It remains project-owned, generation 1, authorization generation
1 and `reserved`, with null approval, credential, verification and workload fields.
Granted scopes stay empty and the configuration-review blocker remains present.
Disconnected or foreign-scope reservations cannot produce an observation.

The current desired revision, payload and release manifest must exactly match
the protected project review's original bytes. Review ID, configuration digest,
repository, environment, merge commit and release pin agree. Deployment import
and project review retain their different scopes, policies and candidate digests;
one review does not substitute for the other. Registry bytes are bound through
that shared manifest and payload, because project history stores no raw registry.
Retained ancestry follows that review's own prior desired commit, which may be
absent or differ from its target and review bases.

Select exactly one signed integration profile for the reservation and reject
ambiguous connection associations or duplicate declaration IDs. Match its MCP
server, transport, protocol revision, authentication profile and destination.
The registry authentication profile must permit that mode, server and destination.
Anonymous connections have null identity bindings throughout. Authenticated
connections match the signed binding, captured pins and exact same-project identity
intent, including its recomputed digest. Declared identity and evidence references
remain unverified; they establish no provider ownership or qualification.
Identity timestamps retain the identity creator's RFC 3339 validation semantics.

## Result and currentness

The frozen result contains bounded identifiers and content digests, with a redacted
representation and serialization refusal. Each `document` access returns a fresh
copy. It exposes no endpoint, secret reference, identity subject, approval text or
complete global configuration, and `qualified_for_runtime` remains false.

The owner retains desired-head and reservation locks through original commit,
then performs a final activity-free current-admission check before return. Desired
state or disconnection can advance after locks release. The result is evidence of
the observation, never a reusable enrollment token; a later enrollment writer must
repeat current checks inside its own committing transaction.

## Validation and remaining work

Matched local source and ordinary-installed verification passes 768 cases per
mode: 735 unit, five authenticated backend and 28 original installation/import
cases, including 23 new correspondence cases. Genuine trials create the original
installation and reservation through their actual producers, seed MCP registry
artifacts before initial signing, and bind real connection/identity IDs in one
signed successor. Separate project review and deployment import consume identical
signed bytes. Cases cover positive joins, stale pins, scope, disconnection ordering,
grant loss, bounded waits, expiry and cancellation. Ordered cases and all phases,
one frozen product/test input snapshot, product package bytes and dependency
versions match; dependency file bytes are not captured. Independent observations
verify state preservation, exact owned-resource cleanup and secret-file absence.
Q1 failed in fixture catalog setup because schema declarations duplicated release
coordinates. One shared schema artifact preserves all three consuming edges
without changing catalog validation. Q2 failed on incorrect expected-exception
assertions; correcting those test assertions changed neither product nor fixture
files. Q3 left four installed cohorts without reports after aged dependency files
disappeared. The scheduled OS temporary-directory cleaner is the high-confidence
cause from logs and file ages; individual deletions were not directly traced.
Their supplemental cleanup covers recorded
events and owners only; missing XML leaves listener-inventory coverage incomplete.
The source ordering fixture's LIKE placeholder and impossible dual-head wait were
corrected in tests. The original source pins port-audit failure remains retained;
after quiescence, supplemental cleanup passed all 2,205 checks, with the reused
ports attributed to the later source wait process. Q4 added dependency-metadata
validation, journal and target resource properties, and explicit original listener
owner bindings with rejection of mixed unbound evidence. Installed dependencies
now live in the project cache outside OS temporary storage. Q4 remains failed.
D1 ran three unchanged ordering cases per mode, one workload at a time: source and
installed each passed nine phases and a 1,250-check cleanup audit with unchanged
code and deadlines. This supports workload contention as an explanation, without
general performance or qualification claims. D2 reproduced SQLSTATE 55P03 in one
source case; setup, teardown and guards passed. One three-backend wait chain was
captured once on the sixth poll, and all 369 cleanup checks showed absence. The
first test-only correction retained the disconnect backend as the immediate
blocker. Q5's source ordering trial still failed the original exact-class
exception oracle. Its JSON/XML failure remains retained alongside a passing
1,983-check cleanup audit with all owned resources and secret files absent.
Separate source and ordinary-installed predicate checks reproduced the subclass
type-identity mismatch. The subsequent one-line test correction uses isinstance
while preserving the exact 409 status, ordering barriers, deadlines and state
assertions. The predicate checks accept 409 and reject 403; they alone do not
verify the original concurrent end-to-end scenario.
Q4's original installed-ordering audit retains its unresolved-port failure; a
separate post-quiescence audit passed 1,981 checks and establishes current cleanup
only. Historical listener existence, identity and cause remain unknown. These
environment, fixture, test and harness corrections do not claim a product fix.
Q1, Q2, Q3, Q4, Q5 and both diagnostic trials remain retained; fresh Q6 builds and
paired trials verify the final inputs. Diagnostic and predicate-only results
contribute no qualification credit.
Q6 retains one procedural exception: the source-positive supervisor started with
stale CPU admission; the delay cause is unknown, and fresh-admission compliance
is not claimed for that launch. Its runtime result remains separately bound.
The original Q6 source-authority cleanup audit failed on one unresolved numeric
port. An evaluator-only correction restores recorded installation-proxy ownership;
13 regression checks pass, and a new independent audit passes all 1,471 checks
against the same 2,939 original evidence inputs. Recorded original PID absence
supports ownership inference; the original-time socket result remains unknown.
Only that source-authority label uses the separately bound corrected audit.
All runtime reports and every other audit remain at their original frozen Q6 paths. The
external reconciled aggregate preserves the original failed audit and every
earlier trial; it claims neither a product fix nor whole-slice acceptance.
Controlled arrival barriers preserve real refreshes, admissions and SQL deadlines;
their ordering results do not establish uncontrolled timing or deadline performance.
Shortened session expiry, raw grant deletion, oversized identity storage and
connection-local isolation settings are declared negative fixture faults.

This component adds no public API/UI, enrollment, credential access, provider or
MCP call, activation, migration or new persistent effect. Original custody refresh
remains required. The separate [current native-profile correspondence owner](native-connection-review-correspondence.md)
has its own revision and lifecycle checks. Its matched local source and ordinary-installed
Q5 evidence passes within the linked fixture and delayed-audit limits.
Repository/resource joins, SMTP correspondence and the later credential
and activation workflow remain open. ADM-26, TEN-09 and whole-slice qualification
are not completed by this private observation.
