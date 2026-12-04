"""Offline boundaries for two-stage onboarding and renewable credential custody."""

import copy
import json
from types import SimpleNamespace as NS

import pytest

from nebius_cxcli import secretstash
from nebius_cxcli import tailscale_dependencies as deps
from nebius_cxcli import tailscale_onboarding as onboarding
from nebius_cxcli.tailscale_config import validate
from test_tailscale import accept, row
from test_tailscale import guest as guest  # noqa: F401


def test_request_is_exact_pure_and_credential_independent(monkeypatch):
    monkeypatch.setattr(secretstash, "sdk_context", lambda *a, **k: pytest.fail("credential read"))
    value = row()
    request = onboarding.request(value)
    assert request["request"]["approve_tags"] == ["tag:router"]
    assert request["request"]["oauth_scopes"] == [
        "auth_keys",
        "devices:core",
        "devices:routes:read",
    ]
    assert request["request"]["access_grants"] == [
        {"src": ["group:users"], "dst": ["10.20.0.0/24"], "ip": ["tcp:443"]}
    ]
    assert "TEST_TAILSCALE_SECRET" not in json.dumps(request)
    value["tailscale"]["auth"] = {
        "mode": "oauth",
        "secretstash": {"project_id": "p", "secret_id": "secret", "version_id": "v2"},
    }
    assert onboarding.fingerprint(value) == request["intent_sha256"]
    value["tailscale"]["policy"]["rules"][0]["ports"] = ["22"]
    with pytest.raises(ValueError, match="stale"):
        onboarding.assert_accepted(value)
    accept(value)
    onboarding.assert_accepted(value)


def test_handoff_explains_oauth_custody_and_admin_managed_tags(monkeypatch):
    monkeypatch.setattr(secretstash, "sdk_context", lambda *a, **k: pytest.fail("credential read"))
    value = linked()["infra"]["components"][0]
    value["tailscale"]["auth"]["client_secret_ref"] = "env:PRIVATE_REFERENCE"
    request = onboarding.request(value)
    before = copy.deepcopy(request)
    summary = onboarding.handoff(request)
    assert "OAuth: provide client_id and client_secret" in summary
    assert "used for enrollment and device management" in summary
    assert "SecretStash: oauth" in summary
    assert "storage destination, not credentials" in summary
    assert "owners: administrator-managed" in summary
    assert "for the exact gateway tags" in summary
    assert len(summary.split()) <= 250
    assert "auth_keys, devices:core, devices:routes:read" in summary
    assert "PRIVATE_REFERENCE" not in summary
    assert request == before
    assert request["intent_sha256"] == onboarding.fingerprint(value)


def test_handoff_preserves_explicit_owners_and_individual_grants():
    value = row()
    value["tailscale"]["policy"]["tag_owners"] = ["group:network-admins"]
    value["tailscale"]["policy"]["rules"].extend(
        [
            {
                "sources": ["group:ops"],
                "destinations": ["10.20.0.5/32"],
                "protocol": "all",
                "ports": [],
            },
            {
                "sources": ["group:monitoring"],
                "destinations": ["10.20.0.6/32"],
                "protocol": "icmp",
                "ports": [],
            },
        ]
    )
    summary = onboarding.handoff(onboarding.request(value))
    assert "owners: group:network-admins" in summary
    assert "administrator-managed" not in summary
    assert "group:users -> 10.20.0.0/24: tcp:443" in summary
    assert "group:ops -> 10.20.0.5/32: all protocols and ports" in summary
    assert "group:monitoring -> 10.20.0.6/32: icmp:*" in summary
    assert "protected env:NAME or file:PATH references" in summary
    assert "SecretStash" not in summary


@pytest.mark.parametrize(
    "approval,automatic", [("external", True), ("external", False), ("api", False)]
)
def test_handoff_distinguishes_route_approval_choices(approval, automatic):
    value = row()
    value["tailscale"]["approval"] = approval
    value["tailscale"]["policy"]["auto_approve"] = automatic
    summary = onboarding.handoff(onboarding.request(value))
    if approval == "api":
        assert "delegate approval to cxcli (devices:routes)" in summary
        assert "devices:routes:read" not in summary
    elif automatic:
        assert "configure autoApprovers" in summary
        assert "10.20.0.0/24: tag:router" in summary
    else:
        assert "manually approve the advertised subnets on each gateway" in summary


def test_auth_key_handoff_does_not_request_oauth_or_secretstash():
    value = row()
    value["tailscale"]["auth"] = {"mode": "auth-key"}
    value["inputs"]["replicas"] = 1
    summary = onboarding.handoff(onboarding.request(value))
    assert "Gateways: 1" in summary
    assert (
        "one single-use, non-ephemeral, tagged auth key and its API key ID per gateway" in summary
    )
    assert (
        "OAuth" not in summary and "client_secret" not in summary and "SecretStash" not in summary
    )
    assert "separate API access for retirement" in summary


def test_auth_key_api_approval_requests_separate_management_credentials():
    value = linked()["infra"]["components"][0]
    value["tailscale"]["auth"]["mode"] = "auth-key"
    value["tailscale"]["approval"] = "api"
    summary = onboarding.handoff(onboarding.request(value))
    assert "one single-use, non-ephemeral, tagged auth key" in summary
    assert "OAuth: provide client_id and client_secret" in summary
    assert "used for API management" in summary
    assert "SecretStash: oauth" in summary
    assert "Scopes: auth_keys, devices:core, devices:routes" in summary
    assert "create single-use gateway enrollment keys" not in summary


def test_draft_handoff_identifies_missing_fields():
    value = row()
    value["tailscale"] = {"stage": "infrastructure", "routes": ["10.20.0.0/24"]}
    summary = onboarding.handoff(onboarding.request(value))
    assert "DRAFT: complete these fields before sending: tailnet, tags, onboarding.owner" in summary
    assert "policy.rules" in summary
    assert "Draft for review; missing fields must be completed before approval" in summary
    assert "Please approve this" not in summary


def test_handoff_escapes_nonprinting_unicode_but_preserves_international_text():
    value = row()
    value["tailscale"]["stage"] = "infrastructure"
    value["tailscale"]["onboarding"]["purpose"] = "Accès privé 日本語 \u009b31m \u202e"
    validate(value)
    summary = onboarding.handoff(onboarding.request(value))
    assert "Accès privé 日本語" in summary
    assert "\u009b" not in summary and "\u202e" not in summary
    assert "\\x9b31m" in summary and "\\u202e" in summary


def test_markdown_handoff_renders_literal_text_and_separate_access_rules():
    from markdown_it import MarkdownIt

    value = row()
    value["tailscale"]["stage"] = "infrastructure"
    value["tailscale"]["onboarding"]["purpose"] = "Use <developers> and `cluster-a` only; ```"
    value["tailscale"]["policy"]["rules"].append(
        {
            "sources": ["group:ops"],
            "destinations": ["10.20.0.5/32"],
            "protocol": "tcp",
            "ports": ["22"],
        }
    )
    validate(value)
    request = onboarding.request(value)
    tokens = MarkdownIt().parse(onboarding.markdown(request))
    literal_blocks = [token.content for token in tokens if token.type == "code_block"]
    assert literal_blocks == [onboarding.handoff(request) + "\n"]
    assert "<developers>" in literal_blocks[0]
    assert (
        "group:users -> 10.20.0.0/24: tcp:443\n  group:ops -> 10.20.0.5/32: tcp:22"
        in literal_blocks[0]
    )
    json_blocks = [
        token.content for token in tokens if token.type == "fence" and token.info == "json"
    ]
    assert not json_blocks
    assert "Complete request JSON" not in onboarding.markdown(request)


@pytest.mark.parametrize("json_output", [False, True])
def test_request_cli_and_exports_preserve_complete_json(tmp_path, monkeypatch, json_output):
    from typer.testing import CliRunner

    from nebius_cxcli import cli
    from nebius_cxcli.tailscale_cli_io import emit

    commands, value, path, writes = handoff_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(commands, "emit", emit)
    # Keep explicit JSON intact when testing the complete structured request.
    monkeypatch.setattr(cli.console, "width", 1000)
    value["tailscale"]["onboarding"]["purpose"] = "[bold]literal[/bold]\n\x1b[31m"
    expected = onboarding.request(value)
    out = tmp_path / "handoff"
    args = ["request", str(path), "--out", str(out)] + (["--json"] if json_output else [])
    result = CliRunner().invoke(commands.app, args)
    assert result.exit_code == 0, result.output
    if json_output:
        assert json.loads(result.output) == expected
        assert "--- Copy for the Tailscale administrator ---" not in result.output
    else:
        summary = result.output
        assert summary.startswith("--- Copy for the Tailscale administrator ---")
        assert "Complete request JSON" not in summary
        assert '"intent_sha256"' not in summary
        assert expected["intent_sha256"] in summary
        assert "--- Copy for the Tailscale administrator ---" in summary
        assert "[bold]literal[/bold]\\n\\u001b[31m" in summary
        assert "\x1b" not in summary
        assert "Full details: --json" in summary
    assert not writes and path.read_text() == "initial"
    exported = out / "tailscale-admin-request.json"
    markdown = out / "tailscale-admin-request.md"
    assert json.loads(exported.read_text()) == expected
    contents = markdown.read_text()
    assert "    " + onboarding.handoff(expected).splitlines()[0] in contents
    assert "```json" not in contents
    assert "Complete request JSON" not in contents
    assert exported.stat().st_mode & 0o777 == 0o600
    assert markdown.stat().st_mode & 0o777 == 0o600
    assert out.stat().st_mode & 0o777 == 0o700


def test_rules_preserve_separate_source_destination_ports():
    value = row()
    value["tailscale"]["policy"]["rules"].append(
        {
            "sources": ["group:ops"],
            "destinations": ["10.20.0.5/32"],
            "protocol": "tcp",
            "ports": ["22"],
        }
    )
    grants = onboarding.request(value)["request"]["access_grants"]
    assert len(grants) == 2
    assert grants[0]["ip"] == ["tcp:443"] and grants[1]["src"] == ["group:ops"]
    assert grants[1]["dst"] == ["10.20.0.5/32"]


def test_vpn_style_grant_is_scoped_and_requires_new_approval():
    value = row()
    value["tailscale"]["policy"]["rules"][0].update(protocol="all", ports=[])
    validate(value)
    with pytest.raises(ValueError, match="stale"):
        onboarding.assert_accepted(value)
    request = onboarding.request(value)
    assert request["request"]["access_grants"] == [
        {"src": ["group:users"], "dst": ["10.20.0.0/24"], "ip": ["*"]}
    ]
    assert "does not revoke" in request["request"]["policy_note"]
    accept(value)
    onboarding.assert_accepted(value)


@pytest.mark.parametrize(
    "change",
    [
        {"sources": ["*"]},
        {"destinations": ["*"]},
        {"destinations": ["10.99.0.0/24"]},
        {"sources": []},
        {"destinations": []},
        {"ports": ["443"]},
        {"ports": ["*"]},
    ],
)
def test_vpn_style_rules_reject_unscoped_or_ambiguous_input(change):
    value = row()
    rule = value["tailscale"]["policy"]["rules"][0]
    rule.update(protocol="all", ports=[])
    rule.update(change)
    with pytest.raises(ValueError):
        validate(value)


def test_infrastructure_can_be_draft_but_active_cannot_skip_handoff():
    value = row()
    value["tailscale"] = {"stage": "infrastructure", "routes": ["10.20.0.0/24"]}
    validate(value)
    assert onboarding.request(value)["status"] == "DRAFT"
    value["tailscale"]["stage"] = "active"
    with pytest.raises(ValueError):
        validate(value)


def linked():
    value = row()
    value["tailscale"]["stage"] = "infrastructure"
    value["tailscale"]["auth"] = {
        "mode": "oauth",
        "secretstash": {
            "project_id": "project-test",
            "component_instance": "ts-oauth",
            "secret_name": "oauth",
        },
    }
    return {"infra": {"components": [value]}, "apps": {"components": []}}


def test_linked_container_is_metadata_only_without_kubernetes_or_eso():
    payload = linked()
    assert deps.materialize(payload) == ["ts-oauth"]
    assert deps.materialize(payload) == []
    assert deps.dependencies(payload)["ts"]["inputs"] == {
        "parent_id": "project-test",
        "create_initial_versions": False,
        "secrets": [{"name": "oauth"}],
    }
    assert payload["apps"]["components"] == []
    with pytest.raises(ValueError, match="Cannot remove"):
        deps.assert_removal_allowed(payload, {"ts-oauth"})
    assert deps.skipped_new_dependencies(payload, {"ts"}, {"ts-oauth"}) == {"ts-oauth"}
    assert deps.skipped_new_dependencies(payload, {"ts"}, set()) == set()
    payload["infra"]["components"][0]["tailscale"]["auth"] = {"mode": "oauth"}
    deps.prune_unreferenced(payload, {"ts-oauth"})
    assert len(payload["infra"]["components"]) == 1


def test_original_secret_version_is_used_even_after_primary_changes(tmp_path, monkeypatch):
    reads = []

    def read(ref):
        reads.append(copy.deepcopy(ref))
        version = ref.get("version_id", "primary-new")
        return version, {
            "client_id": "original" if version == "v1" else "replacement",
            "client_secret": "test-fixture",
        }

    monkeypatch.setattr(secretstash, "payload", read)
    auth = {"secretstash": {"project_id": "p", "secret_id": "s"}}
    pin = {
        "source": "secretstash",
        "project_id": "p",
        "secret_id": "s",
        "version_id": "v1",
        "client_id": "original",
    }
    assert secretstash.oauth_pair(auth, base=tmp_path, binding=pin)[0] == "original"
    assert reads[-1]["version_id"] == "v1"
    assert secretstash.oauth_pair(auth, base=tmp_path)[0] == "replacement"


def test_new_operation_selects_current_primary_after_original_recovery(tmp_path, monkeypatch):
    from nebius_cxcli import tailscale_api

    configured = {"source": "reference", "client_id": "new", "client_secret_ref": "env:NEW"}
    api = tailscale_api.TailscaleAPI(row()["tailscale"], base_dir=tmp_path)
    api.bind_credential({**configured, "client_id": "old"})
    api.token = "fixture"
    monkeypatch.setattr(tailscale_api, "oauth_pair", lambda *a, **k: ("new", "fixture", configured))
    assert api.credential_binding() == configured
    assert not api.token


def test_guest_contract_excludes_controller_credential_binding(enrollment_case):
    from nebius_cxcli.tailscale_enrollment import contract

    c = enrollment_case
    c.resume()
    guest = contract(c.own["enrollment"])
    assert guest["schema"] == 1
    assert "credential" not in guest and "key_retired" not in guest
    assert c.own["enrollment"]["key_retired"]


def test_workload_identity_preserves_rotating_projected_path(tmp_path, monkeypatch):
    from nebius.base.service_account.federated_credentials import FileFederatedCredentials

    from nebius_cxcli.workload_identity import workload_identity_sdk

    first, second = tmp_path / "first", tmp_path / "second"
    first.write_text("fixture-first")
    second.write_text("fixture-second")
    token = tmp_path / "token"
    token.symlink_to(first)
    reader = FileFederatedCredentials(str(token))
    captured = {}

    class Bearer:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        def set_channel(self, sdk):
            captured["sdk"] = sdk

    monkeypatch.setattr("nebius.aio.token.federated_credentials.FederatedCredentialsBearer", Bearer)
    monkeypatch.setattr("nebius.sdk.SDK", lambda **kwargs: NS(**kwargs))
    sdk = workload_identity_sdk(service_account_id="sa", token_file=token, parent_id="p")
    assert captured["sdk"] is sdk and captured["federated_credentials"] == str(token)
    assert reader.credentials() == "fixture-first"
    token.unlink()
    token.symlink_to(second)
    assert reader.credentials() == "fixture-second"


def test_explicit_workload_identity_failure_never_uses_cli(tmp_path, monkeypatch):
    from nebius_cxcli.sdk_auth import init_nebius_sdk

    monkeypatch.setattr("subprocess.run", lambda *a, **k: pytest.fail("CLI fallback"))
    monkeypatch.setattr(
        "nebius_cxcli.workload_identity.workload_identity_sdk",
        lambda **kw: (_ for _ in ()).throw(RuntimeError("unavailable")),
    )
    for key in (
        "NEBIUS_AUTH_CREDENTIALS_FILE",
        "NEBIUS_IAM_TOKEN",
        "NEBIUS_PROFILE",
        "NEBIUS_SERVICE_ACCOUNT_ID",
        "CXCLI_NEBIUS_DELEGATE_ID",
    ):
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(RuntimeError, match="unavailable"):
        init_nebius_sdk(
            parent_id="p",
            workload_identity={"service_account_id": "sa", "token_file": str(tmp_path / "token")},
        )


from test_tailscale_recovery import enrollment_case as enrollment_case  # noqa: E402, F401


def handoff_fixture(tmp_path, monkeypatch):
    from nebius_cxcli import tailscale_onboarding_cli as commands

    value = row()
    value["tailscale"]["stage"] = "infrastructure"
    value["tailscale"]["auth"] = {"mode": "oauth"}
    path = tmp_path / "config.yaml"
    path.write_text("initial")
    payload = {"infra": {"components": [copy.deepcopy(value)]}}
    writes = []
    cli = NS(
        _load_config_payload=lambda _: payload,
        _write_runtime_payload_config=lambda p, v, **kw: writes.append((copy.deepcopy(v), kw)),
    )
    paths = NS(config_path=path, project_dir=tmp_path, reports_dir=tmp_path / "reports")
    monkeypatch.setattr(commands, "load", lambda *a: (cli, payload, paths, value))
    monkeypatch.setattr(commands, "emit", lambda *a: None)
    return commands, value, path, writes


def test_noninteractive_handoff_saves_approved_reference_without_reading_it(tmp_path, monkeypatch):
    commands, value, path, writes = handoff_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(
        "nebius_cxcli.tailscale_config.secret", lambda *a, **kw: pytest.fail("secret read")
    )
    commands.onboarding_configure.__wrapped__(
        path,
        interactive=False,
        approval_reference="approved-ticket",
        accepted_fingerprint=onboarding.fingerprint(value),
        client_id="client",
        client_secret_ref="env:ADMIN_DELIVERED",
    )
    saved = writes[0][0]["infra"]["components"][0]
    assert writes[0][1]["expected_bytes"] == b"initial"
    assert saved["tailscale"]["stage"] == "active"
    onboarding.assert_accepted(saved)


def test_noninteractive_handoff_json_is_one_document(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from nebius_cxcli.tailscale_cli_io import emit

    commands, value, path, writes = handoff_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(commands, "emit", emit)
    result = CliRunner().invoke(
        commands.app,
        [
            "configure",
            str(path),
            "--no-interactive",
            "--json",
            "--approval-reference",
            "ticket",
            "--accepted-fingerprint",
            onboarding.fingerprint(value),
            "--client-id",
            "client",
            "--client-secret-ref",
            "env:ADMIN_DELIVERED",
        ],
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["status"] == "CONFIGURED"
    assert len(writes) == 1


def test_wrong_handoff_fingerprint_writes_nothing(tmp_path, monkeypatch):
    commands, _value, path, writes = handoff_fixture(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="fingerprint"):
        commands.onboarding_configure.__wrapped__(
            path,
            interactive=False,
            approval_reference="ticket",
            accepted_fingerprint="0" * 64,
            client_id="client",
            client_secret_ref="env:ADMIN_DELIVERED",
        )
    assert not writes


@pytest.mark.parametrize(
    "option",
    [
        {"import_to_secretstash": True},
        {"secret_version": "version-a"},
        {"nebius_service_account_id": "sa-a"},
        {"import_operation_id": "operation-a"},
    ],
)
def test_secretstash_options_cannot_be_silently_ignored(tmp_path, monkeypatch, option):
    commands, value, path, writes = handoff_fixture(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="SecretStash"):
        commands.onboarding_configure.__wrapped__(
            path,
            interactive=False,
            approval_reference="ticket",
            accepted_fingerprint=onboarding.fingerprint(value),
            client_id="client",
            client_secret_ref="env:ADMIN_DELIVERED",
            **option,
        )
    assert not writes


def test_invalid_handoff_is_rejected_before_import(tmp_path, monkeypatch):
    commands, value, path, writes = handoff_fixture(tmp_path, monkeypatch)
    value["tailscale"]["approval"] = "unsupported"
    payload = {"infra": {"components": [copy.deepcopy(value)]}}
    cli, _, paths, _ = commands.load(path)
    cli._load_config_payload = lambda _: payload
    monkeypatch.setattr(
        "nebius_cxcli.tailscale_secret_import.import_pair",
        lambda *a, **kw: pytest.fail("import effect"),
    )
    with pytest.raises(ValueError, match="approval"):
        commands.onboarding_configure.__wrapped__(
            path,
            interactive=False,
            approval_reference="ticket",
            accepted_fingerprint=onboarding.fingerprint(value),
            secret_id="secret-a",
            import_to_secretstash=True,
            client_id="client",
            client_secret_ref="env:ADMIN_DELIVERED",
        )
    assert not writes


def test_credential_free_retirement_requires_explicit_never_activated_proof(tmp_path):
    from nebius_cxcli.tailscale_retirement import retire_members

    record = {
        "activation_started": False,
        "lifecycle": "infrastructure-ready",
        "members": {"a": {}},
    }
    journal = NS(value={"gateways": {"ts": record}}, save=lambda: None)
    owner = NS(open=lambda: journal, api=lambda _: pytest.fail("Tailscale credential read"))
    retire_members(owner, row(), {}, NS())
    assert record["lifecycle"] == "retiring"
    del record["activation_started"]
    with pytest.raises(pytest.fail.Exception, match="credential read"):
        retire_members(owner, row(), {}, NS())
