# GitHub Workflows

## Using this skill

From the worktree containing the workflow, run `$github-workflows` with the expected
trigger, permissions and checks. Inspect the workflow diff and verify it through the
intended GitHub event.

`github-workflows` creates, reviews, and standardizes GitHub Actions workflows
for repository automation.

In `coordinated-candidate` scope it returns exact private workflow candidates
for assigned `.github/workflows/` paths and performs no target or GitHub write.

## What It Does

- Designs PR and merge CI workflows.
- Reviews permissions, triggers, concurrency, and checkout behavior.
- Creates release, image, and chart publication workflows.
- Consumes `container` build, platform, cache, SBOM, provenance, vulnerability,
  and verification requirements for image workflows without redesigning the
  image or runtime contract.
- Keeps workflow filenames, service scope, docs, and scripts aligned.
- Applies least-privilege defaults where practical.

## Architecture

```text
Repository automation need
  |
  v
Choose workflow pattern
  |
  v
Render or patch workflow YAML
  |
  v
Align scripts, docs, and changelog
  |
  v
Validate syntax and workflow contracts
```

## Workflow

1. Identify the workflow purpose and trigger model.
2. Check existing workflow conventions in the repository.
3. Apply the smallest workflow change that satisfies the objective.
4. Align related scripts, documentation, and release notes.
5. Validate YAML and GitHub Actions behavior with available local tools.

## Core Concepts

- Prefer service-scoped workflows over broad catch-all automation.
- Use minimal permissions.
- Avoid hardcoded service lists when a catalog or shared source of truth
  already exists.
- Keep bot-safe merge and publish behavior explicit.
- Keep image/runtime design with `container` and registry release execution
  with `publish-image`; this skill owns the GitHub Actions YAML.

## Files

- `SKILL.md`: workflow design and review guidance.
- `assets/`: reusable workflow templates.
- `references/`: workflow pattern guidance.
- `agents/openai.yaml`: UI metadata.

## Protected ordinary merge

Use the [protected merge templates](assets/protected-merge/README.md) with the
merge-pr helper for local review and explicitly dispatched completion of ordinary
and Dependabot PRs, including Docker updates. The built-in token never bypasses protection. Explicit result CI and optional
Pages builds compensate for suppressed token-generated push events. AI agents remain
local; privileged Actions runs trusted-default deterministic code only. Agentic
SDLC remains separate. Completion filters identify the broker by its workflow
path; descriptive run titles do not determine source identity. The completion
helper still validates the original merge receipt before any effect.

## Publication contracts

The release verifier refuses any `<!-- withdraw-release:` notice before asset
reuse, including immutable releases and incomplete withdrawals. Withdrawal is
owned by the explicitly invoked `withdraw-release` skill.

This skill is the sole release/image YAML template owner. Its
`scripts/publication.py` centralizes strict versions, ancestry, changelog notes,
asset hashes, provenance checks and registry observations. The helper never
creates a release or pushes a tag; project workflows retain those effects and
service-specific qualification. Standalone templates install the helper at
`.github/scripts/publication.py` and keep their original workflow filenames.

Repository metadata reads use GitHub's canonical `/repos/{owner}/{repo}`
endpoint without a trailing slash. Qualification regressions exercise the real
API argument builder so an invalid metadata URL cannot be hidden by API mocks.

Release manifests are uploaded before publication. Existing releases must match
those original hashes, while images must match original digests across every
immutable alias. Image outputs use the registry digest after that comparison.
Release and manual image lanes use separate aliases and one
destination lock. Missing evidence, partial state and ambiguous errors block
reconciliation without overwrite. See the [release](references/publish-release.md)
and [image](references/container-image-publish.md) contracts for details.

Every attempt that can publish retains its own receipt, including retries that
reuse an original image digest or chart archive. Deleted receipts are detected
from run/attempt history; only the currently executing attempt or a proven attempt that
skipped both intent preservation and effects may proceed without one.
Qualification discovery retains authenticated source association across reruns,
but only the current attempt can prove success. An unresolved trusted result
producer blocks fallback to an older green run.

`test_publication.py` exercises failure and retry boundaries;
`test_workflow_contracts.py` checks the repository policy, listeners, CI filters,
publication ordering and reviewer/image behavior. The latter requires PyYAML
and a repository checkout. Current actionlint 1.7.12 needs a narrowly scoped
ignore for its unknown `concurrency.queue` key; contract tests still require
`queue: max` with noncanceling publication locks.

## Enrolled repository automation

Shared Actions authority: enrolled repositories route laptop and hosted requests through one merge/release controller; PR lifetime waivers are durable policy, not labels. See the skill contract and sibling merge-pr automation-authority reference.

For enrolled automation, new PRs enroll once and terminal PRs need a fresh manual
request. Candidate CI and protected merge bind the active request and both source
and destination identities. Repository Actions variable `AI_AUTOMATION_PR_REVIEW`
selects `disabled`, `report`, `repair`, or `merge`, defaulting to `disabled`;
`AI_AUTOMATION_RELEASE_PUBLISH` independently defaults to `false`.
Keep these controls at repository scope without environment shadows.
Fork merge eligibility defaults off through
`AI_AUTOMATION_MERGE_FORK_CONTRIBUTION`; enabling it grants no fork branch writes.
See [the authority contract](../merge-pr/references/automation-authority.md).

See [release qualification](../publish-release/references/release-qualification.md) for the exact-commit profile, eight-hour phases and evidence contract.
