"""Qualification diagnostics preserve product results and disclose no values."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "package_diagnostics", Path(__file__).parents[1] / "systemd/package_diagnostics.py"
)
assert SPEC is not None and SPEC.loader is not None
diagnostics = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(diagnostics)


def invoke(loader, *, traced):
    return subprocess.run(
        [sys.executable, "-B", "-c", diagnostics.loader_code(loader) if traced else loader],
        capture_output=True,
        timeout=10,
    )


def failing_loader(boundary, *, repetitions=1, delivery_failure=False, trace_failure=False):
    source = f"""
from types import SimpleNamespace
def run(args):
    child = SimpleNamespace(returncode=100)
    {'child = type("Broken", (), {"returncode": property(lambda self: 1 / 0)})()' if trace_failure else ""}
    raise RuntimeError('secret exception text')
def apt_indexes():
    run(['apt-get', 'update', 'secret argument'])
def verify_staged():
    raise FileNotFoundError('secret archive path')
def stage():
    if {boundary!r} == 'update': apt_indexes()
    if {boundary!r} == 'download': run(['apt-get', 'download', 'secret package'])
    if {boundary!r} == 'archive': verify_staged()
def stage_payload():
    stage()
    __import__('binascii').a2b_base64('secret invalid wheel content!', strict_mode=True)
"""
    return f"""
import os, sys
exec(compile({source!r}, '<runtime-migration>', 'exec'))
print('original loader invoked once')
{"sys.__stderr__.close()" if delivery_failure else ""}
sys.stderr = open(os.devnull, 'w')
for _ in range({repetitions}):
    try:
        stage_payload()
    except Exception:
        pass
print('{{"status":"failed","stage":"inspect"}}')
raise SystemExit(1)
"""


@pytest.mark.parametrize(
    "boundary,function,phase",
    [
        ("update", "apt_indexes", "apt-update"),
        ("download", "run", "apt-download"),
        ("archive", "verify_staged", None),
        ("wheel", "stage_payload", None),
    ],
)
def test_original_failure_is_preserved_and_staging_boundary_is_observed(boundary, function, phase):
    loader = failing_loader(boundary)
    original, traced = invoke(loader, traced=False), invoke(loader, traced=True)
    assert original.returncode == traced.returncode == 1
    assert original.stdout == traced.stdout
    assert traced.stdout.count(b"original loader invoked once") == 1
    assert b"secret" not in traced.stderr
    events = json.loads(diagnostics.failure_diagnostic(traced.stderr))["events"]
    assert any(event["function"] == function for event in events)
    if phase:
        assert any(event.get("phase") == phase and event.get("exit") == 100 for event in events)


def test_diagnostics_bound_repeated_caught_exceptions_without_changing_success():
    loader = failing_loader("update", repetitions=100).replace("SystemExit(1)", "SystemExit(0)")
    original, traced = invoke(loader, traced=False), invoke(loader, traced=True)
    assert original.returncode == traced.returncode == 0
    assert original.stdout == traced.stdout
    assert len(json.loads(diagnostics.failure_diagnostic(traced.stderr))["events"]) == 16
    assert len(traced.stderr) < 4096


def test_original_source_frame_and_error_envelope_remain_unchanged():
    from nebius_vpngw import ordinary_bootstrap

    source = ordinary_bootstrap.source_frame()
    request = {"action": "stage-package", "manifest": {"runtime_plan": {}}}
    payload = source + json.dumps(request).encode()
    results = [
        subprocess.run(
            [sys.executable, "-B", "-c", loader], input=payload, capture_output=True, timeout=10
        )
        for loader in (
            ordinary_bootstrap.LOADER,
            diagnostics.loader_code(ordinary_bootstrap.LOADER),
        )
    ]
    original, traced = results
    assert original.returncode == traced.returncode == 1
    assert original.stdout == traced.stdout
    assert json.loads(traced.stdout)["error_code"] == "ordinary_transaction_failed"
    events = json.loads(diagnostics.failure_diagnostic(traced.stderr))["events"]
    assert [event["function"] for event in events] == ["stage", "stage_payload"]
    assert ordinary_bootstrap.source_frame() == source


@pytest.mark.parametrize("failure", ["delivery_failure", "trace_failure"])
def test_diagnostic_failure_never_replaces_original_transport_result(failure):
    loader = failing_loader("download", **{failure: True})
    original, traced = invoke(loader, traced=False), invoke(loader, traced=True)
    assert original.returncode == traced.returncode == 1
    assert original.stdout == traced.stdout


@pytest.mark.parametrize(
    "value",
    [
        None,
        {"schema": "other", "events": []},
        {"schema": "package-stage-diagnostic/v1", "events": [{"secret": "canary"}]},
        {"schema": "package-stage-diagnostic/v1", "events": "canary"},
        {"schema": "package-stage-diagnostic/v1", "events": []},
    ],
)
def test_untrusted_stderr_is_never_reflected(value):
    stderr = b"secret raw stderr\nVPNGW_PACKAGE_DIAGNOSTIC=" + json.dumps(value).encode()
    assert diagnostics.failure_diagnostic(stderr) == "unavailable"


FAKE_PACKAGE_TOOLS = {
    "dpkg": """#!/bin/sh
case "$1" in
  --print-architecture) echo amd64 ;;
  --audit)
    count=$(($(cat "$VPNGW_FAKE_STATE/audits" 2>/dev/null || echo 0) + 1))
    # The observer can terminate us at its deadline. Publish the test counter
    # atomically so that a killed writer cannot leave an empty observation.
    echo "$count" > "$VPNGW_FAKE_STATE/audits.next"
    mv "$VPNGW_FAKE_STATE/audits.next" "$VPNGW_FAKE_STATE/audits"
    if [ "$count" -le "$VPNGW_FAKE_BUSY" ]; then
      echo "The following packages have been unpacked but not yet configured:"
      echo " private-agent-package   secret package description"
    fi ;;
esac
""",
    "dpkg-query": "#!/bin/sh\nprintf '%s\\t1.0\\tinstalled\\n' {}\n",
    "apt-get": '#!/bin/sh\ntouch "$VPNGW_FAKE_STATE/apt"\nexit 1\n',
    "apt-cache": '#!/bin/sh\ntouch "$VPNGW_FAKE_STATE/apt"\nexit 1\n',
    "systemctl": "#!/bin/sh\nprintf 'LoadState=not-found\\nUnitFileState=\\nExecStart=\\n'\n",
}

PLAN_LOADER = """
import json, sys, time
m = sys.modules["_vpngw_runtime_migration"]

# Advance the polling delays without shortening the deadline for real dpkg
# subprocesses. Diagnostic tracing and process startup still use elapsed time.
class PollClock:
    skipped = 0.0

    def monotonic(self):
        return time.monotonic() + self.skipped

    def sleep(self, seconds):
        self.skipped += seconds

m.time = PollClock()
m.POLICY = m.Path(sys.argv[1]) / "absent-policy"
try:
    plan = m.plan_current(deadline=time.monotonic() + 600)
except Exception as error:
    print(json.dumps({"error_code": m.observation_code(error)}))
    raise SystemExit(1)
print(json.dumps({"install": plan["install"], "remove": plan["remove"]}))
"""


@pytest.mark.parametrize("busy", [2, 1000])
def test_streamed_runtime_refuses_foreign_dpkg_work_with_typed_code(tmp_path, busy):
    """The exact streamed guest module, real subprocess observation, fake dpkg."""
    import os

    from nebius_vpngw import runtime_migration

    tools = tmp_path / "bin"
    tools.mkdir()
    for name, script in FAKE_PACKAGE_TOOLS.items():
        if name == "dpkg-query":
            script = script.format(" ".join(runtime_migration.REQUIRED))
        (tools / name).write_text(script)
        (tools / name).chmod(0o755)
    environment = {
        **os.environ,
        "PATH": f"{tools}{os.pathsep}{os.environ.get('PATH', '')}",
        "VPNGW_FAKE_STATE": str(tmp_path),
        "VPNGW_FAKE_BUSY": str(busy),
    }
    loader = runtime_migration.streamed_bootstrap() + PLAN_LOADER
    results = []
    for code in (loader, diagnostics.loader_code(loader)):
        (tmp_path / "audits").unlink(missing_ok=True)
        results.append(
            subprocess.run(
                [sys.executable, "-B", "-c", code, str(tmp_path)],
                capture_output=True,
                env=environment,
                timeout=30,
            )
        )
        if busy > 2:
            # Re-sampled within the bound, then refused without planning.
            assert int((tmp_path / "audits").read_text()) > 2
    original, traced = results
    assert original.returncode == traced.returncode == (0 if busy == 2 else 1)
    assert original.stdout == traced.stdout
    assert json.loads(original.stdout) == (
        {"install": {}, "remove": []} if busy == 2 else {"error_code": "package_work_in_progress"}
    )
    assert not (tmp_path / "apt").exists()
    assert b"private-agent" not in original.stdout + traced.stdout + traced.stderr
