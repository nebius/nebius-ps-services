from __future__ import annotations

import json
import os
import socket
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from nebius_vpngw.vm_ha_credentials import (
    VM_HA_CREDENTIAL_MAX_BYTES,
    VMHACredentialIdentity,
    VMHACredentialIdentityError,
    VMHACredentialSet,
    preflight_vm_ha_credentials,
)


def _credential_payload(
    *,
    service_account_id: str = "service-account-a",
    authorized_key_id: str = "authorized-key-a",
    private_value: str = "never-report-this-private-value",
) -> bytes:
    return json.dumps(
        {
            "subject-credentials": {
                "iss": service_account_id,
                "sub": service_account_id,
                "kid": authorized_key_id,
            },
            "private-key": private_value,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _private_file(path: Path, payload: bytes) -> Path:
    path.write_bytes(payload)
    path.chmod(0o600)
    return path


class _SDK:
    def __init__(
        self,
        *,
        service_account_id: str = "service-account-a",
        project_id: str = "project-a",
        service_account_name: str = "gateway-ha",
        failure: Exception | None = None,
    ) -> None:
        self.service_account_id = service_account_id
        self.project_id = project_id
        self.service_account_name = service_account_name
        self.failure = failure
        self.calls: list[dict[str, object]] = []
        self.closed = False

    def whoami(self, **kwargs: object) -> SimpleNamespace:
        self.calls.append(kwargs)

        def wait() -> SimpleNamespace:
            if self.failure is not None:
                raise self.failure
            metadata = SimpleNamespace(
                id=self.service_account_id,
                parent_id=self.project_id,
                name=self.service_account_name,
            )
            return SimpleNamespace(
                service_account_profile=SimpleNamespace(info=SimpleNamespace(metadata=metadata))
            )

        return SimpleNamespace(wait=wait)

    def sync_close(self) -> None:
        self.closed = True


def _reader(path: Path) -> SimpleNamespace:
    subject = json.loads(path.read_text(encoding="utf-8"))["subject-credentials"]
    return SimpleNamespace(
        service_account_id=subject["sub"],
        public_key_id=subject["kid"],
    )


def test_preflight_authenticates_one_source_and_binds_both_nodes(tmp_path: Path) -> None:
    node_a = _private_file(tmp_path / "node-a.json", _credential_payload(private_value="a"))
    sdks: list[_SDK] = []

    def sdk_factory(*, credentials_file_name: str) -> _SDK:
        assert Path(credentials_file_name) == node_a
        sdk = _SDK()
        sdks.append(sdk)
        return sdk

    with patch("nebius_vpngw.nebius.sdk.build_credentials_file_sdk", side_effect=sdk_factory):
        verified = preflight_vm_ha_credentials(
            ("node-b", "node-a"),
            source_path=node_a,
            project_id="project-a",
            requested_service_account_name="gateway-ha",
            expected_uid=os.getuid(),
            reader_factory=_reader,
        )

    assert [node.node_id for node in verified.nodes] == ["node-a", "node-b"]
    assert verified.service_account_id == "service-account-a"
    assert verified.authorized_key_id == "authorized-key-a"
    assert verified.project_id == "project-a"
    assert all(node.service_account_name == "gateway-ha" for node in verified.nodes)
    assert len(verified.resource_bindings()) == 6
    assert len(sdks) == 1
    assert all(sdk.closed and len(sdk.calls) == 1 for sdk in sdks)
    assert all(sdk.calls[0]["retries"] == 1 for sdk in sdks)
    assert all(sdk.calls[0]["auth_options"] for sdk in sdks)


@pytest.mark.parametrize(
    ("peer_path", "peer_digest", "reason"),
    [
        (Path("/operator/other.json"), "d" * 64, "source-path-mismatch"),
        (Path("/operator/credentials.json"), "e" * 64, "credential-digest-mismatch"),
    ],
)
def test_credential_set_requires_one_source_and_digest(
    peer_path: Path,
    peer_digest: str,
    reason: str,
) -> None:
    def identity(node_id: str, path: Path, digest: str) -> VMHACredentialIdentity:
        return VMHACredentialIdentity(
            node_id=node_id,
            source_path=path,
            credential_sha256=digest,
            service_account_id="service-account-a",
            authorized_key_id="authorized-key-a",
            project_id="project-a",
            service_account_name="gateway-ha",
        )

    with pytest.raises(VMHACredentialIdentityError, match=reason):
        VMHACredentialSet(
            nodes=(
                identity("node-a", Path("/operator/credentials.json"), "d" * 64),
                identity("node-b", peer_path, peer_digest),
            )
        )


def test_preflight_rejects_unsafe_file_before_sdk_creation(tmp_path: Path) -> None:
    node_a = _private_file(tmp_path / "node-a.json", _credential_payload())
    node_a.chmod(0o644)
    calls = 0

    def sdk_factory(**_kwargs: object) -> _SDK:
        nonlocal calls
        calls += 1
        return _SDK()

    with (
        pytest.raises(VMHACredentialIdentityError, match="file-unsafe"),
        patch("nebius_vpngw.nebius.sdk.build_credentials_file_sdk", side_effect=sdk_factory),
    ):
        preflight_vm_ha_credentials(
            ("node-a", "node-b"),
            source_path=node_a,
            project_id="project-a",
            expected_uid=os.getuid(),
            reader_factory=_reader,
        )

    assert calls == 0


def test_preflight_rejects_oversized_file_before_sdk_creation(tmp_path: Path) -> None:
    node_a = _private_file(
        tmp_path / "node-a.json",
        b"x" * (VM_HA_CREDENTIAL_MAX_BYTES + 1),
    )
    calls = 0

    def sdk_factory(**_kwargs: object) -> _SDK:
        nonlocal calls
        calls += 1
        return _SDK()

    with (
        pytest.raises(VMHACredentialIdentityError, match="file-oversized"),
        patch("nebius_vpngw.nebius.sdk.build_credentials_file_sdk", side_effect=sdk_factory),
    ):
        preflight_vm_ha_credentials(
            ("node-a", "node-b"),
            source_path=node_a,
            project_id="project-a",
            expected_uid=os.getuid(),
            reader_factory=_reader,
        )

    assert calls == 0


def test_preflight_sanitizes_sdk_failure_and_closes_client(tmp_path: Path) -> None:
    secret = "never-report-this-private-value"
    node_a = _private_file(tmp_path / "node-a.json", _credential_payload(private_value=secret))
    sdk = _SDK(failure=RuntimeError(f"remote failure included {secret}"))

    with (
        pytest.raises(VMHACredentialIdentityError) as captured,
        patch("nebius_vpngw.nebius.sdk.build_credentials_file_sdk", return_value=sdk),
    ):
        preflight_vm_ha_credentials(
            ("node-a", "node-b"),
            source_path=node_a,
            project_id="project-a",
            expected_uid=os.getuid(),
            reader_factory=_reader,
        )

    assert captured.value.reason == "identity-unverified"
    assert secret not in str(captured.value)
    assert sdk.closed


@pytest.mark.parametrize("factory_failure", [False, True])
@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        (TimeoutError("PRIVATE_DETAIL"), "provider-timeout"),
        (ConnectionError("PRIVATE_DETAIL"), "provider-unavailable"),
        (socket.gaierror("PRIVATE_DETAIL"), "dns-unavailable"),
        (RuntimeError("PRIVATE_DETAIL"), "identity-unverified"),
    ],
)
def test_identity_probe_classifies_unavailable_evidence_without_changing_credentials(
    tmp_path: Path, failure: Exception, reason: str, factory_failure: bool
) -> None:
    path = _private_file(tmp_path / "credential.json", _credential_payload())
    original = path.read_bytes()
    sdk = _SDK(failure=failure)

    def factory(**_kwargs: object) -> _SDK:
        if factory_failure:
            raise failure
        return sdk

    with (
        pytest.raises(VMHACredentialIdentityError) as caught,
        patch("nebius_vpngw.nebius.sdk.build_credentials_file_sdk", side_effect=factory),
    ):
        preflight_vm_ha_credentials(
            ("node-a", "node-b"),
            source_path=path,
            project_id="project-a",
            reader_factory=_reader,
        )
    assert caught.value.reason == reason
    assert "PRIVATE_DETAIL" not in str(caught.value)
    assert path.read_bytes() == original
    assert sdk.closed is not factory_failure


@pytest.mark.parametrize(
    ("code", "reason"),
    [
        ("UNAUTHENTICATED", "authentication-failed"),
        ("PERMISSION_DENIED", "authorization-failed"),
        ("DEADLINE_EXCEEDED", "provider-timeout"),
        ("UNAVAILABLE", "provider-unavailable"),
    ],
)
def test_identity_probe_preserves_typed_provider_failure_category(
    tmp_path: Path, code: str, reason: str
) -> None:
    from grpc import StatusCode
    from nebius.aio.service_error import RequestError

    path = _private_file(tmp_path / "credential.json", _credential_payload())
    cause = RequestError(SimpleNamespace(code=StatusCode[code]))  # type: ignore[arg-type]
    wrapped = RuntimeError("PRIVATE_DETAIL")
    wrapped.__cause__ = cause
    sdk = _SDK(failure=wrapped)
    with (
        pytest.raises(VMHACredentialIdentityError) as caught,
        patch("nebius_vpngw.nebius.sdk.build_credentials_file_sdk", return_value=sdk),
    ):
        preflight_vm_ha_credentials(
            ("node-a", "node-b"),
            source_path=path,
            project_id="project-a",
            reader_factory=_reader,
        )
    assert caught.value.reason == reason
    assert "PRIVATE_DETAIL" not in str(caught.value)
    assert sdk.closed


@pytest.mark.parametrize(
    "reason",
    [
        "authorization-failed",
        "provider-timeout",
        "provider-unavailable",
        "dns-unavailable",
        "identity-unverified",
    ],
)
def test_identity_recovery_agrees_for_exception_and_ha_result(tmp_path: Path, reason: str) -> None:
    import shlex

    from nebius_vpngw.deploy.recovery import Invocation, advice

    config = tmp_path / "gateway's HA config.yaml"
    invocation = Invocation("apply", config, project="project-a", region="region-a")
    direct = advice(invocation, VMHACredentialIdentityError(reason))
    projected = advice(invocation, codes=("runtime-credential-" + reason,))
    assert direct.mapping() == projected.mapping()
    assert direct.reason_code == "runtime-credential-" + reason
    assert shlex.split(direct.repair_command) == [
        "nebius-vpngw",
        "apply",
        "--local-config-file",
        str(config),
        "--project-id",
        "project-a",
        "--region",
        "region-a",
        "--repair",
    ]
    assert direct.repair_prerequisite
    if reason != "authorization-failed":
        assert "invalid" not in direct.reason


@pytest.mark.parametrize(
    ("profile", "reason"),
    [
        ({"service_account_id": "service-account-b"}, "service-account-mismatch"),
        ({"project_id": "project-b"}, "project-mismatch"),
        ({"service_account_name": "gateway-other"}, "requested-service-account-mismatch"),
    ],
)
def test_preflight_rejects_authenticated_identity_mismatch(
    tmp_path: Path, profile: dict[str, str], reason: str
) -> None:
    node_a = _private_file(tmp_path / "node-a.json", _credential_payload())
    sdk = _SDK(**profile)

    with (
        pytest.raises(VMHACredentialIdentityError) as captured,
        patch("nebius_vpngw.nebius.sdk.build_credentials_file_sdk", return_value=sdk),
    ):
        preflight_vm_ha_credentials(
            ("node-a", "node-b"),
            source_path=node_a,
            project_id="project-a",
            requested_service_account_name="gateway-ha",
            expected_uid=os.getuid(),
            reader_factory=_reader,
        )

    assert captured.value.reason == reason
    assert sdk.closed


@pytest.mark.parametrize(
    ("project_id", "reason"),
    [("project-a", "sdk-close-failed"), ("project-b", "project-mismatch")],
)
def test_preflight_close_failure_preserves_identity_failure(
    tmp_path: Path, project_id: str, reason: str
) -> None:
    path = _private_file(tmp_path / "credential.json", _credential_payload())
    private_detail = "PRIVATE_PROVIDER_DETAIL"

    class FailingCloseSDK(_SDK):
        def sync_close(self) -> None:
            super().sync_close()
            raise RuntimeError(private_detail)

    sdk = FailingCloseSDK(project_id=project_id)
    with (
        pytest.raises(VMHACredentialIdentityError) as captured,
        patch("nebius_vpngw.nebius.sdk.build_credentials_file_sdk", return_value=sdk),
    ):
        preflight_vm_ha_credentials(
            ("node-a", "node-b"),
            source_path=path,
            project_id="project-a",
            expected_uid=os.getuid(),
            reader_factory=_reader,
        )

    assert captured.value.reason == reason
    assert private_detail not in str(captured.value)
    if reason == "sdk-close-failed":
        assert captured.value.__suppress_context__
    assert len(sdk.calls) == 1
    assert sdk.closed
