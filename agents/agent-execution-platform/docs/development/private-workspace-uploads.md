# Private workspace uploads

The local `private-text-v1` profile implements admission, content upload,
completion, immutable workspace revisions, revision-pinned file listing and
committed-file download. It accepts strict UTF-8 plain text and Markdown. This
is format admission; it does not qualify malware detection, document extraction,
production storage IAM or deployed Docker access.

## Explicit startup configuration

Supply all four fields through the protected API settings file:

| Field | Meaning |
| --- | --- |
| `workspace_upload_profile` | Exactly `private-text-v1`. |
| `workspace_object_store` | Protected `ObjectStoreBinding` mapping for the selected storage namespace. |
| `workspace_scanner` | Protected `ScannerBinding` mapping for the qualified local engine and immutable image. |
| `workspace_storage_quota_bytes` | Positive exact integer, at most `2**53 - 1`, per private workspace. |

All absent leaves uploads unavailable after authorization while workspace
metadata continues to work. Partial or malformed settings fail startup. A
different quota cannot hide existing accounting. Callers cannot supply storage
locators, endpoints, credentials, commands or images in upload requests.

See [S3 custody](workspace-custody.md) and
[local scanner qualification](local-upload-scanner.md) for the exact binding and
adapter contracts. The application package must be installed in its interpreter:
the SDK worker deliberately uses isolated installed-module execution and does
not inherit `PYTHONPATH`. `uv sync --frozen` installs the project for development;
qualification also verifies a wheel installed in a private environment.

## Ownership and persistence

`upload_api` owns the eight HTTP routes. `upload_runtime` and `upload_gc` perform
external I/O outside database transactions. `upload_commands` owns short current
authorization, dispatch and settlement transactions; `upload_store` owns source
entitlement, quota and manifest publication. Migration 13 creates forced-RLS
journals, immutable revisions and global capacity counters. Lock order is tenant,
session, workspace, quota, upload/attempt, then binding capacity.

Prepare and dispatch claims commit before storage or scanner effects. The API
alone creates, seals and removes private spools; adapters borrow descriptors.
Two transfer slots and 200 MiB are shared by every API process on one storage
binding. One scan slot is shared by the physical engine identity, independently
of its logical binding, image or profile revision. A deadline or process restart
does not release unknown ownership or permit another send. A positively proven
pre-create refusal can settle its exact claim as blocked without a retry or file.

Storage custody and a cleaned, quiescent accepted scan are both required for a
ready file. Public readiness and receipts always require fresh user authority
and admission validity. Exact captured terminal cleanup can release its resource
claim after expiry or logout, but then records a blocked admission without a file
or public completion receipt. It cannot revive authority or dispatch new work.
A captured, positively quiescent storage refusal before send also survives
authority loss as a blocked no-send result. Its transfer slot remains held until
the owning process removes its spool; unknown remote outcomes stay retained.

The reader reconstructs the write intent from the original scope, user, upload,
artifact and declared bytes. It matches the selected storage version to the scan
input, then verifies the terminal verdict, scanner profile and observed runtime.
If a start handle exists it must name that same run. The scan deadline belongs
to the original attempt. Reading a committed file checks the retained evidence
without starting another scan or extending admission.

PostgreSQL stores canonical complete manifest bytes, digest and immutable file
references with head CAS, receipt, audit and accounting in one transaction.
Publication performs no S3 write. Each retained original and manifest is charged
once; historical references retain their content. New-source admission expiry is
checked again after publication work and receipt creation. Previously committed
files remain reusable after their original admission expires.

A signed file cursor carries the immutable revision ID and current authority
scope. Revision reads verify every source. Downloads require a committed
reference, fetch the exact verified object version into reserved local storage,
and recheck access after remote I/O and during delivery. The response owner bounds
socket backpressure and releases the spool even when header delivery fails before
body iteration. Responses are attachments with `no-store` and `nosniff`.

Downloads and internal Markdown reads require a published reference to the
same file and artifact. Compare the source at transfer preparation and each
subsequent access check. The returned custody must match the selected version
and operation. Seal the local copy using the original size and digest. If
these checks fail, withhold the affected bytes and preserve the transfer
owner's cleanup and reservation rules.

## Recovery and collection

An explicit retry observes the original semantic upload/scan attempt. Matching
custody can resolve a lost storage response without proving its old writer has
stopped. Unknown writers, scans, local cleanup and deletes retain their fences
and accounting. There is no background retry service or automatic adoption of an
unknown sender.
After a fresh upload GET, an explicit completion with a fresh transport key and
the same upload, byte count and digest reconciles its existing semantic scan.
An old completion receipt remains historical; reconciliation never starts that
scan again or automatically resends content.

Only a new valid upload-admission POST triggers one bounded same-workspace
collection batch, after authorization, strict input and known-receipt checks.
Known replays and GETs never collect. Eligible never-committed uploads require
the orphan grace, no history references and positive writer/scan quiescence.
A durable publication fence precedes exact-version deletion outside locks.
Unavailable capacity or a different storage binding leaves the candidate alone.
Unknown deletion retains its claim. Committed-content purge is outside this
increment.

## Focused verification

Run deterministic manifest/spool and actual PostgreSQL boundary tests:

```bash
uv run --frozen pytest tests/unit/test_workspace_upload_manifest.py \
  tests/unit/test_workspace_upload_spool.py \
  tests/integration/backend/test_workspace_upload_storage.py
```

The PostgreSQL boundary tests declare synthetic ready custody inputs. A focused
HTTPS test supplies controlled scanner phases to verify lost-response completion
reconciliation, one scan start and unchanged historical receipts. These tests do
not replace the native workflow. For that workflow, prepare the existing pinned
local PostgreSQL/MinIO fixture image and an independently qualified source-bound
scanner image. Supply its protected binding explicitly:

```bash
AEP_UPLOAD_SCANNER_BINDING=/absolute/path/private-scanner-binding.json \
  uv run --frozen pytest tests/integration/backend/test_workspace_upload_native.py \
  -m slow -o junit_family=xunit1
```

Missing explicit scanner input skips this opt-in suite before fixture creation.
Qualification requires all selected cases to execute without skips. Tests never
pull or build images. Each native trial gets a fresh, independently checked empty
object namespace on the module-scoped versioned server. Prior trials' retained
originals remain outside its inventory; no cleanup pre-satisfies retention.
Fixture identities, storage namespaces and protected bindings are separate from
the product workflow. The native cases exercise actual
HTTPS/PostgreSQL/S3/scanner publication and download, logout during an open body,
and scanner rejection. Independent SQL observes durable state. A bounded pinned
`mc admin trace --call s3` observer confirms positive upload writes and zero
mutations during manifest publication, with live read barriers on both sides.
Only API name, status and hashed path survive its parser; raw headers, content
and credentials are never retained. Exact fixture cleanup is mandatory.
