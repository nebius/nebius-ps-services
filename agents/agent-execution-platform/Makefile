.DEFAULT_GOAL := all

GO ?= go
TEMPORAL_JOBS ?= 2
TEMPORAL_ENV = GOTOOLCHAIN=local GOWORK=off GOMAXPROCS=$(TEMPORAL_JOBS)
TEMPORAL_OFFLINE = $(TEMPORAL_ENV) GOPROXY=off GONOPROXY=none GOSUMDB=off

.PHONY: all sync sync-temporal check check-offline check-backend check-deployment check-frontend check-design check-temporal check-temporal-toolchain prepare-domain-fixture

all: check

sync: sync-temporal
	uv sync --locked
	uv sync --project deployment --locked
	uv sync --project tools/design-validation --locked
	npm --prefix frontend ci
	npm --prefix frontend/tools/openapi ci

check: check-backend check-deployment check-frontend check-design check-temporal

check-temporal-toolchain:
	@version=$$($(TEMPORAL_ENV) "$(GO)" env GOVERSION) && { \
		test "$$version" = go1.26.11 || { \
			printf 'Temporal requires Go 1.26.11; found %s\n' "$$version" >&2; exit 1; \
		}; \
	}

# Networked dependency preparation; toolchain installation stays explicit.
sync-temporal: check-temporal-toolchain
	cd deploy/temporal && $(TEMPORAL_ENV) "$(GO)" mod download
	# The offline tidy check also loads tests of dependencies, whose modules are
	# listed in go.sum only; download does not fetch them, so resolve them here.
	cd deploy/temporal && $(TEMPORAL_ENV) "$(GO)" mod tidy -diff
	cd deploy/temporal && $(TEMPORAL_ENV) "$(GO)" mod verify

# No Go module/toolchain downloads; populate the cache with sync-temporal first.
check-temporal: check-temporal-toolchain
	@root=$$($(TEMPORAL_ENV) "$(GO)" env GOROOT) && \
		files=$$("$$root/bin/gofmt" -l deploy/temporal/cmd deploy/temporal/internal) && \
		{ test -z "$$files" || { printf '%s\n' "$$files"; exit 1; }; }
	cd deploy/temporal && $(TEMPORAL_OFFLINE) "$(GO)" mod verify
	cd deploy/temporal && $(TEMPORAL_OFFLINE) "$(GO)" mod tidy -diff
	cd deploy/temporal && $(TEMPORAL_OFFLINE) "$(GO)" test -mod=readonly -p=$(TEMPORAL_JOBS) ./...
	cd deploy/temporal && $(TEMPORAL_OFFLINE) "$(GO)" vet -mod=readonly -p=$(TEMPORAL_JOBS) ./...
	cd deploy/temporal && $(TEMPORAL_OFFLINE) "$(GO)" build -mod=readonly -p=$(TEMPORAL_JOBS) -o /dev/null ./cmd/aep-temporal-server

# Explicit networked preparation; ordinary tests never build or pull this image.
prepare-domain-fixture:
	python3 tests/fixtures/domain_image/prepare.py prepare

# Portable checks; Docker/local-network integration remains part of `check`.
check-offline:
	uv run --locked ruff check src tests scripts
	uv run --locked pytest -m 'not slow and not e2e and not external and not local_network'
	uv run --locked python scripts/smoke-wheel.py
	uv run --project deployment --locked ruff check deployment/src deployment/tests deployment/scripts
	uv run --project deployment --locked pytest deployment/tests -m 'not slow and not e2e and not external and not local_network'
	uv run --project deployment --locked python deployment/scripts/smoke-wheel.py
	$(MAKE) check-frontend check-design check-temporal

check-backend:
	uv run --locked ruff check src tests scripts
	uv run --locked pytest
	uv run --locked python scripts/smoke-wheel.py

check-deployment:
	$(MAKE) -C deployment check smoke-wheel

check-frontend:
	npm --prefix frontend run lint
	npm --prefix frontend run format
	npm --prefix frontend run typecheck
	npm --prefix frontend test
	npm --prefix frontend run build

check-design:
	uv run --project tools/design-validation --locked python tools/design-validation/validate.py --project-root . $(if $(DESIGN_REPORT),--json-output "$(DESIGN_REPORT)")
	uv run --project tools/design-validation --locked ruff check tools/design-validation
	uv run --project tools/design-validation --locked ruff format --check tools/design-validation
	uv run --project tools/design-validation --locked pytest tools/design-validation/tests
