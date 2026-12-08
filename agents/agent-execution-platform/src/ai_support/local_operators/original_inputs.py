"""Closed protected-file CLI inputs; these bytes grant no installation authority."""

from __future__ import annotations

from dataclasses import fields
from datetime import UTC, datetime
from pathlib import Path
from threading import Event

from ai_support.deployment_control.installation_inputs import (
    MAX_BYTES,
    InstallationHistoryInput,
    InstallationOriginalInputs,
    InstallationReviewInputs,
    InstallationVerifier,
    _capture,
)
from ai_support.deployment_control.installation_verification import (
    MAX_PREVIEW_VALUES_BYTES,
    ProductPreviewSelection,
    _selection,
)
from ai_support.deployment_control.installation_witness import InstallationWitness
from ai_support.login_credentials import KubernetesRuntime
from ai_support.s3_io import ObjectStoreBinding

from .inputs import closed, protected_read, require, timestamp
from .journal_storage import JournalStorage


def _path(value):
    require(type(value) is str and 0 < len(value) <= 4096)
    result = Path(value)
    require(result.is_absolute() and ".." not in result.parts)
    return result


def _file(value, limit=MAX_BYTES):
    return protected_read(_path(value), limit)


def _record(value, names):
    require(type(value) is dict and set(value) == set(names))
    return value


def _pairs(value, convert, maximum, *, byte_budget=None):
    require(type(value) is list and len(value) <= maximum)
    result, seen, total = [], set(), 0
    for pair in value:
        require(type(pair) is list and len(pair) == 2)
        name, item = pair
        require(type(name) is str and 0 < len(name) <= 4096 and name not in seen)
        seen.add(name)
        converted = convert(item)
        if byte_budget is not None:
            require(type(converted) is bytes)
            total += len(converted)
            require(total <= byte_budget)
        result.append((name, converted))
    return tuple(result)


def _carrier(kind, value):
    """Only the three fixed original carriers, never a caller-selected type."""
    require(
        kind in (InstallationOriginalInputs, InstallationHistoryInput, InstallationReviewInputs)
    )
    _record(value, (field.name for field in fields(kind)))
    result, total = {}, 0
    for field in fields(kind):
        item = value[field.name]
        if field.type == "bytes":
            result[field.name] = _file(item)
            total += len(result[field.name])
            if kind is InstallationOriginalInputs:
                require(total <= 16 * MAX_BYTES)
        elif field.type == "Path":
            result[field.name] = _path(item)
        elif field.type == "str":
            require(type(item) is str and 0 < len(item) <= 4096)
            result[field.name] = item
        elif field.type == "str | None":
            require(item is None or type(item) is str and 0 < len(item) <= 4096)
            result[field.name] = item
        elif field.name in {"artifact_bytes_by_id", "workload_identity_artifact_bytes_by_id"}:
            result[field.name] = _pairs(item, _file, 120, byte_budget=16 * MAX_BYTES)
        elif field.name in {"payload_paths", "evidence_paths"}:

            def relative(path):
                require(type(path) is str and 0 < len(path) <= 4096)
                return path

            result[field.name] = _pairs(item, relative, 2048)
        elif field.name == "historical_manifest_inputs":
            result[field.name] = _pairs(
                item, lambda row: _carrier(InstallationHistoryInput, row), 32
            )
        else:
            raise ValueError("original_operator_input_field")
    return kind(**result)


def _load_inputs(path: Path, expected_format):
    """Load protected references; the concrete context authenticates every original."""
    value = closed(
        protected_read(path, MAX_BYTES),
        {
            "format",
            "environment_root",
            "private_directory",
            "runtime",
            "original_inputs",
            "selection",
            "review_inputs",
            "verifier",
            "witness",
            "expires_at",
        },
        limit=MAX_BYTES,
    )
    require(value["format"] == expected_format)
    expires = timestamp(value["expires_at"])
    require(0 < (expires - datetime.now(UTC)).total_seconds() <= 420)
    original = _capture(_carrier(InstallationOriginalInputs, value["original_inputs"]))
    review = _carrier(InstallationReviewInputs, value["review_inputs"])
    selected = _record(
        value["selection"], (field.name for field in fields(ProductPreviewSelection))
    )
    selection = ProductPreviewSelection(
        selected["release_instance_id"],
        _pairs(
            selected["values_by_release"],
            lambda file: _file(file, MAX_PREVIEW_VALUES_BYTES),
            500,
            byte_budget=64 * MAX_BYTES,
        ),
        *(
            _file(selected[name])
            for name in (
                "candidate_worker_builds",
                "retained_worker_builds",
                "expected_release_owners",
            )
        ),
    )
    _selection(selection)
    runtime = _record(value["runtime"], {"api_origin", "namespace", "ca_file", "token_file"})
    runtime = KubernetesRuntime(
        **{
            **runtime,
            "ca_file": _path(runtime["ca_file"]),
            "token_file": _path(runtime["token_file"]),
        }
    )
    verified = _record(value["verifier"], {"cosign_path", "cosign_sha256"})
    verifier = InstallationVerifier(_path(verified["cosign_path"]), verified["cosign_sha256"])
    witness = _record(value["witness"], {"binding_file", "ca_file", "ca_sha256"})
    binding = ObjectStoreBinding.from_mapping(
        closed(
            _file(witness["binding_file"]),
            {
                "storage_binding_id",
                "endpoint_url",
                "region",
                "bucket",
                "namespace",
                "access_key_id",
                "secret_access_key",
                "session_token",
                "ca_bundle",
            },
        )
    )
    require(binding.ca_bundle is None)
    arguments = dict(
        environment_root=_path(value["environment_root"]),
        private_directory=_path(value["private_directory"]),
        runtime=runtime,
        original_inputs=original,
        selection=selection,
        review_inputs=review,
        verifier=verifier,
        cancel_event=Event(),
        expires_at=expires,
    )
    # Construct the owned witness last, after all other structural parsing succeeds.
    arguments["witness"] = InstallationWitness(
        JournalStorage(binding, _file(witness["ca_file"]), witness["ca_sha256"])
    )
    return arguments


def load_operator_inputs(path: Path):
    """Protected enrollment inputs; authentication remains with the concrete owner."""
    return _load_inputs(path, "aep.original-local-operators-inputs.v1")


def load_journal_publication_inputs(path: Path):
    """Protected runtime publication inputs; no raw journal or database selectors."""
    return _load_inputs(path, "aep.original-local-journal-publication-inputs.v1")


def load_journal_observation_inputs(path: Path):
    """Protected runtime observation inputs; no migration credentials or selectors."""
    return _load_inputs(path, "aep.original-local-journal-observation-inputs.v1")


def load_journal_migration_inputs(path: Path):
    """Protected original attachment/freeze inputs; migration custody is mandatory."""
    return _load_inputs(path, "aep.original-local-journal-migration-inputs.v1")
