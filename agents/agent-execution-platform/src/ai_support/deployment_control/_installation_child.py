"""Private custody for fixed lifecycle children; no configurable launcher."""

from __future__ import annotations

import os
import selectors
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from ai_support.contracts import strict_json

from .chart_preview import _private_directory


@dataclass(slots=True)
class _Attempt:
    root: Path
    child: subprocess.Popen | None = None


class _ChildCustody:
    _reply_limit = 1024

    def __init__(self, private_directory):
        _private_directory(private_directory)
        self.directory = private_directory
        self._pending: list[_Attempt] = []
        self._lock = threading.Lock()

    @staticmethod
    def _reap(attempt):
        child = attempt.child
        streams_closed = True
        if child is not None:
            try:
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                return False
            for stream in (child.stdin, child.stdout):
                if stream is not None:
                    try:
                        stream.close()
                    except OSError:
                        streams_closed = False
        if not streams_closed:
            return False
        try:
            shutil.rmtree(attempt.root)
        except FileNotFoundError:
            pass
        except OSError:
            return False
        return True

    def close(self):
        if not self._lock.acquire(blocking=False):
            return False
        try:
            self._pending[:] = [item for item in self._pending if not self._reap(item)]
            return not self._pending
        finally:
            self._lock.release()

    @classmethod
    def _receive(cls, child, end, cancel_event):
        output = bytearray()
        with selectors.DefaultSelector() as selector:
            selector.register(child.stdout, selectors.EVENT_READ)
            while True:
                remaining = end - time.monotonic()
                if remaining <= 0 or cancel_event.is_set():
                    raise ValueError("installation_database_cancelled")
                if not selector.select(min(0.1, remaining)):
                    continue
                chunk = os.read(child.stdout.fileno(), cls._reply_limit + 1 - len(output))
                if not chunk:
                    break
                output.extend(chunk)
                if len(output) > cls._reply_limit:
                    raise ValueError("installation_database_reply")
        child.wait(timeout=max(0.001, end - time.monotonic()))
        if child.returncode != 0 or cancel_event.is_set() or time.monotonic() >= end:
            raise ValueError("installation_database_reply")
        return strict_json(bytes(output), max_bytes=cls._reply_limit)
