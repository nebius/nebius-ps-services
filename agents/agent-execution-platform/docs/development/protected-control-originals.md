# Protected control original custody and lifecycle

Selected implementation contract. External originals, genuine process composition
and runtime qualification remain required before enabling dependent effects.

## Encoding and primitive types

Apply recursively to every new record:

- UTF-8, duplicate-key rejection, no non-finite numbers, exact integer types excluding booleans.
- Exact key sets; every listed field required. Null permitted only where stated.
- Stored child/intent/receipt bytes must equal existing `canonical_json(parsed)`. Preserve source
  material bytes without reserialization.
- `H`: 64 lowercase hexadecimal characters.
- `ID`: existing lifecycle `identity()` syntax, 1–128 ASCII characters.
- `UUID`: canonical lowercase UUID string.
- `Text512`: 1–512 UTF-8 bytes, no control characters.
- `RV`: opaque nonempty printable ASCII resourceVersion, at most 128 bytes; never numerically
  interpreted.
- `N`: exact integer, 1 through `9007199254740991`.
- `UTC`: existing whole-second `YYYY-MM-DDTHH:MM:SSZ` parser.
- `Namespace`: existing DNS-label validation, maximum 63.
- `Name`: existing Kubernetes-name validation, maximum 253.
- `ObjectPin = {name: Name, uid: ID}`.
- `ObservedPin = {name: Name, uid: ID, resource_version: RV}`.
- Child file maximum: **32,768 bytes**. Receipt/write maximum remains **16,384 bytes**, checked
  before any dependent effect.

## Pre-Job launch-original observation

Extend the explicitly entrusted installation/recovery custodian's purpose to
provision and independently retain the fixed environment-root leaf
`control-launch-intent.json`. The product cannot issue, replace, rotate or repair
it. Reuse authenticated installation lineage and protected-file custody; no new
signing hierarchy and no inference of issuer authentication from modes alone.
This extension authorizes the exact request, not catalog approval, effective
admission policy or Kubernetes permissions.

Use existing primitives and canonical encoding in protected-control-originals.md:
recursive exact keys, duplicate rejection, canonical UTF-8 bytes, exact integers,
bounded strings, null only where stated. Maximum intent: 32768 bytes. All fields
below are required. H, UUID, ID, N, UTC, Text512, Namespace, Name and ObjectPin
retain their existing guide definitions. The image and API-origin fields use
existing digest-pinned image and KubernetesRuntime HTTPS-origin syntax.

```text
{
 format: "aep.control-launch-intent.v1",
 purpose: "protected-control-launch",
 parent: {
  original_authority_sha256: H, installation_locator_sha256: H,
  installation_id: UUID, installation_operation_id: UUID
 },
 scope: { deployment_id: ID, environment_id: ID },
 current: {
  head_revision: N, desired_generation: N, import_sha256: H,
  configuration_sha256: H, profile_sha256: H, release_manifest_sha256: H,
  plan_sha256: H, recovery_generation: Text512
 },
 attempt: { operation_id: ID, attempt_id: ID, created_at: UTC, expires_at: UTC },
 delivery: {
  release_instance_id: Text512, step_id: Text512, namespace: Namespace,
  release_name: Namespace, owner_id: ID, cluster_binding: ID,
  chart_artifact_id: "chart:aep", chart_sha256: H, chart_archive_sha256: H,
  values_sha256: H, image_artifact_id: "image:aep-backend", image: Image,
  owner: {
   kind: "helm", delivery_owner_ref: Text512, action: "install",
   storage_driver: "secret", storage_namespace: Namespace,
   expected_release_revision: 1, helm_version: "4.3.3",
   helm_executable_sha256: H
  },
  planned: { job_name: Name, launch_secret_name: Name, guard_name: Name }
 },
 target: {
  api_origin: HTTPSOrigin, ca_sha256: H, cluster_namespace: ObjectPin,
  control_namespace: ObjectPin, service_account: ObjectPin
 },
 policy: { input_sha256: H, bundle_sha256: H, platform_original_sha256: H },
 observer: {
  purpose: "protected-control-launch-observer", audience: Text512,
  requested_expiration_seconds: 600, bound_object_kind: "Pod"
 },
 serving: {
  database_target: { hostname: TargetHostname, port: Port, ca_sha256: H },
  recovery_file_sha256: H,
  probe: { template_artifact_id: "aep.model-probe-template.v1", template_sha256: H },
  catalog_approvals: null,
  materials: ExistingExactEightPurposeMap
 }
}
```

TargetHostname uses validate_target's hostname syntax; Port is an exact integer
1..65535. Materials preserve the published child original's exact eight purposes,
bounds, distinct database-role references and API session-generation association.
Catalog approvals remain null only. No UID or resourceVersion for the uncreated
Job, Pod or Helm storage object exists in this record. Target pins describe the
actual pre-existing namespace and service-account objects.

Require created_at <= now < expires_at, at most 60 seconds, without renewal on
reopening. Attempt identities match the authenticated protected-control release
and step, independently of installation birth. Delivery remains phase9 after
actual phase7 import, mode install, sole Helm ownership, no ownership-evidence
substitution. Derive job_name from the exact authenticated chart/values; launch
and guard names are its fixed -launch/-guard derivatives. kube-system is the
cluster_namespace name. Namespace and service-account UIDs are actual existing
originals; a missing operation-specific account blocks observation. Derive Helm
storage name from release and revision1, with no caller driver/storage selection.
Keep OCI chart digest and chart-archive byte digest distinct.

### Fixed policy and platform original

Custodian retains three additional fixed leaves through the same protected root:
control-launch-policy-input.json <=32768 bytes,
control-launch-policy-bundle.json <=262144 bytes, and
control-launch-platform-original.json <=32768 bytes. Platform record is closed:

```text
{
 format: "aep.control-launch-platform.v1",
 purpose: "protected-control-launch-platform",
 parent: SameExactParent, scope: SameExactScope, current: SameExactCurrent,
 attempt: SameExactAttempt, target: SameExactTarget,
 delivery_sha256: H, observer_sha256: H,
 policy_input_sha256: H, policy_bundle_sha256: H
}
```

Hash canonical delivery/observer subobjects. Repeated fields match exactly. The
acyclic graph is input/bundle -> platform original -> launch intent. This first
packet treats policy payloads as bounded canonical content-addressed evidence;
it neither executes arbitrary resources nor qualifies policy semantics. Later
fixed policy owners validate closed contracts and observe effective policy;
unknown/unsupported content cannot authorize effects. No approved, safe,
qualified, issuer_authenticated, role-selector or callback fields exist.

### Current owner and lifetime

Enter original_configuration_database using unchanged installation-birth inputs,
selection, review and witness. Authenticate retained authority/locator, actual
target, installation operation and observed reservation; never redispatch.
Read fixed launch/platform/policy leaves with stable identities and exact bytes.
In its actual bounded transaction capture complete current C10 head, desired
import, recovery and retained loader originals. Outside SQL verify a complete
current InstallationOriginalInputs/ProductPreviewSelection/InstallationReviewInputs
pack with existing signature, release, review and complete candidate-graph
verifiers. Match exact bytes/digests to retained import/loader originals. Verify
the complete current plan, values, candidate/retained builds, authenticated
history and expected release owners before selecting protected-control release.
Re-enter the same owner transaction and recheck custody, connection/role/schema,
head/fence/lease/recovery, import bytes and expiry. Refuse any drift.

Return only bounded observation facts. Live wrapper cannot outlive the original
owner; serialized observations never restore authority. PublicationLoaderInputs
is not a complete current plan pack. Birth and current generation are verified
independently even at generation1. Active-generation equality is not required to
observe desired launch. Cutoff is earliest original owner cutoff, intent expiry
and existing60s limit. Join verification, SQL and cleanup on cancellation; no
replacement connection, detached task, copied-context admission or caller owner.

### Later effect owners, explicitly outside this first packet

Establish effective guard and denial controls before sole-Helm submission. Only
the pinned executable/chart archive/authenticated values with fixed install,
--wait=hookOnly, --no-hooks and Secret storage; no Job wait, rollback, force or
caller argument list. Record submission before send; ambiguous outcome retains
custody without blind retry. Observe release storage, Job, Pending Pod and service
account associations and qualify actual Pod policy. Request the600s token bound
to that actual Pod/account with the one original audience; verify returned
identity. Token validity cannot extend launch owner cutoff. Observer has only
fixed exact-name reads for bootstrap, no general Secret read/list/watch/mutation
or token minting. Keep serving/material principals distinct. Derive existing
post-creation child original with actual UIDs/resourceVersions, create fixed
launch Secret once and follow selected quiescent handoff. Do not widen child schema.

Pinned vendor facts were independently retrieved by root from official source:
[Helm wait strategies](https://raw.githubusercontent.com/helm/helm/v4.3.3/pkg/cmd/flags.go),
[Helm install options](https://raw.githubusercontent.com/helm/helm/v4.3.3/pkg/cmd/install.go),
[Kubernetes minimum TokenRequest duration](https://raw.githubusercontent.com/kubernetes/kubernetes/v1.31.0/pkg/apis/authentication/validation/validation.go).
These establish version-specific syntax/minimum duration, not target qualification.

### First coding packet

Six paths only: new deployment_control/control_launch_intent.py and
control_launch_authority.py; extend configuration_database.py only with
observe_control_launch_intent; new unit tests for both modules and
tests/integration/test_control_launch_authority.py. Preserve Knowledge successor.
Parsers return immutable data. Database observation accepts complete current
original inputs/selection/review/verifier and invokes fixed implementation with
its actual owner. borrow_original_control_launch creates the existing original
database context internally using environment_root/private_directory/runtime/
witness/birth inputs-selection-review-verifier/current inputs-selection-review/
cancel_event/expires_at. Accept no connection, generic action, role, owner
assertion, policy-qualified flag or detached authorization ticket.

Require encoding/bounds/cross-association refusals; changed-original bytes;
birth-valid/current-invalid pack; wrong head/import/recovery/review/owner/values/
chart/image/policy/UID; drift between external verification and final transaction;
forged/closed/foreign-process/thread owner and connection substitution;
cancellation during file/verification/SQL/cleanup; controlled current-origin
success with zero launch/policy/token/Secret/migration/publication writes.
Fixture-provisioned original evidence remains distinct from genuine custodian
qualification. No migration, CLI, chart, startup, namespace/material owner or
apply_installation enablement is included.

Both independent birth and current selections use the existing exact ProductPreviewSelection type; no new carrier is introduced.

### Observation component evidence

The six-path component is integrated with 161 passing destination unit controls.
Retained native proof consists of one actual-original lifecycle control and one
signed-pack composition control with a synthetic retained record. Genuine current-owner
success and ten changed-current cases were not reached because desired import lacked
genuine current enrollment. Parent source imports and installed isolated children do
not establish installed-observer qualification. Earlier failed trials and evidence
gaps remain retained. Policy effectiveness and all launch/runtime effects remain
unqualified; see the [component boundary](../design.md#pre-job-launch-observation-component-delivery).

## Fixed child original

Read only the fixed file:

`<independently selected environment_root>/control-attempt-authority.json`

It is provisioned and independently retained by the existing external installation/recovery
custodian. The product cannot create, replace, rotate or repair it.

Its exact shape is:

```text
{
  format: "aep.control-attempt-authority.v1",
  parent: {
    original_authority_sha256: H,
    installation_locator_sha256: H,
    installation_id: UUID,
    installation_operation_id: UUID
  },
  scope: {
    deployment_id: ID,
    environment_id: ID
  },
  current: {
    head_revision: N,
    desired_generation: N,
    import_sha256: H,
    configuration_sha256: H,
    profile_sha256: H,
    release_manifest_sha256: H,
    plan_sha256: H,
    recovery_generation: Text512
  },
  attempt: {
    operation_id: ID,
    attempt_id: ID,
    created_at: UTC,
    expires_at: UTC
  },
  delivery: {
    release_instance_id: Text512,
    step_id: Text512,
    namespace: Namespace,
    release_name: Namespace,
    owner_id: ID,
    cluster_binding: ID,
    chart_artifact_id: "chart:aep",
    chart_sha256: H,
    values_sha256: H,
    image_artifact_id: "image:aep-backend",
    image: <existing digest-pinned image syntax>,
    owner: HelmOwner | FluxOwner
  },
  bootstrap: {
    api_origin: <existing KubernetesRuntime HTTPS-origin syntax>,
    ca_sha256: H,
    cluster_namespace: ObjectPin,
    control_namespace: ObjectPin,
    job: ObjectPin,
    pod: ObjectPin,
    service_account: ObjectPin
  },
  database_target: {
    hostname: <existing validate_target hostname syntax>,
    port: <integer 1..65535>,
    ca_sha256: H
  },
  recovery_file_sha256: H,
  probe: {
    template_artifact_id: "aep.model-probe-template.v1",
    template_sha256: H
  },
  catalog_approvals: null,
  materials: <the exact eight-purpose map below>
}
```

Owner records are closed:

```text
HelmOwner = {
  kind: "helm",
  delivery_owner_ref: Text512,
  release_revision: N,
  storage_namespace: Namespace,
  storage_secret: ObservedPin
}

FluxOwner = {
  kind: "flux",
  delivery_owner_ref: Text512,
  helmrelease_namespace: Namespace,
  helmrelease: ObservedPin,
  helmrelease_generation: N,
  source_revision: <40 or 64 lowercase hexadecimal characters>,
  source_artifact_sha256: H,
  release_revision: N,
  storage_namespace: Namespace,
  storage_secret: ObservedPin
}
```

The first contract supports the Helm Secret storage representation only. Other storage drivers
require their own selected contract; there is no fallback.

Required joins:

- Authenticate installation birth using the **unchanged initial selection** and original input
  digests. Match parent IDs, original authority and actual retained InstallationLocator.
- Require `observe_reserved_intent(...).outcome == "observed"`, matching the original installation
  operation and actual candidate commit. Never redispatch from this observation.
- Independently read the current C10 head/import and original recovery state. Match every `current`
  field; authenticate the retained loader originals and complete selected plan/release.
- Match delivery owner, release tuple, step, chart, values and image to that authenticated plan.
  Observe the actual Helm/Flux records and workload footprint.
- Match original Kubernetes API/CA and Namespace UIDs; `cluster_namespace.name` must be
  `kube-system`.
- Verify actual Pod→Job controller ownership, service account and image. The recorded pins alone are
  not observations.
- Require `created_at <= now < expires_at` and `expires_at - created_at <= 60 seconds`.
- Reopening the same attempt cannot produce a new expiry, holder or listener lifetime.
- Lifecycle operation/attempt identities remain distinct from installation-birth and individual
  application operation IDs.

## Exact material map and custody

`materials` has exactly these eight keys. Each value is:

```text
{
  namespace_ref: "control" | "data",
  secret_name: Name,
  secret_uid: ID,
  secret_resource_version: RV,
  consumer_id: <the map key>,
  binding_ref: Text512 | null
}
```

Resolve the namespace through the authenticated profile. Physical name/UID/version associations come
from the child original and actual API reads—not merely from a SecretRef.

| Purpose/map key | Required Secret type and exact data keys | Decoded bounds | Consumer |
|---|---|---:|---|
| `application-runtime-password` | `Opaque`; `password` | 1–4,096 bytes | `DomainPool` runtime role |
| `application-control-password` | `Opaque`; `password` | 1–4,096 bytes | Existing protected migration-role controls |
| `application-database-ca` | `Opaque`; `ca.crt` | 1–65,536 bytes | Both database connections |
| `session-secret` | `Opaque`; `session-secret` | Exactly 32 bytes | `Domain` |
| `control-server-tls` | `kubernetes.io/tls`; `tls.crt`, `tls.key` | Each 1–65,536 bytes | `transport.private_config` |
| `control-peer-ca` | `Opaque`; `ca.crt` | 1–65,536 bytes | Mandatory client-certificate verification |
| `qualification-fixture-tls` | `kubernetes.io/tls`; `tls.crt`, `tls.key` | Each 1–65,536 bytes | Existing controlled Responses fixture |
| `qualification-fixture-ca` | `Opaque`; `ca.crt` | 1–65,536 bytes | Existing controlled Responses fixture |

Additional rules:

- The two password `binding_ref` values must exactly match the authenticated database binding’s
  distinct runtime/migration references. Their physical Secret UIDs must differ.
- Other purposes require `binding_ref: null`; their authorization is the explicit child-original
  association.
- Reject `stringData`, missing/extra data keys, deletion-in-progress, changed UID/version, invalid
  base64 or wrong Secret type.
- Mutable Secrets are acceptable only at the exact pinned resourceVersion. Rotation requires a new
  authorized attempt; do not silently refresh.
- Per-response limit: **262,144 bytes**; at most **48 Secret GETs**, at most **12 MiB** aggregate
  response bytes; no listing or retry. Each GET has a three-second ceiling subordinate to the
  original deadline.
- Maximum decoded material across the eight groups: **466,976 bytes**.
- Passwords use the existing UTF-8/no-NUL validator. Build connection strings internally from
  authenticated binding/target, fixed `verify-full`, materialized CA and the appropriate role. No
  caller DSN options, service file or role substitution.
- Certificate/key matching and trust validation precede binding. Fixture CA bytes must match the
  authenticated template’s fixture-manifest digest.
- The `session-secret` must be the API’s independently selected session-key generation. A child-file
  assertion alone does not prove successful interoperability; the two-process qualification must
  demonstrate it.
- Never include password/private-key/session/token values or their digests in receipts, errors or
  diagnostics.

Separate bootstrap inputs retain their existing consumers and limits:

- Kubernetes CA: at most **65,536 bytes**, matching the original target digest.
- Kubernetes bearer-token file: at most **16,384 bytes**, reopened through the existing token
  reader; never copied into child authority or receipts.
- Fixed `recovery.json`: at most **8,192 bytes**, exact original bytes matching
  `recovery_file_sha256`, parsed by `load_recovery_generation`, then matched to current database
  recovery.
- Original Git/review/witness credentials remain with their existing owners and must not enter
  serving startup material.

Create only fixed leaves in one owned `0700` directory, using exclusive no-follow creation, `0600`,
one hard link and verified parent/file identity. Confirm material custody before use. Join consumers
before removing exact owned leaves. No claim of memory zeroization follows from dropping references.

## Serving composition

The producer constructs exactly:

- `ContractRegistry` from installed package contracts.
- `DomainPool` with the application runtime binding/connection.
- `Domain` with that pool, the 32-byte session secret, package-derived identity digests and the
  original recovery pin.
- `GatewayControl` with the distinct protected control connection and explicit
  `catalog_approvals=None`.
- `ModelQualificationControl` with the same protected connection, actual `Domain`, authenticated
  template selection, fixture TLS files and concrete coordinator.
- `DeploymentControlApplication`, then unchanged mandatory-mTLS `private_config`.

`startup.json`, if used as the internal handoff, is capped at **65,536 bytes** and contains only
fixed metadata/file references. It is generated inside this live owner and consumed before that
owner can close; it is not a reusable authority artifact.

No browser cookie is a startup material. The accepted current-plus-original session and
ephemeral-cookie flow remains unchanged.

**Unresolved approval boundary:** retained source does not demonstrate an authenticated issuer
association for non-null catalog approvals. This version therefore preserves the existing explicit
null-policy refusal. If non-null catalog execution is required for acceptance, that branch remains
blocked pending its genuine approval original; neither a signed generic artifact nor this
installation custodian automatically supplies that permission. `_require_current_policy()` remains
unchanged.

## Callable boundaries

```text
parse_control_attempt_authority(raw: bytes) -> parsed data
    Pure structural validation only.

async with original_control_lifecycle(
    *,
    environment_root,
    private_directory,
    initial_original_inputs,
    initial_selection,
    initial_review_inputs,
    verifier,
    kubernetes_runtime,
    witness,
    cancel_event
) as owner:
    await owner.serve()
```

The context constructs its owners internally. It accepts no application, connection, coordinator,
verifier callback, success flag or transport replacement.

Internal fixed methods:

```text
owner.gateway_call(concrete_gateway_control, action, scope, parsed_command)
owner.qualification_call(concrete_qualification_control, scope, parsed_selector, cancel_event)
owner.stop_and_join()
owner.observe_terminal()
owner.close()
```

Use the existing request parsers. Bind each call to the actual peer, current registration/authority,
parsed command digest and this live attempt before dispatch.

An internal call object must be checked by the actual SQL owner immediately before mutation and
before commit: same actor/context, current configuration/recovery, current publication fence,
original UTC/monotonic cutoff and actual Lease observation. It is not a serializable grant. No
external I/O occurs inside those SQL transactions.

## Purpose-specific receipt

Preserve foundation intent/receipt parsing and transitions unchanged. Add a distinct closed
`protected-control` purpose using the same stable deployment Lease and concrete coordinator.

The control receipt’s exact logical fields are:

```text
{
  format: "aep.protected-control-receipt.v1",
  authority_sha256: H,
  intent_sha256: H,
  namespace_uid: ID,
  lease_uid: ID,
  operation_id: ID,
  attempt_id: ID,
  state: "prepared" | "submitted" | "draining" |
         "observed" | "failed" | "unknown",
  resources: {
    job: ObservedPin,
    pod: ObservedPin,
    service: ObservedPin,
    ingress_policy: ObservedPin,
    api_egress_policy: ObservedPin
  },
  calls: <0..4 CallRef entries, increasing unique index>,
  terminal: null | {
    current_head_revision: N,
    desired_generation: N,
    import_sha256: H,
    recovery_generation: Text512,
    outcome_sha256: H
  }
}
```

`CallRef` has exactly:

```text
{
  index: <integer 1..4>,
  kind: "gateway_boot" | "load_prepare" |
        "load_acknowledge" | "model_probe",
  request_sha256: H,
  peer_sha256: H,
  selector: GatewaySelector | ProbeSelector,
  state: "pending" | "known" | "unknown",
  evidence_sha256: H | null
}
```

Selectors:

```text
GatewaySelector = {
  registration_id: ID,
  operation_id: ID,
  load_id: ID | null,
  publication_id: ID | null
}

ProbeSelector = {
  tenant_id: ID,
  application_project_id: ID,
  operation_id: ID
}
```

Boot requires both nullable gateway fields null. Prepare requires publication ID; acknowledgement
requires load ID. The authoritative result supplies and verifies any resulting load identity.

Four distinct mutating calls is a fixed initial lifetime cap, not a throughput claim. Identical
retries reuse the same reference; different actor/request bytes cannot reuse it. Read/status
requests remain bounded by the enclosing listener limits and lifetime. Reject further mutations
before effect when capacity or coordination budget is insufficient.

Transitions:

| Transition | Required product-owned action |
|---|---|
| Absent → `prepared` | Authenticate originals, acquire actual holder, observe fixed footprint, create-only receipt and pin it into Lease by CAS. |
| `prepared` → `submitted` | Confirm receipt CAS before opening intake. |
| `submitted` → `submitted` | Append confirmed `pending` CallRef **before** dispatch; later update only that entry from actual readback. |
| `submitted` → `draining` | Stop intake, signal cancellation, retain/join every owned call. |
| `draining` → `observed` | All admitted effects have exact successful authoritative outcomes; all local work and material cleanup are complete. |
| `draining` → `failed` | All outcomes are known, at least one is a proven refusal/failure, and no unresolved effect, reservation or cleanup remains. |
| Any nonterminal → `unknown` | Lost acknowledgement, changed authority, unresolved effect, exhausted lifetime or uncertain cleanup. |
| Terminal → holder cleared | Reobserve exact terminal receipt, Namespace/Lease UIDs and holder; conditional release only. |

`unknown` is sticky in this packet. No reopening, redispatch, automatic renewal or fresh context
used to clear it. At expiry, retain the actual last durable state if even recording `unknown` cannot
be confirmed.

The service cutoff is the earliest of child expiry, Job budget, 60-second context and **30-second
Lease**. There is no renewal.

## Authoritative terminal readbacks

- **Gateway boot:** exact `model_gateway_command_receipts` key and request digest; verify stored
  receipt and resulting gateway designation/boot identity.
- **Load prepare:** exact command receipt plus validated immutable `model_gateway_loads`
  bytes/digest. A still-outstanding load cannot be treated as completed cleanup.
- **Load acknowledgement:** exact command receipt, load record and `model_gateway_acknowledgements`
  bytes/digest, joined to the original pending publication. This does not claim configuration
  activation.
- **Model probe:** existing `_read_probe_operation`, grant/state reader and
  `_read_completed_verification`; match operation, template/context/import,
  verification/reservation, completion/report digests and recovery. Require actual attempt-owner
  release after positive completed/quiescent evidence. `running`, `reconciliation_required`,
  unresolved grants or unknown cleanup prevent terminal release.
- **Known pre-effect refusal:** require the actual owned transaction’s confirmed
  rollback/no-dispatch outcome and exact readback. An exception or absent row alone is insufficient.
- **Global:** current installation/configuration/recovery joins still match; server intake is
  closed; request tasks, threads, SQL work, fixture children and clients are joined. Receipt fields
  are produced by these fixed readers, never accepted from a caller.

Receipt evidence describes this lifecycle attempt. It grants no runtime qualification or external
retirement authority.

## Necessary implementation supplement

The prior packets need these direct consumers for fixed call attribution and SQL-boundary checks:

- `deployment_control/application.py`
- `deployment_control/qualification_app.py`
- `model_gateway/app.py`
- `model_gateway/registry.py`
- `model_gateway/loads.py`
- `deployment_control/configuration_model_control.py`
- Their three direct constructor tests: `test_private_control_application.py`,
  `test_model_qualification_app.py`, `test_model_gateway.py`.

All are outside the three historical migration inventories. Pin their exact current preimages in
each implementation contribution. No generic callback or second request parser is needed. Catalog
effect-owner changes belong only to a later authenticated non-null-policy selection.

Integration must pin the actual serving implementation; this contract alone does not establish that
implementation.

## Qualification and remaining external work

Local fixtures must exercise wrong parent/current joins, UID/version replacement, byte/mode drift,
malformed or oversized material, actor changes between preflight and SQL, expiry after lock waits,
lost CAS/commit acknowledgements, duplicate calls, fifth-call refusal, repeated cancellation,
retained unknowns and exact cleanup. Preserve foundation regressions and ordinary installed-process
provenance.

The real custodian, bootstrap delivery mechanism, API session-key association, certificate issuer,
effective network isolation, exclusive Helm/Flux owner and post-termination release retirement
remain external qualification prerequisites. The hosting Job cannot verify its own deletion. Keep
`apply_installation` closed until the selected composition is qualified.
