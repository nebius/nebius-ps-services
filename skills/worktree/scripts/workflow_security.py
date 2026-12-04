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


def contains_sensitive(value: str, *, reference_spans=frozenset()) -> bool:
    """Return whether non-placeholder text resembles sensitive material."""

    for number, line in enumerate(value.splitlines() or [value], 1):
        if any(pattern.search(line) for pattern in SENSITIVE_PATTERNS):
            return True
        for match in GENERIC_ASSIGNMENT.finditer(line):
            if match.group("value").lower() in PLACEHOLDERS:
                continue
            if (not match.group("quote") and (number, match.start("value"), match.end("value"),
                    match.group("separator")) in reference_spans):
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


def python_reference_spans(source):
    """Exact symbolic spans in complete Python syntax, never a value allowlist."""
    if len(source.encode()) > 1024 * 1024 or any(char in source for char in
            ("\v", "\f", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029")):
        return set()
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return set()
    lines, spans = source.split("\n"), set()
    def record(value, separator):
        if (not isinstance(value, ast.Name) or value.lineno != value.end_lineno
                or not value.id.isascii()):
            return
        raw = lines[value.lineno - 1].encode()
        start = len(raw[:value.col_offset].decode())
        end = len(raw[:value.end_col_offset].decode())
        if lines[value.lineno - 1][start:end] == value.id:
            spans.add((value.lineno, start, end, separator))

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            for keyword in node.keywords:
                if keyword.arg in {"password", "secret", "token"}:
                    record(keyword.value, "=")
        elif (isinstance(node, ast.AnnAssign) and node.value is None
                and node.lineno == node.end_lineno and isinstance(node.target, ast.Name)
                and node.target.id.lower() in {"password", "secret", "token"}):
            # A type declaration without an initializer assigns no credential.
            # Quoted, compound and initialized annotations retain screening.
            annotation = node.annotation
            if (isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr)
                    and isinstance(annotation.left, ast.Name)
                    and isinstance(annotation.right, ast.Constant) and annotation.right.value is None):
                annotation = annotation.left
            record(annotation, ":")
    return spans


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
            self.sensitive |= self._inspect(self.pending.decode("utf-8"))
        except UnicodeDecodeError:
            self.invalid = True
        self.pending.clear()

    def _inspect(self, line):
        return contains_sensitive(line)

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


class GitSensitiveTextStream(SensitiveTextStream):
    """Bind each permitted reference to the exact full-index Git postimage blob.

    A hunk fragment cannot prove syntax: it may be inside an unchanged string.
    Unknown framing, paths, large files or incomplete syntax get no exemption.
    Raw source is held only for the current bounded file and is never persisted.
    """

    def __init__(self, load_blob):
        super().__init__()
        self.load_blob = load_blob
        self._reset()

    def _reset(self):
        self.oid = self.path = self.line = None
        self.remaining = 0
        self.source = None
        self.spans = set()
        self.loaded = False

    def _inspect(self, line):
        spans = set()
        if line.startswith("diff --git "):
            self._reset()
        elif match := re.fullmatch(r"index [0-9a-f]{40}\.\.([0-9a-f]{40})(?: [0-7]{6})?", line):
            self.oid = match[1]
        elif line.startswith("+++ ") and not self.remaining:
            self.path = line[6:] if line.startswith("+++ b/") else None
        elif match := re.fullmatch(r"@@ -[0-9]+(?:,[0-9]+)? \+([0-9]+)(?:,([0-9]+))? @@(?: .*)?", line):
            self.line, self.remaining = int(match[1]), int(match[2] or "1")
        elif self.line is not None and self.remaining and line.startswith(("+", " ")):
            if (line.startswith("+") and self.oid and self.path and self.path.endswith(".py")
                    and GENERIC_ASSIGNMENT.search(line)):
                if not self.loaded:
                    self.loaded = True
                    raw = self.load_blob(self.oid)
                    if raw is not None:
                        try:
                            source = raw.decode("utf-8")
                        except UnicodeDecodeError:
                            source = ""
                        self.source = source.split("\n")
                        self.spans = python_reference_spans(source)
                if (self.source is not None and 1 <= self.line <= len(self.source)
                        and self.source[self.line - 1] == line[1:]):
                    spans = {(1, start + 1, end + 1, separator)
                             for row, start, end, separator in self.spans if row == self.line}
            self.line += 1
            self.remaining -= 1
        elif self.line is not None and not line.startswith(("-", "\\ No newline")):
            self.line = None
        return contains_sensitive(line, reference_spans=spans)
