# Local private text scanner

`cloud_workspaces.scanner.LocalScanner` implements the local `private-text-v1`
container boundary. It admits strict UTF-8 `text/plain` and `text/markdown`, with
only TAB, LF and CR among control characters. This is format admission, not
malware detection, content classification, extraction or rendering. Markdown
markup remains inert original bytes.

The release-owned `upload_types.py` defines the profile and its digest. The
scanner accepts one byte through 100 MiB of exact original bytes,
using incremental decoding and hashing in 64 KiB chunks, including the decoder's
final flush. It retains neither a second whole-file buffer nor uploaded text in
its output. Results contain fixed codes, digests and byte counts only, within
4 KiB. Invalid UTF-8/control characters still consume and hash the bounded input;
oversize input stops after the first byte beyond the ceiling.

## Trusted binding and image

The protected scanner binding is a closed mapping of `binding_id`,
`engine_identity`, `docker_binary`, `endpoint` and `image_digest`. The binary must
be an approved absolute executable; the endpoint must be an explicit local Unix
socket. `image_digest` is an immutable local image ID of the form `sha256:…`.
The API's profile loader owns approval. This adapter does not discover contexts,
load credentials, pull images, select defaults or grant Docker access to a
deployed API. Both policy and scanner-profile digests equal `PROFILE_DIGEST`;
the image ID is bound separately in every scan intent.

Each adapter derives a private empty Docker CLI configuration directory. Every
CLI call receives the explicit endpoint/configuration and an empty environment,
with argument arrays and no shell. `close()` removes only that derived directory;
it does not stop or remove containers or resolve outstanding scan slots.

The fixed container command is:

```text
/usr/bin/env -i /usr/local/bin/python -I -B -m ai_support.cloud_workspaces.scan_worker
```

The immutable image must contain the exact worker and shared profile module in
the interpreter's `sysconfig.get_paths()['purelib']` location, with the two
package markers. Isolated Python ignores working-directory/PYTHONPATH package
discovery. The qualification image uses the repository-approved pinned Python
base; the build has no downloads or runtime dependency installation. Freeze the
two module bytes, Dockerfile and base before building, and record the resulting
image ID. The explicit `env -i` wrapper removes image environment variables before
the worker starts; image approval also covers the wrapper and interpreter bytes.

Create uses a non-root numeric user, read-only root, no network, no mounts,
all capabilities dropped, no new privileges, 1 CPU, 128 MiB memory with no extra
swap, 16 PIDs, no restart, no healthcheck and no log driver. No credentials or
object locators enter the child. It receives only nonsecret binding metadata and
verified original bytes through stdin. The worker has a 60-second wall deadline;
the parent also bounds the complete create/start/attach operation and output.
The adapter inspects the exact image, command, ownership label and controls
before starting or adopting a runtime identity.

## Lifecycle and uncertainty

The API persists `ScanIntent` and owns the durable engine slot before calling
`start(intent, spool)` outside its database transaction. `VerifiedSpool` is an
API-owned read-only regular descriptor. The scanner duplicates it, verifies its
identity/content, and uses `pread`; it never changes the caller's offset or
closes the caller's descriptor. The API seals input and owns unlinking it.

`start` performs at most one create and one start. `dispatched=False` proves a
local refusal before create; `None` preserves an uncertain effect. The separate
`local_quiescent` flag requires positive reaping of local CLI processes. It may
permit releasing the spool/transfer reservation while the remote scan remains
unresolved. It never releases the engine slot.

`observe(intent, handle=None)` only discovers and inspects the same deterministic
attempt. It cannot create, restart or attach a new sender. A missing handle, an
absent container, elapsed deadline, or an exited container after process restart
does not prove the original sender quiescent. A fresh adapter therefore keeps
such attempts unresolved even when it finds terminal execution. The durable
owner must retain their capacity; recovery is deliberately conservative.

For a sender that completed in the current adapter, an inspected terminal
container can yield a bound, quiescent observation. A nonzero worker result or
invalid output has no accepted verdict. The API must persist that exact
observation before calling `cleanup(intent, handle, observation)`. Cleanup
requires the adapter's own matching quiescent terminal evidence, removes only
that exact stopped container, and verifies its absence. It never force-removes
running work. Readiness requires a valid accepted result plus successful cleanup;
terminal failure and successful cleanup can release capacity without admitting
the upload. The scanner performs no database, object-store or authorization work.
Concurrent or repeated successful cleanup of the same attempt returns the first
issued receipt object. Receipt publication uses the existing short in-memory lock;
engine I/O remains outside it. A second completion caller therefore cannot
invalidate the first caller's receipt before durable settlement and retirement.

After a definite database commit records cleanup and releases the engine slot,
the API calls `retire(intent, cleanup)`. Retirement requires the exact locally
issued successful cleanup receipt, the same complete intent and positive reaping
of that attempt’s sender plus release of its duplicated input descriptor.
An unrelated next scan cannot block retirement. It removes completed metadata
from the long-lived adapter. Unknown scans
and ambiguous database settlement remain retained; successful cleanup can be
reconciled before retirement. Proven pre-create refusals release their local
bookkeeping only after descriptor release and sender reaping. The durable API
journal remains the no-resend authority: missing cache state never authorizes a
new start for an old claim.
After local metadata is already absent, repeated retirement is an idempotent
no-op following intent/receipt structure and scan/engine identity checks. It
asserts no remote cleanup or quiescence, grants no admission or capacity, and
cannot erase another attempt. Present records still require the exact issued
receipt and their own positive sender/input-release evidence.

## Local qualification

Run focused tests with the project's locked Python environment:

```bash
PYTHONPATH=src python -m pytest tests/unit/test_upload_scanner.py
```

Actual container qualification requires a separately prepared, source-bound
image and a private binding file. Its `binding_id` is
`local-scanner-qualification`; its image has the label
`org.aep.scanner-source-sha256`. The label value is SHA-256 of sorted-key default
JSON encoding of the mapping from `scan_worker.py` and `upload_types.py` to their
SHA-256 hex digests. This is a local fixture source check, not release signature
verification. The test preflight compares the image label, immutable ID, actual
engine identity and Linux ARM64 platform with the frozen source/binding.

```bash
PYTHONPATH=src AEP_SCANNER_TEST_BINDING=/protected/scanner-binding.json \
  python -m pytest tests/integration/test_upload_scanner_container.py \
  -m external --run-external
```

The tests exercise the real product command for both media types, invalid
UTF-8/control characters, final decoder truncation and the complete 100 MiB
input under the inspected 128 MiB limit. They verify unchanged caller offsets,
bound results, no restart adoption, persisted terminal evidence, exact cleanup
and absence. Two declared fault trials discard a real create/start response and
prove that product observation retains uncertainty without resubmission.
Their subsequent exact fixture removal is recorded separately; it is not
product cleanup or successful upload evidence. Unit tests also cover malformed
headers, output/deadline bounds, process reaping, immutable-control rejection,
binding mismatches and lost cleanup responses.

This qualifies only the frozen local container implementation and tested host
platform. It does not prove the HTTP/DB/object-store upload transaction, deployed
Kubernetes isolation, malware protection or production qualification. The upload
owner runs those separate integration gates. Retain failed trials and the
source/image/evidence identities when repeating a qualification.

Docker's [create options](https://docs.docker.com/reference/cli/docker/container/create/),
[start attachment behavior](https://docs.docker.com/reference/cli/docker/container/start/)
and [runtime security options](https://docs.docker.com/reference/cli/docker/container/run/)
define the CLI controls used here; actual qualification verifies the inspected
configuration and product execution on the selected local engine.
