# Private original-input Foundation apply

`ai_support.deployment_control.foundation_apply.apply_foundation` is a private
application component. It introduces no route, CLI, service, queue, approval
switch or local-auth activation path. It does not qualify a release or prove CNI
enforcement.

The caller supplies a frozen `FoundationOriginalInputs` containing the complete
original configuration-reference inputs, independent trust policies and signature
bundles, complete artifact/evidence maps and historical signed manifests, and the
canonical full first-install plan. The fixed verifier consumes those originals;
it accepts no verifier callback, preverified result or caller-created intent.
The configuration verifier keeps its public interface and exposes its internally
captured schema only to this private composition. Installed schema mirrors must
match. The pure full-plan predicate remains owned by `aep_deployment.plan`.

Separate protected canonical target and invocation files bind target identity,
CA/bearer references, operation, attempt, original expiry, and executable pins.
The target also binds deployment, environment, owner, cluster and control
Namespace. The invocation requires Helm 4.3.2. These inputs are not qualification
evidence. Credentials are read into private files, never into returned receipts,
diagnostics or credential digests. Each invocation requires a new empty mode-0700
directory; a failed directory check cannot delete an existing caller file.

The chart archive must contain exactly nine regular members. Eight match the
installed adapter byte for byte; complete duplicate-safe `Chart.yaml` metadata
must match. Two bounded, credential-free `helm show chart` probes also compare
Helm's interpretation. One offline render must match the full plan and exactly
four non-control Namespaces, five ResourceQuotas and five default-deny policies.
Namespace grants are derived internally; the control Namespace remains owned by
the coordination protocol.

After exact coordination acquisition, original-input rechecks and object/release
absence, the owner persists and rereads the submitted receipt and Lease pointer.
It can then create one fixed first-install child. The command disables hooks,
CRDs and server-side apply, uses `wait=hookOnly`, and binds its description to the
intent digest. It never enables adoption, namespace creation, force, rollback,
upgrade or retry. The original expiry, 60-second coordination cap and 30-second
Lease remain authoritative. Only the install receives its private kubeconfig;
ambient proxy, plugin and Kubernetes configuration are excluded.

The fixed original-authority record is checked after submission and immediately
before process creation, including after output-file setup. Every terminal write,
Lease release and terminal return rechecks that authority after preceding waits.
Readback repeats the same check before and after its reads. Terminal returns
recheck the coordination deadline after the final authority check, so that check
cannot extend the independent time cap. Expiry before dispatch
cannot leave a heartbeat task running; all created tasks are cancelled and joined
inside their owning cleanup scope.

Completion requires retained child/group absence, independently read current
resource specs and ownership, and the actual deployed revision-1 Helm Secret.
The Secret's bounded decoded record must bind the intent, complete chart,
canonical values and rendered manifest. Quotas compare exact numeric quantities;
broader scopes, selectors or traffic rules fail. A zero exit cannot replace the
record. A nonzero exit with all actual postconditions can complete. A definite
no-child spawn failure plus fresh absence can record failed; other postdispatch
ambiguity remains unknown. Lost terminal/release acknowledgements permit exact
same-owner readback, never a replayed write or clearing the blocked state.

Unit tests use an explicitly modeled API and Helm boundary. They exercise
receipt ordering, missing/pending records, current authority loss, altered specs,
cancellation, lost acknowledgements, immutable carriers and chart closure. These
include authority changes during submission, resource observation and the final
release response, and an expired deadline during process output-file setup.
Consumer tests execute the shared full-plan predicates, schema, values and chart
checks with explicitly modeled upstream verifier results. They retain other
units' dependencies and postconditions and verify exact original-input forwarding.
These tests do not establish original-signature admission, an installed deployment
consumer, native target mutation, or a complete W-01-C2 slice. Native acceptance
requires separately declared target/lifecycle review and scheduling.

The separate integration test accepts an explicitly pinned Helm executable and
digest. It runs exactly two metadata probes and one offline render through the
retained process owner, checks all fourteen resource identities and specs, and
checks that each owned process group is absent. It supplies no Kubernetes client,
credentials or target and provides no actual-install evidence.

`test_foundation_apply_original_inputs.py` separately composes the real original
verifiers with the offline Helm checks. Its fixture uses independent real
configuration and release signatures, all selected artifact and evidence bytes,
the complete first-install plan, and the current ordinary application's packaged
runtime lock. No verifier result or schema-resource fallback is substituted.
The test retains its exact public synthetic originals, binds every payload and
evidence file, and exercises changed signatures, a non-foundation payload,
missing evidence, another unit's dependencies and an independent target mismatch.
Only the successful chain proceeds to two metadata probes and one render.

These inputs demonstrate integrity composition, not release qualification. The
non-foundation artifacts and evidence are synthetic, compatibility gates remain
`deployment_required`, and the existing verifier does not retrieve a merged
review or grant production approval. This test supplies no Kubernetes client or
credentials and does not run installation, coordination or resource observation.
Running it requires an explicitly supplied current ordinary wheel and pinned
Cosign/Helm executables; an extracted wheel over verified dependencies establishes
only that consumer profile, not a fresh installed application environment.

Version-sensitive behavior was checked against Helm 4.3.2's
[install command](https://github.com/helm/helm/blob/v4.3.2/pkg/cmd/install.go),
[install action](https://github.com/helm/helm/blob/v4.3.2/pkg/action/install.go),
[Secret driver](https://github.com/helm/helm/blob/v4.3.2/pkg/storage/driver/secrets.go)
and [release encoding](https://github.com/helm/helm/blob/v4.3.2/pkg/storage/driver/util.go),
and the Kubernetes [kubeconfig schema](https://kubernetes.io/docs/reference/config-api/kubeconfig.v1/).
Helm's successful install return can precede a failed final record persistence;
the independent Secret read is therefore required.
