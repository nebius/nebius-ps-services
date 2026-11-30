# Disposable evaluation toolchain; no credentials, source checkout or results.
FROM node:24-bookworm@sha256:49f7adaf9f1574bc45c20ea317139b39a59d7e758d0e93745e112fd85cb42623 AS node
FROM python:3.12-bookworm@sha256:5f0cc9bc924d72614831d2b1575de5d7c4114609a0d42ca60dfc2f0abca10dd6
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && apt-get update \
    && apt-get install -y --no-install-recommends rsync \
    && rm -rf /var/lib/apt/lists/* \
    && npm install --global --ignore-scripts --no-audit --no-fund \
       @openai/codex@0.172.0 @anthropic-ai/claude-code@2.1.325 \
    && node /usr/local/lib/node_modules/@anthropic-ai/claude-code/install.cjs \
    && codex --version && claude --version \
    && npm cache clean --force \
    && useradd --uid 1000 --create-home evaluator
USER 1000:1000
WORKDIR /work
ENV PYTHONDONTWRITEBYTECODE=1
CMD ["python3", "--version"]
