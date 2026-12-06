# Deployment ownership observations

`deployment_control.kubernetes_ownership.observe_kubernetes_ownership` is an
unmounted, read-only observer. It uses `KubernetesRuntime` for an explicit HTTPS
API origin, coordination namespace, CA file and bearer-token file. It returns
immutable bounded facts about the selected installer Lease and lifecycle Job
Pod. It performs no SQL, API writes, election, registration, activation, release
verification or execution authorization. No CLI or service calls it yet.

## Protected expectations

The second argument names a protected JSON file. Expectations, CA and token must
be regular files owned by the effective user, without group/other permissions or
symlinks. The token file is reopened for each GET, permitting atomic replacement
with another protected file. No ambient service-account path, proxy, trust store,
redirect, discovery endpoint or caller-supplied verification flag is used.

The expectation object has exactly these keys (schema version is integer `1`):

- `schema_version`, `deployment_id`, `environment_id`, `owner_id`,
  `cluster_binding`, `operation_id`, `deployment_lock_id`,
  `release_manifest_digest`, `registration_instance_id`, `expires_at`.
- `coordination_namespace` and `workload_namespace`: exactly `name`, `uid`.
- `lease`: exactly `name`, `uid`, `holder_identity`.
- `job`: exactly `name`, `uid`.
- `pod`: exactly `name`, `uid`, `container_name`, `service_account_name`, `image`.

`registration_instance_id` must equal the pinned Pod UID. UIDs are compared with
actual metadata; the existing `instance-id` annotation is never reinterpreted as
a Pod UID. Namespace name and UID must match and deletion must be absent.
Namespaces may be shared; they need no deployment-exclusive annotations.
The runtime namespace must equal the coordination namespace. The two namespace
names may coincide only when their UIDs also coincide.

The Lease must carry matching `aep.nebius.com/` annotations for `deployment-id`,
`environment-id`, `owner-id`, `cluster-binding` and `deployment-lock-id`. The Job,
its Pod template and the Pod must carry those five plus `operation-id` and
`release-manifest-digest`. These annotations are cross-checks against protected
pins observed through authenticated GETs; annotations alone grant nothing.

The Pod must have exactly one controller owner reference matching the pinned Job
name, UID and `batch/v1` kind. The selected container must be running in a
non-deleting Running Pod. Job and Pod declarations must match the exact selected
container image and service-account name. The Job must not be suspended or have
a terminal/terminating condition. Service-account name is an observed
specification field, not proof of service-account UID or token issuer.

The protected image must be a repository reference pinned by `@sha256:`. It is a
declaration, not release verification. The returned container-status `imageID`
is a separate bounded string: a multi-platform index digest need not equal the
platform-specific runtime image ID. No equivalence or signature check is inferred.

## Renewal and finite reads

The I-01 installer Lease is distinct from the lifecycle Job. Its exact UID and
holder must remain unchanged. Classic Lease duration is an integer from 1 through
86400 seconds, with a bounded nonnegative transition count and valid acquisition
and renewal timestamps. Coordinated leader-election fields are not accepted.

A first current GET establishes the observation baseline. At least one later
GET must show an advancing `renewTime` with a changed opaque resource version,
without changes to holder, acquisition time, duration or transition count. A
renewal regression, deletion, replacement, unavailable read or expiry refuses the
whole observation; it does not restart under another owner. Expiry uses monotonic
elapsed time from the start of each renewal read. A read completing after the
previous observed lease duration cannot revive it. Holder timestamps are not
assumed to share the observer's wall clock.

Reads are limited to 60 seconds overall, 5 seconds per GET, 1 MiB per response,
8 MiB aggregate and 128 GETs. Polls wait at least 0.5 seconds; a shorter last wait
only reaches the operation deadline. The original `expires_at` UTC wall-clock
ceiling is checked again after waits and reads. Final namespace/Job/Pod checks
and a final Lease read precede return. These sequential reads are bounded
observations, not an atomic Kubernetes snapshot or a future validity guarantee.

Only exact namespace, Lease, Job and Pod GET paths are constructed. GETs omit
`resourceVersion`, using Kubernetes' most-recent read semantics; returned resource
versions are opaque. Bodies use bounded strict JSON, no duplicate members,
compression or redirects. TLS verifies the configured CA and hostname without
ambient certificate stores or key logging. Errors expose static codes, never
response objects, credentials or raw transport exceptions.

## Authority and verification boundaries

A consumer still needs the current registered TLS lifecycle identity, protected
operator bootstrap/invalidation ownership, serialized SQL ownership/recovery
fences, original deadlines, verified release/configuration and positive old-writer
quiescence for takeover. This observer provides none of those grants. It does not
prove a Job can run only once or that a departed Pod stopped writing.

Unit tests cover closed input, object joins, changing/stale leases, expiry after
waits, stopped/replaced Pods, body/request bounds and transport failure. A prepared
controlled HTTPS test exercises explicit TLS/token transport, current GETs,
advancing renewal, redirect refusal and private-resource cleanup. It now passes
on the frozen candidate, with its one listener closed, thread and fixture files
absent, unchanged source/dependencies and the memory monitor joined. Together with
70 unit cases, this qualifies the controlled component only; it does not qualify a
live cluster, release, lifecycle fence or C10.
Run it only in an allocated native service slot; collection creates no listener.

Official Kubernetes references:

- [Lease API](https://kubernetes.io/docs/reference/kubernetes-api/cluster-resources/lease-v1/)
- [API consistency](https://kubernetes.io/docs/reference/using-api/api-concepts/)
- [Object names and UIDs](https://kubernetes.io/docs/concepts/overview/working-with-objects/names/)
- [Job execution](https://kubernetes.io/docs/concepts/workloads/controllers/job/)
- [Container image digests](https://kubernetes.io/docs/concepts/containers/images/)
