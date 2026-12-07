# Protected installation intent consumer

The private deployment lifecycle reserves one nonsecret installation intent
through authenticated Git smart HTTPS, with an external conditional dispatch
witness. This is a prerequisite under S024/W02-C3/P43 and
[FEAT-017](../design.md#feat-017-whole-system-installation-and-upgrade-contract).
Combined installation and configuration-origin admission still refuse. There is
no public command or reset operation. The private
[original-state issuer](installation-issuer.md) supplies genuine original custody
under the separately entrusted installation custodian. A reservation
observation never authorizes initialization, journal genesis, enrollment,
activation or public opening.

## Original custody and fixed recovery location

The installation issuer supplies a canonical, owner-only directory with
the original `<target-key>.json` record and `<target-key>.lock` file. The target
key is SHA256 of canonical `[cluster_uid, release_namespace, release_name]`.
The original cluster-domain identity must be independently selected and observed.
The [target observer](installation-target.md) uses the original `kube-system`
Namespace UID under the selected installation-domain convention; it does not prove
physical uniqueness, clone exclusion or bootstrap approval. A context name, API
alias or generated request identifier is insufficient. Installation
and operation UUIDs, original UTC timestamp, source/release/configuration
digests, Helm/Flux owner and recovery references are immutable associations.

The canonical local format is `aep.installation-reservation.v3`. Its closed
`witness` location contains `storage_binding_id`, `endpoint_url`, `region`,
`bucket`, `namespace` and `ca_sha256`. The actual concrete `JournalStorage`
binding and pinned CA must match before network I/O. Earlier records are
rejected; there is no automatic migration or inferred recovery destination.
The closed local transport also requires `ca_sha256`. The actual Git owner
checks that digest against the exact captured CA bytes before any Git process or
network use; checking an earlier read of the same pathname is insufficient.
`reserve_intent` requires an `InstallationWitness` owner, with no optional
local-only path.

The external key is the fixed namespace, `/installation_reservations/` and the
installation-domain key. The original custodian must independently fix and qualify
that recovery location. Changing deployment IDs, configuration, credentials,
bucket or prefix cannot establish another legitimate uniqueness domain.
Protected file ownership and a private constructor alone do not establish this
authorization or prevent a privileged owner from replacing the binding.

The local record also binds its custody directory, HTTPS repository/ref/inventory
prefix, original expected commit, protected credential/CA paths and trusted Git
toolchain. The external record binds the complete nonsecret intent, repository,
expected parent, deterministic candidate and recovery location. Local directory
and credential-file paths are excluded so separate hosts can reconcile the same
command. Credential values never enter external records or diagnostics.

The inventory prefix must remain outside Flux-applied paths. The original issuer
checks that association against verified configuration and the custodian's pins;
runtime repository credentials do not confer installation authority.
The issuer selects a dedicated original inventory ref, distinct from the reviewed
source ref, with the reviewed merge as its initial expected head. Publishing
inventory must not invalidate that original source review. The custodian owns
the concrete destination association; Git content identity alone does not prove
a mapping from a hosted provider's repository ID to a Git URL.

## One dispatch across hosts and restored copies

Filesystem locking and atomic, fsynced local transitions remain required.
The external record adds a monotonic prepared/dispatched/observed history.

| Local phase | Permitted behavior |
| --- | --- |
| `bound` | Reconstruct the candidate; persist prepared before attempting create-only external custody. |
| `prepared` | Reconcile existing exact custody; never recreate missing evidence. |
| `dispatched` | Observe the original effect; never regain permission to push. |
| `observed` | Independently recheck both records; uncertainty does not authorize replay. |

Only the invocation that moves local bound state to prepared may attempt the
initial `If-None-Match: *` write. A crash between those actions can strand the
attempt. Existing contradictory custody refuses; an exact existing witness can
be reconciled without replacing it.

Before requesting the external prepared-to-dispatched transition, persist the
local dispatched marker. Only the invocation receiving a fresh successful
`If-Match` response for that transition may perform one Git push. Reading an
existing dispatched record, retaining its success response on disk, or restoring
a local snapshot cannot authorize another send.

A lost conditional-write response, cancellation, failed local marker or crash
after the transition may consume automatic sending without a push. This
availability cost is deliberate. An absent commit never authorizes takeover or
retry. A delayed original winner may still send later; recovery must establish
its quiescence before considering a replacement.

After independent Git observation, the consumer may conditionally advance the
external record to observed. Returning observed requires matching external
evidence and the actual original commit. A matching witness alone is insufficient.

## Exact Git observation

Use a fresh private bare SHA-1 repository with a closed environment and no
checkout. Construct one deterministic commit with the original expected head as
its sole parent. Author/committer identities, timestamp/timezone, message,
encoding, canonical record and `100644` mode remain fixed. The original tree
must not already contain the target record or a non-tree ancestor.

Push with `--atomic` and explicit `--force-with-lease=ref:expected`. A bare lease
or generic REST non-fast-forward update is insufficient. Confirmation requires
reconstruction of the exact candidate, its presence in current bounded history,
and an unchanged inventory record throughout later history. Copied content,
rewritten history, changed-then-restored records or exhausted history remain
unknown. A successful push response alone proves none of these postconditions.

The result remains observed, conflict before dispatch, or unknown; unavailable
original inputs raise a fixed diagnostic. These are observations, never reusable
installation authority tokens.

## Storage and cleanup boundaries

Reuse the journal's bounded authenticated SDK child owner, pinned HTTPS trust,
explicit credentials, finite operations and non-null version IDs. Verify exact
version bytes. Treat ETags as opaque condition tokens, not hashes. There is no
DELETE, LIST, unconditional write, automatic resend or ambient credential
fallback in the product witness.

A stale GET cannot grant dispatch by itself: the transition must succeed against
the current condition token. This requires atomic conditional writes and intact
independent custody. Distinct phase contents prevent protocol ABA. Versioning
does not prevent privileged deletion, lifecycle expiration, bucket replacement
or rewind; those require independently qualified administrative and retention
boundaries. Do not infer them from local file modes or a bucket versioning read.

The witness retains cleanup ownership of its actual storage children. The Git
owner retains its process group and workspace. Cancellation must join both;
unknown cleanup remains owned and cannot become a successful reservation result.
The host must separately bound aggregate workspace storage.

## Verification limits

The native test plan combines actual authenticated TLS Git with the existing
pinned MinIO image, enabled versioning and a forwarding HTTPS fixture. The store
performs authentication and conditional updates. Declared fault injections may
drop responses, delay a winner or return a stale observation; retain those trials
separately from ordinary execution.

Verify exact versions, Git ancestry and actual push counts across two independent
local custody directories, contradictory bindings, conditional conflicts, lost
replies, crash boundaries and restored local plus Git state. Independently verify
owned processes, listeners, containers and temporary resources are gone after
cleanup. Passing local tests does not qualify Nebius, original installation
issuance, recovery opening, Kubernetes delivery or complete S024.

## Provider evidence

The official Nebius documentation supports conditional PutObject operations for
regular buckets. Filesystem bucket conditions are best-effort and unsuitable
here. Enabled versioning supplies object versions, not WORM; Object Lock and
Legal Hold are unsupported. Enabling versioning on an existing bucket can require
propagation time, so configuration acceptance alone is insufficient for admission.

Reviewed 2026-12-06 through Nebius documentation tools, with official-domain
Tavily retrieval for remaining gaps:

- [S3 compatibility and conditional headers](https://docs.nebius.com/object-storage/interfaces/s3-api-compatibility)
- [Object versioning and propagation](https://docs.nebius.com/object-storage/buckets/versioning)
- [Supported role actions](https://docs.nebius.com/object-storage/supported-actions)
- [Bucket policies](https://docs.nebius.com/object-storage/buckets/bucket-policy)

No explicit provider guarantee of strong GET/LIST consistency was established.
Do not import AWS guarantees. The deployed regular bucket's atomic conditions,
effective permissions, deletion separation and retention remain qualification
requirements. The existing Git mechanism uses
[explicit push leases](https://git-scm.com/docs/git-push) and the
[smart HTTP protocol](https://git-scm.com/docs/git-http-backend).
