"""Pure, bounded SDLC progress presentation. No clocks, I/O or scheduling authority."""
from __future__ import annotations

from datetime import datetime
import re
import textwrap

from workflow_state import digest
from workflow_security import contains_sensitive

SCHEMA = "workflow/progress-view-v1"
# Fit the terminal renderer's bounded flowchart subset, including omissions.
MAX_NODES = 16
MAX_EDGES = 18
MAX_VISIBLE_TASKS = 4
LABEL_WIDTH = 26
TEXT_WIDTH = 78
PURPOSE_WIDTH = 42
PURPOSE_WORDS = 5
PURPOSE_NOISE = {"a", "an", "the", "and", "of", "for", "to", "with", "under",
                 "against", "fresh", "verified", "corrected"}
IDENTITY = re.compile(r"(?:SLICE|FEAT|WAVE|TASK)-[0-9]{3,8}\Z")
STATES = {"planned", "assigned", "running", "finished", "submitted", "blocked",
          "replan_required", "terminated", "superseded", "done", "deferred",
          "prepared", "waves_running", "waves_completed", "helper_revision_pending"}
STATES |= {"preparing", "integrating", "integrated", "failed", "paused", "cancelled", "interrupted", "accepted"}
STATES |= {"diagnosing"}
STATES |= {"specs_prepared", "tdd_sealed", "repair_required", "sealed", "promoted", "cleanup",
           "design_revision_pending", "test_revision_pending", "validation_revision_pending",
           "source_revision_pending"}
PHASES = {"preflight", "implementing", "validating", "reviewing", "reporting"}
PHASE_LABELS = {"sdlc-auto-steering": "Steering", "sdlc-gather-context": "Context",
                "sdlc-create-requirements": "Requirements", "sdlc-create-design": "Design",
                "sdlc-create-plan": "Planning", "sdlc-prepare-execution": "Preparation",
                "sdlc-tdd": "Test design", "sdlc-implement-plan": "Implementation",
                "sdlc-validate-codes": "Validation", "sdlc-tests": "Tests",
                "sdlc-evaluate": "Evaluation", "sdlc-generate-documents": "Documentation",
                "sdlc-align": "Alignment", "sdlc-commit": "Delivery",
                "sdlc-uat-tests": "UAT", "post-uat-documents": "Documentation",
                "plan_locked": "Plan locked", "execution_prepared": "Execution prepared",
                "tests_red": "Tests: expected red", "tests_ready": "Tests ready",
                "troubleshoot": "Diagnosis",
                "complete": "Complete"}
STATE_LABELS = {"waves_running": "active waves", "waves_completed": "waves complete",
                "diagnosing": "diagnosis only; frozen",
                "replan_required": "replan required", "helper_revision_pending": "helper review pending",
                "specs_prepared": "specifications prepared", "tdd_sealed": "TDD sealed",
                "repair_required": "repair required", "design_revision_pending": "design revision pending",
                "test_revision_pending": "test revision pending",
                "validation_revision_pending": "validation revision pending",
                "source_revision_pending": "source revision pending"}


def identity(value):
    if not isinstance(value, str) or not IDENTITY.fullmatch(value):
        raise ValueError("progress identity is invalid")
    return value


def collect(values, program):
    """Project rechecked owner records; never substitute for delivery verification."""
    slices, delivered, gaps = [], [], []
    seen = set()
    for row in program.get("slices", []):
        sid = identity(row["id"])
        if sid in seen:
            raise ValueError("duplicate progress slice")
        seen.add(sid)
        slices.append({"id": sid, "depends_on": [identity(x) for x in row["depends_on"]]})
        completion = values.get(f"delivery/{sid}/completion.json")
        if completion is None:
            continue
        coordinator = values.get(f"execution/{sid}/coordinator.json", {})
        local = (completion.get("schema") == "workflow/local-delivery-completion-v1"
                 and completion.get("status") == "local-promoted"
                 and completion.get("execution_id") == sid
                 and coordinator.get("status") == "done"
                 and coordinator.get("promoted_head") == completion.get("result_sha")
                 and digest(coordinator) == completion.get("coordinator_sha256")
                 and values.get(f"delivery/{sid}/local-produced.json") == {
                     "schema": "workflow/local-delivery-producer-v1", "sha256": digest(completion)})
        submission = values.get(f"delivery/{sid}/submission.json", {})
        remote = (completion.get("schema") == "workflow/delivery-completion-v1"
                  and completion.get("status") == "result-verified"
                  and completion.get("execution_id") == sid
                  and completion.get("submission_sha256") == digest(submission)
                  and submission.get("status") == "merged"
                  and completion.get("result_sha") == submission.get("result_sha")
                  and completion.get("result_sha") == completion.get("ci", {}).get("result_sha")
                  and completion.get("ci", {}).get("outcome") == "ci-verified"
                  and completion.get("pages", {}).get("outcome") in {"pages-verified", "not-applicable"})
        if local or remote:
            delivered.append({"id": sid, "boundary": "local-promoted" if local else "merge-verified",
                              "record_sha256": digest(completion)})
        else:
            gaps.append(sid + " delivery record is inconsistent")
    phases = {}
    for path, value in values.items():
        match = re.fullmatch(r"phase/((?:SLICE|FEAT)-[0-9]{3,8})/current-state.json", path)
        if match:
            # Phase names are fixed owner vocabulary, never arbitrary task prose.
            phase = value.get("current_phase", "unknown")
            if not isinstance(phase, str) or phase not in PHASE_LABELS:
                phase = "unknown"
            phases[match[1]] = {"phase": phase, "status": value.get("status")}
    return {"slices": slices, "delivered": delivered, "phases": phases, "gaps": gaps,
            "run_fenced": bool(values.get("run.json", {}).get("fence")),
            "total": len(slices) if program else None,
            "delivery_evidence": "owner-record-bindings; historical qualification not replayed"}


def _state(value):
    return value if value in STATES else "unknown"


def _age(value, observed):
    try:
        age = (datetime.fromisoformat(observed) - datetime.fromisoformat(value)).total_seconds()
        return int(age) if age >= 0 else None
    except (TypeError, ValueError):
        return None


def _purpose_words(value):
    # Validate the entire input before shortening; never launder a private tail.
    if (not isinstance(value, str) or not 0 < len(value) <= 500 or value == "unavailable"
            or not re.fullmatch(r"[A-Za-z][A-Za-z0-9 ,():+' &-]*", value.removesuffix("."))
            or contains_sensitive(value)
            or any(len(word) > 24 for word in value.split())):
        return []
    return [word for word in re.findall(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*", value)
            if word.lower() not in PURPOSE_NOISE]


def _excerpt(words):
    if not words:
        return "purpose unavailable"
    if words[0].lower() == "document":
        words = ["Docs", *words[1:]]
    selected = " ".join(words[:PURPOSE_WORDS])
    if len(words) > PURPOSE_WORDS:
        selected += " ..."
    return textwrap.shorten(selected, width=PURPOSE_WIDTH, placeholder=" ...",
                            break_long_words=False, break_on_hyphens=False)


def _scope(rows):
    words = []
    seen = {"implement", "document", "add", "update", "test"}
    for row in rows:
        for word in _purpose_words(row.get("name")):
            if word.lower() not in seen:
                words.append(word)
                seen.add(word.lower())
    return _excerpt(words)


def view(state, observed_at):
    """Render only observed facts. Parallel claims are not native liveness proof."""
    inputs = state.get("progress_inputs")
    if inputs is None:
        return None  # Historical observations remain readable, not upgraded.
    completed = {row["id"] for row in inputs["delivered"]}
    executions = {identity(row["id"]): row for row in state["executions"]}
    tasks = {}
    records = [(row, False) for row in state["tasks"]]
    records.extend((row, True) for row in state.get("retired_tasks", []))
    for row, retired in records:
        sid, tid = identity(row["execution"]), identity(row["task_id"])
        if type(row.get("attempt", 0)) is not int or not 0 <= row.get("attempt", 0) <= 1000000:
            raise ValueError("progress attempt is invalid")
        tasks.setdefault(sid, []).append({
            "id": tid, "wave": identity(row["wave"]) if row.get("wave") else None,
            "state": _state(row["status"]), "attempt": row.get("attempt", 0),
            "purpose": _excerpt(_purpose_words(row.get("name"))), "retired": retired,
            "dependencies": [identity(d) for d in row.get("dependencies", [])],
            "claimed": bool(not retired and row["status"] == "running" and row.get("worker_started_at")
                            and row.get("worker_session_hash") and row.get("attempt", 0) > 0),
            "accepted": bool(row["accepted"]), "integrated": bool(row["integrated"]),
            "heartbeat_phase": row.get("heartbeat_phase") if row.get("heartbeat_phase") in PHASES else "unknown",
            "heartbeat_at": row.get("last_heartbeat_at"),
            "heartbeat_age_seconds": _age(row.get("last_heartbeat_at"), observed_at)})
    frontier = []
    for sid in sorted(set(inputs["phases"]) | executions.keys() | tasks.keys()):
        if sid in completed:
            continue
        execution = executions.get(sid, {})
        phase = inputs["phases"].get(sid, {})
        disposition = _state(execution.get("status"))
        if execution.get("recovery_state") == "diagnosing":
            disposition = "diagnosing"
        selected = sorted(tasks.get(sid, []), key=lambda row: row["id"])
        if disposition in {"deferred", "diagnosing", "done"}:
            # Retained allocation/heartbeat history cannot create live workers.
            selected = [{**row, "claimed": False} for row in selected]
        waves = execution.get("waves", [])
        if not waves and sid in state.get("planned_waves", {}):
            waves = [{"wave_id": f"WAVE-{index:03d}", "status": "planned", "task_ids": ids}
                     for index, ids in enumerate(state["planned_waves"][sid], 1)]
            membership = {tid: wave["wave_id"] for wave in waves for tid in wave["task_ids"]}
            selected = [{**row, "wave": membership[row["id"]]} for row in selected]
        closed_waves = {w["wave_id"] for w in waves if w.get("status") in {"done", "superseded"}}
        selected = [{**row, "claimed": False} if row["wave"] in closed_waves else row
                    for row in selected]
        frontier.append({"id": sid, "state": disposition, "phase": phase.get("phase", "unknown"),
                         "scope": _scope(row for row in state["tasks"] if row["execution"] == sid),
                         "scope_source": "member task names",
                         "phase_status": phase.get("status"), "tasks": selected,
                         "waves": [{"id": identity(w["wave_id"]), "state": _state(w.get("status")),
                                    "tasks": [identity(t) for t in w["task_ids"]]} for w in waves],
                         "reserved": 0 if disposition in {"deferred", "diagnosing", "done"} else execution.get("active_slots", 0)})
    frontier.sort(key=lambda row: (-sum(t["claimed"] for t in row["tasks"]), row["state"] == "deferred", row["id"]))
    claims = sum(t["claimed"] for row in frontier for t in row["tasks"])
    terminal = state.get("status") if state.get("status") in {"done", "cancelled", "failed", "interrupted"} else None
    deferred = sum(row["state"] == "deferred" for row in frontier)
    total = inputs["total"]
    delivery = f"{len(completed)} of {total}" if total is not None else "unknown total of"
    boundary = "local deliveries" if all(r["boundary"] == "local-promoted" for r in inputs["delivered"]) else "deliveries"
    count_text = (f"{delivery} slices have recorded {boundary}." if total is not None
                  else "Slice delivery total is unavailable.")
    if inputs["gaps"]:
        count_text = f"At least {len(completed)} recorded deliveries; some delivery records are unavailable."
    activity = (f"{claims} concurrent workflow claims" if claims > 1 else f"{claims} workflow claim" + ("s" if claims == 0 else ""))
    if terminal:
        activity = f"{claims} retained workflow claims"
    summary = f"Implementation update: {count_text} {activity}; native liveness unobserved."
    if terminal:
        summary += f" Run {terminal}."
    repair_count = len(state.get("repair_dispatches", []))
    if repair_count:
        summary += f" {repair_count} counted repair dispatch" + ("es." if repair_count != 1 else ".")
    if deferred:
        summary += f" {deferred} slices deferred."
    paused = state.get("status") == "paused" or inputs.get("run_fenced", False)
    if terminal:
        next_boundary = ("Complete under the recorded objective; no further dispatch." if terminal == "done"
                         else "Next: coordinator reconciles retained work and cleanup; no new dispatch.")
    elif paused:
        summary += " Dispatch paused or fenced."
        next_boundary = "Next: coordinator follows the recorded pause or steering boundary."
    elif claims:
        next_boundary = "Next: worker result and ordinary task admission."
    elif any(row["state"] == "diagnosing" for row in frontier):
        next_boundary = "Next: bounded diagnosis; execution remains frozen until counted recovery admission."
    elif state.get("status") == "blocked" or any(row["phase_status"] == "blocked" for row in frontier if row["state"] != "deferred"):
        next_boundary = "Next: coordinator resolves the recorded blocker."
    elif any(row["state"] == "waves_completed" for row in frontier):
        next_boundary = "Next: final gates and delivery admission."
    elif frontier and any(row["state"] != "deferred" for row in frontier):
        next_boundary = "Next: coordinator continues the current phase; task readiness requires owner checks."
    else:
        next_boundary = "Next: coordinator checks remaining program eligibility."
    graph, omitted, outline, detail_counts = diagram(frontier, inputs, paused=paused, terminal=terminal)
    semantic = {"frontier": [{**r, "tasks": [{k: v for k, v in t.items()
                if k not in {"heartbeat_at", "heartbeat_age_seconds"}} for t in r["tasks"]]} for r in frontier],
                "completed": inputs["delivered"], "total": total, "gaps": inputs["gaps"],
                "slice_dependencies": inputs["slices"], "run_status": state.get("status"),
                "run_phase": state.get("phase"), "run_fenced": inputs.get("run_fenced", False),
                "objective": state.get("objective", {}).get("sha256"),
                "repair_controls": state.get("repair_controls", []),
                "repair_dispatches": [row["dispatch_id"] for row in state.get("repair_dispatches", [])]}
    return {"schema": SCHEMA, "id": digest(semantic), "observed_at": observed_at,
            "summary": summary, "next": next_boundary, "diagram": graph,
            "tree": "\n".join(outline),
            "text": summary + " " + next_boundary + "\n" + "\n".join(outline),
            "counts": {"delivered": len(completed), "total": total, "workflow_claims": claims,
                       "reserved": sum(r["reserved"] for r in frontier), "native_running": None,
                       "deferred": deferred, "repair_dispatches": repair_count},
            "frontier": frontier, "omitted": omitted, "gaps": inputs["gaps"],
            "detail_counts": detail_counts,
            "evidence": inputs["delivery_evidence"],
            "legend": "Branches: ownership/claim. After/requires: dependencies. Slice scope comes from task names. Hidden detail covers unfinished slices, not completed or remaining totals. Claims are not native liveness."}


def diagram(frontier, inputs, *, paused=False, terminal=None):
    lines = ["flowchart TB"]
    labels = {}
    children, dependencies = {}, {}
    dependency_count = 0
    worker_count = 0
    task_count = 0
    nodes, task_nodes, wave_nodes, slice_nodes = {}, {}, {}, {}
    omitted = {"slices": 0, "waves": 0, "tasks": 0, "workers": 0, "dependencies": 0}
    hidden = {reason: dict.fromkeys(omitted, 0) for reason in ("history", "deferred", "limit")}
    totals = {"slices": len(frontier), "waves": sum(len(r["waves"]) for r in frontier),
              "tasks": sum(len(w["tasks"]) for r in frontier for w in r["waves"]),
              "workers": sum(t["claimed"] for r in frontier for t in r["tasks"]),
              "dependencies": 0}

    def hide(reason, **counts):
        for kind, count in counts.items():
            omitted[kind] += count
            hidden[reason][kind] += count

    def node(key, label):
        if len(nodes) >= MAX_NODES - 1:
            return None
        name = f"n{len(nodes)}"
        nodes[key] = name
        # Labels use validated identifiers, fixed vocabulary and safe excerpts.
        lines.append(f'  {name}["{_mermaid_label(label)}"]')
        labels[name] = label
        return name

    def edge(a, b, label=None):
        nonlocal dependency_count
        if a and b:
            if label:
                if dependency_count >= MAX_EDGES - MAX_NODES:
                    hide("limit", dependencies=1)
                    return
                dependency_count += 1
            lines.append(f"  {a} -. {label} .-> {b}" if label else f"  {a} --> {b}")
            if label:
                relation = "after" if label == "next wave" else "requires"
                dependencies.setdefault(b, []).append(relation + " " + labels[a].split(" | ")[0])
            else:
                children.setdefault(a, []).append(b)

    hq = node("hq", "HQ | user-facing supervision")
    coordinator_label = "run " + terminal if terminal else "dispatch paused or fenced" if paused else "plans and dispatches"
    coordinator = node("coordinator", "Coordinator | " + coordinator_label)
    edge(hq, coordinator)
    delivery_label = (f"Recorded deliveries: {len(inputs['delivered'])} / {inputs['total']}"
                      if inputs["total"] is not None else "Delivery total unavailable")
    if inputs["gaps"]:
        delivery_label = f"At least {len(inputs['delivered'])} deliveries | count incomplete"
    completed = node("history", delivery_label)
    edge(coordinator, completed)
    for row in frontier:
        sid = row["id"]
        sn = node(sid, f"{sid} | {STATE_LABELS.get(row['state'], row['state'])} | {PHASE_LABELS.get(row['phase'], 'unknown')} | scope: {row['scope']}")
        if sn is None:
            hide("limit", slices=1)
        slice_nodes[sid] = sn
        edge(coordinator, sn)
        by_id = {t["id"]: t for t in row["tasks"]}
        for wave in row["waves"]:
            wid = wave["id"]
            reason = ("history" if wave["state"] in {"done", "superseded"}
                      else "deferred" if row["state"] == "deferred" else None)
            if reason:
                hide(reason, waves=1, tasks=len(wave["tasks"]))
                continue
            size = len(wave["tasks"])
            batch = f"{size} task" + ("s" if size != 1 else "")
            wn = node((sid, wid), f"{wid} | {wave['state']} | {batch}") if sn else None
            wave_nodes[(sid, wid)] = wn
            hide("limit", waves=int(wn is None))
            edge(sn, wn)
            for tid in wave["tasks"]:
                task = by_id[tid]
                label = "admitted" if task["accepted"] else STATE_LABELS.get(task["state"], task["state"])
                if terminal and task["claimed"]:
                    label = "retained claim"
                tn = node((sid, tid), f"{tid} | {label} | {task['purpose']}") if wn and task_count < MAX_VISIBLE_TASKS else None
                task_count += tn is not None
                task_nodes[(sid, tid)] = tn
                hide("limit", tasks=int(tn is None))
                edge(wn, tn)
                if task["claimed"]:
                    worker_count += 1
                    worker_label = "retained claim" if terminal else task["heartbeat_phase"] + " reported"
                    worker = node((sid, tid, "worker"), f"Worker {worker_count} | attempt {task['attempt']} | {worker_label}") if tn else None
                    hide("limit", workers=int(worker is None))
                    edge(tn, worker)
        for previous, following in zip(row["waves"], row["waves"][1:]):
            totals["dependencies"] += 1
            a, b = wave_nodes.get((sid, previous["id"])), wave_nodes.get((sid, following["id"]))
            if a and b:
                edge(a, b, "next wave")
            else:
                omitted["dependencies"] += 1
        for task in row["tasks"]:
            for dependency in task["dependencies"]:
                totals["dependencies"] += 1
                a, b = task_nodes.get((sid, dependency)), task_nodes.get((sid, task["id"]))
                if a and b:
                    edge(a, b, "requires")
                else:
                    omitted["dependencies"] += 1
    for row in inputs["slices"]:
        if row["id"] not in slice_nodes:
            continue
        for dependency in row["depends_on"]:
            totals["dependencies"] += 1
            a, b = slice_nodes.get(dependency), slice_nodes[row["id"]]
            if a and b:
                edge(a, b, "requires")
            else:
                omitted["dependencies"] += 1
    if any(omitted.values()):
        # One final node is reserved so truncation is always visible.
        nouns = {"slices": "slice", "waves": "wave", "tasks": "task", "workers": "worker", "dependencies": "dependency edge"}
        parts = []
        for reason, counts in hidden.items():
            collapsed = ", ".join(f"{count} {nouns[kind]}" + ("s" if count != 1 else "")
                                  for kind, count in counts.items() if count and kind != "dependencies")
            if collapsed:
                parts.append(reason + ": " + collapsed)
        if omitted["dependencies"]:
            count = omitted["dependencies"]
            parts.append(f"{count} dependency link" + ("s" if count != 1 else "") + " not drawn")
        labels["omitted"] = "Hidden detail (not totals) | " + " | ".join(parts)
        lines.append(f'  omitted["{_mermaid_label(labels["omitted"])}"]')
        edge(coordinator, "omitted")
    detail_counts = {"scope": "decomposed unfinished slices, including retained history",
                     "total": totals, "shown": {k: totals[k] - omitted[k] for k in totals},
                     "hidden": omitted.copy(), "hidden_work_by_reason": {
                         reason: {k: v for k, v in counts.items() if k != "dependencies"}
                         for reason, counts in hidden.items()}}
    return "\n".join(lines), omitted, _text_tree(hq, labels, children, dependencies), detail_counts


def _mermaid_label(label):
    # Only fixed ASCII vocabulary, validated IDs and safe excerpts reach here. The
    # terminal supports br breaks, but not classDef, CSS or arbitrary HTML.
    return "<br>".join(line for part in label.split(" | ")
                      for line in textwrap.wrap(part, width=LABEL_WIDTH))


def _text_tree(root, labels, children, dependencies):
    """Render the same bounded ownership tree and dependency edges without ANSI."""
    lines = []

    def visit(name, prefix="", connector="", continuation=""):
        label = labels[name]
        if dependencies.get(name):
            label += " [" + "; ".join(dependencies[name]) + "]"
        wrapped = textwrap.wrap(label, width=TEXT_WIDTH - len(prefix + connector))
        lines.append(prefix + connector + wrapped[0])
        lines.extend(prefix + continuation + line for line in wrapped[1:])
        branch = children.get(name, [])
        for index, child in enumerate(branch):
            last = index == len(branch) - 1
            visit(child, prefix + continuation, "`-- " if last else "|-- ",
                  "    " if last else "|   ")

    visit(root)
    return lines
