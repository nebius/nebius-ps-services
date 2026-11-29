"""Shared sensitive-text screening for workflow worker evidence."""

from __future__ import annotations

import ast
import re


SENSITIVE_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bAWS_ACCESS_KEY_ID\b\s*[:=]\s*[A-Z0-9]{16,}"),
    re.compile(r"\bAWS_SECRET_ACCESS_KEY\b\s*[:=]\s*[A-Za-z0-9/+=]{30,}"),
    re.compile(r"\bGITHUB_TOKEN\b\s*[:=]\s*[A-Za-z0-9_ghopsu-]{20,}"),
    re.compile(r"\bOPENAI_API_KEY\b\s*[:=]\s*sk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"(?i)https?://[^\s/]+\.(?:internal|corp|local)(?::[0-9]+)?(?:/|\b)"),
)
GENERIC_ASSIGNMENT = re.compile(
    r"(?i)\b(password|secret|token)\b\s*(?P<separator>[:=])\s*"
    r"(?P<quote>[\"']?)(?P<value>[A-Za-z0-9_./+=:-]{12,})"
)
FIELD_LIST_CONTINUATION = re.compile(
    r"[ \t]+plus[ \t]+(?:future[ \t]+)?"
    r"[a-z][a-z0-9]{0,63}_[a-z0-9_]{1,63}(?=[,.;](?:[ \t]|$))"
)
PLACEHOLDERS = (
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


def contains_sensitive(value: str) -> bool:
    """Return whether non-placeholder text resembles sensitive material."""

    for line in value.splitlines() or [value]:
        if any(pattern.search(line) for pattern in SENSITIVE_PATTERNS):
            return True
        for match in GENERIC_ASSIGNMENT.finditer(line):
            if match.group("value").lower() in PLACEHOLDERS:
                continue
            # RFC 6749 names this exact field. A colon-labeled prose list of
            # that field plus another snake_case field is not its value.
            # This is not a general identifier or source-file exemption.
            if (
                match.group(1).lower() == "secret"
                and match.group("separator") == ":"
                and not match.group("quote")
                and match.group("value") == "client_secret"
                and FIELD_LIST_CONTINUATION.match(line[match.end() : match.end() + 256])
            ):
                continue
            # A dynamic lookup/call is code, not a credential literal. Parse
            # only the bounded, unquoted RHS; quoted and ambiguous text still
            # fails closed, and other assignments on the line are still scanned.
            rhs = line[match.start("value") :].strip()
            if not match.group("quote") and len(rhs) <= 4096:
                try:
                    # One argument separator or statement terminator does not
                    # turn a dynamic lookup into a credential literal. Do not
                    # strip repeated delimiters or accept multi-value tuples.
                    candidate = rhs[:-1] if rhs.endswith((",", ";")) else rhs
                    expression = ast.parse(candidate, mode="eval").body
                except (SyntaxError, ValueError, RecursionError):
                    pass
                else:
                    while isinstance(expression, ast.Attribute):
                        expression = expression.value
                    if isinstance(expression, (ast.Call, ast.Subscript)):
                        continue
            return True
    return False


class SensitiveTextStream:
    """Screen every UTF-8 line without retaining an aggregate Git diff.

    The per-line bound retains the former capture's fail-closed limit. No raw
    output is persisted; malformed or oversized lines cannot produce a pass.
    """

    LINE_LIMIT = 4 * 1024 * 1024

    def __init__(self):
        self.pending = bytearray()
        self.sensitive = False
        self.invalid = False

    def _line(self):
        try:
            self.sensitive |= contains_sensitive(self.pending.decode("utf-8"))
        except UnicodeDecodeError:
            self.invalid = True
        self.pending.clear()

    def feed(self, chunk: bytes):
        # The process owner keeps draining and hashing even after rejection.
        if self.sensitive or self.invalid:
            return
        pieces = chunk.split(b"\n")
        for index, piece in enumerate(pieces):
            if len(self.pending) + len(piece) > self.LINE_LIMIT:
                self.invalid = True
                self.pending.clear()
                return
            self.pending.extend(piece)
            if index < len(pieces) - 1:
                self._line()
                if self.sensitive or self.invalid:
                    return

    def finish(self) -> bool:
        if not self.sensitive and not self.invalid:
            self._line()
        if self.invalid:
            raise ValueError("content screening requires bounded valid UTF-8 lines")
        return self.sensitive
