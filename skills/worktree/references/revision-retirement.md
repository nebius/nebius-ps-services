# Superseded Revision Candidate Retirement

This is an automatic private Worktree transition, not another public command.
It applies to exact unmerged workers superseded by sealed design, test or
[mechanical validation](validation-revision.md)
revisions. Cancellation and generic retained recovery keep their existing owners.

An explicitly admitted current-contract generation has a separate preservation
owner. It verifies either the generation's stopped-writer reconciliation or an
integrated failed wave's admitted result, termination and corrective resolution.
The immutable generation intent and candidate snapshot identify the exact worker;
no sealed revision or successful historical result is invented. Current native
ownership, released runtime leases, quiescent writers and validators, exact Git
identity and bounded protected fingerprints are mandatory. Replay rechecks those
bindings and rejects drift. This path retains the physical checkout and branch,
keeps their capacity charged and qualifies preservation for ordinary delivery.
It grants no archive, deletion or acceptance authority.

Revision preparation publishes immutable native termination and reconciliation
proof, then releases only the stopped workers' shared scheduler slots. It rotates
the superseded wave's fairness turn. Existing checkout reservations remain held.
Failed candidates remain in place while the revision is pending and being sealed.

The next `wave-prepare`, after a reviewed replacement plan establishes a fresh
basis, archives eligible candidates or qualifies protected retention before
reserving replacement worktrees. The
owner requires exact assignment, retention, termination, sealed revision, current
coordinator and Git identities, quiescent writers/validators and released runtime
leases. No caller supplies an arbitrary cleanup path.

For an exact sealed TEST revision with a fresh current basis, the owner reuses
the test revision isolation guard before any archive effect. Independent assigned
or running peer tasks and their owned evaluators/leases may continue only with
disjoint frozen claims, exact checkout/ref ownership and unchanged shared inputs.
A historical helper adoption does not perform another helper change during
retirement. Actual helper-changing prepare/seal and non-TEST retirement retain
their global barriers. Unknown ownership, overlapping claims, shared evaluators
and renewed target writers or leases fail closed.

Partial archive replay reserves the target's logical path and branch when
checking peers even after physical removal. Absence is accepted only through the
existing exact verified archive and publication receipts; path or ref absence
alone grants no cleanup or capacity release. The next normal `wave-prepare`
rechecks these proofs before allocating replacement work.

## Private Recovery Evidence

Each assignment has an owner-private directory under
`execution/<execution>/retired-workers/<assignment-digest>/`:

- `snapshot.json`: immutable `workflow/revision-candidate-archive-v1` containing
  exact identity bindings, every working-tree file including ignored/untracked
  bytes, modes, empty directories and symlink text, raw Git index, staged and
  resolve-undo blob objects, binary staged patch and a self-contained branch
  bundle. Binary payloads use base64.
- `archived.json`: immutable `workflow/revision-candidate-archived-v1` binding
  the complete snapshot's SHA-256 after readback and fresh candidate comparison.
- `retired.json`: immutable `workflow/revision-candidate-retired-v1` binding
  the archive receipt after exact path, Git registration and ref absence.
- `retained.json`: alternative immutable `workflow/revision-candidate-retained-v1`
  for an otherwise safe candidate whose sensitive content or size prevents
  copying. It binds the same identity, revision and termination to digest-only
  fingerprints and the `protected-retained` disposition. It never coexists with
  ordinary published archive evidence or permits resource release by itself.

Directories are private and artifacts have mode `0600`. A candidate is bounded
to 10,000 entries and 64 MiB of regular-file content; Git captures are bounded
to 64 MiB each and 120 seconds, and the serialized snapshot to 192 MiB. Sensitive
material or these copy limits select protected retention only after separate
complete ownership and fingerprint checks. Split/unmerged indexes, gitlinks,
nested repositories, special files, hardlinks, unknown ownership and content
drift stop both dispositions without discarding the candidate.
Symlink targets are recorded without following or extracting them.

Protected retention streams all working-tree bytes, including ignored dependency
trees, plus the raw index; fingerprints bind entry identity, modes, names and
symlink text without persisting their contents. Indexed and resolve-undo objects
are streamed from the original Git database and verified against their object
identities and independent content fingerprints. The original owner worktree lock
must remain present and unchanged. Observation is limited to 100,000 entries,
4 GiB of file/index/blob-stream bytes, a 16 MiB metadata capture and a 120-second
fingerprint deadline; Git subprocesses
also have their existing 120-second bound. Two equal observations precede the
immutable receipt. Replay requires the exact checkout, branch, index and fresh
fingerprints. Exceeding observation limits remains unresolved; it never creates
partial fingerprint evidence. No cache cleanup or copied candidate is implied.

This disposition depends on the original checkout and common Git object database,
unlike the self-contained archive. Their physical worktree claim remains charged.
Inventory, replacement promotion, commit revalidation and next-feature admission
accept only freshly verified protected diagnostics, with capacity available.
Wave completion publishes that inventory at the integrated checkpoint, before
environment recovery or sealing; promotion verifies it again. Empty or altered
inventory cannot hide a retained candidate.
Cleanup remains pending, and final resource release keeps its existing barrier.

Successful wave completion performs this fresh full proof outside the project
transition lock while retaining the selected execution lock. Private owner
observations bind every selected assignment and retention/successor record,
complete attempt membership, candidate descendants, index and recovery Git
metadata before and after that proof and at final publication. They preserve the
same ownership, path, descriptor, byte, entry and deadline bounds. Shared index
objects still require current byte verification; a recovery uses its existing
exclusive archive activity lock. No observation is persisted or independently
accepted as a content verdict, and no proof survives a new call or an effect.
An authenticated pre-intent orphan receives only a bounded complete identity
observation under the retirement owner's exclusion. It acquires no fabricated
intent, activity lock, data admission or recovery authority.

Final publication uses one-attempt project-lock acquisition and rechecks the
original coordinator, current execution basis, recorded wave, integration tip,
quiescence and resource predicates. Drift or contention retains the existing
done-wave/active-coordinator replay cut, without replaying effects in that call.
Every execution-lock acquisition under the project lock is also one-attempt,
so a contender cannot hold the project while waiting for this proof. Current
contract candidate reads and shared index-object checks still perform work in
the final project critical section. Failed-wave completion remains serialized.

The canonical worker-inventory traversal accepts an execution selection before
reading candidate content. Completion and promotion use that selection for their
own cleanup diagnostics; original and selected assignment identities must match
the traversed execution, wave and task. Each selected protected candidate still
receives its complete fresh proof, content and Git identity checks. This is not a
cache, admission decision or global integrity claim: corruption in an unrelated
candidate is reported by its owner or an unfiltered inventory, rather than by
another execution's cleanup. Run-wide cancellation and reconciliation retain the
unfiltered traversal and all outer, integration and runtime-lease records. Global
claim, overlap, capacity, quiescence and resource-release gates are unchanged.
Frozen local/shared capacity exhaustion reports `INCOMPLETE_RESOURCE_RETAINED`
instead of waiting for a stopped writer or silently increasing limits.

The branch bundle preserves history independently of later Git collection.
For authorized recovery, decode it into a protected location, clone its recorded
branch. Import each decoded index blob with `git hash-object -w --stdin` and
require the returned object ID to equal its recorded key before restoring the
raw index. This retains conflict resolve-undo state that a staged patch omits.
The binary staged patch separately describes changes relative to the saved HEAD.
The raw index preserves its recorded state; working-file payloads retain
the independent unstaged state. Review paths and symlink targets before any
recovery extraction. There is no automatic extraction or product-code import.

## Protected Diagnostic Successor

An explicit successor may replace eligible `sensitive_content` in-place retention
after its source owner is qualified and activated. Current-contract history,
active/current workers, integrations and other retention reasons remain excluded.
Preserve the original `retained.json` bytes and all assignment, failure,
termination, revision and budget records. A separate immutable successor child
binds that original proof; it is never an ordinary archive receipt or donor.

The fixed same-run protected store permits sensitive recovery bytes only within
owned `0700` directories and exclusively created single-link `0600` files, with
no symlink traversal. Names, link targets and contents remain inside protected
payloads; diagnostics expose opaque identities and bounded categories. This is
filesystem access protection, not encryption or cross-run sharing.

Capture all tracked, untracked and ignored bytes, modes, empty directories and
link text, raw index, binary staged patch, staged/resolve-undo/cache-tree object
closure and complete reachable HEAD history. Stream bounded data; reject unsafe
types, ownership drift, nested repositories, hardlinks, split/unmerged indexes
and unsupported sparse indexes. Initial capture limits include 100,000 combined
filesystem/Git-object entries, 4 GiB logical and stored data, and 16 MiB metadata.
No dependency or cache omission is allowed merely to fit a bound.

The owner journals a reserved attempt before synchronous preparation, which
creates only its private child, activity lock and immutable intent. Journal the
returned intent before data effects. Bind the exact lock device/inode; capture
and recovery acquire that existing lock without blocking and pass its descriptor
to every actual Git writer. Missing, replaced or busy locks deny new effects.
Observing the same lock proves participating writers are quiescent only at that
observation; ordinary ownership fences remain required.

Record an exclusive started marker before data writes. Replay never repeats
started data writes: independently rederive complete bytes/objects against the
still-current retained source or the journaled trusted capture and exact recovery
intent. An identical terminal proof may be returned; only complete rederivation
permits exclusive publication of a missing terminal. Read-only observation never
publishes. Corruption and conflicts fail closed; missing artifacts after a
journaled complete proof cannot become a partial attempt.

Retain genuine partial attempts byte-for-byte. A fresh identity requires owner
recorded exact prior quiescence, unchanged history/budgets and storage admission.
An unjournaled preparation child is a counted orphan, not a source of trusted
lock identity. Only replay under the existing trusted owner transition lock,
with preparation restricted to synchronous in-process work, permits a new ID;
otherwise retain and deny. Ceilings are eight reserved attempts, 32 GiB logical
and allocated retained bytes, and 800,000 entries including metadata, successful
copies, partials and orphans. Reserve room for all remaining mandatory healthy
phases; stricter host/run policy still applies. These are storage ceilings,
not a renewed repair allowance or physical disk reservation.

Under existing owner locks, verify exact revision/assignment/native termination,
released leases, validator quiescence, source fingerprint and Git identity.
Capture and independently recover into a new private Git database without
alternates or original-object dependencies. Execute no recovered code. Recheck
the original before publishing preservation. Locked removal additionally requires
the exact allocator-derived lock reason and unchanged retained lock fingerprint;
unknown or foreign locks remain protected. Remove only the bound checkout and
compare-delete its exact old-tip ref.

Recover independently again after removal. Verify archive, both recoveries and
path/ref/registration absence before idempotent physical-capacity release. Keep
the archive, both recoveries and every partial attempt; slot release does not
erase protected-store disk accounting. Pending successors remain charged even
after original path removal. Missing or corrupt proof never counts as release.
All retirement, isolation, inventory, cleanup, preparation and promotion readers
consume the same successor proof. Completed diagnostics expose no donor checkout.
Source tests alone establish neither installation nor live capacity release.

Each read traversal validates selected phase envelopes, then verifies every
completed attempt once through the canonical archive codec while checking its
history. The selected phase and attempt records must still agree before return.
Codec lock identities, independent recovery checks and before/after integrity
observations remain mandatory. A later read or a read after an owner effect
performs fresh verification; no proof is cached across operations.
Contention on an existing verified archive activity lock returns `WORKFLOW_BUSY`
without waiting or retrying. Missing or replaced locks and invalid archive or
recovery proofs remain `RETIREMENT_REQUIRED`; contention grants no authority.

Completed automatic-run readers may outlive removal of the managed outer checkout
only with the exact cleaned project identity, canonical durable delivery proof,
verified outer absence and the surviving source/common-Git identity. Use strictly
read-only lifecycle readers; verification must not create locks or change their
metadata. Mutation paths still require the live owner checkout and cannot use
this historical lookup. Missing reservations for active, nonautomatic or cancelled
runs remain a denial. Archive and recovery storage stays accounted separately.

## Removal And Replay

The owner rechecks archive integrity and candidate bytes before unlocking and
removing the exact archived dirty worktree. This narrowly scoped force removal
is allowed only after the recoverable archive is verified. Branch deletion uses
the recorded old tip and rejects another checkout of that ref. Only fresh absence
permits shared physical-capacity and outer-resource release.

Interrupted removal resumes from the same immutable archive; missing or changed
evidence, a replacement path/ref, or unresolved Git registration fails closed.
Completed replay verifies archive and absence without repeating release effects.
Promotion verifies the recorded retirement or protected disposition again.
Original assignments, failures,
termination observations, retention records and repair counters remain unchanged.
Historical replay verifies the termination already admitted by the exact sealed
revision and reconciliation digest, even after coordinator renewal. It never
relabels a prior observer as the current coordinator or admits a fresh observation
under historical authority. The current native coordinator still owns mutations.

Archives are diagnostic recovery evidence. They never satisfy task acceptance,
authorize copying an unadmitted implementation, or erase the original failed trial.

## Git Recovery Dependencies

[Git garbage collection](https://git-scm.com/docs/git-gc) retains indexed objects
and referenced commits. [Git object traversal](https://git-scm.com/docs/git-rev-list)
examines indexes across registered worktrees by default. Protected retention
depends on that existing repository state; it is not an independent backup.
Keep the checkout registration, owner lock, index, refs and common object database.
