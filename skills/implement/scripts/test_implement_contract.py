#!/usr/bin/env python3
"""Public Implement instruction checks, independent of SDLC and managed-worktree engines."""

from fractions import Fraction
import importlib.util
import json
from os.path import normpath
from pathlib import Path
import re
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
VERIFIER = ROOT.parent / "implement-test/scripts/verify_implement.py"
_spec = importlib.util.spec_from_file_location("implement_public_verifier", VERIFIER)
_verifier = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_verifier)
contract = _verifier.contract


class ImplementContractTests(unittest.TestCase):
    def test_test_first_loop_precedes_integration(self):
        skill = (ROOT / "SKILL.md").read_text()
        self.assertIn("implementation-loop.md#testing-each-behavior", skill)
        procedure = (ROOT / "references/implementation-loop.md").read_text()
        start = procedure.index("## Testing each behavior")
        end = procedure.index("## Integrate into the lead and validate")
        loop = " ".join(procedure[start:end].split())
        phases = ("**Impact.**", "**Red.**", "**Green.**", "**Refactor.**")
        positions = [loop.index(phase) for phase in phases]
        self.assertEqual(positions, sorted(positions))
        for rule in (
            "affected consumers",
            "expected failure",
            "already passing",
            "independent alternative",
            "same test",
            "retain the regression",
            "characterization",
            "observable",
            "critical workflows",
            "L1", "L2", "L3", "L4",
            "on demand",
        ):
            with self.subTest(rule=rule):
                self.assertIn(rule.lower(), loop.lower())

    def test_coverage_targets_distinguish_changed_and_existing_code(self):
        loop = (ROOT / "references/implementation-loop.md").read_text()
        table = loop.partition("### Coverage decisions")[2].split("\n## ", 1)[0]
        targets = re.findall(r"^\| ([^|]+) \| (\d+)% \| (\w+) \|$", table, re.M)
        self.assertCountEqual(targets, [
            ("Changed executable code", "90", "Direct"),
            ("Changed critical code", "95", "Direct"),
            ("Overall executable code", "80", "Baseline"),
            ("Critical component", "95", "Baseline"),
            ("Branches", "80", "Baseline"),
        ])
        for rule in ("unrounded", "stricter", "unknown", "mandatory", "zero denominator"):
            self.assertIn(rule, table.lower())

        # Check the worked examples against the published floors without rounding.
        cases = (ROOT / "evals/workflow-cases.md").read_text()
        examples = cases.partition("## Coverage examples")[2].split("\n## ", 1)[0]
        gates = {name: (Fraction(int(pct), 100), rule) for name, pct, rule in targets}
        outcomes = set()
        rows = [line for line in examples.splitlines() if line.startswith("|")]
        for row in rows[2:]:  # Skip the Markdown header and alignment row.
            scope, base, required, measured, verdict = map(str.strip, row.strip("|").split("|"))
            with self.subTest(row=row):
                target, rule = gates[scope]
                floor = min(target, Fraction(base)) if rule == "Baseline" else target
                passed = Fraction(measured) >= max(floor, Fraction(required))
                self.assertEqual(verdict, "Pass" if passed else "Hold")
                outcomes.add((scope, passed))
        self.assertEqual(outcomes, {(name, ok) for name in gates for ok in (True, False)})

    def test_proof_survives_dispatch_integration_and_resume(self):
        for filename, rules in (
            ("ready-queue", ("verification_ref", "expected red", "failed worker attempt")),
            ("worktree-cleanup", ("combined candidate", "coverage decisions", "worker passes")),
            ("checkpoint-handoff", ("test identity", "first unverified", "red evidence", "green retest")),
        ):
            text = (ROOT / "references" / f"{filename}.md").read_text()
            for rule in rules:
                with self.subTest(filename=filename, rule=rule):
                    self.assertIn(rule, " ".join(text.lower().split()))

    def test_stale_registered_history_route_keeps_acceptance_and_owner_guards(self):
        cleanup = (ROOT / "references/worktree-cleanup.md").read_text()
        heading = "## Stale registered contribution followed by current-base integration"
        self.assertIn(heading, cleanup)
        procedure = " ".join(cleanup.split(heading, 1)[1].split("\n## ", 1)[0].split())
        for boundary in (
            "ordinary registration has no merge parent",
            "accepted contribution worth preserving",
            "entire original unselected source/index remainder",
            "one-parent preparatory history commit",
            "product acceptance remains pending",
            "Do not accept, promote, deliver or retire",
            "ordinary hooks",
            "distinct finite allocation",
            "clean candidate from the current accepted base",
            "exact preparatory commit as its merge parent",
            "both actual parents",
            "current prerequisites",
            "HEAD-sensitive generated outputs",
            "old terminal records stay immutable",
            "explicit no-commit and frozen-baseline restrictions",
        ):
            with self.subTest(boundary=boundary):
                self.assertIn(boundary, procedure)
        anchor = "worktree-cleanup.md#stale-registered-contribution-followed-by-current-base-integration"
        self.assertIn(anchor, (ROOT / "references/implementation-loop.md").read_text())
        self.assertIn("## Frozen history merge followed by a necessary repair", cleanup)

    def test_unblock_work_is_part_of_the_normal_loop(self):
        for name in ("SKILL.md", "README.md"):
            self.assertIn("implementation-loop.md#resolve-blocked-work", (ROOT / name).read_text())
        text = (ROOT / "references/implementation-loop.md").read_text()
        section = " ".join(text.split("## Resolve blocked work", 1)[1].split("## ", 1)[0].split())
        for item in ("before parking", "troubleshoot", "design", "producer",
                     "test-software-in-container", "original acceptance criterion",
                     "fresh trial", "independent", "replan", "uncertain effects",
                     "next action", "revisit condition"):
            with self.subTest(item=item):
                self.assertIn(item, section)

    def test_container_selection_is_explicit_scoped_and_evidence_based(self):
        skill = (ROOT / "SKILL.md").read_text()
        readme = (ROOT / "README.md").read_text()
        for surface in (skill, readme):
            self.assertIn("implementation-loop.md#optional-container-testing", surface)
            self.assertIn("--continue --takeover --test-in-container", surface)
        loop = (ROOT / "references/implementation-loop.md").read_text()
        section = loop.split("## Optional container testing", 1)[1].split("\n## ", 1)[0]
        for phrase in ("explicit selection", "test-software-in-container", "--install",
                       "--test --test-target source", "plan_matrix.py", "check_evidence.py",
                       "fresh writable state", "matching baselines", "installed origin",
                       "INCOMPLETE", "independent work", "production"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, " ".join(section.split()))

    def test_public_interface_and_explicit_policy(self):
        self.assertEqual(contract(ROOT)[0], "PASS")

    def test_help_is_report_only(self):
        content = (ROOT / "SKILL.md").read_text()
        help_body = " ".join(
            content.split("## Help\n", 1)[1].split("\n## ", 1)[0].split()
        )
        self.assertIn("return concise help and stop before", help_body)
        self.assertIn(
            "help is report-only: do not call any additional tools", help_body
        )
        self.assertIn("inspect project state, or modify files", help_body)
        self.assertIn("No additional public flags", help_body)

    def test_ordinary_procedure_has_no_shared_sdlc_reference(self):
        skill = (ROOT / "SKILL.md").read_text()
        loop = (ROOT / "references/implementation-loop.md").read_text()
        self.assertIn("references/implementation-loop.md", skill)
        for text in (skill, loop, (ROOT / "README.md").read_text()):
            self.assertIn("current", text)
            self.assertIn("checkout", text)
            self.assertNotIn("lead-workflow.md", text)
            self.assertNotIn("objective-contract.md", text)
            self.assertNotIn("workflow_local.py", text)
            self.assertNotIn("local-workflow/plan-v1", text)
        self.assertIn("no new procedure artifact as an admission requirement", loop)
        self.assertIn("never invent a default retry budget", loop)

    def test_workers_and_existing_authority_remain_bounded(self):
        skill = " ".join((ROOT / "SKILL.md").read_text().split())
        for phrase in (
            "Native workers are optional",
            "up to four planning and sixteen implementation reservations (coding and review)",
            "plus one lead: twenty managed workers and twenty-one managed total",
            "Fresh complete rosters",
            "resource checks may impose stricter limits",
            "not intercept native calls outside this workflow",
            "workers do not delegate",
            "explicit limits",
            "Native Git worktree creation for isolation is part of Implement",
            "code-review",
            "align",
        ):
            self.assertIn(phrase, skill)
        self.assertIn("Do not reset, stash, switch or absorb unrelated work", skill)

    def test_invocation_metadata_uses_current_pool_and_readiness_contract(self):
        metadata = (ROOT / "agents/openai.yaml").read_text()
        for boundary in (
            "ten genuinely ready queued coding tasks, including prepared serial work",
            "four planning and sixteen implementation reservations",
            "coding and review share the implementation pool",
            "one lead gives twenty-one configured total",
            "lower observed native ceiling",
            "explicit spawn or quiescent-handle reuse target",
            "active and charged pool counts",
        ):
            with self.subTest(boundary=boundary):
                self.assertIn(boundary, metadata)
        self.assertNotIn("eight managed reservations", metadata)
        self.assertNotIn("ready compatible coding tasks", metadata)

    def test_queue_readiness_and_pipeline_do_not_change_acceptance_or_authority(self):
        loop = " ".join((ROOT / "references/implementation-loop.md").read_text().split())
        for boundary in (
            "ready-queue.md",
            "ten **ready queued coding tasks**, including prepared serial work",
            "Planned dependency-waiting tasks are not ready",
            "Planning, review, running, reserved, proposed and stale tasks do not fill the target",
            "Do not stop at reporting a deficit",
            "create filler or trivial splits, or weaken prerequisites to reach ten",
            "Scan the remaining accepted backlog beyond the current slice",
            "atomically claim the task's pool slot, native target and conflicts",
            "do not prove quiescence or authorize automatic replay",
            "separate worktrees do not satisfy an unfinished interface",
            "reconcile affected stale inputs and rerun required checks",
            "queue state holds new managed launches",
            "preserve ongoing safe work and do not use a fallback store",
        ):
            with self.subTest(boundary=boundary):
                self.assertIn(boundary, loop)
        self.assertNotIn("within the current slice without waiting", loop)
        self.assertIn("no new procedure artifact as an admission requirement", loop)
        self.assertIn("Help/status remain read-only", loop)

    def test_pool_and_native_capacity_contract_preserves_history_and_single_batch(self):
        reference = " ".join((ROOT / "references/ready-queue.md").read_text().split())
        for boundary in (
            "observe-native-capacity",
            "stored task, attempt or roster shapes",
            "including the lead and all occupants in the observed ceiling scope",
            "Refresh capacity after each new roster",
            "exact recorded historical receipt before validating today's payload shape",
            "every new claim requires `worker_id`",
            "Never reset the queue or discard history for this update",
            "dispatchable_all_ids",
            "dispatchable_targets",
            "pools.planning",
            "pools.implementation",
        ):
            with self.subTest(boundary=boundary):
                self.assertIn(boundary, reference)
        loop = " ".join((ROOT / "references/implementation-loop.md").read_text().split())
        self.assertIn("cannot spend the same last slot twice", loop)
        self.assertIn("Idle handles still use native slots", loop)

    def test_report_distinguishes_prepared_work_from_launch_capacity(self):
        loop = " ".join((ROOT / "references/implementation-loop.md").read_text().split())
        for boundary in (
            "exactly these eight fields",
            "Work this interval",
            "confirmed coding starts",
            "accepted coding results",
            "Current issues",
            "Parked issues",
            "explicit queue diagnostics",
            "[parallel]",
            "[serial]",
            "Dependency-waiting tasks stay planned",
            "Never pad the buffer or count planning as coding-ready",
        ):
            with self.subTest(boundary=boundary):
                self.assertIn(boundary, loop)
        self.assertNotIn("Issues at the moment that is being resolved", loop)
        self.assertNotIn("Issues have been parked for your review later", loop)

    def test_progress_example_leads_with_activity_without_a_queue_ratio(self):
        loop = (ROOT / "references/implementation-loop.md").read_text()
        example = loop.split("> Report time:", 1)[1].split("\n\n", 1)[0]
        fields = [line[2:].split(":", 1)[0] for line in example.splitlines() if line.startswith("> ")]
        self.assertEqual(fields, [
            "Work this interval", "Done", "Number of active workers", "Current issues",
            "Parked issues", "Current Task", "Next Task", "Any help from you needed",
        ])
        self.assertNotIn("/10", example)
        for path in ("SKILL.md", "README.md", "references/dispatch-heartbeat.md"):
            with self.subTest(path=path):
                instructions = " ".join((ROOT / path).read_text().split())
                self.assertIn("**Work this interval**, **Done**, **Number of active workers**", instructions)
                self.assertNotIn("Num of tasks ready", instructions)

    def test_instruction_contract_freezes_project_before_routing_writes(self):
        skill = " ".join((ROOT / "SKILL.md").read_text().split())
        loop = " ".join(
            (ROOT / "references/implementation-loop.md").read_text().split()
        )
        for content in (skill, loop):
            for boundary in (
                "explicit target folder, otherwise the invocation working directory",
                "does not retarget the task",
                "target isolates the whole repository",
            ):
                with self.subTest(boundary=boundary):
                    self.assertIn(boundary, content)
        for boundary in (
            "canonical, component-aware containment, not a textual prefix",
            "reject symlink escapes or a different repository",
            "Outside it, edit the corresponding path directly in the current human checkout",
            "an explicit wider-isolation instruction takes precedence",
            "not wait for selected-project completion, commits or worktree creation",
            "Before **selected-project writes**",
        ):
            with self.subTest(boundary=boundary):
                self.assertIn(boundary, loop)
        self.assertNotIn("Before **any repository write**", loop)

    def test_instruction_contract_excludes_outside_recovery_from_slice_delivery(self):
        loop = " ".join(
            (ROOT / "references/implementation-loop.md").read_text().split()
        )
        for boundary in (
            "actual recorded task/assignment inputs",
            "commits and later final delivery",
            "Do not copy a whole tree, replay seeded dirt",
            "validate the actual human-checkout bytes",
            "Preserve current human edits, branch, HEAD and index",
            "do not stage, commit or switch branches as a side effect",
        ):
            with self.subTest(boundary=boundary):
                self.assertIn(boundary, loop)

    def test_session_actions_have_no_execution_service(self):
        content = (ROOT / "SKILL.md").read_text()
        self.assertIn("actions are instructions for the current agent", content)
        self.assertIn("`progress-report` returns the workstation timestamp", content)
        self.assertIn("`status` returns [local delivery status]", content)
        self.assertIn("Both reports are read-only", content)
        self.assertIn("exact owned work", content)
        self.assertIn("Progress hooks are report-only", content)
        self.assertIn("combined Codex heartbeat", content)
        self.assertIn("authentication and security guards remain enforced", content)

    def test_heartbeat_is_private_and_preserves_lifecycle_boundaries(self):
        content = " ".join(
            (ROOT / "references/dispatch-heartbeat.md").read_text().split()
        )
        for action in (
            "status",
            "start --expected-epoch <observed-epoch>",
            "review-ack --generation <generation> --token <pending-token>",
            "stop --generation <generation>",
        ):
            self.assertIn(action, content)
        for boundary in (
            "No public command or flag is added",
            "only after that review, its dispatch decision and progress report",
            "Compaction leaves the existing generation and timer owner unchanged",
            "Explicit start/continue is required after startup/resume",
            "an idle conversation is not woken",
            "unregistered and unsupported",
            "One current pending token requests one combined review and report",
            "The default interval is thirty minutes",
            "no competing procedural reporting clock",
        ):
            self.assertIn(boundary, content)

    def test_bad_public_commands_and_missing_documents_fail(self):
        with tempfile.TemporaryDirectory() as temporary:
            candidate = Path(temporary) / "implement"
            (candidate / "agents").mkdir(parents=True)
            (candidate / "agents/openai.yaml").write_text(
                (ROOT / "agents/openai.yaml").read_text()
            )
            original = (ROOT / "SKILL.md").read_text()
            for action in ("workspace", "run", "integrate", "remove", "--resume"):
                with self.subTest(action=action):
                    (candidate / "SKILL.md").write_text(
                        original + f"\nUse `$implement {action}`.\n"
                    )
                    self.assertEqual(contract(candidate)[0], "FAIL")
            (candidate / "SKILL.md").unlink()
            self.assertEqual(contract(candidate)[0], "FAIL")

    def test_evals_cover_direct_coding_and_real_limits(self):
        value = json.loads((ROOT / "evals/evals.json").read_text())
        self.assertEqual(value["skill_name"], "implement")
        cases = value["evals"]
        self.assertEqual(len({case["id"] for case in cases}), len(cases))
        self.assertTrue(all(case["prompt"] and case["assertions"] for case in cases))
        combined = json.dumps(cases)
        self.assertIn("human checkout", combined)
        self.assertIn("invent", combined)
        self.assertIn("status", combined)

    def test_milestone_contract_and_recovery(self):
        for name in ("SKILL.md", "README.md"):
            surface = (ROOT / name).read_text()
            self.assertIn("$implement --deliver [project-folder]", surface)
            self.assertIn("$implement --deliver --takeover [project-folder]", surface)
            self.assertIn("references/milestone-delivery.md", surface)
        procedure = " ".join((ROOT / "references/milestone-delivery.md").read_text().split())
        for phrase in ("DELIVERING", "DELIVERY_BLOCKED", "DELIVERED_CLEANUP_PENDING",
                       "DELIVERED_PAUSED", "COMPLETED", "three active development days",
                       "implement-deliver", "implement-release", "implement-restart",
                       "ordinary checkpoint", "non-default", "squash", "no new dispatch"):
            self.assertIn(phrase, procedure)
        self.assertIn("--deliver --takeover", (ROOT / "agents/openai.yaml").read_text())

    def test_continue_requires_explicit_takeover_for_foreign_sessions(self):
        skill = (ROOT / "SKILL.md").read_text()
        handoff = (ROOT / "references/checkpoint-handoff.md").read_text()
        self.assertIn("$implement --continue --takeover [project-folder]", skill)
        same, takeover = handoff.split("## Explicit takeover into this session", 1)
        self.assertIn("Never\nlist, inspect or contact other native sessions", same)
        self.assertIn("No session ID is", skill)
        for boundary in ("owner digest", "exact handoff digest", "Competing receivers",
                         "never retry with a refreshed digest", "only the receiver"):
            self.assertIn(boundary, takeover)
        cases = json.loads((ROOT / "evals/evals.json").read_text())["evals"]
        self.assertTrue(any("--continue --takeover" in c["prompt"] and
                            "owner" in c["prompt"] for c in cases))

    def test_takeover_keeps_dependency_downloads_separate_from_offline_trials(self):
        for name in ("SKILL.md", "README.md", "references/checkpoint-handoff.md",
                     "references/implementation-loop.md"):
            with self.subTest(name=name):
                rules = " ".join((ROOT / name).read_text().split())
                self.assertIn("dependency downloads", rules)
        handoff = " ".join((ROOT / "references/checkpoint-handoff.md").read_text().split())
        for phrase in ("without asking again", "offline trial", "package sources",
                       "locked versions", "network restriction", "sealed predecessor"):
            self.assertIn(phrase, handoff)
        self.assertNotIn("install the verified build offline", handoff)

    def test_checkpoint_separates_stop_steps_from_continuing_limits(self):
        handoff = (ROOT / "references/checkpoint-handoff.md").read_text()
        section = "## Scope of handoff restrictions"
        self.assertIn(section, handoff)
        rules = " ".join(handoff.split(section, 1)[1].split("## ", 1)[0].split())
        for instruction in ("source, affected action and end condition",
                            "during checkpoint only", "earlier handoffs",
                            "original user instructions", "fresh isolated trial",
                            "uncertain effects", "no new authority"):
            with self.subTest(instruction=instruction):
                self.assertIn(instruction, rules)
        link = "checkpoint-handoff.md#scope-of-handoff-restrictions"
        self.assertIn(link, (ROOT / "SKILL.md").read_text())
        self.assertIn(link, (ROOT / "README.md").read_text())
        self.assertGreaterEqual(handoff.count("](#scope-of-handoff-restrictions)"), 2)

    def test_resume_routes_both_paths_to_release_and_independent_work(self):
        for name in ("SKILL.md", "README.md", "references/checkpoint-handoff.md",
                     "references/implementation-loop.md"):
            with self.subTest(name=name):
                self.assertIn("ready-queue.md#release-paused-work", (ROOT / name).read_text())
        instructions = (ROOT / "references/ready-queue.md").read_text()
        release = " ".join(instructions.split("## Release paused work", 1)[1].split("## ", 1)[0].split())
        for step in ("trigger=resume", "replan", "hold: null", "even if the ready target is full",
                     "independently testable local work", "uncertain effects"):
            self.assertIn(step, release)

    def test_restart_checks_keep_human_and_isolated_histories_separate(self):
        handoff = (ROOT / "references/checkpoint-handoff.md").read_text()
        restart = handoff.split("### Restart and human commits", 1)[1].split("### ", 1)[0]
        for condition in ("--expected-origin-ref", "--expected-origin-head",
                          "descendant on that branch", "recorded isolated bases",
                          "A reboot cannot release", "entire family belongs"):
            self.assertIn(condition, " ".join(restart.split()))

    def test_read_only_takeover_preserves_effect_boundaries(self):
        handoff = " ".join(
            (ROOT / "references/checkpoint-handoff.md").read_text().split()
        )
        for boundary in (
            "Release communication and session modes",
            "source's nonmutating coordination release",
            "receiver's canonical ownership transfer",
            "when its actual instructions permit inspection and communication",
            "handoff alone is not a new release",
            "heartbeat is inactive",
            "A real prohibition on release communication also remains binding",
            "A restricted receiver must not perform canonical transfer",
            "Never change another session's mode",
        ):
            self.assertIn(boundary, handoff)
        cases = json.loads((ROOT / "evals/evals.json").read_text())["evals"]
        outcomes = {case["expected_output"] for case in cases}
        self.assertTrue({
            "coordinate-without-source-mutations",
            "hold-required-source-effects",
            "respect-communication-restriction",
            "respect-receiver-mode",
        }.issubset(outcomes))

    def test_local_markdown_links_resolve(self):
        # Only read declared inputs. Link text cannot select another file to read.
        documents = {
            ROOT.parent / name: (ROOT.parent / name).read_text()
            for name in _verifier._sibling("implement_catalog").SOURCE_FILES
            if name.startswith("implement/") and name.endswith(".md")
        }
        for path, text in documents.items():
            for target in re.findall(r"\[[^\]]+\]\(([^)]+)\)", text):
                if "://" in target:
                    continue
                # The repository suite checks both directions of the Commit link.
                if (path.name == "worktree-cleanup.md"
                        and target == "../../commit/references/implement-local.md"):
                    continue
                filename, _, anchor = target.partition("#")
                destination = Path(normpath(path.parent / filename)) if filename else path
                with self.subTest(document=path.name, target=target):
                    self.assertIn(destination, documents.keys())
                    if anchor:
                        headings = re.findall(r"^#{1,6} +(.+)$", documents[destination], re.M)
                        self.assertIn(
                            anchor, {h.strip().lower().replace(" ", "-") for h in headings}
                        )


if __name__ == "__main__":
    unittest.main()
