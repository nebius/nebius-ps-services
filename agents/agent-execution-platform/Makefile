.DEFAULT_GOAL := all

.PHONY: all sync check check-backend check-deployment check-frontend check-design

all: check

sync:
	uv sync --locked
	uv sync --project deployment --locked
	npm --prefix frontend ci

check: check-backend check-deployment check-frontend check-design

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
	uv run --project tools/design-validation --locked python tools/design-validation/validate.py --project-root .
