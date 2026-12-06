# Protected installation intent consumer

The private deployment lifecycle can reserve one nonsecret installation intent
through authenticated Git smart HTTPS. This is the reservation **consumer** in
[FEAT-017](../design.md#feat-017-whole-system-installation-and-upgrade-contract),
under S024/W02-C3/P43. Combined installation and configuration-origin admission
still refuse. There is no public command, route, original-state issuer or reset
operation. A reservation observation does not authorize initialization, journal
genesis, enrollment, activation or public opening.

## Original custody

The future installation owner must supply a canonical, owner-only directory
containing the original `<target-key>.json` record and `<target-key>.lock` file.
The key is SHA256 of canonical `[cluster_uid, release_namespace, release_name]`.
The cluster identity must be independently established and immutable; a context
name, API alias or generated request identifier is insufficient. The remaining
target identities, installation/operation UUIDs, original UTC timestamp,
source/release/configuration digests, Helm/Flux owner and recovery references are
immutable record associations. They cannot create another target key.

The closed record binds its canonical custody directory, HTTPS repository,
branch ref, inventory prefix, expected original commit, dedicated credential and
CA file paths, and trusted Git toolchain paths. Credential files contain one
Basic-auth username/password pair; they and the CA use protected bounded reads.
No credentials are stored in Git, returned observations, arguments or diagnostics.
The inventory prefix must be outside all Flux-applied paths; the future compiled
bootstrap owner must establish that association. Do not reuse task publication
credentials or infer installation permission from runtime RepositoryBinding.

Missing state always refuses, including after directory recreation. Path binding
rejects a copy at another location. Locking and compare-before-replace protect
supported concurrent users of the original custody location. Atomic replacement
and file/directory fsync retain monotonic phases:

| Phase | Permitted next action |
| --- | --- |
| `bound` | Reconcile exact expected head and construct the deterministic candidate. |
| `prepared` | Verify the same candidate and durably record dispatch. |
| `dispatched` | Independently read back; never push again. |
| `observed` | Fresh readback only; return unknown if continuity cannot be established. |

Filesystem ownership does not detect restoring a valid older snapshot, protect
against the privileged owner, or serialize independently duplicated stores.
Genuine issuance, one canonical target association across hosts, independently
retained evidence and anti-rollback recovery custody remain prerequisites. This
module introduces no parallel runtime authority registry.

## Exact reservation and reconciliation

Use a fresh private bare SHA-1 repository, with no checkout. Construct one commit
whose sole parent is the original expected head. Its author/committer identities,
timestamp/timezone, message, encoding, JSON and `100644` record mode are fixed.
The original tree must not contain the target record or a non-tree ancestor.
Only the one inventory path is added. Push the exact candidate with `--atomic`
and explicit `--force-with-lease=ref:expected`; neither a bare lease nor generic
REST non-fast-forward behavior establishes this compare-and-set condition.

The dispatch marker is durable before starting the one push. A crash before
the child starts can therefore leave an unavailable attempt; availability never
justifies resending. A lost reply, cancellation or timeout resumes the original
operation through readback. A successful push response alone is insufficient.
Confirmation requires reconstruction of the original candidate, its presence in
the current branch history and the unchanged exact record throughout bounded
later history. Copied content, a rewritten branch, changed-then-restored records
or exhausted history never prove continuity. Complex merges that cannot preserve
that evidence conservatively remain unknown.

The result is only `observed`, `conflict` before dispatch, or `unknown`; malformed
or unavailable original inputs raise a fixed diagnostic. These are observations,
not permanent authority tokens or installation-birth receipts.

## Process and resource boundary

The child environment excludes ambient Git configuration, hooks, templates,
credential helpers, proxies, prompts, redirects, replacement objects, lazy
fetching, submodules and non-HTTPS transports. The explicit CA verifies TLS.
The deployment owner must qualify the complete installed Git toolchain, including
HTTP helpers and libraries; a main-binary digest alone would be insufficient.

Each child has a 25-second result-admission deadline, within a 90-second call,
256 KiB combined output limit and 256 MiB per-file POSIX limit. Fetch/observation
history is capped at 256 commits. Trusted children share one owned process group;
cancellation and failures join cleanup before deleting their workspace. Uncertain
cleanup raises `GitCleanupPending` with the exact owner retained for cleanup-only
retry. Inconclusive process-group probes remain unknown and are reconciled
within the original cleanup budget; only observed absence plus a reaped child
releases custody. Signal-delivery denial never counts as cleanup. Async callers
must join the blocking owner, not abandon its thread.
Spawn/kernel operations are not physically deadline-bounded. Aggregate storage,
memory and process containment remain lifecycle-host prerequisites; per-file
limits and sampling are not quotas. No automatic retry widens any bound.

## Qualification

The native fixture uses authenticated TLS and actual `git-http-backend`. Its
synthetic preexisting original record is an explicit fixture prerequisite, not
proof of a product-issued bootstrap. Product code constructs and publishes the
intent; independent native Git reads verify parent, tree, record and branch.
The concurrent trial advertises the same original head to two writers and lets
the real server arbitrate both pushes. Lost-response injection occurs only after
the server has completed its real reference update. Later-history mutations are
declared fault/other-writer setup, never substituted installation behavior.

Focused tests cover exact replay, stale/concurrent updates, lost responses,
cancellation, missing/copied/modified state, transport refusal, later history,
process output/file/deadline bounds and descendant cleanup. Existing combined
installation refusal tests remain part of the gate. These tests qualify the
consumer on the tested host/toolchain, not customer Git protection policy,
cross-host issuance, original recovery, Kubernetes delivery or complete S024.

Official mechanism references: [explicit Git push leases](https://git-scm.com/docs/git-push),
[Git configuration](https://git-scm.com/docs/git-config), and
[smart HTTP backend](https://git-scm.com/docs/git-http-backend).
