.DEFAULT_GOAL := all

.PHONY: all sync check check-offline check-backend check-deployment check-charts check-frontend check-design prepare-domain-fixture

all: check

sync:
	uv sync --locked
	uv sync --project deployment --locked
	uv sync --project tools/design-validation --locked
	npm --prefix frontend ci
	npm --prefix frontend/tools/openapi ci

check: check-backend check-deployment check-charts check-frontend check-design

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
	$(MAKE) check-charts check-frontend check-design

check-backend:
	uv run --locked ruff check src tests scripts
	uv run --locked pytest
	uv run --locked python scripts/smoke-wheel.py

check-deployment:
	$(MAKE) -C deployment check smoke-wheel

check-charts:
	uv run --locked ruff check deploy/charts
	uv run --locked ruff format --check deploy/charts
	uv run --locked pytest deploy/charts/aep-foundation/tests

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
