# Publish Release

## Using this skill

1. Open the project you intend to release and confirm the intended version in
   its changelog. Use the tag format declared by its release workflow.
2. Enter `$skills:publish-release` with the intended tag when applicable; for
   example, `$skills:publish-release --tag example-v1.2.0`. Follow the
   release-preparation PR through review and protected merge.
3. Follow the release qualification and tag workflow. A completed publication
   reports the release URL and verification of the expected downloaded assets.

[Full workflow from branch to merge](https://github.com/nebius/nebius-ps-services/blob/main/skills/README.md#develop-a-change)

Publish a GitHub Release with one invocation. The skill commits current work,
pushes and merges its PR through repository protections, tags the verified merged
commit, and verifies the resulting release and assets.

This skill is the sole supported maintainer entry point for GitHub Releases.
In enrolled repositories, it and automatic post-merge intake use the same Actions
publisher, reservations and evidence gates. Project-local publisher scripts are
retired; setup must not recreate them. Unregistered projects require separate
enrollment and never fall back to local publication.

## Quick start

Run from the application project with Git/GitHub CLI authentication and the
installed `create-pr`, `commit`, `merge-pr` and Worktree guard owners available:

```text
$publish-release --tag 1.2.3
```

Or invoke `$publish-release` and answer the version question when no unambiguous
prepared version exists. Complete publication and waiting are the defaults.
The invocation includes all reviewed and validated current repository changes,
including sibling project changes, through repository-root staging.

The skill reuses your feature branch. Starting on the default branch creates a
release branch before committing. It creates missing release setup assets when
needed. GitHub Actions builds and uploads artifacts from the tagged commit.

## Approval and resume

Local review-pr runs before Actions approval: safe fixes use create-pr, followed by
fresh validation and review. merge-pr dispatches the protected broker, which
supplies routine Actions approval. Unsafe findings and human objections stop.

Additional required human or release-environment approvals use the remaining
eight-hour phase budget, with links and 15-second polling. There is no separate
ten-minute cutoff. Partial approvals and changing gates do not restart the clock;
repository protection remains authoritative.

After timeout or interruption:

```text
$publish-release --resume
$publish-release --resume --tag 1.2.3
```

A tag disambiguates multiple unfinished releases. Resume verifies GitHub state,
keeps completed work, and starts a fresh waiting attempt. It works across agent
sessions without replaying old commit grants. Timeouts leave the PR/workflow
intact; no local background publisher is left running.
If the default branch advances after the PR was bound, canonical synchronization
and a fresh review can reconcile the checkpoint to that exact repaired head before
merge. This preserves prior-head evidence and deadlines; unrelated drift still blocks.
If a maintainer already merged that canonical repair, explicit resume uses a
separate guarded recovery path. It verifies the original execution and merged
result before updating progress, without recreating a review or merge. The
registered execution must remain available; selected release-profile qualification
precedes tags, while unrelated CI and Pages remain background observations.

If a defect is found after merge but before tagging, an explicitly authorized
follow-up fix PR can become the release's successor. The checkpoint owner verifies
the original merge, the new PR's ownership, ancestry and fresh review, and absence
of tag/release or qualification effects. It archives the earlier selection and
keeps all deadlines. Protected merge and qualification then run for the successor.
Ordinary resume never changes the release selection implicitly.

PR readiness, merge settlement, post-merge verification and release execution each
have a separate 28,800-second (eight-hour) limit. The checkpoint retains verification
deadlines across repeated checks and CI reruns. Only explicit resume renews any
phase budget; upgrading installed skills does not change stored deadlines.
Failures, conflicting identities and missing assets produce precise blockers.
A queued PR, pushed tag or draft release is not a completed publication.
Direct asynchronous merge remains pending while the PR is open, even without a
queue entry. Removal from a previously observed external queue remains a blocker.

Repository discovery uses GitHub's canonical repository endpoint without a
trailing slash; nested release and workflow reads retain their resource paths.
Local qualification reads the selected repository's configured merge operator IDs
before authenticating broker evidence, then restores the caller's environment.
Missing or malformed configuration blocks qualification without dispatching work.

## Workflow and ownership

```text
publish-release
  -> prepare release content
  -> create-pr: review, validate, commit all work, synchronize, push, PR
  -> local review-pr: safe repairs, revalidation, exact-head/base attestation
  -> merge-pr: protected merge, resulting commit and CI verification
  -> isolated clone: annotated tag, runtime check, record exact object, push
  -> tag workflow: build and publish assets
  -> download / version / digest verification -> Published + release URL
```

The release uses the exact verified merge result, even if the default branch
advances afterward. An isolated clone leaves your working checkout and local tag
namespace intact. A private checkpoint stores progress and exact tag metadata;
it supplies no commit, merge or approval authority.

## Configuration and partial operations

Use `--project-dir`, `--tag-prefix`, package/import/build metadata and the existing
workflow to identify the target. The default merge method is squash. A required
merge queue stops for a maintainer. Branches are retained by default.

`--mode setup` prepares reusable assets; `--mode prep` ends at the pushed PR;
`--mode publish` continues an existing merged release. `--no-wait` returns a
pending checkpoint when work remains. See `SKILL.md` for the complete public
interface and [orchestration](references/orchestration.md) for private calls.

The runnable shell template now exposes content preparation, local tag creation,
exact-object push and wheel verification. It does not commit or publish branches;
those effects belong to the skill's canonical create-pr transaction. Existing
project copies in non-enrolled repositories require explicit regeneration to
adopt this contract. The template remains a private implementation resource;
do not generate a project-local publisher in an enrolled repository.

## Optional version synchronization

Projects can declare a content-only adapter in `.release-version.json` to prepare
related version fields from the version selected once by the release owner.
The project owns file formats; Python, SCM, npm and other release methods remain
supported. No contract means existing behavior. The session checks prepared and
reviewed metadata, then the exact merged source before tagging and resumed push.
See [the contract and example](references/version-contract.md).

Enrolled repositories retain their Actions coordinator; this local extension
does not run there. Public flags are unchanged. The private shell primitives
remain self-contained; adapter enforcement belongs to session orchestration.

## Validation commands

```bash
python3 -B -m unittest discover -s publish-release/scripts -p 'test*.py'
bash -n publish-release/scripts/publish-release-doer.sh
shellcheck publish-release/scripts/publish-release-doer.sh
```

Run from the skills catalog directory. Tests use disposable local Git remotes,
fake GitHub responses and a virtual clock. They do not publish a real release.
Native invocation and live publication evidence must be verified separately.

## Files

- `SKILL.md`: public workflow, authority, waiting and completion contract.
- `references/orchestration.md`: owner handoffs, exact helper calls and recovery.
- `scripts/release_session.py`: GitHub observation, deadlines and release recovery.
- `scripts/release_checkpoint.py`: private atomic checkpoints and locking.
- `scripts/release_reconcile.py`: guarded reconciliation of reviewed pre-merge repairs.
- `scripts/publish-release-doer.sh`: deterministic release primitives.
- `assets/`: changelog and aligned runnable helper templates.
- `scripts/test*.py`, `evals/`: executable and agent-evaluation coverage.

### Local checkout completion

The canonical commit transaction owns safe target checkout and outer completion.
See [the completion contract](../create-pr/references/checkout-completion.md) for
private review execution, parent create-only behavior, verified-result fast-forwards, resumed
work and publication-preserving policy. Merge, CI/Pages, local refs and deletion
are reported independently. No public skill flags are added.

## Workflow ownership and existing releases

Use `$github-workflows` for release YAML setup. In enrolled repositories,
validate and preserve the shared Actions publisher and build-only service
workflows; do not replace them with the standalone release template. Only
non-enrolled repositories use `project-name-release-publish.yml.template` and
this skill's local publication sequence. Preserve the exact workflow filename
and service asset contract in either profile.
Existing releases require trusted pre-publication hashes and downloaded-byte
verification. Missing or expired evidence is a reconciliation blocker, not a
reason to overwrite or recreate a release. The workflow must compare any
retained original manifest before a rebuilt retry can publish.

Private repaired-head reconciliation consumes canonical owner proof of branch,
cleanliness and prior-head ancestry under the review lock. It performs no separate
private Git calls that could bypass the review owner's inert-LFS policy.

## Enrolled repository automation

Shared Actions authority: enrolled repositories route laptop and hosted requests through one merge/release controller; PR lifetime waivers are durable policy, not labels. See the skill contract and sibling merge-pr automation-authority reference.

## Delivery waiting and optional UAT

Ordinary merge returns after confirmed merge and destination containment.
Use `merge-pr --wait-for-result` to wait for full result CI and Pages. Release
publication instead verifies its exact-commit service/shared publisher profile.
Additional live/cloud/UAT campaigns are opt-in; required CI, review, recorded
failures and cleanup remain binding. SDLC retains its accepted delivery boundary.

## Withdrawn releases

Publication observation refuses a `<!-- withdraw-release:` notice even when
all expected assets remain. Use `withdraw-release --release <tag>` to withdraw;
resume never authorizes restoring assets or removing the notice.
