# Local information boundary checker

`ai_support.boundaries.check(request)` inspects bounded local inputs and returns
redacted findings. The same checker backs `python -m ai_support.boundaries`.
It reads selected bytes without extracting archives, executing payloads,
resolving credentials, applying configuration or publishing anything.

This implements the scoped W-01-C8 tooling obligation for REQ-016/FEAT-016.
Synthetic local checks do not complete P-01–P-06, the wider W-01 milestone or
production qualification. The [information boundary contract](../contracts/behavior/information-boundaries.md),
[classification inventory](../contracts/information-boundaries.json) and
[acceptance catalog](../contracts/acceptance.json) retain their authority.

## Contents

- [Invocation and reports](#invocation-and-reports)
- [Request fields](#request-fields)
- [Scan modes and content checks](#scan-modes-and-content-checks)
- [Limits and supported formats](#limits-and-supported-formats)
- [Git history](#git-history)
- [Mirror, environment and inventory comparisons](#mirror-environment-and-inventory-comparisons)
- [Local conformance and retained diagnostics](#local-conformance-and-retained-diagnostics)
- [Coverage and remaining obligations](#coverage-and-remaining-obligations)

## Invocation and reports

Use the project's Python 3.12 environment, uv and local Git. File inspection
requires POSIX descriptor-relative access, `O_NOFOLLOW`, `O_NONBLOCK` and
`O_DIRECTORY`; unavailable support is denied. The implementation checks Python's
[descriptor support sets](https://docs.python.org/3.12/library/os.html#files-and-directories).
Keep all selected input and Git metadata quiescent throughout inspection. Detected
changes are denied; this is not a filesystem snapshot or a concurrency guarantee.

From `agents/agent-execution-platform/`:

```bash
uv run --frozen --python 3.12 python -m ai_support.boundaries --help
uv run --frozen --python 3.12 python -m ai_support.boundaries --request request.json
```

The CLI accepts only `--request REQUEST.json` or standalone `-h`/`--help`.
The request is a local regular file with no symlink ancestors or multiple hard
links. UTF-8 JSON must have unique object keys and no non-finite constants.
Paths in the request are relative to the command's working directory, not the
request file's directory. Keep request files containing private identifiers or
environment bindings in protected local storage, outside public inputs and Git.

For a prepared directory containing only synthetic UTF-8 files, a minimal request
is:

```json
{
  "schema": "aep/boundary-request-v1",
  "operation": "scan",
  "root": "public-input",
  "mode": "public"
}
```

The Python API accepts the same JSON-shaped dictionary:

```python
from ai_support.boundaries import check

result = check({
    "schema": "aep/boundary-request-v1",
    "operation": "scan",
    "root": "public-input",
    "mode": "public",
})
```

Reports have exactly `schema`, `ok` and `findings`:

```json
{"schema": "aep/boundary-report-v1", "ok": true, "findings": []}
```

A denial returns `ok: false` and one finding containing only `code` and
`location`. Inspection stops at the first denial. Locations are fixed labels
such as `request`, `git`, `environment`, or ordinal `input/entry-1`, never the
input filename. Reports omit matched values, input paths and exception text.
The CLI prints JSON and exits 0 for success, 1 for denial; help prints text and
exits 0. Invalid CLI syntax also produces a redacted denial.

The codes are `BOUNDARY_REQUEST`, `BOUNDARY_SECRET`,
`BOUNDARY_PRIVATE_IDENTIFIER`, `BOUNDARY_UNINSPECTABLE`, `BOUNDARY_UNSAFE_PATH`,
`BOUNDARY_LIMIT`, `BOUNDARY_PRIVATE_PAYLOAD`, `BOUNDARY_ENVIRONMENT`,
`BOUNDARY_MIRROR`, `BOUNDARY_INVENTORY` and `BOUNDARY_RIGHTS`. A successful report
means only that this request passed the implemented checks.

## Request fields

Every request requires `schema: "aep/boundary-request-v1"` and exactly one
`operation`. Unknown fields and operations are denied. The
[API dispatcher](../../src/ai_support/boundaries/__init__.py) defines these fields:

| Operation | Required fields beyond schema/operation | Optional fields |
| --- | --- | --- |
| `scan` | `root`, `mode` | `limits`, `private_identifiers`, `application_allowlist`, `mirror_files`, `rights_review` |
| `git` | `root`, `refs` | `limits`, `private_identifiers`, `rights_review` |
| `mirror` | `root`, `files` | `limits` |
| `environment` | `binding` | None |
| `inventory` | `catalog`, `component_ids`, `acceptance_ids` | None |

`root` is a nonempty local path without NUL or `..` components. The scan root
may be a regular file or directory; Git and mirror roots must be directories.
Symlinks, including ancestors, multi-linked regular files and special files are
denied. A selected directory is not filtered by `.gitignore`; scanning a checkout
that contains `.git` therefore denies that payload. Select prepared publication
inputs and use the separate Git operation for outgoing history.

String-list fields contain unique nonempty strings without NUL. Empty
`private_identifiers` and `application_allowlist` lists are allowed. Allowlist and
digest-map paths use `/` separators and must be relative, without empty, `.` or
`..` components, backslashes, colons or control characters. Digest maps contain
lowercase 64-character SHA-256 hex values. They pin reviewed bytes supplied by
the caller; the checker does not establish their provenance.

## Scan modes and content checks

| Mode | Behavior |
| --- | --- |
| `public` | Inspect selected source/artifact bytes for the implemented content and path rules; executable source is permitted. |
| `private-git` | Permit nonsecret declarative inputs, including infrastructure definitions, but deny executable payloads except exact filesystem files pinned under `.ci/` by `mirror_files`. |
| `private-application` | Require `application_allowlist`; every filesystem file must be listed and every listed file present. Reject infrastructure directories/files, `.ci`, executables and unknown paths. |

`application_allowlist` is accepted only for `private-application`.
`mirror_files` is accepted only for `private-git`, with every key starting
`.ci/`. The mirror exception bypasses only the private executable prohibition:
content checks still run, missing/mismatching mirrors deny, and archived files
cannot acquire the filesystem mirror exception. Private executable detection
uses execute bits, a leading shebang and a fixed suffix list in the
[scanner](../../src/ai_support/boundaries/_scan.py); it is not a general semantic
code classifier. Private-application archive member paths are also checked
against the allowlist; the final completeness comparison is over filesystem files.

All scan modes reject `.git`, `.terraform`, kubeconfig names, Terraform state
and plan names, and selected `.dump`, `.sql` and `.log` payload names.
Text and names are checked for private-key headers, selected literal credential
assignments and caller-supplied `private_identifiers`. A supplied `registry-`
identifier also checks its suffix without that prefix. Matching is literal and
case-sensitive for identifiers; omitted identifiers are not discovered for you.

Recognized credential references/placeholders are allowed by the text rule.
This syntax allowance does not authenticate, resolve or approve a credential.
The checker cannot distinguish synthetic customer-shaped text from real customer
data or determine source rights. If `rights_review` is supplied, only `approved`
passes; `pending` and `denied` deny. Omission is accepted by the API and does not
establish that review occurred. Human classification and rights review remain
required before public disclosure.

## Limits and supported formats

Requests are bounded to 1 MiB, at most 32 nesting levels and 100,000 visited
JSON-shaped values. The API checks the size of its serialized representation as
well; cycles, non-JSON objects and non-finite numbers are rejected.

| Scan/Git/mirror limit | Default | Hard maximum |
| --- | --- | --- |
| `max_bytes` | 16 MiB (16,777,216 bytes) | 64 MiB (67,108,864 bytes) |
| `max_members` | 4,096 | 10,000 |
| `max_depth` | 8 | 32 |

An optional `limits` object must contain all three keys and positive integer
values at or below their hard maxima; booleans are not integers here. Budgets
are cumulative, not per file: filesystem bytes, archive expansions/member
payloads and inspected Git objects consume the shared budget. Directory entries
and Git metadata also consume member/depth allowance. Expansion can count the
same logical content at more than one representation, so compressed file size
alone does not predict acceptance. These are input limits, not a process memory
reservation or a whole-operation time limit.

| Input | Supported subset and rejection boundaries |
| --- | --- |
| Plain files | UTF-8 text without NUL; unknown binary content is denied. |
| ZIP | Stored, deflate and bzip2 members; names, comments and expanded content are checked. Encryption, extra fields, ZIP64/multidisk forms, unsupported compression, duplicate names, unsafe member types and trailing bytes are denied. |
| TAR | Plain, gzip, bzip2 or XZ-compressed TAR; regular files/directories only, with names and ownership/PAX metadata checked. Sparse data, links, special members and duplicate names are denied. |
| Nested archives | Recurse under the same cumulative limits; malformed, unsupported or over-budget inputs are denied without extraction. |

ZIP is selected by `.zip` or `PK` signature. TAR is selected by a `ustar`
signature or `.tar`, `.tar.gz`, `.tgz`, `.tar.bz2`, `.tbz2`, `.tar.xz`, `.txz`.
TAR requires at least 1,024 bytes of all-zero ending padding in 512-byte blocks;
truncation, nonzero remainder and concatenated TAR payloads are denied. Bzip2
and XZ each require one complete compressed stream with no remainder. XZ has a
64 MiB decompressor memory limit in addition to the input budgets. Directory
archive members must have zero payload size. Other formats are not supported.

## Git history

`git` requires a complete local working repository with a real `.git` directory
and a nonempty `refs` list. Select the outgoing refs explicitly, for example
`["HEAD"]`. Ref strings must match `[A-Za-z0-9_][A-Za-z0-9_./-]*`, contain no
`..` and not end in `/`; options such as `--all` and revision expressions are
not accepted. Missing refs or objects deny.

The checker traverses reachable commits, tags, trees and blobs, including all
commit parents, deleted content and merged side history. It checks commit/tag
metadata and paths as well as payloads. Git trees may contain directories and
regular files only; symlinks and submodules deny. This does not inspect unrelated
refs, unreachable objects or uncommitted files; scan selected working inputs
separately.

Bare repositories, linked worktrees, shallow/partial/promisor repositories,
alternates, grafts, replacement refs and configuration includes are unsupported.
Git commands disable hooks, replacement objects, optional locks, lazy fetches,
network protocols and terminal prompts. Each subprocess has a 15-second limit
and bounded stdout; stderr is discarded. The checker does not fetch missing
history or run filters.

## Mirror, environment and inventory comparisons

`mirror` compares a directory against `files`, a complete relative-path-to-digest
map. It requires exact file membership and SHA-256 equality, rejecting missing
or additional files and directories that cannot lead to an expected file. It
reads bytes without executing them. This operation verifies equality only; it
does not scan content, validate signatures, attest the producer or establish
that the expected digests were reviewed. It is distinct from the narrow
`private-git` executable exception.

`environment.binding` has exactly `selected`, `directory`, `configured`,
`desired` and `observed`. Selection is `dev` or `prod`, directory is exactly
`clusters/dev` or `clusters/prod` for that selection, and `configured` must be
the boolean `true`. Both `desired` and `observed` have exactly:

- `environment`, matching the selection;
- `project`, `cluster` and `secret_namespace`;
- `credential_references`, a nonempty unique list matching
  `secret:[A-Za-z0-9_./-]+`;
- `state_destination`, `object_destination` and `backup_destination`.

Non-list values are nonblank strings without NUL. The two dictionaries must be
exactly equal, including credential-reference list order. Unknown/missing fields,
unconfigured Prod and mismatches deny without Dev fallback. The caller supplies
both dictionaries: this offline comparison performs no independent target
observation, Secret lookup or deployment authorization.

`inventory` checks the supplied `catalog` against independently compiled
[custody policy](../../src/ai_support/boundaries/_policy.py). Use the complete
[classification inventory](../contracts/information-boundaries.json) shape:
`schema_version: 2`, `status: "design-only"`, `boundaries`, `locations`,
`private_environment_roots`, `dev_data_policy`, `information_classes` and
`component_coverage`. Boundary rows have `id` and nonblank `responsibility`.
Information-class rows have `id`, `authoritative_owner`, `allowed_locations`,
`prohibited_locations`, `permitted_git_form`, `environment_scope`,
`acceptance_ids`, `contract_ref` and `contents`. Component rows have
`component_id` and `information_class_ids`. Extra fields, duplicates, omissions
or deviations from the compiled classes, locations and custody rules deny.

`component_ids` must match the full compiled component set. `acceptance_ids`
must be a nonempty unique list that covers every mapped gate; derive it from
the separate acceptance catalog, not from the supplied inventory alone. This
checks catalog consistency, not that any gate ran or that declared custody is
enforced by a deployed system. Keeping the catalog's required `design-only`
value is unrelated to the outcome of local executable checks.

## Local conformance and retained diagnostics

Run the complete driver from the Git checkout root:

```bash
python3.12 -B agents/agent-execution-platform/tools/boundary-validation/check.py all
```

The [driver](../../tools/boundary-validation/check.py) freezes a private candidate
copy, checks its file inventory/content/modes, synchronizes Python 3.12 dependencies
using the committed uv lock, runs the independent pytest oracle, then runs scoped
Ruff lint and format checks. It verifies cleanup of its disposable snapshot.
uv's [`--frozen` behavior](https://docs.astral.sh/uv/concepts/projects/sync/)
uses the lock without updating or checking its freshness; dependency availability
is still required. The driver creates its own environment and may download
locked dependencies. No container, cloud deployment or optional UAT is launched.

The fixed `REQUIRED` set has 25 mandatory cases. All must pass, with no pytest
problems or missing required cases. Additional tests in `tests/unit/boundaries/`
run in the same oracle. The current implementation acceptance recorded 86 passed
tests, including all 25 mandatory cases and diagnostic-report regressions; this
count describes that local candidate, not a release or future run.

Each run prints JSON references to per-stage reports. Reports use
`aep/boundary-validation-stage-v1` and persist outside the disposable snapshot
in a private temporary directory (mode `0700`), with files created exclusively
as mode `0600`. Retain needed reports in protected evidence storage before host
temporary-file cleanup; they are not public release artifacts or permanent
retention storage.

Reports include fixed stage names/ordinals, snapshot manifest/lock/instance
hashes and file count, exit status, stdout/stderr byte counts and hashes, and
fixed diagnostic categories. Pytest summaries retain mandatory/passed counts,
missing mandatory cases and at most 100 sanitized problems with omission counts.
Only fixed mandatory test identities are retained by name; other identities
are hashed. Allowed phase/outcome/error categories are projected into the report.
Raw streams, exception messages, matched values and private test parameters are
not retained. Printed report references identify local evidence paths, so keep
the command output private as well.

The stage report is written before a reported command failure stops the driver;
snapshot cleanup is recorded separately. A hash and byte count cannot recover
discarded stdout/stderr. If historical detail was not retained, its cause remains
unknown; a fresh passing run does not reconstruct or erase an earlier failure.

## Coverage and remaining obligations

The mapping below relates the fixed mandatory tests to
[W-01-C8](../contracts/implementation.json), P-01–P-06 and REQ-016/FEAT-016.
Every listed case has the prefix `test_boundary_`. Unit cases are in
[test_information_boundary.py](../../tests/unit/test_information_boundary.py);
CLI cases are in [test_boundary_cli.py](../../tests/integration/test_boundary_cli.py).
The test IDs below cover all 25 mandatory cases; supporting regression tests
extend that set without changing its acceptance membership.

| Gate | Mandatory cases (prefix omitted) | Local evidence and remaining obligation |
| --- | --- | --- |
| P-01 | `clean_public_and_customer_shaped_text`; `cli_help_and_public_scan` | Clean synthetic public input, import and CLI checks. Builds of future artifact families and clean public release builds remain unqualified. |
| P-02 | `private_settings_do_not_change_public_bytes` | Synthetic private-setting changes leave selected public files unchanged. Built-artifact byte invariance remains unproven. |
| P-03 | `literal_secret_and_private_identifier_redacted`; `unknown_binary_and_missing_input_fail_closed`; `symlink_and_hardlink_rejected_without_target_read`; `unsafe_request_and_budgets`; `public_import_requires_explicit_review_when_declared`; `zip_tar_content_and_no_extraction`; `archive_traversal_links_and_special_members`; `nested_archive_expansion_limits_and_corruption`; `git_deleted_and_merged_side_history`; `git_commit_metadata_and_clean_history`; `cli_definite_value_denial_and_redaction`; `cli_invalid_missing_oversize_and_unsafe_requests`; `cli_special_input_and_symlink_ancestor_deny_promptly` | Bounded local positives, denials, history and redaction. Human classification/rights review and inspection of actual outgoing history, final archives, Pages, OCI layers, logs and provenance remain required before disclosure. |
| P-04 | `regular_file_and_private_git_custody`; `private_verification_mirror_exception_is_exact`; `private_application_allowlist_and_executables`; `mirror_exact_hash_and_complete_inventory`; `cli_mirror_exact_payload_and_mismatch` | Synthetic private inputs, allowlists and exact mirror checks. Actual bundle compilation, detached release/receipt exclusion and deployed-bundle qualification remain separate. |
| P-05 | `environment_exact_binding_and_unknown_prod`; `cli_unknown_environment_never_falls_back` | Supplied synthetic bindings compare exactly and invalid/unknown environments deny. Independent live observations, configuration-owner integration and activation remain separate. |
| P-06 | `private_key_and_protected_state_rejected` | Selected protected names/key payloads deny. Live Secret resolution at the intended consumer, missing-Secret handling and actual runtime custody remain unqualified. |
| W-01-C8, cross-cutting | `inventory_classes_components_custody_and_gates`, plus all cases above | Complete fixed local tooling set and catalog coverage. This is not full REQ-016, P-01–P-06, compiler, deployment, publication or privacy certification. |

The checker recognizes bounded patterns and caller-supplied facts. It cannot
prove that unknown content is public, that a matching mirror is trustworthy,
that declared storage custody is enforced or that a public destination is safe.
Release and runtime owners retain those decisions and their independent evidence.
