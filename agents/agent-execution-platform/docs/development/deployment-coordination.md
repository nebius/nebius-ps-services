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

Tests distinguish pure protocol controls from a controlled local HTTPS API model.
The latter observes actual TLS, authorization headers, fixed HTTP methods and CAS
bodies, and cleans its exact listener/thread/protected files. Neither proves a
real Kubernetes target, an installed foundation, retained Helm process cleanup,
CNI enforcement, production release approval or complete C2.

Kubernetes documents [resourceVersion conflict detection](https://kubernetes.io/docs/reference/using-api/api-concepts/#resource-versions),
[distinct object UIDs](https://kubernetes.io/docs/concepts/overview/working-with-objects/names/#uids)
and [Lease fields](https://kubernetes.io/docs/reference/kubernetes-api/cluster-resources/lease-v1/).
Lease expiry does not establish writer fencing; this component never takes over
an expired holder.
