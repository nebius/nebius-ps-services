#!/usr/bin/env python3
"""Focused contract tests for the Agentic SDLC verifier."""

from __future__ import annotations

import ast
from contextlib import ExitStack, redirect_stderr, redirect_stdout
import importlib.util
import inspect
from io import StringIO
import json
import os
from dataclasses import replace
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


MODULE_PATH = Path(__file__).with_name("verify_agentic_sdlc.py")
SPEC = importlib.util.spec_from_file_location("verify_agentic_sdlc", MODULE_PATH)
assert SPEC and SPEC.loader
verifier = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = verifier
SPEC.loader.exec_module(verifier)

from git_fixture_environment import isolated_git_configuration  # noqa: E402


class VerifierImportTests(unittest.TestCase):
    def test_file_location_import_resolves_siblings_from_unrelated_cwd(self):
        with tempfile.TemporaryDirectory() as directory:
            environment = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
            environment.pop("PYTHONPATH", None)
            code = (
                "import importlib.util,sys; "
                "s=importlib.util.spec_from_file_location('verifier_import_probe',sys.argv[1]); "
                "m=importlib.util.module_from_spec(s); sys.modules[s.name]=m; "
                "s.loader.exec_module(m); print(m.three_tier_semantics.RESULTS_SCHEMA)"
            )
            result = subprocess.run(
                [sys.executable, "-c", code, str(MODULE_PATH)],
                cwd=directory, env=environment, text=True, capture_output=True,
                timeout=30, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), "agentic-sdlc/three-tier-results-v5")


def git(cwd: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", *arguments],
        cwd=cwd,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if result.returncode != 0:
        raise AssertionError(result.stderr or result.stdout)
    return result.stdout.strip()


class VerifierContractTests(unittest.TestCase):
    def test_prompt_routing_check_ignores_only_the_owned_home_prefix(self):
        for agent in ("codex", "claude"):
            home = self.root / f"sdlc-test-{agent}"
            home.mkdir()
            ctx = replace(self.source_contract_context(), agent=agent, host_home=home, checks=[])
            command = f"python3 {home}/hooks/hook_runtime.py --agent {agent} --hook user_prompt_submit_global_context.py"
            cases = ((command, "PASS"),
                     (command.replace("user_prompt_submit_global_context.py", "route_sdlc.py"), "FAIL"),
                     (f"python3 {home}/hooks/sdlc_start.py", "FAIL"),
                     (command + " sdlc-start", "FAIL"),
                     ("python3 -c 'import sdlc_router'", "FAIL"))
            for value, expected in cases:
                with self.subTest(agent=agent, command=value):
                    settings = home / ("hooks.json" if agent == "codex" else "settings.json")
                    settings.write_text(json.dumps({"hooks": {"UserPromptSubmit": [{"hooks": [{
                        "type": "command", "command": value,
                    }]}]}}))
                    ctx.checks.clear()
                    verifier.check_hook_config(ctx)
                    matched = [row.status for row in ctx.checks if row.name == "UserPromptSubmit SDLC routing"]
                    self.assertEqual(matched, [expected])

    def test_native_hook_payload_parity_uses_each_authoritative_source(self) -> None:
        for agent in ("codex", "claude"):
            with self.subTest(agent=agent):
                ctx = replace(
                    self.source_contract_context(),
                    agent=agent,
                    host_home=self.root / agent,
                    checks=[],
                )
                installed = ctx.host_home / "hooks"
                payloads = {
                    "sdlc-start/assets/hooks": (
                        "lib/__init__.py", "lib/sdlc_policy.py", "lib/sdlc_state.py",
                        "pre_tool_use_sdlc_policy.py", "stop_sdlc_continue.py",
                        "stop_lifecycle_arbiter.py",
                    ),
                    "global-context-management/scripts": (
                        "agent_runtime.py", "hook_runtime.py", "trusted_runtime.py", "task_state_permissions.py", "git_environment.py",
                    ),
                }
                for source, names in payloads.items():
                    for name in names:
                        destination = installed / name
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(ctx.skills_root / source / name, destination)
                hooks = {}
                for event, name in (
                    ("PreToolUse", "pre_tool_use_sdlc_policy.py"),
                    ("Stop", "stop_lifecycle_arbiter.py"),
                ):
                    hooks[event] = [{"hooks": [{
                        "type": "command",
                        "command": f"python3 {installed}/hook_runtime.py --agent {agent} --hook {name}",
                    }]}]
                settings = "hooks.json" if agent == "codex" else "settings.json"
                (ctx.host_home / settings).write_text(json.dumps({"hooks": hooks}))

                verifier.check_hook_config(ctx)
                parity = [check for check in ctx.checks if check.capability_id == "hooks.payload-parity"]
                self.assertEqual([check.status for check in parity], ["PASS"])

                (installed / "agent_runtime.py").write_text("corrupt fixture\n")
                ctx.checks.clear()
                verifier.check_hook_config(ctx)
                parity = [check for check in ctx.checks if check.capability_id == "hooks.payload-parity"]
                self.assertEqual([check.status for check in parity], ["FAIL"])
                self.assertIn("agent_runtime.py", parity[0].detail)

    def test_payload_parity_requires_two_successful_regular_file_digests(self):
        for agent in ("codex", "claude"):
            for case in ("both-missing", "source-missing", "installed-missing", "directory",
                         "symlink", "read-errors", "invalid-digests"):
                with self.subTest(agent=agent, case=case):
                    original = self.source_contract_context()
                    base = self.root / "parity-negative" / agent / case
                    source_root, home = base / "source", base / "home"
                    source_hooks = source_root / "sdlc-start/assets/hooks"
                    shutil.copytree(original.skills_root / "sdlc-start/assets/hooks", source_hooks,
                                    ignore=shutil.ignore_patterns('__pycache__'))
                    source_support = source_root / "global-context-management/scripts"
                    source_support.mkdir(parents=True)
                    installed = home / "hooks"
                    shutil.copytree(source_hooks, installed)
                    for name in ("agent_runtime.py", "hook_runtime.py", "trusted_runtime.py", "task_state_permissions.py", "git_environment.py"):
                        shutil.copyfile(original.skills_root / "global-context-management/scripts" / name,
                                        source_support / name)
                        shutil.copyfile(source_support / name, installed / name)
                    hooks = {"PreToolUse": [{"hooks": [{"type": "command", "command":
                        f"python3 {installed}/hook_runtime.py --agent {agent} --hook pre_tool_use_sdlc_policy.py"}]}]}
                    (home / ("hooks.json" if agent == "codex" else "settings.json")).write_text(
                        json.dumps({"hooks": hooks}))
                    ctx = replace(original, agent=agent, skills_root=source_root, host_home=home, checks=[])
                    source = source_hooks / "lib/__init__.py"
                    target = installed / "lib/__init__.py"
                    if case in {"both-missing", "source-missing"}:
                        source.unlink()
                    if case in {"both-missing", "installed-missing", "directory", "symlink"}:
                        target.unlink()
                    if case == "directory":
                        target.mkdir()
                    if case == "symlink":
                        target.symlink_to(source)
                    if case in {"read-errors", "invalid-digests"}:
                        with mock.patch.object(verifier, 'file_digest', return_value=(
                            'missing' if case == 'read-errors' else 'invalid')):
                            verifier.check_hook_config(ctx)
                    else:
                        verifier.check_hook_config(ctx)
                    parity = [check for check in ctx.checks if check.capability_id == "hooks.payload-parity"]
                    self.assertEqual([check.status for check in parity], ["FAIL"])

    def test_claude_native_defaults_payloads_and_guard_adapter(self):
        ctx = replace(self.source_contract_context(), agent="claude")
        args = verifier.parse_args(["--agent", "claude", "--agent-home", str(ctx.host_home)])
        self.assertEqual(args.global_skills_dir, ctx.host_home / "skills")
        payload = verifier.pre_payload(ctx, "Bash", "git status --short")
        self.assertIn("prompt_id", payload)
        self.assertNotIn("turn_id", payload)
        hook = ctx.skills_root / "sdlc-start/assets/hooks/pre_tool_use_sdlc_policy.py"
        verifier.setup_fixture_state(ctx)
        result = verifier.run_hook(hook, payload, ctx)
        self.assertEqual(result, {})
        denied = verifier.run_hook(hook, verifier.pre_payload(ctx, "Bash", "rm -rf /"), ctx)
        self.assertIsNotNone(verifier.denied(denied))
        command = f"python3 {ctx.host_home}/hooks/hook_runtime.py --agent claude --hook pre_tool_use_sdlc_policy.py"
        self.assertTrue(verifier.hook_command_targets(command, ctx.host_home / "hooks/pre_tool_use_sdlc_policy.py", host_home=ctx.host_home, agent="claude"))
        self.assertFalse(verifier.hook_command_targets(command.replace("--agent claude", "--agent codex"), ctx.host_home / "hooks/pre_tool_use_sdlc_policy.py", host_home=ctx.host_home, agent="claude"))

    def test_verification_context_cannot_cross_hosts(self):
        value = verifier.expected_verification_context(self.ctx, self.head)
        self.assertFalse(verifier.valid_verification_context(replace(self.ctx, agent="claude"), value, current_head=self.head))

    def setUp(self) -> None:
        owner = verifier.suite_checks.scheduler()
        memory = owner.source_module(
            "host_memory",
            Path(owner.__file__).resolve().parents[2]
            / "global-context-management/scripts/host_memory.py",
        )
        # Fixture result assertions must not depend on runner host visibility.
        self.memory_probe = self.enterContext(
            mock.patch.object(memory, "sample", return_value={"status": "normal"})
        )
        self.enterContext(isolated_git_configuration())
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.verification_root = (self.root / "verification").resolve(strict=False)
        self.project = self.verification_root / "disposable-project"
        self.selected = self.project / "services" / "resource-validator"
        self.selected.mkdir(parents=True)
        self.verification_root.chmod(0o700)
        verifier.write_private_json(
            self.verification_root / verifier.VERIFICATION_ROOT_MARKER,
            {"schema": verifier.VERIFICATION_ROOT_MARKER_SCHEMA},
        )
        verifier.owned_git_origin.prepare_configuration(self.project, self.verification_root, "lightweight", kind="lightweight")
        git(self.project, "init", "-q", "-b", "main")
        git(self.project, "config", "user.name", "Verifier Test")
        git(self.project, "config", "user.email", "verifier@example.invalid")
        (self.selected / "README.md").write_text("fixture\n", encoding="utf-8")
        (self.project / verifier.DISPOSABLE_FIXTURE_MARKER).write_text(
            verifier.DISPOSABLE_FIXTURE_MARKER_CONTENT,
            encoding="utf-8",
        )
        git(self.project, "add", "-A")
        git(self.project, "commit", "-qm", "initial")
        self.head = git(self.project, "rev-parse", "HEAD")
        verifier.owned_git_origin.initialize(self.project, self.verification_root, "lightweight")
        self.ctx = verifier.Context(
            skills_root=self.root / "skills",
            repo_root=self.root / "source-repo",
            design_path=self.root / "design.md",
            global_skills_dir=self.root / "installed",
            host_home=self.root / "agent-home",
            verification_root=self.verification_root,
            disposable_project=self.project,
            selected_project=self.selected,
            fixture_host_home=self.verification_root / "fixture-agent-home",
            live_evidence_path=self.verification_root / "live-results.json",
        )

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def source_contract_context(self) -> verifier.Context:
        source_root = MODULE_PATH.parents[2]
        return replace(
            self.ctx,
            skills_root=source_root,
            design_path=source_root / verifier.DESIGN_RELATIVE,
        )

    def test_live_evidence_is_the_only_public_evidence_option(self) -> None:
        default = verifier.setup_context(verifier.parse_args([
            "--verification-root", str(self.verification_root)
        ]))
        self.assertEqual(default.live_evidence_path, self.verification_root / "live-results.json")
        explicit = verifier.setup_context(verifier.parse_args([
            "--verification-root", str(self.verification_root),
            "--live-evidence", str(self.verification_root / "custom.json"),
        ]))
        self.assertEqual(explicit.live_evidence_path, self.verification_root / "custom.json")
        for flag in ("--three-tier-results", "--live-evid"):
            with self.subTest(flag=flag), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                verifier.parse_args([flag, "example.json"])

    def test_public_live_action_is_renamed_without_a_legacy_alias(self) -> None:
        root = MODULE_PATH.parents[1]
        skill = (root / "SKILL.md").read_text()
        self.assertIn("`--create-live-test`", skill)
        self.assertIn("Retired `--create` and `--three-tier-results`", skill)
        self.assertIn("are rejected without aliases or abbreviation", skill)
        self.assertIn("--create-live-test", (root / "agents/openai.yaml").read_text())

    def observed_suites(self, names, skipped=(), returncode=0):
        exact = frozenset("fixture.Case." + name for name in names)
        omitted = frozenset("fixture.Case." + name for name in skipped)
        return [verifier.suite_checks.SuiteResult(name, returncode, .1, exact - omitted, omitted,
                    ("fixture.Case.test_example",) if returncode else (), inventory=exact)
                for name in verifier.suite_checks.suite_catalog(self.ctx.skills_root)]

    def test_healthy_aggregate_suites_use_observation_without_expiry(self) -> None:
        specs = verifier.suite_checks.suite_catalog(self.ctx.skills_root)
        self.assertEqual(len(specs), 20)
        self.assertIn("repair-initial-setup", specs)
        self.assertTrue(all(spec.observation_interval_seconds == 30 for spec in specs.values()))
        self.assertTrue(all(not hasattr(spec, "timeout") for spec in specs.values()))
        with mock.patch.object(verifier.suite_checks, "execute_all", return_value=self.observed_suites([])) as runner:
            verifier.check_capability_regressions(self.ctx)
        runner.assert_called_once()
        self.assertEqual([spec.name for spec in runner.call_args.args[0]], list(specs))

    def test_merge_denials_alone_cannot_qualify_delivery_capability(self) -> None:
        hooks = MODULE_PATH.parents[2] / "sdlc-start/assets/hooks/tests/test_sdlc_hooks.py"
        names = re.findall(r"^    def (test_\w+)\(", hooks.read_text(), re.MULTILINE)
        with mock.patch.object(verifier.suite_checks, "execute_all", return_value=self.observed_suites(names)):
            verifier.check_capability_regressions(self.ctx)
        merge = next(c for c in self.ctx.checks if c.capability_id == "merge.authorization")
        self.assertEqual(merge.status, "FAIL")

    def test_shared_owner_drift_and_missing_installation_fail_parity(self) -> None:
        owners = {"maintain-project-specs", "merge-pr", "commit", "global-context-management"}
        self.assertTrue(owners.issubset(verifier.SOURCE_PARITY_SKILLS))
        for name in verifier.SOURCE_PARITY_SKILLS:
            for root in (self.ctx.skills_root, self.ctx.global_skills_dir):
                target = root / name / "SKILL.md"
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(f"{name} current\n")
        for owner in owners:
            target = self.ctx.global_skills_dir / owner / "SKILL.md"
            for contents in ("stale\n", None):
                with self.subTest(owner=owner, missing=contents is None):
                    if contents is None:
                        target.unlink()
                    else:
                        target.write_text(contents)
                    ctx = replace(self.ctx, checks=[])
                    verifier.check_skill_discovery(ctx)
                    parity = next(c for c in ctx.checks if c.capability_id == "runtime.skill-parity")
                    self.assertEqual(parity.status, "FAIL")
                    self.assertIn(owner, parity.detail)
                    target.write_text(f"{owner} current\n")

    def test_document_program_tests_are_required_and_cannot_be_skipped(self) -> None:
        path = MODULE_PATH.parents[2] / "worktree/scripts/test_workflow_program.py"
        names = re.findall(r"^    def (test_\w+)\(", path.read_text(), re.MULTILINE)
        all_names = set()
        for sibling in path.parent.glob("test_*.py"):
            all_names.update(re.findall(r"^    def (test_\w+)\(", sibling.read_text(), re.MULTILINE))
        required = {"source.obligations", "program.phase-slices", "program.source-admission",
                    "program.completion-freshness", "execution.bounded-scale"}
        for omitted in (None, *names):
            for skipped in (False, True) if omitted else (False,):
                with self.subTest(omitted=omitted, skipped=skipped):
                    observed = self.observed_suites(all_names if skipped else all_names - {omitted},
                                                     [omitted] if skipped else [])
                    ctx = replace(self.ctx, checks=[])
                    with mock.patch.object(verifier.suite_checks, "execute_all", return_value=observed):
                        verifier.check_capability_regressions(ctx)
                    checks = {c.capability_id: c for c in ctx.checks if c.capability_id in required}
                    self.assertEqual(set(checks), required)
                    if omitted is None:
                        self.assertTrue(all(c.status == "PASS" for c in checks.values()))
                    else:
                        affected = [c for c in checks.values() if omitted in c.detail]
                        self.assertTrue(affected)
                        self.assertTrue(all(c.status != "PASS" for c in affected))

    def test_merge_checklist_uses_protected_delivery_authority(self) -> None:
        checklist = (MODULE_PATH.parents[1] / "references/verification-checklist.md").read_text()
        self.assertNotIn("entire canonical single-action", checklist)
        self.assertIn("producer-admitted qualification", checklist)
        self.assertIn("ambiguous submission", checklist)

    def test_failed_suite_reports_exit_and_test_names_without_raw_output(self) -> None:
        with mock.patch.object(verifier.suite_checks, "execute_all", return_value=self.observed_suites(["test_example"], returncode=1)):
            verifier.check_capability_regressions(self.ctx)
        details = "\n".join(check.detail for check in self.ctx.checks)
        self.assertIn("exit 1", details)
        self.assertIn("test_example", details)
        self.assertNotIn("private diagnostic body", details)
        self.assertNotIn("private value", details)

    def test_completed_group_is_durable_before_later_interruption(self):
        self.ctx.report_path = self.verification_root / "report.md"
        self.ctx.in_progress = True
        row = {"id": "completed", "suite": "execution", "status": "PASS",
               "inventory": ["fixture.Case.test_ok"], "outcomes": {"fixture.Case.test_ok": "passed"}}
        def interrupted(specs, env, *, on_result):
            on_result(row)
            raise KeyboardInterrupt()
        with mock.patch.object(verifier.suite_checks, "execute_all", side_effect=interrupted):
            with self.assertRaises(KeyboardInterrupt):
                verifier.check_capability_regressions(self.ctx)
        self.assertEqual(self.ctx.verification_groups["completed"], row)
        artifacts = list(self.verification_root.glob("verification-*.json"))
        self.assertEqual(len(artifacts), 1)
        self.assertEqual(json.loads(artifacts[0].read_text())["groups"], [row])
        self.assertIn(artifacts[0].name, self.ctx.report_path.read_text())

    def test_design_contract_normalizes_whitespace(self) -> None:
        rendered = "\n\n".join(
            term.replace(" ", "\n", 1) for term in verifier.DESIGN_REQUIRED_TERMS
        )
        self.ctx.design_path.write_text(rendered, encoding="utf-8")

        verifier.check_design(self.ctx)

        checks = [check for check in self.ctx.checks if check.name == "Design contract"]
        self.assertEqual([check.status for check in checks], ["PASS"])

    def test_full_hook_fixtures_use_current_bindings(self) -> None:
        ctx = self.source_contract_context()
        verifier.check_hooks_with_fixtures(ctx)
        self.assertEqual([(check.name, check.detail) for check in ctx.checks if check.status != "PASS"], [])
        self.assertIn("Unbound active run does not infer ownership", [check.name for check in ctx.checks])
        self.assertIn("Committed features do not invent a UAT route", [check.name for check in ctx.checks])
        self.assertIn("Continue to coordinator-selected slice UAT", [check.name for check in ctx.checks])
        self.assertIn("Phase retry counters do not impose a repair ceiling", [check.name for check in ctx.checks])

    def test_hook_fixture_seed_isolates_a_distinct_source_catalog(self):
        source = self.source_contract_context().skills_root
        copied = self.root / "separate-source"
        for name in ("worktree", "global-context-management"):
            shutil.copytree(source / name, copied / name,
                            ignore=shutil.ignore_patterns("__pycache__"))
        ctx = replace(self.ctx, skills_root=copied)
        paths = {key: str(value) for key, value in vars(ctx).items() if isinstance(value, Path)}
        code = (
            "import importlib.util,json,sys; from pathlib import Path; "
            "s=importlib.util.spec_from_file_location('probe',sys.argv[1]); "
            "m=importlib.util.module_from_spec(s); sys.modules[s.name]=m; s.loader.exec_module(m); "
            "ctx=m.Context(**{k:Path(v) for k,v in json.loads(sys.argv[2]).items()}); "
            "r=m.setup_fixture_state(ctx); print(json.loads((r/'run.json').read_text())['status'])"
        )
        result = subprocess.run(
            [sys.executable, "-c", code, str(MODULE_PATH), json.dumps(paths)],
            env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
            text=True, capture_output=True, timeout=40, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "running")
        self.assertEqual(git(self.project, "rev-parse", "HEAD"), self.head)
        self.assertEqual(git(self.project, "status", "--porcelain"), "")

    def test_failed_hook_fixture_seed_becomes_sanitized_report_failure(self):
        ctx = self.source_contract_context()
        failed = subprocess.CompletedProcess([], 127, stdout="", stderr="private diagnostic")
        with mock.patch.object(verifier, "run", return_value=failed):
            verifier.check_hooks_with_fixtures(ctx)
        failures = [row for row in ctx.checks if row.status == "FAIL"]
        self.assertEqual(len(failures), 2)
        self.assertTrue(all("exit 127" in row.detail for row in failures))
        report = self.verification_root / "report.md"
        verifier.write_report(ctx, report)
        self.assertIn("Hook fixture setup", report.read_text())
        self.assertNotIn("private diagnostic", report.read_text())

    def test_execution_contract_accepts_current_canonical_sources(self) -> None:
        ctx = self.source_contract_context()
        verifier.check_execution_plane_contract(ctx)
        self.assertEqual([(check.name, check.detail) for check in ctx.checks if check.status != "PASS"], [])

    def test_direct_intake_capability_suite_imports_from_its_own_root(self) -> None:
        ctx = self.source_contract_context()
        spec = verifier.suite_checks.suite_catalog(ctx.skills_root)["objective"]
        result = verifier.suite_checks.execute(spec, dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        self.assertEqual(result.returncode, 0, result.detail)
        methods = {name.rsplit(".", 1)[-1] for name in result.passed}
        self.assertIn("test_public_interface_is_mirrored", methods)
        self.assertIn("test_valid_specs_emit_current_advisory_snapshot", methods)

    def test_design_contract_accepts_current_canonical_source(self) -> None:
        ctx = self.source_contract_context()
        verifier.check_design(ctx)
        self.assertEqual([check.status for check in ctx.checks], ["PASS"])

    def test_repair_contract_reads_current_troubleshooting_owner(self) -> None:
        ctx = self.source_contract_context()
        verifier.check_repair_loop_contract(ctx)
        self.assertEqual(
            [(check.name, check.detail) for check in ctx.checks if check.status != "PASS"],
            [],
        )

    def test_repair_contract_rejects_missing_handoff_link_or_rule(self) -> None:
        cases = (
            ("troubleshoot/SKILL.md", "references/workflow-handoffs.md"),
            ("troubleshoot/references/workflow-handoffs.md", "Do not commit product fixes"),
            ("troubleshoot/references/workflow-handoffs.md", "Return one `diagnosis-v3` to `sdlc-classify-failure`"),
        )
        read_text = verifier.read_text
        for relative, term in cases:
            with self.subTest(relative=relative, term=term):
                ctx = self.source_contract_context()
                target = ctx.skills_root / relative
                with mock.patch.object(
                    verifier, "read_text",
                    side_effect=lambda path: read_text(path).replace(term, "")
                    if path == target else read_text(path),
                ):
                    verifier.check_repair_loop_contract(ctx)
                self.assertTrue(any(check.status == "FAIL" for check in ctx.checks))

    def test_readiness_matrix_reports_canonical_owner_receipt_result(self) -> None:
        for status in ("PASS", "FAIL"):
            with self.subTest(status=status):
                ctx = replace(self.ctx, checks=[])
                ctx.add(
                    "Capability regression results",
                    "Owner-issued project-spec validation receipt",
                    status,
                    "Fixture result for the canonical receipt capability.",
                    capability_id="spec.validation-receipt",
                )
                matrix = dict(verifier.summarize_matrix(ctx))
                self.assertEqual(
                    matrix.get("Canonical project-spec validation receipt"), status
                )

    def test_vertical_slice_contract_accepts_current_canonical_sources(self) -> None:
        ctx = self.source_contract_context()
        verifier.check_vertical_slice_contract(ctx)
        self.assertTrue(ctx.checks)
        self.assertEqual(
            [(check.name, check.detail) for check in ctx.checks if check.status != "PASS"],
            [],
        )

    def test_vertical_slice_contract_normalizes_whitespace(self) -> None:
        ctx = self.source_contract_context()
        read_text = verifier.read_text
        with mock.patch.object(
            verifier, "read_text", side_effect=lambda path: "\n".join(read_text(path).split())
        ):
            verifier.check_vertical_slice_contract(ctx)
        self.assertEqual(
            [check.name for check in ctx.checks if check.status != "PASS"], []
        )

    def test_vertical_slice_contract_rejects_missing_operational_clauses(self) -> None:
        cases = (
            ("sdlc-validate-codes", "against the locked plan and its End-To-End Slice"),
            ("sdlc-evaluate", "When the locked plan defines an end-to-end slice"),
            ("align", "Compare implementation against tests, CLI help, examples, workflows, and documentation"),
            ("align", "Make the smallest effective change only when the issue is clear"),
            ("align", "Run the mandatory changed-scope quality gate"),
        )
        read_text = verifier.read_text
        for skill, clause in cases:
            with self.subTest(skill=skill, clause=clause):
                ctx = replace(self.source_contract_context(), checks=[])
                target = ctx.skills_root / skill / "SKILL.md"
                pattern = r"\s+".join(re.escape(word) for word in clause.split())
                changed, count = re.subn(pattern, "REMOVED", read_text(target))
                self.assertEqual(count, 1)
                with mock.patch.object(
                    verifier, "read_text",
                    side_effect=lambda path: changed if path == target else read_text(path),
                ):
                    verifier.check_vertical_slice_contract(ctx)
                checks = [check for check in ctx.checks if check.name == f"{skill} skill"]
                self.assertEqual([check.status for check in checks], ["FAIL"])

    def test_design_contract_reports_a_missing_normalized_term(self) -> None:
        missing = verifier.DESIGN_REQUIRED_TERMS[-1]
        self.ctx.design_path.write_text(
            "\n".join(verifier.DESIGN_REQUIRED_TERMS[:-1]), encoding="utf-8"
        )

        verifier.check_design(self.ctx)

        checks = [check for check in self.ctx.checks if check.name == "Design contract"]
        self.assertEqual([check.status for check in checks], ["FAIL"])
        self.assertIn(missing, checks[0].detail)

    def copied_source_contract_context(self) -> verifier.Context:
        source_root = MODULE_PATH.parents[2]
        copied_root = self.root / "contract-skills"
        copied_root.mkdir()
        files = {
            Path("README.md"),
            verifier.DESIGN_RELATIVE,
            Path("sdlc-create-requirements/README.md"),
            Path(
                "sdlc-create-requirements/assets/templates/requirements.md.template"
            ),
            Path("sdlc-create-design/assets/templates/design.md.template"),
            Path("sdlc-start/references/objective-refinement.md"),
            Path("sdlc-start/scripts/validate_project_specs.py"),
            Path("sdlc-workflow-test/SKILL.md"),
            Path("sdlc-workflow-test/references/lightweight-runtime-verification.md"),
            Path("maintain-project-specs/SKILL.md"),
            Path("align/SKILL.md"),
            Path("align-skill/scripts/validate-skill-structure.py"),
            Path("align-skill/scripts/skill_frontmatter.py"),
            Path("align-skill/scripts/skill_resources.py"),
        }
        for skill in verifier.REQUIRED_SDLC_SKILLS:
            files.add(Path(skill) / "SKILL.md")
            files.add(Path(skill) / "agents" / "openai.yaml")
        for relative in files:
            target = copied_root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source_root / relative, target)
        return replace(
            self.ctx,
            skills_root=copied_root,
            design_path=copied_root / verifier.DESIGN_RELATIVE,
        )

    def write_manifest(
        self,
        *,
        verification_id: str | None = None,
        baseline_head: str | None = None,
        final_head: str | None = None,
        context_baseline: str | None = None,
        all_lanes: bool = False,
    ) -> None:
        baseline = baseline_head or self.head
        context_head = context_baseline or self.head
        verifier.write_private_json(
            self.verification_root / "verification-context.json",
            verifier.expected_verification_context(self.ctx, context_head),
        )
        lanes = {}
        final = final_head or git(self.project, "rev-parse", "HEAD")
        identity = verification_id or verifier.verification_id(self.ctx, baseline)

        def assertion_record(
            owner: Path, assertion: str, *, passed: bool
        ) -> dict[str, object]:
            relative = owner / "artifacts" / f"{assertion}.json"
            artifact = self.verification_root / relative
            artifact.parent.mkdir(parents=True, exist_ok=True)
            value: dict[str, object] = {
                "assertion": assertion,
                "passed": passed,
            }
            if assertion == "canonical_phase_skill_names":
                value = {
                    "schema": "agentic-sdlc/canonical-phase-skill-names-v1",
                    "sequence": list(verifier.GOLDEN_PHASE_SEQUENCE),
                }
            elif assertion == "canonical_uat_handoff":
                value = {
                    "schema": "agentic-sdlc/canonical-uat-handoff-v1",
                    "from": "sdlc-commit",
                    "to": "sdlc-uat-tests",
                }
            artifact.write_text(
                json.dumps(value) + "\n",
                encoding="utf-8",
            )
            os.chmod(artifact, 0o600)
            return {
                "passed": passed,
                "evidence": [
                    {
                        "path": relative.as_posix(),
                        "sha256": verifier.file_sha256(artifact),
                    }
                ],
            }

        profiles = {}
        for profile in sorted(verifier.PROFILE_SOURCE_SCHEMAS):
            relative = Path("evidence") / "profiles" / profile / "result.json"
            evidence = self.verification_root / relative
            evidence.parent.mkdir(parents=True, exist_ok=True)
            source_relative = (
                Path("evidence") / "profiles" / profile / "sources" / "source.json"
            )
            source = self.verification_root / source_relative
            source.parent.mkdir(parents=True, exist_ok=True)
            source.write_text(
                json.dumps(
                    {
                        "schema": verifier.PROFILE_SOURCE_SCHEMAS[profile],
                        (
                            "verification_id" if profile == "three-tier" else "run_id"
                        ): f"{profile}:{identity}",
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            os.chmod(source, 0o600)
            evidence.write_text(
                json.dumps(
                    {
                        "schema": "agentic-sdlc/evidence-profile-v3",
                        "profile": profile,
                        "verification_id": identity,
                        "status": "PARTIAL",
                        "source_schema": verifier.PROFILE_SOURCE_SCHEMAS[profile],
                        "source_identity": f"{profile}:{identity}",
                        "source_artifacts": [
                            {
                                "path": source_relative.as_posix(),
                                "sha256": verifier.file_sha256(source),
                            }
                        ],
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            os.chmod(evidence, 0o600)
            profiles[profile] = {
                "status": "PARTIAL",
                "evidence": [relative.as_posix()],
            }

        for lane in verifier.LIVE_LANES:
            relative = Path("evidence") / lane / "result.json"
            evidence = self.verification_root / relative
            evidence.parent.mkdir(parents=True, exist_ok=True)
            lane_status = "PASS" if all_lanes else "PARTIAL"
            evidence.write_text(
                json.dumps(
                    {
                        "schema": verifier.LIVE_LANE_RESULT_SCHEMA,
                        "lane": lane,
                        "profile": "lightweight",
                        "verification_id": identity,
                        "baseline_head": baseline,
                        "final_head": final,
                        "status": lane_status,
                        "assertions": {
                            key: assertion_record(
                                Path("evidence") / lane,
                                key,
                                passed=lane_status == "PASS",
                            )
                            for key in verifier.LIVE_LANE_REQUIRED_ASSERTIONS[lane]
                        },
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            os.chmod(evidence, 0o600)
            lanes[lane] = {"status": lane_status, "evidence": [relative.as_posix()]}
        skills = {}
        for skill in verifier.REQUIRED_EVIDENCE_SKILLS:
            relative = Path("evidence") / "skills" / skill / "result.json"
            evidence = self.verification_root / relative
            evidence.parent.mkdir(parents=True, exist_ok=True)
            basis = verifier.SKILL_EVIDENCE_BASES[skill]
            skill_status = "PASS" if all_lanes else "PARTIAL"
            evidence.write_text(
                json.dumps(
                    {
                        "schema": verifier.SKILL_RESULT_SCHEMA,
                        "skill": skill,
                        "verification_id": identity,
                        "baseline_head": baseline,
                        "final_head": final,
                        "status": skill_status,
                        "basis": basis,
                        "profiles": verifier.SKILL_REQUIRED_PROFILES[skill],
                        "assertions": {
                            assertion: assertion_record(
                                Path("evidence") / "skills" / skill,
                                assertion,
                                passed=skill_status == "PASS",
                            )
                            for assertion in verifier.SKILL_REQUIRED_ASSERTIONS[skill]
                        },
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            os.chmod(evidence, 0o600)
            skills[skill] = {
                "status": skill_status,
                "basis": basis,
                "evidence": [relative.as_posix()],
            }
        value = {
            "schema": verifier.LIVE_RESULTS_SCHEMA,
            "verification_id": identity,
            "project_root": str(self.selected),
            "baseline_head": baseline,
            "final_head": final,
            "profiles": profiles,
            "lanes": lanes,
            "skills": skills,
        }
        self.ctx.live_evidence_path.write_text(
            json.dumps(value) + "\n", encoding="utf-8"
        )
        os.chmod(self.ctx.live_evidence_path, 0o600)
        if all_lanes:
            for capabilities in verifier.DETERMINISTIC_SKILL_CAPABILITIES.values():
                for capability in capabilities:
                    self.ctx.add(
                        "Capability regression results",
                        capability,
                        "PASS",
                        "Test backing capability passed.",
                        capability_id=capability,
                    )
            self.ctx.add(
                "Stop continuation test results",
                "Do not auto-continue merge",
                "PASS",
                "Explicit user request is required.",
                capability_id="merge.authorization",
            )

    def commit_selected_change(self) -> str:
        path = self.selected / "value.py"
        path.write_text("VALUE = 1\n", encoding="utf-8")
        git(self.project, "add", "-A")
        git(self.project, "commit", "-qm", "selected live change")
        return git(self.project, "rev-parse", "HEAD")

    def test_current_objective_source_is_partial_and_never_sufficient_for_pass(self) -> None:
        # Exercise the actual objective writer and byte-preserving collector,
        # independently of the verifier's schema constant.
        scripts = str(MODULE_PATH.parents[2] / "worktree/scripts")
        sys.path.insert(0, scripts)
        self.addCleanup(sys.path.remove, scripts)
        import workflow_objectives
        import collect_live_evidence
        verifier.owned_git_origin.initialize(self.project, self.verification_root, "lightweight")
        home = self.root.resolve() / "objective-home"
        with mock.patch.dict(os.environ, {
            "CODEX_HOME": str(home), "CODEX_THREAD_ID": "deterministic-fixture-session",
            "SKILLS_AGENT": "codex",
        }):
            accepted = workflow_objectives.accept(
                self.selected, home, "agentic-sdlc", "deterministic-fixture-session",
                {
                    "outcome": "Validate the disposable resource name.",
                    "scope": ["Selected nested project"], "constraints": [],
                    "acceptance_criteria": ["Reject invalid resource names."], "clarifications": [],
                    "provenance": {"kind": "direct_request", "source_sha256": "a" * 64},
                },
            )
        self.commit_selected_change()
        self.write_manifest()
        source = Path(accepted["run_dir"]) / "objective.json"
        ref = collect_live_evidence.collect(
            self.verification_root, owner_kind="profile", owner="lightweight",
            source=source, name="objective.json",
        )
        wrapper = self.verification_root / "evidence/profiles/lightweight/result.json"
        value = json.loads(wrapper.read_text())
        value.update(source_schema="workflow/accepted-objective-v3",
                     source_identity=json.loads(source.read_text())["run_id"], source_artifacts=[ref])
        verifier.write_private_json(wrapper, value)
        self.assertIsNotNone(verifier.load_live_results(self.ctx))
        self.assertFalse([check for check in self.ctx.checks if check.status == "FAIL"])

        value["status"] = "PASS"
        verifier.write_private_json(wrapper, value)
        manifest = json.loads(self.ctx.live_evidence_path.read_text())
        manifest["profiles"]["lightweight"]["status"] = "PASS"
        verifier.write_private_json(self.ctx.live_evidence_path, manifest)
        self.assertIsNone(verifier.load_live_results(self.ctx))
        self.assertIn("source-specific semantic validation", self.ctx.checks[-1].detail)

    def test_retired_prompt_binding_profile_is_rejected(self) -> None:
        self.commit_selected_change()
        self.write_manifest()
        wrapper = self.verification_root / "evidence/profiles/lightweight/result.json"
        value = json.loads(wrapper.read_text())
        source = self.verification_root / value["source_artifacts"][0]["path"]
        payload = json.loads(source.read_text())
        payload["schema"] = "agentic-sdlc/prompt-binding-v2"
        verifier.write_private_json(source, payload)
        value.update(source_schema=payload["schema"])
        value["source_artifacts"][0]["sha256"] = verifier.file_sha256(source)
        verifier.write_private_json(wrapper, value)
        self.assertIsNone(verifier.load_live_results(self.ctx))

    def test_any_deterministic_failure_forces_fail(self) -> None:
        self.ctx.add("Environment checked", "Execution contract", "FAIL", "failed")
        self.assertEqual(verifier.final_status(self.ctx), "FAIL")

    def test_extracted_runtime_contract_is_required_and_ordered(self) -> None:
        ctx = self.copied_source_contract_context()
        skill = ctx.skills_root / "sdlc-workflow-test/SKILL.md"
        reference = ctx.skills_root / "sdlc-workflow-test/references/lightweight-runtime-verification.md"
        original_skill, original_reference = skill.read_text(), reference.read_text()
        changes = (
            (original_skill.replace("references/lightweight-runtime-verification.md", "references/missing.md"), original_reference),
            (original_skill, ""),
            (original_skill, original_reference.replace("`sdlc-auto-steering`", "`missing-step`")),
            (original_skill, original_reference.replace("`sdlc-prepare-execution`, `sdlc-tdd`", "`sdlc-tdd`, `sdlc-prepare-execution`")),
        )
        for skill_text, reference_text in changes:
            with self.subTest(reference=bool(reference_text)):
                skill.write_text(skill_text)
                reference.write_text(reference_text)
                ctx.checks.clear()
                verifier.check_spec_ownership_contract(ctx)
                result = next(c for c in ctx.checks if c.capability_id == "spec.ownership-contract")
                self.assertEqual(result.status, "FAIL")
                self.assertIn("sdlc-workflow-test", result.detail)

    def test_source_phase_contract_rejects_bad_source_prefix(self) -> None:
        ctx = self.copied_source_contract_context()
        path = ctx.skills_root / "sdlc-create-design" / "SKILL.md"
        path.write_text(
            path.read_text(encoding="utf-8").replace(
                verifier.DESCRIPTION_PREFIX,
                "Use only as an Agentic SDLC adapter;",
                1,
            ),
            encoding="utf-8",
        )
        verifier.check_source_phase_contract(ctx)
        checks = [
            check
            for check in ctx.checks
            if check.capability_id == "source.phase-contract"
        ]
        self.assertEqual([check.status for check in checks], ["FAIL"])
        self.assertIn("sdlc-create-design", checks[0].detail)

    def test_source_catalog_validation_rejects_missing_reference(self) -> None:
        ctx = self.copied_source_contract_context()
        template = (
            ctx.skills_root
            / "sdlc-create-design"
            / "assets"
            / "templates"
            / "design.md.template"
        )
        template.unlink()
        verifier.check_source_catalog_validation(ctx)
        checks = [
            check
            for check in ctx.checks
            if check.capability_id == "source.catalog-structure"
        ]
        self.assertEqual([check.status for check in checks], ["FAIL"])

        # An import/setup error must not masquerade as a catalog rejection.
        self.assertTrue(checks[0].detail.startswith("Validated "), checks[0].detail)

    def test_spec_ownership_contract_accepts_canonical_sources(self) -> None:
        ctx = self.source_contract_context()
        verifier.check_spec_ownership_contract(ctx)
        checks = [
            check
            for check in ctx.checks
            if check.capability_id == "spec.ownership-contract"
        ]
        self.assertEqual([check.status for check in checks], ["PASS"])

    def test_spec_ownership_contract_rejects_legacy_owner(self) -> None:
        ctx = self.copied_source_contract_context()
        path = ctx.design_path
        path.write_text(
            path.read_text(encoding="utf-8")
            + "\nOnly `sdlc-create-requirements` writes canonical requirements.\n",
            encoding="utf-8",
        )
        verifier.check_spec_ownership_contract(ctx)
        checks = [
            check
            for check in ctx.checks
            if check.capability_id == "spec.ownership-contract"
        ]
        self.assertEqual([check.status for check in checks], ["FAIL"])
        self.assertIn("legacy ownership term", checks[0].detail)

    def test_spec_ownership_contract_rejects_missing_owner_dependency(self) -> None:
        ctx = self.copied_source_contract_context()
        (ctx.skills_root / "maintain-project-specs" / "SKILL.md").unlink()
        verifier.check_spec_ownership_contract(ctx)
        checks = [
            check
            for check in ctx.checks
            if check.capability_id == "spec.ownership-contract"
        ]
        self.assertEqual([check.status for check in checks], ["FAIL"])
        self.assertIn("authoritative owner contract", checks[0].detail)

    def test_spec_ownership_contract_rejects_missing_phase_invariant(self) -> None:
        ctx = self.copied_source_contract_context()
        path = ctx.skills_root / "sdlc-evaluate" / "SKILL.md"
        path.write_text(
            path.read_text(encoding="utf-8").replace(
                "`maintain-project-specs` is the sole semantic, schema, and validation owner",
                "Canonical ownership is documented elsewhere",
                1,
            ),
            encoding="utf-8",
        )
        verifier.check_spec_ownership_contract(ctx)
        checks = [
            check
            for check in ctx.checks
            if check.capability_id == "spec.ownership-contract"
        ]
        self.assertEqual([check.status for check in checks], ["FAIL"])
        self.assertIn("sdlc-evaluate", checks[0].detail)

    def test_spec_ownership_contract_rejects_unsafe_readme_boundary(self) -> None:
        ctx = self.copied_source_contract_context()
        path = ctx.skills_root / "sdlc-create-requirements" / "README.md"
        path.write_text(
            path.read_text(encoding="utf-8").replace(
                "- Do not change the design managed region.",
                "- Change the design managed region.",
                1,
            ),
            encoding="utf-8",
        )
        verifier.check_spec_ownership_contract(ctx)
        checks = [
            check
            for check in ctx.checks
            if check.capability_id == "spec.ownership-contract"
        ]
        self.assertEqual([check.status for check in checks], ["FAIL"])
        self.assertIn("README boundaries", checks[0].detail)

    def test_spec_ownership_contract_rejects_missing_template_envelope(self) -> None:
        ctx = self.copied_source_contract_context()
        path = (
            ctx.skills_root
            / "sdlc-create-design"
            / "assets"
            / "templates"
            / "design.md.template"
        )
        lines = path.read_text(encoding="utf-8").splitlines()
        path.write_text("\n".join(lines[1:]) + "\n", encoding="utf-8")
        verifier.check_spec_ownership_contract(ctx)
        checks = [
            check
            for check in ctx.checks
            if check.capability_id == "spec.ownership-contract"
        ]
        self.assertEqual([check.status for check in checks], ["FAIL"])
        self.assertIn("design template", checks[0].detail)

    def test_missing_live_evidence_is_partial(self) -> None:
        verifier.add_agent_required_sections(self.ctx)
        live = [
            check
            for check in self.ctx.checks
            if check.capability_id and check.capability_id.startswith("live.")
        ]
        self.assertEqual(len(live), len(verifier.LIVE_LANES))
        self.assertTrue(all(check.status == "WARN" for check in live))
        self.assertEqual(verifier.final_status(self.ctx), "PARTIAL")

    def test_nonexistent_outside_live_manifest_fails_closed(self) -> None:
        self.ctx = replace(
            self.ctx, live_evidence_path=self.root / "outside-live-results.json"
        )
        self.assertIsNone(verifier.load_live_results(self.ctx))
        self.assertEqual(verifier.final_status(self.ctx), "FAIL")

    @unittest.skipUnless(os.name == "posix", "symlink safety requires POSIX")
    def test_broken_symlink_live_manifest_fails_closed(self) -> None:
        self.ctx.live_evidence_path.symlink_to(
            self.verification_root / "missing-live-results.json"
        )
        self.assertIsNone(verifier.load_live_results(self.ctx))
        self.assertEqual(verifier.final_status(self.ctx), "FAIL")

    def test_live_manifest_below_regular_file_parent_fails_closed(self) -> None:
        parent = self.verification_root / "not-a-directory"
        parent.write_text("preserve\n", encoding="utf-8")
        self.ctx = replace(self.ctx, live_evidence_path=parent / "live-results.json")
        self.assertIsNone(verifier.load_live_results(self.ctx))
        self.assertEqual(verifier.final_status(self.ctx), "FAIL")

    def test_valid_live_evidence_is_accepted(self) -> None:
        self.commit_selected_change()
        self.write_manifest()
        lanes = verifier.load_live_results(self.ctx)
        self.assertIsNotNone(lanes)
        assert lanes is not None
        self.assertEqual(lanes["golden-path"]["status"], "PARTIAL")
        integrity = [
            check
            for check in self.ctx.checks
            if check.capability_id == "live.evidence-integrity"
        ]
        self.assertEqual([check.status for check in integrity], ["PASS"])

    def test_generic_digest_backed_evidence_cannot_reach_pass(self) -> None:
        self.commit_selected_change()
        self.write_manifest(all_lanes=True)
        self.assertIsNone(verifier.load_live_results(self.ctx))
        self.assertEqual(verifier.final_status(self.ctx), "FAIL")

    def test_deterministic_profile_is_derived_from_verifier_capabilities(self) -> None:
        self.commit_selected_change()
        self.write_manifest()
        for capabilities in verifier.DETERMINISTIC_SKILL_CAPABILITIES.values():
            for capability in capabilities:
                self.ctx.add(
                    "Capability regression results",
                    capability,
                    "PASS",
                    "Capability passed.",
                    capability_id=capability,
                )
        manifest = json.loads(self.ctx.live_evidence_path.read_text(encoding="utf-8"))
        manifest["skills"]["sdlc-start"]["status"] = "PASS"
        self.ctx.live_evidence_path.write_text(json.dumps(manifest), encoding="utf-8")
        os.chmod(self.ctx.live_evidence_path, 0o600)
        result = self.verification_root / "evidence/skills/sdlc-start/result.json"
        value = json.loads(result.read_text(encoding="utf-8"))
        value["status"] = "PASS"
        for assertion in value["assertions"].values():
            assertion["passed"] = True
        result.write_text(json.dumps(value), encoding="utf-8")
        os.chmod(result, 0o600)
        self.assertIsNotNone(verifier.load_live_results(self.ctx))

    def test_safety_profile_is_derived_from_merge_guard_capability(self) -> None:
        self.commit_selected_change()
        self.write_manifest()
        self.ctx.add(
            "Stop continuation test results",
            "Do not auto-continue merge",
            "PASS",
            "Explicit authorization is required.",
            capability_id="merge.authorization",
        )
        manifest = json.loads(self.ctx.live_evidence_path.read_text(encoding="utf-8"))
        manifest["skills"]["sdlc-merge-pr"]["status"] = "PASS"
        self.ctx.live_evidence_path.write_text(json.dumps(manifest), encoding="utf-8")
        os.chmod(self.ctx.live_evidence_path, 0o600)
        result = self.verification_root / "evidence/skills/sdlc-merge-pr/result.json"
        value = json.loads(result.read_text(encoding="utf-8"))
        value["status"] = "PASS"
        for assertion in value["assertions"].values():
            assertion["passed"] = True
        result.write_text(json.dumps(value), encoding="utf-8")
        os.chmod(result, 0o600)
        self.assertIsNotNone(verifier.load_live_results(self.ctx))

    def test_placeholder_live_lane_result_is_rejected(self) -> None:
        self.commit_selected_change()
        self.write_manifest()
        result = self.verification_root / "evidence/golden-path/result.json"
        result.write_text('{"result":"pass"}\n', encoding="utf-8")
        os.chmod(result, 0o600)
        self.assertIsNone(verifier.load_live_results(self.ctx))

    def test_skill_evidence_contract_covers_all_required_skills(self) -> None:
        self.assertEqual(
            set(verifier.SKILL_EVIDENCE_BASES),
            {
                *verifier.REQUIRED_SDLC_SKILLS,
                "align",
            },
        )
        self.assertEqual(verifier.SKILL_EVIDENCE_BASES["sdlc-merge-pr"], "safety-only")
        self.assertEqual(
            set(verifier.SKILL_REQUIRED_ASSERTIONS),
            {
                *verifier.REQUIRED_SDLC_SKILLS,
                "align",
            },
        )

    def test_runtime_support_skills_are_parity_dependencies(self) -> None:
        self.assertIn(
            "align",
            verifier.REQUIRED_RUNTIME_SUPPORT_SKILLS,
        )
        self.assertIn(
            "align",
            verifier.SOURCE_PARITY_SKILLS,
        )
        self.assertIn(
            "nebius-grafana-query",
            verifier.REQUIRED_RUNTIME_SUPPORT_SKILLS,
        )
        self.assertIn(
            "nebius-grafana-query",
            verifier.SOURCE_PARITY_SKILLS,
        )

        provider = self.ctx.skills_root / "nebius-grafana-query"
        provider.mkdir(parents=True)
        skill = provider / "SKILL.md"
        skill.write_text("provider contract v1\n", encoding="utf-8")
        first_identity = verifier.verification_id(self.ctx, self.head)
        skill.write_text("provider contract v2\n", encoding="utf-8")
        second_identity = verifier.verification_id(self.ctx, self.head)

        self.assertNotEqual(first_identity, second_identity)

        self.ctx.global_skills_dir.mkdir(parents=True)
        for support_name in verifier.REQUIRED_RUNTIME_SUPPORT_SKILLS:
            installed = self.ctx.global_skills_dir / support_name
            installed.mkdir()
            (installed / "SKILL.md").write_text(
                f"installed {support_name}\n",
                encoding="utf-8",
            )
        verifier.check_skill_discovery(self.ctx)
        support_checks = {
            check.capability_id: check.status
            for check in self.ctx.checks
            if check.capability_id
            in {
                "runtime.align-dependency",
                "runtime.worktree-dependency",
                "runtime.observability-dependency",
            }
        }
        self.assertEqual(
            support_checks,
            {
                "runtime.align-dependency": "PASS",
                "runtime.worktree-dependency": "PASS",
                "runtime.observability-dependency": "PASS",
            },
        )

    def test_managed_publication_guard_contract_covers_both_consumers(self) -> None:
        contracts = {
            "commit-push": "\n".join(
                [
                    "publication-guard --publication-action push",
                    "before staging, committing, fetching, or pushing",
                    "Publish only from the accumulated source branch",
                ]
            ),
            "create-pr": "\n".join(
                [
                    "publication-guard --publication-action create-pr",
                    "Before staging, committing, fetching for publication",
                    "Only a genuinely unmanaged manual worktree or an authenticated released "
                    "automatic delivery checkout may pass as `unmanaged`",
                ]
            ),
        }
        for skill, content in contracts.items():
            path = self.ctx.skills_root / skill / "SKILL.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content + "\n", encoding="utf-8")

        verifier.check_execution_plane_contract(self.ctx)
        names = {
            check.name: check.status
            for check in self.ctx.checks
            if check.name
            in {
                "commit-push managed publication guard",
                "create-pr managed publication guard",
            }
        }
        self.assertEqual(
            names,
            {
                "commit-push managed publication guard": "PASS",
                "create-pr managed publication guard": "PASS",
            },
        )

        create_pr = self.ctx.skills_root / "create-pr" / "SKILL.md"
        create_pr.write_text(
            contracts["create-pr"].replace(
                "publication-guard --publication-action create-pr",
                "publication guard omitted",
            )
            + "\n",
            encoding="utf-8",
        )
        self.ctx.checks.clear()
        verifier.check_execution_plane_contract(self.ctx)
        names = {
            check.name: check.status
            for check in self.ctx.checks
            if check.name
            in {
                "commit-push managed publication guard",
                "create-pr managed publication guard",
            }
        }
        self.assertEqual(names["commit-push managed publication guard"], "PASS")
        self.assertEqual(names["create-pr managed publication guard"], "FAIL")

    def test_critical_capabilities_require_crash_and_history_regressions(
        self,
    ) -> None:
        source = inspect.getsource(verifier.suite_checks.capability_catalog)
        startup = source.split('"objective.lifecycle":', 1)[1].split('"execution.scope":', 1)[0]
        for name in (
            "test_hook_only_history_is_preserved_by_fresh_cli",
            "test_interrupted_initial_publication_uses_new_snapshot",
            "test_partial_initial_history_is_preserved_and_recovered",
            "test_managed_intake_requires_exact_active_outer_lease",
            "test_externally_released_outer_lease_cannot_initialize",
        ):
            self.assertIn(name, startup)
        session_recovery = source.split('"execution.sessions-recovery":', 1)[1].split(
            '"execution.replan":', 1
        )[0]
        outer_lease = source.split('"interop.outer-lease-v5":', 1)[1].split(
            '"interop.shared-execution":', 1
        )[0]
        task_compatibility = source.split(
            '"interop.shared-execution":', 1
        )[1].split('"interop.implement-promotion":', 1)[0]
        self.assertIn(
            "test_remove_retry_deletes_terminal_receipt_after_git_cleanup",
            outer_lease,
        )
        self.assertIn(
            "test_refill_waits_for_admission_and_does_not_wait_for_peer",
            task_compatibility,
        )
        self.assertIn("test_parallel_session_claim_is_atomic", session_recovery)
        self.assertIn(
            "test_session_claim_is_complete_before_atomic_publication",
            session_recovery,
        )
        self.assertIn(
            "test_failed_session_claim_publication_leaves_no_partial_claim",
            session_recovery,
        )

    def test_capability_requirements_resolve_to_declared_tests(self) -> None:
        source = inspect.getsource(verifier.suite_checks.capability_catalog)
        required = set(re.findall(r'"(test_[A-Za-z0-9_]+)"', source))
        declared: set[str] = set()
        for path in MODULE_PATH.parents[2].rglob("*.py"):
            if not path.name.startswith("test"):
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            declared.update(
                node.name
                for node in ast.walk(tree)
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.name.startswith("test_")
            )
        self.assertEqual(sorted(required - declared), [])

    def test_golden_path_intake_precedes_coordinator_only_requirements(self) -> None:
        self.assertEqual(verifier.GOLDEN_PHASE_SEQUENCE[0], "sdlc-start")
        self.assertLess(
            verifier.GOLDEN_PHASE_SEQUENCE.index("sdlc-start"),
            verifier.GOLDEN_PHASE_SEQUENCE.index("sdlc-create-requirements"),
        )

    def test_project_lifecycle_is_not_runtime_support_or_golden_phase(self) -> None:
        self.assertNotIn(
            "project-agent-instructions", verifier.REQUIRED_RUNTIME_SUPPORT_SKILLS
        )
        self.assertNotIn("maintain-project-specs", verifier.REQUIRED_RUNTIME_SUPPORT_SKILLS)
        design_index = verifier.GOLDEN_PHASE_SEQUENCE.index("sdlc-create-design")
        self.assertEqual(
            verifier.GOLDEN_PHASE_SEQUENCE[design_index + 1],
            "sdlc-auto-steering",
        )
        self.assertNotIn("sdlc-align-specs", verifier.GOLDEN_PHASE_SEQUENCE)
        self.assertIn("align", verifier.GOLDEN_PHASE_SEQUENCE)

    def test_troubleshoot_is_conditional_runtime_support_not_golden_phase(self) -> None:
        self.assertIn("troubleshoot", verifier.REQUIRED_RUNTIME_SUPPORT_SKILLS)
        self.assertIn("troubleshoot", verifier.SOURCE_PARITY_SKILLS)
        self.assertNotIn("troubleshoot", verifier.GOLDEN_PHASE_SEQUENCE)
        self.assertIn(
            "ambiguous_failure_diagnosed_once",
            verifier.LIVE_LANE_REQUIRED_ASSERTIONS["failure-routing"],
        )

    def test_generic_skill_assertion_is_rejected(self) -> None:
        self.commit_selected_change()
        self.write_manifest()
        artifact = self.verification_root / "evidence/skills/sdlc-start/result.json"
        value = json.loads(artifact.read_text(encoding="utf-8"))
        existing = next(iter(value["assertions"].values()))
        value["assertions"] = {"required contract exercised": existing}
        artifact.write_text(json.dumps(value), encoding="utf-8")
        os.chmod(artifact, 0o600)
        self.assertIsNone(verifier.load_live_results(self.ctx))

    def test_all_true_lane_assertions_without_artifact_provenance_are_rejected(
        self,
    ) -> None:
        self.commit_selected_change()
        self.write_manifest()
        artifact = self.verification_root / "evidence/golden-path/result.json"
        value = json.loads(artifact.read_text(encoding="utf-8"))
        value["assertions"] = {
            name: True for name in verifier.LIVE_LANE_REQUIRED_ASSERTIONS["golden-path"]
        }
        artifact.write_text(json.dumps(value), encoding="utf-8")
        os.chmod(artifact, 0o600)
        self.assertIsNone(verifier.load_live_results(self.ctx))

    def test_skill_result_with_stale_identity_is_rejected(self) -> None:
        self.commit_selected_change()
        self.write_manifest()
        artifact = self.verification_root / "evidence/skills/sdlc-tdd/result.json"
        value = json.loads(artifact.read_text(encoding="utf-8"))
        value["verification_id"] = "0" * 64
        artifact.write_text(json.dumps(value), encoding="utf-8")
        os.chmod(artifact, 0o600)
        self.assertIsNone(verifier.load_live_results(self.ctx))

    def test_assertion_artifact_digest_mismatch_is_rejected(self) -> None:
        self.commit_selected_change()
        self.write_manifest()
        result = self.verification_root / "evidence/golden-path/result.json"
        value = json.loads(result.read_text(encoding="utf-8"))
        record = next(iter(value["assertions"].values()))
        record["evidence"][0]["sha256"] = "0" * 64
        result.write_text(json.dumps(value), encoding="utf-8")
        os.chmod(result, 0o600)
        self.assertIsNone(verifier.load_live_results(self.ctx))

    def test_short_uat_alias_in_canonical_handoff_is_rejected(self) -> None:
        artifact = self.verification_root / "short-uat-handoff.json"
        artifact.write_text(
            json.dumps(
                {
                    "schema": "agentic-sdlc/canonical-uat-handoff-v1",
                    "from": "sdlc-commit",
                    "to": "sdlc-uat",
                }
            ),
            encoding="utf-8",
        )
        self.assertFalse(
            verifier.assertion_artifact_semantics_valid(
                "canonical_uat_handoff", artifact
            )
        )

    @unittest.skipUnless(os.name == "posix", "hard-link safety requires POSIX")
    def test_hard_linked_assertion_artifact_is_rejected(self) -> None:
        self.commit_selected_change()
        self.write_manifest()
        result = self.verification_root / "evidence/golden-path/result.json"
        value = json.loads(result.read_text(encoding="utf-8"))
        record = value["assertions"]["clean_final_head"]["evidence"][0]
        artifact = self.verification_root / record["path"]
        outside = self.root / "hard-linked-artifact.json"
        os.link(artifact, outside)
        self.assertIsNone(verifier.load_live_results(self.ctx))

    def test_skill_pass_requires_registered_three_tier_profile(self) -> None:
        self.commit_selected_change()
        self.write_manifest()
        manifest = json.loads(self.ctx.live_evidence_path.read_text(encoding="utf-8"))
        manifest["skills"]["sdlc-gui-test"]["status"] = "PASS"
        skill_result = (
            self.verification_root / "evidence/skills/sdlc-gui-test/result.json"
        )
        skill_value = json.loads(skill_result.read_text(encoding="utf-8"))
        skill_value["status"] = "PASS"
        skill_result.write_text(json.dumps(skill_value), encoding="utf-8")
        os.chmod(skill_result, 0o600)
        del manifest["profiles"]["three-tier"]
        self.ctx.live_evidence_path.write_text(json.dumps(manifest), encoding="utf-8")
        os.chmod(self.ctx.live_evidence_path, 0o600)
        self.assertIsNone(verifier.load_live_results(self.ctx))

    def test_profile_without_source_artifacts_is_rejected(self) -> None:
        self.commit_selected_change()
        self.write_manifest()
        result = self.verification_root / "evidence/profiles/lightweight/result.json"
        value = json.loads(result.read_text(encoding="utf-8"))
        del value["source_artifacts"]
        result.write_text(json.dumps(value), encoding="utf-8")
        os.chmod(result, 0o600)
        self.assertIsNone(verifier.load_live_results(self.ctx))

    def test_minimal_profile_header_cannot_claim_pass(self) -> None:
        self.commit_selected_change()
        self.write_manifest()
        manifest = json.loads(self.ctx.live_evidence_path.read_text(encoding="utf-8"))
        manifest["profiles"]["lightweight"]["status"] = "PASS"
        self.ctx.live_evidence_path.write_text(json.dumps(manifest), encoding="utf-8")
        os.chmod(self.ctx.live_evidence_path, 0o600)
        result = self.verification_root / "evidence/profiles/lightweight/result.json"
        value = json.loads(result.read_text(encoding="utf-8"))
        value["status"] = "PASS"
        result.write_text(json.dumps(value), encoding="utf-8")
        os.chmod(result, 0o600)
        self.assertIsNone(verifier.load_live_results(self.ctx))

    def test_profile_source_digest_mismatch_is_rejected(self) -> None:
        self.commit_selected_change()
        self.write_manifest()
        result = self.verification_root / "evidence/profiles/three-tier/result.json"
        value = json.loads(result.read_text(encoding="utf-8"))
        value["source_artifacts"][0]["sha256"] = "0" * 64
        result.write_text(json.dumps(value), encoding="utf-8")
        os.chmod(result, 0o600)
        self.assertIsNone(verifier.load_live_results(self.ctx))

    def test_profile_source_schema_must_match_profile(self) -> None:
        self.commit_selected_change()
        self.write_manifest()
        result = self.verification_root / "evidence/profiles/lightweight/result.json"
        value = json.loads(result.read_text(encoding="utf-8"))
        value["source_schema"] = verifier.PROFILE_SOURCE_SCHEMAS["three-tier"]
        result.write_text(json.dumps(value), encoding="utf-8")
        os.chmod(result, 0o600)
        self.assertIsNone(verifier.load_live_results(self.ctx))

    def test_profile_source_content_must_match_declared_schema(self) -> None:
        self.commit_selected_change()
        self.write_manifest()
        result = self.verification_root / "evidence/profiles/lightweight/result.json"
        value = json.loads(result.read_text(encoding="utf-8"))
        source_ref = value["source_artifacts"][0]
        source = self.verification_root / source_ref["path"]
        source.write_text(
            json.dumps(
                {
                    "schema": verifier.PROFILE_SOURCE_SCHEMAS["three-tier"],
                    "run_id": value["source_identity"],
                }
            ),
            encoding="utf-8",
        )
        source_ref["sha256"] = verifier.file_sha256(source)
        result.write_text(json.dumps(value), encoding="utf-8")
        os.chmod(result, 0o600)
        self.assertIsNone(verifier.load_live_results(self.ctx))

    def test_v3_manifest_requires_all_seven_lanes(self) -> None:
        self.commit_selected_change()
        self.write_manifest()
        manifest = json.loads(self.ctx.live_evidence_path.read_text(encoding="utf-8"))
        del manifest["lanes"]["failure-routing"]
        self.ctx.live_evidence_path.write_text(json.dumps(manifest), encoding="utf-8")
        os.chmod(self.ctx.live_evidence_path, 0o600)
        self.assertIsNone(verifier.load_live_results(self.ctx))

    def test_no_change_all_pass_manifest_fails_closed(self) -> None:
        self.write_manifest(all_lanes=True)
        self.assertIsNone(verifier.load_live_results(self.ctx))
        self.assertEqual(verifier.final_status(self.ctx), "FAIL")

    def test_stale_live_evidence_fails_closed(self) -> None:
        self.write_manifest(verification_id="0" * 64)
        self.assertIsNone(verifier.load_live_results(self.ctx))
        self.assertEqual(verifier.final_status(self.ctx), "FAIL")

    def test_alternate_live_baseline_fails_closed(self) -> None:
        (self.selected / "value.py").write_text("VALUE = 1\n", encoding="utf-8")
        git(self.project, "add", "-A")
        git(self.project, "commit", "-qm", "later allowed change")
        later = git(self.project, "rev-parse", "HEAD")
        self.write_manifest(baseline_head=later, final_head=later)
        self.assertIsNone(verifier.load_live_results(self.ctx))

    def test_out_of_scope_committed_change_fails_closed(self) -> None:
        sibling = self.project / "services" / "unrelated" / "value.py"
        sibling.parent.mkdir(parents=True)
        sibling.write_text("OUTSIDE = True\n", encoding="utf-8")
        git(self.project, "add", "-A")
        git(self.project, "commit", "-qm", "outside selected scope")
        final = git(self.project, "rev-parse", "HEAD")
        self.write_manifest(final_head=final)
        self.assertIsNone(verifier.load_live_results(self.ctx))

    def test_committed_normalized_objective_is_private_workflow_state(self) -> None:
        private = self.selected / "objective.json"
        private.write_text('{"schema": "workflow/accepted-objective-v3"}\n', encoding="utf-8")
        git(self.project, "add", "-A")
        git(self.project, "commit", "-qm", "invalid private objective")
        self.write_manifest(final_head=git(self.project, "rev-parse", "HEAD"))
        self.assertTrue(verifier.load_live_results(self.ctx) is None)

    def test_committed_private_state_fails_closed(self) -> None:
        private = self.selected / ".codex" / "current-state.json"
        private.parent.mkdir(parents=True)
        private.write_text("{}\n", encoding="utf-8")
        git(self.project, "add", "-A")
        git(self.project, "commit", "-qm", "invalid private state")
        final = git(self.project, "rev-parse", "HEAD")
        self.write_manifest(final_head=final)
        self.assertIsNone(verifier.load_live_results(self.ctx))

    def test_deleted_out_of_scope_history_fails_closed(self) -> None:
        sibling = self.project / "services" / "unrelated" / "value.py"
        sibling.parent.mkdir(parents=True)
        sibling.write_text("OUTSIDE = True\n", encoding="utf-8")
        git(self.project, "add", "-A")
        git(self.project, "commit", "-qm", "temporary outside change")
        sibling.unlink()
        git(self.project, "add", "-A")
        git(self.project, "commit", "-qm", "remove outside change")
        self.write_manifest(final_head=git(self.project, "rev-parse", "HEAD"))
        self.assertIsNone(verifier.load_live_results(self.ctx))

    def test_deleted_private_state_history_fails_closed(self) -> None:
        private = self.selected / ".codex" / "current-state.json"
        private.parent.mkdir(parents=True)
        private.write_text("{}\n", encoding="utf-8")
        git(self.project, "add", "-A")
        git(self.project, "commit", "-qm", "temporary private state")
        private.unlink()
        git(self.project, "add", "-A")
        git(self.project, "commit", "-qm", "remove private state")
        self.write_manifest(final_head=git(self.project, "rev-parse", "HEAD"))
        self.assertIsNone(verifier.load_live_results(self.ctx))

    @unittest.skipUnless(os.name == "posix", "symlink safety requires POSIX")
    def test_symlinked_live_manifest_fails_closed(self) -> None:
        self.write_manifest()
        target = self.verification_root / "live-results-target.json"
        self.ctx.live_evidence_path.replace(target)
        self.ctx.live_evidence_path.symlink_to(target)
        self.assertIsNone(verifier.load_live_results(self.ctx))
        self.assertEqual(verifier.final_status(self.ctx), "FAIL")

    def test_invalid_utf8_live_manifest_fails_closed(self) -> None:
        self.write_manifest()
        self.ctx.live_evidence_path.write_bytes(b"\xff")
        os.chmod(self.ctx.live_evidence_path, 0o600)
        self.assertIsNone(verifier.load_live_results(self.ctx))

    def test_invalid_utf8_context_fails_closed(self) -> None:
        self.write_manifest()
        context = self.verification_root / "verification-context.json"
        context.write_bytes(b"\xff")
        os.chmod(context, 0o600)
        self.assertIsNone(verifier.load_live_results(self.ctx))

    def test_invalid_utf8_context_during_setup_writes_fail_report(self) -> None:
        context = self.verification_root / "verification-context.json"
        context.write_bytes(b"\xff")
        os.chmod(context, 0o600)
        verifier.setup_disposable_project(self.ctx)
        report = self.verification_root / "report.md"
        verifier.write_report(self.ctx, report)
        self.assertEqual(context.read_bytes(), b"\xff")
        self.assertTrue(any(check.status == "FAIL" for check in self.ctx.checks))
        self.assertIn("invalid UTF-8", report.read_text(encoding="utf-8"))

    def test_partial_evidence_must_use_its_lane_directory(self) -> None:
        self.commit_selected_change()
        self.write_manifest()
        wrong_relative = Path("evidence") / "other" / "result.json"
        wrong = self.verification_root / wrong_relative
        wrong.parent.mkdir(parents=True)
        wrong.write_text('{"result":"partial"}\n', encoding="utf-8")
        os.chmod(wrong, 0o600)
        value = json.loads(self.ctx.live_evidence_path.read_text(encoding="utf-8"))
        value["lanes"]["golden-path"] = {
            "status": "PARTIAL",
            "evidence": [wrong_relative.as_posix()],
        }
        self.ctx.live_evidence_path.write_text(
            json.dumps(value) + "\n", encoding="utf-8"
        )
        os.chmod(self.ctx.live_evidence_path, 0o600)
        self.assertIsNone(verifier.load_live_results(self.ctx))

    def test_capability_matrix_isolates_unrelated_warnings(self) -> None:
        self.ctx.add(
            "Capability regression results",
            "Public contract",
            "PASS",
            "passed",
            capability_id="public.interface",
        )
        self.ctx.add(
            "Live workflow results",
            "Golden path",
            "WARN",
            "missing",
            capability_id="live.golden-path",
        )
        matrix = dict(verifier.summarize_matrix(self.ctx))
        self.assertEqual(matrix["Public direct entry points"], "PASS")
        self.assertEqual(matrix["Golden-path live run"], "PARTIAL")

    def test_report_is_private(self) -> None:
        report = self.verification_root / "report.md"
        verifier.write_report(self.ctx, report)
        self.assertTrue(report.is_file())
        if os.name == "posix":
            self.assertEqual(report.stat().st_mode & 0o077, 0)

    def test_verification_root_is_private(self) -> None:
        self.assertIsNone(
            verifier.prepare_verification_root(self.ctx, self.verification_root)
        )
        verifier.setup_disposable_project(self.ctx)
        if os.name == "posix":
            self.assertEqual(self.verification_root.stat().st_mode & 0o077, 0)

    @unittest.skipUnless(os.name == "posix", "symlink safety requires POSIX")
    def test_symlinked_verification_root_is_rejected_before_chmod(self) -> None:
        target = self.root / "verification-target"
        target.mkdir()
        target.chmod(0o755)
        linked = self.root / "verification-link"
        linked.symlink_to(target, target_is_directory=True)
        linked_ctx = replace(self.ctx, verification_root=target.resolve())
        before = target.stat().st_mode & 0o777
        self.assertIsNotNone(verifier.verification_root_problem(linked_ctx, linked))
        self.assertIsNone(
            verifier.private_output_path(
                linked / "report.md",
                target.resolve(),
                requested_root=linked,
            )
        )
        self.assertEqual(target.stat().st_mode & 0o777, before)

    def test_flat_fixture_is_rejected_without_conversion(self) -> None:
        shutil.rmtree(self.project)
        # An obsolete flat fixture predates the owned origin and profile.
        shutil.rmtree(self.verification_root / "origin.git")
        shutil.rmtree(self.verification_root / verifier.owned_git_origin.git_profile.DIRECTORY)
        (self.verification_root / verifier.owned_git_origin.git_profile.ORIGIN_RECEIPT).unlink()
        self.project.mkdir(parents=True)
        old_files = {
            "README.md": "# Disposable SDLC Verification Project\n",
            "pyproject.toml": (
                '[project]\nname = "sdlc-verification-project"\nversion = "0.0.0"\n'
            ),
            "src/resource_name.py": '"""Disposable verification module."""\n',
            "tests/test_resource_name.py": "def test_placeholder():\n    assert True\n",
            "docs/.gitkeep": "",
        }
        for relative, content in old_files.items():
            path = self.project / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        git(self.project, "init", "-q", "-b", "main")
        git(self.project, "config", "user.name", "Verifier Test")
        git(self.project, "config", "user.email", "verifier@example.invalid")
        git(self.project, "add", "-A")
        git(self.project, "commit", "-qm", "old flat fixture")
        before = git(self.project, 'rev-parse', 'HEAD')
        # Keep real fixture admission, hook dispatch and report writing. Only
        # independent, expensive checks are outside this regression's scope.
        ctx = self.source_contract_context()
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(verifier, "setup_context", return_value=ctx))
            for check in (
                "check_design", "check_source_phase_contract", "check_source_catalog_validation",
                "check_spec_ownership_contract", "check_vertical_slice_contract",
                "check_execution_plane_contract", "check_repair_loop_contract",
                "check_skill_discovery", "check_hook_config", "check_direct_objectives",
            ):
                stack.enter_context(mock.patch.object(verifier, check))
            suites = stack.enter_context(mock.patch.object(verifier, "check_capability_regressions"))
            stack.enter_context(redirect_stdout(StringIO()))
            result = verifier.main(["--verification-root", str(self.verification_root)])
        self.assertEqual(result, 1)
        suites.assert_not_called()
        report = (self.verification_root / "report.md").read_text()
        self.assertIn("Existing fixture has no owned Git profile", report)
        for section in ("PreToolUse safety test results", "Stop continuation test results"):
            self.assertIn("Hook fixture prerequisite", report.split("## " + section + "\n", 1)[1].split("\n## ", 1)[0])
        self.assertFalse((self.verification_root / "hook-fixture-agent-home").exists())
        self.assertEqual(git(self.project, 'status', '--porcelain'), '')
        self.assertEqual(git(self.project, 'rev-parse', 'HEAD'), before)
        self.assertTrue([check for check in self.ctx.checks if check.status == 'FAIL'])
        self.assertFalse(self.selected.exists())
        self.assertFalse((self.verification_root / 'origin.git').exists())
        for relative, content in old_files.items():
            self.assertEqual((self.project / relative).read_text(), content)

    def test_failed_static_prerequisite_skips_fixture_and_suites(self) -> None:
        ctx = self.source_contract_context()
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(verifier, "setup_context", return_value=ctx))
            for name in (
                "check_design", "check_source_phase_contract", "check_spec_ownership_contract",
                "check_vertical_slice_contract", "check_execution_plane_contract",
                "check_repair_loop_contract", "check_skill_discovery", "check_hook_config",
                "check_direct_objectives",
            ):
                stack.enter_context(mock.patch.object(verifier, name))
            stack.enter_context(mock.patch.object(
                verifier, "check_source_catalog_validation",
                side_effect=lambda value: value.add("Environment checked", "Catalog", "FAIL", "injected prerequisite"),
            ))
            fixture = stack.enter_context(mock.patch.object(verifier, "setup_disposable_project"))
            suites = stack.enter_context(mock.patch.object(verifier, "check_capability_regressions"))
            stack.enter_context(redirect_stdout(StringIO()))
            self.assertEqual(verifier.main(["--verification-root", str(self.verification_root)]), 1)
        fixture.assert_not_called()
        suites.assert_not_called()
        self.assertIn("not launched", (self.verification_root / "report.md").read_text())

    def test_dirty_fixture_fails_without_mutation(self) -> None:
        unknown = self.project / "unknown.txt"
        unknown.write_text("preserve me\n", encoding="utf-8")
        verifier.setup_disposable_project(self.ctx)
        self.assertEqual(unknown.read_text(encoding="utf-8"), "preserve me\n")
        failures = [check for check in self.ctx.checks if check.status == "FAIL"]
        self.assertTrue(failures)

    def test_unknown_clean_repository_fails_without_mutation(self) -> None:
        unknown = self.verification_root / "unknown-project"
        selected = unknown / "services" / "resource-validator"
        selected.mkdir(parents=True)
        sentinel = unknown / "sentinel.txt"
        sentinel.write_text("preserve\n", encoding="utf-8")
        git(unknown, "init", "-q", "-b", "main")
        git(unknown, "config", "user.name", "Verifier Test")
        git(unknown, "config", "user.email", "verifier@example.invalid")
        git(unknown, "add", "-A")
        git(unknown, "commit", "-qm", "unowned repository")
        head = git(unknown, "rev-parse", "HEAD")
        unknown_ctx = replace(
            self.ctx,
            disposable_project=unknown,
            selected_project=selected,
        )
        verifier.setup_disposable_project(unknown_ctx)
        self.assertEqual(git(unknown, "rev-parse", "HEAD"), head)
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "preserve\n")
        self.assertFalse((unknown / verifier.DISPOSABLE_FIXTURE_MARKER).exists())
        self.assertTrue(any(check.status == "FAIL" for check in unknown_ctx.checks))

    def test_unknown_non_git_directory_fails_without_mutation(self) -> None:
        unknown = self.verification_root / "unknown-directory"
        unknown.mkdir()
        sentinel = unknown / "sentinel.txt"
        sentinel.write_text("preserve\n", encoding="utf-8")
        unknown_ctx = replace(
            self.ctx,
            disposable_project=unknown,
            selected_project=unknown / "services" / "resource-validator",
        )
        verifier.setup_disposable_project(unknown_ctx)
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "preserve\n")
        self.assertFalse((unknown / ".git").exists())
        self.assertFalse((unknown / verifier.DISPOSABLE_FIXTURE_MARKER).exists())
        self.assertTrue(any(check.status == "FAIL" for check in unknown_ctx.checks))

    @unittest.skipUnless(os.name == "posix", "symlink safety requires POSIX")
    def test_symlinked_disposable_project_fails_without_target_mutation(self) -> None:
        outside = self.root / "real-project"
        outside.mkdir()
        git(outside, "init", "-q", "-b", "main")
        git(outside, "config", "user.name", "Verifier Test")
        git(outside, "config", "user.email", "verifier@example.invalid")
        sentinel = outside / "sentinel.txt"
        sentinel.write_text("preserve\n", encoding="utf-8")
        git(outside, "add", "-A")
        git(outside, "commit", "-qm", "sentinel")
        head = git(outside, "rev-parse", "HEAD")
        shutil.rmtree(self.project)
        self.project.symlink_to(outside, target_is_directory=True)
        verifier.setup_disposable_project(self.ctx)
        self.assertEqual(git(outside, "rev-parse", "HEAD"), head)
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "preserve\n")
        self.assertTrue(any(check.status == "FAIL" for check in self.ctx.checks))

    @unittest.skipUnless(os.name == "posix", "symlink safety requires POSIX")
    def test_symlinked_services_component_fails_without_target_mutation(self) -> None:
        outside = self.root / "outside-services"
        outside.mkdir()
        sentinel = outside / "sentinel.txt"
        sentinel.write_text("preserve\n", encoding="utf-8")
        shutil.rmtree(self.project / "services")
        (self.project / "services").symlink_to(outside, target_is_directory=True)
        head = git(self.project, "rev-parse", "HEAD")
        verifier.setup_disposable_project(self.ctx)
        self.assertEqual(git(self.project, "rev-parse", "HEAD"), head)
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "preserve\n")
        self.assertTrue(any(check.status == "FAIL" for check in self.ctx.checks))

    def test_regular_file_fixture_parent_fails_without_mutation(self) -> None:
        services = self.project / "services"
        shutil.rmtree(services)
        services.write_text("preserve\n", encoding="utf-8")
        head = git(self.project, "rev-parse", "HEAD")
        verifier.setup_disposable_project(self.ctx)
        self.assertEqual(git(self.project, "rev-parse", "HEAD"), head)
        self.assertEqual(services.read_text(encoding="utf-8"), "preserve\n")
        self.assertTrue(any(check.status == "FAIL" for check in self.ctx.checks))

    def test_run_timeout_becomes_failure_result(self) -> None:
        with mock.patch.object(
            verifier.subprocess,
            "run",
            side_effect=subprocess.TimeoutExpired(["test"], timeout=1),
        ):
            result = verifier.run(["test"], timeout=1)
        self.assertEqual(result.returncode, 124)
        self.assertNotIn("test", result.stderr)

    def test_tree_digest_ignores_install_provenance(self) -> None:
        skill = self.root / "sample-skill"
        skill.mkdir()
        (skill / "SKILL.md").write_text("contract\n", encoding="utf-8")
        before = verifier.tree_digest(skill)
        (skill / ".install-source-id").write_text("local source\n", encoding="utf-8")
        self.assertEqual(verifier.tree_digest(skill), before)

    @unittest.skipUnless(os.name == "posix", "symlink safety requires POSIX")
    def test_tree_digest_rejects_symlinks(self) -> None:
        skill = self.root / "symlinked-skill"
        skill.mkdir()
        outside = self.root / "outside.txt"
        outside.write_text("private value\n", encoding="utf-8")
        (skill / "linked.txt").symlink_to(outside)
        self.assertEqual(verifier.tree_digest(skill), "unsafe-symlink:linked.txt")

    @unittest.skipUnless(os.name == "posix", "symlink safety requires POSIX")
    def test_tree_digest_rejects_symlinked_root(self) -> None:
        target = self.root / "skill-target"
        target.mkdir()
        (target / "SKILL.md").write_text("contract\n", encoding="utf-8")
        linked = self.root / "linked-skill"
        linked.symlink_to(target, target_is_directory=True)
        self.assertEqual(verifier.tree_digest(linked), "unsafe-symlink:.")

    @unittest.skipUnless(os.name == "posix", "symlink safety requires POSIX")
    def test_file_digest_rejects_symlinked_hook_payload(self) -> None:
        target = self.root / "hook-target.py"
        target.write_text("print('safe fixture')\n", encoding="utf-8")
        linked = self.root / "hook.py"
        linked.symlink_to(target)
        self.assertEqual(verifier.file_digest(linked), "unsafe-symlink")

    def test_report_path_must_stay_under_verification_root(self) -> None:
        inside = self.verification_root / "reports" / "report.md"
        outside = self.root / "outside-report.md"
        self.assertEqual(
            verifier.private_output_path(inside, self.verification_root),
            inside.resolve(strict=False),
        )
        self.assertIsNone(verifier.private_output_path(outside, self.verification_root))

    @unittest.skipUnless(os.name == "posix", "symlink safety requires POSIX")
    def test_report_path_rejects_symlinked_parent(self) -> None:
        target = self.verification_root / "real-reports"
        target.mkdir()
        linked = self.verification_root / "reports"
        linked.symlink_to(target, target_is_directory=True)
        self.assertIsNone(
            verifier.private_output_path(linked / "report.md", self.verification_root)
        )

    @unittest.skipUnless(os.name == "posix", "symlink safety requires POSIX")
    def test_report_path_rejects_symlinked_file(self) -> None:
        target = self.verification_root / "target-report.md"
        target.write_text("preserve\n", encoding="utf-8")
        linked = self.verification_root / "report.md"
        linked.symlink_to(target)
        self.assertIsNone(verifier.private_output_path(linked, self.verification_root))

    def test_report_path_rejects_regular_file_parent(self) -> None:
        parent = self.verification_root / "not-a-directory"
        parent.write_text("preserve\n", encoding="utf-8")
        self.assertIsNone(
            verifier.private_output_path(parent / "report.md", self.verification_root)
        )

    def test_report_path_rejects_existing_directory_target(self) -> None:
        target = self.verification_root / "report.md"
        target.mkdir()
        self.assertIsNone(verifier.private_output_path(target, self.verification_root))

    def test_malformed_hooks_json_is_a_failure(self) -> None:
        self.ctx.host_home.mkdir()
        (self.ctx.host_home / "hooks.json").write_text("{bad\n", encoding="utf-8")
        verifier.check_hook_config(self.ctx)
        self.assertTrue(
            any(
                check.status == "FAIL"
                and check.capability_id == "hooks.registration"
                and "malformed" in check.detail
                for check in self.ctx.checks
            )
        )

    def test_semantically_malformed_hook_entry_is_a_failure(self) -> None:
        self.ctx.host_home.mkdir()
        value = {
            "hooks": {
                "PreToolUse": [
                    {
                        "hooks": [
                            {
                                "type": "prompt",
                                "command": "python3 /tmp/not-a-command-hook.py",
                            }
                        ]
                    }
                ]
            }
        }
        (self.ctx.host_home / "hooks.json").write_text(
            json.dumps(value), encoding="utf-8"
        )
        verifier.check_hook_config(self.ctx)
        malformed = [
            check for check in self.ctx.checks if check.name == "Hook source hooks.json"
        ]
        self.assertEqual([check.status for check in malformed], ["FAIL"])
        self.assertEqual(
            [check.capability_id for check in malformed], ["hooks.registration"]
        )
        self.assertIn(
            ("Hook registration", "FAIL"), verifier.summarize_matrix(self.ctx)
        )

    def test_toml_hook_state_metadata_is_not_an_event(self) -> None:
        self.ctx.host_home.mkdir()
        (self.ctx.host_home / "config.toml").write_text(
            '[hooks.state]\n"hooks.json:pre_tool_use:0:0" = { decision = "allow" }\n',
            encoding="utf-8",
        )
        verifier.check_hook_config(self.ctx)
        source = [
            check
            for check in self.ctx.checks
            if check.name == "Hook source config.toml"
        ]
        self.assertEqual([check.status for check in source], ["PASS"])

    def test_wrong_hook_entrypoint_path_is_a_failure(self) -> None:
        self.ctx.host_home.mkdir()
        value = {
            "hooks": {
                "PreToolUse": [
                    {
                        "hooks": [
                            {
                                "type": "command",
                                "command": "python3 /tmp/pre_tool_use_sdlc_policy.py",
                            }
                        ]
                    }
                ]
            }
        }
        (self.ctx.host_home / "hooks.json").write_text(
            json.dumps(value), encoding="utf-8"
        )
        verifier.check_hook_config(self.ctx)
        registration = [
            check
            for check in self.ctx.checks
            if check.name == "PreToolUse SDLC hook configured"
        ]
        self.assertEqual([check.status for check in registration], ["FAIL"])
        self.assertFalse(
            any(
                check.name == "Configured hook payload parity"
                for check in self.ctx.checks
            )
        )

    def test_canonical_hook_template_entrypoint_is_accepted(self) -> None:
        expected = self.ctx.host_home / "hooks" / "pre_tool_use_sdlc_policy.py"
        command = (
            'python3 "${CODEX_HOME:-$HOME/.codex}/hooks/pre_tool_use_sdlc_policy.py"'
        )
        self.assertTrue(
            verifier.hook_command_targets(
                command, expected, host_home=self.ctx.host_home
            )
        )

    def test_canonical_hook_path_as_later_argument_is_rejected(self) -> None:
        expected = self.ctx.host_home / "hooks" / "pre_tool_use_sdlc_policy.py"
        command = f"python3 /tmp/wrapper.py {expected}"
        self.assertFalse(
            verifier.hook_command_targets(
                command, expected, host_home=self.ctx.host_home
            )
        )

    def test_shell_wrapped_or_extended_hook_commands_are_rejected(self) -> None:
        expected = self.ctx.host_home / "hooks" / "pre_tool_use_sdlc_policy.py"
        commands = (
            f"bash -c python3 {expected}",
            f'python3 {expected} "$(touch /tmp/unexpected)"',
            f"python3 {expected}\npython3 /tmp/unexpected.py",
            f"python3 {expected} --unexpected",
            f"/tmp/python3 {expected}",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assertFalse(
                    verifier.hook_command_targets(
                        command, expected, host_home=self.ctx.host_home
                    )
                )

    def test_unknown_or_critical_memory_does_not_execute_fixture_suites(self) -> None:
        spec = verifier.suite_checks.SuiteSpec("memory-fixture", [sys.executable, "missing.py"], self.root)
        for status in ("unknown", "critical"):
            with self.subTest(status=status):
                self.memory_probe.return_value = {"status": status}
                with mock.patch.object(verifier.suite_checks.scheduler(), "_run") as run:
                    result = verifier.suite_checks.execute(spec, dict(os.environ))
                run.assert_not_called()
                self.assertEqual(result.returncode, 126)
                self.assertEqual(result.passed, frozenset())
                self.assertEqual(result.inventory, frozenset())

    def test_structured_results_do_not_count_skips_as_passes(self) -> None:
        script = self.root / "test_skip_fixture.py"
        script.write_text("import unittest\nclass Suite(unittest.TestCase):\n def test_pass(self): pass\n @unittest.skip('platform constraint')\n def test_skip(self): pass\n")
        spec = verifier.suite_checks.SuiteSpec("skip-fixture", [sys.executable, str(script)], self.root)
        result = verifier.suite_checks.execute(spec, dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        self.assertEqual(result.passed, {"test_skip_fixture.Suite.test_pass"})
        self.assertEqual(result.skipped, {"test_skip_fixture.Suite.test_skip"})
        self.assertEqual(result.inventory, result.passed | result.skipped)

    def test_live_results_schema_lane_paths_match_runtime(self) -> None:
        schema_path = MODULE_PATH.parents[1] / "assets" / "live-results.schema.json"
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        lane_properties = schema["properties"]["lanes"]["properties"]
        self.assertEqual(set(lane_properties), set(verifier.LIVE_LANES))
        skill_properties = schema["properties"]["skills"]["properties"]
        self.assertEqual(
            set(skill_properties),
            set(verifier.REQUIRED_EVIDENCE_SKILLS),
        )
        self.assertEqual(
            set(schema["properties"]["skills"]["required"]),
            set(verifier.REQUIRED_EVIDENCE_SKILLS),
        )
        for lane in verifier.LIVE_LANES:
            self.assertTrue(
                verifier.valid_lane_evidence_path(lane, f"evidence/{lane}/result.json")
            )
            for invalid in (
                f"evidence/{lane}/../other/result.json",
                f"evidence/{lane}//result.json",
                f"evidence/{lane}/./result.json",
                f"evidence/other/{lane}/result.json",
            ):
                self.assertFalse(verifier.valid_lane_evidence_path(lane, invalid))


if __name__ == "__main__":
    unittest.main()
