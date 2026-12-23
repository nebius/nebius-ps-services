# Original installation reservation issuer

The private deployment lifecycle joins original custodian approval to actual
signed inputs, repository review and existing target observations, then creates
the canonical reservation state and invokes its existing consumer. This work is
part of S024/W02-C3/P43 and
[FEAT-017](../design.md#feat-017-whole-system-installation-and-upgrade-contract).
Combined installation and public configuration-origin admission remain closed.

## Original authority and its custody

The existing out-of-cluster installation/recovery custodian is the explicitly
trusted platform role for original approval. It provisions the original authority
artifact before running the product and independently retains it outside the
cluster. The installation environment selects that original; candidate fields
and runtime credentials do not select a different authority file.

The original pins the complete uniqueness key: the original cluster-domain UID,
release namespace and release name. It also fixes API/CA and original system and
control Namespace UIDs, exact initial candidate and trust/review input digests,
stable installation and operation identities, original timestamp, repository/ref
and inventory prefix, and the independent dispatch-witness location. Repeated
invocations use those same identities. Another host needs the same retained
original, with its own protected credential references for that exact command.

The product neither provisions nor rotates this trust root. Missing, partial or
conflicting originals fail closed; a missing file does not mean fresh installation.
File modes establish custody only. Out-of-band replacement of the trusted root
is outside product authorization and guarantees. Administrative protection and
independent retention must be qualified separately, including recovery without
the original cluster. Credential possession and a reviewed candidate alone do
not establish original installation authority.

The private `issue_installation_intent` operation receives the independently
selected `environment_root` and an empty private verification workspace, together
with the original input carriers, Kubernetes runtime, concrete witness owner and
cancellation event. It reads fixed `original-authority.json` and `transport.json`
filenames. There is no selectable authority-file argument or public HTTP/CLI
enrollment path.

The canonical authority format is `aep.installation-original-authority.v1` with
closed `intent`, `repository`, `expected_head`, `witness`, `target`, `input_sha256`
and `git_ca_sha256` fields. The first four use the existing reservation shapes.
`target` fixes API origin, CA digest and the two Namespace pins. The immutable
authority has no observation expiry: the product creates a fresh bounded target
expectation immediately before each read. `input_sha256` contains the complete
sorted nonsecret input-digest pairs. The separate transport file contains only
the existing four protected Git toolchain/CA/credential path fields; paths may
differ across hosts, while the approved command and actual CA pin must agree.
The issuer adds the original `git_ca_sha256` as required `transport.ca_sha256`
in durable v3 reservation state. The actual Git owner verifies the exact CA bytes
it captures against that pin before starting a process or network operation.

## Verification before issuance

Check the complete credential-free original-input digest set before invoking
network or signature owners. This includes signing trust, review selectors and
the pinned verifier. Credential values remain transient and are never recorded.
Invoke the actual [reviewed-original owner](installation-originals.md), retaining
its signature, composition and remote-review checks. Invoke the actual
[target observer](installation-target.md) with the original API, CA and Namespace
pins. Neither caller-constructed observations nor an approval boolean are inputs.

Join the verified profile, plan and selected release, observed review source,
original target, repository and concrete witness location to the original
approval. Derive source, release and configuration associations from the existing
owners. Reject an inventory prefix equal to, above or below an applicable
configuration path; it cannot be Flux-applied configuration. A different release
tuple, candidate, recovery bucket or prefix cannot select another uniqueness
domain. No candidate-controlled schema addition creates installation authority.

Inventory uses a dedicated custodian-pinned ref distinct from the reviewed source
ref. Its initial expected head equals the actual reviewed merge and signed
configuration revision. Inventory publication can then advance without changing
the source branch required by review revalidation. The custodian explicitly owns
the concrete Git URL/ref association with the reviewed repository identity;
finding the commit at that URL does not independently prove that mapping.

## Durable reservation and reconciliation

Create canonical `aep.installation-reservation.v3` bound state only
after successful joins. Use exclusive publication, stable original IDs, protected
local transport references, lock ownership and fsync ordering. Existing matching
state retains its current phase; conflicting or interrupted publication remains
unresolved rather than being overwritten. Do not mint new IDs, reset phases or
infer a new installation from local absence.
Reject earlier state formats; there is no migration or unpinned transport path.

The [reservation consumer](installation-intent.md) owns the subsequent external
conditional writes and exact-head Git operation. Only its fresh dispatch CAS
permits a send. Restoring a local snapshot, reading an existing successful record
or losing a response cannot regain that permission. The original external
location is independent of candidate profile and credential choices. Cancellation
retains ownership of real verification, client, Git and storage work until cleanup
is established; uncertain cleanup cannot produce a successful result.

Target expiry bounds its read observations and admission to state publication
and reservation start. It does not establish continuously current Kubernetes
state throughout later Git-only work. The result reports the reservation outcome;
later Kubernetes initialization must reobserve and admit its own target effects.

## Qualification boundary

Native fixtures may provision a synthetic original custodian artifact as declared
setup, but must let the product create reservation state and perform the Git and
storage transitions. Independently observe inventory, object versions, dispatch
counts and resource cleanup. Keep ordinary trials separate from injected loss,
delay, cancellation and restored-state cases. Replay the frozen candidate from
its installed package, retaining failed evidence and exact source identity.

These component checks do not qualify a real custodian, hosted review provider,
Nebius storage or live installation. The issuer creates no database anchor,
journal pin/genesis, InstallationLocator, enrollment or public opening. Those
owners and independent recovery qualification remain unfinished.
