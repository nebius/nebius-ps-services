"""Disposable shared-pool tests; no native hosts or live workflow databases."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

from local_workflow.capacity import Capacity, CapacityError, default_path


class CapacityTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="native-capacity-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.path = self.root / "capacity.sqlite"
        self.pool = Capacity(self.path)

    @staticmethod
    def owner(number=0, host="codex", role="worker"):
        return {
            "host": host,
            "role": role,
            "invocation": f"invocation-{number}",
            "artifacts": f"/owned/attempts/{number}/{role}",
        }

    def test_default_path_is_host_neutral_and_explicit_status_is_noncreating(self):
        with patch.dict(
            os.environ,
            {
                "LOCAL_WORKFLOW_STATE_HOME": str(self.root),
                "CODEX_HOME": "/codex",
                "CLAUDE_CONFIG_DIR": "/claude",
            },
        ):
            self.assertEqual(default_path(), self.path)
            codex = Capacity()
            codex.reserve("codex", self.owner())
            with patch.dict(
                os.environ,
                {
                    "CODEX_HOME": "/different-codex",
                    "CLAUDE_CONFIG_DIR": "/different-claude",
                },
            ):
                self.assertEqual(Capacity().lookup("codex"), codex.lookup("codex"))
        absent = self.root / "absent" / "capacity.sqlite"
        with self.assertRaises(CapacityError):
            Capacity(absent, create=False)
        self.assertFalse(absent.parent.exists())
        with patch.dict(os.environ, {"LOCAL_WORKFLOW_STATE_HOME": "relative"}):
            with self.assertRaises(CapacityError):
                Capacity()

    def test_cross_host_race_never_exceeds_eight_and_denial_has_no_lease(self):
        pools = [Capacity(self.path) for _ in range(24)]
        barrier = threading.Barrier(len(pools))

        def reserve(number):
            barrier.wait(timeout=5)
            return pools[number].reserve(
                f"lease-{number}",
                self.owner(number, "codex" if number % 2 else "claude"),
            )

        with ThreadPoolExecutor(max_workers=len(pools)) as workers:
            outcomes = list(workers.map(reserve, range(len(pools))))
        self.assertEqual(sum(value is not None for value in outcomes), 8)
        self.assertEqual(len(self.pool.active()), 8)
        for number, outcome in enumerate(outcomes):
            self.assertEqual(self.pool.lookup(f"lease-{number}"), outcome)
        with self.pool._connection() as connection:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM events").fetchone()[0], 8
            )

    def test_bounded_ceiling_and_all_native_roles_share_one_pool(self):
        owner = self.owner()
        for invalid in (0, 9, True, 1.0, "8", None):
            with self.subTest(limit=invalid), self.assertRaises(CapacityError):
                self.pool.reserve("invalid", owner, invalid)
        first = self.pool.reserve("first", owner, limit=1)
        self.assertIsNone(self.pool.reserve("second", self.owner(1), limit=1))
        self.pool.finish("first", owner, {"quiescent": True})
        self.assertEqual(first["ceiling"], 1)
        for number, role in enumerate(
            ("worker", "reviewer", "planner", "resolver") * 2
        ):
            self.assertIsNotNone(
                self.pool.reserve(
                    f"role-{number}",
                    self.owner(number, "claude" if number % 2 else "codex", role),
                )
            )
        self.assertIsNone(self.pool.reserve("ninth", self.owner(9, role="resolver")))

    def test_unknown_and_reopen_never_release_or_renew_lease(self):
        owner = self.owner()
        original = self.pool.reserve("lease", owner, limit=1)
        for observation in (
            {"quiescent": False, "reason": "owned child running"},
            {"quiescent": None, "reason": "identity unreadable"},
            {"reason": "owner exited"},
        ):
            retained = self.pool.finish("lease", owner, observation)
            self.assertEqual(retained["state"], "unknown")
            self.assertEqual(retained["created_at"], original["created_at"])
            self.pool = Capacity(self.path, create=False)
            self.assertEqual(self.pool.reserve("lease", owner, limit=1), retained)
            self.assertEqual(self.pool.active(), [retained])
            self.assertIsNone(self.pool.reserve("next", self.owner(1), limit=1))
        released = self.pool.finish(
            "lease", owner, {"quiescent": True, "reason": "exact child reaped"}
        )
        self.assertEqual(released["state"], "released")
        self.assertIsNotNone(self.pool.reserve("next", self.owner(1), limit=1))
        with self.pool._connection() as connection:
            history = [
                row[0]
                for row in connection.execute(
                    "SELECT state FROM events WHERE lease_id='lease' ORDER BY seq"
                )
            ]
        self.assertEqual(
            history, ["reserved", "unknown", "unknown", "unknown", "released"]
        )

    def test_reserve_and_finish_replay_are_exact_and_terminal_never_reopens(self):
        owner = self.owner()
        first = self.pool.reserve("lease", owner)
        self.assertEqual(
            self.pool.reserve("lease", dict(reversed(list(owner.items())))), first
        )
        for changed_owner in (
            self.owner(1),
            self.owner(host="claude"),
            self.owner(role="reviewer"),
        ):
            with self.subTest(owner=changed_owner), self.assertRaises(CapacityError):
                self.pool.reserve("lease", changed_owner)
            with self.subTest(owner=changed_owner), self.assertRaises(CapacityError):
                self.pool.finish("lease", changed_owner, {"quiescent": True})
        with self.assertRaises(CapacityError):
            self.pool.reserve("lease", owner, limit=7)
        observation = {"quiescent": True, "reason": "verified no launch at journal cut"}
        released = self.pool.finish("lease", owner, observation)
        self.assertEqual(self.pool.finish("lease", owner, observation), released)
        self.assertEqual(self.pool.reserve("lease", owner), released)
        self.assertEqual(self.pool.active(), [])
        with self.assertRaises(CapacityError):
            self.pool.finish("lease", owner, {"quiescent": False})
        with self.pool._connection() as connection:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM events").fetchone()[0], 2
            )

    def test_truthy_quiescence_and_invalid_identity_never_mutate(self):
        owner = self.owner()
        first = self.pool.reserve("lease", owner)
        for invalid in (1, "true", [], {}):
            with self.subTest(quiescent=invalid), self.assertRaises(CapacityError):
                self.pool.finish("lease", owner, {"quiescent": invalid})
        for invalid in ("", "../escape", "/absolute", "a\0b", 3):
            with self.subTest(lease_id=invalid), self.assertRaises(CapacityError):
                self.pool.reserve(invalid, owner)
        for invalid in (
            {},
            [],
            {"unknown": float("nan")},
            {"tuple": (1, 2)},
            {1: "key"},
            {"long": "x" * 65536},
        ):
            with (
                self.subTest(owner_type=type(invalid)),
                self.assertRaises(CapacityError),
            ):
                self.pool.reserve("new", invalid)
        with self.assertRaises(CapacityError):
            self.pool.finish("absent", owner, {"quiescent": True})
        self.assertEqual(self.pool.active(), [first])

    def test_racing_duplicate_reservations_and_release_publish_once(self):
        owner = self.owner()
        with ThreadPoolExecutor(max_workers=12) as workers:
            reserved = list(
                workers.map(lambda _: self.pool.reserve("same", owner), range(12))
            )
        self.assertTrue(all(value == reserved[0] for value in reserved))
        with ThreadPoolExecutor(max_workers=12) as workers:
            released = list(
                workers.map(
                    lambda _: self.pool.finish("same", owner, {"quiescent": True}),
                    range(12),
                )
            )
        self.assertTrue(all(value == released[0] for value in released))
        with self.pool._connection() as connection:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM events").fetchone()[0], 2
            )

    def test_reserved_model_lifetime_holds_no_sql_write_lock(self):
        lease = self.pool.reserve("model", self.owner())
        # A still-reserved native invocation must not hold a state transaction.
        with sqlite3.connect(self.path, timeout=0, isolation_level=None) as connection:
            connection.execute("BEGIN IMMEDIATE")
            self.assertEqual(
                connection.execute("SELECT state FROM leases").fetchone()[0], "reserved"
            )
            connection.rollback()
        self.assertIsNotNone(
            Capacity(self.path).reserve("other", self.owner(1, "claude"))
        )
        self.assertEqual(self.pool.lookup("model"), lease)

    def test_failed_reservation_publication_rolls_back_occupancy(self):
        with self.pool._connection() as connection:
            connection.execute(
                "CREATE TRIGGER fail_event BEFORE INSERT ON events "
                "BEGIN SELECT RAISE(ABORT,'fixture publication cut'); END"
            )
        with self.assertRaises(CapacityError):
            self.pool.reserve("interrupted", self.owner())
        self.assertIsNone(self.pool.lookup("interrupted"))
        self.assertEqual(self.pool.active(), [])
        with self.pool._connection() as connection:
            connection.execute("DROP TRIGGER fail_event")
        self.assertEqual(
            self.pool.reserve("interrupted", self.owner())["state"], "reserved"
        )

    def test_failed_release_publication_keeps_original_occupancy(self):
        reserved = self.pool.reserve("interrupted", self.owner())
        with self.pool._connection() as connection:
            connection.execute(
                "CREATE TRIGGER fail_event BEFORE INSERT ON events "
                "BEGIN SELECT RAISE(ABORT,'fixture publication cut'); END"
            )
        with self.assertRaises(CapacityError):
            self.pool.finish("interrupted", self.owner(), {"quiescent": True})
        self.assertEqual(self.pool.active(), [reserved])
        with self.pool._connection() as connection:
            connection.execute("DROP TRIGGER fail_event")
        self.assertEqual(
            self.pool.finish("interrupted", self.owner(), {"quiescent": True})["state"],
            "released",
        )

    def test_current_status_uses_index_and_never_reads_history(self):
        with self.pool._transaction() as connection:
            connection.executemany(
                "INSERT INTO leases VALUES(?,?,8,'released',NULL,0,0)",
                [
                    (f"old-{number}", json.dumps(self.owner(number)))
                    for number in range(1000)
                ],
            )
            connection.executemany(
                "INSERT INTO events(lease_id,state,created_at) VALUES(?,'released',0)",
                [(f"old-{number}",) for number in range(1000)],
            )
            plan = connection.execute(
                "EXPLAIN QUERY PLAN SELECT * FROM leases INDEXED BY leases_active "
                "WHERE state != 'released' ORDER BY created_at,lease_id"
            ).fetchall()
        self.assertTrue(any("leases_active" in str(row[3]) for row in plan))
        live = self.pool.reserve("live", self.owner())
        original = self.pool._connection

        @contextmanager
        def history_denied():
            with original() as connection:
                connection.set_authorizer(
                    lambda action, table, *_: sqlite3.SQLITE_DENY
                    if action == sqlite3.SQLITE_READ and table == "events"
                    else sqlite3.SQLITE_OK
                )
                yield connection

        with patch.object(self.pool, "_connection", history_denied):
            self.assertEqual(self.pool.active(), [live])
            self.assertEqual(self.pool.lookup("live"), live)

    def test_symlink_ancestor_file_and_hardlink_are_refused(self):
        link = self.root / "link.sqlite"
        link.symlink_to(self.path)
        with self.assertRaises(CapacityError):
            Capacity(link)
        directory = self.root / "alias"
        directory.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(CapacityError):
            Capacity(directory / "new.sqlite")
        self.assertFalse((self.root / "new.sqlite").exists())
        hardlink = self.root / "hardlink.sqlite"
        os.link(self.path, hardlink)
        with self.assertRaises(CapacityError):
            Capacity(hardlink)
        with self.assertRaises(CapacityError):
            self.pool.active()

    def test_modes_ownership_and_runtime_path_replacement_are_refused(self):
        self.path.chmod(0o644)
        with self.assertRaises(CapacityError):
            self.pool.reserve("unsafe", self.owner())
        self.path.chmod(0o600)
        self.root.chmod(0o755)
        with self.assertRaises(CapacityError):
            Capacity(self.path)
        self.root.chmod(0o700)
        with patch("local_workflow.capacity.os.getuid", return_value=os.getuid() + 1):
            with self.assertRaises(CapacityError):
                Capacity(self.path)
        self.pool.reserve("retained", self.owner())
        original = self.root / "original.sqlite"
        self.path.rename(original)
        self.path.write_bytes(b"")
        self.path.chmod(0o600)
        with self.assertRaisesRegex(CapacityError, "identity changed"):
            self.pool.active()
        self.assertEqual(
            Capacity(original, create=False).lookup("retained")["state"], "reserved"
        )

    def test_unrelated_schema_and_unsafe_sidecar_are_not_adopted(self):
        other = self.root / "other.sqlite"
        with sqlite3.connect(other) as connection:
            connection.execute("CREATE TABLE unrelated(value)")
        other.chmod(0o600)
        with self.assertRaisesRegex(CapacityError, "schema"):
            Capacity(other)
        with sqlite3.connect(other) as connection:
            self.assertEqual(
                connection.execute("PRAGMA application_id").fetchone()[0], 0
            )
            self.assertEqual(
                connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall(),
                [("unrelated",)],
            )
        sidecar = Path(str(self.path) + "-wal")
        sidecar.symlink_to(other)
        with self.assertRaises(CapacityError):
            self.pool.lookup("absent")

    def test_concurrent_initialization_preserves_one_database_and_no_task_ledger(self):
        path = self.root / "new" / "pool.sqlite"
        barrier = threading.Barrier(8)

        def initialize(number):
            barrier.wait(timeout=5)
            return Capacity(path).reserve(f"initial-{number}", self.owner(number))

        with ThreadPoolExecutor(max_workers=8) as workers:
            self.assertEqual(
                sum(value is not None for value in workers.map(initialize, range(8))), 8
            )
        with Capacity(path)._connection() as connection:
            tables = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                )
            }
        self.assertEqual(tables, {"leases", "events"})
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)


if __name__ == "__main__":
    unittest.main()
