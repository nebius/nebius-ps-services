"""Current design invariants and small synthetic transition oracles."""

from datetime import datetime


def automation_due(now, slot, starts, ends, catchup):
    """Admission uses database time; a future nominal slot is never due."""
    return starts <= slot < ends and 0 <= (now - slot).total_seconds() <= catchup


def select_model(explicit, agent, parent, project, configurations, eligible):
    """An invalid explicit choice fails; only an eligible parent is inherited."""
    for source, choice in [
        ("run", explicit),
        ("agent", agent),
        ("project", project),
        ("parent", parent if parent in eligible else None),
    ]:
        if choice is not None:
            return source, choice, choice in configurations and configurations[choice]
    return None, None, False


def validate_current(load, domain, check):
    definitions = domain["$defs"]
    protocols = {p["id"]: p for p in load("protocols.json")["protocols"]}
    acceptance = {t["id"]: t for t in load("acceptance.json")["tests"]}
    impl = load("implementation.json")
    for name in ["AutomationSettings", "AutomationRevision"]:
        check(
            {
                "starts_at",
                "ends_at",
                "budget_period_seconds",
                "budget_period_anchor_at",
                "max_period_actions",
            }
            <= set(definitions[name]["required"]),
            "Automation requires bounded time and budget: " + name,
        )
    check(
        {"draft", "active", "paused", "authorization-needed", "expired", "archived"}
        == set(definitions["AutomationRevision"]["properties"]["state"]["enum"]),
        "Automation lifecycle vocabulary",
    )
    check(
        protocols["CLOUD-WORKSPACE"]["states"] == protocols["WORKSPACE-LIFECYCLE"]["states"]
        and "deleting" in protocols["CLOUD-WORKSPACE"]["states"],
        "Workspace deleting state alignment",
    )
    check(
        all(
            acceptance[i]["applies_to"] == "enabled-nebius-workload-identity"
            for i in ["WI-02", "WI-03", "WI-04", "WI-06", "WI-07", "WI-08", "WI-09", "WI-10"]
        ),
        "Optional Nebius qualification",
    )
    check(
        "enabled-nebius-workload-identity" in impl["release_gate"]["applicability"],
        "Optional Nebius release gate",
    )
    spec = definitions["DeploymentProfile"]["properties"]["spec"]
    check(
        "nebius_workload_identity_bindings" not in spec.get("required", []),
        "Provider-neutral deployment must not mandate Nebius",
    )
    check(
        "workload_identity_bindings" in spec["properties"],
        "Generic workload identity binding missing",
    )
    check(
        "pattern" in definitions["AutomationTrigger"]["oneOf"][0]["properties"]["expression"],
        "Calendar grammar missing",
    )
    rules = " ".join(protocols["AUTOMATION-ADMISSION"]["ordered_rules"])
    check(
        "0 <= db_now - canonical_nominal_slot <= catchup_seconds" in rules,
        "Automation must reject future slots",
    )
    time = datetime.fromisoformat
    start, end = time("2026-01-01T00:00:00+00:00"), time("2026-01-02T00:00:00+00:00")
    for now, slot, expected in [
        ("12:00:00", "12:00:00", True),
        ("12:00:00", "12:00:01", False),
        ("12:00:00", "11:59:00", True),
        ("12:00:00", "11:58:59", False),
    ]:
        check(
            automation_due(
                time("2026-01-01T" + now + "+00:00"),
                time("2026-01-01T" + slot + "+00:00"),
                start,
                end,
                60,
            )
            == expected,
            "Automation due-time counterexample: " + slot,
        )
    configs = {"parent": True, "project": True, "invalid": False}
    for explicit, parent, eligible, expected in [
        (None, "parent", {"parent"}, ("project", "project", True)),
        (None, "invalid", set(), ("project", "project", True)),
        ("invalid", "parent", {"parent"}, ("run", "invalid", False)),
    ]:
        check(
            select_model(explicit, None, parent, "project", configs, eligible) == expected,
            "Model precedence/eligibility counterexample",
        )
    check(
        select_model(None, None, "invalid", None, configs, set()) == (None, None, False),
        "Ineligible parent cannot supply missing selection",
    )
    check(
        select_model(None, None, "parent", None, configs, {"parent"}) == ("parent", "parent", True),
        "Eligible parent only after absent earlier tiers",
    )
    rows = {r["id"]: r for r in load("design-readiness.json")["qualification_inputs"]}
    check(
        "SMTP" in rows["I-18"]["required_input"] and "Q-SMTP" in rows["I-18"]["gates"],
        "SMTP readiness input/gate",
    )
