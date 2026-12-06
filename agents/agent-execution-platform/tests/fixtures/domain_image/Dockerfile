ARG BUILDER_IMAGE=docker.io/library/golang@sha256:f5201dbbbfd769f9d2c034c0e0c06a91d08ea7a2cc44c12a9e009098d9fefc03
ARG RUNTIME_IMAGE=docker.io/library/debian@sha256:2c7d65beae867ab7d97e2dac88cd42dc17224fe1bc8e763c350bc2ce34962a1f

FROM ${BUILDER_IMAGE} AS builder
ENV CGO_ENABLED=0 GOOS=linux GOARCH=arm64 GOARM64=v8.0 \
    GOTOOLCHAIN=local GOMAXPROCS=2 GOFLAGS=-p=2 \
    GOPROXY=https://proxy.golang.org GOSUMDB=sum.golang.org
COPY modules.txt go-version /inputs/
RUN test "$(go env GOVERSION)" = "$(cat /inputs/go-version)" \
    && while read -r binary module checksum; do \
         go mod download -json "$module" > /tmp/module.json \
         && grep -F "\"Sum\": \"$checksum\"" /tmp/module.json >/dev/null \
         && go install -trimpath "$module" || exit 1; \
       done < /inputs/modules.txt \
    && go version -m /go/bin/minio /go/bin/mc > /inputs/build-info.txt

FROM ${RUNTIME_IMAGE}
COPY packages/ /tmp/packages/
COPY packages.sha256 /tmp/packages.sha256
RUN --network=none cd /tmp/packages \
    && sha256sum --check /tmp/packages.sha256 \
    && printf '#!/bin/sh\nexit 101\n' > /usr/sbin/policy-rc.d \
    && chmod 755 /usr/sbin/policy-rc.d \
    && dpkg --unpack /tmp/packages/*.deb \
    && DEBIAN_FRONTEND=noninteractive dpkg --configure -a \
    && test -z "$(dpkg --audit)" \
    && rm -rf /tmp/packages /tmp/packages.sha256 /var/lib/apt/lists/* \
    && rm -f /etc/ssl/private/* /etc/ssl/certs/ssl-cert-snakeoil.pem
COPY --from=builder /go/bin/minio /go/bin/mc /usr/local/bin/
COPY --from=builder /inputs/build-info.txt /usr/local/share/aep-domain-fixture/build-info.txt
COPY dependencies.json /usr/local/share/aep-domain-fixture/dependencies.json
USER 65532:65532
CMD ["pgbouncer", "--version"]
