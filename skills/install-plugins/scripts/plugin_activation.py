"""Verify approved local MCP applications on the calling Codex thread."""
from __future__ import annotations

import json
import re
import subprocess
import time

from plugin_hook_rpc import CodexHookRpc
from plugin_native import InstallError, name, regular, selector
from plugin_state import unique_fields


ERRORS = (InstallError, OSError, ValueError, RecursionError, subprocess.SubprocessError)
DIGESTS = ("build_identity", "catalog_identity")
RECHECK_SECONDS = 5


def identity(data):
    if not isinstance(data, dict) or not all(
        isinstance(data.get(key), str) and re.fullmatch("[0-9a-f]{64}", data[key])
        for key in DIGESTS
    ):
        raise ValueError("Missing runtime fingerprint")
    return {key: data[key] for key in DIGESTS}


def outcome(evidence, status, action="none"):
    evidence.update(status=status, action=action)


def prepare(native, row, plan, root):
    marker = root / "plugin-runtime.json"
    if plan is None:
        return None
    server = plan.verify(native, root, row)
    if not marker.exists():
        return None
    evidence = row["mcp_activation"][server]
    outcome(evidence, "unverified", "verify_session")
    declaration = json.loads(regular(marker, 4096), object_pairs_hook=unique_fields)
    if (not isinstance(declaration, dict) or type(declaration.get("schema")) is not int
            or declaration.get("schema") != 1 or declaration.get("server") != server
            or not set(declaration) <= {"schema", "server", "status_skill"}):
        raise ValueError("Invalid runtime declaration")
    if "status_skill" in declaration:
        skill = name(declaration["status_skill"])
        if skill not in row["skills"]:
            raise ValueError("Unknown status skill")
        evidence["verify_command"] = "$" + selector(row["plugin"])[0] + ":" + skill + " --status"
    if not native.env.get("CODEX_THREAD_ID") or server in row["missing_mcp_dependencies"]:
        return None
    try:
        data = plan.runtime_identity(native, root, row, server)
        if set(data) != set(DIGESTS):
            raise ValueError("Invalid installed identity")
        evidence["installed"] = identity(data)
    except ERRORS:
        # Distinguish a missing diagnostic result from a revoked or changed package.
        plan.verify(native, root, row)
        return None
    return server, evidence


def observe(rpc, row, server, evidence, *, recheck=False):
    """Project only comparable evidence. Never retain account, tool or worker data."""
    evidence.pop("observed", None)
    outcome(evidence, "unverified", "verify_session")
    try:
        data = rpc.runtime_status(row["plugin"], server)
    except ERRORS:
        return
    if not isinstance(data, dict):
        return
    state = row["application_state"]
    if "expected_workflow_version" in data:
        target = data["expected_workflow_version"]
        if type(target) is not int or target != state["expected"]:
            outcome(evidence, "blocked", "check_application")
            return
    if "database_status" in data or "workflow_version" in data:
        expected = "absent" if state["status"] == "absent" else "current"
        version = None if expected == "absent" else state["expected"]
        observed_version = data.get("workflow_version")
        if (data.get("database_status", expected) != expected or observed_version != version
                or type(observed_version) is not type(version)):
            outcome(evidence, "blocked", "check_application")
            return
    if data.get("catalog_observed") is not True:
        return
    try:
        observed = identity(data)
    except ValueError:
        return
    evidence["observed"] = observed
    if not recheck:
        evidence["before"] = observed
    if observed == evidence["installed"]:
        converged = (recheck and evidence["refresh"] in {"requested", "restored"}
                     and evidence.get("before", observed) != observed)
        outcome(evidence, "refreshed" if converged else "current")
    else:
        outcome(evidence, "restart_required", "restart_session")


def recheck(rpc, pending, deadline):
    """Share one deadline across all participants, waits and RPC exchanges."""
    rpc.deadline = deadline
    for delay in (0, 0.25, 0.75):
        if time.monotonic() + delay >= deadline:
            return
        if delay:
            time.sleep(delay)
        for row, server, evidence in pending:
            if time.monotonic() >= deadline:
                return
            observe(rpc, row, server, evidence, recheck=True)
        pending = [t for t in pending if t[2]["status"] in {"restart_required", "unverified"}]
        if not pending:
            return


def reconcile(native, source, targets, restored, revalidate):
    with CodexHookRpc(native, source, timeout=5, require_daemon=True) as rpc:
        for row, server, evidence in targets:
            observe(rpc, row, server, evidence)
        if any(item["status"] == "blocked" for _, _, item in targets):
            return
        if not any(item["status"] == "restart_required" for _, _, item in targets):
            return
        if not revalidate():
            return
        # An explicit pause restoration already requested the shared refresh.
        # Invalidate every participating observation before this shared operation.
        for _, _, item in targets:
            item.pop("observed", None)
            outcome(item, "unverified", "verify_session")
            item["refresh"] = "unconfirmed"
        confirmed = restored
        if not restored:
            try:
                confirmed = rpc.request("config/mcpServer/reload", None) == {}
            except ERRORS:
                # A lost reply does not establish whether the daemon applied the write.
                confirmed = False
        deadline = time.monotonic() + RECHECK_SECONDS
        if confirmed:
            for _, _, item in targets:
                item["refresh"] = "restored" if restored else "requested"
            recheck(rpc, targets, deadline)
            return
    # Discard the ambiguous transport. Rebind to the caller for reads only.
    if revalidate():
        with CodexHookRpc(native, source, timeout=5, require_daemon=True, deadline=deadline) as reader:
            recheck(reader, targets, deadline)


def verify_activation(native, results, applications, pauses):
    """Run once after all deliveries and pause cleanups, inside the operation lock."""
    if not applications:
        return
    blocked = any(
        row["status"] == "failed"
        or row.get("application_state", {}).get("status") in {"incomplete", "not_authorized"}
        or row.get("mcp_pause", {}).get("status") in {"waiting_for_idle", "recovery_required"}
        for row in results
    )
    try:
        pauses.require_clear()
    except ERRORS:
        blocked = True
    rows = [row for row in results if row["plugin"] in applications]
    for row in rows:
        row["mcp_activation"] = {server: {"status": "unsupported", "refresh": "none", "action": "none"}
                                 for server in row["mcp_servers"]}

    def revalidate():
        nonlocal blocked
        try:
            pauses.require_clear()
            for row in rows:
                plan, root = applications[row["plugin"]]
                if plan:
                    plan.verify(native, root, row)
        except ERRORS:
            blocked = True
        return not blocked

    targets = []
    source = None
    if not blocked:
        for row in rows:
            plan, root = applications[row["plugin"]]
            try:
                candidate = prepare(native, row, plan, root)
            except ERRORS:
                blocked = True
                break
            if candidate:
                source = plan.source
                targets.append((row, *candidate))
    if targets and not blocked:
        restored = any(row.get("mcp_pause", {}).get("status") == "restored" for row in results)
        try:
            reconcile(native, source, targets, restored, revalidate)
        except ERRORS:
            # Do not retry an ambiguous write or discard independently verified package results.
            pass
        revalidate()
        blocked |= any(item["status"] == "blocked" for _, _, item in targets)
    for row in rows:
        if blocked:
            for item in row["mcp_activation"].values():
                outcome(item, "blocked", "check_application")
        states = {item["status"] for item in row["mcp_activation"].values()}
        row["reload"] = ("deferred" if "blocked" in states else
                         "new_session_required" if "restart_required" in states else
                         "verify_session" if "unverified" in states else "not_requested")


def summary(row, blocked):
    messages = []
    for server, item in row.get("mcp_activation", {}).items():
        status = item["status"]
        text = {
            "unsupported": "verification unsupported.",
            "blocked": "verification blocked. Check application compatibility and recovery first.",
            "unverified": "activation unverified.",
            "current": "running build and tool catalog verified.",
            "refreshed": "refreshed and verified the running build and tool catalog.",
            "restart_required": "running build or tool catalog still differs from the installation.",
        }[status]
        if item["refresh"] == "requested" and status == "restart_required":
            text += " One automatic refresh did not resolve the mismatch."
        if item["refresh"] == "unconfirmed":
            text += " Refresh unconfirmed."
        if not blocked and status in {"restart_required", "unverified"}:
            check = item.get("verify_command", "/mcp verbose")
            if status == "restart_required":
                text += (" Exit the current Codex session, start a new one and run " + check
                         + ". If drift persists, inspect /mcp verbose. Use /daemon to restart the"
                         " shared background server only when other sessions are idle.")
            else:
                text += " Verify in a fresh Codex session with " + check + "."
        messages.append(" MCP " + json.dumps(server) + " " + text)
    return "".join(messages)
