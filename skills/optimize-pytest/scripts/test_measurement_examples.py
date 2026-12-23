"""Execute documented diagnostics against disposable suites, never real projects."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"


def block(reference: str, heading: str) -> str:
    source = (ROOT / "references" / reference).read_text()
    section = source.split(heading, 1)[1]
    return section.split("```bash\n", 1)[1].split("```", 1)[0]


def example_run():
    def test(identity, outcome):
        phases = [
            {
                "phase": phase,
                "outcome": outcome if phase == "call" else "passed",
                "seconds": 0.1,
            }
            for phase in ("setup", "call", "teardown")
        ]
        if outcome == "skipped":
            phases[1]["reason"] = "offline"
        return {"id": identity, "phases": phases}

    return {
        "schema": "pytest-run/v1",
        "source": "base",
        "base": "base",
        "change": None,
        "context": {
            name: "same"
            for name in (
                "inputs",
                "environment",
                "command",
                "cache",
                "resources",
                "instrumentation",
            )
        },
        "wall_seconds": [10, 11, 12],
        "minimum_change_pct": None,
        "correctness": "passed",
        "coverage": {
            "status": "passed",
            "metrics": {"line": [90, 100], "branch": [4, 5]},
        },
        "observation": {
            "schema": "pytest-observation/v1",
            "complete": True,
            "exit_code": 0,
            "selected": ["critical", "optional"],
            "deselected": 1,
            "shards": {
                "serial": [test("critical", "passed"), test("optional", "skipped")]
            },
        },
    }


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.before = example_run()
        self.after = copy.deepcopy(self.before)
        self.after.update(
            source="candidate", change="fixture-cache", wall_seconds=[7, 8, 9]
        )

    def compare(self, expected, *, before=None, after=None):
        for name, value in (
            ("a", self.before if before is None else before),
            ("b", self.after if after is None else after),
        ):
            (self.root / name).write_text(json.dumps(value))
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(SCRIPTS / "compare_runs.py"), "a", "b"],
            cwd=self.root,
            capture_output=True,
            text=True,
            timeout=5,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["verdict"], expected)
        self.assertTrue(report["reasons"])
        return report

    def test_wall_time_and_thresholds(self):
        report = self.compare("IMPROVED")
        self.assertEqual(report["baseline"]["median"], 11)
        self.assertEqual(report["candidate"]["mad"], 1)
        self.assertEqual(report["candidate"]["range"], [7, 9])
        self.assertAlmostEqual(report["gain_pct"], 300 / 11)
        self.after["wall_seconds"] = [12, 13, 14]
        self.compare("INCONCLUSIVE")
        self.after["wall_seconds"] = [13, 14, 15]
        self.compare("REGRESSED")
        self.before["minimum_change_pct"] = self.after["minimum_change_pct"] = 20
        self.after["wall_seconds"] = [8.5, 9, 9.5]
        self.compare("INCONCLUSIVE")
        self.after["wall_seconds"] = [7, 8, 10]
        self.compare("IMPROVED")

    def test_threshold_is_inclusive_at_exact_decimal_boundary(self):
        self.before.update(wall_seconds=[1.0] * 3, minimum_change_pct=10)
        self.after.update(wall_seconds=[0.9] * 3, minimum_change_pct=10)
        self.compare("IMPROVED")
        self.after["wall_seconds"] = [1.1] * 3
        self.compare("REGRESSED")

    def test_corrupt_json_and_nonfinite_samples(self):
        for payload in (
            "{",
            '{"schema":"old","schema":"new"}',
            "null",
            "no-private-log",
        ):
            (self.root / "bad").write_text(payload)
            result = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    str(SCRIPTS / "compare_runs.py"),
                    "bad",
                    "bad",
                ],
                cwd=self.root,
                capture_output=True,
                text=True,
                timeout=5,
            )
            self.assertEqual(json.loads(result.stdout)["verdict"], "NOT_COMPARABLE")
            self.assertNotIn("no-private-log", result.stdout + result.stderr)
        self.after["wall_seconds"] = [1, float("nan"), 3]
        self.compare("NOT_COMPARABLE")

    def test_same_counts_can_hide_a_lost_regression(self):
        a, b = self.after["observation"]["shards"]["serial"]
        a["phases"], b["phases"] = b["phases"], a["phases"]
        report = self.compare("REGRESSED")
        self.assertIn("outcomes", report["reasons"])
        self.assertIsNone(report["gain_pct"])

    def test_every_comparable_coverage_loss_is_visible(self):
        tests = self.after["observation"]["shards"]["serial"]
        self.after["coverage"]["metrics"]["branch"] = [3, 5]
        tests[1]["phases"][1]["reason"] = "different"
        report = self.compare("REGRESSED")
        self.assertIn("coverage_loss", report["reasons"])
        tests[0]["phases"], tests[1]["phases"] = tests[1]["phases"], tests[0]["phases"]
        report = self.compare("REGRESSED")
        self.assertIn("coverage_loss", report["reasons"])
        self.assertIn("outcomes", report["reasons"])

    def test_no_executed_calls_cannot_claim_a_speedup(self):
        for run in (self.before, self.after):
            tests = run["observation"]["shards"]["serial"]
            tests[0]["phases"] = tests[1]["phases"]
        self.compare("NOT_COMPARABLE")

    def test_coverage_and_correctness_override_speed(self):
        self.after["coverage"]["metrics"]["branch"] = [799, 1000]
        self.compare("REGRESSED")
        self.after["coverage"]["metrics"].pop("branch")
        self.compare("NOT_COMPARABLE")
        self.after["coverage"] = self.before["coverage"]
        self.after["correctness"] = "failed"
        self.compare("REGRESSED")
        self.before["correctness"] = "failed"
        self.compare("NOT_COMPARABLE")

    def test_drift_and_inadequate_evidence(self):
        for key in self.after["context"]:
            with self.subTest(key=key):
                changed = copy.deepcopy(self.after)
                changed["context"][key] = "stale"
                self.compare("NOT_COMPARABLE", after=changed)
        for changes in (
            {"schema": "unknown"},
            {"base": "other"},
            {"change": None},
            {"wall_seconds": [1, 2]},
            {"wall_seconds": [1, 2, False]},
            {"correctness": "unknown"},
            {"minimum_change_pct": 15},
        ):
            self.compare("NOT_COMPARABLE", after={**self.after, **changes})
        for changes in (
            {"complete": False},
            {"selected": []},
            {"exit_code": 5},
            {"deselected": 7},
            {"shards": {}},
        ):
            modified = copy.deepcopy(self.after)
            modified["observation"].update(changes)
            self.compare("NOT_COMPARABLE", after=modified)

    def test_shards_and_multiplicity(self):
        for run in (self.before, self.after):
            observation = run["observation"]
            first, second = observation["shards"].pop("serial")
            observation["shards"].update(one=[first], two=[second])
        self.compare("IMPROVED")
        shards = self.after["observation"]["shards"]
        shards["two"] = shards["one"]
        self.compare("NOT_COMPARABLE")
        del shards["two"]
        self.compare("NOT_COMPARABLE")

    def test_phase_completeness_and_reasons(self):
        tests = self.after["observation"]["shards"]["serial"]
        tests[1]["phases"][1]["reason"] = "missing"
        self.compare("NOT_COMPARABLE")
        tests[1]["phases"].pop()
        self.compare("NOT_COMPARABLE")

    def test_repeated_id_cannot_trade_skips_across_shards(self):
        for run in (self.before, self.after):
            obs = run["observation"]
            a, b = obs["shards"].pop("serial")
            b["id"] = a["id"]
            obs["selected"] = [a["id"]] * 2
            obs["shards"] = {"a": [a], "b": [b]}
        self.compare("IMPROVED")
        shards = self.after["observation"]["shards"]
        shards["a"], shards["b"] = shards["b"], shards["a"]
        self.compare("REGRESSED")

    def test_unsupported_plugin_reports_are_never_serialized(self):
        from record_run import Recorder

        recorder = Recorder(self.root)
        recorder.pytest_runtest_logstart("test")
        report = SimpleNamespace(
            nodeid="test",
            when="private-marker",
            outcome="private-marker",
            duration=0.5,
            skipped=False,
            passed=False,
            failed=False,
        )
        recorder.pytest_runtest_logreport(report)
        recorder.pytest_runtest_logfinish("test")
        data = recorder.observation(0)
        self.assertFalse(data["complete"])
        self.assertNotIn("private-marker", json.dumps(data))


class MeasurementExamples(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="pytest-doc-example-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.project = self.root / "project"
        self.project.mkdir()
        self.perf = self.root / "artifacts"
        self.perf.mkdir(mode=0o700)
        self.init = block(
            "safe-measurement.md", "### Effective Arguments Before Every Diagnostic"
        )
        self.init += "\npytest_base_args+=(-p socket -p pytest_cov -p xdist.plugin)\n"
        self.init += f"pytest_python={shlex.quote(sys.executable)}\n"
        self.init += f"perf_dir={shlex.quote(str(self.perf))}\npytest_target=tests/test_selected.py\n"
        self.init += f"optimizer_scripts={shlex.quote(str(SCRIPTS))}\n"
        (self.project / "tests").mkdir()
        (self.project / "sample_pkg.py").write_text("def value():\n    return 42\n")
        (self.project / "pyproject.toml").write_text("""
[tool.pytest.ini_options]
addopts = "--cov=sample_pkg --cov-report=xml:unwanted.xml -n 2"
[tool.coverage.run]
source = ["sample_pkg"]
""")
        (self.project / "tests/test_selected.py").write_text("""
import socket
import pytest
from pytest_socket import SocketBlockedError

def test_selected(pytestconfig):
    assert pytestconfig.getoption('numprocesses') in (None, 0)
    with pytest.raises(SocketBlockedError): socket.socket()
""")
        # An unselected module must never be collected, not just deselected.
        (self.project / "tests/test_unrelated.py").write_text(
            'raise RuntimeError("selection expanded")\n'
        )

    def execute(self, commands: str):
        env = {
            **os.environ,
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
            "PYTEST_ADDOPTS": "--cov=sample_pkg --junitxml=unwanted.xml",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        return subprocess.run(
            ["bash", "-euc", self.init + commands],
            cwd=self.project,
            env=env,
            text=True,
            capture_output=True,
            timeout=30,
        )

    def record(self, extra=""):
        command = block("comparison.md", "## Record missing outcomes")
        return self.execute(command.rstrip() + " " + extra)

    def test_doc_examples_round_trip(self):
        for arm in ("baseline", "candidate"):
            folder = self.perf / arm
            folder.mkdir(mode=0o700)
            self.init += f"perf_dir={shlex.quote(str(folder))}\n"
            # The phase timings are real. Wall-time samples are synthetic decision controls.
            metadata = example_run()
            del metadata["observation"]
            if arm == "candidate":
                metadata.update(
                    source="candidate", change="fixture-cache", wall_seconds=[6, 7, 8]
                )
            (folder / "metadata.json").write_text(json.dumps(metadata))
            recorded = self.record()
            self.assertEqual(recorded.returncode, 0, recorded.stderr)
            joined = self.execute(block("comparison.md", "## Assemble one run"))
            self.assertEqual(joined.returncode, 0, joined.stderr)
            self.assertEqual((folder / "run.json").stat().st_mode & 0o777, 0o600)
        self.init += f"comparison_dir={shlex.quote(str(self.perf))}\n"
        compared = self.execute(block("comparison.md", "## Compare offline"))
        self.assertEqual(compared.returncode, 0, compared.stderr)
        self.assertEqual(json.loads(compared.stdout)["verdict"], "IMPROVED")

    def test_no_implicit_target(self):
        run = self.execute(
            '"$pytest_python" "$optimizer_scripts/record_run.py" '
            '--output "$perf_dir/observation.json" -- "${pytest_base_args[@]}" -q'
        )
        self.assertEqual(run.returncode, 4)
        self.assertIn("explicit pytest targets", run.stderr)
        self.assertFalse((self.perf / "observation.json").exists())

    def test_inherited_targets_cannot_hide_in_options_or_repeat(self):
        for index, (inherited, explicit) in enumerate(
            (
                ("PYTEST_ADDOPTS=.", "--rootdir ."),
                ('PYTEST_ADDOPTS="$pytest_target"', '"$pytest_target"'),
                ("", '-o "addopts=." --rootdir .'),
            )
        ):
            with self.subTest(explicit=explicit):
                name = f"record-{index}.json"
                run = self.execute(
                    f'{inherited} "$pytest_python" "$optimizer_scripts/record_run.py" '
                    f'--output "$perf_dir/{name}" -- '
                    '"${pytest_base_args[@]}" -q ' + explicit
                )
                self.assertNotIn("selection expanded", run.stdout + run.stderr)
                self.assertEqual(run.returncode, 4, run.stdout + run.stderr)
                self.assertIn("explicit pytest targets", run.stderr)
                self.assertFalse((self.perf / name).exists())

    def test_assembly_rejects_conflicting_evidence(self):
        metadata = example_run()
        observed = json.dumps(metadata.pop("observation"))
        raw = json.dumps(metadata)
        for case, first, second in (
            ("gate", '{"correctness": "failed", ' + raw[1:], observed),
            ("shard", raw, observed.replace('"serial":', '"serial": [], "serial":')),
            ("existing", json.dumps(example_run()), observed),
        ):
            with self.subTest(case=case):
                folder = self.perf / case
                folder.mkdir(mode=0o700)
                (folder / "metadata.json").write_text(first)
                (folder / "observation.json").write_text(second)
                result = self.execute(
                    f'perf_dir="$perf_dir/{case}"\n'
                    + block("comparison.md", "## Assemble one run")
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse((folder / "run.json").exists())

    def test_assembly_rejects_linked_and_nonregular_inputs(self):
        metadata = example_run()
        target = self.root / "external.json"
        target.write_text(json.dumps(metadata.pop("observation")))
        (self.perf / "metadata.json").write_text(json.dumps(metadata))
        path = self.perf / "observation.json"
        for kind in ("link", "fifo"):
            with self.subTest(kind=kind):
                if kind == "link":
                    path.symlink_to(target)
                else:
                    os.mkfifo(path)
                result = self.execute(block("comparison.md", "## Assemble one run"))
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse((self.perf / "run.json").exists())
                path.unlink()

    def test_recorder_imports_the_same_project_as_module_invocation(self):
        other = self.root / "other"
        other.mkdir()
        (other / "sample_pkg.py").write_text("def value(): return 0\n")
        self.init += (
            f"unset PYTHONSAFEPATH\nexport PYTHONPATH={shlex.quote(str(other))}\n"
        )
        test = self.project / "tests/test_selected.py"
        test.write_text(
            test.read_text() + "\nfrom sample_pkg import value\n"
            "def test_imports(): assert value() == 42\n"
        )
        baseline = self.execute(
            block("safe-measurement.md", "### Serial Wall-Time Baseline")
        )
        self.assertEqual(baseline.returncode, 0, baseline.stdout + baseline.stderr)
        result = self.record()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_safe_path_is_preserved(self):
        self.init += "unset PYTHONPATH\nexport PYTHONSAFEPATH=1\n"
        test = self.project / "tests/test_selected.py"
        test.write_text(
            test.read_text()
            + """
def test_safe_path():
    import sys
    from pathlib import Path
    assert sys.flags.safe_path
    assert str(Path.cwd()) not in sys.path
"""
        )
        result = self.record()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_isolated_interpreter_stays_isolated(self):
        test = self.project / "tests/test_selected.py"
        test.write_text(
            test.read_text()
            + """
def test_isolated():
    import sys
    from pathlib import Path
    assert sys.flags.isolated
    assert str(Path.cwd()) not in sys.path
"""
        )
        command = block("comparison.md", "## Record missing outcomes")
        result = self.execute(command.replace("-B ", "-I -B ", 1))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_setup_skip_teardown_error_and_deselection(self):
        test = self.project / "tests/test_selected.py"
        test.write_text(
            test.read_text()
            + """
@pytest.mark.skip(reason="setup-skip")
def test_skipped():
    pass

@pytest.fixture
def broken_teardown():
    yield
    raise RuntimeError("teardown")

def test_error(broken_teardown):
    pass
"""
        )
        result = self.record('-k "skipped or error"')
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        data = json.loads((self.perf / "observation.json").read_text())
        self.assertTrue(data["complete"])
        self.assertEqual(data["deselected"], 1)
        skip, error = data["shards"]["serial"]
        self.assertEqual(
            [row["phase"] for row in skip["phases"]], ["setup", "teardown"]
        )
        self.assertEqual(error["phases"][-1]["outcome"], "failed")

    def test_recording_keeps_selection_and_hides_parameters(self):
        test = self.project / "tests/test_selected.py"
        test.write_text(
            test.read_text()
            + """
@pytest.mark.parametrize("value", ["private-parameter"])
def test_skip(value):
    pytest.skip("private-reason")

@pytest.mark.xfail(reason="private-expectation")
def test_expected():
    assert False

@pytest.mark.xfail(reason="unexpected")
def test_unexpected():
    pass
"""
        )
        result = self.record()
        self.assertEqual(result.returncode, 0, result.stderr)
        output = self.perf / "observation.json"
        self.assertEqual(output.stat().st_mode & 0o777, 0o600)
        data = output.read_text()
        self.assertNotIn("private-", data)
        self.assertNotIn("test_selected", data)
        record = json.loads(data)
        self.assertEqual(record["schema"], "pytest-observation/v1")
        self.assertTrue(record["complete"])
        rows = record["shards"]["serial"]
        self.assertEqual([r["id"] for r in rows], record["selected"])
        self.assertEqual(
            [r["phases"][1]["outcome"] for r in rows],
            ["passed", "skipped", "xfailed", "xpassed"],
        )
        self.assertNotEqual(self.record().returncode, 0)
        self.assertEqual(output.read_text(), data)
        self.assertEqual(
            set(p.name for p in self.project.iterdir()),
            {"tests", "sample_pkg.py", "pyproject.toml"},
        )

    def test_recording_rejects_parallel_and_unsafe_destinations(self):
        self.assertNotEqual(self.record("-n 2").returncode, 0)
        self.assertFalse((self.perf / "observation.json").exists())
        target = self.root / "sentinel"
        target.write_text("kept")
        (self.perf / "observation.json").symlink_to(target)
        self.assertNotEqual(self.record().returncode, 0)
        self.assertEqual(target.read_text(), "kept")
        self.perf = self.project
        self.init += f"perf_dir={shlex.quote(str(self.project))}\n"
        self.assertNotEqual(self.record().returncode, 0)
        self.assertFalse((self.project / "observation.json").exists())

    def test_recording_preserves_failure_and_marks_interruption(self):
        (self.project / "tests/test_selected.py").write_text(
            "def test_one(): assert False\ndef test_two(): pass\n"
        )
        result = self.record("-x")
        self.assertEqual(result.returncode, 1)
        data = json.loads((self.perf / "observation.json").read_text())
        self.assertEqual(data["exit_code"], 1)
        self.assertFalse(data["complete"])

    def test_serial_baseline_removes_instrumentation_but_keeps_guard(self) -> None:
        result = self.execute(
            block("safe-measurement.md", "### Serial Wall-Time Baseline")
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("1 passed", result.stdout)
        self.assertNotIn("workers", result.stdout)
        self.assertFalse((self.project / ".coverage").exists())
        self.assertFalse((self.project / "unwanted.xml").exists())

    def test_failed_feedback_never_expands_empty_or_successful_cache(self) -> None:
        example = block("scaling-and-ci.md", "## Targeted And Affected-Test Feedback")
        lines = example.replace("\\\n", "").splitlines()
        rerun = next(line for line in lines if " --lf " in line)
        prefix = 'feedback_cache_dir="${perf_dir}/feedback-cache"\n'
        for prepare in (
            "",
            '"${pytest_python}" -m pytest "${pytest_base_args[@]}" "${pytest_target}" -o "cache_dir=${feedback_cache_dir}"\n',
        ):
            with self.subTest(prepare=bool(prepare)):
                result = self.execute(prefix + prepare + rerun)
                self.assertEqual(result.returncode, 5, result.stdout + result.stderr)
                self.assertIn("1 deselected", result.stdout)
                self.assertNotIn("selection expanded", result.stdout + result.stderr)

    def test_failed_feedback_reruns_selected_failure(self) -> None:
        test = self.project / "tests/test_selected.py"
        test.write_text("def test_selected(): assert False\n")
        example = block("scaling-and-ci.md", "## Targeted And Affected-Test Feedback")
        rerun = next(
            line
            for line in example.replace("\\\n", "").splitlines()
            if " --lf " in line
        )
        prefix = 'feedback_cache_dir="${perf_dir}/feedback-cache"\n'
        initial = self.execute(
            prefix
            + '"${pytest_python}" -m pytest "${pytest_base_args[@]}" "${pytest_target}" -o "cache_dir=${feedback_cache_dir}"'
        )
        self.assertEqual(initial.returncode, 1)
        result = self.execute(prefix + rerun)
        self.assertEqual(result.returncode, 1)
        self.assertIn("1 failed", result.stdout)
        self.assertNotIn("selection expanded", result.stdout + result.stderr)

    def test_coverage_example_preserves_existing_repository_artifacts(self) -> None:
        sentinel = self.project / ".coverage"
        sentinel.write_bytes(b"preserve-user-coverage")
        comparison = block("safe-measurement.md", "### Coverage Comparison").replace(
            "pytest_package=your_package", "pytest_package=sample_pkg"
        )
        result = self.execute(comparison)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(sentinel.read_bytes(), b"preserve-user-coverage")
        self.assertTrue((self.perf / "coverage-data").is_file())
        self.assertFalse((self.project / "unwanted.xml").exists())

    def test_testmon_feedback_intersects_changes_with_safety_selection(self) -> None:
        self.init += "\npytest_base_args+=(-p testmon.pytest_testmon)\n"
        (self.project / "tests/test_selected.py").write_text("""
import socket
import pytest
from pytest_socket import SocketBlockedError
import sample_pkg

def test_changed():
    assert sample_pkg.value() > 0
    with pytest.raises(SocketBlockedError): socket.socket()

def test_independent():
    assert 2 + 2 == 4

@pytest.mark.external
def test_external():
    raise AssertionError("external selection escaped")
""")
        config = self.project / "pyproject.toml"
        config.write_text(
            config.read_text().replace(
                "[tool.pytest.ini_options]\n",
                '[tool.pytest.ini_options]\nmarkers = ["external"]\n',
            )
        )
        example = block("scaling-and-ci.md", "### Pytest-Testmon")
        first, feedback = example.split("# After a relevant source change", 1)
        feedback = "# After a relevant source change" + feedback
        initial = self.execute(first)
        self.assertEqual(initial.returncode, 0, initial.stdout + initial.stderr)
        self.assertIn("2 passed", initial.stdout)
        self.assertIn("1 deselected", initial.stdout)
        (self.project / "sample_pkg.py").write_text("def value():\n    return 43\n")
        result = self.execute('testmon_datafile="${perf_dir}/testmondata"\n' + feedback)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("1 passed", result.stdout)
        self.assertIn("2 deselected", result.stdout)
        self.assertNotIn("selection escaped", result.stdout + result.stderr)
        self.assertFalse((self.project / ".testmondata").exists())

    def test_command_blocks_parse_as_bash(self) -> None:
        for name in ("safe-measurement.md", "scaling-and-ci.md", "comparison.md"):
            source = (ROOT / "references" / name).read_text()
            for number, code in enumerate(
                re.findall(r"```bash\n(.*?)```", source, re.S)
            ):
                with self.subTest(reference=name, block=number):
                    result = subprocess.run(
                        ["bash", "-n"],
                        input=code,
                        text=True,
                        capture_output=True,
                        timeout=5,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
