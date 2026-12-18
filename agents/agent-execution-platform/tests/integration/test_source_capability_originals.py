"""Signed source declarations through real local TLS review; no active publication.

This independent original-input ceremony does not initialize a database, issue
provider credentials, exercise acquisition or qualify current Knowledge access.
"""

import dataclasses

import pytest
from tests.fixtures.reviewed_installation_originals import (
    ReviewedOriginals,
    observed_children,
    owned_directory,
)
from tests.fixtures.source_capability_originals import declared_originals, source_pins
from tests.integration.test_installation_originals import arguments, execute
from tests.integration.test_installation_originals import package_resources as package_resources
from tests.integration.test_installation_originals import verifier as verifier
from tests.unit.test_installation_preview import (
    current_package_resources as current_package_resources,
)

from ai_support.configuration_artifacts import _schemas
from ai_support.configuration_native_resources import _payload
from ai_support.contracts import canonical_json, strict_json
from ai_support.knowledge.current_source_capability import _declarations

pytestmark = pytest.mark.local_network


@pytest.fixture
def trial(package_resources, monkeypatch):
    declared_originals(monkeypatch)
    with owned_directory() as directory, observed_children(monkeypatch):
        value = ReviewedOriginals(directory)
        try:
            yield value
        finally:
            value.close()


def test_real_signatures_and_review_bind_source_declarations_only(trial, verifier):
    pins = source_pins(trial.original)
    observed = execute(arguments(trial, verifier))
    assert observed.content.configuration_sha256 == pins["configuration_digest"]
    assert observed.content.manifest_sha256 == pins["release_manifest_digest"]
    schema = _schemas()[0]
    profile = _payload(trial.original.raw_payload, schema)
    scope = strict_json(trial.original.raw_registry)["source_capability_profiles"][0]
    metadata = _declarations(
        profile,
        strict_json(trial.original.raw_manifest),
        trial.original.raw_registry,
        schema=schema,
        scope=tuple(
            scope[key] for key in ("tenant_id", "application_project_id", "environment_id")
        ),
        source_profile_id=scope["source_profile_id"],
        corpus_id=scope["corpus_id"],
    )
    assert metadata["scope_sha256"] == pins["scope_sha256"]
    assert metadata["registry_sha256"] == pins["registry_sha256"]
    assert trial.calls and all(call["method"] == "GET" for call in trial.calls)
    assert not hasattr(observed, "publication_id")


def test_same_length_source_substitution_cannot_reuse_signed_originals(trial, verifier):
    registry = strict_json(trial.original.raw_registry)
    scope = registry["source_capability_profiles"][0]
    scope["object"]["commit_sha1"] = "b" * 40
    values = arguments(trial, verifier)
    replacement = canonical_json(registry)
    assert len(replacement) == len(trial.original.raw_registry)
    values["original_inputs"] = dataclasses.replace(trial.original, raw_registry=replacement)
    with pytest.raises(ValueError):
        execute(values)
