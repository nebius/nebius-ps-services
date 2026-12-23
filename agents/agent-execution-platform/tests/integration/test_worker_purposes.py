"""Six-purpose loopback mTLS correspondence; no dispatch or enrollment authority."""

import ssl
from dataclasses import replace

import pytest
from tests.fixtures.lifecycle_identity import Issuer, Listener
from tests.fixtures.lifecycle_identity import request as http_request
from tests.unit.test_worker_credentials import cleanup_custody as cleanup_custody
from tests.unit.test_worker_purposes import materialize

from ai_support.deployment_control import current_worker_credential_contract as wire
from ai_support.deployment_control.current_worker_purposes import PURPOSES


@pytest.mark.local_network
@pytest.mark.parametrize("purpose", PURPOSES)
def test_actual_tls_peer_matches_only_exact_installed_purpose(tmp_path, purpose):
    assert len(PURPOSES) == 6
    issuer = Issuer(tmp_path)
    root = tmp_path / "identity"
    root.mkdir(mode=0o700)
    results = {p: materialize(root, issuer, p) for p in PURPOSES}
    value, _, _, install, installed = results[purpose]

    class Boundary:
        def run(self, scope, callback):
            wire.check_transport_binding(scope, value, install, installed)
            return {"correspondence_only": True}

    listener = Listener(issuer, Boundary())
    with listener:
        for other in PURPOSES:
            directory = root / other.directory_name
            with listener.client(
                (directory / "installed/chain.pem", directory / "prepared/key.pem")
            ) as client:
                status, _ = http_request(
                    client,
                    {"X-Worker-Purpose": purpose.operation, "X-Client-Cert": "not-authority"},
                )
            assert status == (200 if other == purpose else 403)
        scope = listener.seen[PURPOSES.index(purpose)]
        with pytest.raises(wire.CredentialContractError):
            wire.check_transport_binding(
                {"type": "http", "headers": scope["headers"]}, value, install, installed
            )
        with pytest.raises(wire.CredentialContractError):
            wire.check_transport_binding(
                scope, replace(value, pod=replace(value.pod, uid="other-pod")), install, installed
            )
        for bad in (issuer.issue(expired=True), Issuer(tmp_path).issue()):
            with listener.client(bad) as client, pytest.raises((ssl.SSLError, OSError)):
                http_request(client)
    assert not listener.thread.is_alive() and listener.socket.fileno() == -1
