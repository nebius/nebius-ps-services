# Continuing worker observations

The observer reads a protected expectation file and returns bounded immutable
Namespace, Deployment, ReplicaSet and Pod facts. It does not enroll a certificate,
issue credentials, authenticate an Activity, publish C10 authority or grant a
Case/database operation. No CLI, route, migration or runtime grant is added.

`observe_kubernetes_worker_ownership(runtime, expected_file)` uses the published
[closed Case-worker input](../contracts/behavior/asa-aep-api-boundary.md#private-case-worker-authority).
The fixed role, audience, operation, schema and expected revision are validated,
but parsing that enrollment-shaped declaration performs no registration. The
runtime namespace must equal its exact protected Namespace name. The returned
registration ID and build/configuration/recovery values are protected association
pins, not evidence that those authorities exist or are current.

Inputs use existing protected-file, bounded identity and UTC timestamp rules.
Worker release/configuration digests are exactly 64 lowercase hexadecimal
characters. Existing release-manifest-digest annotations carry `sha256:` followed
by that release digest; no alternate representation is accepted. Deployment,
ReplicaSet, their templates and Pod cross-check existing deployment-id,
environment-id, cluster-binding and release-manifest-digest annotations.
The shared Namespace needs no deployment-exclusive annotations. Existing
instance-id annotations retain their component meaning; actual Pod UID supplies
the returned instance identity. Installer operation/lock annotations and a live
installer Lease are not continuing-worker requirements.

Two bounded current-read passes verify exact object names and UIDs, namespace,
controller kind/API/name/UID, absence of deletion, controller generation observed
without lag, selected container image and service-account name on both templates
and Pod, and the selected running container. Deployment/ReplicaSet generations
and observed imageID must remain unchanged between passes. Resource versions
remain opaque and may change when the required facts remain stable. Selected
imageID is bounded observation data, distinct from the declared image and its
possible multi-platform index digest. This code does not verify release trust,
full Pod-template containment, service-account UID or token issuer.

The existing Kubernetes reader is shared through its explicit expiry timestamp;
the lifecycle observer retains its independent Job/Lease checks. Explicit CA and
protected token, TLS verification, disabled ambient proxies and redirects,
60-second total deadline, five-second GET timeout, 1 MiB response, 8 MiB aggregate
and 128-GET ceiling remain unchanged. This observer uses eight GETs with no retry
or polling loop. Expiry during reads fails closed; cancellation propagates. No
token, certificate or raw API object is returned or logged.

An observation is not atomic with SQL or with later Kubernetes changes. The
future server owner must resolve current enrollment and C10/binding/build/recovery,
start its bounded transaction immediately after the final observation, and apply
the published ten-second/final-deadline checks. The trusted cluster/platform must
constrain Pod creation, exec, attach, debugging and node access. Owner-reference
metadata is not proof against a compromised approved workload or cluster.

## Verification boundary

The unit module exercises closed inputs, exact ownership joins, selected-template
and running-state refusals, replacement/generation changes, expiry and shared
transport limits. Existing lifecycle observer regressions cover its unchanged
renewal and Job semantics. Mock HTTP does not prove real TLS or Kubernetes.
The combined focused suite passes all 163 cases; scoped lint, formatting and
type checks pass. These are component/source checks, not live worker identity.

Two controlled HTTPS tests pass: the existing lifecycle observer regression and
the continuing-worker test. They exercise explicit trust, token delivery,
current GETs, wrong-CA/redirect refusals, advancing lifecycle Lease renewal and
worker oversized-response/replacement refusals. Both owned listeners, serving
threads and protected fixture folders were removed; independent process/port
checks confirmed absence and the memory monitor joined. Failed-shutdown custody
retention remains source-reviewed rather than fault-executed.
Live Kubernetes, Pod-local key delivery, registry enrollment, Temporal polling,
C10 publication and successful Case application remain separate unqualified work.

The Kubernetes references define
[Deployment observed generation](https://kubernetes.io/docs/reference/kubernetes-api/workload-resources/deployment-v1/),
[ReplicaSet observed generation](https://kubernetes.io/docs/reference/kubernetes-api/workload-resources/replica-set-v1/)
and [owner name/UID joins](https://kubernetes.io/docs/concepts/overview/working-with-objects/owners-dependents/).
