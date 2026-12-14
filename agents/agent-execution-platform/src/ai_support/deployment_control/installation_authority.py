"""Fixed custodian-provisioned originals; filesystem custody does not confer approval."""

from __future__ import annotations

import hashlib
import os
import ssl
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from ai_support.contracts import canonical_json, strict_json
from ai_support.local_operators.inputs import parent_descriptor
from ai_support.login_credentials import KubernetesRuntime

from .installation_inputs import _capture
from .installation_intent_state import (
    _initial_preflight,
    _private,
    digest,
    protected,
    require,
    target_key,
    validate,
)
from .installation_originals import _review_inputs, _source_digests, _verifier_input
from .installation_verification import _selection
from .installation_witness import InstallationWitness
from .kubernetes_ownership import _tls_bytes
from .target_inputs import _pin

AUTHORITY_BYTES = 2 * 1024 * 1024


@dataclass(frozen=True, slots=True, repr=False)
class _Authority:
    root: Path
    raw: bytes
    transport_raw: bytes
    state_raw: bytes
    key: str

    @property
    def value(self):
        return strict_json(self.raw, max_bytes=AUTHORITY_BYTES)


def _target(value, intent, runtime):
    require(type(runtime) is KubernetesRuntime)
    require(
        runtime
        == KubernetesRuntime(
            runtime.api_origin, runtime.namespace, runtime.ca_file, runtime.token_file
        )
    )
    require(
        type(value) is dict
        and set(value) == {"api_origin", "ca_sha256", "cluster_namespace", "control_namespace"}
    )
    digest(value["ca_sha256"])
    cluster, control = _pin(value["cluster_namespace"]), _pin(value["control_namespace"])
    require(
        value["api_origin"] == runtime.api_origin
        and cluster.name == "kube-system"
        and cluster.uid == intent["cluster_uid"]
        and cluster.name != control.name
        and cluster.uid != control.uid
        and control.name == intent["control_namespace"] == runtime.namespace
    )


def _actual_transports(authority, runtime, witness):
    value = authority.value
    transport = strict_json(authority.transport_raw)
    require(type(witness) is InstallationWitness and witness._location() == value["witness"])
    ca = protected(runtime.ca_file, 65536)
    require(hashlib.sha256(ca).hexdigest() == value["target"]["ca_sha256"])
    _tls_bytes(ca)
    git_ca = protected(Path(transport["ca_file"]), 262144)
    require(hashlib.sha256(git_ca).hexdigest() == value["git_ca_sha256"])
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cadata=git_ca.decode("ascii"))
    require(context.cert_store_stats()["x509_ca"] > 0)
    credential = protected(Path(transport["credential_file"]), 4096)
    require(b":" in credential and all(32 <= item < 127 for item in credential))
    username, password = credential.split(b":", 1)
    require(username and password)
    require(
        Path(transport["git_executable"]).is_file()
        and os.access(transport["git_executable"], os.X_OK)
    )
    require(Path(transport["git_exec_path"]).is_dir())


def _load_authority(root, runtime, witness, original, selection, review, verifier):
    require(isinstance(root, Path) and root.is_absolute() and root == root.resolve())
    with parent_descriptor(root / "original-authority.json") as (parent, _):
        _private(os.fstat(parent), directory=True)
    raw = protected(root / "original-authority.json", AUTHORITY_BYTES)
    value = strict_json(raw, max_bytes=AUTHORITY_BYTES)
    require(
        type(value) is dict
        and set(value)
        == {
            "format",
            "intent",
            "repository",
            "expected_head",
            "witness",
            "target",
            "input_sha256",
            "git_ca_sha256",
        }
    )
    require(
        value["format"] == "aep.installation-original-authority.v1" and raw == canonical_json(value)
    )
    transport_raw = protected(root / "transport.json")
    transport = strict_json(transport_raw)
    require(transport_raw == canonical_json(transport))
    require(
        type(transport) is dict
        and set(transport) == {"git_executable", "git_exec_path", "ca_file", "credential_file"}
    )
    key = target_key(value["intent"])
    state_raw = canonical_json(
        {
            "format": "aep.installation-reservation.v3",
            "custody_directory": str(root),
            "intent": value["intent"],
            "repository": value["repository"],
            "transport": dict(transport, ca_sha256=value["git_ca_sha256"]),
            "expected_head": value["expected_head"],
            "witness": value["witness"],
            "phase": "bound",
            "candidate_commit": None,
        }
    )
    validate(state_raw, root, key)
    original, selection = _capture(original), _selection(selection)
    _review_inputs(review, original)
    _verifier_input(verifier)
    expected_digests = _source_digests(original, selection, review, verifier)
    require(value["input_sha256"] == [list(row) for row in expected_digests])
    digest(value["git_ca_sha256"])
    _target(value["target"], value["intent"], runtime)
    require(value["expected_head"] == value["intent"]["source_revision"])
    require(value["intent"]["deployment_id"] == original.expected_deployment_id)
    require(value["intent"]["environment_id"] == original.expected_environment_id)
    authority = _Authority(root, raw, transport_raw, state_raw, key)
    _actual_transports(authority, runtime, witness)
    _initial_preflight(root, key, state_raw)
    return authority, original, selection, expected_digests


def _recheck_authority(authority, runtime, witness):
    require(protected(authority.root / "original-authority.json", AUTHORITY_BYTES) == authority.raw)
    require(protected(authority.root / "transport.json") == authority.transport_raw)
    _actual_transports(authority, runtime, witness)


def _outside(prefix, paths):
    parts = PurePosixPath(prefix).parts
    for path in paths:
        other = PurePosixPath(path).parts
        require(parts[: len(other)] != other and other[: len(parts)] != parts)


def _join_originals(authority, reviewed, selection, review, target, expected_digests):
    value, content = authority.value, reviewed.content
    intent = value["intent"]
    profile, plan, release = (
        strict_json(raw) for raw in (content.profile, content.plan, content.release)
    )
    observed = strict_json(reviewed.review.intent_bytes)
    revision = strict_json(content.assembly.configuration.revision_bytes)
    require(reviewed.input_sha256 == expected_digests)
    require(
        intent["source_revision"]
        == value["expected_head"]
        == reviewed.review.merge_commit_sha
        == revision["commit_sha"]
    )
    require(observed["source"] == "direct_git")
    require(
        intent["configuration_sha256"]
        == content.configuration_sha256
        == observed["configuration_digest"]
    )
    require(
        intent["release_sha256"]
        == content.manifest_sha256
        == reviewed.review.release_manifest_digest
        == plan["release_manifest_digest"]
    )
    require(
        intent["deployment_id"]
        == profile["metadata"]["name"]
        == plan["deployment_id"]
        == observed["deployment_id"]
        == target.deployment_id
    )
    require(intent["environment_id"] == observed["environment_id"] == target.environment_id)
    require(
        intent["control_namespace"]
        == profile["spec"]["namespace_bindings"]["control"]
        == target.control_namespace.name
    )
    require(
        release["release_instance_id"] == selection.release_instance_id
        and release["mode"] == "install"
        and release["chart_id"] == "chart:aep"
    )
    require(
        release["namespace"] == intent["release_namespace"]
        and release["release_name"] == intent["release_name"]
    )
    require(release["delivery_owner"] == intent["owner"])
    require(release["owner_id"] == plan["owner_id"] == profile["metadata"]["owner"])
    require(
        release["cluster_binding"] == plan["cluster_binding"] == profile["spec"]["cluster_binding"]
    )
    require(plan["configuration_digest"] == content.configuration_sha256)
    repositories = profile["spec"]["configuration_repositories"]
    selected = [
        row for row in repositories if row["binding_id"] == review.expected_repository_binding_id
    ]
    require(len(selected) == 1 and selected[0] == strict_json(review.raw_repository_binding))
    services = [
        row
        for row in profile["spec"]["services"]
        if row["binding_id"] == selected[0]["service_binding_id"]
    ]
    require(len(services) == 1 and services[0] == strict_json(review.raw_service_binding))
    require(selected[0]["environment_id"] == intent["environment_id"])
    require(observed["repository_binding_id"] == selected[0]["binding_id"])
    require(value["repository"]["ref"] != "refs/heads/" + selected[0]["target_branch"])
    _outside(
        value["repository"]["prefix"],
        [
            review.application_directory,
            *(path for row in repositories for path in row["allowed_config_paths"]),
        ],
    )
    expected_target = value["target"]
    require(
        target.api_origin == expected_target["api_origin"]
        and target.ca_sha256 == expected_target["ca_sha256"]
    )
    for name in ("cluster_namespace", "control_namespace"):
        pinned, actual = expected_target[name], getattr(target, name)
        require((actual.name, actual.uid) == (pinned["name"], pinned["uid"]))
