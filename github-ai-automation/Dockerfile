# syntax=docker/dockerfile:1
FROM node:26-bookworm-slim@sha256:91800df00693b328158b9ed5ed77eb28d63afdba500fed37789eed57dc17e214 AS codex
ARG CODEX_VERSION
ARG CODEX_INTEGRITY
RUN test -n "$CODEX_VERSION" && test -n "$CODEX_INTEGRITY" \
    && CODEX_VERSION="$CODEX_VERSION" CODEX_INTEGRITY="$CODEX_INTEGRITY" node --input-type=module -e \
    'import fs from "node:fs"; import crypto from "node:crypto"; const v=process.env.CODEX_VERSION; if(!/^[0-9]+\.[0-9]+\.[0-9]+(?:-[A-Za-z0-9.-]+)?$/.test(v))throw Error("version"); const r=await fetch("https://registry.npmjs.org/@openai/codex/-/codex-"+v+".tgz",{redirect:"error"}); if(!r.ok)throw Error("download"); const b=Buffer.from(await r.arrayBuffer()); if("sha512-"+crypto.createHash("sha512").update(b).digest("base64")!==process.env.CODEX_INTEGRITY)throw Error("integrity"); fs.writeFileSync("/tmp/codex.tgz",b);' \
    && npm install --global --ignore-scripts /tmp/codex.tgz \
    && npm cache clean --force && rm /tmp/codex.tgz

FROM python:3.15-slim-bookworm@sha256:d774b04182cb28e408cc2857045ca7de23fcd4e813e901ea7c7038c0f43c8017
RUN apt-get update && apt-get install --yes --no-install-recommends git ripgrep ca-certificates libatomic1 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 agent && useradd --uid 10001 --gid 10001 --create-home agent
COPY --from=codex /usr/local/bin/node /usr/local/bin/node
COPY --from=codex /usr/local/lib/node_modules/@openai/codex /opt/codex
RUN ln -s /opt/codex/bin/codex.js /usr/local/bin/codex
COPY src/github_ai_automation/relay.py /opt/relay.py
USER 10001:10001
WORKDIR /home/agent
LABEL org.opencontainers.image.title="GitHub AI automation sandbox" \
      org.opencontainers.image.description="Finite non-root Codex worker and restricted inference relay"
ENTRYPOINT []
CMD ["codex", "--version"]
