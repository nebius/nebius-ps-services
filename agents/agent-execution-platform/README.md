# Agent Execution Platform

> **Work in progress (WIP).** This project is under active development. Some
> implementation is incomplete or not fully validated; it is not production-ready.

One system combines **Agent Execution Platform (AEP)** and **AI Support Agent
(ASA)** with distinct backend APIs. AEP owns agent definitions, provisioning and
execution for its WebUI and authorized service callers. ASA owns support tickets,
messages and resolution through its own API, consumed by the Support WebUI.
ASA requests AEP investigation work on demand; creating a ticket starts no agent,
and ASA users do not create agents or teams. Both sections share one login,
project context and persistent navigation. See the
[product and API boundary](docs/contracts/behavior/asa-aep-api-boundary.md).
The application design is in
[docs/design.md](docs/design.md), with requirements in
[docs/requirements.md](docs/requirements.md) and executable contracts in
[docs/contracts](docs/contracts).

## Development status

The [resource recovery contract](docs/contracts/behavior/agent-resource-management.md#explicit-policy-and-continuous-recovery)
selects explicit qualified reserves, signed policy version 2 and complete continuous
evidence with preserved stop deadlines. This is source preparation: authenticated
observation producers, current C-20 authority and runtime qualification remain open.

The implemented pure C3 coverage owner retains the first-ingestion result so
mixed-batch replay preserves each observation's original receipt and age. It
checks full registered metric/condition expansion, method receipts and
conservative interval bounds. Missing custody yields empty coverage after
available evidence is checked; contradictions and memory_bytes/volume refuse.
Fallback batch receipts cannot invent an older observation's receive clock.
The initial combined selection passed 265 tests; two direct comparator controls
then exposed a callback defect, and the repaired selection passed 267. These
runs overlap. Independent static rereview reported zero remaining findings;
the exact C3 source component and current documentation are accepted locally
after alignment.
This evidence does not qualify C1, C4, persistence, producers, C-20 authority or
runtime recovery. Complete fingerprints never authenticate their inputs.

The implemented
[pure recovery evaluator](docs/contracts/behavior/agent-resource-management.md#pure-recovery-correspondence-api)
retains interval heads and limits, replay/reset cutoffs, sticky lease/restriction
history and original stop deadlines. The final four-suite pure run passes
640 cases, including all 626 prior cases and 14 new storage-bound controls.
The final independent static rereview reports zero material findings.

Its native cancellation guard checks the exact Event/two-entry dict layout and
built-in `dict.__sizeof__(state) <= 1024` before scanning, then exact string
keys and boolean flag. It rejects sparse retained tables without caller callbacks,
preserves the original Event and passes it to C1. This is a representation/scan
bound, not a RAM quota. The guide retains original failures and repair evidence.
Candidates grant no dispatch, reservation release or runtime recovery clearance.
C5 persistence, authenticated producers, current Run/lease/resume authority,
physical qualification and original deadline translation remain separate owners.

The selected [durable resource custody contract](docs/contracts/behavior/agent-resource-management.md#c-20-retained-state-cas-and-stop-deadlines)
defines twelve private records, five original-byte envelopes, seven transaction
APIs and ten tables with owner-only scope, common locks and finite closure
reserves. Store APIs require explicit original schema bytes; isolated store/schema
source preparation precedes the separate numbered-migration/native acceptance.
Recovery custody fixes exact reservation snapshot bytes and six-role original
joins, including complete Run cancellation evidence and the original clock pin;
it supplies no external current-authority or runtime qualification.
The implemented pure record/request codecs preserve all 34 original
dataclass value types and unchanged public receipt bytes through ByteRecord.
Their focused run passes 243 tests: 228 codec cases plus 15 existing strict-JSON
cases, including real original-owner pure interoperability. ContractRegistry
is a dependency, not a serialized value. Derived evidence lists preserve up to
256 clock IDs and 65 qualification IDs; shared method receipt IDs require
matching digests. The separate RegistrationReceipt <=64 field is unchanged.

A complete snapshot over 16 MiB, built from 40 ingestion requests, retained
2,560 observations without truncation; an exact 16 MiB request passed and one byte
over refused. The 128 MiB raw / 256 MiB encoded standalone ceilings have
arithmetic preflight controls, not full-size allocation or measured storage
proof. Three independent-review findings were repaired: request string admission
before hashing, nonempty recovery metric keys, and original interval limit and
counter bounds. The repaired selection passes 243 tests; independent re-review
reports zero remaining findings. This is local pure component evidence. Existing
C1/C3/C4 source evidence remains separate; C5 persistence, SQL validation,
original producers, current Run/lease authority and runtime qualification
remain open. No codec result grants dispatch or reservation release.

The selected [human identity lease contract](docs/development/human-identity-leases.md)
defines original publication from verified OIDC login and immutable current SQL
revocation facts. Its pure record module now implements six private factories,
five inert immutable native records and unchanged public canonical lease bytes.
The focused local run passed 300 tests (285 new plus 15 unchanged strict-JSON
controls), with no material issue in independent static review. Human identity lease SQL/auth and revoke-all integration now uses ordinary
application migration 62 and installation postconditions 12. Local ordinary-wheel
qualification passed 153 distinct cases across 154 executions: pristine/catalog
checks, combined migrations, signed-fixture HTTPS identity flows and retained
capacity enforcement. Independent cleanup verified all 136 fixture owners absent.
Snapshot floor reads preserve SELECT-only runtime privileges under the existing
tenant guard. This evidence qualifies the frozen local implementation and catalog
path; it does not establish production/cloud readiness, external issuer authority,
complete denial/recovery custody, Run resume, Resource C5 or allocation authority.
Existing false qualification properties and earlier evidence remain unchanged.
Pure records still grant no current identity, work, dispatch, resume or recovery
authority. Bounded retention can refuse new login establishment at capacity.

The [design and delivery map](docs/development/delivery-map.md) preserves all 190
original slice IDs, current design obligations and the component delivery index.
It distinguishes complete document accounting from unresolved semantic joins and
runtime acceptance. Run `make check-design` to detect document or mapping drift.

The private [configuration database owner](docs/development/configuration-database.md)
opens one migration connection from authenticated original installation custody.
Its observation and [desired import](docs/development/configuration-import.md)
check schema provenance, the original platform/pin pair and an unset mutation
seal while retaining custody through connection cleanup. Import authenticates the
signed candidate and acquired coordinator, then atomically stores inert desired
state. Current allocation, spending and activation remain unavailable.

The [allocation-owner prerequisite](docs/development/budget-allocation-owner.md)
implements a fixed original-custodian purpose and bounded application-only
inventory across 23 existing tables. Its 501 focused unit tests pass, with
independent zero-finding review after three reproduced defects were repaired.
Current-policy refusal and incomplete/unqualified result flags remain intact.
Migration 61/postconditions 11 is implemented and reviewed. Its affected schema
selection passes 809 offline tests; separate native trials pass three migration,
124 schema and seven original-custody cases. Genuine remote-owner fences and
positive allocation remain open.
The bounded current-key transport now passes 11 distinct ordinary-installed
MinIO/WitnessPeer cases and 336 offline controls, with independent version/readback
and cleanup verification. Exact CA bytes load before SDK connections while normal
certificate and hostname checks remain enforced. A strict peer NoSuchKey response
does not establish authoritative absence or allocation rights. Provider and full
recovery qualification remain separate; the guide also retains later byte, row
and canonical-output closure.

The private [current native review compiler](docs/development/current-native-review.md)
combines that retained desired configuration with exact project draft revisions.
It authenticates the project session on the original database connection, locks
the expected desired head and returns an unsigned private candidate. It preserves
other projects and deployment settings; later review and publication require their
own current checks.
Private admission bounds identity and authorization SQL before any lock wait and
restores connection settings when returning the pooled connection.
The [complete private intent check](docs/development/current-configuration-intent.md)
also binds repository, environment, commit and release pins, rejects changes to
non-native context and derives exact intent/rendered digests before draft storage.
The [private configuration draft owner](docs/development/configuration-change-drafts.md)
combines those checks with protected immutable revisions, exact retry/CAS and
current-authorized historical reads in one original transaction. See
[current status](docs/development/current-status.md) for qualification evidence;
public draft APIs and activation remain unavailable.

The private [draft/review correspondence reader](docs/development/configuration-change-reviews.md)
compares one exact stored draft revision with protected signed project review
history under current original custody and project authority. It preserves both
intent digests and reports historical content equality. The review does not name
the draft identifier; a match changes no approval eligibility or lifecycle state.

The private [MCP connection correspondence reader](docs/development/connection-review-correspondence.md)
joins one inert reservation to current imported configuration and protected project
review history. It checks exact declarations, identity pins and disconnection under
current authority. Its bounded observation grants no later enrollment or activation.

The private [native connection correspondence reader](docs/development/native-connection-review-correspondence.md)
also binds the current enabled native-profile revision and complete signed Create
request. It checks captured identity integrity, native disablement and connection
disconnection while preserving the reservation. Matched local source and ordinary
installed validation passes 912 cases per mode. Native original scenarios cover
Git over HTTPS with controlled providers; other native targets and SSH have pure
coverage. This grants no enrollment, provider or runtime qualification. Native
review records keep their runtime-qualification flag fixed to false, including
after rejected replacement attempts.

The private [repository correspondence reader](docs/development/repository-review-correspondence.md)
joins a current repository revision, its Git transport and optional provider API
role within one original-owned transaction. Each role must match its current
enabled native profile, inert reservation and the same protected imported review.
Repository resource and ref declarations remain inert; the result grants no source
access or runtime authority. Matched local source and ordinary-installed checks
pass 182 cases per mode, including 41 original-input scenarios and independently
observed cleanup. The guide records the fixture and temporal limits; hosted
provider access, enrollment and runtime qualification remain open.

The pure [denial planner](docs/development/installation-denial-reconciliation.md)
reconciles exact supplied journal history with a closed destination snapshot.
It proposes only restrictive changes, preserves stronger denials and retains
missing subjects and tombstones. Plans grant no database or recovery authority.

The private [observed denial command](docs/development/installation-observed-denials.md)
derives restrictions from the exact journal entries verified against an original
sealed source. It prepares output within the finite observation lifetime and
withholds it after cancellation, expiry or final custody drift. The result is
unapplied evidence; it grants no recovery or successor-opening authority.

The private [denial reducer](docs/contracts/behavior/local-operator-journal.md#bounded-denial-derivation)
validates a complete bounded frozen chain and derives immutable bootstrap,
enrollment, factor and account restrictions. It preserves historical disable
evidence across replacement and rejects contradictory supplied facts. This pure
prerequisite does not authenticate its inputs, apply database changes or grant
recovery authority; persistent replay and successor opening remain unfinished.

The [staged credential catalog check](docs/development/model-catalog-check.md)
adds explicit project API/WebUI commands and a registered private gateway path
for one bounded provider catalog request. Unknown outcomes retain their sender
claim; discovered IDs grant no inference, credential promotion or activation.
An explicit continuing gateway owner discovers approved pending operations and
executes them through the existing claims. Controlled native trials verify
automatic delivery, scope isolation, pagination and joined shutdown. The
[installed catalog command](docs/development/model-catalog-check.md#installed-process-command)
loads protected original inputs and joins shutdown on Unix signals. Deployment
installation and inference-runtime qualification remain unfinished.

The [Run control records](docs/development/run-control-records.md) implement four
immutable private records and two pure canonical byte codecs. They check bounded
fields and intrinsic fence/resume combinations without consulting current
authority or a database. The local source suite passes 1,625 tests, including
15 unchanged strict-JSON checks, and independent source/test review found no
material issue. This qualifies inert data handling; original Run admission,
leases, storage, installed-package and runtime qualification remain unfinished.

The [Run owner records](docs/development/run-owner-records.md) implement ten
inert records, strict original-byte envelopes and two separate pure codecs.
The composed selection passes 2,288 tests: 378 owner-codec cases and 1,910 existing
control, human-parser and strict-JSON cases. Independent review found no remaining
material issue after repairing oversized decoder-selector admission before
hashing. Three producer/replay record formats remain explicitly refused. Actual
HTTP target binding, original authority/activation, SQL migration, installed
packaging and runtime qualification remain separate gates. Existing test counts
overlap earlier suites and are not additive coverage. Composition replaced an
obsolete version-1 test policy with the canonical Resource version-2 fixture;
the production decoder is unchanged and still rejects version 1.

The private [task graph accounting participant](docs/development/task-graphs.md)
retains immutable lifetime task identities and graph revisions in PostgreSQL.
It enforces finite DAG limits under original and current policy, with serialized
replay and revision checks. Protected context issuance, current Run admission,
queues, dispatch and execution remain unfinished; graph receipts grant no runtime
authority. Migration 51 starts with empty storage.

The private [physical reservation kernel](docs/development/resource-reservations.md)
conserves global, tenant and project capacity in PostgreSQL, reserves whole
vectors atomically and partitions parent capacity among children. Unknown
ownership retains charges; release requires exact protected evidence. Allocation
issuance, current Run admission and runtime containment remain separate unfinished
predecessors. The empty migration enables no execution or public admission route.

The private [installation issuer](docs/development/installation-issuer.md) joins
original custodian approval to signed configuration, repository review and target
observations before creating reservation state. Its
[consumer](docs/development/installation-intent.md) reserves an exact customer-Git
head with an external conditional dispatch record. Only the invocation that wins
the dispatch transition may push; restored local state and ambiguous outcomes
cannot grant another send. The private
[journal initializer](docs/development/installation-journal-initialization.md)
extends this lifecycle with separately authorized pin/genesis creates and an
independently retained locator. Source and installed-package trials verify its
creation, replay, interruption and unchanged-consumer attachment paths.
The private [migration payload preparation](docs/development/installation-migration-payload.md)
binds an ordinary wheel and deterministic migration sidecar to authenticated
release artifact instances. It captures and describes the complete first-party
package in a fresh child. Description grants no database or installation permission.
Its wheel inspection retains shipped support Markdown under the exact instruction
subtree and shared path/size limits, with regular non-executable files and complete
RECORD verification. Package acceptance does not qualify instruction content.

The private [database initializer](docs/development/installation-database-initialization.md)
now composes [fresh application schema creation](docs/development/installation-schema-initialization.md)
with the original platform anchor and exact journal attachment. Separate retained
authority and dispatch witnesses govern schema and anchor creation. Every anchor
transaction rechecks authenticated schema provenance and catalog predicates;
read-only reconciliation preserves progressed state without resending creation.
The private [original-installation observer](docs/development/installation-observation.md)
authenticates retained originals and checks existing reservation, journal, schema
and database lineage through a separate read path. Missing or changed originals
remain unresolved; successful observation grants no enrollment or activation authority.
The private [local binding-key borrower](docs/development/installation-local-key.md)
authenticates the original profile and immutable Secret identity, exposing a
short-lived scoped HMAC handle. The key survives bootstrap removal. The protected
[operator lifecycle](docs/development/installation-local-operators.md) now requires
this custody and transaction-local original lineage checks. Fresh schema
postconditions version 3 permit named runtime metadata reads and a private
runtime-role original-lineage predicate. A separate protected runtime input
reader binds a fixed credential handoff to the original database, profile and
runtime reference without loading migration credentials. The concrete runtime
observer authenticates signed originals and retained lineage, then uses a fixed
runtime-role SQL child to verify the original schema, anchor and journal pin.
It preserves durable state and returns diagnostics only. Private runtime
authentication now requires a retained original runtime and key context, with
fixed runtime-only SQL children and async challenge, password, factor and session
operations. Public login integration and full runtime qualification remain open.
The [runtime journal publisher](docs/development/installation-runtime-journal.md)
also requires retained original runtime custody. Its dedicated protected manifest
replaces raw runtime database and journal CLI inputs. Each operation reserves one
exact audit entry before conditional storage writes and atomic SQL acknowledgment;
uncertain outcomes remain reserved without automatic resend. Publication needs
neither the migration password nor local binding-key or bootstrap custody.
Exact journal reads and reconciliation use a separate original-bound observer
and protected manifest. Its SQL transactions are read-only; it refreshes custody
after reads and never settles a pending reservation or resends a write.
The same observer can [verify a complete frozen published prefix](docs/development/installation-journal-prefix.md)
within explicit entry and payload limits. It checks every exact-version link and
the original genesis, then rechecks the current frozen head. This diagnostic
does not establish unpublished source history or authorize recovery opening.
Separate [migration journal contexts](docs/development/installation-migration-journal.md)
authenticate originals with fixed migration credentials for attachment and freeze.
Attachment may rebuild only a missing secondary SQL pin under the exact original
anchor and schema. Freeze requires the existing pin and performs one conditional
head write from an acknowledged reservation; it never implicitly attaches.
The [local mutation seal](docs/development/installation-mutation-seal.md) uses a
separate original migration context to stop further persisted operator and
authentication writes. Fresh schema postconditions3 enforce the irreversible
anchor seal; exact journal drain and read-only observation remain available.
An uncertain seal reply requires separate readback. This does not authorize recovery.
The runtime observer can [compare that sealed source with its frozen journal](docs/development/installation-sealed-source.md),
checking every audit/outbox entry and verified publication receipt. It refuses
incomplete drain or a different cut and reports only the observed database's
agreement with the journal; physical-source lineage and recovery remain separate.
Custodian and recovery-store qualification and combined installation remain
unfinished; origin admission stays unavailable.

The [local composition repair](docs/development/local-composition.md) synchronizes
packaged schemas with the canonical disconnected-reservation contract and keeps
current validation inputs separate from retained historical evidence. Current
tool-setup, model-catalog and extension inventories retain explicit closure
checks and exact original API comparisons. Reviewed OIDC caller bindings retain
the original inventory, and preview fixtures keep tenant budgets outside public
release artifacts. Local TLS fixture certificates support strict X.509 verification
without changing product TLS settings. Native signature/render components and installed-wheel checks have separate proof
boundaries; complete qualification remains open.

The [federation disablement API](docs/development/federation-disablement.md)
fences one connection while requiring the requester to retain current
administrator access through another provider. It preserves activation history
and requires fresh testing for reactivation. Identity provider Settings provides
explicit impact review and exact-result validation, with a shared activation/
disablement uncertainty barrier. Provider and recovery qualification
remain open.

The [browser idle policy](docs/development/browser-session-idle.md) enforces a
30-minute idle deadline within the original identity lease. Activity refreshes
release their locks before application commands; background and stream checks
do not renew activity. Migration 49 requires fresh login for earlier sessions.

The [tenant session-revocation command](docs/development/user-session-revocation.md)
atomically invalidates stored sessions and records a tenant denial while
preserving memberships and grants. Replay after a new login retains that new
session. Directory administration, upstream logout and full IAM qualification
remain open.

The [project suspension API](docs/development/project-lifecycle.md) commits its
access fence, denial/audit/outbox and durable receipt atomically. Current project
or tenant managers can suspend; authorized metadata polling remains available.
Project lifecycle Settings now reviews the impact and reason, binds the command
to both current revisions and validates its exact receipt. Confirmed suspension
clears old client content and retains authorized Settings. Unconfirmed requests
remain unresolved across navigation; only an explicit original-request retry
within its server window or a matching receipt can resolve them.
Namespace readiness, enablement and distributed enforcement remain open.

The private [cgroup measurement reader](docs/development/resource-measurements.md)
captures bounded CPU, charged-memory and PID files with identity checks and
counter-reset detection. Its partial measurements do not establish trusted
sandbox identity, ancestor/node/storage coverage or runtime qualification.
Its optional fixed child-process owner bounds result admission and retains
unresolved cleanup custody; it returns measurements only after child reaping and
process-group absence.

The selected [installation design](docs/contracts/behavior/product-installation.md)
uses one ASA/AEP product chart with standard Helm or Flux and finite product-owned
lifecycle jobs. Nebius MK8s infrastructure remains external; Soperator is excluded.
Chart, install/upgrade and recovery qualification stay within the 190 slices; the
cxcli wizard adapter follows afterward. This is selected design, not delivered
combined-chart or cluster-recovery proof.

The selected [repository workspace design](docs/contracts/behavior/repository-workspaces.md)
lets AEP users register repositories and select them for agent Runs, with private
task clones/worktrees, separate validation and governed integration/publication.
The [research](docs/contracts/research/repository-workspaces-2026-12-05.md) compares
six coding-agent products and Git's isolation limits. The Run selection,
immutable manifest, checkout joins and ref-preview contracts are materialized
across schema mirrors, OpenAPI and generated frontend types. Focused
Python/JavaScript checks cover bounded inputs, duplicate repository IDs, Git ref
spelling, object formats and closed internal records. Registration, preview IO,
Run admission and isolated execution remain pending implementation and
qualification; the UI does not expose repository selection yet.

The selected [positive model-publication continuation](docs/contracts/behavior/model-provider-administration.md#initial-anonymous-model-qualification-and-publication)
keeps genuine qualification, signed publication and gateway loading separate,
then commits the affected current heads atomically. Its authority producers and
successful agent activation are still being implemented; existing scoped checks
do not establish this positive path. Controlled-target observations remain separate
from executor reports, actual accounting and production runtime qualification.
API-triggered probes use a fixed authenticated handoff to the existing protected
control process; current gateway status remains separate from effect authority.
The [publication compiler](docs/development/project-model-publication.md) and
[private gateway components](docs/development/model-gateway.md) are integrated;
their current authority, database and transport composition remains unqualified.

Verification now shares one operation-owned cancellation signal from API startup
through nested release and configuration checks. Async callers join their work;
bounded subprocess cleanup retains private custody until quiescence is proved.
The [verification guide](docs/development/release-manifest-verification.md)
describes the required caller contract. Reviewed component checks pass; combined
installed and native qualification remains pending. The controlled qualification
fixture separately passes all nine local TLS lifecycle checks.

Private [SIGNAL handoff storage](docs/development/case-signal-handoffs.md) and
[original contributor authority](docs/development/case-message-authority.md) are
implemented with 69 final SIGNAL controls and 231 authority unit cases passing.
Their fourteen PostgreSQL criteria pass on a frozen predecessor to migration 33.
Received admission stays separate from conversation application and its Event;
neither component creates agents. Migration 33 now extends immutable messages and
application history for ordered follow-ups, preserving initial-create outcomes.
Its 135 unit/regression cases and all six scoped PostgreSQL criteria pass, with
independent cleanup. Earlier failed validation trials remain retained. It adds
no queue, writer role or runtime authority; actual worker application is pending.
Case-bound conversation contracts now permit a null Run with positive
generation; case-free messages still require a Run. All 122 focused Python,
frontend and historical-contract checks pass; no conversation reader is added.

[Case cancellation admission](docs/development/case-cancellation.md) commits a
received command and immediate PostgreSQL admission fence under current
`task.cancel` and Case/source/audience rights. Exact retries retain the original
cancellation generation; reserved control capacity remains available. Existing
handoffs preserve reconciliation evidence. The response keeps cleanup pending;
workflow drain, terminal cancellation and investigation controls remain open.
The Support UI now reviews the reason and current ticket revision before
cancellation. Confirmed or uncertain cancellation blocks new messages across
navigation and access refresh. Explicit retry retains the original request and
deadline; receipt reads never imply cleanup has finished.

The selected local-operator continuation keeps public opening closed until
original installation lineage and independent recovery are established. Platform
federation will retain the real local actor and require an exact audited reason;
tenant identity and activation requests keep their existing boundaries. The
separate platform request and generated contracts now pass 170 contract cases;
30 repository guard tests and two private controls preserve historical contracts.
Actual actor storage and audited activation remain pending. Restored opening
still needs the explicit successor-generation journal handoff.

The combined [product chart](docs/development/foundation-chart.md) is the single
first-party chart. Its closed central, remote-connector and finite-operation
profiles share explicit release ownership and source pins. Logical lifecycle
steps remain separate from Helm releases; retained namespace/Lease/receipt custody
remains outside ordinary chart cleanup. The candidate compiler checks expanded
prerequisites, selected artifacts, values, worker-build coexistence and rendered
placement. These structural checks do not authenticate a release or qualify installation.

The separate [product-release preview](docs/development/installation-preview.md)
authenticates complete original configuration/release inputs, binds the selected
archive and values, and runs local Helm rendering followed by resource ownership
checks. It previews one first-party release without querying or changing a target.
Its result does not qualify upstream dependencies, installation or activation.

The private [reviewed-original preflight](docs/development/installation-originals.md)
shares that content-verification path and independently observes the approved
repository source. It requires the signed configuration, compiled source, release
manifest and review scope to agree. Its immutable observations grant no
installation or runtime authority; original issuance and target/recovery binding
remain separate prerequisites.

The private [target observer](docs/development/installation-target.md) checks
the selected API/CA binding and original system and control Namespace identities
through authenticated Kubernetes reads. It uses the `kube-system` UID as an
installation-domain convention. Matching identities do not prove a fresh cluster,
bootstrap approval or recovery authority; replacement and uncertain observations
refuse without creating resources.

The former standalone foundation/worker charts and private foundation writer have
been retired. Their focused and native results remain predecessor evidence.
The current [installation admission](docs/development/foundation-apply.md) refuses
before credentials, filesystem changes, coordination or process execution.
Original-input verification, protected custody and bounded preview primitives are
preserved for the future installation owner. Complete runtime assembly, operator
custom-resource rendering, actual application and recovery qualification remain
pending.

The private [coordination component](docs/development/deployment-coordination.md)
also passes two opt-in trials against an actual development Kubernetes API:
Lease contention/renewal/prepared release/reacquisition and unresolved-attempt
retention. Independent object reads and exact namespace cleanup qualify these
protocol operations with synthetic inputs, not complete product installation.

The pending-only [worker process](docs/development/case-worker-target.md) and
ordinary backend image recipe remain integrated. The combined chart preserves
its exact process, local probes and credential mounts. Readiness remains false,
including after certificate installation. A fixture-assisted native AMD64
Kubernetes trial additionally verifies the installed pending worker, restricted
Pod execution, exact package inventory and normal termination. It does not qualify
combined chart delivery, issuer enrollment, queue/build admission or Case application.

The selected [original registration contract](docs/contracts/behavior/asa-aep-api-boundary.md#original-case-worker-registration)
adds bounded enrollment/evidence custody in the shared identity registry. Inert
records and schema preparation precede registrar composition, a root-allocated
migration and native qualification; enrollment grants no Case application.

The local worker credential command is integrated with 62 focused passing tests.
The initial agent-validation backend is integrated with 196 component passes,
including eight original-signature cases. A fresh trial of all seven native
HTTP/PostgreSQL cases now passes with complete handoffs, independent cleanup and
joined monitoring. The earlier failed cleanup lifecycle, controller disposal and
unjoined monitor remain recorded. Only the private observer was repaired.
Activation admission now returns 409 without state change when current authority
is unavailable. Its 139 unit cases and nine native criteria pass. Those native
criteria share the frozen 23-case predecessor trial with the fourteen Case checks;
independent cleanup and monitoring pass. Current full-backend qualification is
still pending.
Positive activation still needs its real authority owner.
Validation and activation admission now lock the saved agent head before reading
its immutable revision, so a concurrent revision commit is visible after a lock
wait and stale commands retain their revision-conflict response.
These results preserve explicit runtime/activation proof boundaries.
The Check configuration UI is integrated with 149 passing focused executions,
types/lint/format checks and a private build. Its local browser/API/SQL journey
now passes with 35 request completions, diagnostics-only changes and exact cleanup;
successful configured validation and activation remain unproven. The bounded worker exec transport now passes 70 unit cases and all
15 declared controlled TLS/WSS cases, with 20 independent cleanup checks.
The product omits an unintended empty extension header while keeping compression
disabled. Intended refusal, cancellation and timeout stages are verified. Earlier
fixture and handshake failures remain retained; this is local transport proof,
not actual Kubernetes enrollment or worker authority.

ASA ticket-message admission and its Support UI are now integrated. The backend
passes 237 component cases, including strict scalar replay controls, and registers
forward migration 32. The UI passes 181 focused executions, whole-frontend types,
scoped quality checks and a private production build. Runtime schemas add only
CaseMessage, preserving all 160 prior definitions; 102 Python and three selected
TypeScript checks pass. Historical predecessor fixtures and the combined migration
oracle are aligned without rewriting older migrations. All ten declared native message
criteria now pass with independent cleanup and exact source/runtime postflight.
The preceding trial's fixture teardown failure remains retained; no product fix
is claimed for that retry. The current received-message browser journey also
passes with 26 request completions, independent SQL and exact cleanup. Admission
writes only the existing input/command/received-receipt/pending-SIGNAL owners; it creates no agent, Run,
conversation projection or Event. Delivery and authenticated application remain
separate work.

Protected C10 evidence retention now preserves authenticated original configuration
and release bytes plus merged-review provenance in one immutable deployment-scoped
record. All 118 component criteria pass, including six actual signature/controlled
review-reader cases. It grants no runtime access, reserves no desired generation
and publishes no current head. All eleven PostgreSQL criteria pass on the frozen
retention candidate with manual migration 31. The central dispatcher registers
migrations 30 and 31; seven separate storage/upgrade criteria pass on the combined
candidate. These proofs do not grant current runtime authority.
Project-scoped history has a separate
[protected owner](docs/development/project-configuration-evidence.md).

Initial Case application storage now has immutable transition, projection and
Event history with a scoped head, preserving existing intake and command owners.
All four frozen native storage criteria pass, including manual migration 29-to-30,
with independent cleanup. Migration 30 grants runtime reads only. The central
dispatcher registers migrations 30 and 31 after 29. Seven separate storage/upgrade
criteria pass, covering four manual Case-storage criteria and three historical
upgrade paths. Authenticated worker application remains pending.

The [Case detail reader](docs/development/case-projection-reads.md) now returns
the latest committed application projection under current Case/source/audience
rights. One SQL snapshot joins its head and immutable projection; each response
receives a fresh reader-bound cursor. Seven new native reader criteria and ten
storage/upgrade regressions pass with explicit fixture-owned application tuples.
This verifies reads, not authenticated application, Temporal or event delivery.

The [continuing-worker observer](docs/development/deployment-worker-identity.md)
now reuses the bounded Kubernetes HTTP reader to join Namespace, Deployment,
ReplicaSet and Pod ownership. Its 163 unit cases and two controlled HTTPS cases
pass. This proves observed ownership facts; actual Pod enrollment, registration
and Case application remain pending. The selected private Case handler owns SQL;
workers receive no application DB credential. Existing I-09 qualification precedes
activation, and successful Case application requires real current C10 publication.
The selected [bounded Pod-local enrollment](docs/contracts/behavior/asa-aep-api-boundary.md#fixed-worker-enrollment-profile)
now has one fixed local command, authenticated Kubernetes exec transport and
the integrated image/chart components above; runtime authority remains pending.

The common [integration reference checks](docs/development/configuration-references.md)
now reject dangling binding/authentication references for every transport, while
REST/SMTP runtime semantics remain unchecked. The 222-case focused corpus passes,
including 51 signed assembly cases. First-party chart inspection now enforces the
selected six required regular files after complete archive validation; all 103
focused archive cases pass, including signed composition under network denial.
These results do not establish runtime or complete slice qualification.

The configuration network-denial test now owns its isolated child and actual pinned
Cosign invocation. All 130 current scoped cases pass on Darwin, including 69
affected cases; prior cleanup failures remain retained. Linux execution and the
full login gate remain unqualified.

The read-only [workspace access view](docs/development/cloud-workspaces.md) is
implemented with 112 passing component/adapter cases. It shows saved membership
and capabilities through the declared APIs, distinguishes unavailable data from
empty selections, and clears prior detail on access refresh. Runtime schemas add
the two response roots with all prior definitions preserved; 33 focused controls
pass. Backend native and actual browser qualification remain separate.

The [deployment ownership reader](docs/development/deployment-ownership.md) passes
70 unit cases and one controlled HTTPS test with verified resource cleanup. It
returns bounded observed facts; it creates no SQL ownership, activation or recovery
grant. Live Kubernetes and complete slice qualification remain pending.

The [workspace metadata APIs](docs/development/cloud-workspaces.md) now return
stored membership and the exact head-selected capability revision under current
read permission and private ownership. The shared response owner now supplies a
server-generated X-Request-ID without reflecting caller input. All 14 focused
native criteria and a separate six-criterion regression pass, with independent
cleanup; the 107-case focused unit corpus also passes. Earlier failed trials remain
retained. These reads add no sharing or runtime capability grant; actual workspace
browser qualification remains separate.

The [extension candidate inspector](docs/development/extension-bundle-candidates.md)
checks independent platform, mandatory-tenant and project selections, exact
scope/revision bindings and deterministic dependency order. It preserves mandatory
tenant sequence and returns detached structural evidence; declared bundle digests
and runtime authority remain unverified. Its tools-view inspection also requires
each availability row to reference a component in that exact selected bundle,
preserving status observations without granting permissions.

The [extension package validator](docs/development/extension-package-validation.md)
now rejects embedded private-key markers and credential assignments using the
existing shared scanner rules. Its 216 affected unit and six boundary CLI cases
pass; references and placeholders retain their existing syntax exceptions.
This is finite local rejection, not comprehensive secret-safety certification.

The [registration denial fence](docs/development/case-registration-fences.md)
now clears an exact current head through privileged revision CAS, preserving
history and denying new intake. Its 62 unit cases and all ten native criteria pass,
with prior failure and independent cleanup evidence retained. Positive publication
and full recovery remain separate. Twenty additional Temporal in-memory TLS
cases and the shared component Make target pass; those checks started no server.

The [Temporal frontend assembly](deploy/temporal/README.md) is implemented with
245 passing component cases and an actual Darwin ARM64 build linking Go 1.26.11,
Temporal Server v1.32.2 and API v1.63.5. It uses verified certificate identity,
fixed authorization controls and a protected startup policy. Existing Makefile
and CI commands include the component. One frozen local frontend trial now
passes actual startup, approved mTLS health/server-info calls, rejected anonymous
and wrong-CA peers, unapproved-leaf and incorrect-health-scope denials, and the
declared Watch denial. Independent SQL confirms only the expected startup records
and no workflow executions; all 17 independent cleanup checks pass. Source/runtime
inputs remain exact. Earlier failed trials remain retained. Linux images, full
role/namespace/internal/bootstrap behavior, worker routing, upgrade/interruption
and telemetry qualification remain open; this closes no complete slice.

The [private ticket declarations](docs/development/case-intake.md) now validate
closed registration/source inputs and physical deployment scope, preserve immutable
pins, and compute absolute deadlines. All 208 focused declaration tests pass.
The [ticket API](docs/development/case-intake-api.md) implements initial
admission, receipt recovery and authorized detail with current authority checks.
Its source review and 389 combined unit/adjacent checks pass. The initial SQL
locking defect is repaired; all 30 native criteria have passing outcomes across
three declared trials, with prior failures retained. This component proof predates
the private authority foundation, which now passes all 82 distinct native criteria
across six declared trials with prior failures and cleanup evidence retained.
The later pending-authority resolver passes 202 focused unit/regression cases;
that newer helper has no native or worker qualification. The unmounted
[handoff storage seam](docs/development/case-start-handoffs.md) passes 51 unit and
three actual HTTPS/PostgreSQL cases. Production authority publishers, real relay
and workflow execution remain pending. The [audience publisher](docs/development/case-audiences.md)
passes all 28 local PostgreSQL/HTTPS lifecycle criteria with exact cleanup.
Protected production invocation and recovery coordination remain open. Case event schemas now require a Case, generation and workflow
binding while allowing a null Run; all 82 focused checks pass. Event persistence
and workflow delivery remain pending.
The dedicated [Support page](docs/development/support-tickets-ui.md) now provides
manual ticket submission, explicit receipt refresh and authorized metadata detail
through the declared API. Its 121 focused client tests and a controlled local
login-to-ticket browser journey pass. The browser proof predates newer authority
and journal changes; external SSO and workflow execution remain separate. The complete frozen frontend candidate
passes all 1,779 original tests; this is DOM/unit proof, not a browser journey.
Model and native-integration editors stay
in AEP, under their own permissions.

The shared AEP/ASA WebUI foundation includes persistent area navigation and
explicit project-scoped routes. Authorized project users can browse the nine
release profiles and preview their starting content, or choose Custom in AEP.
The API supports durable agent draft creation, listing and revision with current
authority and retry checks. The WebUI saves new conversation-only drafts from a
profile or Custom, with explicit resource, budget and safeguard choices. It lists
saved drafts and revises purpose, resource/budget references, three requested
usage limits and independent Safeguards through Purpose → Capabilities → Review,
preserving other settings. Both editors identify the current step and move
keyboard focus to its heading on step transitions while retaining entered values.
The saved-revision Disable action clears the active
pointer while retaining immutable history; uncertain retries retain their exact
key and payload. Profile selection alone saves nothing.
The implemented [configuration check](docs/contracts/behavior/platform-and-agents.md#durable-agent-configuration-check)
uses a protected signed candidate and explicit unresolved-authority blockers.
Configuration activation, workflow execution and ticket resolution remain
pending. See the
[profile catalog guide](docs/development/agent-profile-catalog.md) and
[agent draft guide](docs/development/agent-drafts.md).
The [saved tool-setup API](docs/development/agent-tool-setup.md) stores a private
return context for an exact saved draft, with independent setup revision checks
and immutable retries. The saved draft's Capabilities step now saves that context
before opening existing project tools. Reloading and selecting the matching
project recovers the private context; returning opens the exact agent at
Capabilities. Stale contexts remain readable but require review and an explicit
fresh save before setup continues. Installed tool references and automatic tool
selection remain pending.
Draft revisions now reject integer-coercing inputs before retry lookup and enforce
the safe-integer ceiling under the existing lock. Causal tests and ten actual
local HTTPS/PostgreSQL cases verify the repair; drafts remain inert.
A separate local browser trial passes a five-field capability revision, read/reload
and separate original-key API replay with exact SQL and cleanup observations.
All 36 requests complete successfully; the earlier failed trial remains retained.
Synthetic setup limits this proof to the scoped UI/API/storage journey.

The [local journal publisher](docs/development/local-operators.md) now passes
50 distinct native criteria across two trials, with the original observer failure
and exact cleanup evidence retained. Provider qualification and recovery opening
remain separate.

The [native profile draft owner](docs/development/native-profile-drafts.md)
implements project-scoped create, list, get and revision metadata with immutable
history and reserved-connection checks. Source review, 61 unit cases and 21 actual
database/HTTPS cases pass, with independent SQL and cleanup verification. Profiles
remain inert declarations, with provider verification and activation pending.
The same owner now compiles exact immutable revisions into the signed
`DeploymentProfile.spec.native_resource_reviews` carrier. Its internal reader
requires both current native-management grants and returns only after session
checks complete. The existing signed reference verifier retains the exact
declarations; neither a candidate nor an authenticated declaration grants review
approval, credential enrollment or activation.
The separate [project review evidence owner](docs/development/project-configuration-evidence.md)
joins original signatures, independent merged-review observations and exact native
revision history under current project authority. It retains immutable historical
approval; enrollment, provider qualification and activation remain separate.
The [repository draft owner](docs/development/repository-binding-drafts.md) adds
project-scoped create/read/revise with an environment derived from reserved Git
connections. Immutable revisions join the same compiler and protected review
history; declarations confer no source access or provider qualification. Application
migration 58 and its retained fresh-schema checks protect this storage.
The [artifact destination draft owner](docs/development/artifact-destination-drafts.md)
adds explicit OCI, Helm and release-asset destination intent with immutable
connection-derived environment and three null evidence references. Its exact
five-field configuration joins the same historical review workflow. Application
M59 and fresh-schema postconditions 9 protect storage; publishing remains unavailable.
The private [current artifact review observer](docs/development/artifact-destination-review-correspondence.md)
joins an exact destination revision, enabled native profile and reserved connection
to current imported configuration and protected signed review on the original
database. It preserves separate management and public-read permissions and returns
bounded, unqualified metadata. Integrated source/installed verification is pending;
the observation grants no provider or publication authority.
Its shared original-installation verifier checks the complete M1–M62 ledger and
installation postconditions 12, matching the current application schema.
The [native draft disablement owner](docs/development/native-profile-disablement.md)
adds reviewed disablement of a saved never-active draft, a durable SQL fence,
bound operation status and exact retry. It preserves configuration and connection
history; disabled profiles cannot be revised or disabled again with a new command.
The [native draft panel](docs/development/native-profile-drafts-ui.md) supports
bounded creation, inspection and revision in the shared project shell. Its 138
focused UI/adapter cases and production build pass. The ordinary local browser
flow also passes: create, revise and attach an explicitly reserved connection,
with independent database and cleanup checks. Reservation setup is separate from
UI actions; credential enrollment, provider access and activation remain pending.

The [configuration reference checker](docs/development/configuration-references.md)
now verifies actual selected model schemas, execution policies and client-tool
manifests through the existing signature paths. Its 197 focused cases pass;
complete dependency closure and configuration activation remain pending. The
[human permission catalog check](docs/development/human-permission-catalog.md)
binds exact packaged vocabulary through the same authenticated facade. Its 105
pure cases and 111 composition/regression cases pass; current permission grants
and runtime qualification remain separate.

`verify_configuration_mcp_schemas` adds exact selected MCP server configuration
and tool input/output schema bytes to the original reference-verification path.
It verifies signed digests and the same bounded closed offline Draft 2020-12
profile used by model and support-tool schemas. Shared artifacts preserve each
consuming edge and integration membership; metadata, executables, configuration
instances and live MCP compatibility require separate qualification.

The [agent-catalog source verifier](docs/development/configuration-agent-catalog-sources.md)
composes the original signature paths with exact installed template, capability
and conditionally required support-catalog bytes. It checks role identities and
signed digest declarations without granting tools or claiming compiled-catalog
admission, current selection or activation.

Its successor `verify_configuration_core_role_dependencies` resolves each
selected core role's model eligibility and tool-profile dependencies, then checks
the selected tools' signed artifact references and exact input/output schema
bytes. It preserves shared dependencies and root-only constraints. Core templates
still grant no tools; instance ceilings, effective authority, mandatory platform
policy content and compiled role bundles require separate verification.

The [support instruction source verifier](docs/development/configuration-support-instruction-sources.md)
adds exact signed file-byte checks for the mandatory skills and references of
selected support roles. General-only selections require no support instruction
files. These observations do not grant tools or establish runtime inclusion.

The [support-role binding verifier](docs/development/configuration-support-role-bindings.md)
checks that each selected support role requests only tool profiles within its
authenticated catalog ceiling, then resolves those profiles to exact typed tool
definitions and joins each selected tool's schema and model-metadata references
to the authenticated release. It also limits the selected workspace to that role's
declared read-only or isolated-write ceiling and resolves each selected role's
model profile through the authenticated model-to-wire mapping. Each selected role
must also appear in that model profile's authenticated `role_ids`. It preserves
per-role mappings, shared tools and models, and narrower read-only choices.
Empty tool subsets are valid and still require an eligible model profile; core-role
ceilings remain unchecked. These declarations grant no runtime access or tool
availability and do not establish filesystem containment or artifact contents.

The successor `verify_configuration_support_tool_schemas` accepts the exact
selected input/output schema bytes, verifies their signed artifact digests and
checks canonical JSON against the existing closed offline Draft 2020-12 profile.
It preserves shared artifacts and every consuming tool reference. The added
schema-content stage performs no retrieval or schema execution; metadata
payloads, tool availability and runtime admission remain separate.

The [skill requirement verifier](docs/development/configuration-support-skill-requirements.md)
joins each selected support role's mandatory dependency closure to signed typed
skill declarations. Required tools must fit that role's actual selected profiles;
dependencies cannot expand its permissions. Skill archive qualification and
runtime admission remain separate.

The [skill artifact reference verifier](docs/development/configuration-support-skill-artifact-references.md)
checks selected mandatory skills' signed artifact IDs and digests, and binds
their exact entrypoint file hashes to authenticated instruction bytes. Both
carrier IDs are retained; they may be equal or different. Archive membership,
complete file coverage and runtime qualification require separate verification.

The [skill archive verifier](docs/development/configuration-support-skill-archives.md)
joins selected signed bundle digests to complete gzip/USTAR bytes, then checks
membership and every declared file under each selected skill's namespace.
Shared bundles retain separate selected-skill observations. Unselected content,
curated instruction eligibility and runtime qualification remain separate.

The [curated skill-content verifier](docs/development/configuration-support-skill-content.md)
joins selected archive files to the exact authenticated packaged mandatory
instruction sources. It validates the supported native header and retains each
signed version label without imposing version ordering. Required references
outside selected skill archives remain explicit; runtime admission is separate.

The [installed runtime declaration check](docs/development/configuration-runtime-bindings.md)
binds signed policies to the ordinary wheel's fixed lock resource and selected
release image identity. Its 205 unit cases and nine installed signature cases
pass. OCI payload equivalence, optional SDK closure, Linux behavior and runtime
qualification remain pending.

The [installed foundation check](docs/development/foundation.md#installed-foundation-component-trial)
builds and installs both product wheels outside the checkout. All 50 original
local component cases pass on its frozen candidate, with installed-origin and
independent cleanup checks. Subsequent contract changes have separate focused
validation; this result does not qualify deployment or the complete foundation slice.

The [tenant-budget content check](docs/development/tenant-budget-content.md)
binds canonical private policy bytes to signed configuration, verifies deployment
identity, and reuses the existing allocation checks. Public release signatures
and generic artifacts are independently verified; customer policy bytes cannot
be selected through a public release artifact. Current budget allocation,
reservation accounting and runtime admission remain separate.

The [global-budget content check](docs/development/global-budget-content.md)
requires a private `GlobalBudgetCapacityPolicy` selected by the same signed
configuration. Tenant and global policies must share deployment and window,
and each tenant limit must fit its global ceiling. Installation input identities
and desired-import replay identities include the original global bytes.
Authenticated ceiling claims do not establish current ownership or complete accounting.

The [allocation conservation projection](docs/development/budget-conservation.md)
checks shared global ceilings and declared retained liabilities across tenants.
One policy revision preserves all charges and refuses unsupported domain reductions.
Its immutable proposal grants no current allocation or spending authority.
The retained C10 ledger selects token, call and cost ceilings independently from
the application-domain allocations; its current-policy gate remains closed.

The [retained configuration accounting reader](docs/development/configuration-budget-accounting.md)
checks protected C10 history across a deployment's environments through the
original database owner. It reconciles cumulative counters with full grant maxima,
including completed and revoked grants, and bounds streamed input and output.
Its private observation remains incomplete and grants no spending authority.

The private [domain spending participant](docs/development/domain-budget-reservations.md)
retains token, tool-call and cost reservations across application, knowledge and
memory databases. Protected root/child envelopes conserve allocations; retries,
unknown outcomes and one-way fencing retain their charges. Empty protected
allocations and missing admission/dispatch owners keep ordinary spending unavailable.

The [runtime-content compiler](docs/development/runtime-content-templates.md)
renders a fixed C-21 template with explicit image and resource bindings. Its 208
focused cases and installed-package CLI smoke pass; the output remains unqualified
and creates no Pod. The
[extension package validator](docs/development/extension-package-validation.md)
checks bounded instruction-only ZIP bytes and their external manifest with 152
passing cases. Structural validity grants no installation or execution authority.

The [agent runtime package proof](docs/development/agent-runtime-package.md)
adds one optional SDK extra to the existing package and lock, preserving existing
dependency versions. Its 67 focused cases pass. A fresh full smoke now passes
after explicit bytecode suppression in the isolated lock probe, with independent
verification of 54 distributions, 6,269 payload files and exact lock-resource
bytes across source, archives and installation. All five earlier failed full
runs remain recorded. This is local macOS package proof; Linux image and runtime
qualification remain pending.
The separate ordinary-wheel lock-resource producer passes 95 focused cases and an
actual build/install smoke, verifying exact source, sdist, wheel and installed lock
bytes. This supplies the fixed resource for subsequent configuration enforcement.

The [workspace suspension API and UI](docs/development/workspace-suspension.md)
support explicitly reviewed suspension of private workspaces with settled
uploads and retained files/specifications. Migration 48 admits only positively
quiescent custody and completed collection, retaining all content and charges.
The migration 44 child-writer fence, readable metadata and immutable
operation/audit/outbox/retry evidence remain enforced.
Current private ownership and an explicit workspace management grant remain
required. General Run/lease quiescence, restore and deletion remain unqualified.

The [workspace API](docs/development/cloud-workspaces.md) creates and lists empty
private workspaces with owner-only metadata access, current project permissions
and atomic retry/audit records. Initial membership and capability selection are
stored together. The AEP landing panel creates, lists and inspects this metadata,
with explicit retries and scoped uncertainty across navigation. The Files panel
uploads text, reviews complete manifests, saves immutable revisions and verifies
downloads. Current authorized observations establish the view after a saved
receipt or refresh. The frozen local browser workflow verifies two uploads and
scans, two manifest revisions, an unassessed specification draft, reload and exact
downloads. Sharing and execution remain pending.
The [specification drafts panel](docs/development/workspace-specifications-ui.md)
selects requirements and design from a saved revision and records ordered
acceptance IDs.
The [proposal API](docs/development/workspace-specifications.md) stores immutable,
unassessed drafts with current authorization and exact retries. The UI confirms
only an exact HTTP 201 receipt and preserves uncertainty otherwise. The
[readiness workflow](docs/development/workspace-specification-readiness.md)
previews exact committed bytes, records one immutable anchored assessment and
accepts a ready proposal through fresh head CAS. Files-panel review and acceptance
controls preserve original-command uncertainty and refresh current metadata
separately. Focused UI and actual local upload-to-acceptance checks pass; combined
browser proof, execution and complete workspace qualification remain pending.

The design validator also exercises scoped tool-setup retry receipts and concrete
workspace attachment/capability/execution joins. These synthetic checks preserve
current authority before receipt lookup and independent capability narrowing;
they do not establish database atomicity or runtime authority.

The [authoring contract checks](docs/development/authoring-contracts.md) exercise
the original positive and negative examples through the product validator and
generated frontend schemas. Start/setup and workspace binding definitions retain
their canonical fields and closed shapes; generated contracts do not activate
their future workflows.

A frozen combined candidate passes 256 focused frontend test executions,
generation and type checks, a production build and 17,903 static assertions.
Independent review verifies its source, dependencies, evidence and built assets;
these checks remain separate from browser and deployment qualification.

The [local-operator factor helpers](docs/development/local-operator-factors.md)
provide fixed-profile password verification, TOTP matching and recovery-code
matching with 114 passing focused checks. They perform no persistence or
authentication grant. The [private local-operator owner](docs/development/local-operators.md)
adds durable enrollment, custody, factor reservations, sessions and denial records.
Runtime and journal inputs accept a null bootstrap reference through a separate
scope type. Protected enrollment authenticates original installation inputs; only
initial prepare requires the bootstrap Secret. Existing profile digests and recovery
generations remain bound to enrollment and journal evidence after its removal.
The expanded private runtime-authentication owner passes 62 unit and 66 local
PostgreSQL/HTTPS cases with independent cleanup verification. Public login, tenant
authority and recovery-safe reopening remain pending.

The [extension quarantine API](docs/development/extension-quarantine.md) accepts
inert ZIP uploads at the existing project and tenant foundation endpoints.
Current scoped authorization, a shared bounded storage pool, exact object
custody and immutable retries precede each receipt. Uploads confer no validation,
installation or execution authority.

The [inert installation API](docs/development/extension-installation.md) now retains
an exact quarantined object version with a separate external manifest. Explicit
validation records structural results, and scoped list/detail and disable/remove
operations preserve durable revisions and artifact references. Local source,
ordinary installed-package and browser checks pass; full-slice qualification
remains open. Structural success grants no activation or execution authority.

Instruction-only content qualification extends that path with an explicit test
and scoped historical evidence. It re-reads the retained ZIP without repacking,
binds the complete manifest inventory and dependency order, and exposes
test/refresh/evidence controls in Tools. The installation guide records the
qualification evidence and supported profile. Activation, trusted runtime
consumption and executable profiles remain separate work.

**Settings · Tenant Foundation** exposes the same instruction-only lifecycle at
`/t/:tenantId/settings/foundation` to users with current `tenant.tools.manage`.
It works without a selected project. Tenant and project uploads, manifests,
receipts and evidence retain explicit scope, while sharing the existing bounded
uncertainty and file owners. Mandatory candidate metadata does not establish
active inheritance; activation and runtime consumption remain unfinished.

Local verification passes all 2,961 frontend tests and a clean tenant-only browser
journey without a project. Separate fault trials verify scoped response refusals,
one-effect original retries, retained uncertain outcomes and actual permission
revocation with current-access refresh. Independent state and cleanup checks pass;
these instruction-content checks do not close full S015 acceptance.

The Agent Execution project view now provides a ZIP upload panel for users with
current tool-install permission. Selected files survive navigation within the
application; access changes discard their bytes. An uncertain result retains its
original upload identity for explicit retry, with exact file reselection when
needed. The panel displays quarantine receipts without claiming validation,
installation or activation.

The [private file API](docs/development/private-workspace-uploads.md) admits uploads,
stores and scans their exact bytes, publishes immutable workspace revisions and
downloads committed files. Publication uses a complete manifest and current-head
CAS; it performs no object-store write. Generated clients, permission mappings,
the [storage adapter](docs/development/workspace-custody.md) and
[local text scanner](docs/development/local-upload-scanner.md) are integrated.
Selected local HTTPS/PostgreSQL/storage/scanner workflows pass. Unknown external
outcomes retain their reservations; local checks do not establish deployment or
provider qualification.
Native upload trials isolate their object namespaces so retained originals from
earlier trials cannot contaminate publication or retention inventories.

The [namespace quota compiler](docs/development/namespace-quotas.md)
requires explicit allocations for the five static service namespaces through the
existing deployment profile. Compiler, generation and installed CLI checks pass;
the five rendered ResourceQuotas remain unqualified for cluster admission.
The packaged [product chart](docs/development/foundation-chart.md) reuses those
quotas and default-deny NetworkPolicies in its central profile. Namespace custody
belongs to the installation lifecycle. Render checks remain separate from actual
Kubernetes admission, CNI enforcement and complete installation qualification.

The [agent configuration compiler](docs/development/agent-configuration.md)
resolves exact resource and budget references from one supplied deployment
profile. It is a pure validation dependency; signed current configuration,
grants, model readiness and activation still require their authoritative owners.
The shared validator also rejects non-integer distributed limits and pending-Run
caps that violate project ≤ tenant ≤ global, including in startup authoring
configuration and authenticated assembly. It does not enforce runtime capacity.
Tool definitions retain globally unique IDs while allowing the same exact MCP
tool name on different servers; names still cannot collide within one server.
Its separate model-setting helper checks explicit choices against supplied
capabilities and returns compatibility diagnostics. It supplies no defaults or
eligibility and performs no provider or lifecycle operation.
The current version-2 resource policy compiler shares one semantic reducer with
configuration consumers and retains complete immutable qualification/recovery
data. The focused source run passed 448 pure cases, followed by independent
review with no confirmed material findings. Its accepted independent design
predicate remains separate source proof. Nine current signed-assembly cases are
authored and statically checked only. The exact C1 source component and its
current documentation composition are accepted locally, with separate local C3
source acceptance; native configuration composition and runtime qualification
remain pending. C4 pure source evidence is recorded above. See the
[resource contract](docs/contracts/behavior/agent-resource-management.md#compilerconfiguration-source-evidence).

The [authoring options API](docs/development/agent-authoring-options.md) supplies
current-authorized resource and budget choices from explicit immutable startup
configuration. It shares profile validation with the compiler and exposes no
credentials or internal routing. Content hashes identify the supplied choices;
they do not establish signed, active or runtime-qualified configuration.
Existing package boundaries remain: `src/ai_support`, `deployment`, `frontend`, and independent
design-validation tooling.

The [release manifest verifier](docs/development/release-manifest-verification.md)
authenticates exact supplied bytes using independently trusted keys and a pinned
local Cosign executable. Artifact evidence, desired-state import and deployment
activation remain separate obligations.
The composed [inventory verifier](docs/development/release-inventory.md) binds
catalog/schema bytes and declared dependencies. The
[local payload verifier](docs/development/release-artifacts.md) additionally
hashes blobs and retained OCI descriptor contents, including chart archive
identity. It does not unpack artifacts or qualify their evidence or execution.
The [chart inspector](docs/development/release-archives.md) composes that chain,
rehashes exact chart bytes and inspects bounded gzip, TAR and YAML contents.
It records metadata and file presence without extracting or executing charts;
dependency closure, rendering and runtime qualification remain separate.
The [evidence byte binder](docs/development/release-evidence.md) checks declared
subjects, required report kinds and exact files, keeping issuer authenticity and
qualification conclusions separate.
The [compatibility binder](docs/development/release-compatibility.md) checks
catalog records, required gates and exact result references through the same
authenticated release chain. It authenticates the exact selected historical
manifests through the same independent trust-policy snapshot and checks their
data-version intervals. Declared results do not establish compatibility,
deployed-predecessor identity, migration or rollback qualification.

The independent [private configuration verifier](docs/development/configuration-provenance.md)
authenticates exact revision and payload bytes against scoped trust and expected
repository, environment and deployment identities. It returns private immutable
observations. Its assembly function independently verifies both original trust
chains, binds the schema and inserts the two verified digests into a complete
profile. It establishes neither signed pairing nor current Git authority,
deployment admission or activation.

The [private source compiler](docs/development/configuration-source.md) converts
the bounded `application.yaml` and `release.yaml` format into canonical payload
bytes for that verifier. It rejects ambiguous YAML and unsupported fragments,
preserves private input boundaries and reuses existing profile semantics.
Local tests compose its output with actual independent signatures; complete-tree
selection, complete reference closure and desired import remain pending.
The [declaration reference checker](docs/development/configuration-references.md)
authenticates registry bytes through that same signature path, then checks exact
model-wire and model-service references, plus MCP integration, server,
authentication-profile, tool and artifact references. Every configured model must
name an existing service; shared services are valid. This joins declarations
without qualifying a service's purpose, endpoint or credentials.
Optional artifact mirrors resolve exact signed artifact IDs and
explicit pull-credential declarations, returning immutable metadata digests.
The checker reuses the compiler's tool identity checks and reports REST/SMTP
profiles as unchecked. RegistryBundle v3 additionally resolves workload-identity
adapter and independent service-route declarations, exact configuration/schema
bytes and release-publisher qualification statements. Unknown, disabled, revoked,
cross-purpose and unresolved declarations reject, including unused bindings.
The required workload-identity artifact input is explicitly empty when unused.
Empty inventory proves exclusion; signed statements do not establish current
runtime qualification. It retrieves no artifact or secret; full configuration
closure, provider grants, containment and current authority remain separate.
The [private Git review reader](docs/development/configuration-review.md) obtains
bounded GitLab/GitHub policy observations through explicit TLS trust and composes
source-bound intent. Local TLS and installed-package checks pass. Observations do
not approve a review or authorize import; actual provider qualification remains
pending.

The [merged-review observer](docs/development/configuration-review-evidence.md)
checks exact GitHub merge ancestry, eligible approvals and immutable source bytes
over two bounded observations. Local HTTPS and installed-wheel checks pass.
Its observations feed separately protected
[deployment retention](docs/development/configuration-evidence-retention.md) and
[project retention](docs/development/project-configuration-evidence.md).
The observer itself grants no durable review or import authority; live-provider
qualification and desired-state import remain separate obligations.

The [registered lifecycle identity component](docs/development/deployment-identity.md)
adds operator-owned certificate registrations, immutable command receipts and
current registration checks over verified private TLS connections. Local
TLS/PostgreSQL tests pass. It is an authentication prerequisite; deployment
activation, Kubernetes Job/Lease ownership and database fencing remain pending.

The [model draft workflow](docs/development/model-connection-drafts.md) supports
tenant and project metadata in the WebUI and API with immutable revisions,
current permissions and atomic CAS/retries. Revision requires both model and
credential management authority. Expected revisions reject floating-point values
before writes or receipt replay in either scope.
Saving creates no credentials, grants, provider requests or active configuration.
Project authors can now [disable a never-active model connection](docs/development/model-connection-disablement.md)
with an exact saved revision/digest. This fences new revisions, credentials and
configuration admission while retaining earlier credential custody and status.

The [model credential staging API](docs/development/model-credential-staging.md)
stores one immutable key under protected startup approval and exposes owner-scoped
metadata recovery. Current authority and original operation fences prevent secret
replay. Local PostgreSQL/API and TLS tests pass; staged material does not qualify
a provider, promote credentials or activate a connection. Retained custody has no
automatic cleanup in this increment.

The [credential UI](docs/development/model-credential-ui.md) stages a key from a
visible model draft and provides explicit submission status and reconciliation.
Its masked field clears before dispatch, and session recovery retains metadata
only. The frontend tests and production build pass; the actual API/browser trial
remains separate.
The [historical login fixture](docs/development/login-historical-qualification.md)
is separately qualified against the current storage SDK dependencies while
preserving its original producers, inventory and earlier acceptance evidence.
The current [OIDC validation tooling](docs/development/oidc-login.md) also verifies
the exact Markdown package with a qualified official Node runtime; this tooling
check remains separate from a new complete login run.

The [project model configuration API](docs/development/project-model-configurations.md)
stores inert candidates against explicit startup approvals and same-project
connection revisions. It pins admitted source meaning, enforces exact integer
limits and rechecks binding-change authority on receipt replay. Capabilities
remain Not checked. The shared [model configuration editor](docs/development/project-model-configuration-ui.md)
lists, inspects, creates and revises these candidates in AEP. It keeps
limits explicit, preserves revision CAS and exact retries, and reads the current
head after a save. Saved configurations can be validated locally with exact
saved-revision receipts and read-only operation refresh. This leaves capabilities
Not checked and grants no runtime access. Saves, validation and disablement share
an uncertainty barrier across navigation. [Reviewed draft disablement](docs/development/model-configuration-disablement.md)
atomically fences a never-active candidate while preserving its history and
credentials. Provider qualification, grants and active-runtime disablement remain pending.

[Federation drafts](docs/development/federation-drafts.md) reserve an inert callback
and revise metadata using an explicitly supplied platform-approved profile catalog.
Draft edits preserve active login configuration and create no credentials or grants.
The separate credential route stages one immutable client secret and reconciles
uncertain outcomes using metadata, current authority and operation-bound integrity
checks. Tenant Settings edits existing candidates and clears secret input before
sending. If the response is lost, the original operation key recovers exact safe
metadata without resending the secret; unknown results keep submission blocked.
The [candidate test API](docs/development/federation-testing.md) now binds a
one-shot sign-in test to the current candidate, staged credential and original
administrator session. Local TLS/API/PostgreSQL checks verify exact retries and
no session, grant or active-head changes. [Settings test controls](docs/development/federation-testing-ui.md)
use the current sign-in provider for sensitive reauthentication, explicitly start
and continue a test, and preserve exact retries without extending its deadline.
The current candidate's passing status comes from a fresh authorized read.
The [activation API](docs/development/federation-activation.md) consumes a current
passing test and atomically publishes the candidate while revoking sessions
through that provider, including the caller when applicable. Controlled local
HTTPS/PostgreSQL cases pass. Settings now reviews and activates the exact saved
candidate, retains uncertain commands and clears protected views when current
access is lost. Confirmed self-activation offers explicit ordinary sign-in;
it never resumes the old command after login. Focused UI and actual response
composition tests and two controlled frozen browser scenarios pass. Real-provider,
deployment and complete OIDC qualification remain pending.

The [custom role API](docs/development/custom-access-roles.md) creates and edits
bounded tenant-owned roles, enforces revision checks and applies current
permissions to both group-assignment paths. Empty roles grant no access;
permission removal fences affected principals and projects atomically. Assigned
roles must be unassigned before deletion or a scope change. Existing Settings
selectors accept custom roles. Tenant roles Settings now provides reviewed
creation, edits and deletion, with generated permission choices, exact response
validation and a shared pause while an earlier tenant access change is unknown.

The [tenant membership API](docs/development/tenant-group-membership.md) discovers
tenant-owned groups and eligible named people, then lists and changes membership
with current tenant authority and atomic retries. Bounded literal search needs no
project permission and rejects invalid NUL input before database access. It preserves usable tenant and indirectly granted project
administrators, fences affected access and never unsuspends a user. Tenant
bootstrap, group creation and the broader IAM workflow remain pending.
[Tenant member Settings](docs/development/tenant-membership-ui.md) now selects
named tenant groups and people, reviews add/remove commands and refreshes tenant
authority without relying on a selected project. Original uncertain commands keep
all new changes blocked; receipts do not substitute for current membership.

The deployment ownership planning component now rejects cross-scope resources,
conflicting ownership and duplicate identities while producing immutable plans.
It performs no cluster actions; complete release planning and deployment remain
later work.

The pure [workload selector](docs/development/deployment-selection.md) derives
enabled workloads and deployment units from explicit configuration and catalogs,
including diagnostic targets independently of observability mode. It validates
operator, namespace and optional-component dependencies without target access.

`make sync` installs all three locked Python environments and both frontend npm
lockfiles. `make check-offline` checks portable components, both installed Python
artifacts, frontend and design tooling. It excludes local-network/Docker trials;
`make check` retains those integration checks and needs qualified local fixture
images. Dependency setup and artifact build isolation may use package indexes.
After reviewing dependency updates, reconcile the affected fingerprints in
`tools/prompt-cache-validation/check.py` and run
`tests/unit/test_prompt_cache_driver_inputs.py`. Updated inputs require fresh
validation; previous runtime qualification does not cover the changed bytes.
Run `make prepare-domain-fixture` explicitly to build the pinned local Linux/arm64
PgBouncer/S3 fixture. Ordinary tests verify its protected source/image binding and
do not build or pull it implicitly. See the
[domain storage guide](docs/development/domain-storage.md).

Continue in an owned isolated worktree using the
[development handoff](docs/development/current-status.md). Ordinary implementation
has no inherited three-attempt cap on validation runs; preserve failed evidence
and apply the current issue-specific troubleshooting budget. See the
[development retry policy](docs/development/current-status.md#development-retry-policy).
Selected unfinished
designs are retained in [archive](archive/README.md); they are not application
code or evidence of completed functionality.

The first local foundation implements signed OIDC login, current authorization,
tenant/project isolation and an atomic project provisioning request. An authorized
user can submit a request and view its durable pending receipt in the scoped web
interface. Matching retries return the same receipt. Model connections remain
inactive drafts; this slice does not provision projects or run agents.

Local checks exercise actual HTTP and PostgreSQL behavior, including independent
database observations, rejected-request effects and row-level security. They also
cover scoped pagination, contract-identity rejection, explicit client reload and
response cancellation. See the [foundation guide](docs/development/foundation.md)
for supported routes, dependency setup, test boundaries and limitations.

The [integration identity API](docs/development/integration-identities.md) creates
and reads project-owned intent records. Creation requires both integration and
credential management authority; every record starts unverified. Local
HTTPS/PostgreSQL checks cover persistence, restart, retries and isolation.
The [connection reservation API](docs/development/credential-connections.md)
creates and reads immutable, project/environment-owned proposals, capturing an
exact identity intent when authentication is requested. Local native checks pass;
records remain reserved with configuration review required. Provider ownership,
credentials, enrollment and activation remain separate operations.
The [identity intent panel](docs/development/integration-identities-ui.md) and
[reservation panel](docs/development/connection-reservations-ui.md) now expose
these APIs in the explicitly selected AEP project. The combined mounted candidate
passes 249 frontend tests, type checks, lint and build. A frozen local browser
journey also passes identity creation, reservation, reads and reload, with
independent SQL and all 18 cleanup checks. Provider verification and activation
remain separate.
A reviewed local disconnect now closes never-enrolled reservations with an immutable
operation receipt and authorization-generation fence. Current reads show the
closed projection, new native-profile attachments are refused, and the UI shares
one uncertainty barrier with reservation creation. Earlier metadata remains
unchanged; credential enrollment, provider revocation and active-consumer shutdown
are separate work.

Domain storage has distinct non-login owners, migration logins and runtime
credentials; bounded transaction pools; separate ledgers; and generated S3
namespace policies. The API accepts only its application credential. The
[domain storage guide](docs/development/domain-storage.md) defines the local
conformance command and its shared-cluster recovery limits. Implementation still
requires its documented acceptance checks; this text is not a test result.
Replay checks compare complete growing ledgers in every domain.

The local TEN-01 checks cover two tenants with two projects each, non-owner
forced RLS, transaction-pool reuse and retries, scoped API routes and separation
of tenant governance from project content permissions. The
[tenancy isolation guide](docs/development/tenancy-isolation.md) lists the current
routes, conformance command and evidence limits. Wider tenancy and execution
isolation remain pending.
Positive SQL write controls preserve lifecycle guards. Agent expiry-wait fixtures
keep idle deadlines within their shortened absolute leases before admission;
the [agent draft guide](docs/development/agent-drafts.md) describes the unchanged
lock-wait, expiry and effect-preservation criteria.

Local OIDC-02 adds immutable approved provider profiles, exact discovery and
endpoint checks, public HTTPS destination pinning and a bounded signing-key
cache. The [OIDC profile guide](docs/development/oidc-profile.md) describes the
supported generic OIDC capability set, refusal behavior, key rotation, resource
limits and complete local conformance command. Entra, outbound certificate
assertions, provider activation and live external-provider qualification remain
outside this implemented scope.

The OIDC-01 integration now connects sanitized tenant connection selection,
protected Secret resolution and sensitive reauthentication through the existing
API and session owners. The [login guide](docs/development/oidc-login.md) describes
the runtime settings, session migration and local validation boundaries. Its
separately frozen local integration/runtime lane passes all 82 stages. That source
predates credential staging and its UI; local checks do not establish
external-provider or production readiness.

The specialist contract foundation includes a packaged template catalog,
strict backend binding evaluation and generated frontend validators. Its fresh
frozen 1,209-file candidate passes all 453 original result identities over 286
vectors, including actual Cosign, generators and installed consumers. Later Case
authority and saved-capability UI changes have separate coverage. See the
[specialist contract guide](docs/development/specialist-contracts.md).
Agent execution and provider qualification remain open.

Local TEN-02 project access administration adds project-owned groups, membership
and role assignments, atomic creator bootstrap, bounded member-candidate search
and protection against removing the last usable administrator. The
[project access guide](docs/development/project-access.md) documents the supported
routes, current-authority retries, suspension boundaries and complete local
conformance command. Mutation URLs and receipt Locations use matching component
encoding for Unicode and reserved identifiers. This scope preserves task-permission
behavior and does not establish project lifecycle activation, distributed revocation or wider TEN/W-01
qualification.

Existing project and tenant group memberships include current display names,
including members whose account or identity provider is disabled. Candidate
responses preserve names up to the same 512-character limit as login, while
search bounds and membership revision semantics remain unchanged.

Tenant administrators can also create and rename tenant-owned groups through
the [tenant group API](docs/development/tenant-group-commands.md). The existing
transaction owner records one catalog event per new command without changing
membership or content rights. Migration 16 preserves membership journal checks
and tenant isolation while adding catalog events. Local HTTPS/PostgreSQL checks
cover these operations; tenant group deletion remains open.
The [tenant role API](docs/development/tenant-role-assignments.md) discovers
built-in roles and grants or revokes them on tenant-owned groups at explicit
tenant or project scope. Current authority, last-administrator protection and
atomic journals share the tenant transaction owner. Local API and migration
checks pass; distributed qualification remains pending.
The existing [Tenant members panel](docs/development/tenant-membership-ui.md)
adds create and rename beside member controls, sharing one uncertain-command
barrier and requiring a fresh authorized catalog after a confirmed command.
It also grants and revokes built-in roles at explicit tenant or project scope.
Project targets come from the existing authorized named catalog without changing
the selected content project. All six actions share the uncertain-command barrier.
Focused component checks and the frozen production build pass. The combined local
browser/API/PostgreSQL trial also passes group creation and rename, tenant and
project role grants/revocations, and membership add/remove/re-add. Independent
database observations verify the exact access changes and journals; owned-resource
cleanup is confirmed. The fixture uses one project and a broad administrator, so
minimum permissions, second-project isolation and deployment remain unqualified.
A separately frozen candidate passes the actual local browser/API/PostgreSQL
membership add/remove/re-add workflow. That candidate predates group editing and
later contract changes; its evidence remains separate from the newer combined trial.

Project access and shared member paging keep keyboard focus at the newly loaded
page heading, preserve focus after failed reads or movement elsewhere, and wrap
long access identifiers and permission names on narrow screens.

The [Groups and Roles panel](docs/development/project-access-ui.md) lets project
administrators discover named project-owned groups, built-in and tenant custom roles, create or
rename groups, grant or revoke roles, and add or remove named members. Bounded
member lists and literal candidate searches use the same command owner and
current-access checks. It preserves unconfirmed commands across navigation;
after a confirmed change, select a freshly discovered group to read its current
members. Component and contract checks pass. A separately frozen build also
passes the actual local browser/API/PostgreSQL group, role and membership
workflow; complete IAM and deployment qualification remain pending.
Role discovery and grant/revoke review show exact identifiers, role type, scope
and displayed definition revision. Duplicate names remain distinguishable;
assignment ID/revision are separate, and role definitions are not revision-pinned.

The broader W-01 milestone and subsequent phases in the
[implementation plan](docs/implementation-plan.md) remain incomplete. Kubernetes
deployment, live external identity-provider activation, durable agent execution,
high availability and production qualification have not been demonstrated.

## Project structure

- `src/ai_support/`: the modular Python application distribution.
- `frontend/`: the React, TypeScript and Vite application with its own npm lock.
- `deployment/`: independently installable Python deployment tooling.
- `tools/foundation-validation/`: local foundation conformance harness.
- `tools/design-validation/`: executable design-contract validation.
- `docs/`: canonical requirements, architecture and behavior contracts.

Python projects use separate uv locks and environments. There is no uv workspace.
The application distribution excludes frontend and deployment sources. The target
site connector and runtime/deployment artifacts are introduced in their planned
implementation phases.

## Local development

Use Python 3.12 or 3.13, uv, Node.js 26 and npm 11.20.0.

```bash
make sync
make check-offline
```

`make check-offline` checks both Python distributions and their installed
artifacts, the frontend and design contracts without Docker/local-network
integration. It does not deploy resources.

`make check` also includes local integration tests and requires separately
prepared Docker fixtures. The domain-storage fixture still needs a reproducible
image build before this lane can run on a clean host. See the
[development handoff](docs/development/current-status.md) for the remaining
acceptance and runtime qualification boundaries.

Dependency locks are generated by their package managers and must be checked in;
never hand-edit them.

Keep deployment-specific configuration in its private configuration repository.
Credentials and private endpoints must not be added to this repository or to
frontend build variables. See the
[information boundaries](docs/contracts/behavior/information-boundaries.md).

## Admission predicates

The [admission guide](docs/development/admission-predicates.md) documents the
callable objective-steering, Responses-policy and configuration CAS predicates,
strict denial and replay behavior, supported local checks and all 25 W-01-C3
requirement/feature mappings. The functions consume trusted observations and
return pure decisions. Signature authenticity, transaction/locking integration,
provider and Temporal execution, and live activation remain separate obligations.

## Public-web admission

The [public-web admission guide](docs/development/public-web-admission.md)
documents the keyword-only `ai_support.public_web_admission.admit` contract,
strict denial versus missing optional coverage, passive direct tools and active
Research, local checks and all 24 W-01-C4 requirement/feature mappings. The pure
predicate compares caller-authenticated observations and always returns
`qualified_for_runtime=False`. Provider execution, authentication, credential
custody, grants, budgets and durable Research job limits remain separate work.

## Task permission reviews

The [task permissions guide](docs/development/task-permissions.md) documents
immutable review validation, full and approval-only disclosure, independent
authorization purposes and authenticated approval command admission. Decisions
return durable received receipts with current-authority retry and polling;
workflow application, upstream grants and target execution remain separate.
The guide includes the complete local conformance command and all 24 W-01-C7
requirement/feature mappings with their remaining obligations.

## Information boundary checks

The [boundary checker guide](docs/development/information-boundary-checker.md)
documents the local `ai_support.boundaries.check(request)` API and JSON CLI,
supported files, archives and Git history, bounded redacted findings, exact
mirror/environment comparisons and retained validation reports. It includes the
full local conformance command and P-01–P-06/W-01-C8 coverage. Passing synthetic
checks does not replace human classification and rights review or qualify runtime
custody, deployment, final artifacts or public release.

## Specialist contract foundation

The [specialist contract guide](docs/development/specialist-contracts.md) describes
backend/client validation, immutable binding choices, generation and the complete
local specialist acceptance lane. These checks grant no runtime authority.

## Prompt-cache contract foundation

The [prompt-cache contract guide](docs/development/prompt-cache-contracts.md)
documents the ten generated server/client contract roots, strict shape validation,
the pure exact-profile option predicate and reproducible generation/check commands.
Local conformance covers synthetic observations and source consistency; it does
not authenticate authority, qualify a provider or dispatch model requests.
Policy, durable execution, browser behavior and measured provider qualification
remain with W-02, W-04, W-06 and W-08, including full PC-01–PC-12,
Q-PROMPT-CACHE and I-21 evidence.

## License

[Apache License 2.0](LICENSE).

The [Markdown source/ACL/capture codecs](docs/contracts/behavior/knowledge-retrieval-and-memory.md#inert-markdown-source-acl-and-capture-records)
now validate inert declarations and exact original bytes. The composed Knowledge
and Resource checks pass 1,069 tests; all four Resource consumers enforce the one
current schema digest. Current source custody, authorization, enrollment and
serving remain separate unfinished work.

The next preparation contract covers [inert gateway process records](docs/development/model-gateway.md#inert-process-profile-and-declared-closure);
process qualification remains separate. Case registration records separate
retained-record parsing from protected original-input checks.
