# Example PR descriptions

These fictional examples illustrate the [description check](pr-description.md).
Derive every claim, reference and result from the actual candidate. Keep the
visible prose concise. The helper adds editing boundaries separately.

## Documentation correction

### Show the required profile in the CLI quick start

New users following the quick start reached the export command without a
selected profile. The CLI guide now shows how to select one before exporting.
The guide's link check passed. I did not run the example against a live account
because the documentation fixture has no account.

## Small bug fix

### Keep the last row when an import lacks a final newline

The importer used a newline to signal a complete row. Users importing a file
without a trailing newline silently lost its last record. The importer now
flushes a pending row at end of file. Regression tests passed for empty files
and files both with and without a trailing newline.

## Single-project feature

### Preview changes before applying a retention policy

**Purpose** — Let operators see which records would expire before enabling
a policy.

**Problem** — The policy editor only displayed the time window. An operator
could save an overly broad rule without seeing how many records it affected.

**Proposed change** — The policy editor calls the existing selection logic in
read-only mode and displays the matching count. Saving remains a separate step.

**Validation** — Editor tests passed for empty and populated previews. The
read-only integration test confirmed that record counts stayed unchanged.

**Reviewer focus** — Check that the preview enforces the same tenant filter
as the save path.

## Connected projects

### Pass the selected network from provisioning to deployment

Operators currently copy network IDs between provisioning and deployment.
A transcription error can select the wrong network. The two projects share
one change because the provisioning output is the deployment input.

| Project | Problem | Proposed change | Expected outcome |
| --- | --- | --- | --- |
| `infra` | The network ID is missing from outputs | Export the selected ID | Automation can read it |
| `deployer` | Operators must retype the ID | Read and validate the output | Deployment uses the selected network |

### Validation

| Scope | Check | Result |
| --- | --- | --- |
| `infra` | Output fixture | Passed |
| `deployer` | Missing and conflicting ID tests | Passed |
| Integration | Feed the fixture to a deployment preview | Passed |
| Live deployment | Provision a network and deploy | Not run because no test environment was allocated |

**Risk and review focus** — Conflicting IDs stop deployment. Check the error
message and the behavior when only the explicit ID is present.

## Refactoring with issue context

### Consolidate service discovery in the deployment client

Each resource reader handled pagination independently. When a lookup rule
changed, maintainers had to find every reader or risk inconsistent results
on later pages. A shared client now applies the lookup rule across pages.
Each feature still decides which resources the operator can change.

Reader tests passed for first-page, later-page and missing resources.
Recovery after a live service interruption remains unverified because the
test double only simulates pagination.

Related work in #42 covers discovery. Retry policy remains outside this PR.

## Release preparation

### Prepare exporter 2.4.0 with resumable downloads

Interrupted downloads previously forced operators to restart large exports.
This release packages checkpoint-based resume in the exporter and documents
the opt-in flag. Existing commands still start from the beginning.

Packaging and local resume tests passed. The release workflow is pending
and no artifact has been published. Review checkpoint handling when a remote
file changes between attempts.
