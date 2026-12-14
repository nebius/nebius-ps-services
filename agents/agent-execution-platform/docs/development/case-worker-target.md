# Pending Case-worker process

The continuing worker starts as a normal process that exposes local liveness and
remains `credential_pending`. It does not load application Settings, inspect
credential files, connect to Temporal, poll a queue or call the Case application.
Certificate installation cannot change readiness. Current queue/build admission
and application authority require their later owners.

The selected image invokes exactly:

```text
/opt/aep/venv/bin/python -I -B -m ai_support.case_worker run
```

The same module accepts only `live` and `ready` as probe actions. There are no
environment, URL, port or command overrides. Unknown arguments exit with status 1
and a fixed diagnostic. Probe actions print no response content.

| Interface | Behavior |
| --- | --- |
| `GET http://127.0.0.1:8791/livez` | 200, `alive` |
| `GET http://127.0.0.1:8791/readyz` | 503, `credential_pending` |
| `live` action | Exit 0 only for the exact bounded live response |
| `ready` action | Exit 1; this process has no admitted state |

Other paths, query strings and methods are refused. The health surface returns
fixed text, disables caching and closes each connection. Probes have a one-second
total deadline, at most 1,024 response-header bytes and 64 body bytes. Redirects,
duplicate headers, transfer encodings, incomplete or excessive responses fail
closed. Neither the listener nor its probes authenticate a worker.

The existing locked Uvicorn runs one asyncio/H11 process on loopback, without
WebSockets, proxy headers, reload, access logs or lifespan hooks. Its five-second
graceful-shutdown deadline fits the selected chart's ten-second termination grace.
An interrupted or malformed probe cannot change process readiness.

The combined product chart and backend image own the fixed Python installation, UID/GID 65532,
Pod-local custody mount, public issuer file, resource inputs and exec probes.
The process itself creates no custody files or deployment resources. Keep the
retained installation custody and C-21 one-shot coordinator boundaries separate. See the
[selected target contract](../contracts/behavior/asa-aep-api-boundary.md#initial-pending-case-worker-deployment-target).

## Verification boundaries

Unit tests exercise the closed HTTP and CLI behavior, denied filesystem access,
fixed destinations, malformed responses and the complete probe deadline without
network access. The process tests use the exact `-I -B -m` invocation from an
explicit private interpreter containing the candidate package. They verify real
loopback HTTP, probe exit statuses, ignored ambient overrides and finite SIGTERM
cleanup, including an incomplete connection. They reject source-path fallback.

Those tests do not qualify an OCI image, Linux UID/mount ownership, Kubernetes,
issuer enrollment, registration publication, queue routing, I-09 admission or
Case application. Image/chart implementation and their qualification are separate.

The integrated source passes 44 unit cases and three actual local process cases.
The actual run observes live 200, ready 503, fixed probe exit codes, ineffective
ambient overrides and bounded SIGTERM cleanup with an incomplete connection.
All six child processes are reaped; independent owner/process-group/listener
absence checks pass, monitoring joins, and source/runtime bindings remain exact.
The private interpreter is source-staged for this trial, so these results do not
establish ordinary wheel installation or image/Linux behavior. Earlier private
cleanup and monitor regression controls remain retained separately.

## Installed-image inventory

One Linux/amd64 image build and one finite installed inventory pass under ARM64
Docker Desktop emulation. The ordinary wheel supplies 40 exact distributions,
the expected installed module, UID/GID 65532 and the embedded lock. This inventory
does not run the worker listener or establish native AMD64 or Kubernetes custody.

The private build owner's cleanup inspection assumed BuildKit image labels that
were absent; its original failed result is preserved. Separately authorized exact
cleanup completed, with nine independent resource-absence observations and
72 recorded PIDs, joined monitoring and unchanged source/tools. Neither build nor
inventory was retried. Runtime, release/signing and deployment remain unqualified.

A later source-composition trial repairs the image's local-peer metadata input
and missing model-credential schema allowlist entry. Its fresh installed-image
trial also runs the actual default worker under emulated Linux/amd64: 40 exact
distributions, seven package resources and installed imports pass. UID/GID 65532,
read-only root, no external network, no mounts or published ports, removed
capabilities and CPU/memory/PID bounds are independently observed. Fixed health
responses and probe statuses, refused paths/methods/arguments, ten seconds of
stable pending readiness and SIGTERM exit zero within ten seconds pass.
Exact container and output-image cleanup is independently verified. Earlier
build and harness failures remain retained; shared builder/base caches are preserved.
This later proof covers the emulated pending process only. Credential enrollment,
queue admission, release/signing and Case application remain unqualified.

## Native Kubernetes component trial

A subsequent controlled Dev-cluster trial runs the actual installed pending
worker on native Linux/AMD64. A fresh ordinary Dockerfile build supplies the full
installed environment. Authenticated fixture staging copies its 4,938-entry
file/mode/link inventory into an empty runtime volume, with intentionally fixed
UID/GID 65532. Staging completes and the init container exits before the worker
starts with read-only runtime and root mounts. Independent before/after inventory,
40 exact distributions, seven package resources and isolated import origins agree.

The worker is PID 1, has no service-account token or capabilities, and has
NoNewPrivs, seccomp, CPU/memory and active-deadline restrictions. Actual HTTP
liveness, pending readiness, refused paths/methods and CLI probes pass. More than
ten seconds of stable pending operation has no restart. Normal UID-preconditioned
Kubernetes deletion delivers termination; exit zero is observed in under two
seconds. A fixture finalizer preserves terminal status for independent checking,
then exact removal completes. The owned Pod, namespace and policy are absent;
the output image/export container are also removed. Shared caches remain.

An initial fixture launcher failed before any remote call because it expected a
hook-consumed selector in the child environment. Its failed evidence is retained;
the fixture owner corrected it and verified the empty-volume/no-handoff checkpoint
before replay. This was not a product repair. The passing trial proves installed
package and pending-worker execution with declared staging assistance. It does
not prove product registry delivery, combined-chart installation, gVisor, CNI
enforcement, enrollment, Temporal, workload performance or Case execution.
