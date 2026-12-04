# SLICE-013 private producer/consumer design — revision 0003

This is a frozen private proposal, not canonical publication, implementation,
locked-plan admission, runtime authority or qualification. The coordinator owns
selection and normal publication. No source/vendor versions change here.

## Scope and source-ranked decisions

D13-001 through D13-004 in retained independent-interface-design-0003 are resolved
below. Current Outer bytes match every cited source pin. The later 0004 scheduling
proposal is recorded as an unadmitted hint: an early full C-33 producer may run
independently, but this packet owns only A/B/C and their integration seam.

A is the pure registry/compiler producer. B is the existing application-database
transactional binding authority, not a new service or external grant authority.
C consumes authenticated release/catalog and runtime evidence producers. D later
composes these through one source-owned entrypoint and integration owner. Actual
release verification stays with SLICE-008. Qualified C-33 and actual WI-05 are
mandatory downstream; a generic disabled provider does not waive them.

The 24 existing requirement/feature mappings, W-01-C13, WI-01 and WI-05 are retained
verbatim in traceability.json. WI-08 provider positives remain conditional on an
enabled selected Nebius profile; exact disabled refusal/exclusion is required
otherwise and is never reported as a passed provider trial.

## D13-001: exact private catalog and compiler

Select the EXISTING first-party `wheel:aep-python` artifact. The exact wheel member
is `ai_support/data/workload-identity-adapters.v1.json`; its private payload schema
is `ai_support/data/schemas/workload-identity-adapters.v1.schema.json`. Both fit
existing package-data inclusion patterns. No seventh public registry family,
RegistryBundle field, public artifact ID or canonical schema field is added.
Normal release packaging must actually include these original bytes before use.
This decision selects a member location, not a nonexistent artifact digest.

The catalog is inert JSON. Its closed AdapterCatalogPayload/AdapterEntry records
are in interfaces.json. QualifiedProfileReference and all WorkloadIdentityBinding,
ServiceBinding and CredentialConnection fields remain the exact canonical forms.
Each entry names a fixed implementation registration ID, a root schema member and its complete pinned local reference closure, exact
implementation member digests, dependency lock member/digest, exact external
artifact pins, destination kinds, purposes and required scenario IDs. Source-owned
registration code maps the ID to one reviewed implementation; no import path,
callable, shell, package installation, URL discovery or arbitrary SDK argument is
selected by private configuration. Disabled/unimplemented registration cannot
acquire a dispatcher merely because a catalog record exists.

Avoid hash cycles. Catalog entries do not contain the containing wheel digest or
their catalog's own digest. A profile reference digest hashes its canonical entry
preimage with `adapter_profile.digest` omitted, not a self-reference. Other original
member digests are computed first; then catalog bytes, wheel bytes, release/evidence
and final original ReleaseManifest are built by their normal owners. The manifest
pins the parent wheel; exact member SHA, source-member SHA and dependency pins are
checked after verification. An entry cannot list its catalog or itself among its
implementation/dependency members. The complete dependency lock, not a package
name/range, is authoritative. Artifact/member aliases, duplicate ZIP names,
traversal, symlinks, nonregular members, conflicting pins or drift reject.

C calls the shared actual `aep_deployment.artifacts.verify_release` through its
admitted exact008 ReleaseInputs/runtime contract. Full release/evidence/compatibility
closure remains required; C does not manufacture a minimal complete release, trust
a caller VerifiedReleaseView, or invoke the existing raw RSA-PSS role helper as a
substitute. The identical retained immutable original store/wheel snapshot supplies
verification and member consumption; native children/pipes must quiesce before the
owner releases custody. The archive consumer does bounded exact-member inspection
only; it grants no signature or runtime credit. Normal008 owner must expose/admit
the needed retained-byte export if not yet implemented. C cannot write008 artifacts.

A.parse_catalog and A.compile_bindings are pure. They use existing strict JSON,
canonical hashing and canonical schema validation; resolve exact member/schema,
profile/revision/digest, source registration and whole selected dependency closure;
consume explicit CatalogMemberData containing actual original schema bytes;
reject mixed SecretRef/workload selectors and every scope/destination/purpose
mismatch. Remote Kubernetes source site mapping resolves its own declared site,
not the central cluster. Duplicate source issuer/subject assignments across distinct
privilege purposes/environment/project/consumer boundaries reject in compilation
and are rechecked against the current global authority inventory by B. The enclosing expected scope is OwnerScope (tenant, owner_scope, project and
environment), without a binding ID. Every closure independently adds its actual
workload binding ID to form AuthorityKey. Validate the entire selected inventory;
never narrow plural compilation to a caller-selected binding. A result is
immutable data, never verification, current authorization or an executable permit.

Compiler-only tests may use explicit independent immutable observations to test
structural behavior. Real composition must obtain them from C and B, then recheck
current validity at start. Static equality cannot satisfy a signature, producer
provenance, token exchange or containment predicate.

## Same-snapshot member export and activation equality

C.load_catalog returns one original VerifiedAdapterCatalog with readonly `identity`,
`definition`, `member_data` and `release_trust_versions`. Its CatalogMemberData
contains actual immutable original schema bytes, paths and digests from the same
retained wheel snapshot used for full release verification. The exact member set is
the union of every entry's SchemaBundlePin root and dependencies. Validate all
members before returning; never reopen a mutable store or select adjacent files.
All member digests and the enclosing CatalogIdentity must equal the verified
original release/wheel/catalog. No caller-supplied member export becomes authority.

A.compile_bindings explicitly receives this member data as data. It compares the
full CatalogIdentity, exact member path set and hashes, strict JSON parsing, root
schema digest against the binding's configuration_schema_digest, and complete
reference closure before validating actual original adapter configuration bytes.
Use a closed offline schema registry with only the declared original members and
local fragments. No network retrieval, ambient filesystem schema, unknown URI,
missing reference or basename fallback is allowed. The root/dependency schemas
must preserve the selected canonical adapter definition semantics; a different
private schema cannot broaden canonical inputs. The current canonical schema
remains unchanged and its exact source bytes are bound through the source catalog.

Production D obtains the explicit A input only from C's original object. Pure tests
may supply independently authored data without claiming authenticity. B.activate
must not accept possession of just any valid catalog object: under the authority
and trust guards, compare closure.catalog_identity to that exact object's identity;
resolve the unique adapter_profile and compare the complete entry, schema bundle,
configuration bytes/digest, implementation/dependency pins and original canonical
workload/service records. Recompute the complete closure preimage/digest using the
same pure validation code and C's original member export, and compare current
scope/configuration/qualification versions. Any difference refuses. B uses no
caller-supplied validator or alternative entry/bytes lookup. This closes the
valid-catalog-for-another-release and substituted-schema activation routes.

## D13-002: evidence and current validity

Qualification bytes are append-only original records. A source-fixed authenticated
ingestion endpoint/channel obtains producer identity independently of the payload;
it binds an existing acceptance ID, exact scope, configuration, service/workload
bindings, implementation/dependency and runtime tuple plus independent observation
and cleanup digests. Runtime qualification requires actual authenticated positive
evidence with retained original observations; synthetic evidence is limited to its
explicit synthetic lane and can never enter the active runtime validity index.

Separate immutable QualificationObservation from mutable monotonic
QualificationValidity. B writes both in application_db through its narrow APIs and
current RLS scope and current trust guard. Same evidence ID/digest/source is idempotent; changed bytes or
producer identity under the ID conflict. A passed payload cannot select its own
producer trust, expiry, subject scope or revocation revision. The server derives
verified_at and finite expires_at from the independently admitted producer profile,
validity policy and actual qualified subject. Unknown producer, missing independent
observations/cleanup or unauthenticated transport is setup failure before activation.
Do not add a synthetic authenticated=True or caller callback path for tests.

The concrete runtime evidence producer, its authenticated transport/trust profile
and retention owner are NOT implemented by this proposal. C can implement strict
consumption and refusal independently, but a full positive cannot pass without that
producer. This is a consuming prerequisite, not grounds to stop A/B interface work.

B owns the durable current closure: configuration, identity/authorization, denial,
recovery, binding, qualification AND current release/producer trust versions. This supplements existing authority
at its current application boundary, and does not replace task/approval/budget,
resource-permit, upstream IAM or result-audience checks. The trusted facade derives
scope and executor identity from actual authentication and current owners. A model,
browser payload or serialized record cannot manufacture AuthorityContext.

### Current trust is not historical verification

TrustKey identifies a source-registered independently managed release-signing or
qualification-producer policy. CurrentTrustState retains exact policy bytes/digest,
monotonic revision and active/revoked/reconciliation_required state. C.load_catalog explicitly receives the original `trust_context: TrustReadContext`
argument, independently of `release_runtime: AdmittedReleaseRuntime008`. The latter
remains the existing008 tool/process/custody type; this proposal does not silently
extend it or assume it contains B's trust identity. `release_inputs` retains the
existing008 source/data contract. Before native verification, C requires its selected
release-signing TrustKey to be present in that original context, hashes the exact
original policy bytes to the TrustVersion.policy_sha256, parses those exact bytes
as canonical ReleaseTrustPolicy, and obtains only the independently provisioned
public TrustedMaterial from that same context/key. Check every supplied public PEM
against its actual DER-SPKI fingerprint and exact policy key set. Private key
material, adjacent keys, conflicting/extra material and policy drift reject.

C passes precisely that decoded policy and actual public material to the actual008
verify_release invocation. If release_inputs or the existing runtime type also
carries policy/material, exact decoded policy, every public-key byte and SPKI mapping
must match; conflicting inputs reject before invocation, with no precedence fallback
or silent replacement. C derives returned release_trust_versions from this actual
invocation join, never from a second unrelated current policy lookup. The original
release verifier's returned signer/SPKI must match this policy/material and the
retained original signed manifest. B later rechecks these exact versions under the
current guard; an original C object cannot relabel its trust dependency.

C.authenticate_observation also explicitly receives the original trust_context.
Its actual AuthenticatedProducer must name exactly the producer authentication
policy/material identity and TrustVersions used by that same source-owned original
context. Compare all original policy byte hashes and authentication-selected key
identities; reject an unrelated producer policy even when both are currently active.
Derive producer_principal and producer_profile_sha256 from actual authentication,
never the payload. This does not supply an unimplemented producer authentication
mechanism: that source/runtime producer remains a separately qualified prerequisite.

The context exposes readonly `versions`, `policy_bytes_by_key` and `material_by_key`
with identical exact TrustKey sets. The material object contains independently
provisioned PUBLIC verification material appropriate to the source-fixed policy;
it is not a caller path, credential, secret or serialized permission. Public-data
mappings describe it, but only the original retained owner constructs the context.
C records the complete TrustVersions it actually used; verification runs outside
SQL locks. A historical successful original C object
never implies those policies are still current.

At ingestion, activation, enqueue, claim, start and result acceptance, B locks every
required trust row in deterministic key order and requires exact digest/revision
and active state. The required set is derived from C's original release and every
selected qualification authentication dependency, not a caller-supplied subset.
Missing/changed/revoked/unknown trust refuses immediately. A producer_profile_sha256
or qualification-validity revision alone cannot satisfy this check.

Only the original independently authorized trust owner updates these rows. Ordinary
binding administrators and runtime executors cannot select or replace trusted keys.
A trust update is durable compare-and-set plus an atomic cancellation/reconciliation
outbox event for its exact revision. The commit itself fences new admissions and
late results through the current trust-row guard; it does not wait for asynchronous
per-binding invalidation to establish denial. Original evidence remains immutable.
A revoked policy identity cannot be changed back to active through update_trust;
new admission requires a distinct independently approved policy identity, fresh
verification/qualification and binding activation. A same-byte newer revision also
invalidates old observations; no silent cached-trust reuse is allowed.

Independent tests must revoke or change release trust and producer trust after C
verification but before ingestion/activation/start, and again after start before
finish. Assert immediate refusal/result fencing despite delayed async cleanup.
Keep original attempts and evidence; actual executor cancellation remains separate.

## D13-003: durable dispatch and denial

The exact state/lock protocol is authority-protocol.md. A queued intent, leased
claim, committed dispatch start, actual handoff and external effect are distinct.
No transaction holds a SQL lock while contacting a provider, reading a protected
credential, probing, refreshing a token or waiting for cancellation. A StartPermit
is a process-local owner object for one started attempt, not a reusable serialized
capability. After an uncertain start/handoff, preserve the original attempt and
reconcile actual state before any retry; never blindly create another effect.

Denial commits the persistent barrier and cancellation outbox atomically before
returning a fenced outcome. A denial before start yields zero credential/network
handoff. A denial after committed start fences further starts and result acceptance,
requests owned cancellation and retains the actual attempt. It cannot undo a packet
already sent or make SQL+network atomic. A late completion records evidence but
cannot become a currently authorized result. Restore/rollback never clears the
latest independently recovered denial tail; missing tail puts the binding into
reconciliation_required, not active.

## D13-004: smallest parallel ownership

path-claims.json proposes disjoint files for A, B and C, and a separate D integration
owner for existing shared files. These are not admitted write claims. A owns the
single inert package initializer and private records; no worker rewrites another
owner's initializer, type copy or shared migration entrypoint. B/C can draft against
this frozen record contract. Integration requires actual source aggregation and
normal global conflict/resource reconciliation, not cherry-picked stale files.

B's new migration body lives in its private authority package and runs only through
the existing canonical application-domain migration owner. Do not assign a guessed
numeric migration version, duplicate current access/task-permission SQL or edit the
canonical migrate.py in parallel. D serializes the minimal registration through
normal claim admission, including any existing008 migration-owner conflict. This
is a shared-file coordination edge, not an invented dependency on SLICE-006.

D connects actual configuration/registry compilation before rendering, preserves
existing unrelated compile_profile checks, and wires source-owned B/C authority.
It alone owns package/lock changes if actual reuse needs distribution wiring.
The application and deployment distributions remain separate; no new service or
implicit uv workspace is proposed. Shared008 verification is composed through one
admitted explicit adapter, never copied into the application distribution.

## Producer gates and honest readiness

A/B/C interface design can advance independently now. Source implementation,
source-complete independent oracles and normal root admission remain pending.
The following are real integration/runtime gates, not waived or faked:

- Exact original signed complete release, wheel/member/dependency bytes, shared008
  admitted verifier/retained-store API, independent trust/tool provisioning and
  source/runtime qualification. Cosign3.1.6 is a known retained008 candidate only;
  this packet does not silently adopt it for013 or change its version.
- Actual authenticated qualification producer, fixed producer trust/subject rules,
  original evidence/cleanup retention, finite validity policy and current index.
- Canonical application migration registration and current existing authorization,
  task/approval/budget/result acceptance integration, actual DB/role/RLS behavior,
  concurrent denial/start/restore qualification and owned executor reconciliation.
- Exact C-33 kernel/runtime/image/executor/admission/network/PID/storage tuple and
  actual hard enforcement/stop/cleanup, including deleted-open files, tmpfs,
  descendants and volume exhaustion. WI-05 requires real untrusted runtime,
  sibling and unapproved sidecar denial. Kubernetes availability or an ordinary
  container does not satisfy it, even with the Nebius profile disabled.
- Normal canonical scheduling/source/program correction for early C-33 before
  W-01-C13, retaining later W-04-C18 full integrated qualification. 0004 is only a
  coordinator proposal until that owner acts; this packet changes no phase edge.
- If Nebius is enabled, actual selected SDK/provider/issuer/target mapping, separate
  bootstrap owner, trust/permits, renewal/denial/custody trials. The canonical
  researched SDK0.6.7 is a baseline reference, not an installed or current runtime
  claim. No dependency version or provider behavior is changed/recommended here.

No imports, tests, builds, signing, credential use, target operations or vendor
changes were performed. All source and plan reads were read-only. Public schemas,
canonical docs, RUN state, installed skills and both checkouts remain untouched.
