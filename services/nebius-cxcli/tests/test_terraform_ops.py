from __future__ import annotations

import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from nebius_cxcli.terraform_ops import (
    _run,
    _stream_json_events,
    _terraform_failure_text_from_events,
    _translate_terraform_failure,
    terraform_apply,
    terraform_init,
    terraform_output_json,
    terraform_output_raw,
    terraform_plan,
    terraform_provider_schema_json,
    terraform_show_json,
    terraform_state_list,
    terraform_state_show,
    terraform_validate,
)


def test_translate_terraform_failure_summarizes_provider_module_name_violation() -> None:
    stderr = """
╷
│ Error: Invalid Attribute Value Match
│
│   with provider["nebius/nebius"],
│   on providers.tf line 2, in provider "nebius":
│    2:   module_name = var.nebius_provider_module_name
│
│ Attribute module_name must be a string of [a-zA-Z0-9_], not more than 16 characters, got: nebius-cxcli-sometest-project-u00k9ahgpr00nt1vh774v2
╵
""".strip()

    message = _translate_terraform_failure(
        cmd=["terraform", "apply", "-input=false"],
        cwd=Path("/tmp/demo"),
        stderr=stderr,
    )

    assert "Nebius provider `module_name` is invalid" in message
    assert "TF_VAR_nebius_provider_module_name" in message
    assert "Terraform diagnostics:" in message


def test_translate_terraform_failure_summarizes_coalesce_module_bug() -> None:
    stderr = """
╷
│ Error: Error in function call
│
│   on .terraform/modules/mk8s/platform-infra/modules/mk8s/locals.tf line 54, in locals:
│   54:   cpu_autoscaling        = coalesce(try(local.cpu_overrides.autoscaling, null), null)
│     ├────────────────
│     │ while calling coalesce(vals...)
│     │ local.cpu_overrides is empty map of dynamic
│
│ Call to function "coalesce" failed: no non-null, non-empty-string arguments.
╵
""".strip()

    message = _translate_terraform_failure(
        cmd=["terraform", "apply", "-input=false"],
        cwd=Path("/tmp/demo"),
        stderr=stderr,
    )

    assert "Terraform source module expression failed" in message
    assert ".terraform/modules/mk8s/platform-infra/modules/mk8s/locals.tf:54" in message
    assert "coalesce(..., null)" in message


def test_translate_terraform_failure_preserves_unclassified_module_diagnostics() -> None:
    stderr = """
╷
│ Error: Invalid function argument
│
│   on .terraform/modules/custom-demo/main.tf line 12, in resource "example" "this":
│   12:   name = trimspace(var.name)
│
│ Invalid value for "str" parameter: argument must not be null.
╵
""".strip()

    message = _translate_terraform_failure(
        cmd=["terraform", "plan", "-input=false"],
        cwd=Path("/tmp/demo"),
        stderr=stderr,
    )

    assert stderr in message
    assert "validate and fix" not in message
    assert "terraform validate" not in message


@pytest.mark.parametrize("colored", [False, True])
@pytest.mark.parametrize("boxed", [False, True])
def test_translate_terraform_failure_explains_token_exchange_dns_failure(
    colored: bool, boxed: bool
) -> None:
    stderr = """Error: resource reading failed

  on .terraform/modules/demo/main.tf line 1, in resource "example" "this":
   1: resource "example" "this" {

resource reading failed: service get: get auth data on the client: exchange
token: rpc error: code = Unavailable desc = connection error: desc =
"transport: Error while dialing: dial tcp: lookup
tokens.example.invalid: no such host"
""".strip()
    if boxed:
        stderr = "╷\n" + "\n".join(f"│ {line}" for line in stderr.splitlines()) + "\n╵"
    if colored:
        stderr = "\x1b[31m" + stderr.replace("Error:", "Error:\x1b[0m\x1b[1m") + "\x1b[0m"

    message = _translate_terraform_failure(
        cmd=["terraform", "plan", "-input=false"], cwd=Path("/tmp/demo"), stderr=stderr
    )

    assert "DNS resolution failed during provider token exchange" in message
    assert "Check DNS and network connectivity" in message
    assert "rerun the same command" in message
    assert "tokens.example.invalid: no such host" in message
    assert ".terraform/modules/demo/main.tf" in message
    assert "terraform validate" not in message
    assert "validate and fix" not in message
    assert "\x1b" not in message
    assert "[31m" not in message
    assert "[0m" not in message


@pytest.mark.parametrize(
    "detail",
    [
        "exchange token: rpc error: code = Unauthenticated desc = invalid credentials",
        "service get: rpc error: code = PermissionDenied desc = access denied",
        "exchange token: rpc error: code = Unavailable desc = connection reset by peer",
    ],
)
def test_translate_terraform_failure_does_not_infer_dns_or_module_defect(detail: str) -> None:
    stderr = (
        "Error: resource reading failed\n"
        '  on .terraform/modules/demo/main.tf line 1, in resource "example" "this":\n' + detail
    )

    message = _translate_terraform_failure(
        cmd=["terraform", "plan"], cwd=Path("/tmp/demo"), stderr=stderr
    )

    assert detail in message
    assert "DNS resolution failed" not in message
    assert "validate and fix" not in message


def test_translate_terraform_failure_preserves_independent_json_event_causes() -> None:
    events = [
        {
            "type": "diagnostic",
            "diagnostic": {
                "severity": "error",
                "summary": "resource reading failed",
                "detail": "exchange token: dial tcp: lookup tokens.example.invalid: no such host",
            },
        },
        {
            "type": "diagnostic",
            "diagnostic": {
                "severity": "error",
                "summary": "Error in function call",
                "detail": 'Call to function "coalesce" failed: no non-null, non-empty-string arguments.',
                "range": {"filename": ".terraform/modules/demo/locals.tf", "start": {"line": 5}},
            },
        },
    ]

    message = _translate_terraform_failure(
        cmd=["terraform", "apply", "-json"],
        cwd=Path("/tmp/demo"),
        stderr=_terraform_failure_text_from_events(events),
    )

    assert "DNS resolution failed during provider token exchange" in message
    assert "Terraform source module expression failed" in message
    assert ".terraform/modules/demo/locals.tf:5" in message


def test_translate_terraform_failure_removes_ansi_from_unknown_diagnostics() -> None:
    message = _translate_terraform_failure(
        cmd=["terraform", "plan"],
        cwd=Path("/tmp/demo"),
        stderr="\x1b[31mError: \x1b[1munknown failure\x1b[0m",
    )

    assert message.endswith("Error: unknown failure")
    assert "\x1b" not in message


def test_translate_terraform_failure_explains_missing_mk8s_cluster_output_contract() -> None:
    stderr = """
╷
│ Error: Unsupported attribute
│
│   on outputs.tf line 2, in output "mk8s_cluster_id":
│    2:   value       = module.mk8s.cluster_id
│     ├────────────────
│     │ module.mk8s is object with no attributes
│
│ This object does not have an attribute named "cluster_id".
╵
""".strip()

    message = _translate_terraform_failure(
        cmd=["terraform", "validate", "-no-color"],
        cwd=Path("/tmp/demo"),
        stderr=stderr,
    )

    assert "Rendered Terraform root expects child module output `cluster_id`" in message
    assert "component with built-in cluster handoff" in message


def test_translate_terraform_failure_explains_remote_state_lockfile_issue() -> None:
    stderr = """
╷
│ Error: Error acquiring the state lock
│
│ Error message: operation error S3: PutObject, https response error StatusCode: 412, RequestID: demo, HostID: , api error KeyAlreadyExists: Object already exists in the bucket, but If-None-Match header was sent
│ Lock Info:
│   ID:        677941a2-e814-9532-927f-6f6b9754f00a
│   Path:      tfstate-demo-project/terraform.tfstate
│   Operation: OperationTypeApply
│   Who:       rezab@example
│   Version:   1.15.5
│   Created:   2026-03-19 02:04:39.873262 +0000 UTC
│   Info:
│
│
│ Terraform acquires a state lock to protect the state from being written
│ by multiple users at the same time. Please resolve the issue above and try
│ again.
╵
""".strip()

    message = _translate_terraform_failure(
        cmd=["terraform", "apply", "-input=false"],
        cwd=Path("/tmp/demo"),
        stderr=stderr,
    )

    assert "did not create or change any resources" in message
    assert "stale lockfile" in message
    assert "bucket `tfstate-demo-project`, object `terraform.tfstate.tflock`" in message
    assert "owner `rezab@example`" in message
    assert "Terraform diagnostics:" in message


def test_translate_terraform_failure_explains_nebius_operation_poll_conflict() -> None:
    stderr = """
╷
│ Error: resource creation failed
│
│   on .terraform/modules/cluster1/main.tf line 89, in resource "nebius_mk8s_v1_node_group" "gpu":
│   89: resource "nebius_mk8s_v1_node_group" "gpu" {
│
│ resource creation failed: operation wait: can't get operation: rpc error: code = Unknown desc = unexpected HTTP status code received from server: 409 (Conflict); transport: received unexpected content-type "text/plain; charset=UTF-8"
╵
""".strip()

    message = _translate_terraform_failure(
        cmd=["terraform", "apply", "-input=false"],
        cwd=Path("/tmp/demo"),
        stderr=stderr,
    )

    assert "provider lost the operation polling request with a 409 Conflict" in message
    assert "rerun deploy" in message
    assert "Terraform diagnostics:" in message


def test_terraform_failure_text_from_json_events_formats_location_and_detail() -> None:
    events = [
        {
            "type": "diagnostic",
            "diagnostic": {
                "severity": "error",
                "summary": "Error in function call",
                "detail": 'Call to function "coalesce" failed: no non-null, non-empty-string arguments.',
                "range": {"filename": "main.tf", "start": {"line": 5}},
                "snippet": {
                    "context": "locals",
                    "code": "  bad = coalesce(null, null)",
                },
            },
        }
    ]

    rendered = _terraform_failure_text_from_events(events)

    assert "Error: Error in function call" in rendered
    assert "on main.tf line 5, in locals:" in rendered
    assert 'Call to function "coalesce" failed' in rendered


def test_run_forwards_successful_stdout_and_stderr(monkeypatch, capsys) -> None:
    monkeypatch.setattr(
        "nebius_cxcli.terraform_ops.subprocess.run",
        lambda *args, **kwargs: SimpleNamespace(stdout="plan ok\n", stderr="warning\n"),
    )

    _run(["terraform", "plan"], cwd=Path("/tmp/demo"), timeout=1)

    captured = capsys.readouterr()
    assert captured.out == "plan ok\n"
    assert captured.err == "warning\n"


def test_terraform_init_can_disable_backend(tmp_path: Path, monkeypatch) -> None:
    calls: list[tuple[Any, ...]] = []
    infra_dir = tmp_path / "infra"
    infra_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr("nebius_cxcli.terraform_ops._require_terraform", lambda: "terraform")
    monkeypatch.setattr(
        "nebius_cxcli.terraform_ops._run",
        lambda cmd, *, cwd, timeout, extra_env=None: calls.append(("run", tuple(cmd))),
    )

    terraform_init(infra_dir, backend=False)

    assert calls == [("run", ("terraform", "init", "-input=false", "-no-color", "-backend=false"))]


def test_terraform_validate_can_skip_init(monkeypatch) -> None:
    calls: list[tuple[Any, ...]] = []

    monkeypatch.setattr("nebius_cxcli.terraform_ops._require_terraform", lambda: "terraform")
    monkeypatch.setattr(
        "nebius_cxcli.terraform_ops.terraform_init",
        lambda infra_dir, *, extra_env=None: calls.append(("init", infra_dir)),
    )
    monkeypatch.setattr(
        "nebius_cxcli.terraform_ops._run",
        lambda cmd, *, cwd, timeout, extra_env=None: calls.append(("run", tuple(cmd))),
    )

    terraform_validate(Path("/tmp/demo"), initialize=False)

    assert calls == [("run", ("terraform", "validate", "-no-color"))]


def test_terraform_output_raw_initializes_backend_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[Any, ...]] = []
    infra_dir = tmp_path / "infra"
    infra_dir.mkdir(parents=True, exist_ok=True)
    extra_env = {"TF_VAR_demo": "value"}

    monkeypatch.setattr("nebius_cxcli.terraform_ops._require_terraform", lambda: "terraform")
    monkeypatch.setattr(
        "nebius_cxcli.terraform_ops.terraform_init",
        lambda cwd, *, extra_env=None, backend=True: calls.append(
            ("init", (cwd, extra_env, backend))
        ),
    )
    monkeypatch.setattr(
        "nebius_cxcli.terraform_ops._run_capture",
        lambda cmd, *, cwd, timeout, extra_env=None: (
            calls.append(("run_capture", (tuple(cmd), cwd, timeout, extra_env)))
            or ("cluster-123", "")
        ),
    )

    assert terraform_output_raw(infra_dir, "mk8s_cluster_id", extra_env=extra_env) == "cluster-123"
    assert calls == [
        ("init", (infra_dir, extra_env, True)),
        (
            "run_capture",
            (("terraform", "output", "-raw", "mk8s_cluster_id"), infra_dir, 120, extra_env),
        ),
    ]


def test_terraform_output_json_can_skip_init(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[Any, ...]] = []
    infra_dir = tmp_path / "infra"
    infra_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr("nebius_cxcli.terraform_ops._require_terraform", lambda: "terraform")
    monkeypatch.setattr(
        "nebius_cxcli.terraform_ops.terraform_init",
        lambda cwd, *, extra_env=None, backend=True: calls.append(
            ("init", (cwd, extra_env, backend))
        ),
    )
    monkeypatch.setattr(
        "nebius_cxcli.terraform_ops._run_capture",
        lambda cmd, *, cwd, timeout, extra_env=None: (
            calls.append(("run_capture", (tuple(cmd), cwd, timeout, extra_env)))
            or ('{"mk8s_cluster_id":{"value":"cluster-123"}}', "")
        ),
    )

    assert terraform_output_json(infra_dir, initialize=False) == {
        "mk8s_cluster_id": {"value": "cluster-123"}
    }
    assert calls == [
        ("run_capture", (("terraform", "output", "-json"), infra_dir, 120, None)),
    ]


def test_terraform_show_json_can_skip_init(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[Any, ...]] = []
    infra_dir = tmp_path / "infra"
    infra_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr("nebius_cxcli.terraform_ops._require_terraform", lambda: "terraform")
    monkeypatch.setattr(
        "nebius_cxcli.terraform_ops.terraform_init",
        lambda cwd, *, extra_env=None, backend=True: calls.append(
            ("init", (cwd, extra_env, backend))
        ),
    )
    monkeypatch.setattr(
        "nebius_cxcli.terraform_ops._run_capture",
        lambda cmd, *, cwd, timeout, extra_env=None: (
            calls.append(("run_capture", (tuple(cmd), cwd, timeout, extra_env)))
            or ('{"values":{"root_module":{"resources":[]}}}', "")
        ),
    )

    assert terraform_show_json(infra_dir, initialize=False) == {
        "values": {"root_module": {"resources": []}}
    }
    assert calls == [
        ("run_capture", (("terraform", "show", "-json"), infra_dir, 120, None)),
    ]


def test_terraform_show_json_reads_saved_plan_inside_infra(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[Any, ...]] = []
    infra_dir = tmp_path / "infra"
    infra_dir.mkdir(parents=True)
    plan_file = infra_dir / "install.tfplan"
    plan_file.write_bytes(b"plan")
    plan_file.chmod(0o600)
    monkeypatch.setattr("nebius_cxcli.terraform_ops._require_terraform", lambda: "terraform")
    monkeypatch.setattr(
        "nebius_cxcli.terraform_ops._run_capture",
        lambda cmd, *, cwd, timeout, extra_env=None: (
            calls.append(("run_capture", (tuple(cmd), cwd, timeout, extra_env)))
            or ('{"resource_changes":[]}', "")
        ),
    )

    assert terraform_show_json(
        infra_dir,
        initialize=False,
        plan_file=plan_file,
    ) == {"resource_changes": []}
    assert calls == [
        (
            "run_capture",
            (("terraform", "show", "-json", "install.tfplan"), infra_dir, 120, None),
        )
    ]


def test_terraform_state_list_returns_empty_tuple_when_state_is_absent(monkeypatch) -> None:
    monkeypatch.setattr("nebius_cxcli.terraform_ops._require_terraform", lambda: "terraform")

    def _fake_run(*args, **kwargs):
        raise subprocess.CalledProcessError(
            1,
            ["terraform", "state", "list"],
            output="",
            stderr="No state file was found!\n",
        )

    import subprocess

    monkeypatch.setattr("nebius_cxcli.terraform_ops.subprocess.run", _fake_run)

    assert terraform_state_list(Path("/tmp/demo"), initialize=False) == ()


def test_terraform_state_show_renders_named_address(monkeypatch) -> None:
    monkeypatch.setattr("nebius_cxcli.terraform_ops._require_terraform", lambda: "terraform")
    monkeypatch.setattr(
        "nebius_cxcli.terraform_ops._run_capture",
        lambda cmd, *, cwd, timeout, extra_env=None: ('name = "cluster-a"\n', ""),
    )

    rendered = terraform_state_show(
        Path("/tmp/demo"),
        "module.mk8s.nebius_mk8s_v1_cluster.this",
        initialize=False,
    )

    assert 'name = "cluster-a"' in rendered


def test_terraform_plan_and_apply_can_skip_init(monkeypatch) -> None:
    calls: list[tuple[Any, ...]] = []

    monkeypatch.setattr("nebius_cxcli.terraform_ops._require_terraform", lambda: "terraform")
    monkeypatch.setattr(
        "nebius_cxcli.terraform_ops.terraform_init",
        lambda infra_dir, *, extra_env=None: calls.append(("init", infra_dir)),
    )
    monkeypatch.setattr(
        "nebius_cxcli.terraform_ops._run",
        lambda cmd, *, cwd, timeout, extra_env=None: calls.append(("run", tuple(cmd))),
    )

    terraform_plan(Path("/tmp/demo"), initialize=False)
    terraform_apply(Path("/tmp/demo"), initialize=False)

    assert calls == [
        ("run", ("terraform", "plan", "-input=false", "-lock-timeout=5m")),
        ("run", ("terraform", "apply", "-input=false", "-auto-approve", "-lock-timeout=5m")),
    ]


def test_terraform_destroy_plan_is_target_scoped_and_saved(monkeypatch, tmp_path: Path) -> None:
    calls: list[tuple[str, ...]] = []
    plan_file = tmp_path / ".destroy-cluster-a.tfplan"
    monkeypatch.setattr("nebius_cxcli.terraform_ops._require_terraform", lambda: "terraform")
    monkeypatch.setattr(
        "nebius_cxcli.terraform_ops._run",
        lambda cmd, *, cwd, timeout, extra_env=None: calls.append(tuple(cmd)),
    )

    terraform_plan(
        tmp_path,
        initialize=False,
        plan_file=plan_file,
        destroy=True,
        targets=("module.cluster_a", "nebius_iam_v1_group.cluster_a[0]"),
    )

    assert calls == [
        (
            "terraform",
            "plan",
            "-input=false",
            "-lock-timeout=5m",
            "-destroy",
            "-target=module.cluster_a",
            "-target=nebius_iam_v1_group.cluster_a[0]",
            f"-out={plan_file}",
        )
    ]


@pytest.mark.parametrize("target", ("", "-destroy", "module.cluster a"))
def test_terraform_plan_rejects_unsafe_target_address(
    monkeypatch, tmp_path: Path, target: str
) -> None:
    monkeypatch.setattr("nebius_cxcli.terraform_ops._require_terraform", lambda: "terraform")

    with pytest.raises(ValueError, match="target address is invalid"):
        terraform_plan(tmp_path, initialize=False, targets=(target,))


def test_terraform_plan_quiet_captures_output_without_printing(monkeypatch) -> None:
    calls: list[tuple[Any, ...]] = []

    monkeypatch.setattr("nebius_cxcli.terraform_ops._require_terraform", lambda: "terraform")
    monkeypatch.setattr(
        "nebius_cxcli.terraform_ops._run",
        lambda *args, **kwargs: calls.append(("run", args, kwargs)),
    )
    monkeypatch.setattr(
        "nebius_cxcli.terraform_ops._run_capture",
        lambda cmd, *, cwd, timeout, extra_env=None: (
            calls.append(("capture", tuple(cmd), cwd, timeout, extra_env)) or ("plan", "")
        ),
    )

    terraform_plan(Path("/tmp/demo"), initialize=False, quiet=True)

    assert calls == [
        (
            "capture",
            ("terraform", "plan", "-input=false", "-lock-timeout=5m"),
            Path("/tmp/demo"),
            1800,
            None,
        )
    ]


@pytest.mark.parametrize("command", ["init", "plan", "show"])
def test_quiet_terraform_reads_capture_all_output_including_implicit_init(
    tmp_path, monkeypatch, capsys, command
):
    from nebius_cxcli import terraform_ops

    seen = []
    monkeypatch.setattr(terraform_ops, "_require_terraform", lambda: "terraform")

    def capture(cmd, **kwargs):
        seen.append(cmd[1])
        return (
            '{"values": {}}' if cmd[1] == "show" else "RAW_RESOURCE_VALUES",
            "RAW_WARNING_VALUES",
        )

    monkeypatch.setattr(terraform_ops, "_run_capture", capture)
    getattr(terraform_ops, "terraform_" + ("show_json" if command == "show" else command))(
        tmp_path, quiet=True
    )
    assert seen == (["init"] if command == "init" else ["init", command])
    captured = capsys.readouterr()
    assert captured.out == captured.err == ""


def test_terraform_saved_plan_is_created_and_applied_without_replanning(
    monkeypatch, tmp_path: Path
) -> None:
    calls: list[tuple[str, ...]] = []
    plan_file = tmp_path / ".soperator-install.tfplan"
    plan_file.write_bytes(b"immutable plan")
    plan_file.chmod(0o600)

    monkeypatch.setattr("nebius_cxcli.terraform_ops._require_terraform", lambda: "terraform")
    monkeypatch.setattr(
        "nebius_cxcli.terraform_ops._run",
        lambda cmd, *, cwd, timeout, extra_env=None: calls.append(tuple(cmd)),
    )

    terraform_plan(tmp_path, initialize=False, plan_file=plan_file)
    terraform_apply(tmp_path, initialize=False, plan_file=plan_file)

    assert calls == [
        (
            "terraform",
            "plan",
            "-input=false",
            "-lock-timeout=5m",
            f"-out={plan_file}",
        ),
        (
            "terraform",
            "apply",
            "-input=false",
            "-lock-timeout=5m",
            str(plan_file),
        ),
    ]
    assert plan_file.stat().st_mode & 0o777 == 0o600


def test_terraform_saved_plan_rejects_symlink_and_broad_mode(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("nebius_cxcli.terraform_ops._require_terraform", lambda: "terraform")
    target = tmp_path / "target.tfplan"
    target.write_bytes(b"target")
    target.chmod(0o600)
    symlink = tmp_path / "symlink.tfplan"
    symlink.symlink_to(target)

    with pytest.raises(ValueError, match="owner-only"):
        terraform_apply(tmp_path, initialize=False, plan_file=symlink)

    broad = tmp_path / "broad.tfplan"
    broad.write_bytes(b"plan")
    broad.chmod(0o644)
    with pytest.raises(ValueError, match="owner-only"):
        terraform_apply(tmp_path, initialize=False, plan_file=broad)


def test_terraform_apply_rejects_plan_digest_drift_before_subprocess(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    plan = tmp_path / "approved.tfplan"
    plan.write_bytes(b"tampered")
    plan.chmod(0o600)
    monkeypatch.setattr("nebius_cxcli.terraform_ops._require_terraform", lambda: "terraform")
    monkeypatch.setattr(
        "nebius_cxcli.terraform_ops._run",
        lambda *_args, **_kwargs: pytest.fail("Terraform must not run for a drifted plan"),
    )

    with pytest.raises(RuntimeError, match="approved receipt digest"):
        terraform_apply(
            tmp_path,
            initialize=False,
            plan_file=plan,
            expected_plan_sha256="sha256:" + "0" * 64,
        )


def test_terraform_saved_plan_cannot_escape_rendered_root(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr("nebius_cxcli.terraform_ops._require_terraform", lambda: "terraform")
    with pytest.raises(ValueError, match="inside the rendered infra directory"):
        terraform_plan(
            tmp_path / "infra",
            initialize=False,
            plan_file=tmp_path / "outside.tfplan",
        )


def test_stream_json_events_aborts_early_when_abort_check_requests_it(
    monkeypatch, tmp_path: Path
) -> None:
    release_streams = threading.Event()

    class _BlockingStream:
        def __init__(self) -> None:
            self._done = False

        def readline(self) -> str:
            if self._done:
                return ""
            release_streams.wait()
            self._done = True
            return ""

        def close(self) -> None:
            return

    class _FakeProcess:
        def __init__(self) -> None:
            self.stdout = _BlockingStream()
            self.stderr = _BlockingStream()
            self.terminated = False
            self.killed = False

        def terminate(self) -> None:
            self.terminated = True
            release_streams.set()

        def kill(self) -> None:
            self.killed = True
            release_streams.set()

        def poll(self) -> int | None:
            return None if not (self.terminated or self.killed) else 1

        def wait(self, timeout=None) -> int:
            return 1

    process = _FakeProcess()

    monkeypatch.setattr(
        "nebius_cxcli.terraform_ops.subprocess.Popen",
        lambda *args, **kwargs: process,
    )

    with pytest.raises(RuntimeError, match="aborted early"):
        _stream_json_events(
            ["terraform", "apply", "-json"],
            cwd=tmp_path,
            timeout=10,
            abort_check=lambda: "Nebius API reported a terminal deployment error: demo",
        )

    assert process.terminated is True


def test_stream_json_events_times_out_after_streams_close_when_process_stays_alive(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    class _ClosedStream:
        def readline(self) -> str:
            return ""

        def close(self) -> None:
            return

    class _FakeProcess:
        def __init__(self) -> None:
            self.stdout = _ClosedStream()
            self.stderr = _ClosedStream()
            self.killed = False

        def kill(self) -> None:
            self.killed = True

        def poll(self) -> int | None:
            return None

        def wait(self, timeout=None) -> int:
            if self.killed:
                return 1
            raise subprocess.TimeoutExpired(["terraform"], timeout)

    process = _FakeProcess()
    monkeypatch.setattr(
        "nebius_cxcli.terraform_ops.subprocess.Popen",
        lambda *args, **kwargs: process,
    )

    with pytest.raises(RuntimeError, match="timed out"):
        _stream_json_events(
            ["terraform", "apply", "-json"],
            cwd=tmp_path,
            timeout=0.01,
        )

    assert process.killed is True


def test_terraform_apply_passes_abort_check_to_streaming_runner(monkeypatch) -> None:
    calls: dict[str, Any] = {}

    def abort_check() -> None:
        return None

    monkeypatch.setattr("nebius_cxcli.terraform_ops._require_terraform", lambda: "terraform")
    monkeypatch.setattr(
        "nebius_cxcli.terraform_ops.terraform_init",
        lambda infra_dir, *, extra_env=None: calls.update({"init": infra_dir}),
    )

    def _fake_stream_json_events(
        cmd,
        *,
        cwd,
        timeout,
        extra_env=None,
        event_callback=None,
        abort_check=None,
    ) -> None:
        calls.update(
            {
                "cmd": tuple(cmd),
                "cwd": cwd,
                "timeout": timeout,
                "event_callback": event_callback,
                "abort_check": abort_check,
            }
        )

    monkeypatch.setattr(
        "nebius_cxcli.terraform_ops._stream_json_events",
        _fake_stream_json_events,
    )

    terraform_apply(
        Path("/tmp/demo"),
        event_callback=lambda event: None,
        abort_check=abort_check,
    )

    assert calls["cmd"] == (
        "terraform",
        "apply",
        "-json",
        "-input=false",
        "-auto-approve",
        "-lock-timeout=5m",
    )
    assert calls["abort_check"] is abort_check


@pytest.mark.parametrize("streaming", [False, True])
def test_terraform_apply_checks_abort_after_init_before_launch(monkeypatch, tmp_path, streaming):
    held = True

    def initialize(*args, **kwargs):
        nonlocal held
        held = False

    monkeypatch.setattr("nebius_cxcli.terraform_ops._require_terraform", lambda: "terraform")
    monkeypatch.setattr("nebius_cxcli.terraform_ops.terraform_init", initialize)
    for name in ("_run", "_stream_json_events"):
        monkeypatch.setattr(
            f"nebius_cxcli.terraform_ops.{name}",
            lambda *a, **kw: pytest.fail("Terraform launched after fence loss"),
        )
    with pytest.raises(RuntimeError, match="aborted before launch: fence lost"):
        terraform_apply(
            tmp_path,
            event_callback=(lambda _: None) if streaming else None,
            abort_check=lambda: None if held else "fence lost",
        )


def test_terraform_destroy_passes_abort_check_to_streaming_runner(monkeypatch) -> None:
    monkeypatch.setattr(
        "nebius_cxcli.terraform_ops.terraform_show_json", lambda *a, **k: {"values": {}}
    )
    calls: dict[str, Any] = {}

    def abort_check() -> None:
        return None

    monkeypatch.setattr("nebius_cxcli.terraform_ops._require_terraform", lambda: "terraform")
    monkeypatch.setattr(
        "nebius_cxcli.terraform_ops.terraform_init",
        lambda infra_dir, *, extra_env=None: calls.update({"init": infra_dir}),
    )

    def _fake_stream_json_events(
        cmd,
        *,
        cwd,
        timeout,
        extra_env=None,
        event_callback=None,
        abort_check=None,
    ) -> None:
        calls.update(
            {
                "cmd": tuple(cmd),
                "cwd": cwd,
                "timeout": timeout,
                "event_callback": event_callback,
                "abort_check": abort_check,
            }
        )

    monkeypatch.setattr(
        "nebius_cxcli.terraform_ops._stream_json_events",
        _fake_stream_json_events,
    )

    from nebius_cxcli.terraform_ops import terraform_destroy

    terraform_destroy(
        Path("/tmp/demo"),
        event_callback=lambda event: None,
        abort_check=abort_check,
    )

    assert calls["cmd"] == (
        "terraform",
        "destroy",
        "-json",
        "-input=false",
        "-auto-approve",
        "-lock-timeout=5m",
    )
    assert calls["abort_check"] is abort_check


@pytest.mark.parametrize(
    "payload",
    ["invalid", "[]", '{"format_version":"2.0","provider_schemas":{}}', '{"format_version":"1.0"}'],
)
def test_provider_schema_rejects_invalid_formats(monkeypatch, tmp_path, payload):
    monkeypatch.setattr("nebius_cxcli.terraform_ops._require_terraform", lambda: "terraform")
    monkeypatch.setattr("nebius_cxcli.terraform_ops._run_capture", lambda *_a, **_kw: (payload, ""))
    with pytest.raises(RuntimeError, match="schema"):
        terraform_provider_schema_json(tmp_path)


def test_provider_schema_uses_installed_provider_and_runtime_env(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr("nebius_cxcli.terraform_ops._require_terraform", lambda: "terraform")

    def capture(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return '{"format_version":"1.1","provider_schemas":{}}', ""

    monkeypatch.setattr("nebius_cxcli.terraform_ops._run_capture", capture)
    assert terraform_provider_schema_json(tmp_path, extra_env={"EXAMPLE": "value"}) == {
        "format_version": "1.1",
        "provider_schemas": {},
    }
    assert calls == [
        (
            ["terraform", "providers", "schema", "-json"],
            {
                "cwd": tmp_path,
                "timeout": 120,
                "extra_env": {"EXAMPLE": "value"},
            },
        )
    ]


def test_diagnostic_replacements_are_separate_arguments_and_never_destroy(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr("nebius_cxcli.terraform_ops._require_terraform", lambda: "terraform")
    monkeypatch.setattr("nebius_cxcli.terraform_ops._run", lambda cmd, **kw: calls.append(cmd))
    addresses = ('module.cluster.account["system"]', 'module.cluster.account["worker"]')
    terraform_plan(tmp_path, initialize=False, replace_addresses=addresses)
    assert [arg for arg in calls[0] if arg.startswith("-replace=")] == [
        "-replace=" + address for address in addresses
    ]
    with pytest.raises(ValueError):
        terraform_plan(tmp_path, initialize=False, replace_addresses=addresses, destroy=True)
    assert len(calls) == 1


@pytest.mark.parametrize("failure", [None, "reason", "exception"])
def test_stream_drains_burst_without_per_line_remote_checks_and_checks_final_authority(
    monkeypatch, tmp_path, failure
):
    import io
    import json

    from nebius_cxcli import terraform_ops

    now = [0.0]
    received, checks, stopped = [], [], []
    process = SimpleNamespace(
        stdout=io.StringIO(
            "".join(json.dumps({"type": "apply_start", "index": i}) + "\n" for i in range(100))
        ),
        stderr=io.StringIO(),
        wait=lambda timeout=None: 0,
        poll=lambda: 0,
        terminate=lambda: stopped.append(True),
    )
    monkeypatch.setattr(terraform_ops.subprocess, "Popen", lambda *a, **kw: process)
    monkeypatch.setattr(terraform_ops.time, "monotonic", lambda: now[0])

    def authority():
        checks.append(len(received))
        now[0] += 1  # A remote check costs far more than processing one event.
        if len(received) == 100:
            if failure == "exception":
                raise RuntimeError("lease lost")
            if failure == "reason":
                return "lease lost"
        return None

    def run():
        _stream_json_events(
            ["terraform", "apply", "-json"],
            cwd=tmp_path,
            timeout=1000,
            event_callback=received.append,
            abort_check=authority,
        )

    if failure:
        with pytest.raises(RuntimeError, match="lease lost"):
            run()
        assert stopped
    else:
        run()
    assert len(received) == 100
    assert checks == [0, 100]


@pytest.mark.parametrize("kind", ["nebius_mk8s_v1_cluster", "nebius_mk8s_v1_node_group"])
def test_terraform_destroy_rejects_mk8s_in_nested_state(monkeypatch, tmp_path, kind):
    from nebius_cxcli import terraform_ops

    calls = []
    monkeypatch.setattr(terraform_ops, "_require_terraform", lambda: "terraform")
    monkeypatch.setattr(
        terraform_ops,
        "terraform_show_json",
        lambda *a, **k: {
            "values": {
                "root_module": {
                    "child_modules": [
                        {
                            "resources": [
                                {
                                    "address": f"module.orphan.{kind}.this",
                                    "type": kind,
                                    "mode": "managed",
                                    "values": {"id": "orphan-id"},
                                }
                            ]
                        }
                    ]
                }
            }
        },
    )
    monkeypatch.setattr(terraform_ops, "_run", lambda *a, **k: calls.append(a))
    monkeypatch.setattr(terraform_ops, "_stream_json_events", lambda *a, **k: calls.append(a))
    with pytest.raises(ValueError, match="--target CLUSTER_ID"):
        terraform_ops.terraform_destroy(tmp_path, initialize=False)
    assert calls == []


def test_terraform_destroy_rejects_malformed_state_without_execution(monkeypatch, tmp_path):
    from nebius_cxcli import terraform_ops

    monkeypatch.setattr(terraform_ops, "_require_terraform", lambda: "terraform")
    monkeypatch.setattr(terraform_ops, "terraform_show_json", lambda *a, **k: {"values": []})
    monkeypatch.setattr(terraform_ops, "_run", lambda *a, **k: pytest.fail("unexpected destroy"))
    with pytest.raises(RuntimeError, match="state"):
        terraform_ops.terraform_destroy(tmp_path, initialize=False)


_DNS_FAILURE = (
    "Terraform command `terraform plan` failed in /tmp/infra:\n"
    "│ resource reading failed: service get: rpc error: code = Unavailable desc =\n"
    '│ connection error: desc = "transport: Error while dialing: dial tcp: lookup\n'
    '│ cpl.iam.api.nebius.cloud: no such host"\n'
)


def test_terraform_plan_retries_a_temporary_network_error(monkeypatch) -> None:
    attempts: list[int] = []

    def _plan(*_args: object, **_kwargs: object) -> tuple[str, str]:
        attempts.append(1)
        if len(attempts) < 3:
            raise RuntimeError(_DNS_FAILURE)
        return "", ""

    monkeypatch.setattr("nebius_cxcli.terraform_ops._require_terraform", lambda: "terraform")
    monkeypatch.setattr("nebius_cxcli.terraform_ops._run_capture", _plan)
    monkeypatch.setattr("nebius_cxcli.terraform_ops.time.sleep", lambda _seconds: None)

    terraform_plan(Path("/tmp/infra"), initialize=False, quiet=True)

    assert len(attempts) == 3


def test_terraform_plan_gives_up_after_three_network_errors(monkeypatch) -> None:
    attempts: list[int] = []

    def _plan(*_args: object, **_kwargs: object) -> tuple[str, str]:
        attempts.append(1)
        raise RuntimeError(_DNS_FAILURE)

    monkeypatch.setattr("nebius_cxcli.terraform_ops._require_terraform", lambda: "terraform")
    monkeypatch.setattr("nebius_cxcli.terraform_ops._run_capture", _plan)
    monkeypatch.setattr("nebius_cxcli.terraform_ops.time.sleep", lambda _seconds: None)

    with pytest.raises(RuntimeError, match="no such host"):
        terraform_plan(Path("/tmp/infra"), initialize=False, quiet=True)

    assert len(attempts) == 3


@pytest.mark.parametrize(
    "answer",
    [
        "rpc error: code = PermissionDenied desc = permission denied",
        "rpc error: code = ResourceExhausted desc = quota exceeded",
        "Error: Invalid reference",
    ],
)
def test_terraform_plan_does_not_retry_an_answer_from_the_api(monkeypatch, answer: str) -> None:
    attempts: list[int] = []

    def _plan(*_args: object, **_kwargs: object) -> tuple[str, str]:
        attempts.append(1)
        raise RuntimeError(answer)

    monkeypatch.setattr("nebius_cxcli.terraform_ops._require_terraform", lambda: "terraform")
    monkeypatch.setattr("nebius_cxcli.terraform_ops._run_capture", _plan)

    with pytest.raises(RuntimeError):
        terraform_plan(Path("/tmp/infra"), initialize=False, quiet=True)

    assert len(attempts) == 1


@pytest.mark.parametrize(
    "diagnostic",
    [
        # The four failures seen in live runs, as Terraform wrapped them.
        "\u2502 resource reading failed: service get: rpc error: code = Unavailable desc =\n"
        '\u2502 connection error: desc = "transport: Error while dialing: dial tcp: lookup\n'
        '\u2502 cpl.iam.api.nebius.cloud: no such host"',
        "\u2502 datasource reading by ID failed: service get: rpc error: code = Unavailable\n"
        '\u2502 desc = connection error: desc = "transport: Error while dialing: dial tcp:\n'
        '\u2502 lookup vpc.api.nebius.cloud: no such host"',
        "\u2502 resource reading failed: service get: rpc error: code = Unavailable desc =\n"
        '\u2502 connection error: desc = "transport: Error while dialing: dial tcp\n'
        '\u2502 192.0.2.10:443: connect: operation timed out"',
        "\u2502 resource reading failed: service get: rpc error: code = Unavailable desc =\n"
        '\u2502 connection error: desc = "transport: authentication handshake failed: read\n'
        '\u2502 tcp 192.0.2.20:51003->192.0.2.10:443: read: operation timed out"',
    ],
)
def test_live_unreachable_api_failures_are_recognized(diagnostic: str) -> None:
    from nebius_cxcli.terraform_ops import _is_transient_network_failure

    assert _is_transient_network_failure(diagnostic)


@pytest.mark.parametrize(
    "diagnostic",
    [
        "rpc error: code = Unavailable desc = service is overloaded",
        "rpc error: code = DeadlineExceeded desc = context deadline exceeded",
        "rpc error: code = NotFound desc = resource not found",
    ],
)
def test_answers_and_ambiguous_failures_are_not_recognized(diagnostic: str) -> None:
    from nebius_cxcli.terraform_ops import _is_transient_network_failure

    assert not _is_transient_network_failure(diagnostic)


_REGISTRY_OUTAGE = (
    "Terraform command `terraform init -input=false -no-color` failed in /x:\n"
    "Error: Failed to install provider\n\n"
    "Error while installing nebius/nebius v0.6.96: could not query provider\n"
    "registry for registry.terraform.io/nebius/nebius: failed to retrieve\n"
    "authentication checksums for provider: the request failed after 2 attempts,\n"
    "please try again later: 502 Bad Gateway returned from github.com"
)


@pytest.mark.parametrize(
    ("failures", "error", "expected_calls"),
    [
        (1, _REGISTRY_OUTAGE, 2),
        (9, _REGISTRY_OUTAGE, 3),
        (9, "Error: Failed to install provider\n\nchecksum mismatch for nebius/nebius", 1),
        (
            9,
            "Error: Failed to install provider\n\nnebius/nebius 0.5.502 doesn't match any "
            "of the checksums",
            1,
        ),
        (
            1,
            _REGISTRY_OUTAGE.replace("please try again later", "please try again\n\u2502 later"),
            2,
        ),
    ],
)
def test_terraform_init_retries_only_a_provider_registry_outage(
    tmp_path: Path, monkeypatch, failures: int, error: str, expected_calls: int
) -> None:
    """A 502 from the provider registry stopped a live upgrade before any change."""
    calls: list[tuple[str, ...]] = []
    infra_dir = tmp_path / "infra"
    infra_dir.mkdir(parents=True, exist_ok=True)

    def _run(cmd, *, cwd, timeout, extra_env=None):
        calls.append(tuple(cmd))
        if len(calls) <= failures:
            raise RuntimeError(error)

    monkeypatch.setattr("nebius_cxcli.terraform_ops._require_terraform", lambda: "terraform")
    monkeypatch.setattr("nebius_cxcli.terraform_ops._run", _run)
    monkeypatch.setattr("nebius_cxcli.terraform_ops.time.sleep", lambda _seconds: None)

    if failures < expected_calls:
        terraform_init(infra_dir, backend=False)
    else:
        with pytest.raises(RuntimeError):
            terraform_init(infra_dir, backend=False)

    assert len(calls) == expected_calls
