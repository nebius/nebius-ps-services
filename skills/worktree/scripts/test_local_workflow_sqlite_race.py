"""Bounded real-SQLite privacy regression, using only disposable private state."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from local_workflow import store as store_module


def probe(lifecycle=False):
    """Observe real lstat results during synchronized SQLite connection churn."""
    source = Path(store_module.__file__).read_bytes()
    observations = []
    errors = []
    counts = [0] * 8
    lock = threading.Lock()
    barrier = threading.Barrier(8, timeout=5)
    stopped = threading.Event()
    started = time.monotonic()
    deadline = started + 10
    with tempfile.TemporaryDirectory(prefix="local-workflow-sqlite-race-") as root:
        path = Path(root) / "state.sqlite"
        store = store_module.Store(path)
        store.create_run("race", "implement", root, "Private SQLite race fixture", {
            "tasks": [{"id": f"t{i}", "goal": "Fixture only", "write_paths": [f"p{i}"]}
                      for i in range(8)]}, {})
        assignments = store.reserve_ready("race", 8)
        for task in assignments:
            store.record_launch("race", task["id"], task["attempt"], {"fixture": True},
                                reservation_nonce=task["reservation_nonce"],
                                owner_generation=task["owner_generation"])
        original_lstat = os.lstat
        names = {str(path), str(path) + "-wal", str(path) + "-shm"}

        def observed_lstat(name, *args, **kwargs):
            result = original_lstat(name, *args, **kwargs)
            if os.fspath(name) in names and (
                not stat.S_ISREG(result.st_mode) or result.st_uid != os.getuid()
                or result.st_nlink != 1 or stat.S_IMODE(result.st_mode) & 0o077
            ):
                with lock:
                    if len(observations) < 16:
                        observations.append({
                            "file": Path(name).name, "mode": f"{stat.S_IMODE(result.st_mode):04o}",
                            "links": result.st_nlink, "owned": result.st_uid == os.getuid(),
                            "regular": stat.S_ISREG(result.st_mode),
                        })
            return result

        def worker(index):
            task = assignments[index]
            try:
                if lifecycle:
                    barrier.wait()
                    while time.monotonic() < deadline and not stopped.is_set():
                        if index == 0:
                            # Repeated last-close/create cycles; the other threads
                            # exercise the identical Store pre-connection guard.
                            store.get_run("race")
                        else:
                            store._check_files()
                        counts[index] += 1
                        if index == 0 and counts[index] >= 1000:
                            stopped.set()
                    return
                for sequence in range(400):
                    barrier.wait()
                    if time.monotonic() >= deadline:
                        barrier.abort()
                        return
                    if index % 2:
                        store.heartbeat("race", task["id"], task["attempt"],
                                        {"fixture_sequence": sequence},
                                        reservation_nonce=task["reservation_nonce"],
                                        owner_generation=task["owner_generation"])
                    else:
                        store.get_run("race")
                    counts[index] += 1
                    barrier.wait()
            except threading.BrokenBarrierError:
                return
            except Exception as error:
                with lock:
                    # Inputs are fixture literals; never copy arbitrary SQL or exception text.
                    errors.append({"type": type(error).__name__, "thread": index,
                                   "sqlite_errorcode": getattr(error, "sqlite_errorcode", None)})
                stopped.set()
                barrier.abort()

        with mock.patch.object(store_module.os, "lstat", new=observed_lstat):
            threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=12)
            alive = any(thread.is_alive() for thread in threads)
        if alive:
            raise RuntimeError("fixture workers exceeded bounded join")
        final_modes = {}
        for name in names:
            try:
                item = original_lstat(name)
            except FileNotFoundError:
                continue
            final_modes[Path(name).name] = f"{stat.S_IMODE(item.st_mode):04o}"
    return {"source_sha256": hashlib.sha256(source).hexdigest(),
            "source_unchanged": source == Path(store_module.__file__).read_bytes(),
            "elapsed": time.monotonic() - started, "completed": counts,
            "errors": errors, "invalid_lstat_observations": observations,
            "final_modes": final_modes}


class SQLiteRaceTests(unittest.TestCase):
    def run_probe(self, mode):
        completed = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), mode],
                                   capture_output=True, text=True, timeout=12, check=True)
        result = json.loads(completed.stdout)
        self.assertTrue(result["source_unchanged"], "source changed during bounded fixture")
        self.assertFalse(result["errors"], json.dumps(result, sort_keys=True))
        self.assertTrue(all(count > 0 for count in result["completed"]), result)
        if mode == "--lifecycle":
            self.assertEqual(result["completed"][0], 1000, result)
        self.assertTrue(all(mode == "0600" for mode in result["final_modes"].values()), result)

    def test_eight_thread_reads_and_writes_preserve_privacy(self):
        self.run_probe("--probe")

    def test_last_close_and_privacy_observers_preserve_privacy(self):
        self.run_probe("--lifecycle")

    def test_present_unsafe_sidecars_are_rejected_without_repair(self):
        for kind in ("mode", "hardlink", "symlink"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory(
                    prefix="local-workflow-sqlite-privacy-") as root:
                path = Path(root) / "state.sqlite"
                store = store_module.Store(path)
                sidecar = Path(str(path) + "-shm")
                target = Path(root) / "fixture-target"
                target.write_bytes(b"fixture")
                target.chmod(0o600)
                if kind == "symlink":
                    sidecar.symlink_to(target)
                elif kind == "hardlink":
                    os.link(target, sidecar)
                else:
                    sidecar.write_bytes(b"fixture")
                    sidecar.chmod(0o644)
                before = sidecar.lstat()
                with self.assertRaises(store_module.StoreError):
                    store._check_files()
                after = sidecar.lstat()
                self.assertEqual((before.st_ino, before.st_mode, before.st_nlink),
                                 (after.st_ino, after.st_mode, after.st_nlink))


if __name__ == "__main__":
    if sys.argv[1:] in (["--probe"], ["--lifecycle"]):
        print(json.dumps(probe(lifecycle=sys.argv[1] == "--lifecycle"), sort_keys=True))
    else:
        unittest.main()
