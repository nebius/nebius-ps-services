"""Selected-plugin hook observation and explicitly authorized native activation."""
from __future__ import annotations

from pathlib import Path

from plugin_native import InstallError, safe_directory, selector
from plugin_hook_rpc import CodexHookRpc
from plugin_payload import snapshot


def package_basis(root, agent):
    return snapshot(root, agent, local=True).source_digest


def nullable_object(value):
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise InstallError("HOOK_CONFIG", "Native hook policy has an invalid object")
    return value


def nullable_boolean(value):
    if value is not None and type(value) is not bool:
        raise InstallError("HOOK_CONFIG", "Native hook policy has an invalid boolean")
    return value


def refresh_discovery(rpc, cwd):
    # A separate plugin CLI can replace an installation without invalidating
    # the daemon's parsed manifest. Refresh before selecting any approval.
    value = rpc.request("skills/list", {"cwds": [str(cwd)], "forceReload": True})
    rows = value.get("data") if isinstance(value, dict) else None
    if (not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict)
            or rows[0].get("cwd") != str(cwd) or not isinstance(rows[0].get("skills"), list)):
        raise InstallError("HOOK_INVENTORY", "Native plugin discovery refresh was not confirmed")


def inventory(rpc, plugin_id, root, count, cwd, *, thread=None):
    params = {"threadId": thread} if thread else {"cwds": [str(cwd)]}
    value = rpc.request("hooks/list", params)
    entries = value.get("data") if isinstance(value, dict) else None
    if not isinstance(entries, list) or len(entries) != 1:
        raise InstallError("HOOK_INVENTORY", "Native hook inventory is incomplete")
    entry = entries[0]
    if (not isinstance(entry, dict) or entry.get("errors") or entry.get("warnings")
            or not isinstance(entry.get("hooks"), list)):
        raise InstallError("HOOK_INVENTORY", "Native hook inventory has unresolved diagnostics")
    selected, keys = [], set()
    for item in entry["hooks"]:
        if not isinstance(item, dict) or not isinstance(item.get("key"), str) or not item["key"]:
            raise InstallError("HOOK_INVENTORY", "Native hook identity is incomplete")
        if item["key"] in keys:
            raise InstallError("HOOK_INVENTORY", "Native hook identities are ambiguous")
        keys.add(item["key"])
        if item.get("pluginId") != plugin_id:
            continue
        path = item.get("sourcePath")
        digest = item.get("currentHash")
        if (item.get("source") != "plugin" or item.get("isManaged") is not False
                or not isinstance(path, str) or not Path(path).is_absolute()
                or not Path(path).resolve().is_relative_to(root.resolve())
                or not isinstance(digest, str) or not digest
                or type(item.get("enabled")) is not bool
                or item.get("trustStatus") not in {"trusted", "untrusted", "modified"}):
            raise InstallError("HOOK_IDENTITY", "Selected hook does not match the verified plugin")
        selected.append(item)
    if len(selected) != count:
        raise InstallError("HOOK_INVENTORY", "Native hook inventory does not cover the selected declarations")
    return selected


def config_basis(rpc, native, cwd):
    value = rpc.request("config/read", {"includeLayers": True, "cwd": str(cwd)})
    if not isinstance(value, dict) or not isinstance(value.get("config"), dict):
        raise InstallError("HOOK_CONFIG", "Effective hook configuration is unavailable")
    effective = value["config"]
    features = nullable_object(effective.get("features"))
    if nullable_boolean(features.get("hooks")) is False:
        raise InstallError("HOOK_POLICY_BLOCKED", "Hooks are globally disabled; that setting was preserved")
    requirements = rpc.request("configRequirements/read", {})
    if not isinstance(requirements, dict) or "requirements" not in requirements:
        raise InstallError("HOOK_CONFIG", "Managed hook policy cannot be verified")
    policy = nullable_object(requirements["requirements"])
    required_features = nullable_object(policy.get("featureRequirements"))
    managed_only = nullable_boolean(policy.get("allowManagedHooksOnly"))
    hooks_required = nullable_boolean(required_features.get("hooks"))
    if managed_only is True or hooks_required is False:
        raise InstallError("HOOK_POLICY_BLOCKED", "Managed policy blocks plugin hooks; policy was preserved")
    layers = value.get("layers")
    target = native.home / "config.toml"
    if not isinstance(layers, list):
        raise InstallError("HOOK_CONFIG", "Native user configuration version is unavailable")
    users = [layer for layer in layers if isinstance(layer, dict)
             and isinstance(layer.get("name"), dict)
             and layer["name"].get("type") == "user"
             and layer["name"].get("profile") is None
             and layer["name"].get("file") == str(target)]
    if len(users) != 1 or not isinstance(users[0].get("version"), str) or not users[0]["version"]:
        raise InstallError("HOOK_CONFIG", "Selected user configuration is not uniquely identified")
    safe_directory(native.home)
    return users[0]


def approval_parts(item):
    # Only cwd discovery includes the bundle approval. Keep the opaque
    # host value intact for the write. The host stores its two parts separately.
    declaration, sep, content = item["currentHash"].partition("/")
    if not declaration or not sep or not content or "/" in content:
        raise InstallError("HOOK_IDENTITY", "Native inventory lacks a complete plugin approval")
    return declaration, content


def verify_saved(layer, items):
    config = nullable_object(layer.get("config"))
    state = nullable_object(nullable_object(config.get("hooks")).get("state"))
    for item in items:
        entry = nullable_object(state.get(item["key"]))
        if (entry.get("enabled") is not True
                or (entry.get("trusted_hash"), entry.get("trusted_content_hash")) != approval_parts(item)):
            raise InstallError("HOOK_WRITE_UNCONFIRMED", "Native user approval does not match the installed plugin")


def verify_loaded(rpc, thread, plugin_id, root, cwd, items):
    loaded = inventory(rpc, plugin_id, root, len(items), cwd, thread=thread)
    expected = {item["key"]: approval_parts(item)[0] for item in items}
    if any(item["currentHash"] != expected.get(item["key"]) or not item["enabled"]
           or item["trustStatus"] != "trusted" for item in loaded):
        raise InstallError("HOOK_RELOAD_UNCONFIRMED", "The calling thread did not load the approved hook declarations")


def summarize(items):
    trusted = sum(item["trustStatus"] == "trusted" for item in items)
    enabled = sum(item["enabled"] for item in items)
    return {"hook_trust": "trusted" if trusted == len(items) else "review_required",
            "hook_enablement": "enabled" if enabled == len(items) else "disabled",
            "hooks_observed": len(items), "hooks_trusted": trusted, "hooks_enabled": enabled}


def codex_hooks(native, plugin_id, root, count, enable, rpc_factory, expected_digest):
    cwd = Path.cwd().resolve()
    package = snapshot(root, native.agent, local=True)
    before = package.source_digest
    if enable and package.payload_digest != expected_digest:
        raise InstallError("HOOK_SOURCE_CHANGED", "Installed package differs from the verified installation")
    with rpc_factory(native, cwd) as rpc:
        version = config_basis(rpc, native, cwd)["version"]
        if enable and rpc.runtime == "active_daemon":
            refresh_discovery(rpc, cwd)
        items = inventory(rpc, plugin_id, root, count, cwd)
        if enable:
            if len({approval_parts(item)[1] for item in items}) != 1:
                raise InstallError("HOOK_IDENTITY", "Selected plugin hooks disagree on the installed contents")
            # Saved approval can be current while a loaded thread retains an
            # older content approval. Explicit opt-in must also request reload.
            # Keys are object members, never interpolated into dotted key paths.
            state = {item["key"]: {"enabled": True, "trusted_hash": item["currentHash"]}
                     for item in items}
            again = inventory(rpc, plugin_id, root, count, cwd)
            def identities(rows):
                return sorted((h["key"], h["currentHash"], h["enabled"], h["trustStatus"]) for h in rows)
            if identities(again) != identities(items) or package_basis(root, native.agent) != before:
                raise InstallError("HOOK_SOURCE_CHANGED", "Selected hook contents or state changed before trust")
            response = rpc.request("config/batchWrite", {
                "edits": [{"keyPath": "hooks.state", "value": state, "mergeStrategy": "upsert"}],
                "filePath": str(native.home / "config.toml"), "expectedVersion": version,
                "reloadUserConfig": True,
            })
            if (not isinstance(response, dict) or response.get("status") != "ok"
                    or response.get("filePath") != str(native.home / "config.toml")):
                raise InstallError("HOOK_WRITE_UNCONFIRMED", "Native hook write is overridden or unconfirmed")
            verify_saved(config_basis(rpc, native, cwd), items)
            observed = inventory(rpc, plugin_id, root, count, cwd)
            if sorted((h["key"], h["currentHash"]) for h in observed) != sorted((h["key"], h["currentHash"]) for h in items):
                raise InstallError("HOOK_SOURCE_CHANGED", "Selected hooks changed during native trust")
            items = observed
        report = summarize(items)
        if enable:
            if report["hook_trust"] != "trusted" or report["hook_enablement"] != "enabled":
                raise InstallError("HOOK_WRITE_UNCONFIRMED", "Requested hooks are not all trusted and enabled")
            report.update(hook_completion="complete", hook_runtime_reload=(
                "requested" if rpc.runtime == "active_daemon" else "new_session_required"))
            thread = native.env.get("CODEX_THREAD_ID")
            if thread:
                try:
                    verify_loaded(rpc, thread, plugin_id, root, cwd, items)
                except (InstallError, OSError, ValueError, TypeError, KeyError):
                    report.update(hook_completion="incomplete", hook_code="HOOK_RELOAD_UNCONFIRMED",
                                  hook_message="Approval saved. Check the calling session's hooks before continuing.")
        else:
            report.update(hook_completion="observed", hook_runtime_reload="not_requested")
        if package_basis(root, native.agent) != before:
            raise InstallError("HOOK_SOURCE_CHANGED", "Installed package changed during hook observation")
        return report


def hook_report(native, plugin_id, root, count, *, enable=False, expected_digest=None, rpc_factory=CodexHookRpc):
    """Never convert a post-install hook failure into installation rollback."""
    selector(plugin_id)
    if count == 0:
        return {"hook_trust": "not_required", "hook_enablement": "not_required",
                "hook_completion": "not_required", "hooks_observed": 0}
    try:
        if native.agent == "codex":
            return codex_hooks(native, plugin_id, root, count, enable, rpc_factory, expected_digest)
        # Claude has no equivalent per-hook trust API. Plugin enablement alone
        # cannot certify effective managed/workspace policy or runtime delivery.
        if enable and snapshot(root, native.agent, local=True).payload_digest != expected_digest:
            raise InstallError("HOOK_SOURCE_CHANGED", "Installed package differs from the verified installation")
        rows = [row for row in native.installed(selector(plugin_id)[1])
                if row["id"] == plugin_id and row.get("scope") == "user"]
        if len(rows) != 1:
            raise InstallError("HOOK_IDENTITY", "Selected Claude plugin is not uniquely identified")
        if enable and rows[0].get("enabled") is not True:
            native.call("enable", plugin_id, "--scope", "user")
            rows = [row for row in native.installed(selector(plugin_id)[1])
                    if row["id"] == plugin_id and row.get("scope") == "user"]
        return {"hook_trust": "not_applicable", "hook_enablement": "not_verified",
                "plugin_enabled": len(rows) == 1 and rows[0].get("enabled") is True,
                "hook_completion": "incomplete" if enable else "unavailable",
                "hook_code": "HOOK_EFFECTIVE_POLICY_UNAVAILABLE",
                "hook_message": "Claude plugin enablement does not verify effective hook policy; inspect the native host"}
    except (InstallError, OSError, ValueError, TypeError, KeyError) as exc:
        return {"hook_trust": "not_verified", "hook_enablement": "not_verified",
                "hook_completion": "incomplete" if enable else "unavailable",
                "hook_code": getattr(exc, "code", "HOOK_INSPECTION_FAILED"),
                "hook_message": str(exc) if isinstance(exc, InstallError) else "Native hook state could not be verified",
                "hook_effects": "reconciliation_required" if enable else "none"}
