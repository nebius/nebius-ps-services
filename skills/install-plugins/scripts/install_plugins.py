#!/usr/bin/env python3
"""Install native plugin packages, including declared skills, hooks and MCPs."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile

import plugin_activation
from plugin_native import (InstallError, Native, catalog, fingerprint, git_root,
                           local_package, manifest, name, read_json, regular,
                           remote_source, selector, safe_directory)
from plugin_migration import Migration, atomic, pending_journal, recover_pending
from plugin_shutdown import force_shutdown
from plugin_state import MESSAGES
from plugin_pause import McpPauses
from plugin_payload import installed_snapshot, snapshot, skill_directories, verify_installed, verify_source


def parser():
    result = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
                                     epilog="With no action selected, install from the caller's current Git repository (--local).")
    actions = result.add_mutually_exclusive_group()
    actions.add_argument("--local", nargs="?", const=".", metavar="REPOSITORY", help="Install working-tree plugins only, skip remote entries and check approved Codex applications (default: caller's Git root)")
    actions.add_argument("--remote", metavar="SOURCE", help="Add a Git marketplace; requires --plugin or --all")
    actions.add_argument("--update", metavar="PLUGIN@MARKETPLACE", help="Update one installed plugin within native scope limits")
    actions.add_argument("--check", nargs="?", const="", metavar="PLUGIN@MARKETPLACE", help="Inspect installed components without mutation")
    actions.add_argument("--remove", metavar="PLUGIN@MARKETPLACE", help="Remove one plugin and preserve persistent data")
    result.add_argument("--plugin", action="append", default=[], metavar="NAME", help="Remote plugin selection; repeat for several")
    result.add_argument("--all", action="store_true", help="Explicitly select all installable remote entries")
    result.add_argument("--ref", help="Remote Git ref")
    result.add_argument("--agent", choices=("codex", "claude"), default=None, help="Target host (default: executing agent)")
    result.add_argument("--pause-mcp", action="store_true",
                        help="Coordinate approved local delivery, including a backed-up migration and worker restoration when needed. Only the verified idle MCP server may be stopped after refresh")
    result.add_argument("--force", action="store_true", help="Stop this user's Codex sessions and child jobs first; requires --local --agent codex from an external terminal")
    result.add_argument("--trust-and-enable-hooks", action="store_true", help="Authorize native trust and enablement for selected installed plugin hooks; no second confirmation")
    return result


def validate(args):
    if any(value == "" for value in (args.local, args.remote, args.update, args.remove, args.ref)):
        raise InstallError("INVALID_OPTIONS", "Supply a nonempty value or omit the optional argument")
    if args.trust_and_enable_hooks and (args.check is not None or args.remove is not None):
        raise InstallError("INVALID_OPTIONS", "--trust-and-enable-hooks applies only to installation or update")
    if args.force and (args.local is None or args.agent != "codex"):
        raise InstallError("INVALID_OPTIONS", "--force requires --local and explicit --agent codex")
    if args.remote:
        remote_source(args.remote, args.ref)
        if bool(args.plugin) == bool(args.all):
            raise InstallError("SELECTION_REQUIRED", "Use --plugin NAME or --all for a remote marketplace")
    elif args.plugin or args.all or args.ref:
        raise InstallError("INVALID_OPTIONS", "--plugin, --all and --ref apply only to --remote")
    for item in args.plugin:
        name(item)
    for item in (args.update, args.remove, args.check):
        if item:
            selector(item)
    if all(action is None for action in (args.local, args.remote, args.update, args.check, args.remove)):
        args.local = "."


def installed_root(native, row):
    raw = row.get("installPath", row.get("installedPath"))
    if raw:
        return Path(raw)
    plugin, marketplace = selector(row["id"])
    version = row.get("version")
    if not isinstance(version, str) or not version or Path(version).name != version:
        raise InstallError("NATIVE_RESPONSE", "Native inventory has no usable installed version")
    return native.home / "plugins/cache" / marketplace / plugin / version


def component_report(native, plugin_id, root):
    value = manifest(root, native.agent)
    if value.get("name") != selector(plugin_id)[0]:
        raise InstallError("INVALID_PACKAGE", "Package identity differs from its marketplace entry")
    found = [path.name for path in skill_directories(root, native.agent)]
    hooks = value.get("hooks", [])
    if hooks is None:
        hooks = []
    hooks = list(hooks) if isinstance(hooks, list) else [hooks]
    if (root / "hooks/hooks.json").exists() and (native.agent == "claude" or value.get("hooks") is None):
        # Claude merges the default file with declarations. An explicit Codex
        # declaration, including an empty one, replaces default discovery.
        if "./hooks/hooks.json" not in hooks:
            hooks.insert(0, "./hooks/hooks.json")
    hook_count = 0
    for source in hooks:
        if isinstance(source, str):
            path = root / source
            if not source.startswith("./") or not path.resolve().is_relative_to(root.resolve()):
                raise InstallError("INVALID_PACKAGE", "Hook path escapes plugin root")
            source = read_json(path)
        if not isinstance(source, dict):
            raise InstallError("INVALID_PACKAGE", "Invalid hook declaration")
        events = source.get("hooks", source)
        if (not isinstance(events, dict)
                or any(not isinstance(entries, list) for entries in events.values())
                or any(not isinstance(e, dict) or not isinstance(e.get("hooks"), list)
                       or any(not isinstance(h, dict) for h in e["hooks"])
                       for entries in events.values() for e in entries)):
            raise InstallError("INVALID_PACKAGE", "Invalid hook event or handler declaration")
        hook_count += sum(len(e.get("hooks", [])) for entries in events.values() for e in entries)
    mcp = value.get("mcpServers", [])
    if native.agent == "codex" and isinstance(value.get("mcpServers"), list):
        raise InstallError("INVALID_PACKAGE", "Codex MCP declarations require an object or file path")
    if mcp is None:
        mcp = []
    mcp = list(mcp) if isinstance(mcp, list) else [mcp]
    portable = native.agent == "codex" and (root / "plugin.json").is_file()
    default_name = "mcp.json" if portable else ".mcp.json"
    if native.agent == "claude" or value.get("mcpServers") is None:
        default = "./" + default_name if (root / default_name).is_file() else None
        if default and default not in mcp:
            mcp.insert(0, default)
    servers = {}
    for source in mcp:
        if isinstance(source, str):
            path = root / source
            if not source.startswith("./") or not path.resolve().is_relative_to(root.resolve()):
                raise InstallError("INVALID_PACKAGE", "MCP configuration escapes plugin root")
            source = read_json(path)
        if not isinstance(source, dict):
            raise InstallError("INVALID_PACKAGE", "Unsupported MCP declaration")
        declared = source.get("mcpServers", source)
        if not isinstance(declared, dict) or any(not isinstance(v, dict) for v in declared.values()):
            raise InstallError("INVALID_PACKAGE", "MCP servers must be named configuration objects")
        servers.update(declared)
    missing = []
    for server, config in servers.items():
        command = config.get("command") if isinstance(config, dict) else None
        if command and isinstance(command, str) and not command.startswith(("${", "./")) and shutil.which(command, path=native.env.get("PATH")) is None:
            missing.append(server)
    return {"plugin": plugin_id, "version": value.get("version"), "skills": sorted(set(found)),
            "hook_handlers": hook_count, "mcp_servers": sorted(servers),
            "missing_mcp_dependencies": missing,
            "hook_trust": "native_review_not_verified" if hook_count else "not_required",
            "mcp_authentication": "not_verified" if servers else "not_required",
            "activation": "not_observed", "reload": "new_session_required",
            "unsupported_capabilities": ["Implement dispatch heartbeat"]
            if plugin_id == "skills@nebius-ps-services" and native.agent == "claude" else []}


@contextmanager
def operation_lock(native):
    directory = native.home / "plugins/install-plugins"
    safe_directory(directory)
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = directory / "operation.lock"
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        regular(path)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise InstallError("OPERATION_ACTIVE", "Another plugin lifecycle operation owns this host") from exc
        yield directory
    finally:
        os.close(fd)


def selected_entries(data, args, *, skipped=None):
    entries = {v["name"]: v for v in data["plugins"]}
    wanted = args.plugin if args.remote and not args.all else list(entries)
    if any(item not in entries for item in wanted):
        raise InstallError("UNKNOWN_PLUGIN", "A selected plugin is absent from this marketplace")
    selected = []
    for item in dict.fromkeys(wanted):
        entry = entries[item]
        if entry.get("policy", {}).get("installation", "AVAILABLE") == "NOT_AVAILABLE":
            if args.plugin:
                raise InstallError("PLUGIN_UNAVAILABLE", "Marketplace policy excludes a selected plugin")
            continue
        if args.local is not None:
            source = entry.get("source")
            if isinstance(source, dict) and source.get("source") in (
                    "git", "github", "url", "git-subdir", "npm", "pip", "registry"):
                if skipped is not None:
                    skipped.append({"plugin": item + "@" + data["name"], "status": "skipped_remote"})
                continue
            if not isinstance(source, str) and not (isinstance(source, dict) and source.get("source") == "local"):
                raise InstallError("INVALID_SOURCE", "Unrecognized local marketplace source")
        selected.append(entry)
    return selected


def local_update_package(native, source, plugin_id):
    """Resolve a registered local update without touching its installed cache."""
    if native.agent == "codex":
        metadata = source.get("marketplaceSource", {})
        if not isinstance(metadata, dict):
            raise InstallError("NATIVE_RESPONSE", "Unsupported registered marketplace source")
        is_local = metadata.get("sourceType") == "local"
        path = metadata.get("source")
    else:
        is_local = source.get("source") == "directory"
        path = source.get("path")
    if not is_local:
        return None
    if not isinstance(path, str) or not Path(path).is_absolute():
        raise InstallError("NATIVE_RESPONSE", "Local marketplace has no absolute source path")
    root = Path(path)
    plugin, market = selector(plugin_id)
    data = catalog(root, native.agent)
    if data["name"] != market:
        raise InstallError("SOURCE_MISMATCH", "Registered marketplace identity differs from its catalog")
    matches = [entry for entry in data["plugins"] if entry["name"] == plugin]
    if len(matches) != 1:
        raise InstallError("UNKNOWN_PLUGIN", "Installed plugin is absent from its local marketplace")
    if matches[0].get("policy", {}).get("installation") == "NOT_AVAILABLE":
        raise InstallError("PLUGIN_UNAVAILABLE", "Marketplace policy excludes the selected plugin")
    return local_package(root, matches[0])


def check(native, target=None):
    rows = native.installed(selector(target)[1] if target else None)
    if target:
        rows = [r for r in rows if r["id"] == target]
        if not rows:
            raise InstallError("NOT_INSTALLED", "Selected plugin is not installed")
    results = []
    for row in rows:
        if selector(row["id"])[1] == "builtin":
            results.append({"plugin": row["id"], "status": "native_builtin",
                            "enabled": row.get("enabled"), "components": "host_managed"})
            continue
        try:
            root = installed_root(native, row)
            report = component_report(native, row["id"], root)
            results.append({**report, **native.hooks(row["id"], root, report["hook_handlers"]),
                            "status": "installed", "enabled": row.get("enabled")})
        except (InstallError, OSError, ValueError):
            results.append({"plugin": row["id"], "status": "inspection_unavailable"})
    return {"agent": native.agent, "action": "check", "results": results}


def receipt(directory, plugin_id):
    selector(plugin_id)
    path = directory / "receipts"
    safe_directory(path)
    path.mkdir(exist_ok=True, mode=0o700)
    return path / (plugin_id + ".json")


def failure_details(exc, args, native):
    """Explain migration refusals without exposing process arguments or changing scope."""
    details = dict(exc.details) if isinstance(exc, InstallError) else {}
    if getattr(exc, "code", None) != "QUIESCENCE_REQUIRED":
        return details
    continuation = {"kind": "unavailable", "reason": "A local checkout is required for an exact terminal command; retain the requested action and source."}
    if args.local is not None:
        try:
            root = git_root(Path(args.local))
            data = catalog(root, native.agent)
            matches = [entry for entry in data["plugins"]
                       if entry["name"] + "@" + data["name"] == "skills@nebius-ps-services"]
            if len(matches) != 1:
                raise InstallError("UNKNOWN_SOURCE", "The checkout does not contain this installer")
            package = local_package(root, matches[0])
            if package is None:
                raise InstallError("UNKNOWN_SOURCE", "The installer is not a local package")
            scripts = package / "install-plugins/scripts"
            # Use the persistent selected checkout, never this running snapshot
            # or an installed copy that the migration may retire.
            for module in ("install_plugins.py", "plugin_native.py", "plugin_migration.py", "plugin_source.py", "plugin_shutdown.py", "plugin_hooks.py", "plugin_hook_rpc.py", "plugin_hook_socket.py",
                           "plugin_payload.py", "plugin_pause.py", "plugin_state.py", "plugin_activation.py"):
                regular(scripts / module)
            home = str(Path(native.env.get("HOME", str(Path.home()))).resolve())
            host_home = "CODEX_HOME" if native.agent == "codex" else "CLAUDE_CONFIG_DIR"
            command = ["env", "HOME=" + home, host_home + "=" + str(native.home)]
            if args.trust_and_enable_hooks:
                command.append("INSTALL_PLUGINS_HOOK_SOURCE_DIGEST=" + continuation_basis(args, native, root))
            command += [sys.executable, "-B", str(scripts / "install_plugins.py"),
                        "--local", str(root), "--agent", native.agent]
            if args.pause_mcp:
                command.append("--pause-mcp")
            if args.force:
                command.append("--force")
            if args.trust_and_enable_hooks:
                command.append("--trust-and-enable-hooks")
            continuation = {"kind": "terminal", "command": shlex.join(command)}
        except (InstallError, OSError, ValueError):
            continuation = {"kind": "unavailable", "reason": "The selected checkout has no safely readable source installer; use a complete checkout and preserve the selected host and homes."}
    details["continuation"] = continuation
    return details


def continuation_basis(args, native, root):
    data = catalog(root, native.agent)
    packages = []
    for entry in selected_entries(data, args):
        package = local_package(root, entry)
        if package is None:
            raise InstallError("HOOK_CONSENT_UNBOUND", "Hook consent continuation requires local package contents")
        packages.append((entry["name"], snapshot(package, native.agent, local=True).source_digest))
    scope = {"agent": native.agent, "home": str(native.home.resolve()),
             "user_home": str(Path(native.env.get("HOME", str(Path.home()))).resolve()),
             "root": str(root), "marketplace": data["name"], "packages": sorted(packages),
             "pause_mcp": args.pause_mcp}
    return hashlib.sha256(json.dumps(scope, sort_keys=True).encode()).hexdigest()


def complete_hooks(native, args, report, root, directory, expected_digest):
    if not args.trust_and_enable_hooks:
        return report
    hook_result = native.hooks(report["plugin"], root, report["hook_handlers"], enable=True, expected_digest=expected_digest)
    report = {**report, **hook_result}
    try:
        path = receipt(directory, report["plugin"])
        if path.exists():
            prior = regular(path)
            record = json.loads(prior)
            record["hook_result"] = hook_result
            atomic(path, (json.dumps(record, indent=2) + "\n").encode(), prior)
    except (InstallError, OSError, ValueError, TypeError):
        report.update(hook_completion="incomplete", hook_code="HOOK_RECEIPT_FAILED",
                      hook_message="Installation was retained; hook result receipt could not be saved")
    return report


@contextmanager
def explain_failures(args, native, shutdown):
    try:
        yield
    except (InstallError, OSError, ValueError) as exc:
        failure = exc if isinstance(exc, InstallError) else InstallError(
            "INSTALL_FAILED", "Cannot inspect or modify the selected installation safely")
        failure.details = failure_details(failure, args, native)
        if shutdown:
            failure.details["shutdown"] = dict(shutdown)
        if failure is exc:
            raise
        raise failure from exc


def local_preflight(args, native, *, check_quiescence=True, skipped=None):
    root = git_root(Path(args.local))
    data = catalog(root, native.agent)
    entries = selected_entries(data, args, skipped=skipped)
    if not entries:
        return root, data, entries, {}, []
    copied, paths = set(), []
    for entry in entries:
        package = local_package(root, entry)
        if package is None and args.force:
            raise InstallError("INVALID_FORCE_SOURCE", "--force requires local package sources for every selected entry")
        if package:
            plugin_id = entry["name"] + "@" + data["name"]
            component_report(native, plugin_id, package)
            snapshot(package, native.agent, local=True)
            if plugin_id == "skills@nebius-ps-services":
                migration = Migration(native, package)
                needed = migration.inspect() if check_quiescence else migration.inspect(check_quiescence=False)
                if needed:
                    copied.add(plugin_id)
                    paths.extend(path for path, _ in migration.moves)
    installed = {row["id"]: row for row in native.installed(data["name"]) if row.get("scope", "user") == "user"}
    if copied.intersection(installed):
        raise InstallError("MIXED_INSTALLATION", "Native and copied installations require reconciliation")
    sources = [source for source in native.marketplaces() if source["name"] == data["name"]]
    if sources:
        selected = sources[0]
        existing = selected.get("marketplaceSource", {}).get("source", selected.get("path"))
        if len(sources) != 1 or existing != str(root):
            raise InstallError("SOURCE_COLLISION", "This marketplace name is registered to another source")
    return root, data, entries, installed, paths


def require_no_pending_recovery(native):
    base = native.home / "plugins/install-plugins/backups"
    safe_directory(base)
    for journal in base.glob("*/journal.json"):
        if pending_journal(journal) is not None:
            raise InstallError("RECOVERY_REQUIRED", "Resolve the pending migration without --force before requesting session shutdown")


def prepare_state(pauses, native, installed, source, expected, report):
    plugin_id = report["plugin"]
    old = installed.get(plugin_id)

    def inspect_installed():
        plugin, market = selector(plugin_id)
        root = installed_root(native, old)
        safe_directory(root)
        if root.parent != native.home / "plugins/cache" / market / plugin or root.name != old.get("version"):
            raise InstallError("MCP_PAUSE_UNVERIFIED", "Cannot verify installed server ownership")
        return component_report(native, plugin_id, root)

    return pauses.prepare(source, expected, report, old, inspect_installed)


def run(args, native=None, *, handover=None):
    validate(args)
    agent = args.agent or os.environ.get("SKILLS_AGENT") or (
        "claude" if os.environ.get("CLAUDECODE") == "1" else "codex")
    if agent not in {"codex", "claude"}:
        raise InstallError("UNKNOWN_HOST", "Select --agent codex or --agent claude")
    if args.pause_mcp and (agent != "codex" or args.force or args.local is None and not args.update):
        raise InstallError("INVALID_OPTIONS", "--pause-mcp requires a local Codex install or local-source update without --force")
    native = native or Native(agent)
    consent = native.env.get("INSTALL_PLUGINS_HOOK_SOURCE_DIGEST")
    if consent is not None:
        if (not args.trust_and_enable_hooks or args.local is None
                or consent != continuation_basis(args, native, git_root(Path(args.local)))):
            raise InstallError("HOOK_CONSENT_CHANGED", "Continuation source or scope changed; start a fresh explicitly authorized operation")
    if args.check is not None:
        return check(native, args.check)
    if args.pause_mcp and handover is None:
        import plugin_handover
        coordinated = plugin_handover.coordinate(sys.modules[__name__], args, native)
        if coordinated is not None:
            return coordinated
    applications = {}
    if handover is not None and (args.local is None or agent != "codex" or args.force
                                 or args.trust_and_enable_hooks):
        raise InstallError("INVALID_OPTIONS", "Application handover requires local Codex delivery")
    pauses = McpPauses(native, args.pause_mcp)
    pauses.handover = handover
    with operation_lock(native) as directory:
        output = deliver(args, agent, native, directory, pauses, applications)
        if agent == "codex" and args.local is not None and not args.force:
            plugin_activation.verify_activation(native, output["results"], applications, pauses)
        return output


def deliver(args, agent, native, directory, pauses, applications):
    shutdown = {}
    # Normalize filesystem failures before pause cleanup attaches recovery details.
    with pauses, explain_failures(args, native, shutdown):
        if args.force:
            pauses.require_clear()
            require_no_pending_recovery(native)
            _, _, entries, _, paths = local_preflight(args, native, check_quiescence=False)
            if not entries:
                raise InstallError("INVALID_FORCE_SOURCE", "No installable local packages selected for --force")
            force_shutdown(native, paths, shutdown)
        recover_pending(native)
        if args.remove or args.update:
            before = native.installed(selector(args.remove or args.update)[1])
            installed = {r["id"]: r for r in before if r.get("scope", "user") == "user"}
        if args.remove:
            pauses.require_clear(args.remove)
            if args.remove not in installed:
                return {"agent": agent, "action": "remove", "results": [{"plugin": args.remove, "status": "already_absent"}]}
            path = receipt(directory, args.remove)
            native.remove(args.remove)
            if any(v["id"] == args.remove and v.get("scope", "user") == "user" for v in native.installed(selector(args.remove)[1])):
                raise InstallError("REMOVAL_UNCONFIRMED", "Native inventory still reports the selected plugin")
            path.unlink(missing_ok=True)
            return {"agent": agent, "action": "remove", "results": [{"plugin": args.remove, "status": "removed", "persistent_data": "preserved"}]}
        if args.update:
            if args.update not in installed:
                raise InstallError("NOT_INSTALLED", "Selected plugin is not installed")
            plugin, market = selector(args.update)
            sources = [s for s in native.marketplaces() if s.get("name") == market]
            if len(sources) != 1:
                raise InstallError("UNKNOWN_SOURCE", "Installed marketplace source is ambiguous")
            package = local_update_package(native, sources[0], args.update)
            if args.pause_mcp and not package:
                raise InstallError("INVALID_OPTIONS", "--pause-mcp requires a registered local package")
            expected = plan = None
            unchanged = False
            if package:
                source_report = component_report(native, args.update, package)
                expected = snapshot(package, agent, local=True)
                current = installed_root(native, installed[args.update])
                observed = snapshot(current, agent, local=agent == "claude")
                prior_path = receipt(directory, args.update)
                prior = read_json(prior_path) if prior_path.exists() else {}
                if not isinstance(prior, dict):
                    raise InstallError("INVALID_METADATA", "Installation receipt must be an object")
                # In-place Claude installs may already reflect edits to the checkout.
                unchanged = (installed[args.update].get("enabled") is True
                             and prior.get("source_digest") == expected.source_digest
                             and observed.payload_digest == prior.get("installed_digest") == expected.payload_digest
                             and (agent != "claude" or observed.source_digest == expected.source_digest))
            else:
                pauses.require_clear(args.update)
            if agent == "codex":
                if any(r["id"] != args.update and selector(r["id"])[1] == market for r in before):
                    raise InstallError("UPDATE_SCOPE", "Codex marketplace refresh may update other plugins; use an explicitly scoped marketplace operation")
                if package:
                    source = Path(sources[0]["marketplaceSource"]["source"])
                    plan = prepare_state(pauses, native, installed, source, expected, source_report)
                    pauses.delivery(args.update)
                source_type = sources[0].get("marketplaceSource", {}).get("sourceType")
                if source_type == "git":
                    native.call("marketplace", "upgrade", market)
                root = native.install(args.update)
            else:
                if package:
                    root = native.install(args.update, refresh=observed.source_digest != expected.source_digest)
                else:
                    native.call("update", args.update, "--scope", "user")
                rows = [r for r in native.installed(market) if r["id"] == args.update and r.get("scope") == "user"]
                if len(rows) != 1:
                    raise InstallError("UPDATE_UNCONFIRMED", "Updated native package is not uniquely identified")
                root = installed_root(native, rows[0])
            if package:
                verify_source(expected, agent, local=True)
                installed_digest = verify_installed(expected, root, agent, local=True)
                record = {"plugin": args.update, "source_digest": expected.source_digest,
                          "installed_digest": installed_digest, "installed_path": str(root),
                          "source": sources[0].get("marketplaceSource", {}).get("source", sources[0].get("path")),
                          "ref": None}
                atomic(prior_path, (json.dumps(record, indent=2) + "\n").encode(),
                       regular(prior_path) if prior_path.exists() else None)
            if not package:
                installed_digest = fingerprint(root)
            report = {**component_report(native, args.update, root), "status": "unchanged" if unchanged else "updated"}
            if plan:
                report["application_state"] = plan.complete(native, root, report)
            pauses.results.append(complete_hooks(native, args, report, root, directory, installed_digest))
            return {"agent": agent, "action": "update", "results": pauses.results}
        skipped = []
        if args.local is not None:
            root, data, entries, installed, _ = local_preflight(args, native, skipped=skipped)
            if pauses.handover is not None:
                update = getattr(args, "coordinated_update", None)
                if update and (update not in installed or any(
                        row["id"] != update for row in native.installed(data["name"]))):
                    raise InstallError("UPDATE_SCOPE", "Coordinated update scope changed")
                if (len(entries) != 1 or entries[0]["name"] + "@" + data["name"] != pauses.handover.plugin
                        or root != pauses.handover.source or not local_package(root, entries[0])):
                    raise InstallError("APPLICATION_TRUST", "Handover target differs from selected package")
            if not entries:
                return {"agent": agent, "action": "install", "results": skipped}
            source = str(root)
            market, native_root = native.add_marketplace(source)
            if market != data["name"] or native_root != root:
                raise InstallError("SOURCE_MISMATCH", "Native marketplace differs from the reviewed local source")
        else:
            source = remote_source(args.remote, args.ref)
            market, root = native.add_marketplace(source, args.ref)
            data = catalog(root, agent)
            if data["name"] != market:
                raise InstallError("SOURCE_MISMATCH", "Native marketplace identity differs from its catalog")
            entries = selected_entries(data, args)
            before = native.installed(market)
            installed = {r["id"]: r for r in before if r.get("scope", "user") == "user"}
        results = pauses.results
        for entry in entries:
            plugin_id = entry["name"] + "@" + market
            migration = None
            try:
                if args.local is not None and catalog(root, agent) != data:
                    raise InstallError("SOURCE_CHANGED", "The local marketplace changed during registration")
                package = local_package(root, entry)
                if not package or args.local is None:
                    pauses.require_clear(plugin_id)
                expected = snapshot(package, agent, local=args.local is not None) if package else None
                plan = None
                if package:
                    source_report = component_report(native, plugin_id, package)
                    if args.local is not None:
                        plan = prepare_state(pauses, native, installed, root, expected, source_report)
                prior_path = receipt(directory, plugin_id)
                prior = read_json(prior_path) if prior_path.exists() else {}
                if not isinstance(prior, dict):
                    raise InstallError("INVALID_METADATA", "Installation receipt must be an object")
                old = installed.get(plugin_id)
                if package and plugin_id == "skills@nebius-ps-services":
                    migration = Migration(native, package)
                    if migration.inspect() and old:
                        raise InstallError("MIXED_INSTALLATION", "Existing native and copied installations require reconciliation before migration")
                installed_path = None
                if old and old.get("enabled") is True and expected and prior.get("source_digest") == expected.source_digest:
                    observed_root = installed_root(native, old)
                    observed = installed_snapshot(expected, observed_root, agent, local=args.local is not None)
                    if observed.payload_digest == prior.get("installed_digest") == expected.payload_digest:
                        verify_source(expected, agent, local=args.local is not None)
                        installed_path, installed_digest = observed_root, observed.payload_digest
                        report = {**component_report(native, plugin_id, installed_path), "status": "unchanged"}
                if installed_path is None:
                    if migration:
                        migration.apply()
                    pauses.delivery(plugin_id)
                    if args.local is not None and catalog(root, agent) != data:
                        raise InstallError("SOURCE_CHANGED", "The local marketplace changed before delivery")
                    installed_path = native.install(plugin_id, refresh=bool(old))
                    report = component_report(native, plugin_id, installed_path)
                    if package:
                        verify_source(expected, agent, local=args.local is not None)
                        installed_digest = verify_installed(expected, installed_path, agent, local=args.local is not None)
                    else:
                        installed_digest = fingerprint(installed_path)
                    record = {"plugin": plugin_id, "source_digest": expected.source_digest if expected else None,
                              "installed_digest": installed_digest, "source": source,
                              "ref": args.ref, "installed_path": str(installed_path)}
                    atomic(prior_path, (json.dumps(record, indent=2) + "\n").encode(), regular(prior_path) if prior_path.exists() else None)
                    if migration:
                        migration.finish()
                        if migration.backup:
                            report["migration_backup"] = str(migration.backup)
                    report["status"] = "installed"
            except (InstallError, OSError, ValueError) as exc:
                if migration and migration.applied:
                    # Reconcile native effects before restoring old registrations.
                    try:
                        if getattr(exc, "code", "") in {"NATIVE_TIMEOUT", "NATIVE_RESPONSE"}:
                            raise InstallError("RECOVERY_REQUIRED", "Native effect is ambiguous; preserve backups")
                        current = {r["id"] for r in native.installed(market)}
                        if plugin_id in current:
                            native.remove(plugin_id)
                        if any(r["id"] == plugin_id for r in native.installed(market)):
                            raise InstallError("RECOVERY_REQUIRED", "Native removal is unconfirmed")
                        migration.rollback()
                    except (InstallError, OSError, ValueError):
                        exc = InstallError("RECOVERY_REQUIRED", "Migration backup retained; reconcile native state before retrying")
                failure = {"plugin": plugin_id, "status": "failed", "code": getattr(exc, "code", "INSTALL_FAILED"),
                           "message": str(exc) if isinstance(exc, InstallError) else "Installation failed; inspect the selected source and native host",
                           "native_effects": "reconciliation_required"}
                details = failure_details(exc, args, native)
                if details:
                    failure["details"] = details
                if migration and migration.backup:
                    failure["migration_backup"] = str(migration.backup)
                results.append(failure)
                continue

            # Finish this package before starting another potentially slow or
            # interruptible delivery. Hook failures cannot enter migration rollback.
            if plan:
                try:
                    pauses.delivery(plugin_id)
                    report["application_state"] = plan.complete(native, installed_path, report)
                    if (pauses.handover is not None and
                            report["application_state"]["status"] in {"absent", "current", "upgraded"}):
                        try:
                            def verify_delivery():
                                pauses.delivery(plugin_id)
                                plan.verify(native, installed_path, report)
                            verify_delivery()
                            pauses.handover.activate(installed_path, verify_delivery)
                            verify_delivery()
                            pauses.handover.commit()
                            report["handover"] = "activated"
                        except (OSError, ValueError, InstallError, subprocess.SubprocessError):
                            report["handover"] = "recovery_required"
                            raise InstallError("APPLICATION_UNVERIFIED", "Application handover failed") from None
                except InstallError:
                    report["application_state"] = {"status": "incomplete", "code": "APPLICATION_UNVERIFIED"}
            if report["mcp_servers"]:
                applications[plugin_id] = (plan, installed_path)
            results.append(complete_hooks(native, args, report, installed_path, directory, installed_digest))
        results.extend(skipped)
        return {"agent": agent, "action": "install", "results": results,
                **({"shutdown": shutdown} if shutdown else {})}


def hook_summary(row, agent):
    completion = row.get("hook_completion")
    if completion == "incomplete":
        message = " Requested hook setup is incomplete; the package was retained."
        if row.get("hook_code") == "HOOK_RELOAD_UNCONFIRMED":
            message += " Approval saved. Check /hooks in the calling session."
        return message
    if completion == "unavailable":
        return " Hook inspection unavailable. Review hook policy in the host."
    if agent != "codex":
        return ""
    if completion == "complete":
        if row.get("hook_runtime_reload") == "requested":
            return " Hook approval saved and daemon reload requested."
        if row.get("hook_runtime_reload") == "new_session_required":
            return " Hook approval saved by a separate server. Existing sessions were not refreshed."
    if row.get("hook_trust") == "native_review_not_verified":
        return (" Hook trust unchanged. Even a skill-only edit may require approval."
                " Review /hooks or repeat the operation with --trust-and-enable-hooks.")
    message = ""
    if row.get("hook_trust") == "review_required":
        message += " Hook approval required. Review /hooks."
    if row.get("hook_enablement") == "disabled":
        message += " Some hooks are disabled. Review /hooks."
    return message


PAUSE_RESTORED = " MCP setting restored. Refresh requested. Codex was not stopped."
PAUSE_ERRORS = {
    "MCP_PAUSE_PENDING": "MCP pause pending. Resolve the previous operation with --pause-mcp first.",
    "MCP_PAUSE_UNVERIFIED": "MCP pause unverified. Inspect the application and selected setting before retrying.",
}


def preflight_guidance(code, pause_status):
    guidance = MESSAGES.get(code) or PAUSE_ERRORS.get(
        code, "Package operation failed; inspect the JSON diagnostics for partial effects.")
    if code == "APPLICATION_BUSY":
        if pause_status == "restored":
            return "The application remained busy after the MCP pause. " + guidance
        if not pause_status:
            return guidance + " For an approved local Codex server, consider --pause-mcp."
    return guidance


def operator_summary(output):
    """Describe package outcomes without claiming unobserved runtime readiness."""
    messages = {
        "installed": "Package installed.",
        "updated": "Package updated.",
        "unchanged": "Package already matches the selected source.",
        "skipped_remote": "Skipped remote entry in local mode.",
        "removed": "Package removed; persistent data preserved.",
        "already_absent": "Package already absent; no removal performed.",
        "failed": "Package operation failed; inspect the JSON diagnostics for partial effects.",
        "inspection_unavailable": "Inspection unavailable; package readiness is unknown.",
        "native_builtin": "Host-managed builtin; no package changes made.",
    }
    # A reload affects the whole host, even if another package succeeded.
    state_unresolved = any(
        row.get("code") in MESSAGES
        or row.get("code") in PAUSE_ERRORS
        or row.get("handover") == "recovery_required"
        or row.get("reload") == "deferred"
        or row.get("mcp_pause", {}).get("status") in {"recovery_required", "waiting_for_idle"}
        or row.get("application_state", {}).get("status") in {"incomplete", "not_authorized"}
        for row in output["results"]
    )
    lines = []
    for row in output["results"]:
        status = row["status"]
        pause = row.get("mcp_pause", {})
        message = messages.get(status, "Package outcome is unknown; inspect the JSON diagnostics.")
        if output["action"] == "check" and status == "installed":
            message = "Installed package inspected; no changes made."
        if row.get("code") in MESSAGES:
            message = "Application preflight blocked installation. " + preflight_guidance(row["code"], pause.get("status"))
        elif row.get("code") in PAUSE_ERRORS:
            message = PAUSE_ERRORS[row["code"]]
        state = row.get("application_state", {})
        if state.get("status") == "incomplete":
            message += " Application state incomplete. Package retained. " + MESSAGES[state["code"]]
        elif state.get("status") == "not_authorized":
            message += " Application state skipped. Review checkout trust and application approval."
        elif state.get("status") == "upgraded":
            message += f" Application state upgraded from {state['previous']} to {state['expected']}."
        elif state.get("status") == "current":
            message += f" Application state current at version {state['expected']}."
        elif state.get("status") == "absent":
            message += " Application state absent. No database created."
        for key, label in (("worker", "Worker"), ("claude", "Claude"), ("server_stop", "MCP server")):
            value = row.get(key)
            if value in {"idle", "installed", "unchanged", "restarted_verified", "previous_preserved", "stopped"}:
                message += f" {label} {value.replace('_', ' ')}."
        if row.get("handover") == "recovery_required":
            message += " Application recovery required. Check health and recovery records before retrying the same approved install."
        if pause.get("status") == "waiting_for_idle":
            message = ("Application still busy. MCP pause retained before replacement. Let active turns finish, "
                       "then repeat the same operation with --pause-mcp. No background retry.")
        elif pause.get("status") == "restored":
            message += PAUSE_RESTORED
        elif pause.get("status") == "recovery_required":
            message += " MCP recovery required. Check application health and the selected setting before retrying with --pause-mcp."
        if status in {"installed", "updated", "unchanged"}:
            if row.get("mcp_activation"):
                message += plugin_activation.summary(row, state_unresolved)
                if row.get("skills") and row.get("hook_handlers"):
                    message += " Skill and hook activation remain unverified."
                elif row.get("skills"):
                    message += " Skill activation remains unverified."
                elif row.get("hook_handlers"):
                    message += " Hook activation remains unverified."
            else:
                message += " Runtime activation remains unverified."
            message += hook_summary(row, output.get("agent"))
            missing = row.get("missing_mcp_dependencies", [])
            if missing:
                message += " Missing MCP launch dependencies: " + ", ".join(json.dumps(name) for name in missing) + "."
            if state_unresolved:
                message += " Verify application compatibility before reloading the host."
            elif pause.get("status") == "restored" and not row.get("mcp_activation"):
                message += " Verify the selected server in a fresh session."
            elif row.get("reload") == "new_session_required" and not row.get("mcp_activation"):
                message += (
                    " Start a fresh host session or use its supported reload, "
                    "then verify the affected skills, MCP servers and hooks."
                )
        label = str(row["plugin"]).encode("unicode_escape").decode("ascii")
        lines.append(label + ": " + message)
    return "\n".join(lines)


def emit_operator_summary(message):
    """Human-readable delivery must not change the completed machine outcome."""
    try:
        if message:
            print(message, file=sys.stderr)
    except (OSError, ValueError):
        pass


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        validate(args)
        frozen = os.environ.get("INSTALL_PLUGINS_SNAPSHOT")
        here = Path(__file__).resolve().parent
        if args.check is None and (not frozen or here != Path(frozen)):
            # Run mutations from captured bytes so native self-update/removal cannot
            # replace modules halfway through a transaction. Never copy credentials.
            with tempfile.TemporaryDirectory(prefix="install-plugins-") as temporary:
                stage = Path(temporary).resolve()
                for path in here.glob("*.py"):
                    target = stage / path.name
                    target.write_bytes(regular(path))
                    target.chmod(0o600)
                result = subprocess.run([sys.executable, "-B", str(stage / "install_plugins.py"), *(sys.argv[1:] if argv is None else argv)],
                                        env={**os.environ, "INSTALL_PLUGINS_SNAPSHOT": str(stage)})
                return result.returncode
        output = run(args)
        print(json.dumps(output, indent=2), flush=True)
        emit_operator_summary(operator_summary(output))
        return 1 if any(r["status"] in {"failed", "inspection_unavailable"}
                        or r.get("mcp_pause", {}).get("status") == "recovery_required"
                        or r.get("handover") == "recovery_required"
                        or r.get("hook_completion") == "incomplete"
                        or r.get("application_state", {}).get("status") == "incomplete"
                        for r in output["results"]) else 0
    except (InstallError, OSError, ValueError) as exc:
        failure = {"status": "failed", "code": getattr(exc, "code", "INSTALL_FAILED"),
                   "message": str(exc) if isinstance(exc, InstallError) else "Cannot inspect or modify the selected installation safely"}
        if isinstance(exc, InstallError) and exc.details:
            failure["details"] = exc.details
        print(json.dumps(failure))
        pause = failure.get("details", {}).get("mcp_pause", {}).get("status")
        if pause == "waiting_for_idle":
            emit_operator_summary("MCP pause retained. Let active turns finish, then retry this update with --pause-mcp.")
            return 1
        if pause == "recovery_required":
            emit_operator_summary("MCP recovery required. Inspect the application and configuration before retrying with --pause-mcp.")
        message = preflight_guidance(failure["code"], pause)
        if pause == "restored":
            message += PAUSE_RESTORED
        emit_operator_summary(message)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
