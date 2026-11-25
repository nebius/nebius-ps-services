#!/usr/bin/env python3
"""Run declared source scenarios with a native CLI and an external model only."""

import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import selectors
import shutil
import signal
import subprocess
import sys
import time
import uuid

from check_evidence import summarize
from plan_matrix import expand
from project_context import discover, select_suites
from tsc_support.contracts import (
    RESULTS,
    fingerprint,
    read_json,
    require,
    seal,
    write_new,
)
from tsc_support.native_contract import (
    admit,
    effective,
    native_identity,
    validate_scenarios,
)
from tsc_support.suite_contracts import INVENTORY, RECEIPT, assess_receipt

HERE = Path(__file__).resolve().parent
RUNNER = {"name": "native-agent", "version": "1"}


def save(path, value):
    write_new(path, json.dumps(value, indent=2, allow_nan=False) + "\n")


def observe(argv, *, timeout, cap):
    """Bound stdout+stderr while observing the actual child independently."""
    start = time.monotonic()
    child = subprocess.Popen(
        argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True
    )
    output = {"stdout": bytearray(), "stderr": bytearray()}
    selector = selectors.DefaultSelector()
    for name, stream in (("stdout", child.stdout), ("stderr", child.stderr)):
        os.set_blocking(stream.fileno(), False)
        selector.register(stream, selectors.EVENT_READ, name)
    interrupted = False
    try:
        while selector.get_map():
            if time.monotonic() - start > timeout:
                interrupted = True
                break
            for key, _ in selector.select(0.1):
                chunk = os.read(key.fileobj.fileno(), 8192)
                if not chunk:
                    selector.unregister(key.fileobj)
                    continue
                remaining = cap - sum(len(v) for v in output.values())
                output[key.data].extend(chunk[: max(0, remaining)])
                if len(chunk) > remaining:
                    interrupted = True
                    break
            if interrupted:
                break
        if not interrupted:
            child.wait(timeout=max(0.1, timeout - (time.monotonic() - start)))
    finally:
        selector.close()
        if child.poll() is None:
            os.killpg(child.pid, signal.SIGTERM)
            try:
                child.wait(timeout=2)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait(timeout=2)
        child.stdout.close()
        child.stderr.close()
    return {
        **{k: bytes(v).decode(errors="replace") for k, v in output.items()},
        "exit_code": child.returncode,
        "interrupted": interrupted,
        "seconds": time.monotonic() - start,
    }


def freeze_files(root, paths, destination):
    """Explicit regular files only; no recursive surprises or host symlink traversal."""
    root = root.resolve(strict=True)
    records, directories = {}, {}
    total = 0
    for name in sorted(set(paths)):
        path = root / name
        require(
            path.is_file() and not path.is_symlink(), "fixture must be a regular file"
        )
        require(
            all(not p.is_symlink() for p in path.parents if p != root.parent),
            "fixture symlink parent",
        )
        before = path.stat()
        require(before.st_nlink == 1, "fixture hard links unsupported")
        require(before.st_size <= 16 * 1024 * 1024, "fixture exceeds 16 MiB")
        raw = path.read_bytes()
        after = path.stat()
        require(
            (before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns)
            == (after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns),
            "fixture changed while freezing",
        )
        total += len(raw)
        require(total <= 64 * 1024 * 1024, "native bundle exceeds 64 MiB")
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        for parent in path.parents:
            if parent == root.parent:
                break
            relative = parent.relative_to(root).as_posix()
            directories[relative] = parent.stat().st_mode & 0o777
        target.write_bytes(raw)
        target.chmod(before.st_mode & 0o777)
        records[name] = {
            "sha256": hashlib.sha256(raw).hexdigest(),
            "mode": before.st_mode & 0o777,
        }
    for relative, mode in sorted(directories.items(), key=lambda item: -len(item[0])):
        (destination / relative).chmod(mode)
    return {"files": records, "directories": directories}


def freeze(root, profile, config, names, output):
    frozen = copy.deepcopy(profile)
    frozen["native"] = config
    scenarios = {
        n: validate_scenarios(frozen["suites"][n]["native_scenarios"]) for n in names
    }
    paths = []
    for group in scenarios.values():
        for s in group:
            paths += [
                s["prompt"],
                *s["workspace"],
                *s["oracle"],
                *s.get("hook_files", []),
            ]
            if "hooks" in s:
                paths.append(s["hooks"])
    bundle = output / "bundle"
    bundle.mkdir()
    manifest = freeze_files(root, paths, bundle)
    adapter = output / "adapter"
    adapter.mkdir()
    adapter_paths = [
        p.relative_to(HERE).as_posix()
        for p in HERE.rglob("*.py")
        if not p.name.startswith("test_") and "__pycache__" not in p.parts
    ]
    adapter_manifest = freeze_files(HERE, adapter_paths, adapter)
    identity = native_identity(
        config, scenarios, manifest, fingerprint(adapter_manifest)
    )
    frozen["bundle_sha256"] = identity
    for name, cases in scenarios.items():
        suite = frozen["suites"][name]
        suite["sha256"] = fingerprint({"scenarios": cases, "native": identity})
        suite["inventory"] = seal(
            {
                "schema": INVENTORY,
                "suite_sha256": suite["sha256"],
                "selection_sha256": fingerprint({"suite": name, "native": identity}),
                "input_sha256": identity,
                "runner": RUNNER,
                "selected": [s["id"] for s in cases],
                "deselected": [],
                "complete": True,
            }
        )
    frozen["environments"] = [
        {
            "id": "native",
            "image": config["image"],
            "image_digest": config["image"],
            "platform": config["platform"],
            "profile_sha256": fingerprint(config),
            "fixture_sha256": fingerprint(manifest),
            "setup_sha256": fingerprint(scenarios),
            "operations": {
                "test": {
                    "target": "source",
                    "inputs": {
                        "source_sha256": fingerprint(manifest),
                        "dependencies_sha256": fingerprint(
                            {
                                "image": config["image"],
                                "cli_version": config["cli_version"],
                            }
                        ),
                        "harness_sha256": identity,
                    },
                }
            },
        }
    ]
    plan = expand(
        frozen,
        operations=["test"],
        test_target="source",
        suites=names,
        harness=config["harness"],
    )
    save(output / "inputs.json", {"files": manifest, "adapter": adapter_manifest})
    save(output / "profile.json", frozen)
    save(output / "plan.json", plan)
    return frozen, plan


def assertions(raw, expected):
    value = json.loads(raw)
    require(
        isinstance(value, dict) and set(value) == {"assertions"},
        "invalid verifier result",
    )
    results = value["assertions"]
    require(isinstance(results, list), "invalid assertions")
    require(
        all(isinstance(a, dict) and set(a) == {"id", "status"} for a in results),
        "invalid assertion fields",
    )
    require(
        len(results) == len(expected) and {a["id"] for a in results} == set(expected),
        "missing, duplicate or unexpected assertion",
    )
    require(
        all(a["status"] in {"PASS", "FAIL", "INCOMPLETE"} for a in results),
        "invalid assertion status",
    )
    return results


def terminal(raw, harness):
    events = []
    for line in raw.splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            continue
    if harness == "codex":
        return any(
            e.get("type") == "turn.completed" for e in events if isinstance(e, dict)
        ) and not any(
            e.get("type") in {"turn.failed", "error"}
            for e in events
            if isinstance(e, dict)
        )
    results = [e for e in events if isinstance(e, dict) and e.get("type") == "result"]
    return len(results) == 1 and results[0].get("is_error") is False


def preservation(before, after, writable):
    def protected(values):
        return {
            k: v
            for k, v in values.items()
            if not any(p == "." or k == p or k.startswith(p + "/") for p in writable)
        }

    return (
        protected(before["workspace"]) == protected(after["workspace"])
        and before["bundled"] == after["bundled"]
    )


class Runtime:
    def __init__(self, engine, config, output):
        self.engine, self.config, self.output = engine, config, output
        self.owner = "tsc-" + uuid.uuid4().hex[:16]
        self.resources = []
        self.limits = config["limits"]

    def ctl(self, *args, checked=True):
        result = observe([self.engine, *args], timeout=30, cap=1024 * 1024)
        if checked:
            require(
                result["exit_code"] == 0 and not result["interrupted"],
                "container engine operation failed",
            )
        return result

    def own(self, kind, name):
        self.resources.append((kind, name))
        save(
            self.output / ("owned-" + str(len(self.resources)) + ".json"),
            {"owner": self.owner, "kind": kind, "name": name},
        )

    def network(self, suffix, internal=False):
        name = self.owner + "-" + suffix
        self.own("network", name)
        self.ctl(
            "network",
            "create",
            "--label",
            "tsc.owner=" + self.owner,
            *(["--internal"] if internal else []),
            name,
        )
        return name

    def execution_mode(self):
        template = (
            "{{.OSType}}/{{.Architecture}}"
            if self.engine == "docker"
            else "{{.Host.OS}}/{{.Host.Arch}}"
        )
        observed = self.ctl("info", "--format", template)["stdout"].strip().split("/")
        require(
            len(observed) == 2 and observed[0] == "linux", "engine platform unavailable"
        )
        arch = {"aarch64": "arm64", "x86_64": "amd64"}.get(observed[1], observed[1])
        require(
            arch in {"arm64", "amd64", "arm", "ppc64le", "s390x", "riscv64"},
            "engine architecture unavailable",
        )
        return (
            "native"
            if self.config["platform"].split("/")[:2] == ["linux", arch]
            else "emulated"
        )

    def volume(self, suffix):
        name = self.owner + "-" + suffix
        self.own("volume", name)
        self.ctl("volume", "create", "--label", "tsc.owner=" + self.owner, name)
        return name

    def flags(self, name, *, network="none", user="1000:1000"):
        self.own("container", name)
        return [
            "--name",
            name,
            "--label",
            "tsc.owner=" + self.owner,
            "--init",
            "--pull=never",
            "--read-only",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--network",
            network,
            "--memory",
            str(self.limits["memory_mb"]) + "m",
            "--cpus",
            str(self.limits["cpus"]),
            "--pids-limit",
            str(self.limits["pids"]),
            "--user",
            user,
            "--tmpfs",
            "/tmp:rw,nosuid,size=64m",
            "--workdir",
            "/work",
        ]

    @staticmethod
    def mount(source, target, *, writable=False, kind="bind"):
        require("," not in str(source) and "," not in target, "unsupported mount path")
        return [
            "--mount",
            f"type={kind},source={source},target={target}"
            + ("" if writable else ",readonly"),
        ]

    def job(self, suffix, mounts, argv, *, network="none", root=False, timeout=None):
        name = self.owner + "-" + suffix
        flags = self.flags(name, network=network, user="0:0" if root else "1000:1000")
        if root:
            flags += [
                "--cap-add=CHOWN",
                "--cap-add=SETUID",
                "--cap-add=SETGID",
                "--cap-add=DAC_OVERRIDE",
            ]
        try:
            return observe(
                [
                    self.engine,
                    "run",
                    *flags,
                    *mounts,
                    "--entrypoint",
                    argv[0],
                    self.config["image"],
                    *argv[1:],
                ],
                timeout=self.limits["scenario_seconds"] if timeout is None else timeout,
                cap=self.limits["trace_bytes"],
            )
        finally:
            # Killing docker's attached client does not stop the daemon-owned job.
            self.ctl("container", "rm", "--force", name, checked=False)
            remaining = self.ctl(
                "container",
                "ls",
                "--all",
                "--quiet",
                "--filter",
                "label=tsc.owner=" + self.owner,
                "--filter",
                "name=^/" + name + "$",
            )
            require(not remaining["stdout"].strip(), "owned job could not be quiesced")

    def start_relay(self, credential):
        self.internal = self.network("internal", internal=True)
        egress = self.network("egress")
        relay = self.owner + "-relay"
        secret = self.output / "relay-secret"
        write_new(secret, credential)
        save(self.output / "native.json", self.config)
        ledger = self.output / "budget"
        ledger.mkdir(mode=0o700)
        flags = self.flags(
            relay, network=self.internal, user=f"{os.getuid()}:{os.getgid()}"
        )
        flags += ["--network-alias", "relay"]
        mounts = self.mount(self.output / "adapter", "/adapter")
        mounts += self.mount(self.output / "native.json", "/native.json")
        mounts += self.mount(secret, "/secret") + self.mount(
            ledger, "/budget", writable=True
        )
        self.ctl(
            "create",
            *flags,
            *mounts,
            "--workdir",
            "/adapter",
            "--entrypoint",
            "python3",
            self.config["image"],
            "-B",
            "-m",
            "tsc_support.native_relay",
            "--config",
            "/native.json",
            "--secret",
            "/secret",
            "--ledger",
            "/budget",
        )
        self.ctl("network", "connect", egress, relay)
        self.ctl("start", relay)
        # Probe the listener from its own network namespace, without inference.
        for _ in range(20):
            probe = self.ctl(
                "exec",
                relay,
                "python3",
                "-c",
                "import socket;s=socket.create_connection(('127.0.0.1',8080),1);s.close()",
                checked=False,
            )
            if probe["exit_code"] == 0:
                return
            time.sleep(0.1)
        raise ValueError("relay startup unavailable")

    def cleanup(self):
        errors = []
        for kind, name in reversed(self.resources):
            args = [kind, "rm"] + (["--force"] if kind == "container" else []) + [name]
            self.ctl(*args, checked=False)
        for kind in ("container", "volume", "network"):
            args = [kind, "ls", "--filter", "label=tsc.owner=" + self.owner, "--quiet"]
            if kind == "container":
                args.append("--all")
            r = self.ctl(*args, checked=False)
            if r["exit_code"] != 0 or r["interrupted"] or r["stdout"].strip():
                errors.append(kind)
        secret = self.output / "relay-secret"
        if secret.exists() and "container" not in errors:
            secret.unlink()
        return {"complete": not errors, "remaining_kinds": errors, "owner": self.owner}


def run_scenario(runtime, scenario, index):
    out = runtime.output / ("scenario-" + str(index))
    out.mkdir(mode=0o700)
    for folder in ("config", "seed", "oracle", "hooks", "evidence"):
        (out / folder).mkdir()
    save(out / "config/native.json", runtime.config)
    save(out / "config/scenario.json", scenario)
    # Container-readable only within this private parent; mount no parent directory.
    for path in (out / "config").iterdir():
        path.chmod(0o444)
    shutil.copyfile(
        runtime.output / "bundle" / scenario["prompt"], out / "config/prompt.txt"
    )
    (out / "config/prompt.txt").chmod(0o444)
    for field, folder in (
        ("workspace", "seed"),
        ("oracle", "oracle"),
        ("hook_files", "hooks"),
    ):
        for path in scenario.get(field, []):
            target = out / folder / path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(runtime.output / "bundle" / path, target)
    for folder in ("config", "seed", "oracle", "hooks", "evidence"):
        subtree = out / folder
        for path in [subtree, *subtree.rglob("*")]:
            if path.is_dir():
                path.chmod(0o755)
            elif folder != "seed":
                path.chmod(0o444 | (path.stat().st_mode & 0o111))
    inputs_file = runtime.output / "inputs.json"
    if inputs_file.exists():
        # Fixture directory modes are behavior-bearing source inputs. Only the
        # oracle/config trees are normalized for the independent reader.
        modes = read_json(inputs_file)["files"]["directories"]
        for directory in sorted((out / "seed").rglob("*"), reverse=True):
            if directory.is_dir():
                relative = directory.relative_to(out / "seed").as_posix()
                if relative in modes:
                    directory.chmod(modes[relative])
        (out / "seed").chmod(modes["."])
    work = runtime.volume(f"work-{index}")
    home = runtime.volume(f"home-{index}")
    writable = [
        (p, runtime.volume(f"write-{index}-{i}"))
        for i, p in enumerate(scenario["writable_paths"])
        if p != "."
    ]
    common = runtime.mount(runtime.output / "adapter", "/adapter") + runtime.mount(
        out / "config", "/config"
    )
    hook_mounts = []
    if "hooks" in scenario:
        hooks = out / "managed-hooks.json"
        shutil.copyfile(runtime.output / "bundle" / scenario["hooks"], hooks)
        hooks.chmod(0o444)
        destination = (
            "/etc/codex/hooks.json"
            if runtime.config["harness"] == "codex"
            else "/etc/claude-code/managed-settings.json"
        )
        hook_mounts += runtime.mount(hooks, destination) + runtime.mount(
            out / "hooks", "/hooks"
        )
        if runtime.config["harness"] == "codex":
            write_new(out / "requirements.toml", "[features]\nhooks = true\n")
            (out / "requirements.toml").chmod(0o444)
            hook_mounts += runtime.mount(
                out / "requirements.toml", "/etc/codex/requirements.toml"
            )

    def mounts(stage):
        m = (
            common
            + (hook_mounts if stage == "run" else [])
            + runtime.mount(
                work,
                "/work",
                writable=stage == "prepare"
                or stage == "run"
                and "." in scenario["writable_paths"],
                kind="volume",
            )
        )
        m += runtime.mount(
            home, "/home/agent", writable=stage in {"prepare", "run"}, kind="volume"
        )
        for path, volume in writable:
            m += runtime.mount(
                volume,
                "/work/" + path,
                writable=stage in {"prepare", "run"},
                kind="volume",
            )
        if stage == "prepare":
            m += runtime.mount(out / "seed", "/seed")
        if stage == "verify":
            m += runtime.mount(out / "oracle", "/oracle") + runtime.mount(
                out / "evidence", "/evidence"
            )
        return m

    scenario_started = time.monotonic()

    def job(stage, *, root=False):
        remaining = runtime.config["limits"]["scenario_seconds"] - (
            time.monotonic() - scenario_started
        )
        if stage in {"prepare", "run"} and remaining <= 0:
            return {
                "stdout": "",
                "stderr": "scenario deadline exhausted",
                "exit_code": None,
                "interrupted": True,
                "seconds": 0,
            }
        return runtime.job(
            f"{stage}-{index}-{uuid.uuid4().hex[:4]}",
            mounts(stage),
            ["python3", "-B", "/adapter/tsc_support/native_container.py", stage],
            network=runtime.internal if stage == "run" else "none",
            root=root,
            timeout=remaining if stage in {"prepare", "run"} else None,
        )

    evidence = {"id": scenario["id"], "assertions": [], "state": "INCOMPLETE"}
    started = time.monotonic()
    prep = job("prepare", root=True)
    evidence["preparation"] = prep
    if prep["exit_code"] != 0 or prep["interrupted"]:
        save(out / "result.json", evidence)
        return evidence
    before = job("snapshot")
    save(out / "before.json", before)
    require(
        before["exit_code"] == 0 and not before["interrupted"],
        "initial snapshot unavailable",
    )
    evidence["source_access"] = True
    evidence["setup_seconds"] = time.monotonic() - started
    trial = job("run")
    evidence["native"] = {
        k: v for k, v in trial.items() if k not in {"stdout", "stderr"}
    }
    for name in ("stdout", "stderr"):
        write_new(out / "evidence" / (name + ".txt"), trial[name])
        (out / "evidence" / (name + ".txt")).chmod(0o444)
    evidence["terminal_observed"] = terminal(trial["stdout"], runtime.config["harness"])
    after = job("snapshot")
    check = job("verify")
    save(out / "after.json", after)
    save(out / "verifier.json", check)
    evidence["verification"] = {
        k: v for k, v in check.items() if k not in {"stdout", "stderr"}
    }
    if after["exit_code"] == 0 and not after["interrupted"]:
        evidence["preserved"] = preservation(
            json.loads(before["stdout"]),
            json.loads(after["stdout"]),
            scenario["writable_paths"],
        )
    try:
        evidence["assertions"] = assertions(check["stdout"], scenario["assertions"])
    except (ValueError, TypeError, KeyError):
        evidence["verifier_contract"] = "INCOMPLETE"
    states = [a["status"] for a in evidence["assertions"]]
    if "FAIL" in states or evidence.get("preserved") is False:
        evidence["state"] = "FAIL"
    elif (
        states
        and all(s == "PASS" for s in states)
        and evidence.get("preserved") is True
        and evidence["terminal_observed"]
        and trial["exit_code"] == 0
        and not trial["interrupted"]
        and check["exit_code"] == 0
        and not check["interrupted"]
    ):
        evidence["state"] = "PASS"
    evidence["call_seconds"] = trial["seconds"]
    evidence["teardown_seconds"] = after["seconds"] + check["seconds"]
    save(out / "result.json", evidence)
    return evidence


def make_receipt(suite, evidence, case, plan):
    inventory = suite["inventory"]
    observed = []
    for e in evidence:
        phases = (
            {"setup": {"outcome": "passed", "seconds": e.get("setup_seconds", 0)}}
            if e.get("source_access")
            else {}
        )
        if e["state"] in {"PASS", "FAIL"}:
            phases["call"] = {
                "outcome": "passed" if e["state"] == "PASS" else "failed",
                "seconds": e.get("call_seconds", 0),
            }
            if e["state"] == "FAIL":
                phases["call"]["reason"] = "independent assertion failed"
        if "verification" in e:
            phases["teardown"] = {
                "outcome": "passed",
                "seconds": e.get("teardown_seconds", 0),
            }
        observed.append(
            {
                "id": e["id"],
                "origin": {"kind": "source", "reference": "frozen/native-scenario"},
                "phases": phases,
            }
        )
    return {
        "schema": RECEIPT,
        **{
            k: inventory[k]
            for k in ("suite_sha256", "selection_sha256", "input_sha256", "runner")
        },
        "inventory_sha256": inventory["sha256"],
        "case_id": case["id"],
        "plan_sha256": plan["sha256"],
        "collected": inventory["selected"],
        "deselected": [],
        "completed": True,
        "exit_code": 0,
        "process_completed": True,
        "process_exit_code": 0,
        "interrupted": any(e["state"] == "INCOMPLETE" for e in evidence),
        "errors": [],
        "collection_skips": [],
        "observed": observed,
        "phase_seconds": {
            p: sum(e.get(p + "_seconds", 0) for e in evidence)
            for p in ("setup", "call", "teardown")
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", nargs="?", default=".")
    parser.add_argument("--profile")
    parser.add_argument("--harness", choices=("codex", "claude"), required=True)
    parser.add_argument("--suite", action="append")
    parser.add_argument("--output")
    parser.add_argument(
        "--engine", choices=("auto", "docker", "podman"), default="auto"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--plan-only", action="store_true")
    mode.add_argument("--preflight-only", action="store_true")
    for flag in ("model", "api-base-url", "api-token-env", "api-auth"):
        parser.add_argument("--" + flag)
    for flag in ("model-context-tokens", "model-max-output-tokens"):
        parser.add_argument("--" + flag, type=int)
    args = parser.parse_args()
    campaign_started = time.monotonic()
    runtime = None
    output = None
    output_created = False
    exit_code = 2

    def interrupted_signal(_signum, _frame):
        raise KeyboardInterrupt

    previous_term = signal.signal(signal.SIGTERM, interrupted_signal)
    try:
        root, profile = discover(args.project, args.profile)
        require(profile is not None, "native scenarios require an explicit profile")
        names = select_suites(profile, args.suite, ["test"], "source")
        overrides = {
            k: getattr(args, k)
            for k in (
                "model",
                "api_base_url",
                "api_token_env",
                "api_auth",
                "model_context_tokens",
                "model_max_output_tokens",
            )
        }
        config = effective(profile, args.harness, overrides)
        profile = dict(profile, native=config)
        admit(profile, args.harness, ["test"], "source", names)
        if args.plan_only:
            print(
                json.dumps(
                    {
                        "harness": args.harness,
                        "model": config["model"],
                        "suites": names,
                        "scenarios": {
                            n: [
                                s["id"]
                                for s in profile["suites"][n]["native_scenarios"]
                            ]
                            for n in names
                        },
                        "inference": "external-only",
                        "execution": "NOT_RUN",
                    },
                    indent=2,
                )
            )
            return 0
        require(
            args.output is not None,
            "native runtime requires a new private --output directory",
        )
        output = Path(args.output).expanduser().resolve()
        enclosing = next(
            (p for p in (root, *root.parents) if (p / ".git").exists()), root
        )
        require(
            not output.is_relative_to(enclosing),
            "reports must be outside the repository",
        )
        output.mkdir(mode=0o700)
        output_created = True
        engine = (
            args.engine
            if args.engine != "auto"
            else next((e for e in ("docker", "podman") if shutil.which(e)), None)
        )
        require(engine and shutil.which(engine), "container engine unavailable")
        runtime = Runtime(engine, config, output)
        info = json.loads(runtime.ctl("image", "inspect", config["image"])["stdout"])[0]
        require(
            info["Id"] == config["image"]
            and info["Os"] + "/" + info["Architecture"] == config["platform"],
            "image identity/platform mismatch",
        )
        version = runtime.job("version", [], [config["harness"], "--version"])
        require(
            version["exit_code"] == 0
            and version["stdout"].strip() == config["cli_version"],
            "native CLI version mismatch",
        )
        execution_mode = runtime.execution_mode()
        if args.preflight_only:
            save(
                output / "preflight.json",
                {
                    "image": config["image"],
                    "cli_version": config["cli_version"],
                    "execution_mode": execution_mode,
                    "protocol_qualification": "NOT_RUN",
                    "scenarios": "NOT_RUN",
                },
            )
            exit_code = 0
        else:
            frozen, plan = freeze(root, profile, config, names, output)
            credential = (
                ""
                if config["api_auth"] == "none"
                else os.environ.get(config["api_token_env"], "")
            )
            require(
                config["api_auth"] == "none" or bool(credential),
                "credential environment variable is unavailable",
            )
            require(not any(c in credential for c in "\r\n\x00"), "invalid credential")
            runtime.start_relay(credential)
            case = plan["cases"][0]
            observations, evidence = [], []
            index = 0
            for name in names:
                group = []
                for scenario in frozen["suites"][name]["native_scenarios"]:
                    group.append(run_scenario(runtime, scenario, index))
                    index += 1
                evidence += group
                receipt = make_receipt(frozen["suites"][name], group, case, plan)
                assessment = assess_receipt(
                    frozen["suites"][name], receipt, "source", plan["bundle_sha256"]
                )
                status = assessment["status"]
                observations.append(
                    {
                        "id": "suite." + name,
                        "status": status,
                        "evidence": ["native-evidence.json"],
                        "observation": {"receipt": receipt},
                    }
                )
            # Stop all writers, verify exact cleanup, then publish the final verdict.
            cleanup = runtime.cleanup()
            ledger = read_json(output / "budget/ledger.json")
            transport = (
                ledger["requests"] > 0
                and len(ledger["observations"]) == ledger["requests"]
                and all(
                    o["status"] == "complete" and o.get("model_match") is not False
                    for o in ledger["observations"]
                )
            )
            save(
                output / "native-evidence.json",
                {
                    "config_sha256": fingerprint(config),
                    "harness": config["harness"],
                    "model": config["model"],
                    "cli_version": config["cli_version"],
                    "image": config["image"],
                    "transport_complete": transport,
                    "ledger": ledger,
                    "scenarios": evidence,
                    "cleanup": cleanup,
                },
            )
            valid = cleanup["complete"] and transport
            observations += [
                {
                    "id": "execution",
                    "status": "PASS" if valid else "INCOMPLETE",
                    "evidence": ["native-evidence.json"],
                    "observation": {
                        "entrypoint_observed": bool(evidence),
                        "intervened": False,
                    },
                },
                {
                    "id": "source",
                    "status": "PASS"
                    if evidence and all(e.get("source_access") for e in evidence)
                    else "INCOMPLETE",
                    "evidence": ["inputs.json", "native-evidence.json"],
                    "observation": {
                        "probe_origin": "frozen-source",
                        "source_sha256": case["inputs"]["source_sha256"],
                        "restricted_access_verified": True,
                    },
                },
            ]
            results = {
                "schema": RESULTS,
                "plan_sha256": plan["sha256"],
                "cases": [
                    {
                        "id": case["id"],
                        "baseline_key": case["baseline_key"],
                        "platform": case["platform"],
                        "image_digest": case["image_digest"],
                        "inputs_sha256": fingerprint(case["inputs"]),
                        "execution_mode": execution_mode,
                        "elapsed_seconds": time.monotonic() - campaign_started,
                        "checks": observations,
                    }
                ],
            }
            save(output / "results.json", results)
            report = summarize(plan, results)
            save(output / "report.json", report)
            exit_code = 0 if report["claim_status"] == "PASS" else 1
    except (
        ValueError,
        OSError,
        KeyError,
        TypeError,
        subprocess.SubprocessError,
    ) as exc:
        # Do not render raw native/provider errors or credential-bearing environment data.
        reason = (
            str(exc)
            if isinstance(exc, ValueError)
            else "native prerequisite or execution unavailable"
        )
        print(reason, file=sys.stderr)
        if (
            output_created
            and output is not None
            and output.is_dir()
            and not (output / "incomplete.json").exists()
        ):
            save(output / "incomplete.json", {"status": "INCOMPLETE", "reason": reason})
    except KeyboardInterrupt:
        exit_code = 130
        if output_created and not (output / "incomplete.json").exists():
            save(
                output / "incomplete.json",
                {"status": "INCOMPLETE", "reason": "interrupted"},
            )
    finally:
        signal.signal(signal.SIGTERM, previous_term)
        if runtime:
            cleanup = runtime.cleanup()
            if not (output / "cleanup.json").exists():
                save(output / "cleanup.json", cleanup)
            if not cleanup["complete"]:
                exit_code = 1
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
