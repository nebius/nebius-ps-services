"""Keep backend image inputs aligned with the wheel package data."""

import tomllib
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]


def test_backend_image_context_includes_the_declared_wheel_resources():
    metadata = tomllib.loads((PROJECT / "pyproject.toml").read_text())
    resources = metadata["tool"]["setuptools"]["package-data"]["ai_support"]
    rules = (PROJECT / "deploy/backend/Dockerfile.dockerignore").read_text().splitlines()
    assert set("!src/ai_support/" + pattern for pattern in resources) == {
        rule for rule in rules if rule.startswith("!src/ai_support/data/")
    }
