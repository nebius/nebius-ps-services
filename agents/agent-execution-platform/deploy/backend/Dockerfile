# Linux/amd64 only. Both external images are pinned to reviewed manifest digests.
FROM ghcr.io/astral-sh/uv:0.13.10@sha256:e6f7bcfb74272969c1540d61db9dca207e65d348554ffd7bf4398495d88f8c9f AS uv
FROM docker.io/library/python:3.12.16-slim-trixie@sha256:4a68d3169325c47e1bafbb86425220f03fbdff6f079a419e8d39407183288217 AS build

COPY --from=uv /uv /usr/local/bin/uv
ENV UV_NO_CONFIG=1 \
    UV_PYTHON_DOWNLOADS=never \
    UV_KEYRING_PROVIDER=disabled \
    UV_DEFAULT_INDEX=https://pypi.org/simple \
    UV_NO_CACHE=1 \
    UV_LINK_MODE=copy \
    PYTHONDONTWRITEBYTECODE=1
WORKDIR /build
ARG TARGETPLATFORM
ARG AEP_VERSION
RUN test "$TARGETPLATFORM" = linux/amd64 && test -n "$AEP_VERSION"

COPY pyproject.toml uv.lock ./
# Locked validation also needs the local peer's static dependency metadata.
COPY deployment/pyproject.toml ./deployment/pyproject.toml
# Build tools come from the same lock; the optional deployment peer is not a build tool.
RUN UV_PROJECT_ENVIRONMENT=/opt/aep/build-venv uv sync --locked \
    --only-group dev --no-install-project --no-install-package aep-deployment \
    --no-build --python /usr/local/bin/python3.12
COPY README.md MANIFEST.in LICENSE ./
COPY src/ ./src/
# The ordinary setuptools owner invokes src/_aep_build.py; no second resolver.
RUN SETUPTOOLS_SCM_PRETEND_VERSION_FOR_AGENT_EXECUTION_PLATFORM="$AEP_VERSION" \
    /opt/aep/build-venv/bin/python -I -B -m build --no-isolation --wheel --outdir /wheels .

# Materialize only ordinary runtime dependencies, then install the exact local wheel.
RUN UV_PROJECT_ENVIRONMENT=/opt/aep/venv uv sync --locked \
    --no-default-groups --no-install-project --no-build --python /usr/local/bin/python3.12 \
    && uv pip install --python /opt/aep/venv/bin/python --offline --no-deps --no-index /wheels/*.whl \
    && uv pip check --python /opt/aep/venv/bin/python
RUN /opt/aep/venv/bin/python -I -B -c \
    "import importlib.resources as r; from pathlib import Path; assert r.files('ai_support').joinpath('data/agent-runtime.uv.lock').read_bytes() == Path('/build/uv.lock').read_bytes()"

FROM docker.io/library/python:3.12.16-slim-trixie@sha256:4a68d3169325c47e1bafbb86425220f03fbdff6f079a419e8d39407183288217 AS runtime
ARG AEP_VERSION
LABEL org.opencontainers.image.title="Agent Execution Platform backend" \
      org.opencontainers.image.description="Pending Case-worker process; readiness remains credential_pending" \
      org.opencontainers.image.version="$AEP_VERSION"
WORKDIR /opt/aep
COPY --from=build /opt/aep/venv /opt/aep/venv
USER 65532:65532
STOPSIGNAL SIGTERM
# Liveness/readiness belong to the product chart's fixed worker exec probes.
HEALTHCHECK NONE
ENTRYPOINT ["/opt/aep/venv/bin/python", "-I", "-B", "-m", "ai_support.case_worker"]
CMD ["run"]
