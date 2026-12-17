# nebius-ps-services

Nebius Platform Services: reusable AI/ML deployment building blocks for Nebius AI Cloud.

This repository contains Terraform modules, Helm charts, CLI services, examples,
GPU engineering courses, and reusable Agent Skills. Root-level files should
stay focused on repository orientation and cross-project policy.
Project-specific behavior, release notes,
and operating instructions belong in the owning project folder.

## Repository Layout

| Path | Purpose | Local docs |
| --- | --- | --- |
| `agents/agent-execution-platform/` | Agent Execution Platform design, contracts, and validation tooling; application implementation pending. | [design documentation](agents/agent-execution-platform/docs/README.md) |
| `.github/` | Repository automation, dependency updates, and shared workflows. | [root changelog](CHANGELOG.md) |
| `github-ai-automation/` | Unactivated Actions PR/release controller source and deployment templates. | [README](github-ai-automation/README.md), [architecture](github-ai-automation/docs/architecture.md) |
| `services/` | Service and CLI projects. | service-local `README.md` / `CHANGELOG.md` files |
| `courses/` | Seven courses: a text-only Slurm/Soperator introduction, five GPU foundations and specializations, and advanced sixteen-GPU communication labs. | [course catalog](https://nebius.github.io/nebius-ps-services/courses/), [authoring and validation](courses/docs/course-builder.md) |
| `platform-infra/` | Reusable Terraform modules and examples for Nebius infrastructure. | [README](platform-infra/README.md), [changelog](platform-infra/CHANGELOG.md) |
| `helm-charts/` | Reusable Helm charts. | chart-local `README.md` / `CHANGELOG.md` files |
| `skills/` | Nebius Platform Services plugin: skills, hooks and plugin lifecycle. | [README](skills/README.md), [changelog](skills/CHANGELOG.md) |
| `examples/` | Example deployments and reference configurations. | example-local docs where present |

The Agent Execution Platform directory contains its implementation-ready design
package and offline validation tooling. Application implementation remains pending.
Its frozen extraction artifacts retain their recorded bytes: scoped
`.gitattributes` rules preserve CSV record endings and intentional Markdown line
breaks without changing provenance hashes or whitespace checks for active source.

Codex and Claude marketplace catalogs live at the Git root and point to the
unchanged `skills/` catalog. See the [installation guide](skills/README.md#plugin-installation).

## Common Use Cases

- Start with Slurm and Soperator, then learn GPU fundamentals, performance
  optimization, LLM training, LLM inference, custom CUDA kernels and advanced
  communication through the [course catalog](https://nebius.github.io/nebius-ps-services/courses/).
- Deploy and operate Nebius AI/ML infrastructure with Terraform.
- Package platform services and validation workloads with Helm.
- Generate and deploy customer-facing Nebius configuration with service-local
  tooling.
- Build and publish reusable service, chart, and image release workflows.
- Use reusable Agent Skills for project alignment, PR workflows, shell/Python
  quality, Helm, Terraform, Nebius automation, and release helper authoring.

## Repository Website

The [repository website](https://nebius.github.io/nebius-ps-services/) is published
through GitHub Pages and links to the course catalog. Pages deploys from branch
`main` and folder `/(root)`. Protected broker merges explicitly request a Pages
build after their exact-result CI passes; see
[protected merge setup](.github/merge-automation.md#completion-and-recovery).
Completion discovery failures retain their sanitized diagnostics and stop
downstream effects; they do not undo an already verified merge.
The root `.nojekyll` enables static publication without a custom
deployment workflow. Other eligible repository files become available through
Pages as well. Initial setup, course build and validation instructions live in
[course builder guide](courses/docs/course-builder.md).

## Changelog Policy

The root [CHANGELOG.md](CHANGELOG.md) tracks repository-wide process,
automation, and documentation changes only.

Project-specific release notes belong in a `CHANGELOG.md` next to the owning
project or chart.

## Dependency Automation

Dependabot opens updates using the schedules, groups and ecosystems in
`.github/dependabot.yml`. Every update, including Docker, waits for local review
and meaningful validation before a trusted operator starts merging. Docker scans
select the maintained image directories explicitly; test and template images are
not dependency-update targets.

Ordinary and Dependabot PRs share one path: local review, safe repairs, fresh
review and CI, protected Actions merge, then exact-result CI and Pages
verification. Source repairs are allowed when safe; each new head or base
requires fresh review. Standalone review never merges, and automatic PR/CI
and scheduled events only report CI or recover already-authorized completion.

[Protected merge setup](.github/merge-automation.md) documents the operator list,
required protection, bootstrap and live acceptance. Its scoped Actions event
policies allow privileged PR events only for reviewer routing and CI status
observation; the same guide records policy ownership, verification and rollback.
Completion CI can run from
a newer workflow revision; its exact-result artifact identifies the tested commit.
The [recovery guide](.github/merge-automation.md#repairing-failed-result-ci) records
the sole approved historical suite exemption, bound to PR #270's exact result.
Verify skill installation and default-branch workflow deployment separately
from source tests, CI and live completion.

## Reusable Skill CI

Changes to the canonical project-spec owner and its ordinary-session,
Implement, shared-hook installer, and project-instruction adapters run
the focused `skills-project-specs-ci.yml` contract suite. The workflow validates
the single v2 parser/publisher contract, nonblocking intake hooks, worker
intent/spec inheritance, typed spec-gap reporting, and safe hook retirement.

Source checks, current workflow adapters, standalone Implement verification and
four shared Worktree hook test shards run independently after checkout identity
validation. Shards keep
whole test classes together and cover every discovered test exactly once;
failures remain blocking. Candidate and post-merge evidence wait for all lanes.
Document dependency installation and rendering validation each have a separate
five-minute step limit, so setup cannot consume the validation budget.
All skill resources still trigger the workflow because installed payload and
catalog checks cross skill boundaries.

Run the partition and workflow contracts locally with
`python3 -B .github/scripts/test_ci_parallelism.py` (requires PyYAML). To run one
Worktree shard from the repository root:

```bash
python3 -B .github/scripts/run_unittest_shard.py \
  --start-directory skills/worktree/scripts --pattern 'test_workflow_*.py' \
  --shard-index 0 --shard-count 4
```

Run indexes 0 through 3 for complete coverage. `--list` prints the selected
test IDs without executing tests. Compare individual hosted attempts and job
timings when measuring improvement; elapsed time between reruns is separate.

## Automation cadence and publication

The CI status observer reacts to PR and relevant CI events; the protected merge
broker requires explicit operator dispatch. The completion workflow runs one
hourly recovery at minute 17 UTC and supports manual recovery;
there is no per-minute or 15-minute merge polling. The registered CI identities
and their exact-result evidence remain separate. See the
[merge protocol](.github/merge-automation.md) for recovery and trust boundaries.
An explicitly approved historical supersession can retire only the identified
old recovery target after its successor is verified. It preserves failed history
and uncertainty and grants no CI success or release qualification.

Independent CI workflows already execute concurrently. VPN source builds also
start after identity validation, while lint, unit and native qualification
remain required. Release publication locks and exact-result checks remain in
place. Larger native and coverage suites can still determine the total wait.

Release and image publication retries require original immutable evidence and
verify remote bytes or digests. Unverifiable existing artifacts block automatic
publication. Reviewer routing adds configured reviewers while preserving manual
user and team requests.

## License

Copyright 2025 Nebius B.V.

Licensed under the Apache License, Version 2.0 (the "License"); you may not use
this file except in compliance with the License.

You may obtain a copy of the License at <http://www.apache.org/licenses/LICENSE-2.0>.
Unless required by applicable law or agreed to in writing, software distributed
under the License is distributed on an "AS IS" BASIS, WITHOUT WARRANTIES OR
CONDITIONS OF ANY KIND, either express or implied. See the License for the
specific language governing permissions and limitations under the License.
