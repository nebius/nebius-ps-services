"""Unsigned native declarations and passive original-verifier observations.

The data builders do not sign, reserve connections or create current authority.
Their symbolic IDs are test data. Real-original callers reserve first and only
then call native_profile with the actual ID and retained canonical request.
"""

from __future__ import annotations

import copy
import json
import os
import stat
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

from tests.unit.test_configuration_references import documents, reseal

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control.configuration_inputs import digest

ROOT = Path(__file__).resolve().parents[2]
SMTP_MODES = {
    "smtp_password": "password",
    "smtp_app_password": "app_password",
    "smtp_expiring_token": "expiring_token",
    "service_oauth": "oauth",
    "delegated_oauth": "oauth",
}


def example(name):
    rows = json.loads((ROOT / "docs/contracts/fixtures/domain.json").read_bytes())["fixtures"]
    return copy.deepcopy(next(row["value"] for row in rows if row["name"] == name))


def install_native_declarations(payload, registry, manifest, *, transport, auth_profile=None):
    """Extend the given documents before signing, preserving unrelated rows.

    No IntegrationProfile is inserted. All returned rows refer to these newly
    installed declarations. The caller reseals after completing its mutations.
    """
    assert transport in {"rest", "smtp"}
    assert registry["schema_version"] == 4
    smtp = transport == "smtp"
    mode = auth_profile or ("smtp_password" if smtp else "service_api_key")
    prefix = "native-" + transport
    target = {"kind": "smtp" if smtp else "provider_api", "definition_id": prefix + "-adapter"}
    for rows, field, identity in (
        (payload["spec"]["services"], "binding_id", prefix + "-destination"),
        (registry["authentication_profiles"], "profile_id", prefix + "-authentication"),
        (registry["policies"], "policy_id", prefix + "-policy"),
        (registry["tools"], "tool_id", prefix + "-tool"),
        (payload["spec"]["integration_profiles"], "profile_id", prefix + "-profile"),
    ):
        assert not any(row[field] == identity for row in rows), "fixture declaration collision"
    assert not any(row["target"] == target for row in registry["native_protocols"])
    if smtp:
        assert not any(row["template_id"] == "native.smtp.send.v1" for row in registry["actions"])
    binding = example("ServiceBinding-valid")
    binding.update(
        binding_id=prefix + "-destination",
        kind="smtp" if smtp else "github",
        endpoint=None if smtp else "https://API.example.invalid:443",
        secret_refs=[],
    )
    payload["spec"]["services"].append(binding)
    scheme = {
        "none": "none",
        "service_api_key": "bearer_api_key",
        "service_oauth": "oauth_client_credentials",
        "delegated_oauth": "oauth_authorization_code",
        "github_app": "github_installation",
        "workload_identity": "workload",
        "smtp_password": "smtp_password",
        "smtp_app_password": "smtp_app_password",
        "smtp_expiring_token": "smtp_expiring_token",
    }[mode]
    authentication = {
        "profile_id": prefix + "-authentication",
        "target": copy.deepcopy(target),
        "auth_profile": mode,
        "credential_scheme": scheme,
        "identity_verifier_id": None if mode == "none" else prefix + "-unqualified-verifier",
        "issuer_binding_id": None,
        "client_registration": "none",
        "allowed_destination_binding_ids": [binding["binding_id"]],
        "allowed_resource_ids": [],
        "scope_ceiling": [],
        "refresh_policy": "none",
        "qualification_evidence_ref": prefix + "-unqualified-authentication",
    }
    registry["authentication_profiles"].append(authentication)
    policy = example("PolicyProfile-valid")
    policy.update(policy_id=prefix + "-policy")
    action = None
    if smtp:
        action = example("ActionTemplate-valid")
        action.update(
            template_id="native.smtp.send.v1",
            executor_id=prefix + "-executor",
            allowed_target_types=["smtp"],
            remote_idempotency="reconcile_only",
            compensation_template_id=None,
            effect_class="publication",
            approval_requirement="human_gated",
        )
        registry["actions"].append(action)
        policy["allowed_action_template_ids"] = [action["template_id"]]
        policy["human_gated_action_ids"] = [action["template_id"]]
    registry["policies"].append(policy)
    tool = example("capability-ToolDefinition")
    schema = next(row for row in manifest["artifacts"] if row["artifact_id"] == "schema:aep-schema")
    metadata = next(
        row for row in manifest["artifacts"] if row["artifact_id"] == "policy:aep-policy"
    )
    # A product-original producer may already have a small, actual schema blob.
    schema = next(
        (row for row in manifest["artifacts"] if row["artifact_id"] == "mcp-review-object-schema"),
        schema,
    )
    for field in ("input_schema", "output_schema"):
        tool[field + "_artifact_id"] = schema["artifact_id"]
        tool[field + "_digest"] = schema["digest"]
    tool.update(
        tool_id=prefix + "-tool",
        name="submit_email" if smtp else "read_item",
        kind="domain",
        server_id=None,
        effect_class="effect" if smtp else "passive_read",
        authorization_policy_id=policy["policy_id"],
        execution_route_id=prefix + "-route",
        action_template_id=None if action is None else action["template_id"],
        model_metadata_artifact_id=metadata["artifact_id"],
        model_metadata_digest=metadata["digest"],
    )
    registry["tools"].append(tool)
    image = next(
        row
        for row in manifest["artifacts"]
        if row["kind"] == "image" and row["origin"] == "first_party"
    )
    definition = {
        "target": target,
        "transport": transport,
        "protocol_revision": "native-fixture-v1",
        "purpose": "email_submission" if smtp else "agent_tools",
        "enabled": True,
        "auth_profiles": [mode],
        "service_kinds": [binding["kind"]],
        "implementation": {"artifact_id": image["artifact_id"], "digest": image["digest"]},
        "tool_bindings": [
            {
                "tool_id": tool["tool_id"],
                "tool_definition_sha256": digest(canonical_json(tool)),
                "authorization_policy_sha256": digest(canonical_json(policy)),
                "action_template_sha256": None
                if action is None
                else digest(canonical_json(action)),
                "action_target_type": None if action is None else "smtp",
                "execution_route_id": tool["execution_route_id"],
                "executor_id": None if action is None else action["executor_id"],
                "operations": ["submit_email"]
                if smtp
                else [
                    {
                        "operation_id": "read-item",
                        "method": "GET",
                        "path_segments": [{"literal": "items"}, {"parameter": "item_id"}],
                        "query_parameter_names": ["include"],
                    }
                ],
            }
        ],
        "protocol_policy": {
            "port_tls_pairs": [
                {"port": 465, "tls_mode": "implicit_tls"},
                {"port": 587, "tls_mode": "starttls_required"},
            ],
            "minimum_tls": "1.2",
            "bdat": False,
        }
        if smtp
        else {
            "allowed_ports": [443, 8443],
            "redirects": "deny",
            "credential_destination": "selected_binding_origin",
        },
    }
    registry["native_protocols"].append(definition)
    return SimpleNamespace(
        payload=payload,
        registry=registry,
        manifest=manifest,
        definition=definition,
        tool=tool,
        policy=policy,
        action=action,
        authentication=authentication,
        binding=binding,
        profile_id=prefix + "-profile",
        artifact_bytes_by_id={},
    )


def native_request(declarations, *, application_project_id, environment_id, identity_binding):
    """Fresh ConnectionCreate data; unresolved SMTP OAuth is intentional."""
    from tests.integration.backend.test_credential_connections import (
        configuration,
        smtp_configuration,
    )

    mode = declarations.authentication["auth_profile"]
    protocol = SimpleNamespace(
        project=application_project_id,
        identity={
            "identity_id": None if identity_binding is None else identity_binding["identity_id"]
        },
    )
    value = (
        smtp_configuration(protocol, mode, SMTP_MODES[mode])
        if declarations.definition["transport"] == "smtp"
        else configuration(protocol)
    )
    value.update(
        environment_id=environment_id,
        target=copy.deepcopy(declarations.definition["target"]),
        integration_profile_id=declarations.profile_id,
        authentication_profile_id=declarations.authentication["profile_id"],
        auth_profile=mode,
        destination_binding_id=declarations.binding["binding_id"],
    )
    if value["smtp_profile"] is not None:
        value["smtp_profile"].update(profile_id="native-smtp-instance", display_name="")
    return value


def native_profile(declarations, *, connection_id, raw_request, identity_binding):
    """Build, but never insert, the profile after the caller's reservation."""
    request = strict_json(raw_request)
    assert canonical_json(request) == raw_request
    profile = example("IntegrationProfile-valid")
    tool = declarations.tool
    profile.update(
        profile_id=request["integration_profile_id"],
        binding_id=request["destination_binding_id"],
        transport=declarations.definition["transport"],
        protocol_revision=declarations.definition["protocol_revision"],
        auth_profile=request["auth_profile"],
        mcp_server_id=None,
        tool_definition_ids=[tool["tool_id"]],
        allowed_read_tools=[tool["name"]] if tool["effect_class"] == "passive_read" else [],
        writer_route_id=None
        if tool["effect_class"] == "passive_read"
        else tool["execution_route_id"],
        connection_id=connection_id,
        authentication_profile_id=request["authentication_profile_id"],
        identity_binding=copy.deepcopy(identity_binding),
        native_connection_request_sha256=digest(raw_request),
    )
    return profile


def native_documents(
    transport="rest",
    *,
    auth_profile=None,
    connection_id="native-fixture-connection",
    application_project_id="native-fixture-project",
    environment_id=None,
    identity_binding=None,
):
    """Detached unsigned data, never current authority or a verified original.

    raw_request/requests snapshot the initial request only. After mutating request
    callers must explicitly canonicalize and refresh its profile digest before
    product use. Every call owns fresh dictionaries, including identity pins.
    """
    payload, registry, manifest = documents()
    for field in ("configuration_digest", "release_manifest_digest"):
        payload["spec"].pop(field, None)
    declarations = install_native_declarations(
        payload, registry, manifest, transport=transport, auth_profile=auth_profile
    )
    if identity_binding is None and declarations.authentication["auth_profile"] != "none":
        identity_binding = {
            "identity_id": "native-fixture-identity",
            "generation": 1,
            "intent_digest": "a" * 64,
        }
    identity_binding = copy.deepcopy(identity_binding)
    environment_id = (
        environment_id or payload["spec"]["configuration_repositories"][0]["environment_id"]
    )
    request = native_request(
        declarations,
        application_project_id=application_project_id,
        environment_id=environment_id,
        identity_binding=identity_binding,
    )
    raw_request = canonical_json(request)
    profile = native_profile(
        declarations,
        connection_id=connection_id,
        raw_request=raw_request,
        identity_binding=identity_binding,
    )
    payload["spec"]["integration_profiles"] = [profile]
    reseal(payload, registry, manifest["artifacts"][-1])
    return SimpleNamespace(
        payload=payload,
        registry=registry,
        manifest=manifest,
        profile=profile,
        definition=declarations.definition,
        request=request,
        raw_request=raw_request,
        requests={connection_id: raw_request},
        artifact_bytes_by_id=declarations.artifact_bytes_by_id,
        declarations=declarations,
    )


@contextmanager
def native_original_declarations(monkeypatch, mode, *, fault=None):
    """Declared fixture setup before any signing; never alter a retained receipt."""
    if not mode.startswith("native-"):
        yield
        return
    from tests.fixtures import product_preview_originals

    transport, _, auth_profile = mode.removeprefix("native-").partition(":")
    original = product_preview_originals._mcp_review_declarations

    def declarations(payload, registry, manifest):
        contents = original(payload, registry, manifest)
        metadata = next(
            row for row in manifest["artifacts"] if row["artifact_id"] == "policy:aep-policy"
        )
        metadata["digest"] = digest(
            ("synthetic opaque artifact:" + metadata["artifact_id"]).encode()
        )
        native = install_native_declarations(
            payload, registry, manifest, transport=transport, auth_profile=auth_profile or None
        )
        selected = native.definition["tool_bindings"][0]
        if fault == "tool-row":
            native.tool["metadata"]["owner"] = "changed-after-full-row-pin"
        elif fault == "policy-row":
            native.policy["digest"] = "b" * 64
        elif fault == "action-row":
            native.action["owner"] = "changed-after-full-row-pin"
        elif fault == "action-effect":
            native.action["effect_class"] = "passive_read"
            selected["action_template_sha256"] = digest(canonical_json(native.action))
        elif fault == "action-target":
            selected["action_target_type"] = "provider_api"
        elif fault == "route":
            selected["execution_route_id"] = "other-route"
        elif fault == "origin":
            native.binding["endpoint"] += "/path"
        elif fault == "ambiguous-definition":
            duplicate = copy.deepcopy(native.definition)
            duplicate["enabled"] = False
            registry["native_protocols"].append(duplicate)
        else:
            assert fault is None
        return contents

    with monkeypatch.context() as patch:
        patch.setattr(product_preview_originals, "_mcp_review_declarations", declarations)
        yield


def tree_snapshot(root):
    """All entries, bytes and modes, including empty directories and symlinks."""
    result = []
    for path in [root, *sorted(root.rglob("*"))]:
        info = path.lstat()
        value = (
            os.readlink(path)
            if stat.S_ISLNK(info.st_mode)
            else (path.read_bytes() if stat.S_ISREG(info.st_mode) else None)
        )
        result.append(
            (
                str(path.relative_to(root)),
                info.st_dev,
                info.st_ino,
                info.st_mode,
                info.st_size,
                info.st_mtime_ns,
                info.st_ctime_ns,
                value,
            )
        )
    return tuple(result)


def original_snapshot(original):
    """Every original carrier field plus complete payload/evidence trees."""
    from dataclasses import fields

    return (
        tuple(
            (field.name, copy.deepcopy(getattr(original, field.name))) for field in fields(original)
        ),
        tree_snapshot(original.artifact_root),
        tree_snapshot(original.evidence_root),
    )


@contextmanager
def verifier_observation(monkeypatch):
    """Passively capture prelaunch roots and real children; never clean for them."""
    from ai_support import _protected_key

    roots, children, owned_inodes, inspection_errors = [], [], set(), []
    snapshot = _protected_key._snapshot_tool
    popen = _protected_key.subprocess.Popen
    rmtree = _protected_key.shutil.rmtree

    def capture_inodes():
        for root in roots:
            try:
                for path in (root, *root.rglob("*")):
                    info = path.lstat()
                    owned_inodes.add((info.st_dev, info.st_ino))
            except FileNotFoundError:
                continue
            except OSError:
                # Observation failure cannot prevent the original owner's cleanup.
                inspection_errors.append("verifier inode capture unavailable")

    def remove(path, *args, **kwargs):
        # owner.json is created after Popen. Capture at the original owner's
        # removal boundary, before names disappear; delegate cleanup unchanged.
        try:
            target = Path(path)
        except (TypeError, ValueError):
            target = None
        if target is not None and any(target == root or root in target.parents for root in roots):
            capture_inodes()
        return rmtree(path, *args, **kwargs)

    def capture(source, destination, **kwargs):
        roots.append(destination.parent)
        try:
            return snapshot(source, destination, **kwargs)
        finally:
            capture_inodes()

    def spawn(*args, **kwargs):
        capture_inodes()
        process = popen(*args, **kwargs)
        argv = args[0] if args else kwargs.get("args", ())
        if argv and any(Path(argv[0]) == root / "cosign" for root in roots):
            children.append(process)
        return process

    def violations():
        errors = [
            *inspection_errors,
            *("verifier owned root remains" for root in roots if os.path.lexists(root)),
        ]
        for child in children:
            # poll()/wait()/communicate() could reap an exited child. Only the
            # original owner's already-recorded completion counts as cleanup.
            if child.returncode is None:
                errors.append("verifier child completion unproved")
            try:
                os.killpg(child.pid, 0)
            except ProcessLookupError:
                pass
            except OSError:
                errors.append("verifier process group absence unproved")
            else:
                errors.append("verifier process group remains")
        descriptors = Path("/dev/fd")
        if not descriptors.is_dir():
            return [*errors, "descriptor observation unavailable"]
        for descriptor in descriptors.iterdir():
            try:
                info = os.fstat(int(descriptor.name))
            except OSError:
                continue
            if (info.st_dev, info.st_ino) in owned_inodes:
                errors.append("verifier owned descriptor remains")
        return errors

    def inspect_cleanup():
        try:
            return violations()
        except Exception:
            # An observer fault is a failed proof, never a replacement for an
            # original operation error or permission to finish its cleanup.
            return ["verifier cleanup inspection unavailable"]

    with monkeypatch.context() as patch:
        patch.setattr(_protected_key, "_snapshot_tool", capture)
        patch.setattr(_protected_key.subprocess, "Popen", spawn)
        patch.setattr(_protected_key.shutil, "rmtree", remove)
        try:
            yield SimpleNamespace(roots=roots, children=children)
        except BaseException as error:
            errors = inspect_cleanup()
            if errors:
                error.add_note("; ".join(errors))
            # Never replace the original error or its retained cleanup custody.
            # Expected operation errors are caught inside this context by the
            # caller, so their cleanup still reaches the normal-exit assertion.
            raise
        else:
            assert not inspect_cleanup(), "verifier cleanup was not complete"
