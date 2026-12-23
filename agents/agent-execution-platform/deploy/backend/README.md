# Backend image: pending Case worker

This recipe builds `image:aep-backend` for the
[pending Case-worker target](../../docs/contracts/behavior/asa-aep-api-boundary.md#initial-pending-case-worker-deployment-target).
The initial target is **Linux/amd64 only**. It uses the selected Python
3.12.16 slim-trixie manifest and uv 0.13.10's official Linux/amd64 manifest,
both pinned in the Dockerfile. Registry metadata verification does not establish
image execution, package availability, vulnerability status or release approval.

## Package construction

Use the AEP project root as the build context. `Dockerfile.dockerignore` is a
closed allowlist of package metadata, the license, ordinary Python source and
the JSON and support-skill Markdown resources declared in package metadata.
It includes the local deployment peer's
`pyproject.toml` for lock validation. It excludes Git, environments, dependency caches,
credentials, test trees, frontend assets and generated version/lock resources.
The existing `src/_aep_build.py` embeds the exact root `uv.lock` in the ordinary
wheel; neither the hook nor the sole lock is changed by this recipe.

The builder installs the locked development group into a separate build-tool
environment, excluding the local deployment peer itself. Its static metadata
lets uv validate the complete lock without building or installing that peer.
It runs the existing setuptools wheel backend through
`python -m build --no-isolation --wheel`, so no isolated build resolver selects
new versions. The runtime environment is separately synchronized with
`--locked --no-default-groups --no-install-project --no-build`, without optional
extras. The resulting local application wheel is installed with
`--offline --no-deps --no-index`; its embedded lock bytes are checked against the
original input. Missing compatible locked wheels fail the build. There is no
source/editable fallback, optional agent SDK, native compiler installation or
second dependency lock.

Only `/opt/aep/venv` crosses into the final Python stage. The application source
checkout, uv binary, build-tool environment and temporary wheel/cache directories
do not. The final environment remains root-owned and is read/executed by numeric
UID/GID `65532:65532`.

## Build

Build only after the pending `ai_support.case_worker` process is integrated and
the build owner has authorized disk, network and builder resources. From the
AEP project root, use an existing task-owned BuildKit builder and private cache:

```bash
docker buildx build \
  --builder "${AEP_BUILDER:?Set the existing isolated builder name}" \
  --platform linux/amd64 \
  --file deploy/backend/Dockerfile \
  --build-arg "AEP_VERSION=${AEP_VERSION:?Set the release owner supplied package version}" \
  --tag aep-backend:local \
  --load .
```

The version is a nonsecret build input passed to the existing setuptools-scm
package-specific override. Git is deliberately absent from the context, and an
empty version is rejected rather than silently relying on `0+unknown`. Derive
this input through the release/package owner; setting it is not release authority.
Do not import shared caches or add credentials as build arguments. uv disables
persistent package caches and uses public PyPI with the committed lock. Image
layers and exported build outputs remain the invoking builder owner's custody.
The local tag is for inspection; deployment consumes the independently approved
immutable image digest, not this tag. The release owner supplies source/revision
OCI annotations when publishing; this recipe supplies only the available package
version and descriptive labels. No push or publication is part of this recipe.

## Runtime contract and remaining proof

The default process is exactly:

```text
/opt/aep/venv/bin/python -I -B -m ai_support.case_worker run
```

SIGTERM reaches Python directly. The process owns its five-second graceful
shutdown; the worker chart owns ten-second termination, read-only root,
capability removal, seccomp, identity/trust mounts and fixed exec probes.
There is no image port publication or image health check. The process's only
HTTP listener is loopback `127.0.0.1:8791`: liveness is 200 and readiness remains
503 `credential_pending`, including when certificate files exist. Enrollment,
polling, Temporal/Case calls, migrations and agent execution are outside this
pending target. Mount credentials only at runtime through the chart's existing
protected interfaces; no credentials belong in the build context or image.

The current Linux/amd64 build and installed-process trial pass under ARM64
Docker Desktop emulation. The trial verifies 40 exact distributions, all seven
package resources including the embedded lock, installed import origins and
absence of the optional SDK, deployment peer and build environment. The actual
default process runs as UID/GID 65532 with a read-only root, no external network,
no mounts or published ports, removed capabilities and bounded CPU/memory/PIDs.
Fixed live/ready probes, rejected paths/methods/arguments, ten seconds of stable
pending readiness and graceful SIGTERM pass; exact container and output-image
removal is independently verified. Earlier build and harness failures are retained.

These are package and pending-process checks. Native AMD64 behavior, image
scanning/SBOM/signing, Kubernetes custody/enrollment and application readiness
remain separate validation obligations.

Relevant tool semantics are documented by
[uv's Docker guide](https://docs.astral.sh/uv/guides/integration/docker/),
[uv's synchronization options](https://docs.astral.sh/uv/reference/cli/#uv-sync),
[PyPA build](https://build.pypa.io/en/stable/),
[setuptools-scm configuration](https://setuptools-scm.readthedocs.io/en/latest/config/)
and [Docker build contexts](https://docs.docker.com/build/concepts/context/).
