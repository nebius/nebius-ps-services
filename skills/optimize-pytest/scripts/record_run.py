"""Record one explicitly selected serial pytest diagnostic in a private temp directory."""

import argparse
from collections import Counter
from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import tempfile


def digest(text):
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


@contextmanager
def private_destination(path):
    """Pin the approved directory and refuse to follow or replace an output."""
    parent = path.parent.resolve(strict=True)
    temp = Path(tempfile.gettempdir()).resolve()
    if (
        parent == temp
        or not parent.is_relative_to(temp)
        or parent.is_relative_to(Path.cwd())
        or path.parent.is_symlink()
    ):
        raise ValueError
    directory = os.open(parent, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(directory)
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError
        try:
            os.stat(path.name, dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise FileExistsError
        yield parent, directory
    finally:
        os.close(directory)


class Recorder:
    def __init__(self, directory):
        self.directory = directory
        self.selected = []
        self.deselected = 0
        self.tests = []
        self.active = None
        self.valid = True
        self.effective_args = None

    def pytest_load_initial_conftests(self, early_config, args):
        import pytest

        # Pytest has prepended config and environment options. A path used
        # as an option value can otherwise mask an inherited positional target.
        if tuple(args) != early_config.invocation_params.args:
            raise pytest.UsageError(
                "recording requires explicit pytest targets and reconstructed options "
                "(clear PYTEST_ADDOPTS and use -o addopts= after inspection)"
            )
        # Other startup hooks can still edit this list before final parsing.
        self.effective_args = args

    def pytest_configure(self, config):
        import pytest

        if self.directory.is_relative_to(config.rootpath.resolve()):
            raise pytest.UsageError(
                "choose a private output directory outside the project"
            )
        if (
            config.getoption("numprocesses", None) not in (None, 0)
            or config.getoption("dist", "no") != "no"
            or config.getoption("tx", [])
        ):
            raise pytest.UsageError("recording requires serial pytest execution")
        source = getattr(config, "args_source", None)
        supplied = config.invocation_params.args
        if (
            getattr(source, "name", None) != "ARGS"
            or not config.args
            or self.effective_args != list(supplied)
            or not Counter(config.args) <= Counter(supplied)
        ):
            raise pytest.UsageError("recording requires explicit pytest targets")

    def pytest_collectreport(self, report):
        if not report.passed:
            self.valid = False

    def pytest_deselected(self, items):
        self.deselected += len(items)

    def pytest_collection_finish(self, session):
        self.selected = [digest(item.nodeid) for item in session.items]

    def pytest_runtest_logstart(self, nodeid):
        if self.active is not None:
            self.valid = False
        self.active = {"id": digest(nodeid), "phases": []}

    def pytest_runtest_logreport(self, report):
        if not self.active or self.active["id"] != digest(report.nodeid):
            self.valid = False
            return
        if (
            report.when not in ("setup", "call", "teardown")
            or report.outcome not in ("passed", "failed", "skipped")
            or type(report.duration) not in (float, int)
            or not math.isfinite(report.duration)
            or report.duration < 0
        ):
            self.valid = False
            return
        phase = {
            "phase": report.when,
            "outcome": report.outcome,
            "seconds": report.duration,
        }
        if hasattr(report, "wasxfail") and (report.skipped or report.passed):
            phase["outcome"] = "xfailed" if report.skipped else "xpassed"
            phase["reason"] = digest(str(report.wasxfail))
        elif report.skipped:
            # Exclude the filename and line number so moving a test is harmless.
            reason = report.longrepr
            phase["reason"] = digest(
                str(reason[-1] if isinstance(reason, tuple) else reason)
            )
        self.active["phases"].append(phase)

    def pytest_runtest_logfinish(self, nodeid):
        if not self.active or self.active["id"] != digest(nodeid):
            self.valid = False
            return
        phases = self.active["phases"]
        expected = ["setup", "teardown"]
        if phases and phases[0]["outcome"] == "passed":
            expected.insert(1, "call")
        if [row["phase"] for row in phases] != expected:
            self.valid = False
        self.tests.append(self.active)
        self.active = None

    def observation(self, status):
        complete = (
            self.valid
            and self.active is None
            and status in (0, 1)
            and bool(self.selected)
            and Counter(self.selected) == Counter(row["id"] for row in self.tests)
        )
        return {
            "schema": "pytest-observation/v1",
            "exit_code": status,
            "complete": complete,
            "selected": self.selected,
            "deselected": self.deselected,
            "shards": {"serial": self.tests},
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument(
        "args",
        nargs=argparse.REMAINDER,
        help="-- <reconstructed pytest options and explicit targets, no inherited addopts>",
    )
    args = parser.parse_args()
    if len(args.args) < 2 or args.args[0] != "--":
        parser.error("supply -- and an explicit pytest selection")
    try:
        with private_destination(args.output) as (parent, directory):
            import pytest

            recorder = Recorder(parent)
            status = int(pytest.main(args.args[1:], plugins=[recorder]))
            if status == int(pytest.ExitCode.USAGE_ERROR):
                return status
            fd = os.open(
                args.output.name,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                0o600,
                dir_fd=directory,
            )
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(recorder.observation(status), stream, allow_nan=False)
        return status
    except ImportError:
        parser.error("use the existing project interpreter with pytest installed")
    except (OSError, ValueError):
        parser.error(
            "cannot create fresh private evidence outside the project under the temporary root"
        )


if __name__ == "__main__":
    # Match python -m pytest without overriding -P, -I or PYTHONSAFEPATH.
    if not sys.flags.isolated and not getattr(sys.flags, "safe_path", False):
        sys.path[0] = os.getcwd()
    raise SystemExit(main())
