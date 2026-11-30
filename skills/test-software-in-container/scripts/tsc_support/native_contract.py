"""Pure admission for the optional native-agent adapter; never resolve secrets."""

import copy
import re
from pathlib import PurePosixPath
from urllib.parse import urlsplit

from tsc_support.contracts import (
    fingerprint,
    identifier,
    image_digest,
    object_value,
    platform_value,
    require,
    string,
)

PROTOCOLS = {"codex": "responses", "claude": "messages"}
LIMITS = {
    "scenario_seconds",
    "request_seconds",
    "idle_seconds",
    "requests",
    "request_bytes",
    "response_bytes",
    "total_request_bytes",
    "trace_bytes",
    "memory_mb",
    "pids",
    "cpus",
}
OPTIONS = {
    "harness",
    "model",
    "api_base_url",
    "api_token_env",
    "api_auth",
    "model_context_tokens",
    "model_max_output_tokens",
}


def positive(value, label):
    require(type(value) is int and 0 < value <= 2**31 - 1, f"invalid {label}")
    return value


def relative(value):
    string(value, "fixture path")
    p = PurePosixPath(value)
    require(
        not p.is_absolute() and ".." not in p.parts and str(p) == value,
        "fixture path must be canonical and contained",
    )
    require(not any(c in value for c in (",", "\\", "\n")), "unsafe fixture path")
    return value


def argv(value):
    require(isinstance(value, list) and 0 < len(value) <= 100, "expected reviewed argv")
    for item in value:
        string(item, "argv item")
    executable = PurePosixPath(value[0]).name
    shell = executable in {"sh", "bash", "zsh", "dash", "ash", "ksh", "fish"}
    python = re.fullmatch(r"python(?:\d+(?:\.\d+)*)?", executable)
    if not (shell or python):
        return
    # Inspect interpreter options, not arguments passed to the frozen script.
    # Options with operands terminate short-option clusters (e.g. -Wignore).
    operands = {"o", "O"} if shell else {"W", "X"}
    long_operands = (
        {"--rcfile", "--init-file"} if shell else {"--check-hash-based-pycs"}
    )
    skip = False
    for item in value[1:]:
        if skip:
            skip = False
            continue
        if item in {"-", "--"} or not item.startswith("-"):
            break
        require(
            not (shell and item.split("=", 1)[0] == "--command"),
            "freeze a script instead of inline shell",
        )
        if item.startswith("--"):
            skip = item in long_operands
            continue
        for index, option in enumerate(item[1:], 1):
            require(option != "c", "freeze a script instead of inline interpreter code")
            if python and option == "m":
                return  # Remaining arguments belong to the selected module.
            if option in operands:
                skip = index == len(item) - 1
                break


def validate_native(value, *, complete=True):
    n = object_value(value, "native")
    require(
        set(n)
        <= OPTIONS
        | {
            "image",
            "platform",
            "cli_version",
            "limits",
            "permissions",
            "provider_options",
        },
        "unknown native field",
    )
    h = n.get("harness")
    require(h in PROTOCOLS, "native harness must be codex or claude")
    for field in ("model", "cli_version"):
        if complete or field in n:
            string(n.get(field), field)
    if complete or "image" in n:
        image_digest(n.get("image"), "native image")
    if complete or "platform" in n:
        platform_value(n.get("platform"))
    if complete or "api_base_url" in n:
        url = urlsplit(string(n.get("api_base_url"), "API base URL"))
        require(
            url.scheme == "https"
            and url.hostname
            and not url.username
            and not url.password
            and not url.query
            and not url.fragment,
            "API base URL requires HTTPS without credentials, query or fragment",
        )
        require(not url.path.endswith("/"), "API base URL must not end in slash")
        require("%" not in url.netloc and "\\" not in url.netloc, "invalid API host")
        _ = url.port
    auth = n.get("api_auth", "bearer" if h == "codex" else "x-api-key")
    require(auth in {"bearer", "x-api-key", "api-key", "none"}, "invalid API auth")
    if auth != "none" and (complete or "api_token_env" in n):
        require(
            isinstance(n.get("api_token_env"), str)
            and re.fullmatch(r"[A-Z_][A-Z0-9_]{0,127}", n["api_token_env"]),
            "api-token-env must name an environment variable, never its value",
        )
    require(auth != "none" or "api_token_env" not in n, "auth none excludes token env")
    for key in ("model_context_tokens", "model_max_output_tokens"):
        if key in n or complete and key == "model_max_output_tokens":
            positive(n.get(key), key)
    if complete or "limits" in n:
        limits = object_value(n.get("limits"), "native limits")
        require(set(limits) == LIMITS, "declare every native runtime limit")
        for k, v in limits.items():
            positive(v, k)
        require(
            limits["idle_seconds"]
            <= limits["request_seconds"]
            <= limits["scenario_seconds"],
            "inconsistent native deadlines",
        )
    permissions = n.get("permissions", {})
    object_value(permissions, "native permissions")
    if h == "codex":
        require(set(permissions) <= {"sandbox"}, "unknown Codex permission")
        require(
            permissions.get("sandbox", "workspace-write")
            in {"workspace-write", "danger-full-access"},
            "unsupported Codex sandbox",
        )
    else:
        require(set(permissions) == {"allowed_tools"}, "Claude requires allowed_tools")
        require(
            isinstance(permissions["allowed_tools"], list)
            and bool(permissions["allowed_tools"]),
            "empty Claude tool allowlist",
        )
        for tool in permissions["allowed_tools"]:
            string(tool, "allowed tool")
    options = object_value(n.get("provider_options", {}), "provider options")
    # Deliberately narrow: protocol-specific fields, not arbitrary request injection.
    allowed = {"reasoning_effort"} if h == "codex" else {"thinking", "output_config"}
    require(set(options) <= allowed, "unsupported provider option")
    if "reasoning_effort" in options:
        require(
            options["reasoning_effort"]
            in {"none", "minimal", "low", "medium", "high", "xhigh"},
            "invalid reasoning effort",
        )
    if "thinking" in options:
        t = object_value(options["thinking"], "thinking")
        require(
            t == {"type": "adaptive"} or t == {"type": "disabled"},
            "only explicit adaptive or disabled thinking is supported",
        )
    if "output_config" in options:
        o = object_value(options["output_config"], "output_config")
        require(
            set(o) == {"effort"} and o["effort"] in {"low", "medium", "high", "max"},
            "invalid Claude effort",
        )
    return n


def effective(profile, harness, overrides=None):
    require(harness in PROTOCOLS, "explicit --harness is required")
    n = copy.deepcopy(profile.get("native", {}))
    require(n.get("harness", harness) == harness, "harness conflicts with profile")
    n["harness"] = harness
    for k, v in (overrides or {}).items():
        require(k in OPTIONS - {"harness"}, "unknown native override")
        if v is not None:
            n[k] = v
    n.setdefault("api_auth", "bearer" if harness == "codex" else "x-api-key")
    n.setdefault(
        "permissions", {"sandbox": "workspace-write"} if harness == "codex" else {}
    )
    n.setdefault("provider_options", {})
    validate_native(n)
    return n


def validate_scenarios(value):
    require(
        isinstance(value, list) and 0 < len(value) <= 100, "declare native scenarios"
    )
    seen = set()
    for s in value:
        object_value(s, "scenario")
        require(
            set(s)
            <= {
                "id",
                "prompt",
                "workspace",
                "oracle",
                "verifier",
                "setup",
                "writable_paths",
                "assertions",
                "hooks",
                "hook_files",
            },
            "unknown scenario field",
        )
        identifier(s.get("id"), "scenario id")
        require(s["id"] not in seen, "duplicate native scenario")
        seen.add(s["id"])
        relative(s.get("prompt"))
        for k in ("workspace", "oracle", "writable_paths", "assertions"):
            require(
                isinstance(s.get(k), list) and len(s[k]) == len(set(s[k])),
                f"invalid scenario {k}",
            )
            require(bool(s[k]) or k in {"workspace", "writable_paths"}, f"empty {k}")
        for k in ("workspace", "oracle", "writable_paths", "hook_files"):
            for p in s.get(k, []):
                relative(p)
                require(p != "." or k == "writable_paths", "input must name a file")
        paths = s["writable_paths"]
        require(
            not set(paths) & set(s["workspace"]),
            "writable_paths names directories, not fixture files",
        )
        require(
            not any(
                a != b and (a == "." or b.startswith(a + "/"))
                for a in paths
                for b in paths
            ),
            "overlapping writable paths",
        )
        for a in s["assertions"]:
            identifier(a, "assertion id")
        argv(s.get("verifier"))
        verify = s["verifier"]
        entry = (
            verify[2]
            if len(verify) >= 3 and verify[:2] == ["python3", "-I"]
            else verify[0]
        )
        require(
            entry.startswith("/oracle/") and entry[8:] in s["oracle"],
            "verifier entrypoint must be a frozen oracle file; Python requires -I",
        )
        for cmd in s.get("setup", []):
            argv(cmd)
        if "hooks" in s:
            relative(s["hooks"])
    return value


def admit(profile, harness, operations, target, names):
    if "native" in profile:
        validate_native(profile["native"], complete=False)
    selected = ["native_scenarios" in profile["suites"][s] for s in names]
    require(harness is not None or not any(selected), "native suite requires --harness")
    if harness is not None:
        require(
            operations == ["test"] and target == "source",
            "harness requires source tests only",
        )
        require(
            bool(selected) and all(selected),
            "harness requires only declared native suites",
        )
        resolved = effective(profile, harness)
        environments = profile.get("environments", [])
        require(
            isinstance(environments, list) and len(environments) <= 1,
            "native adapter uses one declared image per invocation",
        )
        for environment in environments:
            require(
                environment.get("image_digest") == resolved["image"]
                and environment.get("platform") == resolved["platform"],
                "native image/platform conflicts with environment",
            )
        for name in names:
            validate_scenarios(profile["suites"][name]["native_scenarios"])


def native_identity(config, scenarios, manifest, adapter_sha256):
    return fingerprint(
        {
            "config": config,
            "scenarios": scenarios,
            "inputs": manifest,
            "adapter_sha256": adapter_sha256,
        }
    )
