"""Pure comparison of original repository claims; results confer no authority."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, fields
from hashlib import sha256
from threading import Event
from typing import Literal

from jsonschema import Draft202012Validator, FormatChecker, ValidationError
from referencing import Registry

from ai_support.contracts import canonical_json, strict_json

_SCHEMA_SIZE = 1_493_392
_SCHEMA_SHA = "97569db33cfbc8cefc1d783484de1c188b598aaff3e35c9c26fc9b29b1ac9b6b"
_MAX_INTEGER = 9_007_199_254_740_991
_MAX_PAYLOAD = 16 * 1024 * 1024
_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
_SHA = re.compile(r"[a-f0-9]{64}")
_COMPONENT = re.compile(r"[A-Za-z0-9_.-]+")
_REASONS = (
    "roster_incomplete",
    "tree_incomplete",
    "alias_unknown",
    "domain_conflict",
    "path_conflict",
    "changes_incomplete",
    "uncovered_changes",
)


@dataclass(frozen=True, slots=True, repr=False)
class ClaimExpectation:
    claim_id: str
    binding_json: bytes
    assignment_sha256: str
    manifest_sha256: str
    required_conflict_domains: tuple[str, ...]


@dataclass(frozen=True, slots=True, repr=False)
class ClaimRecord:
    expected: ClaimExpectation
    assignment_json: bytes
    manifest_json: bytes


@dataclass(frozen=True, slots=True, repr=False)
class AliasEntry:
    environment_id: str
    connection_id: str
    connection_revision: int
    repository_resource_id: str
    repository_resource_revision: int
    canonical_repository_id: str | None
    evidence_sha256: str | None


@dataclass(frozen=True, slots=True, repr=False)
class ClaimSnapshot:
    scope_owner_id: str
    revision: int
    tenant_id: str
    application_project_id: str
    roster_complete: bool
    aliases_complete: bool
    aliases: tuple[AliasEntry, ...]
    peers: tuple[ClaimRecord, ...]


@dataclass(frozen=True, slots=True, repr=False)
class TreeEntry:
    path: str
    kind: Literal["regular", "symlink", "gitlink"]


@dataclass(frozen=True, slots=True, repr=False)
class TreeInventory:
    tree_id: str
    complete: bool
    evidence_sha256: str | None
    entries: tuple[TreeEntry, ...]


@dataclass(frozen=True, slots=True, repr=False)
class ChangeInventory:
    base_tree: str
    result_tree: str
    complete: bool
    evidence_sha256: str | None
    changed_paths: tuple[str, ...]


@dataclass(frozen=True, slots=True, repr=False)
class ClaimInspection:
    scope_owner_id: str
    snapshot_revision: int
    claim_id: str
    binding_sha256: str
    assignment_sha256: str
    assignment_digest: str
    manifest_sha256: str
    manifest_digest: str
    repository_id: str
    base_tree: str
    canonical_repository_id: str | None
    write_claims: tuple[str, ...]
    conflict_domains: tuple[str, ...]
    disposition: Literal["compatible", "blocked"]
    comparison_mode: Literal["resolved", "exclusive", "read_only"]
    coverage: Literal["not_requested", "covered", "uncovered", "unknown"]
    reason_codes: tuple[str, ...]
    conflicting_claim_ids: tuple[str, ...]
    uncovered_paths: tuple[str, ...]
    input_fingerprint: str
    qualified_for_runtime: Literal[False]


def _fail(code: str) -> None:
    raise ValueError("repository_claims_" + code) from None


def _cancel(event: Event) -> None:
    state = Event.is_set(event)
    if type(state) is not bool:
        _fail("input")
    if state:
        raise RuntimeError("repository_claims_cancelled")


class _Shapes:
    """Charge every occurrence while checking bounded, exact outer records."""

    def __init__(self, event: Event):
        self.total = 0
        self.event = event

    def charge(self, amount: int) -> None:
        self.total += amount
        if self.total > _MAX_PAYLOAD:
            _fail("bounds")

    def text(self, value: str, *, limit: int | None = None, private=False, digest=False):
        if type(value) is not str:
            _fail("input")
        try:
            encoded = value.encode("utf-8")
        except UnicodeError:
            _fail("input")
        self.charge(len(encoded))
        if limit is not None and not 1 <= len(value) <= limit:
            _fail("bounds")
        if private and _ID.fullmatch(value) is None:
            _fail("input")
        if digest and _SHA.fullmatch(value) is None:
            _fail("input")

    def optional_digest(self, value):
        if value is not None:
            self.text(value, digest=True)

    def data(self, value: bytes, limit: int):
        if type(value) is not bytes:
            _fail("input")
        if not 1 <= len(value) <= limit:
            _fail("bounds")
        self.charge(len(value))

    @staticmethod
    def integer(value: int):
        if type(value) is not int:
            _fail("input")
        if not 1 <= value <= _MAX_INTEGER:
            _fail("bounds")

    @staticmethod
    def boolean(value: bool):
        if type(value) is not bool:
            _fail("input")

    @staticmethod
    def sequence(value: tuple, limit: int):
        if type(value) is not tuple:
            _fail("input")
        if len(value) > limit:
            _fail("bounds")

    @staticmethod
    def instance(value, cls):
        if type(value) is not cls:
            _fail("input")

    def record(self, value: ClaimRecord):
        _cancel(self.event)
        self.instance(value, ClaimRecord)
        expected = value.expected
        self.instance(expected, ClaimExpectation)
        self.text(expected.claim_id, private=True)
        self.data(expected.binding_json, 16384)
        self.text(expected.assignment_sha256, digest=True)
        self.text(expected.manifest_sha256, digest=True)
        self.sequence(expected.required_conflict_domains, 100)
        for domain in expected.required_conflict_domains:
            self.text(domain, limit=512)
            if len(domain.encode("utf-8")) > 2048:
                _fail("bounds")
        self.data(value.assignment_json, 1048576)
        self.data(value.manifest_json, 1048576)

    def inputs(self, subject, snapshot, tree, change):
        self.record(subject)
        self.instance(snapshot, ClaimSnapshot)
        self.text(snapshot.scope_owner_id, private=True)
        self.integer(snapshot.revision)
        self.text(snapshot.tenant_id, limit=512)
        self.text(snapshot.application_project_id, limit=512)
        self.boolean(snapshot.roster_complete)
        self.boolean(snapshot.aliases_complete)
        self.sequence(snapshot.aliases, 256)
        for alias in snapshot.aliases:
            _cancel(self.event)
            self.instance(alias, AliasEntry)
            self.text(alias.environment_id, limit=512)
            self.text(alias.connection_id, limit=512)
            self.integer(alias.connection_revision)
            self.text(alias.repository_resource_id, limit=512)
            self.integer(alias.repository_resource_revision)
            if alias.canonical_repository_id is not None:
                self.text(alias.canonical_repository_id, private=True)
            self.optional_digest(alias.evidence_sha256)
        self.sequence(snapshot.peers, 64)
        for peer in snapshot.peers:
            self.record(peer)
        self.instance(tree, TreeInventory)
        self.text(tree.tree_id)
        self.boolean(tree.complete)
        self.optional_digest(tree.evidence_sha256)
        self.sequence(tree.entries, 100000)
        for entry in tree.entries:
            _cancel(self.event)
            self.instance(entry, TreeEntry)
            self.text(entry.path, limit=512)
            self.text(entry.kind)
            if entry.kind not in ("regular", "symlink", "gitlink"):
                _fail("input")
        if change is not None:
            self.instance(change, ChangeInventory)
            self.text(change.base_tree)
            self.text(change.result_tree)
            self.boolean(change.complete)
            self.optional_digest(change.evidence_sha256)
            self.sequence(change.changed_paths, 10000)
            for path in change.changed_paths:
                _cancel(self.event)
                self.text(path, limit=512)


def _json(raw: bytes):
    try:
        value = strict_json(raw, max_bytes=1048576, max_nodes=100000)
        canonical = canonical_json(value)
    except (ValueError, TypeError, UnicodeError, RecursionError):
        _fail("json")
    if canonical != raw:
        _fail("canonical")
    return value


def _validators(schema_bytes: bytes):
    if type(schema_bytes) is not bytes:
        _fail("input")
    if len(schema_bytes) != _SCHEMA_SIZE or sha256(schema_bytes).hexdigest() != _SCHEMA_SHA:
        _fail("schema_bytes")
    schema = json.loads(schema_bytes)
    return {
        name: Draft202012Validator(
            {**schema, "$ref": "#/$defs/" + name},
            format_checker=FormatChecker(),
            registry=Registry(),
        )
        for name in ("Binding", "TaskAssignment", "RepositoryManifest")
    }


def _validate(validator, value):
    try:
        validator.validate(value)
    except ValidationError:
        _fail("schema")


def _parts(path: str) -> list[str]:
    if not 1 <= len(path) <= 512:
        _fail("bounds")
    parts = path.split("/")
    if any(part in (".", "..") or _COMPONENT.fullmatch(part) is None for part in parts):
        _fail("path")
    return parts


class _Node:
    __slots__ = ("spelling", "children", "leaf")

    def __init__(self, spelling=""):
        self.spelling = spelling
        self.children: dict[str, _Node] = {}
        self.leaf = False

    def add(self, parts, *, tree=False):
        node = self
        for part in parts:
            if tree and node.leaf:
                _fail("tree")
            key = part.lower()
            child = node.children.get(key)
            if child is None:
                child = _Node(part)
                node.children[key] = child
            elif child.spelling != part:
                _fail("path")
            node = child
        if tree and node.children:
            _fail("tree")
        node.leaf = True

    def conflicts(self, path: str) -> bool:
        node = self
        for part in path.split("/"):
            if node.leaf:
                return True
            node = node.children.get(part.lower())
            if node is None:
                return False
            if node.spelling != part:
                return True
        return node.leaf or bool(node.children)


def _domain(value: str):
    if not 1 <= len(value) <= 512 or len(value.encode("utf-8")) > 2048:
        _fail("bounds")
    if any(ord(character) < 32 or ord(character) == 127 for character in value):
        _fail("input")


@dataclass(slots=True, repr=False)
class _Claim:
    record: ClaimRecord
    assignment: dict
    manifest: dict
    entry: dict
    claims: tuple[str, ...]
    domains: frozenset[str]
    index: _Node

    def alias_key(self):
        return (
            self.manifest["environment_id"],
            self.entry["connection_id"],
            self.entry["connection_revision"],
            self.entry["repository_resource_id"],
            self.entry["repository_resource_revision"],
        )


def _exact_original_scalars(binding, assignment, manifest, event):
    """Enforce the private exact types and widths beyond JSON Schema semantics."""
    for value in (binding, assignment["binding"]):
        for name, minimum in (
            ("generation", 1),
            ("objective_revision", 1),
            ("execution_epoch", 1),
            ("project_authorization_revision", 0),
        ):
            counter = value[name]
            if name == "generation" and counter is None:
                continue
            if type(counter) is not int or not minimum <= counter <= _MAX_INTEGER:
                _fail("schema")
    for name in ("assignment_digest", "effective_bundle_digest"):
        if _SHA.fullmatch(assignment[name]) is None:
            _fail("schema")
    for entry in manifest["entries"]:
        _cancel(event)
        width = 40 if entry["object_format"] == "sha1" else 64
        for name in ("base_commit", "base_tree", "target_commit"):
            if name in entry:
                _object_id(entry[name], width, "schema")
        for name in ("expected_base_commit", "expected_target_commit"):
            if name in entry["selection"]:
                _object_id(entry["selection"][name], width, "schema")


def _claim(record, snapshot, validators, event):
    _cancel(event)
    expected = record.expected
    binding = _json(expected.binding_json)
    assignment = _json(record.assignment_json)
    manifest = _json(record.manifest_json)
    for name, value in (
        ("Binding", binding),
        ("TaskAssignment", assignment),
        ("RepositoryManifest", manifest),
    ):
        _validate(validators[name], value)
    _exact_original_scalars(binding, assignment, manifest, event)
    if (
        sha256(record.assignment_json).hexdigest() != expected.assignment_sha256
        or sha256(record.manifest_json).hexdigest() != expected.manifest_sha256
    ):
        _fail("pin")
    if (
        canonical_json(assignment["binding"]) != expected.binding_json
        or binding["tenant_id"] != snapshot.tenant_id
        or binding["application_project_id"] != snapshot.application_project_id
        or assignment["repository_manifest_id"] != manifest["repository_manifest_id"]
        or any(
            manifest[key] != binding[key]
            for key in ("tenant_id", "application_project_id", "run_id")
        )
    ):
        _fail("binding")
    unsigned = {key: value for key, value in manifest.items() if key != "manifest_digest"}
    if sha256(canonical_json(unsigned)).hexdigest() != manifest["manifest_digest"]:
        _fail("manifest")
    repository_ids = set()
    for entry in manifest["entries"]:
        _cancel(event)
        selection = entry["selection"]
        if selection["repository_id"] in repository_ids:
            _fail("manifest")
        repository_ids.add(selection["repository_id"])
        if entry["base_commit"] != selection["expected_base_commit"] or (
            selection["mode"] == "propose_changes"
            and entry["target_commit"] != selection["expected_target_commit"]
        ):
            _fail("manifest")
    if len(manifest["entries"]) != 1:
        _fail("profile")
    entry = manifest["entries"][0]
    claims = tuple(assignment["write_claims"])
    if entry["selection"]["mode"] == "inspect" and claims:
        _fail("profile")
    required = expected.required_conflict_domains
    if len(set(required)) != len(required):
        _fail("duplicate")
    index = _Node()
    for path in claims:
        _cancel(event)
        index.add(_parts(path))
    for domain in (*assignment["conflict_domains"], *required):
        _cancel(event)
        _domain(domain)
    domains = frozenset(assignment["conflict_domains"])
    if not set(required) <= domains:
        _fail("domains")
    return _Claim(record, assignment, manifest, entry, claims, domains, index)


def _aliases(snapshot, event):
    aliases = {}
    for alias in snapshot.aliases:
        _cancel(event)
        key = (
            alias.environment_id,
            alias.connection_id,
            alias.connection_revision,
            alias.repository_resource_id,
            alias.repository_resource_revision,
        )
        if key in aliases:
            _fail("duplicate")
        if (alias.canonical_repository_id is None) != (alias.evidence_sha256 is None):
            _fail("input")
        aliases[key] = alias.canonical_repository_id
    return aliases


def _object_id(value, width, code):
    if len(value) != width or any(character not in "0123456789abcdef" for character in value):
        _fail(code)


def _inventories(subject, tree, change, event):
    width = 40 if subject.entry["object_format"] == "sha1" else 64
    _object_id(tree.tree_id, width, "tree")
    if tree.tree_id != subject.entry["base_tree"] or (
        tree.complete and tree.evidence_sha256 is None
    ):
        _fail("tree")
    tree_index, union = _Node(), _Node()
    seen = set()
    for entry in tree.entries:
        _cancel(event)
        if entry.path in seen:
            _fail("duplicate")
        seen.add(entry.path)
        parts = _parts(entry.path)
        if entry.kind != "regular":
            _fail("profile")
        tree_index.add(parts, tree=True)
        union.add(parts)
    for path in subject.claims:
        _cancel(event)
        union.add(_parts(path))
    if change is None:
        return "not_requested", ()
    _cancel(event)
    _object_id(change.base_tree, width, "change")
    _object_id(change.result_tree, width, "change")
    if change.base_tree != tree.tree_id or (change.complete and change.evidence_sha256 is None):
        _fail("change")
    seen = set()
    for path in change.changed_paths:
        _cancel(event)
        if path in seen:
            _fail("duplicate")
        seen.add(path)
        union.add(_parts(path))
    if not change.complete:
        return "unknown", ()
    if bool(change.changed_paths) == (change.result_tree == change.base_tree):
        _fail("change")
    claims = set(subject.claims)
    uncovered = []
    for path in change.changed_paths:
        _cancel(event)
        if path not in claims:
            uncovered.append(path)
    return ("uncovered" if uncovered else "covered"), _sorted(uncovered)


def _sorted(values):
    return tuple(sorted(values, key=lambda value: value.encode("utf-8")))


def _projection(value, event):
    _cancel(event)
    if type(value) is bytes:
        return {"sha256": sha256(value).hexdigest(), "bytes": len(value)}
    if type(value) is tuple:
        return [_projection(item, event) for item in value]
    if type(value) is str or type(value) is int or type(value) is bool or value is None:
        return value
    return {field.name: _projection(getattr(value, field.name), event) for field in fields(value)}


def _inspect_repository_claims(
    *,
    subject: ClaimRecord,
    snapshot: ClaimSnapshot,
    base_tree: TreeInventory,
    change: ChangeInventory | None,
    schema_bytes: bytes,
    cancel_event: Event,
) -> ClaimInspection:
    if type(cancel_event) is not Event:
        _fail("input")
    _cancel(cancel_event)
    _Shapes(cancel_event).inputs(subject, snapshot, base_tree, change)
    validators = _validators(schema_bytes)
    main = _claim(subject, snapshot, validators, cancel_event)
    ids = {subject.expected.claim_id}
    for peer in snapshot.peers:
        _cancel(cancel_event)
        if peer.expected.claim_id in ids:
            _fail("duplicate")
        ids.add(peer.expected.claim_id)
    peers = [_claim(peer, snapshot, validators, cancel_event) for peer in snapshot.peers]
    aliases = _aliases(snapshot, cancel_event)
    coverage, uncovered = _inventories(main, base_tree, change, cancel_event)
    canonical_id = aliases.get(main.alias_key()) if snapshot.aliases_complete else None
    reasons = set()
    conflicts = set()
    mode = "read_only" if not main.claims else ("exclusive" if canonical_id is None else "resolved")
    if not snapshot.roster_complete:
        reasons.add("roster_incomplete")
    if not base_tree.complete:
        reasons.add("tree_incomplete")
    for peer in peers:
        _cancel(cancel_event)
        peer_id = peer.record.expected.claim_id
        if main.domains & peer.domains:
            reasons.add("domain_conflict")
            conflicts.add(peer_id)
        if not main.claims or not peer.claims:
            continue
        peer_canonical = aliases.get(peer.alias_key()) if snapshot.aliases_complete else None
        if canonical_id is None or peer_canonical is None:
            mode = "exclusive"
            reasons.add("alias_unknown")
            conflicts.add(peer_id)
        elif canonical_id == peer_canonical:
            for path in peer.claims:
                _cancel(cancel_event)
                if main.index.conflicts(path):
                    reasons.add("path_conflict")
                    conflicts.add(peer_id)
                    break
    if coverage == "unknown":
        reasons.add("changes_incomplete")
    elif coverage == "uncovered":
        reasons.add("uncovered_changes")
    encoded = {
        "kind": "repository-claims-exact-file-v1",
        "version": 1,
        "inputs": {
            "schema_sha256": _SCHEMA_SHA,
            "subject": _projection(subject, cancel_event),
            "snapshot": _projection(snapshot, cancel_event),
            "base_tree": _projection(base_tree, cancel_event),
            "change": _projection(change, cancel_event),
        },
    }
    fingerprint = sha256(canonical_json(encoded)).hexdigest()
    _cancel(cancel_event)
    return ClaimInspection(
        snapshot.scope_owner_id,
        snapshot.revision,
        subject.expected.claim_id,
        sha256(subject.expected.binding_json).hexdigest(),
        subject.expected.assignment_sha256,
        main.assignment["assignment_digest"],
        subject.expected.manifest_sha256,
        main.manifest["manifest_digest"],
        main.entry["selection"]["repository_id"],
        main.entry["base_tree"],
        canonical_id,
        _sorted(main.claims),
        _sorted(main.domains),
        "blocked" if reasons else "compatible",
        mode,
        coverage,
        tuple(reason for reason in _REASONS if reason in reasons),
        _sorted(conflicts),
        uncovered,
        fingerprint,
        False,
    )
