"""Disposable migration fixtures; no retained run or native qualification."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from local_workflow import legacy


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class MigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="local-migration-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.home = self.root / "agent-home"
        self.project = self.root / "project"
        self.project.mkdir()
        self.index = self.home / "sdlc-runs" / ("a" * 24)
        self.run = self.index / "run-fixture"
        self.run.mkdir(parents=True)
        self.session = "fixture-hq-native"
        self.worker = sha(b"fixture-current-coordinator")
        self.nonce = "a" * 32
        self.environment = patch.dict(os.environ, {"CODEX_THREAD_ID": self.session})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.write(
            self.index / "project.json",
            {
                "schema": "workflow/project-v2",
                "owner": "agentic-sdlc",
                "project_root": str(self.project),
                "logical_project_root": str(self.project),
            },
        )
        self.write(
            self.index / "active-run.json",
            {
                "schema": "workflow/active-run-v1",
                "run_id": self.run.name,
            },
        )
        self.write(
            self.run / "run.json",
            {
                "schema": "workflow/run-v4",
                "owner": "agentic-sdlc",
                "run_id": self.run.name,
                "project_root": str(self.project),
                "status": "running",
                "fence": None,
                "coordinator_session_sha256": self.worker,
            },
        )
        self.write(
            self.run / "continuation/current.json",
            {
                "schema": "workflow/hq-continuation-v1",
                "run_id": self.run.name,
                "hq_generation": 2,
                "hq_session_sha256": sha(self.session.encode()),
                "coordinator_session_sha256": self.worker,
                "coordinator_generation": 4,
                "continue_requested": False,
                "control": {"action": "cancel", "hq_generation": 2},
                "mode": "launching",
                "launch": {
                    "nonce": self.nonce,
                    "state": "reserved",
                    "target_session_sha256": None,
                    "target_native": None,
                    "generation": 5,
                },
            },
        )
        self.write(
            self.run / "repairs/task.json",
            {
                "attempts": [{"result": "failed"}, {"result": "blocked"}],
                "limit": 3,
                "outstanding": ["original-check", "review"],
            },
        )
        self.candidate = self.root / "retained-candidate"
        self.candidate.mkdir()
        self.file = self.candidate / "candidate.py"
        self.file.write_bytes(b"print('incomplete candidate')\n")
        self.file.chmod(0o640)
        self.git("init", "-q", str(self.project))
        (self.project / "delivered.txt").write_text("already delivered\n")
        self.git("-C", str(self.project), "add", "delivered.txt")
        self.git(
            "-C",
            str(self.project),
            "-c",
            "user.name=Migration Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "commit",
            "-qm",
            "fixture",
        )
        self.commit = self.git("-C", str(self.project), "rev-parse", "HEAD").strip()
        self.write(
            self.run / "delivery/complete.json",
            {"commit": self.commit, "status": "delivered"},
        )
        self.native_evidence = self.root / "native-observation.json"
        self.jobs_evidence = self.root / "job-observation.json"
        self.write(self.native_evidence, {"fixture": True, "native_state": "completed"})
        self.write(
            self.jobs_evidence, {"fixture": True, "owned_jobs": [], "descendants": []}
        )
        self.manifest = {
            "schema": "local-workflow/migration-manifest-v1",
            "old_run": str(self.run),
            "project_root": str(self.project),
            "expected_records": [
                self.record(path)
                for path in (
                    self.index / "project.json",
                    self.index / "active-run.json",
                    self.run / "run.json",
                    self.run / "continuation/current.json",
                    self.run / "repairs/task.json",
                    self.run / "delivery/complete.json",
                )
            ],
            "expected_absences": [
                str(self.run / "continuation" / folder / (self.nonce + ".json"))
                for folder in ("claims", "completed", "retired-launches")
            ],
            "native_sessions": [self.worker],
            "delivered_commits": [
                {
                    "repository": str(self.project),
                    "commit": self.commit,
                    "evidence": [str(self.run / "delivery/complete.json")],
                }
            ],
            "incomplete_candidates": [
                {
                    "id": "task",
                    "root": str(self.candidate),
                    "files": [
                        {
                            "path": "candidate.py",
                            "sha256": sha(self.file.read_bytes()),
                            "mode": 0o640,
                            "size": self.file.stat().st_size,
                        }
                    ],
                }
            ],
            "budgets": [
                {
                    "id": "task",
                    "consumed": 2,
                    "limit": 3,
                    "remaining": 1,
                    "eligible": True,
                    "evidence": [str(self.run / "repairs/task.json")],
                    "consumed_from": {
                        "path": str(self.run / "repairs/task.json"),
                        "pointer": "/attempts",
                        "measure": "length",
                    },
                    "limit_from": {
                        "path": str(self.run / "repairs/task.json"),
                        "pointer": "/limit",
                        "measure": "integer",
                    },
                }
            ],
            "obligations": [
                {
                    "id": "original-check",
                    "description": "Run original checks and review",
                    "evidence": [str(self.run / "repairs/task.json")],
                }
            ],
        }

    def git(self, *args: str) -> str:
        result = subprocess.run(
            ["git", *args], capture_output=True, text=True, timeout=10, check=True
        )
        return result.stdout

    def write(self, path: Path, value: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, sort_keys=True) + "\n")
        path.chmod(0o600)

    def record(self, path: Path) -> dict:
        return {
            "path": str(path),
            "sha256": sha(path.read_bytes()),
            "mode": stat.S_IMODE(path.stat().st_mode),
        }

    def refreeze(self, path: Path) -> None:
        self.manifest["expected_records"] = [
            self.record(path) if row["path"] == str(path) else row
            for row in self.manifest["expected_records"]
        ]

    def prepared(self) -> dict:
        return legacy.prepare(self.manifest, self.root / "new-state" / "migration")

    def observation(self, prepared: dict) -> dict:
        return {
            "schema": "local-workflow/migration-quiescence-v1",
            "prepared_sha256": prepared["sha256"],
            "observer_session_sha256": sha(self.session.encode()),
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "scope": "all-legacy-owned-native-sessions-jobs-and-descendants",
            "native_observations": [
                {
                    "session_sha256": self.worker,
                    "state": "completed",
                    "evidence": {
                        "path": str(self.native_evidence),
                        "sha256": sha(self.native_evidence.read_bytes()),
                    },
                }
            ],
            "job_observation": {
                "state": "quiescent",
                "evidence": {
                    "path": str(self.jobs_evidence),
                    "sha256": sha(self.jobs_evidence.read_bytes()),
                },
            },
        }

    def test_detect_is_bounded_to_project_index_and_active_pointer(self) -> None:
        archive = self.run / "archive"
        archive.mkdir()
        (archive / "broken.json").write_bytes(b"not JSON")
        original = legacy._read
        seen = []

        def read(path: Path, limit: int = legacy.MAX_BYTES):
            seen.append(path)
            return original(path, limit)

        with patch.object(legacy, "_read", side_effect=read):
            result = legacy.detect(self.project, self.home)
        self.assertEqual(result["status"], "migration-required")
        self.assertEqual(len(result["runs"]), 1)
        self.assertEqual(len(seen), 3)
        self.assertFalse(any(path.is_relative_to(archive) for path in seen))
        self.assertEqual(legacy.detect(self.root / "unrelated", self.home)["runs"], [])

    def test_detect_fails_closed_on_malformed_matching_pointer(self) -> None:
        self.write(
            self.index / "active-run.json",
            {"schema": "workflow/active-run-v1", "run_id": "../escape"},
        )
        with self.assertRaises(legacy.MigrationError):
            legacy.detect(self.project, self.home)

    def test_prepare_and_cutover_preserve_every_original_except_run_fence(self) -> None:
        originals = {
            row["path"]: (Path(row["path"]).read_bytes(), row["mode"])
            for row in self.manifest["expected_records"]
        }
        old_git = self.git("-C", str(self.project), "status", "--porcelain=v1")
        prepared = self.prepared()
        self.assertTrue(
            all(
                Path(name).read_bytes() == before[0]
                for name, before in originals.items()
            )
        )
        result = legacy.cutover(prepared, self.observation(prepared))
        self.assertEqual(result["status"], "migrated")
        self.assertFalse(result["acceptance_credit"])
        self.assertFalse(result["budget_reset"])
        self.assertFalse(result["legacy_claims_released"])
        run = json.loads((self.run / "run.json").read_bytes())
        before = json.loads(originals[str(self.run / "run.json")][0])
        self.assertEqual(
            {key: value for key, value in run.items() if key != "migration"},
            {**before, "status": "migrated", "fence": "migrated"},
        )
        for name, (data, mode) in originals.items():
            if name != str(self.run / "run.json"):
                self.assertEqual(Path(name).read_bytes(), data)
            self.assertEqual(stat.S_IMODE(Path(name).stat().st_mode), mode)
        self.assertEqual(
            sha(self.file.read_bytes()),
            self.manifest["incomplete_candidates"][0]["files"][0]["sha256"],
        )
        self.assertEqual(stat.S_IMODE(self.file.stat().st_mode), 0o640)
        self.assertEqual(
            self.git("-C", str(self.project), "rev-parse", "HEAD").strip(), self.commit
        )
        self.assertEqual(
            self.git("-C", str(self.project), "status", "--porcelain=v1"), old_git
        )
        self.assertTrue(
            all(not Path(path).exists() for path in self.manifest["expected_absences"])
        )
        retained = json.loads(Path(prepared["prepared"]).read_bytes())
        self.assertEqual(retained["manifest"]["budgets"], self.manifest["budgets"])
        self.assertEqual(
            retained["manifest"]["obligations"], self.manifest["obligations"]
        )
        detected = legacy.detect(self.project, self.home)
        self.assertEqual(detected["status"], "clear")
        self.assertEqual(len(detected["migrated"]), 1)

    def test_prepare_requires_actual_prior_cancel_record(self) -> None:
        path = self.run / "continuation/current.json"
        value = json.loads(path.read_bytes())
        value["control"] = None
        self.write(path, value)
        self.refreeze(path)
        with self.assertRaisesRegex(legacy.MigrationError, "cancel intent"):
            self.prepared()
        self.assertFalse((self.root / "new-state").exists())

    def test_bound_or_claimed_launch_is_not_imported(self) -> None:
        path = self.run / "continuation/current.json"
        initial = json.loads(path.read_bytes())
        for mutation in (
            {"state": "bound", "target_session_sha256": self.worker},
            {"claim": {}},
            {"target_native": {"identity": "fabricated"}},
        ):
            with self.subTest(mutation=mutation):
                value = deepcopy(initial)
                value["launch"].update(mutation)
                self.write(path, value)
                self.refreeze(path)
                with self.assertRaisesRegex(legacy.MigrationError, "unbound"):
                    self.prepared()

    def test_claim_journal_absence_must_still_hold_at_cutover(self) -> None:
        prepared = self.prepared()
        claim = Path(self.manifest["expected_absences"][0])
        self.write(claim, {"claimed": True})
        with self.assertRaisesRegex(legacy.MigrationError, "absence"):
            legacy.cutover(prepared, self.observation(prepared))
        self.assertFalse((Path(prepared["prepared"]).parent / "cutover.json").exists())

    def test_same_legacy_transition_lock_is_nonblocking(self) -> None:
        prepared = self.prepared()
        fd = os.open(self.index / "transition.lock", os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaisesRegex(legacy.MigrationError, "transition is active"):
                legacy.cutover(prepared, self.observation(prepared))
        finally:
            os.close(fd)

    def test_current_record_content_or_mode_drift_blocks(self) -> None:
        prepared = self.prepared()
        path = self.run / "repairs/task.json"
        original = path.read_bytes()
        for change in ("content", "mode"):
            with self.subTest(change=change):
                if change == "content":
                    path.write_bytes(original + b" ")
                else:
                    path.chmod(0o640)
                with self.assertRaisesRegex(legacy.MigrationError, "record drifted"):
                    legacy.cutover(prepared, self.observation(prepared))
                path.write_bytes(original)
                path.chmod(0o600)

    def test_candidate_content_and_mode_drift_block(self) -> None:
        prepared = self.prepared()
        original = self.file.read_bytes()
        for change in ("content", "mode"):
            with self.subTest(change=change):
                if change == "content":
                    self.file.write_bytes(original + b"# changed\n")
                else:
                    self.file.chmod(0o600)
                with self.assertRaisesRegex(
                    legacy.MigrationError, "candidate bytes or modes"
                ):
                    legacy.cutover(prepared, self.observation(prepared))
                self.file.write_bytes(original)
                self.file.chmod(0o640)

    def test_mode_change_at_read_completion_is_detected(self) -> None:
        actual = os.fstat
        count = 0

        def observe(fd: int):
            nonlocal count
            count += 1
            observed = actual(fd)
            if count == 2:
                self.file.chmod(0o600)
            return observed

        with patch.object(legacy.os, "fstat", side_effect=observe):
            with self.assertRaisesRegex(
                legacy.MigrationError, "changed during observation"
            ):
                legacy._read(self.file)

    def test_evidence_symlinks_and_hardlinks_are_rejected(self) -> None:
        source = self.run / "repairs/task.json"
        original = source.read_bytes()
        target = self.root / "copied.json"
        target.write_bytes(original)
        target.chmod(0o600)
        source.unlink()
        source.symlink_to(target)
        with self.assertRaises(legacy.MigrationError):
            self.prepared()
        source.unlink()
        os.link(target, source)
        with self.assertRaisesRegex(legacy.MigrationError, "single-link"):
            self.prepared()

    def test_budget_arithmetic_and_evidence_are_frozen(self) -> None:
        for update in (
            {"remaining": 3},
            {"consumed": -1},
            {"evidence": []},
            {"consumed": 0, "remaining": 3},
            {"limit": 10, "remaining": 8},
            {"eligible": True, "consumed": 3, "remaining": 0},
        ):
            with self.subTest(update=update):
                original = deepcopy(self.manifest["budgets"])
                self.manifest["budgets"][0].update(update)
                with self.assertRaises(legacy.MigrationError):
                    self.prepared()
                self.manifest["budgets"] = original

    def test_wrong_hq_session_or_generic_true_is_insufficient(self) -> None:
        prepared = self.prepared()
        observation = self.observation(prepared)
        with patch.dict(os.environ, {"CODEX_THREAD_ID": "different-native"}):
            with self.assertRaisesRegex(
                legacy.MigrationError, "authenticated migration HQ"
            ):
                legacy.cutover(prepared, observation)
        observation["job_observation"] = {"state": "quiescent", "verified": True}
        with self.assertRaisesRegex(legacy.MigrationError, "external evidence"):
            legacy.cutover(prepared, observation)

    def test_stale_observations_and_wrong_prepared_binding_refuse(self) -> None:
        prepared = self.prepared()
        observation = self.observation(prepared)
        observation["observed_at"] = (
            datetime.now(timezone.utc) - timedelta(minutes=6)
        ).isoformat()
        with self.assertRaisesRegex(legacy.MigrationError, "stale"):
            legacy.cutover(prepared, observation)
        observation = self.observation(prepared)
        observation["prepared_sha256"] = "0" * 64
        with self.assertRaisesRegex(legacy.MigrationError, "exact prepared"):
            legacy.cutover(prepared, observation)

    def test_missing_native_coverage_or_active_jobs_refuse(self) -> None:
        prepared = self.prepared()
        observation = self.observation(prepared)
        observation["native_observations"][0]["session_sha256"] = "0" * 64
        with self.assertRaisesRegex(legacy.MigrationError, "writer inventory"):
            legacy.cutover(prepared, observation)
        observation = self.observation(prepared)
        observation["job_observation"]["state"] = "running"
        with self.assertRaisesRegex(legacy.MigrationError, "not quiescent"):
            legacy.cutover(prepared, observation)

    def test_external_observation_bytes_must_match(self) -> None:
        prepared = self.prepared()
        observation = self.observation(prepared)
        self.write(self.jobs_evidence, {"changed": True})
        with self.assertRaisesRegex(
            legacy.MigrationError, "observation evidence changed"
        ):
            legacy.cutover(prepared, observation)

    def test_crash_after_journal_before_fence_replays_exactly(self) -> None:
        prepared = self.prepared()
        original = (self.run / "run.json").read_bytes()
        publish = legacy._publish

        def crash(path: Path, data: bytes, mode: int = 0o600, *, replace: bool = False):
            if path == self.run / "run.json":
                raise RuntimeError("fixture crash before fence")
            publish(path, data, mode, replace=replace)

        with patch.object(legacy, "_publish", side_effect=crash):
            with self.assertRaisesRegex(RuntimeError, "before fence"):
                legacy.cutover(prepared, self.observation(prepared))
        self.assertEqual((self.run / "run.json").read_bytes(), original)
        journal = Path(prepared["prepared"]).parent / "cutover.json"
        prior_journal = journal.read_bytes()
        result = legacy.cutover(prepared, self.observation(prepared))
        self.assertEqual(result["status"], "migrated")
        self.assertEqual(journal.read_bytes(), prior_journal)

    def test_crash_after_fence_before_receipt_does_not_rewrite_fence(self) -> None:
        prepared = self.prepared()
        publish = legacy._publish

        def crash(path: Path, data: bytes, mode: int = 0o600, *, replace: bool = False):
            if path.name == "complete.json":
                raise RuntimeError("fixture crash before receipt")
            publish(path, data, mode, replace=replace)

        with patch.object(legacy, "_publish", side_effect=crash):
            with self.assertRaisesRegex(RuntimeError, "before receipt"):
                legacy.cutover(prepared, self.observation(prepared))
        fenced = self.run / "run.json"
        inode = fenced.stat().st_ino
        self.assertEqual(
            legacy.detect(self.project, self.home)["status"], "migration-required"
        )
        result = legacy.cutover(prepared, self.observation(prepared))
        self.assertEqual(result["status"], "migrated")
        self.assertEqual(fenced.stat().st_ino, inode)
        again = legacy.cutover(prepared, self.observation(prepared))
        self.assertEqual(again, result)
        self.assertEqual(fenced.stat().st_ino, inode)

    def test_interrupted_replay_refuses_drift(self) -> None:
        prepared = self.prepared()
        publish = legacy._publish

        def crash(path: Path, data: bytes, mode: int = 0o600, *, replace: bool = False):
            if path.name == "complete.json":
                raise RuntimeError("fixture crash")
            publish(path, data, mode, replace=replace)

        with patch.object(legacy, "_publish", side_effect=crash):
            with self.assertRaises(RuntimeError):
                legacy.cutover(prepared, self.observation(prepared))
        path = self.run / "run.json"
        value = json.loads(path.read_bytes())
        value["coordinator_session_sha256"] = "0" * 64
        self.write(path, value)
        changed = path.read_bytes()
        with self.assertRaisesRegex(legacy.MigrationError, "record drifted"):
            legacy.cutover(prepared, self.observation(prepared))
        self.assertEqual(path.read_bytes(), changed)

    def test_preparation_cannot_write_inside_original_candidate(self) -> None:
        with self.assertRaisesRegex(legacy.MigrationError, "retained candidate"):
            legacy.prepare(self.manifest, self.candidate / "private-state")
        self.assertFalse((self.candidate / "private-state").exists())

    def test_prepare_never_overwrites_a_previous_preparation(self) -> None:
        prepared = self.prepared()
        before = Path(prepared["prepared"]).read_bytes()
        with self.assertRaisesRegex(legacy.MigrationError, "absence"):
            self.prepared()
        self.assertEqual(Path(prepared["prepared"]).read_bytes(), before)

    def test_missing_delivered_commit_refuses_before_private_publication(self) -> None:
        self.manifest["delivered_commits"][0]["commit"] = "0" * 40
        with self.assertRaisesRegex(legacy.MigrationError, "commit is missing"):
            self.prepared()
        self.assertFalse((self.root / "new-state").exists())

    def test_git_inspection_ignores_inherited_repository_override(self) -> None:
        with patch.dict(
            os.environ,
            {
                "GIT_DIR": str(self.root / "wrong-git-directory"),
                "GIT_CONFIG_COUNT": "invalid-inherited-config",
            },
        ):
            prepared = self.prepared()
        self.assertEqual(prepared["status"], "prepared")

    def test_budget_json_pointer_cannot_reset_original_count(self) -> None:
        source = self.manifest["budgets"][0]["consumed_from"]
        source["pointer"] = "/absent"
        with self.assertRaisesRegex(legacy.MigrationError, "pointer is absent"):
            self.prepared()
        source["pointer"] = "/attempts"
        source["measure"] = "integer"
        with self.assertRaisesRegex(legacy.MigrationError, "nonnegative integer"):
            self.prepared()

    def test_observation_cannot_expire_during_bounded_input_checks(self) -> None:
        prepared = self.prepared()
        observation = self.observation(prepared)
        now = datetime.fromisoformat(observation["observed_at"]).timestamp()
        before = (self.run / "run.json").read_bytes()
        with patch.object(legacy.time, "time", side_effect=[now, now + 301]):
            with self.assertRaisesRegex(legacy.MigrationError, "stale"):
                legacy.cutover(prepared, observation)
        self.assertEqual((self.run / "run.json").read_bytes(), before)
        self.assertFalse((Path(prepared["prepared"]).parent / "cutover.json").exists())

    def test_unexpected_receipt_cannot_trigger_fence_publication(self) -> None:
        prepared = self.prepared()
        self.write(
            Path(prepared["prepared"]).parent / "complete.json", {"unexpected": True}
        )
        before = (self.run / "run.json").read_bytes()
        with self.assertRaisesRegex(legacy.MigrationError, "absence"):
            legacy.cutover(prepared, self.observation(prepared))
        self.assertEqual((self.run / "run.json").read_bytes(), before)

    def test_replay_rejects_a_broader_journal_postimage(self) -> None:
        prepared = self.prepared()
        publish = legacy._publish

        def crash(path: Path, data: bytes, mode: int = 0o600, *, replace: bool = False):
            if path == self.run / "run.json":
                raise RuntimeError("fixture crash")
            publish(path, data, mode, replace=replace)

        with patch.object(legacy, "_publish", side_effect=crash):
            with self.assertRaises(RuntimeError):
                legacy.cutover(prepared, self.observation(prepared))
        journal_path = Path(prepared["prepared"]).parent / "cutover.json"
        journal = json.loads(journal_path.read_bytes())
        after = json.loads(legacy._unpack(journal["after"]))
        after["tasks_complete"] = True
        data = legacy._encode(after)
        journal["after"]["bytes_b64"] = legacy.base64.b64encode(data).decode("ascii")
        journal["after"]["sha256"] = sha(data)
        journal_path.write_bytes(legacy._encode(journal))
        before = (self.run / "run.json").read_bytes()
        with self.assertRaisesRegex(
            legacy.MigrationError, "more than the migration fence"
        ):
            legacy.cutover(prepared, self.observation(prepared))
        self.assertEqual((self.run / "run.json").read_bytes(), before)

    def test_every_replay_retains_its_new_caller_observation(self) -> None:
        prepared = self.prepared()
        first = self.observation(prepared)
        result = legacy.cutover(prepared, first)
        second = self.observation(prepared)
        self.assertEqual(legacy.cutover(prepared, second), result)
        directory = Path(prepared["prepared"]).parent
        observed = [
            json.loads(path.read_bytes())["quiescence"]
            for path in directory.glob("observation-*.json")
        ]
        self.assertIn(first, observed)
        self.assertIn(second, observed)

    def test_matching_project_with_dangling_index_symlink_fails_closed(self) -> None:
        path = self.index / "active-run.json"
        path.unlink()
        path.symlink_to(self.root / "missing")
        with self.assertRaises(legacy.MigrationError):
            legacy.detect(self.project, self.home)

    def test_duplicate_json_keys_refuse_at_prepare(self) -> None:
        path = self.run / "repairs/task.json"
        path.write_bytes(b'{"attempts":[],"attempts":[1],"limit":3}\n')
        self.refreeze(path)
        with self.assertRaisesRegex(legacy.MigrationError, "invalid JSON evidence"):
            self.prepared()

    def test_import_metadata_preserves_budget_and_is_read_only(self) -> None:
        prepared = self.prepared()
        receipt = legacy.cutover(prepared, self.observation(prepared))["receipt"]
        before = {
            path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()
        }
        with (
            patch.object(
                legacy, "_candidates", side_effect=AssertionError("candidate traversal")
            ),
            patch.object(
                legacy, "_delivered", side_effect=AssertionError("Git traversal")
            ),
        ):
            metadata = legacy.import_metadata(receipt, {"new-task": "task"})
        self.assertEqual(metadata["import_attempts"], {"new-task": 2})
        self.assertEqual(metadata["max_attempts"], {"new-task": 3})
        self.assertEqual(metadata["retained_budget_ids"], [])
        self.assertEqual(
            metadata["outstanding_obligations"], self.manifest["obligations"]
        )
        self.assertEqual(
            metadata["incomplete_candidates"], self.manifest["incomplete_candidates"]
        )
        self.assertFalse(metadata["acceptance_credit"])
        self.assertFalse(metadata["budget_reset"])
        self.assertEqual(
            before,
            {
                path: path.read_bytes()
                for path in self.root.rglob("*")
                if path.is_file()
            },
        )

    def test_import_rejects_unknown_duplicate_or_empty_mapping(self) -> None:
        prepared = self.prepared()
        receipt = legacy.cutover(prepared, self.observation(prepared))["receipt"]
        for mapping in ({}, {"one": "unknown"}, {"one": "task", "two": "task"}):
            with self.subTest(mapping=mapping):
                with self.assertRaises(legacy.MigrationError):
                    legacy.import_metadata(receipt, mapping)

    def test_import_rejects_ineligible_budget(self) -> None:
        self.manifest["budgets"][0]["eligible"] = False
        prepared = self.prepared()
        receipt = legacy.cutover(prepared, self.observation(prepared))["receipt"]
        with self.assertRaisesRegex(legacy.MigrationError, "exhausted or ineligible"):
            legacy.import_metadata(receipt, {"new-task": "task"})

    def test_unmapped_budget_remains_explicitly_retained(self) -> None:
        other_path = self.run / "repairs/other.json"
        self.write(other_path, {"consumed": 3, "limit": 3})
        self.manifest["expected_records"].append(self.record(other_path))
        self.manifest["budgets"].append(
            {
                "id": "blocked-issue",
                "consumed": 3,
                "limit": 3,
                "remaining": 0,
                "eligible": False,
                "evidence": [str(other_path)],
                "consumed_from": {
                    "path": str(other_path),
                    "pointer": "/consumed",
                    "measure": "integer",
                },
                "limit_from": {
                    "path": str(other_path),
                    "pointer": "/limit",
                    "measure": "integer",
                },
            }
        )
        prepared = self.prepared()
        receipt = legacy.cutover(prepared, self.observation(prepared))["receipt"]
        metadata = legacy.import_metadata(receipt, {"new-task": "task"})
        self.assertEqual(metadata["retained_budget_ids"], ["blocked-issue"])
        with self.assertRaisesRegex(legacy.MigrationError, "exhausted or ineligible"):
            legacy.import_metadata(receipt, {"new-task": "blocked-issue"})

    def test_original_consumption_cannot_be_aliased_to_two_budget_ids(self) -> None:
        alias = deepcopy(self.manifest["budgets"][0])
        alias["id"] = "same-budget-renamed"
        alias["consumed_from"]["irrelevant"] = "cannot-change-origin"
        self.manifest["budgets"].append(alias)
        with self.assertRaisesRegex(legacy.MigrationError, "multiple budgets"):
            self.prepared()

    def test_import_requires_current_fence_and_retained_launch(self) -> None:
        prepared = self.prepared()
        receipt = legacy.cutover(prepared, self.observation(prepared))["receipt"]
        for name in ("run.json", "continuation/current.json"):
            with self.subTest(name=name):
                path = self.run / name
                before = path.read_bytes()
                path.write_bytes(before + b" ")
                with self.assertRaises(legacy.MigrationError):
                    legacy.import_metadata(receipt, {"new-task": "task"})
                path.write_bytes(before)

    def test_import_rejects_tampered_prepared_or_receipt_bytes(self) -> None:
        prepared = self.prepared()
        receipt = legacy.cutover(prepared, self.observation(prepared))["receipt"]
        for path in (Path(prepared["prepared"]), Path(receipt)):
            with self.subTest(path=path):
                before = path.read_bytes()
                path.write_bytes(before + b" ")
                with self.assertRaises(legacy.MigrationError):
                    legacy.import_metadata(receipt, {"new-task": "task"})
                path.write_bytes(before)


if __name__ == "__main__":
    unittest.main()
