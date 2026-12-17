# Platform inspection and guarded helper

Use Python 3.11+ on macOS or Linux. The helper uses only the standard library,
never installs packages, runs no network calls and does not prune managed caches.
Missing Python or safety capabilities hold raw-artifact cleanup. Never substitute
an ad-hoc `rm`, `find -delete` or unguarded recursive deletion.

## Inspection

Use `scripts/diskspace.py space ABSOLUTE_PATH` to measure that filesystem's
unprivileged available bytes and available inodes. The warning uses 50 decimal
GB; display units explicitly. Use `inventory ABSOLUTE_DIRECTORY --top 10` for
a bounded metadata-only ranking. It does not follow symlinks or descend mounts.
Scans cap at 200,000 entries, depth 64 and 120 seconds; partial coverage never
becomes proof of safe removal. Expand only relevant large user-owned roots.
Hard-linked entries count once per scan; shared filesystem extents can still
make allocated estimates exceed recoverable space.

Resolve `/tmp` on the actual host. On macOS, do not treat a `TMPDIR` inside
`/private/var` as a cleanup allowance. On Linux, distinguish the user's home/XDG
caches from system stores; inspect mount tables for bind mounts, not only device
numbers. Unsupported platforms, containers whose host scope is unknown, remote
Docker endpoints and missing visibility remain report-only for affected data.

## Plain-artifact helper protocol

Protection has three separate roles. Credentials, configuration, application data,
browser profiles and runtime resources are protected subtrees/files. Agent homes
and XDG state roots are protected containers: the root cannot be removed, but exact
eligible completed artifacts below it retain their existing retirement route.
All `~/Library` remains excluded from raw artifact deletion, including caches.

The helper preserves default paths as well as selected overrides. It validates
XDG config/data/state/runtime/cache roots; agent homes; GNUPGHOME, DOCKER_CONFIG,
DOCKER_CERT_PATH, AZURE_CONFIG_DIR, CLOUDSDK_CONFIG; AWS configuration/credential
files, GOOGLE_APPLICATION_CREDENTIALS and the platform-delimited KUBECONFIG list.
Model locations HF_HOME, HF_HUB_CACHE, HF_DATASETS_CACHE and TORCH_HOME stay
protected. Configured command-line paths and other application-specific locations
still require caller discovery and repeated `--protect` arguments. Never execute
configuration or dump credential contents during discovery.

Unset/empty XDG roots use their documented defaults; runtime has no invented
default. Relative, dot-component, linked or inaccessible protection paths hold
mutation. Validate defaults too: a linked `.ssh` must not leave its destination
unprotected. File overrides are validated as files, not opened as directories;
nonexistent paths remain protected after validation of existing ancestors.
Overlap checks also compare no-follow filesystem identities: alternate case or
Unicode spellings cannot bypass protections on insensitive filesystems, while
distinct paths remain distinct on sensitive filesystems. Mount guards apply the
same identity check to alternate spellings. Reserved secret/summary names are
matched conservatively without case distinctions.

These are private helper actions, not public skill flags. They do not determine
semantic safety. Before preparing a candidate, finish the cleanup-policy checks
and maintain owner-level quiescence for the whole removal. Include every
discovered protected path, especially custom agent homes and active project
dependencies. Missing owner/dependency evidence means do not call `retire`.

1. Run `prepare --scope ABSOLUTE_OWNED_PARENT --target ABSOLUTE_CHILD` with
   repeated `--protect ABSOLUTE_PATH` arguments. The scope must be a safe owned
   descendant of the user's home or canonical `/tmp`, not either root itself.
   Target is one strict descendant directory. This action is read-only. The
   schema-v2 snapshot binds the complete normalized protection context; old
   snapshots or changed protection settings require fresh preparation.
2. Capture its JSON snapshot in memory or small owner-only private scratch.
   It binds target identity, complete metadata fingerprint, mounts and protected
   paths. It expires after ten minutes. Fingerprints are metadata checks, not
   content-preservation proofs or authorization tokens.
3. Supply `retire` a JSON object on stdin with `snapshot` and `evidence`.
   Evidence has exactly `classification: AUTO_ELIGIBLE`, plus nonempty strings
   `owner`, `disposition`, `dependencies` and `quiescence`. Each string records
   concrete observed evidence and its source, not a generic assertion. The
   helper validates shape only; the agent remains accountable for its truth.
4. The helper freshly scans before effects, rejects changed identity/tree/mounts,
   pins ancestor directory descriptors without following symlinks, and checks
   each entry immediately before removal. Leaf symlinks are unlinked without
   following their targets. Mount checks include same-device Linux bind mounts.
   Owner-level quiescence remains essential; metadata checks cannot reserve a
   filesystem against a privileged or uncooperative writer.
5. SIGINT/SIGTERM cancellation reports completed removals and a non-success
   status. `effects_uncertain` marks an attempted but unacknowledged effect;
   `removed_entries` is then a confirmed lower bound, not the total.
   Uncatchable termination requires fresh inspection; never infer zero
   effects from a missing receipt.
6. Exit 0 means the requested helper action completed. Exit 2 means refused or
   partial; inspect `status` and `removed_entries`, stop the affected batch and
   re-inventory. No rollback or all-or-nothing deletion is claimed.

Only AUTO_ELIGIBLE plain artifacts use this helper. Unique approved backups,
Git/worktrees and managed tool data retain their owner-controlled operation.
The helper refuses root execution, system storage, protected-path overlaps,
embedded Git metadata, summaries, likely secret files, lock files, special files,
foreign ownership and shared-writable entries. These refusals are not invitations
to bypass it with another deletion mechanism.

## Native cache path preflight

Use `check-cache-path ABSOLUTE_CACHE --protect ABSOLUTE_DEPENDENCY` with every
discovered protection before a native package-cache effect. This private action
is read-only and executes no package manager. Check the actual affected cache
subtree, not an unrelated parent: npm verification targets `_cacache`, while
installed `_npx` runtimes remain protected. Never invent a host path for Docker
objects or apply this filesystem action to their shared backing store.

`path_preconditions_pass` means only that the observed path passed normalization,
protection-overlap, owner/mode, link, Git and mount checks. It does not inspect
all contents, prove unused status, establish quiescence or authorize deletion.
Recheck immediately before the native effect and maintain owner quiescence.
Cache overlap with agent/state roots or persistent data refuses even when exact
completed-artifact retirement elsewhere within those containers is permitted.
Do not reroute a refusal through `prepare`/`retire` or raw deletion.

Ordinary native caches under `~/Library/Caches` may pass this preflight; raw
artifact deletion under `~/Library` still refuses. System paths, protected
application containers and unresolved aliases remain held. The helper never
follows links during deletion or rewrites protection settings to make progress.

## Verification and limitations

Observe the same filesystem before and after each batch. Docker may reclaim
host blocks later; shared blocks, sparse files and concurrent writes affect the
observed difference. Do not claim all allocation estimates were recovered.
Check protected configured consumers without restarting or executing them.

Linux uses `/proc/self/mountinfo`; macOS uses the native mount inventory.
Ambiguous or incomplete mount parsing refuses removal. Test native filesystem
behavior on each platform independently; parser fixtures alone are not native
platform qualification. Keep reports/fixtures outside real cleanup targets.

Sources: [Python filesystem statistics and descriptor operations](https://docs.python.org/3/library/os.html),
[Linux mount information](https://www.kernel.org/doc/Documentation/filesystems/proc.txt),
[Apple mount implementation](https://github.com/apple-oss-distributions/diskdev_cmds).
