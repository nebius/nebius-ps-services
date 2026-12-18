# Private deployment coordination component

`ai_support.deployment_control.coordination` provides a fixed, bounded internal
Namespace/Lease/ConfigMap protocol. It is not an install command, public API,
phase engine or proof of deployment approval. It does not spawn Helm or other
writers. The independent deployment wheel remains free of application imports.

The protected intent file is canonical JSON with closed fields for the exact
operation/attempt, target origin/control namespace/CA digest, deployment,
environment, owner, cluster, release/configuration/profile/plan, foundation
instance/chart/values/tool and original expiry. Validation only proves this
internal shape and joins the target to `KubernetesRuntime`; it does not
authenticate a profile, manifest, release or target approval. This intent shape
belongs to the predecessor component; it is not current ProductInstallationPlan
admission. The future installation owner must bind its complete original inputs
and qualified authority before composing these primitives. The specialized
foundation writer/terminal methods have been retired, and current installation
admission refuses before using this protocol.

The Lease name depends on deployment identity, never desired release or
configuration. A fresh owner creates or observes the exact owned control
Namespace, then creates the Lease or conditionally acquires an explicitly released
one. A held Lease is refused even if expired. Creation conflicts permit one exact
read; writes are never blindly replayed. Object UID, current resourceVersion,
owner/target annotations, original UTC/monotonic deadline and local Lease lifetime
remain bound. No listing, arbitrary path, deletion, adoption or takeover exists.

One ConfigMap per attempt records the immutable nonsecret intent and observed
Namespace/Lease UIDs. Its name, UID and intent digest are pinned into the stable
Lease by CAS before submission. Acquisition and release read that exact receipt.
Only a prepared attempt can be released. Submitted and unknown attempts cannot
be cleared or replaced here, including after a local child exits or an external
actor empties the holder. The owner also retains a monotonic local state floor: a later response
with the same receipt identity cannot regress submitted/unknown back to prepared.
Closing the client does not release it. Terminal
observed/failed postconditions and authoritative reconciliation are intentionally
unavailable; callers cannot provide a success or quiescence flag.

Errors contain fixed codes. A lost write acknowledgment, conflicting update,
malformed response, changed UID or Lease loss stops subsequent mutations in that
owner. Original deadlines, request count, per-response and aggregate byte limits
come from the existing bounded Kubernetes reader. Tokens are reopened for each
request; only the public CA digest enters intent/annotations. Explicit TLS uses
no ambient proxies, redirects or key logging. Receipt contents are nonsecret
reconciliation hints and never a runtime qualification grant.

Tests distinguish pure protocol controls, a controlled local HTTPS API model and
an opt-in actual Kubernetes trial. The local model observes TLS, authorization
headers, fixed HTTP methods and CAS bodies. The external trial calls the unchanged
product owner against an explicitly selected development API and independently
reads its Namespace, Lease and attempt ConfigMaps. Two supplied-cluster cases pass:
prepare, contention refusal, renewal, publication-pin invalidation, prepared
release and same-Lease reacquisition; and submitted/unknown attempt retention
after release and replacement refusals. The source snapshot stays unchanged
through the trial, and both unique namespaces are independently absent afterward.

These are protocol observations with synthetic artifact/configuration digests.
They do not authenticate original installation inputs or prove a complete
installation, Helm child cleanup, expired-holder recovery, workload fencing,
CNI enforcement, production release approval or complete C2. The first external
fixture used an invalid fractional-second intent expiry and failed before any
product request; that trial is retained separately from the corrected passing
trial. No production implementation change was needed.

## Running the external trial

The fast test lane excludes this module. Use the existing explicit external-test
gate only for an authorized development target. Create a protected canonical JSON
file outside Git with exactly `schema_version: 1`, `environment: "development"`,
a fresh UUID `test_id`, the explicit HTTPS `api_origin`, absolute `ca_file` and
`token_file` references, and `cluster_uid` equal to the independently observed
`kube-system` Namespace UID. Store the CA and current bearer token in protected
runtime files. The harness does not obtain credentials or expand permissions.
The target, credentials and test namespaces must be exclusive to this invocation.

```bash
AEP_TEST_COORDINATION_TARGET=/protected/runtime/target.json \
  uv run --locked pytest tests/integration/test_live_deployment_coordination.py \
  -m external --run-external --tb=short -o junit_family=legacy
```

The side-effect-free target preflight runs before network enablement. The trial
checks the actual cluster UID and namespace absence before the product creates
each `aep-coord-test-<test-id>-<scenario>` namespace. The credential needs Namespace
get/create/delete, Lease get/create/update and ConfigMap get/create/update in
those namespaces. No workload, RBAC, Secret, public endpoint or existing namespace
is changed. The caller must independently establish development scope; the
fixture's environment field does not establish authorization.

After the product contexts exit, fixture cleanup verifies the unique ownership
annotations and known Namespace UID, sends a UID-preconditioned delete and waits
for authoritative absence. It refuses foreign or replaced objects and preserves
cleanup failures. This external fixture cleanup is not product recovery proof.
The caller removes the protected target and credential files afterward; they are
never included in test reports. An interrupted cleanup requires exact-resource
reconciliation before another trial, not forced deletion or reuse of its test ID.

Kubernetes documents [resourceVersion conflict detection](https://kubernetes.io/docs/reference/using-api/api-concepts/#resource-versions),
[distinct object UIDs](https://kubernetes.io/docs/concepts/overview/working-with-objects/names/#uids)
and [Lease fields](https://kubernetes.io/docs/reference/kubernetes-api/cluster-resources/lease-v1/).
Lease expiry does not establish writer fencing; this component never takes over
an expired holder.
