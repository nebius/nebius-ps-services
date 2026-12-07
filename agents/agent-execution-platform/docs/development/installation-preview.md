# Verified product-release preview

`ai_support.deployment_control.installation_preview.preview_product_release`
composes the existing original-byte verification owners with the current combined
chart and resource normalizer. It previews one selected first-party release from
a complete installation candidate. It performs no Kubernetes, database, admission
or release-delivery mutation. `apply_installation` remains unavailable.

The [reviewed-original preflight](installation-originals.md) uses the same
original-content verifier and separately observes repository review. Preview
does not call that remote reader and continues to use only local original inputs
and tools.

## Inputs and custody

Supply immutable `InstallationOriginalInputs`, `ProductPreviewSelection`, local
`ProductPreviewTools`, an empty private directory, a `threading.Event` and a finite
timeout. Original inputs include the configuration/release signatures, independent
trust policies, complete local artifact/evidence files and retained source material.
Selection contains the exact values inventory, worker-build sets and expected
release-owner intent. These inputs are declarations; asserted verification records
or flags cannot replace the original verifiers.

The required `workload_identity_artifact_bytes_by_id` tuple supplies the exact
configuration, schema and publisher-statement bytes consumed by the configuration
verifier; use an empty tuple for an empty identity inventory. These bounded
declaration checks add no runtime qualification to the preview.

The operator supplies trusted local executable paths and SHA-256 pins, plus an
explicit Kubernetes version for rendering. This private local API is not mounted
as a remote command endpoint. Cosign retains its own independent platform/version
pin. The caller owns the empty private directory and its subsequent disposal.
Tool copies, selected chart and values remain there when the operation returns.

Cancellation joins the verifier and renderer before ordinary completion. An
unconfirmed verifier cleanup preserves its existing process/directory exception.
`ProductPreviewCleanupPending` retains the renderer owner and directory when its
process group cannot be confirmed stopped. Preserve that directory and use the
retained owner's cleanup method; task completion or a timeout alone is not proof
that a child stopped.

## Verification boundary

The preview verifies both original signature chains, complete catalog/artifact
closure, compatibility/evidence byte references and retained manifest signatures.
It compiles the complete candidate graph, then selects the chart by the release's
artifact binding. Re-reading the selected archive checks its exact digest. The
closed product archive must match the installed chart files; Chart.yaml permits
only the existing semantic normalization. Extra files and dependencies reject.

The renderer uses only the copied local archive and exact values. Helm configuration,
cache, plugin and kubeconfig locations are confined to the private working directory.
The fixed commands show both chart metadata records and render with the explicit
Kubernetes version and client-only dry run. There is no repository/dependency update,
post-renderer, DNS enablement or apply command. Helm's local render does not perform
server-side API validation; see the official [template command](https://helm.sh/docs/helm/helm_template/).

Bounded YAML parsing rejects aliases, duplicate keys, non-JSON scalars and unexpected
object counts. Every object must carry the bound deployment, cluster, release,
delivery owner and lifecycle-step attribution. Hooks, Lists, unknown GVK scopes,
cross-release steps, duplicate identities and unauthorized namespaces reject.
Only the installed chart's five namespaced resource kinds are accepted.

The immutable result contains exact source/render digests and a canonical normalized
resource inventory. It is a local selected-release observation. Upstream and reused
releases, retained objects, live ownership, Kubernetes object-schema qualification,
evidence-issuer authenticity, readiness and application effects are outside this
result. Rendering does not grant installation, activation or runtime authority.

## Local checks

The application development group installs the local deployment package through
the same non-editable uv path-source convention as the design validator. Consumers
of this optional local preview must install both the application and deployment
wheels from the selected release in the same environment. Installing the
application wheel alone does not install `aep-deployment` or enable this capability.
Component tests cover input bounds, attribution, hook/scope/collision rejection, tool drift
and cancellation with unresolved custody.

Native composition tests require explicit `AEP_COSIGN_EXECUTABLE` and `AEP_TEST_HELM`
paths and an ordinary installed application wheel, including its packaged runtime
lock. They generate complete signed synthetic originals, run the actual verifiers
and selected archive renderer, and inspect normalized resources. Synthetic payloads
and declarations are labelled unqualified; no image or cluster execution is implied.
Preserve SLICE008/W-01-C2's full rendering and actual phase-handler obligations.

Separate configuration-assembly and inventory regression tests retain the original
signed release's exact catalog generation. Their current-schema checks do not
represent current installation composition; the preview tests supply that boundary.
