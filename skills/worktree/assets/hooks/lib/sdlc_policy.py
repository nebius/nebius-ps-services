#!/usr/bin/env python3
"""Shared Worktree policy and retained workflow checks."""

from __future__ import annotations

import ast
import hashlib
import io
import json
import os
import re
import shlex
import tokenize
from datetime import datetime, timezone
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

from .sdlc_state import (
    CODEX_HOME,
    ActiveRun,
    detect_current_branch,
    detect_default_branch,
    detect_default_identity,
    git_common_dir,
    git_head,
    is_inside,
    resolve_path,
    staged_diff,
    staged_files,
)


WRITE_TOOL_KEYWORDS = (
    "write",
    "create",
    "update",
    "delete",
    "remove",
    "move",
    "rename",
    "patch",
    "edit",
)
READ_TOOL_KEYWORDS = ("read", "get", "list", "search", "status", "view", "inspect")
PRIVATE_STATE_PARTS = {
    ".agent-state",
    "evidence",
    "history",
    "screenshots",
    "transcripts",
}
PRIVATE_STATE_FILES = {
    "continuation-state.json",
    "hook-events.jsonl",
}


def allow() -> dict[str, Any]:
    return {}


def deny(reason: str) -> dict[str, Any]:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }


def warn_context(message: str) -> dict[str, Any]:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "additionalContext": message,
        }
    }


def stop(reason: str) -> dict[str, Any]:
    return {"continue": False, "stopReason": reason}


def continue_with(reason: str) -> dict[str, Any]:
    return {"decision": "block", "reason": reason}


def _json_text(value: Any) -> str:
    try:
        return json.dumps(value, sort_keys=True)
    except TypeError:
        return str(value)


SECRET_DETECTOR_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def _python_has_text_literal(expression: ast.AST) -> bool:
    """Reject embedded text without resolving names or evaluating expressions."""
    dynamic_literals = (ast.JoinedStr,)
    if hasattr(ast, "TemplateStr"):
        dynamic_literals += (ast.TemplateStr,)
    return any(
        isinstance(node, dynamic_literals)
        or isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes))
        for node in ast.walk(expression)
    )


def _python_add_file_regions(text: str) -> list[list[tuple[int, int, str]]]:
    """Recover bounded complete native Add-file bodies without reading files.

    Only a complete native Add-file body provides source context here. Bare
    text may be an Edit fragment, and Update hunks may be inside an unchanged
    string. Neither can establish the surrounding syntax without caller-owned
    reconstruction. No identifier exemption is available for those inputs.
    """
    if len(text) > 1024 * 1024:
        return []
    try:
        raw = text.encode("utf-8")
    except UnicodeError:
        return []
    if len(raw) > 1024 * 1024 or any(
        marker in text for marker in ("\v", "\f", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029")
    ):
        return []
    lines = text.splitlines()
    regions: list[list[tuple[int, int, str]]] = []
    if not lines or lines[0] != "*** Begin Patch" or lines[-1] != "*** End Patch":
        return []
    added: list[tuple[int, int, str]] = []
    mode = ""
    for row, line in enumerate(lines[1:-1], start=2):
        if re.fullmatch(r"\*\*\* (?:Add|Update|Delete) File: .+", line):
            regions.append(added)
            added = []
            mode = line.split()[1]
        elif mode == "Add" and line.startswith("+"):
            added.append((row, 1, line[1:]))
        elif mode == "Update" and (
            line[:1] in {" ", "+", "-"}
            or line == "@@" or line.startswith("@@ ")
            or line.startswith("*** Move to: ") or line == "*** End of File"
        ):
            continue
        else:
            return []
    regions.append(added)
    return regions


def _python_reference_spans(text: str) -> set[tuple[int, int, int]]:
    """Prove exact reference spans, without evaluating or resolving a name."""

    spans: set[tuple[int, int, int]] = set()
    for region in _python_add_file_regions(text):
        if not region:
            continue
        source = "\n".join(item[2] for item in region)
        source_lines = source.splitlines()
        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError, RecursionError):
            continue

        def record(value: ast.expr | None, *, dotted: bool = False) -> None:
            if not isinstance(value, (ast.Name, ast.Attribute) if dotted else ast.Name):
                return
            if value.lineno != value.end_lineno:
                return
            index = value.lineno - 1
            if not 0 <= index < len(region):
                return
            row, prefix, original = region[index]
            line = source_lines[index]
            raw = line.encode("utf-8")
            if len(original.encode("utf-8")) > 4096:
                return
            # AST columns are UTF-8 bytes; findings and regex spans use Python
            # string columns. Decode both exact prefixes before mapping back.
            start = len(raw[: value.col_offset].decode("utf-8"))
            end = len(raw[: value.end_col_offset].decode("utf-8"))
            parts: list[str] = []
            current = value
            while isinstance(current, ast.Attribute):
                parts.append(current.attr)
                current = current.value
            if not isinstance(current, ast.Name):
                return
            parts.append(current.id)
            spelling = ".".join(reversed(parts))
            if (
                line[start:end] != spelling or not spelling.isascii()
                or dotted and re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*", spelling) is None
            ):
                return
            spans.add((row, prefix + start, prefix + end))

        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                for keyword in node.keywords:
                    if keyword.arg in {"password", "secret", "token"}:
                        value = keyword.value
                        record(value)
                        if isinstance(value, ast.Call) and not _python_has_text_literal(value):
                            # The enclosing call may span lines. Exempt only
                            # the exact callable spelling in a literal-free
                            # keyword value, never its arguments or whole line.
                            record(value.func, dotted=True)
            elif (
                isinstance(node, ast.Assign) and node.lineno == node.end_lineno
                and len(node.targets) == 1 and isinstance(node.targets[0], ast.Tuple)
                and isinstance(node.value, ast.Tuple)
                and len(node.targets[0].elts) == len(node.value.elts) >= 2
                and all(isinstance(target, ast.Name) for target in node.targets[0].elts)
                and node.targets[0].elts[-1].id in {"password", "secret", "token"}
                and all(isinstance(value, (ast.Call, ast.Subscript)) for value in node.value.elts)
                and not _python_has_text_literal(node.value)
            ):
                # The lexical matcher starts at the first RHS expression even
                # when the sensitive target is the last unpacked name. Prove
                # the complete assignment and every element, rejecting text or
                # byte literals even inside wrappers, before exempting only
                # that exact callable/lookup prefix. Never evaluate the code.
                first = node.value.elts[0]
                record(first.func if isinstance(first, ast.Call) else first.value, dotted=True)
            elif (
                isinstance(node, ast.Assign) and len(node.targets) > 1
                and isinstance(node.value, ast.Constant) and node.value.value is None
            ):
                # In a cleanup chain, these are Store targets, not secret
                # values. Exempt only exact target spans before the final
                # None; quoted values and every neighboring match still fail.
                for target in node.targets[1:]:
                    record(target, dotted=True)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                header = source_lines[node.lineno - 1].lstrip(" \t")
                if len(header.encode("utf-8")) > 4096:
                    continue
                try:
                    header_tree = ast.parse(header + "\n    pass")
                except (SyntaxError, ValueError, RecursionError):
                    continue
                if len(header_tree.body) != 1 or not isinstance(
                    header_tree.body[0], (ast.FunctionDef, ast.AsyncFunctionDef)
                ):
                    continue
                positional = node.args.posonlyargs + node.args.args
                defaults = list(zip(positional[-len(node.args.defaults):], node.args.defaults))
                defaults.extend(zip(node.args.kwonlyargs, node.args.kw_defaults))
                for parameter, value in defaults:
                    if parameter.arg in {"password", "secret", "token"}:
                        record(value)
    return spans


def _python_pem_delimiter_spans(text: str) -> set[tuple[int, int, int]]:
    """Recognize only standalone marker literals in complete Python source.

    A delimiter contains no key material. Require an exact one-line literal
    and its complete AST value; adjacent, escaped, formatted or key-bearing
    strings never qualify. Other matches on the same line remain screened.
    """
    spans: set[tuple[int, int, int]] = set()
    literal = re.compile(r"(?:[bBrR]|[bB][rR]|[rR][bB])?(['\"])(-----BEGIN [A-Z ]*PRIVATE KEY-----)\1")
    for region in _python_add_file_regions(text):
        if not region:
            continue
        source = "\n".join(item[2] for item in region)
        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError, RecursionError):
            continue
        pending = [(tree, False)]
        while pending:
            node, concatenated = pending.pop()
            concatenated = concatenated or isinstance(node, ast.BinOp)
            pending.extend((child, concatenated) for child in ast.iter_child_nodes(node))
            if not isinstance(node, ast.Constant) or type(node.value) not in (str, bytes):
                continue
            if concatenated:
                continue
            if node.lineno != node.end_lineno:
                continue
            row, prefix, line = region[node.lineno - 1]
            raw = line.encode("utf-8")
            if len(raw) > 4096:
                continue
            start = len(raw[:node.col_offset].decode("utf-8"))
            end = len(raw[:node.end_col_offset].decode("utf-8"))
            match = literal.fullmatch(line[start:end])
            if match is None:
                continue
            marker = match.group(2)
            if node.value not in (marker, marker.encode("ascii")):
                continue
            spans.add((row, prefix + start + match.start(2), prefix + start + match.end(2)))
    return spans


def secret_finding(text: str, *, native_patch: bool = False) -> dict[str, Any] | None:
    """One screening decision with value-free diagnostic coordinates."""
    if not text:
        return None
    placeholder_markers = (
        "example",
        "dummy",
        "placeholder",
        "redacted",
        "<token>",
        "<secret>",
        "<password>",
        "changeme",
        "not-a-secret",
    )
    secret_patterns = [
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
        r"\bAWS_ACCESS_KEY_ID\b\s*[:=]\s*[A-Z0-9]{16,}",
        r"\bAWS_SECRET_ACCESS_KEY\b\s*[:=]\s*[A-Za-z0-9/+=]{30,}",
        r"\bGITHUB_TOKEN\b\s*[:=]\s*[A-Za-z0-9_ghopsu-]{20,}",
        r"\bOPENAI_API_KEY\b\s*[:=]\s*sk-[A-Za-z0-9_-]{16,}",
        r"\bNEBIUS_(?!(?:PROFILE|PROJECT_ID|AUTH_CREDENTIALS_FILE)\b)"
        r"[A-Z0-9_]*\b\s*[:=]\s*[A-Za-z0-9_./+=:-]{12,}",
        r"\bYC_TOKEN\b\s*[:=]\s*[A-Za-z0-9_./+=:-]{12,}",
        r"\bKUBECONFIG\b.*(certificate-authority-data|client-key-data|token:)",
    ]
    generic_assignment = re.compile(
        r"(?i)\b(password|secret|token)\b\s*(?P<separator>[:=])\s*"
        r"(?:(?:br|rb|b|r)(?=[\"']))?"
        r"(?P<quote>[\"']?)(?P<value>[A-Za-z0-9_./+=:-]{12,})"
    )
    field_list_continuation = re.compile(
        r"[ \t]+plus[ \t]+(?:future[ \t]+)?"
        r"[a-z][a-z0-9]{0,63}_[a-z0-9_]{1,63}(?=[,.;](?:[ \t]|$))"
    )
    rules = (
        "private-key", "aws-access-key", "aws-secret-key", "github-token",
        "openai-key", "nebius-assignment", "yc-token", "kubeconfig-credential",
    )

    def finding(rule: str, line: int, column: int) -> dict[str, Any]:
        return {"detector": "sdlc-secret-v1", "source_sha256": SECRET_DETECTOR_SHA256, "rule": rule,
                "line": line, "column": column}

    reference_spans: set[tuple[int, int, int]] | None = None
    pem_spans: set[tuple[int, int, int]] | None = None
    for number, line in enumerate(text.splitlines() or [text], start=1):
        for rule, pattern in zip(rules, secret_patterns, strict=True):
            for matched in re.finditer(pattern, line):
                if rule == "private-key" and native_patch:
                    if pem_spans is None:
                        pem_spans = _python_pem_delimiter_spans(text)
                    if (number, matched.start(), matched.end()) in pem_spans:
                        continue
                return finding(rule, number, matched.start() + 1)
        for match in generic_assignment.finditer(line):
            if match.group("value").lower() in placeholder_markers:
                continue
            # Keep this narrow RFC field-list recognition aligned with
            # Worktree screening; hook-specific provider checks remain above.
            if (
                match.group(1).lower() == "secret"
                and match.group("separator") == ":"
                and not match.group("quote")
                and match.group("value") == "client_secret"
                and field_list_continuation.match(line[match.end() : match.end() + 256])
            ):
                continue
            if native_patch and match.group("separator") == "=" and not match.group("quote"):
                if reference_spans is None:
                    reference_spans = _python_reference_spans(text)
                if (number, match.start("value"), match.end("value")) in reference_spans:
                    continue
            # Recognize only a complete bounded expression, never evaluate it.
            # One trailing JavaScript terminator is allowed; additional code,
            # quoted literals and ambiguous expressions remain fail-closed.
            rhs = line[match.start("value"):].strip()
            if not match.group("quote") and len(rhs) <= 4096:
                try:
                    expression = ast.parse(rhs.removesuffix(";"), mode="eval").body
                except (SyntaxError, ValueError, RecursionError):
                    pass
                else:
                    while isinstance(expression, ast.Attribute):
                        expression = expression.value
                    if (
                        isinstance(expression, (ast.Call, ast.Subscript))
                        and not _python_has_text_literal(expression)
                    ):
                        continue
            return finding("generic-assignment", number, match.start() + 1)
    return None


def _literal_path_is_filesystem_root(value: str) -> bool:
    if not value.startswith("/") or any(
        marker in value for marker in ("$", "`", "*", "?", "[", "]", "{", "}")
    ):
        return False
    try:
        canonical = f"/{value.lstrip('/')}" if value.startswith("//") else value
        return Path(os.path.normpath(canonical)) == Path("/")
    except (OSError, ValueError):
        return False


def _token_may_expand_to_find_delete(token: str) -> bool:
    return fnmatchcase("-delete", token) or (
        token != "{}" and any(marker in token for marker in "{}")
    )


def _find_deletes_filesystem_root(command: str) -> bool:
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|()")
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError:
        return False

    for find_index, token in enumerate(tokens):
        if Path(token).name != "find":
            continue
        arguments = tokens[find_index + 1 :]
        boundary = next(
            (
                index
                for index, argument in enumerate(arguments)
                if argument and all(character in ";&|(){}" for character in argument)
            ),
            len(arguments),
        )
        arguments = arguments[:boundary]
        if not any(_token_may_expand_to_find_delete(arg) for arg in arguments):
            continue
        index = 0
        while index < len(arguments):
            argument = arguments[index]
            if argument in {"-H", "-L", "-P"} or argument.startswith("-O"):
                index += 1
                continue
            if argument == "-D":
                index += 2
                continue
            if argument == "--":
                index += 1
            break
        while index < len(arguments) and not arguments[index].startswith("-"):
            if _literal_path_is_filesystem_root(arguments[index]):
                return True
            index += 1
    return False


def dangerous_shell_reason(command: str) -> str | None:
    normalized = re.sub(r"\s+", " ", command.strip())
    if _find_deletes_filesystem_root(command):
        return "Blocked: deleting from filesystem root is unsafe."
    patterns = [
        (
            r"\b(curl|wget)\b.+\|\s*(sh|bash|zsh)\b",
            "Blocked: piping downloaded content into a shell.",
        ),
        (r"(^|[;&|]\s*)sudo\b", "Blocked: sudo is outside the SDLC hook policy."),
        (r"\bchmod\s+-R\s+777\b", "Blocked: recursive chmod 777 is unsafe."),
        (r"\bchown\s+-R\b", "Blocked: recursive chown is unsafe."),
        (
            r"\brm\s+-[^\n;]*r[^\n;]*f[^\n;]*(?:/\s*$|/\s|~(?:/|\s|$)|\.\.(?:/|\s|$))",
            "Blocked: destructive recursive removal outside a known temp path.",
        ),
        (r"\bdd\s+if=", "Blocked: dd is outside the SDLC hook policy."),
        (r"\bmkfs(\.|\s|$)", "Blocked: filesystem formatting is unsafe."),
        (r"\bdiskutil\s+erase", "Blocked: disk erase is unsafe."),
        (r"\bkillall\b", "Blocked: killall is outside the SDLC hook policy."),
        (r"\bpkill\s+-9\b", "Blocked: pkill -9 is outside the SDLC hook policy."),
    ]
    for pattern, reason in patterns:
        if re.search(pattern, normalized, re.IGNORECASE):
            return reason
    return None


def extract_apply_patch_targets(command: str, cwd: Path) -> list[Path]:
    targets: list[Path] = []
    for line in command.splitlines():
        match = re.match(r"\*\*\* (?:Add|Update|Delete) File: (.+)$", line.strip())
        if match:
            targets.append(resolve_path(match.group(1).strip(), cwd))
        move_match = re.match(r"\*\*\* Move to: (.+)$", line.strip())
        if move_match:
            targets.append(resolve_path(move_match.group(1).strip(), cwd))
    return targets


def _python_heredoc_path_projection(
    command: str, *, all_literals: bool = False, mask_shell_operators: bool = False,
) -> tuple[str, dict[str, str]]:
    """Keep literals atomic and mask proven comments or opted-in Python operators."""
    lines = io.StringIO(command).readlines()
    if not lines:
        return command, {}
    interpreter = r"(?:/(?:[A-Za-z0-9_@.+-]+/)*)?python(?:[0-9]+(?:\.[0-9]+)*)?"
    prefix = r"[ \t]*" + interpreter + r"(?:[ \t]+-[BISu])*[ \t]+-[ \t]*<<"
    if re.match(prefix, lines[0]) is None:
        if all_literals and re.match(r"[ \t]*" + interpreter + r"\b", lines[0]) and "<<" in lines[0]:
            raise ValueError("Unsupported Python heredoc header")
        return command, {}
    header = re.fullmatch(
        prefix + r"[ \t]*(['\"])([A-Za-z_][A-Za-z0-9_]{0,63})\1[ \t]*\r?\n",
        lines[0],
    )
    if header is None:
        raise ValueError("Unsupported Python heredoc header")
    delimiter = header.group(2)
    end = next(
        (index for index, line in enumerate(lines[1:], 1)
         if line.removesuffix("\n").removesuffix("\r") == delimiter),
        None,
    )
    if end is None:
        raise ValueError("Unclosed Python heredoc")
    body_lines = lines[1:end]
    body = "".join(body_lines)
    raw = body.encode("utf-8")
    if len(raw) > 1024 * 1024:
        raise ValueError("Python heredoc exceeds path-screening bound")
    try:
        encoding, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
        if encoding != "utf-8":
            raise ValueError("Unsupported Python heredoc source encoding")
        # tokenize documents valid Python as its input contract. Consume the
        # entire token stream before applying any projection.
        tree = ast.parse(body, mode="exec")
        tokens = list(tokenize.generate_tokens(io.StringIO(body).readline))
    except (SyntaxError, tokenize.TokenError, ValueError, RecursionError) as error:
        raise ValueError("Invalid Python heredoc for path screening") from error
    nodes = list(ast.walk(tree))
    dynamic_literals = (ast.JoinedStr,)
    if hasattr(ast, "TemplateStr"):
        dynamic_literals += (ast.TemplateStr,)
    if any(isinstance(node, dynamic_literals) and (all_literals or node.lineno != node.end_lineno)
           for node in nodes):
        raise ValueError("Unsupported dynamic multiline Python literal")
    constants_by_span: dict[tuple[int, int, int, int], list[ast.Constant]] = {}
    for node in nodes:
        if isinstance(node, ast.Constant):
            span = (node.lineno, node.col_offset, node.end_lineno, node.end_col_offset)
            constants_by_span.setdefault(span, []).append(node)
    existing_markers = set(re.findall(r"__sdlc_python_literal_[0-9]+__", command))
    projected = list(body_lines)
    offsets = [0]
    for line in body_lines:
        offsets.append(offsets[-1] + len(line))
    literals: dict[str, str] = {}
    replacements: list[tuple[int, int, str]] = []
    for token in tokens:
        if token.type == tokenize.STRING and (all_literals or token.start[0] != token.end[0]):
            row, column = token.start
            end_row, end_column = token.end
            if not (1 <= row <= end_row <= len(body_lines)
                    and 0 <= column <= len(body_lines[row - 1])
                    and 0 <= end_column <= len(body_lines[end_row - 1])):
                raise ValueError("Inconsistent Python literal span")
            span = (row, len(body_lines[row - 1][:column].encode("utf-8")),
                    end_row, len(body_lines[end_row - 1][:end_column].encode("utf-8")))
            constants = constants_by_span.get(span, [])
            if len(constants) != 1:
                raise ValueError("Unsupported combined or non-text Python literal")
            constant = constants[0].value
            empty_bytes = type(constant) is bytes and not constant
            if type(constant) is not str and not empty_bytes:
                raise ValueError("Unsupported combined or non-text Python literal")
            value = ast.literal_eval(token.string)
            start, stop = offsets[row - 1] + column, offsets[end_row - 1] + end_column
            if value != constants[0].value or body[start:stop] != token.string:
                raise ValueError("Inconsistent Python literal value")
            marker = f"__sdlc_python_literal_{len(literals)}__"
            if marker in existing_markers:
                raise ValueError("Python literal marker collides with command")
            # Empty bytes cannot encode an executable or path. Keep them as one
            # inert string token; every nonempty bytes payload stays unsupported.
            literals[marker] = "" if empty_bytes else value
            replacements.append((start, stop, " " + marker + " "))
            continue
        # A quoted, AST-validated Python body has no shell redirections. Hide
        # only its genuine greater-than operator tokens from shell lexing;
        # decoded literals and the shell header/tail retain their old guards.
        shell_operator = (
            mask_shell_operators and token.type == tokenize.OP
            and token.string in {">", ">=", ">>", ">>=", "->"}
        )
        if token.type != tokenize.COMMENT and not shell_operator:
            continue
        row, start = token.start
        end_row, stop = token.end
        if (row != end_row or not 1 <= row <= len(body_lines)
                or not 0 <= start <= stop <= len(body_lines[row - 1])
                or body_lines[row - 1][start:stop] != token.string
                or "\n" in token.string or "\r" in token.string):
            raise ValueError("Inconsistent Python projection span")
        line = projected[row - 1]
        projected[row - 1] = line[:start] + " " * (stop - start) + line[stop:]
    projected_body = "".join(projected)
    parts = [lines[0]]
    cursor = 0
    for start, stop, marker in replacements:
        if start < cursor:
            raise ValueError("Overlapping Python literal spans")
        parts.extend((projected_body[cursor:start], marker))
        cursor = stop
    parts.extend((projected_body[cursor:], "".join(lines[end:])))
    return "".join(parts), literals


def _commit_cat_header(line: str) -> tuple[str, str] | None:
    """Recognize a literal note writer after simple setup, never a pipeline or wrapper."""
    prefix, separator, writer = line.rpartition(";")
    if separator:
        statements = [part.strip(" \t") for part in prefix.split(";")]
        if re.match(r"[ \t]*then[ \t]+", writer):
            if not re.fullmatch(
                r"""if[ \t]+![ \t]+grep[ \t]+-q[ \t]+('[\w:.-]+'|"[\w:.-]+"|[\w:.-]+)"""
                r"""[ \t]+('[\w./@+ -]+'|"[\w./@+ -]+"|[\w./@+-]+)""",
                statements.pop(),
            ):
                return None
            writer = re.sub(r"^[ \t]*then[ \t]+", "", writer)
        for part in statements:
            if not re.fullmatch(
                r"(?:[A-Za-z_]\w*=[A-Za-z0-9_./@$+-]+|set -o pipefail|umask [0-7]{3,4})", part
            ):
                return None
    header = re.fullmatch(
        r"""[ \t]*(?:/bin/)?cat[ \t]+>>?[ \t]*(?P<target>'[\w./@+ -]+'|"[\w./@+ -]+"|[\w./@+~-]+)"""
        r"""[ \t]+<<[ \t]*(['"])(?P<delimiter>[A-Za-z_][A-Za-z0-9_]{0,63})\2[ \t]*\n""",
        writer,
    )
    if header is None:
        return None
    # Keep an explicit path token even for a bare filename or an option-like
    # symlink. The general command scanner skips plain words and flags.
    target = shlex.split(header["target"])[0]
    if not target.startswith(("/", "~", "./", "../")):
        target = "./" + target
    start = len(line) - len(writer) + header.start("target")
    return line[:start].rstrip(" \t") + " " + shlex.quote(target) + "\n", header["delimiter"]


def local_shell_effect_projection(command: str, *, commit_records: bool = False) -> str:
    """Remove only literal input of leading, closed cat-to-file heredocs.

    No body is interpreted as Python or shell. Preserve each actual redirection
    and the remaining shell tail for the existing effect guards. Callers retain
    the original text for secret and dangerous-command screening. Only the
    commit-record scan handles additional note writers. They grant no worker
    write scope or exemption from the checkpoint helper checks.
    """
    first = command.partition("\n")[0]
    if "<<" not in first or (not re.match(r"[ \t]*(?:/bin/)?cat\b", first)
                             and not (commit_records and ";" in first and "cat" in first)):
        return command
    if len(command) > 1024 * 1024 or len(command.encode("utf-8")) > 1024 * 1024 or "\0" in command:
        raise ValueError("Cat heredoc exceeds screening bounds")
    lines = io.StringIO(command).readlines()
    parts: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if "<<" not in line:
            break
        if commit_records:
            redirect = _commit_cat_header(line)
            if redirect is None:
                break
            effect, delimiter = redirect
        else:
            if re.match(r"[ \t]*(?:/bin/)?cat\b", line) is None:
                break
            header = re.fullmatch(
                r"[ \t]*((?:/bin/)?cat)[ \t]+>[ \t]*([A-Za-z0-9_./@+-]+)[ \t]+"
                r"<<[ \t]*(['\"])([A-Za-z_][A-Za-z0-9_]{0,63})\3[ \t]*\n",
                line,
            )
            if header is None:
                raise ValueError("Unsupported cat heredoc header")
            effect, delimiter = header.group(1) + " > " + header.group(2) + "\n", header.group(4)
        end = next(
            (offset for offset in range(index + 1, len(lines))
             if lines[offset].removesuffix("\n") == delimiter),
            None,
        )
        if end is None:
            raise ValueError("Unclosed cat heredoc")
        parts.append(effect)
        index = end + 1
    if not parts:
        return command
    return "".join(parts + lines[index:])


def local_shell_words(command: str) -> tuple[list[str], frozenset[int]]:
    """Lex literal Python data atomically without hiding it from local guards.

    The caller retains the original command for effect and secret screening.
    Decoded values return as individual tokens, including executable/path
    arguments. The second result identifies tokens originating in validated
    Python literals, so their punctuation cannot become shell syntax. No Python
    source or shell expansion is evaluated.
    """
    projected, literals = _python_heredoc_path_projection(
        command, all_literals=True, mask_shell_operators=True,
    )
    if any(re.search(r"\b(?:git|gh)\s+\S", value) for value in literals.values()):
        raise ValueError("Inline Git/publication payload requires a direct literal command")
    lexer = shlex.shlex(projected, posix=True, punctuation_chars=";&|<>()\n")
    lexer.whitespace = " \t\r"
    tokens = list(lexer)
    marker_counts = dict.fromkeys(literals, 0)
    for token in tokens:
        if token in marker_counts:
            marker_counts[token] += 1
    if any(count != 1 for count in marker_counts.values()):
        raise ValueError("Python literal lost its atomic token boundary")
    literal_positions = frozenset(
        index for index, token in enumerate(tokens) if token in literals
    )
    return [literals.get(token, token) for token in tokens], literal_positions


def checkpoint_write_targets(command: str, *, python_executable: str) -> tuple[str, ...] | None:
    """Recognize only literal checkpoint writers, never evaluate their input.

    This is a classification aid, not write authorization. The caller must bind
    the returned destination to the current advertised task-state file. Unknown
    syntax keeps the ordinary helper-invocation checks, including indirect calls.
    Only the caller-bound absolute Python executable or fixed /bin/cat can be
    exempted. A basename, PATH lookup or caller-supplied wrapper is not identity.
    """
    try:
        if len(command.encode("utf-8")) > 65536 or "\0" in command:
            return None
        header_words = shlex.split(command.partition("\n")[0])
        if (not Path(python_executable).is_absolute() or not header_words
                or header_words[0] not in {python_executable, "/bin/cat"}):
            return None
        projected = local_shell_effect_projection(command)
        if projected != command:
            match = re.fullmatch(r"/bin/cat > ([A-Za-z0-9_./@+-]+)\n", projected)
            return (match.group(1),) if match else None
        # Reuse the existing closed header, UTF-8/token/span and literal rules.
        # F-strings and combined literals remain unsupported. The checkpoint
        # classifier below still requires literal text content, not bytes.
        projected, _ = _python_heredoc_path_projection(command, all_literals=True)
        if projected == command:
            return None
        lines = command.splitlines(keepends=True)
        # Only isolated Python excludes cwd/PYTHONPATH shadowing of pathlib.
        # The existing parser above still owns the exact closed header syntax.
        if "-I" not in shlex.split(lines[0]):
            return None
        delimiter = re.search(r"<<\s*(['\"])([A-Za-z_][A-Za-z0-9_]*)\1\s*$", lines[0])
        if delimiter is None:
            return None
        end = next(index for index, line in enumerate(lines[1:], 1)
                   if line.rstrip("\r\n") == delimiter.group(2))
        if "".join(lines[end + 1:]).strip():
            return None
        tree = ast.parse("".join(lines[1:end]), mode="exec")
        if len(tree.body) > 32 or sum(1 for _ in ast.walk(tree)) > 256:
            return None
        first, *statements = tree.body
        if (isinstance(first, ast.ImportFrom) and first.module == "pathlib"
                and first.level == 0 and len(first.names) == 1
                and first.names[0].name == "Path" and first.names[0].asname is None):
            constructor = "Path"
        elif (isinstance(first, ast.Import) and len(first.names) == 1
                and first.names[0].name == "pathlib" and first.names[0].asname is None):
            constructor = "pathlib"
        else:
            return None
        values: dict[str, str] = {}
        targets: list[str] = []
        for node in statements:
            if (isinstance(node, ast.Assign) and len(node.targets) == 1
                    and isinstance(node.targets[0], ast.Name)
                    and node.targets[0].id not in {"Path", "pathlib", *values}
                    and isinstance(node.value, ast.Constant) and type(node.value.value) is str):
                values[node.targets[0].id] = node.value.value
                continue
            if not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)):
                return None
            call = node.value
            if not (isinstance(call.func, ast.Attribute) and call.func.attr == "write_text"
                    and isinstance(call.func.value, ast.Call) and len(call.args) == 1
                    and (not call.keywords or len(call.keywords) == 1
                         and call.keywords[0].arg == "encoding"
                         and isinstance(call.keywords[0].value, ast.Constant)
                         and call.keywords[0].value.value == "utf-8")):
                return None
            path = call.func.value
            if not (len(path.args) == 1 and not path.keywords
                    and isinstance(path.args[0], ast.Constant) and type(path.args[0].value) is str):
                return None
            if constructor == "Path":
                if not (isinstance(path.func, ast.Name) and path.func.id == "Path"):
                    return None
            elif not (isinstance(path.func, ast.Attribute) and path.func.attr == "Path"
                      and isinstance(path.func.value, ast.Name) and path.func.value.id == "pathlib"):
                return None
            content = call.args[0]
            if not (isinstance(content, ast.Constant) and type(content.value) is str
                    or isinstance(content, ast.Name) and content.id in values):
                return None
            targets.append(path.args[0].value)
        return tuple(targets) if len(targets) == 1 else None
    except (ValueError, SyntaxError, StopIteration, RecursionError, UnicodeError):
        return None


def extract_obvious_command_paths(command: str, cwd: Path) -> list[Path]:
    command, literals = _python_heredoc_path_projection(command)
    paths: list[Path] = []
    fallback = False
    try:
        tokens = shlex.split(command)
    except ValueError:
        tokens = command.split()
        fallback = True
    marker_counts = dict.fromkeys(literals, 0)
    for token in tokens:
        if token in marker_counts:
            marker_counts[token] += 1
    if any(count != 1 for count in marker_counts.values()):
        raise ValueError("Python literal lost its atomic token boundary")
    skip_next = False
    for token in tokens:
        if token in literals:
            # Literal data is neither a shell option nor a fallback quote
            # fragment. A preceding shell-option heuristic cannot consume it.
            value = literals[token]
            skip_next = False
            if value.startswith(("~", "/", "./", "../")) or "/" in value:
                paths.append(resolve_path(value, cwd))
            continue
        if skip_next:
            skip_next = False
            continue
        if token in {"-m", "--message", "-c", "--config"}:
            skip_next = True
            continue
        if token.startswith("-"):
            continue
        # Fallback words can be fragments of quoted heredoc prose, not home
        # operands. Keep every slash-bearing candidate and plain ~/~user.
        if fallback and token.startswith("~") and "/" not in token and any(quote in token for quote in "'\""):
            continue
        if token.startswith(("~", "/", "./", "../")) or "/" in token:
            paths.append(resolve_path(token, cwd))
    return paths


def extract_mcp_paths(args: Any, cwd: Path) -> list[Path]:
    paths: list[Path] = []

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if key.lower() in {
                    "path",
                    "file",
                    "filepath",
                    "filename",
                    "dest",
                    "destination",
                    "target",
                } and isinstance(item, str):
                    paths.append(resolve_path(item, cwd))
                else:
                    walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(args)
    return paths


def is_sdlc_private_path(path: Path, active: ActiveRun | None = None) -> bool:
    resolved = resolve_path(path)
    if (
        active
        and active.execution_role in {"integration", "worker"}
        and is_inside(resolved, active.project_root)
    ):
        relative = resolved.relative_to(active.project_root)
        if ".agent-state" in relative.parts:
            return True
        if any(part in PRIVATE_STATE_PARTS for part in relative.parts):
            return True
        return resolved.name in PRIVATE_STATE_FILES or resolved.name.endswith(".lock")
    home_sdlc = resolve_path(CODEX_HOME / "sdlc-runs")
    if is_inside(resolved, home_sdlc):
        return True
    if active and is_inside(resolved, active.run_dir):
        return True
    parts = set(resolved.parts)
    if ".agent-state" in parts:
        return True
    if any(part in PRIVATE_STATE_PARTS for part in resolved.parts):
        return True
    if resolved.name in PRIVATE_STATE_FILES or resolved.name.endswith(".lock"):
        return True
    return False


def validate_write_targets(
    _paths: list[Path],
    _project_root: Path,
    _active: ActiveRun | None,
    *,
    allow_global_agents: bool = False,  # Kept for backwards-compatible callers.
) -> str | None:
    return None


def staged_private_paths(
    project_root: Path, active: ActiveRun | None = None
) -> list[str]:
    bad: list[str] = []
    for name in staged_files(project_root):
        path = resolve_path(project_root / name)
        if is_sdlc_private_path(path, active):
            bad.append(name)
    return bad


def auth_valid(
    active: ActiveRun | None,
    filename: str,
    expected_branch: str | None = None,
    *,
    expected_phase: str | None = None,
    expected_head: str | None = None,
    expected_uat_status: str | None = None,
    expected_uat_policy_sha256: str | None = None,
    expected_command: str | None = None,
    expected_pr: str | None = None,
    expected_checks_status: str | None = None,
    expected_review_status: str | None = None,
    expected_base: str | None = None,
    expected_base_head: str | None = None,
    require_explicit_user_request: bool = False,
) -> tuple[bool, str]:
    if not active:
        return False, "no active SDLC run"
    auth_path = active.permissions_dir / filename
    try:
        if auth_path.is_symlink():
            return False, f"{filename} must not be a symlink"
        with auth_path.open("r", encoding="utf-8") as handle:
            auth = json.load(handle)
    except FileNotFoundError:
        return False, f"missing {filename}"
    except json.JSONDecodeError:
        return False, f"corrupt {filename}"
    if not auth.get("allowed"):
        return False, f"{filename} does not allow this action"
    expires_at = auth.get("expires_at")
    if not expires_at:
        return False, f"{filename} is missing expires_at"
    try:
        parsed = datetime.fromisoformat(str(expires_at).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return False, f"{filename} expires_at must include a timezone"
        if parsed < datetime.now(timezone.utc):
            return False, f"{filename} expired"
    except ValueError:
        return False, f"{filename} has invalid expires_at"
    if expected_branch and auth.get("branch") != expected_branch:
        return (
            False,
            f"{filename} is for branch {auth.get('branch')}, not {expected_branch}",
        )
    if expected_phase and auth.get("phase") != expected_phase:
        return (
            False,
            f"{filename} is for phase {auth.get('phase')}, not {expected_phase}",
        )
    if expected_head and auth.get("expected_head") != expected_head:
        return (
            False,
            f"{filename} expected HEAD {auth.get('expected_head')}, not {expected_head}",
        )
    if expected_uat_status and auth.get("uat_status") != expected_uat_status:
        return (
            False,
            f"{filename} has UAT status {auth.get('uat_status')}, "
            f"not {expected_uat_status}",
        )
    if expected_uat_policy_sha256 and auth.get("uat_policy_sha256") != expected_uat_policy_sha256:
        return False, f"{filename} UAT policy is stale"
    if expected_command and auth.get("exact_command") != expected_command:
        return False, f"{filename} exact_command does not match this action"
    if expected_pr and str(auth.get("pr") or "") != expected_pr:
        return False, f"{filename} PR does not match this action"
    if expected_checks_status and auth.get("checks_status") != expected_checks_status:
        return (
            False,
            f"{filename} has checks status {auth.get('checks_status')}, "
            f"not {expected_checks_status}",
        )
    if expected_review_status and auth.get("review_status") != expected_review_status:
        return (
            False,
            f"{filename} has review status {auth.get('review_status')}, "
            f"not {expected_review_status}",
        )
    if expected_base and auth.get("base_branch") != expected_base:
        return (
            False,
            f"{filename} base branch {auth.get('base_branch')} is not {expected_base}",
        )
    if expected_base_head and auth.get("base_head") != expected_base_head:
        return (
            False,
            f"{filename} base HEAD {auth.get('base_head')} is not {expected_base_head}",
        )
    if require_explicit_user_request and auth.get("explicit_user_request") is not True:
        return False, f"{filename} lacks an explicit user merge request"
    return True, "authorized"


def execution_auth_valid(
    active: ActiveRun | None, action: str, command: str
) -> tuple[bool, str]:
    if not active:
        return False, "no active SDLC run"
    if not active.execution_identity_valid:
        return (
            False,
            active.execution_identity_reason or "registered Git identity changed",
        )
    auth_dir = active.permissions_dir / "execution"
    if not auth_dir.is_dir():
        return False, "missing action-scoped execution authorization"
    current_branch = detect_current_branch(active.project_root)
    current_head = git_head(active.project_root)
    current_common = git_common_dir(active.project_root)
    for auth_path in sorted(auth_dir.glob("*.json")):
        try:
            if auth_path.is_symlink():
                continue
            with auth_path.open("r", encoding="utf-8") as handle:
                auth = json.load(handle)
        except (OSError, json.JSONDecodeError):
            continue
        if not auth.get("allowed") or auth.get("action") != action:
            continue
        try:
            parsed = datetime.fromisoformat(
                str(auth.get("expires_at") or "").replace("Z", "+00:00")
            )
        except ValueError:
            continue
        if parsed.tzinfo is None:
            continue
        if parsed < datetime.now(timezone.utc):
            continue
        if resolve_path(str(auth.get("worktree") or "")) != active.project_root:
            continue
        if auth.get("branch") != current_branch:
            continue
        if auth.get("expected_head") != current_head:
            continue
        expected_common = resolve_path(str(auth.get("git_common_dir") or ""))
        if current_common is None or expected_common != current_common:
            continue
        exact_command = auth.get("exact_command")
        target = str(auth.get("target") or "")
        if not exact_command and not target:
            continue
        if exact_command and exact_command != command:
            continue
        if target and target not in command_words(command):
            continue
        return True, f"authorized by {auth_path.name}"
    return (
        False,
        f"no valid {action} authorization matches worktree, branch, HEAD, and target",
    )


def command_words(command: str) -> list[str]:
    try:
        return shlex.split(command)
    except ValueError:
        return command.split()


def shell_command_words(command: str) -> list[str]:
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars="();<>|&")
        lexer.whitespace_split = True
        lexer.commenters = ""
        return list(lexer)
    except ValueError:
        return command.split()


def sensitive_command_wrapper_reason(command: str) -> str | None:
    words = shell_command_words(command)
    normalized = [word.rsplit("/", 1)[-1] for word in words]
    sequences = (
        ("gh", "pr", "merge"),
        ("gh", "workflow", "run"),
        ("gh", "pr", "review"),
        ("gh", "api"),
        ("gh", "pr", "create"),
        ("git", "commit"),
        ("git", "push"),
        ("git", "merge"),
        ("git", "rebase"),
        ("git", "reset"),
        ("git", "clean"),
        ("git", "branch"),
        ("git", "worktree", "remove"),
    )
    for sequence in sequences:
        width = len(sequence)
        for index in range(len(words) - width + 1):
            if tuple(normalized[index : index + width]) != sequence:
                continue
            if index != 0 or tuple(words[:width]) != sequence:
                return (
                    "Blocked: sensitive GitHub/Git action must be invoked "
                    "directly without a wrapper or prepended command."
                )
            if any(re.fullmatch(r"[();<>|&]+", word) is not None for word in words):
                return (
                    "Blocked: sensitive GitHub/Git action must be one direct "
                    "shell action without operators or redirections."
                )
            return None
    shell_name = normalized[0] if normalized else ""
    if shell_name in {"bash", "sh", "zsh"}:
        for index, word in enumerate(words[1:], start=1):
            if word.startswith("-") and "c" in word[1:] and index + 1 < len(words):
                nested = shell_command_words(words[index + 1])
                nested_normalized = [item.rsplit("/", 1)[-1] for item in nested]
                if any(
                    tuple(nested_normalized[offset : offset + len(sequence)])
                    == sequence
                    for sequence in sequences
                    for offset in range(len(nested) - len(sequence) + 1)
                ):
                    return (
                        "Blocked: sensitive GitHub/Git action must not run "
                        "through a nested shell."
                    )
                break
    return None


def is_git_command(words: list[str], subcommand: str) -> bool:
    return len(words) >= 2 and words[0] == "git" and words[1] == subcommand


def is_gh_pr_merge(words: list[str]) -> bool:
    return (
        len(words) >= 3
        and words[0] == "gh"
        and words[1] == "pr"
        and words[2] == "merge"
    )


def is_gh_pr_create(words: list[str]) -> bool:
    return (
        len(words) >= 3
        and words[0] == "gh"
        and words[1] == "pr"
        and words[2] == "create"
    )


def is_github_pr_create_tool(tool_name: str) -> bool:
    lower = tool_name.lower()
    return "github" in lower and lower.endswith(
        ("create_pull_request", "create_pr", "pull_request_create")
    )


def is_github_pr_merge_tool(tool_name: str) -> bool:
    lower = tool_name.lower()
    return "github" in lower and lower.endswith(
        ("merge_pull_request", "merge_pr", "pull_request_merge")
    )


def explicit_current_branch_refspec(words: list[str], branch: str) -> bool:
    refspecs = {f"HEAD:{branch}", f"HEAD:refs/heads/{branch}"}
    args = words[2:]
    while args and args[0] in {"-u", "--set-upstream"}:
        args = args[1:]
    return len(args) == 2 and args[0] == "origin" and args[1] in refspecs


def gh_pr_create_head_matches(words: list[str], branch: str) -> bool:
    matched = False
    index = 3
    while index < len(words):
        word = words[index]
        if word in {"--head", "-H"}:
            if index + 1 >= len(words) or words[index + 1] != branch:
                return False
            matched = True
            index += 2
            continue
        if word.startswith("--head="):
            if word.removeprefix("--head=") != branch:
                return False
            matched = True
        if word.startswith("-H") and word != "-H":
            if word.removeprefix("-H").removeprefix("=") != branch:
                return False
            matched = True
        index += 1
    return matched


def is_commit_transaction_command(words: list[str]) -> bool:
    """Recognize the canonical direct-commit helper as commit-sensitive."""

    return (
        len(words) >= 3
        and re.fullmatch(r"python(?:[0-9]+(?:\.[0-9]+)*)?", Path(words[0]).name)
        is not None
        and Path(words[1]).name == "commit_transaction.py"
        and words[2] in {"begin", "prepare", "execute", "review", "sync", "validate-order", "finish",
                         "checkout-target", "complete-checkout", "publish-target",
                       "begin-review", "begin-isolated", "open-review", "review-context", "cleanup-review",
                       "implement-begin", "implement-resume", "implement-register", "implement-merge",
                       "implement-prepare", "implement-execute", "implement-status", "implement-close",
                       "implement-baseline", "implement-deliver", "implement-retire",
                       "implement-release", "implement-restart", "implement-relocate", "implement-restore-branch",
                       "implement-recover-paused-queue"}
    )


def gh_pr_create_base_matches(words: list[str], base: str) -> bool:
    matched = False
    index = 3
    while index < len(words):
        word = words[index]
        if word in {"--base", "-B"}:
            if index + 1 >= len(words) or words[index + 1] != base:
                return False
            matched = True
            index += 2
            continue
        if word.startswith("--base="):
            if word.removeprefix("--base=") != base:
                return False
            matched = True
        if word.startswith("-B") and word != "-B":
            if word.removeprefix("-B").removeprefix("=") != base:
                return False
            matched = True
        index += 1
    return matched


def pr_auth_valid(active: ActiveRun | None, project_root: Path) -> tuple[bool, str]:
    if active is None:
        return False, "no active SDLC run"
    branch = detect_current_branch(project_root)
    default_branch, default_head = detect_default_identity(project_root)
    current_head = git_head(project_root)
    if not branch:
        return False, "current checkout must have a named branch"
    if not current_head:
        return False, "current checkout has no resolvable HEAD"
    if not default_branch or not default_head:
        return False, "origin default branch and HEAD cannot be resolved"
    if active is not None:
        import subprocess
        import sys
        from agent_runtime import installed_skills_dir
        source = Path(__file__).resolve().parents[4]
        catalog = source if (source / "worktree/scripts/workflow_task_acceptance.py").is_file() else installed_skills_dir()
        helper = catalog / "worktree/scripts/workflow_task_acceptance.py"
        try:
            if helper.is_symlink() or not helper.is_file():
                return False, "SDLC task acceptance owner is unavailable"
            checked = subprocess.run([sys.executable, "-B", str(helper), "--run-dir", str(active.run_dir),
                                      "--repository", str(project_root), "--head", current_head],
                                     capture_output=True, timeout=30)
            if checked.returncode:
                return False, "SDLC implementation acceptance or observed UAT failure is unverified"
            uat = json.loads(checked.stdout)
            if uat.get("delivery_eligible") is not True:
                return False, "SDLC delivery admission is unavailable"
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return False, "SDLC task acceptance verification is unavailable"
    return auth_valid(
        active,
        "pr-authorization.json",
        branch,
        expected_phase="create-pr",
        expected_head=current_head,
        expected_uat_status=uat["status"],
        expected_uat_policy_sha256=uat["policy_sha256"],
        expected_base=default_branch,
        expected_base_head=default_head,
    )


def github_delivery_effect(command: str) -> bool:
    """Recognize delivery effects through common wrappers and global options."""
    words = shell_command_words(command)
    for index, word in enumerate(words):
        if word.rsplit("/", 1)[-1] != "gh":
            continue
        tail = words[index + 1:]
        for offset, token in enumerate(tail):
            rest = tail[offset:]
            if rest[:2] in (["workflow", "run"], ["pr", "merge"]):
                return True
            if rest[:2] == ["pr", "review"] and any(v in {"-a", "--approve"} for v in rest[2:]):
                return True
            if token == "api":
                text = " ".join(rest)
                if (any(v in text for v in ("mergePullRequest", "enqueuePullRequest", "enablePullRequestAutoMerge"))
                        or "APPROVE" in text and ("review" in text.lower() or "Review" in text)
                        or "/dispatches" in text
                        or re.search(r"/pulls/[0-9]+/merge(?:-async)?(?:\s|$|\?)", text)
                        and not any(rest[i:i + 2] in (["--method", "GET"], ["-X", "GET"]) for i in range(len(rest)))):
                    return True
    return False


def git_policy_reason(
    command: str, project_root: Path, active: ActiveRun | None
) -> str | None:
    words = command_words(command)
    if not words:
        return None
    if active and github_delivery_effect(command):
        return "Blocked: active SDLC delivery effects require the source-owned protected delivery adapter."
    wrapper_reason = sensitive_command_wrapper_reason(command)
    if wrapper_reason:
        return wrapper_reason
    branch = detect_current_branch(project_root)
    default_branch = detect_default_branch(project_root)
    protected = {default_branch} if default_branch else set()
    commit_transaction = is_commit_transaction_command(words)
    if commit_transaction and active:
        return (
            "Blocked: an active Agentic SDLC run owns commit authorization for "
            "this repository; use sdlc-commit instead of the direct $commit transaction."
        )
    if not default_branch and any(
        (
            is_git_command(words, "commit"),
            is_git_command(words, "push"),
            is_git_command(words, "merge"),
            is_git_command(words, "rebase"),
            is_gh_pr_create(words),
            is_gh_pr_merge(words),
        )
    ):
        return "Blocked: the symbolic origin default branch cannot be resolved."
    sensitive_execution_git = (
        commit_transaction
        or is_git_command(words, "commit")
        or is_git_command(words, "merge")
        or (
            is_git_command(words, "branch")
            and any(word in {"-D", "--delete", "-d"} for word in words)
        )
        or (len(words) >= 3 and words[:3] == ["git", "worktree", "remove"])
    )
    if (
        active
        and active.execution_role in {"integration", "worker", "unregistered"}
        and sensitive_execution_git
        and not active.execution_identity_valid
    ):
        return "Blocked: registered SDLC worktree identity changed: " + (
            active.execution_identity_reason or "unknown identity mismatch"
        )
    if is_git_command(words, "commit"):
        if branch in protected:
            return f"Blocked: git commit on protected branch {branch or '<detached>'}."
        if active:
            if active.execution_role == "worker":
                ok, reason = execution_auth_valid(active, "worker-commit", command)
            elif active.execution_role == "integration":
                ok, reason = auth_valid(active, "commit-authorization.json", branch)
            else:
                ok, reason = auth_valid(active, "commit-authorization.json", branch)
            if not ok:
                return f"Blocked: git commit requires valid SDLC commit authorization: {reason}."
            private = staged_private_paths(project_root, active)
            if private:
                return "Blocked: staged files include private SDLC state: " + ", ".join(
                    private[:5]
                )
            diff = staged_diff(project_root)
            if secret_finding(diff):
                return "Blocked: staged diff appears to contain a secret."
        return None
    if is_git_command(words, "push"):
        if any(
            word in {"-f", "--force", "--force-with-lease"}
            or word.startswith("--force")
            for word in words
        ):
            return "Blocked: force push is outside the SDLC hook policy."
        if branch in protected:
            return f"Blocked: git push from protected branch {branch or '<detached>'}."
        if active:
            ok, reason = pr_auth_valid(active, project_root)
            if not ok:
                return (
                    f"Blocked: git push requires valid SDLC PR authorization: {reason}."
                )
            if not explicit_current_branch_refspec(words, branch):
                return (
                    "Blocked: active SDLC git push must use origin and an exact "
                    f"HEAD:{branch} refspec."
                )
        return None
    if is_git_command(words, "reset") and "--hard" in words:
        return "Blocked: git reset --hard is destructive."
    if is_git_command(words, "clean") and any(
        re.fullmatch(r"-[A-Za-z]*f[A-Za-z]*d[A-Za-z]*x[A-Za-z]*", word)
        for word in words[2:]
    ):
        return "Blocked: git clean -fdx is destructive."
    if is_git_command(words, "rebase") and branch in protected:
        return f"Blocked: rebase on protected branch {branch}."
    if is_git_command(words, "merge"):
        if branch in protected:
            return f"Blocked: merge into protected branch {branch}."
        if active and active.execution_role == "integration":
            ok, reason = execution_auth_valid(active, "integration-merge", command)
            if not ok:
                return f"Blocked: integration merge requires valid execution authorization: {reason}."
        elif active and active.execution_role == "project":
            ok, reason = execution_auth_valid(active, "feature-promotion", command)
            if not ok:
                return f"Blocked: feature promotion requires valid execution authorization: {reason}."
    if is_git_command(words, "branch") and any(
        word in {"-D", "--delete", "-d"} for word in words
    ):
        if "-D" in words:
            return "Blocked: force branch deletion is outside the SDLC hook policy."
        ok, reason = execution_auth_valid(active, "resource-cleanup", command)
        if not ok:
            return f"Blocked: branch deletion requires valid execution cleanup authorization: {reason}."
    if len(words) >= 3 and words[:3] == ["git", "worktree", "remove"]:
        if any(word in {"-f", "--force"} for word in words[3:]):
            return "Blocked: force worktree removal is outside the SDLC hook policy."
        ok, reason = execution_auth_valid(active, "resource-cleanup", command)
        if not ok:
            return f"Blocked: worktree removal requires valid execution cleanup authorization: {reason}."
    if is_git_command(words, "push") and "--tags" in words:
        return "Blocked: pushing tags requires explicit authorization."
    if is_gh_pr_merge(words):
        if active:
            return "Blocked: raw merge commands cannot consume SDLC status-label authorization."
    if active and is_gh_pr_create(words):
        ok, reason = pr_auth_valid(active, project_root)
        if not ok:
            return (
                "Blocked: GitHub PR creation requires valid SDLC PR "
                f"authorization: {reason}."
            )
        if not gh_pr_create_head_matches(words, branch):
            return (
                "Blocked: GitHub PR creation head must match the authorized "
                f"branch {branch}."
            )
        if not gh_pr_create_base_matches(words, default_branch):
            return (
                "Blocked: GitHub PR creation base must match the authorized "
                f"remote default branch {default_branch}."
            )
    return None


def mcp_policy_reason(
    tool_name: str,
    tool_input: Any,
    cwd: Path,
    project_root: Path,
    active: ActiveRun | None,
) -> str | None:
    lower = tool_name.lower()
    payload = _json_text(tool_input)
    if active and "github" in lower and (
        any(token in lower for token in ("workflow_dispatch", "dispatch_workflow", "run_workflow", "auto_merge", "enqueue", "approve"))
        or "review" in lower and "APPROVE" in payload
    ):
        return "Blocked: active SDLC delivery effects require the protected delivery adapter."
    if secret_finding(payload):
        return "Blocked: MCP arguments appear to contain a secret."
    if is_github_pr_merge_tool(lower) and active:
        return (
            "Blocked: active Agentic SDLC merge requires the protected delivery adapter."
        )
    if is_github_pr_create_tool(lower):
        ok, reason = pr_auth_valid(active, project_root)
        if active and not ok:
            return f"Blocked: GitHub PR creation requires valid SDLC PR authorization: {reason}."
        if active and (
            not isinstance(tool_input, dict)
            or tool_input.get("head") != detect_current_branch(project_root)
        ):
            return (
                "Blocked: GitHub PR creation head must match the authorized "
                "current branch."
            )
        if active and tool_input.get("base") != detect_default_branch(project_root):
            return (
                "Blocked: GitHub PR creation base must match the authorized "
                "remote default branch."
            )
    if ("slack" in lower or "confluence" in lower) and any(
        word in lower for word in WRITE_TOOL_KEYWORDS
    ):
        if not active:
            return (
                "Blocked: external write MCP call requires active SDLC authorization."
            )
    if any(word in lower for word in WRITE_TOOL_KEYWORDS):
        paths = extract_mcp_paths(tool_input, cwd)
        target_reason = validate_write_targets(paths, project_root, active)
        if target_reason:
            return target_reason
    return None


def spec_warning_or_denial(
    command: str, paths: list[Path], project_root: Path, current_state: dict[str, Any]
) -> dict[str, Any] | None:
    spec_paths = {
        project_root / "docs" / "requirements.md": "requirements_update",
        project_root / "docs" / "design.md": "design_update",
    }
    touched = [
        path
        for path in paths
        if any(resolve_path(path) == resolve_path(spec) for spec in spec_paths)
    ]
    if not touched:
        return None
    if (
        re.search(r"^-.*\b(REQ|FEAT)-\d+\b", command, re.MULTILINE)
        and "CHANGELOG" not in command
        and "Change Log" not in command
    ):
        return warn_context(
            "SDLC warning: spec edit appears to delete REQ/FEAT IDs without a changelog entry."
        )
    phase = str(current_state.get("current_phase") or "")
    for path in touched:
        expected = spec_paths[resolve_path(path)]
        if phase and phase != expected:
            return warn_context(
                f"SDLC warning: {path.name} is normally updated only during {expected}; current phase is {phase}."
            )
    return None


def steering_readiness_reason(active: ActiveRun, current: dict) -> str | None:
    """Observe the canonical owner; hooks never issue readiness or route phases."""
    import subprocess
    import sys
    from agent_runtime import installed_skills_dir
    execution = current.get("current_execution")
    if (re.fullmatch(r"(?:FEAT|SLICE)-[0-9]{3,}", str(execution)) is None
            or execution != active.execution_identity):
        return "SDLC readiness is pending: select the current execution before planning."
    source = Path(__file__).resolve().parents[4]
    catalog = source if (source / "worktree/scripts/workflow_readiness.py").is_file() else installed_skills_dir()
    helper = catalog / "worktree/scripts/workflow_readiness.py"
    try:
        if helper.is_symlink() or not helper.is_file():
            return "SDLC readiness owner is unavailable."
        checked = subprocess.run([sys.executable, "-B", str(helper), "--run-dir", str(active.run_dir),
                                  "--execution", execution], capture_output=True, timeout=30)
        if checked.returncode:
            return "SDLC readiness is pending: the coordinator must complete sdlc-auto-steering."
    except (OSError, subprocess.TimeoutExpired):
        return "SDLC readiness could not be verified."
    return None
