# Private native connection review correspondence

The original configuration database owner compares one current native-profile
revision and one inert connection reservation with the currently imported signed
configuration and protected project review. The observation identifies matching
content at a bounded transaction point and leaves persistent state unchanged.

## Inputs and current authority

`observe_current_native_profile_review` takes the current domain/request, tenant,
application project, explicit integration-profile and connection IDs, and complete
canonical `NativeIntegrationProfileCreate` and `ConnectionEnrollment` bytes.
Deployment, environment, database binding and schema come from original custody.
Both `project.integrations.manage` and `project.credentials.manage` are required,
including for anonymous reservations.

The original transaction requires Read Committed isolation. It locks the desired
head for update, the selected native head for share, then the reservation for
share. Native revision/configuration originals are bounded in SQL before client
decoding. Separate statements after both share locks check native disablement and
connection disconnection with fresh snapshots. Current authority and original
custody are checked after reads and waits, before commit, and again through an
activity-free admission capture before returning the result. Existing original
ownership, recovery, lineage, mutation-seal and cancellation rules still apply.

## Exact content and declaration joins

The current immutable native revision must equal the selected signed
`native_resource_reviews` declaration and the caller's whole canonical Create
request. Caller profile ID, reservation profile ID, current revision identity and
signed resource ID must agree within the exact tenant, project and environment.
The signed Create may have a null connection ID before enrollment; a nonnull ID
must equal the selected reservation. A changed or disabled current head refuses
the observation even when an older signed review remains valid history.

The immutable reservation must match its canonical request and digest and remain
generation 1, authorization generation 1, project-owned and reserved. Approval,
credential, verification and workload fields remain empty. Current desired and
protected project-review bytes, review ID, digest, repository, commit and release
pins must agree. Deployment import and project review retain independent scopes
and policies. Retained ancestry follows the project review's own prior desired
commit, including a genuinely absent prior; Git successor ancestry is a separate
input.

Supported native targets are Git, provider API, OCI registry and Helm repository.
Match target, authentication mode, authentication-profile ID and endpoint
destination to the signed registry declarations and allowed service binding.
SSH requires Git, SSH-key authentication with a private-key credential, SSH
transport and declared host fingerprints. Anonymous declarations require HTTPS.
There is no native adapter-definition collection in this registry contract;
provider capabilities and effective resource permissions remain unqualified.

## Captured identity integrity

Native Create carries no signed integration-identity binding. This observation
checks the integrity of identity metadata captured by the reservation; it does
not attribute identity approval to the native review.

Anonymous reservations have no identity request, captured identity pins or stored
identity. Authenticated reservations join the exact identity ID, generation and
intent digest to their same-project, same-environment immutable unverified
identity. The existing identity owner validates canonical intent and recomputes
its digest. These checks establish neither provider ownership nor permissions.

## Result and verification boundary

The frozen result contains bounded identifiers, generations, content digests,
selected native revision, target/authentication/destination IDs, reviewed
connection ID and the captured identity tuple. Its representation is redacted,
serialization is refused and each `document` access returns a fresh copy.
`qualified_for_runtime` is always false. Raw configuration, identity intent,
endpoints, secret references and credentials are absent from the result.

Desired state, profile state or disconnection may advance after locks release.
The result records this observation; a later enrollment writer must repeat its
own current checks inside its committing transaction.

Matched local source and ordinary-installed validation passes 912 unique cases
per mode: 862 unit, three authenticated backend and 47 original installation/import
cases across 18 paired cohorts. Exact ordered cases and setup/call/teardown phases,
frozen product/test inputs, observed package origins, product package bytes and
dependency versions agree. Third-party dependency file bytes are not hashed.
Independent audits confirm absence of the exact owned resources and, for original
scenarios, temporary secret files. These are local results, not hosted-provider
or deployment qualification.

Native-profile original scenarios use Git over HTTPS, real profile/reservation
producers, the actual native-review compiler, signed successors and independent
project retention/import paths. Other native target kinds and SSH are covered by
pure comparisons only. Controlled signer/provider fixtures establish only the
declared local correspondence. Controlled arrival barriers and explicit
authorization/storage faults remain fixture setup. Scheduled ordering establishes
neither uncontrolled timing nor deadline performance. Shortened session expiry
is elapsed fixture-shortened time, not a naturally elapsed full-session or
24-hour lifetime. Captured identity integrity establishes no signed native
identity approval or provider permission.

Q1's source import-ordering failure and passing cleanup remain retained. The
instrumented D1 diagnostic passed but contributes no qualification credit. A
fixture-only repair moves genuine native compilation into the initial-import
owner while preserving later staging and product deadlines. Only two test files
changed; product bytes did not change. The cause of the original sequential exit
remains unknown. Q2 subsequently failed both source native disconnect-ordering
calls at the test adapter's inherited-header access; its passing cleanup is
retained separately. A second test-only repair replaces that adapter's attribute
copy with explicit client, base, session and bound-header delegation. Only the
connection_protocol function in one integration test file changes from Q2 to Q3;
product bytes do not change. Q3 later failed its source native-wait resource
audit after the four runtime cases passed: one recorded numeric port remained
unresolved. Its historical cause is unknown. Two pin-cohort audits completed
after a daemon restart and establish delayed absence only; the installed pin
runtime's native exit observation was lost. D2 records separate same-socket
audit diagnostics and grants neither qualification nor historical-cause credit.
Q4 subsequently failed both source import-ordering scenarios and the installed
successor/import-first scenarios. The source failures reached fixed owner expiry;
the installed successor witness failure remains unexplained. D3 through D7 are
separate diagnostics and contribute no qualification credit. The first concurrent
custody prototype failed the real exclusive lock; the revised fixture serializes
both genuine custody admissions before starting either unchanged configuration
owner. It preserves fixed deadlines, every product entry, outcome assertions and
strict cleanup after both owners exit. Ten unit regressions cover overlap,
failures, cancellation and cleanup. Q5 rebuilds ordinary artifacts and installs
them into the existing test environment, then runs the complete source/installed
case union plus those ten regressions. No prior trial or diagnostic supplies Q5
qualification credit. These fixture repairs are not product fixes and do not
establish the cause of the historical witness failure.

During Q5, an orchestration-daemon restart interrupted observation of the original parent command. The original source pin-cohort report completed after that restart and retained passing setup, call and teardown phases, pytest exit zero and clean integrity guards. Its outer process exit and the original parent-command exit remain unavailable. The first original cleanup audit ran after recovery and passed; it establishes absence when observed, not immediate cleanup or proof that the restart had no cleanup effect. The lead reconciled process quiescence and the completed prefix before continuing only unused labels in their original order. No completed runtime or audit was replayed, and no assertion, deadline, test selection or product input changed. The lead issued no recovery signals or cleanup mutations. A read-only continuation preflight first rejected backend secret-absence metadata; it was corrected to the unchanged cohort contract before any workload launch, with the failed helper retained. All 36 runtime reports and 30 original audits subsequently satisfied the frozen aggregate checks for 912 cases per mode. The resumed command and aggregate verifiers exited successfully. Separate audit-observation verification covered 466 recorded port observations and supplies no additional qualification or historical-cause credit. These results do not establish uninterrupted orchestration, every original outer exit, a product fix, or whole-slice acceptance.

This private owner adds no public API/UI, enrollment, credential access, provider
operation, activation, migration or persistence. Repository/resource joins,
provider qualification, core-role qualification and the later credential workflow
remain unfinished. ADM-26, TEN-09 and whole-slice acceptance stay open.
