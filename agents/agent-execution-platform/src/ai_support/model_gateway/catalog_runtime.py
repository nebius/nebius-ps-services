"""Protected startup references for one catalog gateway; never an authority issuer."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from ai_support.contracts import ContractRegistry, strict_json
from ai_support.deployment_control.inputs import identity, protected_read
from ai_support.login_credentials import KubernetesRuntime
from ai_support.model_connections.catalog_policy import load_catalog_approvals
from ai_support.model_connections.credential_policy import load_approvals

from .catalog_executor import worker_inputs
from .contracts import revision

CONFIG_BYTES = 64 * 1024
POLICY_BYTES = 2 * 1024 * 1024
_FILES = ("deployment_profile_file", "staging_approvals_file", "catalog_approvals_file")
_FIELDS = {
    *_FILES,
    "control",
    "custody",
    "deployment_id",
    "environment_id",
    "registration_id",
    "expected_designation_revision",
    "expected_boot_epoch",
    "poll_interval_seconds",
}
_CONTROL = {"origin", "certificate_file", "key_file", "ca_file"}
_CUSTODY = {"api_origin", "namespace", "ca_file", "token_file"}
_ERROR = "Invalid catalog gateway configuration"


@dataclass(frozen=True, slots=True, repr=False)
class CatalogRuntime:
    """Detached input snapshot; the actual boot still checks current authority."""

    gateway_inputs: Mapping[str, object]
    poll_interval_seconds: int | float


def _closed(value, fields):
    if type(value) is not dict or set(value) != fields:
        raise ValueError(_ERROR)
    return value


def _text(value, maximum=4096):
    if (
        type(value) is not str
        or not 0 < len(value.encode("utf-8", "strict")) <= maximum
        or any(ord(char) < 32 or ord(char) == 127 for char in value)
    ):
        raise ValueError(_ERROR)
    return value


def _path(value):
    value = _text(value)
    path = Path(value)
    if (
        not path.is_absolute()
        or str(path) != value
        or value.startswith("//")
        or ".." in path.parts
        or value.endswith("/")
    ):
        raise ValueError(_ERROR)
    return path


def load_catalog_runtime(path: str | Path) -> CatalogRuntime:
    """Read bounded protected originals, validate their joins, and detect drift.

    The existing reader checks the opened leaf and its owner/mode. The reread is
    a drift check, not an atomic multi-file or ancestor-integrity guarantee.
    Custody tokens and TLS credentials remain owned by their existing consumers.
    """
    try:
        if not isinstance(path, (str, Path)):
            raise ValueError(_ERROR)
        source = _path(str(path))
        raw = protected_read(source, CONFIG_BYTES)
        value = _closed(strict_json(raw, max_bytes=CONFIG_BYTES), _FIELDS)
        control = _closed(value["control"], _CONTROL)
        custody = _closed(value["custody"], _CUSTODY)
        deployment_id = identity(value["deployment_id"])
        environment_id = identity(value["environment_id"])
        registration_id = identity(value["registration_id"])
        designation = revision(value["expected_designation_revision"])
        boot = revision(value["expected_boot_epoch"], zero=True)
        interval = value["poll_interval_seconds"]
        worker_inputs(asyncio.Event(), interval)
        custody_runtime = KubernetesRuntime(
            api_origin=_text(custody["api_origin"], 2048),
            namespace=custody["namespace"],
            ca_file=_path(custody["ca_file"]),
            token_file=_path(custody["token_file"]),
        )
        inputs = {
            "control_origin": _text(control["origin"], 2048),
            "certificate_file": _path(control["certificate_file"]),
            "key_file": _path(control["key_file"]),
            "ca_file": _path(control["ca_file"]),
            "custody_runtime": custody_runtime,
            "deployment_id": deployment_id,
            "environment_id": environment_id,
            "registration_id": registration_id,
            "expected_designation_revision": designation,
            "expected_boot_epoch": boot,
        }
        references = [_path(value[name]) for name in _FILES]
        if len({source, *references}) != 4:
            raise ValueError(_ERROR)
        captured = [(source, CONFIG_BYTES, raw)]
        documents = []
        for reference in references:
            content = protected_read(reference, POLICY_BYTES)
            captured.append((reference, POLICY_BYTES, content))
            documents.append(strict_json(content, max_bytes=POLICY_BYTES))
        deployment, staging_document, catalog_document = documents
        registry = ContractRegistry()
        registry.validate("DeploymentProfile", deployment)
        staging = load_approvals(staging_document, deployment, registry)
        approvals = load_catalog_approvals(catalog_document, deployment, registry, staging)
        if approvals is None or not approvals.approved_scopes(environment_id):
            raise ValueError(_ERROR)
        inputs["approvals"] = approvals
        for reference, limit, original in captured:
            if protected_read(reference, limit) != original:
                raise ValueError(_ERROR)
        return CatalogRuntime(MappingProxyType(inputs), interval)
    except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError):
        raise ValueError(_ERROR) from None
