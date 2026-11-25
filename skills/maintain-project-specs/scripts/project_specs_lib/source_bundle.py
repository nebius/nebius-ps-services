"""Portable source inventories and canonical obligation coverage (no publication)."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat

from .contracts import ProjectSpecError, inspect_pair_bytes


SCHEMA = "maintain-project-specs/source-bundle-v2"
SHA = re.compile(r"[0-9a-f]{64}\Z")
IDENTIFIER = re.compile(r"[A-Za-z][A-Za-z0-9._:-]{0,127}\Z")
LOCAL_IDENTIFIER = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._:-]{0,127}\Z")
MAX_FILE = 8 * 1024 * 1024
MAX_BUNDLE = 64 * 1024 * 1024


def validate_planning(value, sources, coverage):
    """Validate reviewed provenance, not semantic interpretation of source prose."""
    if value is None:
        return None  # Early inventory is usable before design settles the plan.
    if (not isinstance(value, dict)
            or set(value) != {"mode", "sources", "rationale", "phases"}
            or not isinstance(value["mode"], str)
            or value["mode"] not in {"supplied", "derived"}
            or not isinstance(value["rationale"], str)
            or not value["rationale"].strip() or len(value["rationale"]) > 4096
            or not isinstance(value["sources"], list) or not value["sources"]
            or any(not isinstance(path, str) or path not in sources for path in value["sources"])
            or len(value["sources"]) != len(set(value["sources"]))
            or not isinstance(value["phases"], list) or not value["phases"]):
        fail("phase planning requires supplied/derived provenance and inventoried sources")
    required = {row["source_id"] for row in coverage if row["disposition"] == "required"}
    identities = set()
    for phase in value["phases"]:
        if (not isinstance(phase, dict) or set(phase) != {"id", "depends_on", "exit_criteria"}
                or not isinstance(phase["id"], str)
                or re.fullmatch(r"[A-Za-z][A-Za-z0-9._-]{0,79}", phase["id"]) is None
                or phase["id"] in identities):
            fail("reviewed phase identities must be unique and valid")
        identities.add(phase["id"])
        for field in ("depends_on", "exit_criteria"):
            entries = phase[field]
            if (not isinstance(entries, list) or any(not isinstance(item, str) for item in entries)
                    or len(entries) != len(set(entries))):
                fail("reviewed phase dependencies and exits must be unique identifiers")
        if not phase["exit_criteria"] or not set(phase["exit_criteria"]) <= required:
            fail("reviewed phase exits must name required source obligations")
    if any(not set(phase["depends_on"]) <= identities for phase in value["phases"]):
        fail("reviewed phase dependency is unknown")
    return value


def fail(message):
    raise ProjectSpecError("SOURCE_BUNDLE_INVALID", message)


def _unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            fail("source JSON contains a duplicate object member")
        value[key] = item
    return value


def relative_path(value):
    if not isinstance(value, str) or not value or "\\" in value:
        fail("source paths must be portable relative paths")
    path = PurePosixPath(value)
    if path.is_absolute() or path.as_posix() != value or any(p in {"..", ".git"} for p in path.parts):
        fail("source path escapes its project")
    if not path.parts:
        fail("source path is empty")
    return path


def read_source(root: Path, relative: str, limit=MAX_FILE) -> bytes:
    """Pin the root and every descendant; reject links and concurrent replacement."""
    parts = relative_path(relative).parts
    root = root.absolute()
    if root != root.resolve():
        fail("source root must not contain symlinks")
    descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=descriptor)
        try:
            before = os.fstat(fd)
            if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
                    or before.st_uid != os.getuid() or before.st_mode & 0o022 or before.st_size > limit):
                fail("source must be a bounded owner-controlled regular file")
            chunks = bytearray()
            while chunk := os.read(fd, min(65536, limit + 1 - len(chunks))):
                chunks.extend(chunk)
                if len(chunks) > limit:
                    fail("source exceeds its size bound")
            def identity(s):
                return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
            if identity(before) != identity(os.fstat(fd)) or identity(before) != identity(os.stat(parts[-1], dir_fd=descriptor, follow_symlinks=False)):
                fail("source changed during observation")
            return bytes(chunks)
        finally:
            os.close(fd)
    finally:
        os.close(descriptor)


def _catalog_occurrences(value, field):
    result = []
    stack = [((), value)]
    while stack:
        path, item = stack.pop()
        if isinstance(item, dict):
            if field in item:
                result.append((path + (field,), item[field]))
            stack.extend((path + (key,), child) for key, child in item.items())
        elif isinstance(item, list):
            stack.extend((path + (str(index),), child) for index, child in enumerate(item))
    return result


def _scope(value, pointer):
    """Resolve the JSON string representation of an RFC 6901 pointer."""
    if (not isinstance(pointer, str) or len(pointer) > 2048
            or pointer and not pointer.startswith("/") or re.search(r"~(?![01])", pointer)):
        fail("catalog scope requires a valid bounded JSON pointer")
    tokens = tuple(token.replace("~1", "/").replace("~0", "~")
                   for token in pointer.split("/")[1:]) if pointer else ()
    for token in tokens:
        if isinstance(value, dict) and token in value:
            value = value[token]
        elif (isinstance(value, list) and re.fullmatch(r"0|[1-9][0-9]*", token)
              and len(token) <= len(str(len(value))) and int(token) < len(value)):
            value = value[int(token)]
        else:
            fail("catalog scope pointer does not resolve")
    if not isinstance(value, (dict, list)):
        fail("catalog scope must identify an object or array")
    return tokens, value


def _definition_catalog_ids(value, catalogs):
    """Extract complete declared definition collections, excluding reference fields."""
    if not isinstance(catalogs, list) or not catalogs:
        fail("definition catalogs must be a nonempty list")
    scopes, namespaces, result = [], set(), []
    for catalog in catalogs:
        if (not isinstance(catalog, dict)
                or set(catalog) != {"pointer", "namespace", "kind", "field"}
                or not isinstance(catalog["namespace"], str)
                or IDENTIFIER.fullmatch(catalog["namespace"]) is None
                or catalog["namespace"] in namespaces):
            fail("definition catalogs require unique valid namespaces")
        tokens, collection = _scope(value, catalog["pointer"])
        if any(tokens[:len(prior)] == prior or prior[:len(tokens)] == tokens
               for prior in scopes):
            fail("definition catalog pointers overlap")
        scopes.append(tokens)
        namespaces.add(catalog["namespace"])
        if catalog["kind"] == "keys" and catalog["field"] is None and isinstance(collection, dict):
            identifiers = list(collection)
        elif (catalog["kind"] == "field" and isinstance(catalog["field"], str)
              and catalog["field"] and isinstance(collection, list)):
            if any(not isinstance(row, dict) or catalog["field"] not in row for row in collection):
                fail("every definition catalog row must contain its identifier field")
            identifiers = [row[catalog["field"]] for row in collection]
        else:
            fail("definition catalog kind, field or collection type is invalid")
        if not identifiers:
            fail("definition catalogs must contain identifiers")
        for identifier in identifiers:
            if type(identifier) is int and identifier >= 0:
                if identifier >= 10 ** 128:
                    fail("definition integer identifier exceeds its bound")
                identifier = str(identifier)
            if not isinstance(identifier, str) or LOCAL_IDENTIFIER.fullmatch(identifier) is None:
                fail("definition identifiers must be bounded local strings or nonnegative integers")
            qualified = catalog["namespace"] + ":" + identifier
            if IDENTIFIER.fullmatch(qualified) is None:
                fail("qualified definition identifier exceeds its bound")
            result.append(qualified)
    if len(result) != len(set(result)):
        fail("definition catalog identities collide")
    return result


def _catalog_ids(value, field):
    if isinstance(field, str) and field:
        return [identifier for _path, identifier in _catalog_occurrences(value, field)]
    if isinstance(field, dict) and set(field) == {"catalogs"}:
        return _definition_catalog_ids(value, field["catalogs"])
    if (not isinstance(field, dict) or set(field) != {"name", "scopes"}
            or not isinstance(field["name"], str) or not field["name"]
            or not isinstance(field["scopes"], list) or not field["scopes"]):
        fail("catalog identifier field is invalid")
    scopes, namespaces = [], set()
    for scope in field["scopes"]:
        if (not isinstance(scope, dict) or set(scope) != {"pointer", "namespace"}
                or not isinstance(scope["namespace"], str)
                or IDENTIFIER.fullmatch(scope["namespace"]) is None
                or scope["namespace"] in namespaces):
            fail("catalog scopes require unique valid namespaces")
        tokens, _collection = _scope(value, scope["pointer"])
        if any(tokens[:len(prior)] == prior or prior[:len(tokens)] == tokens
               for prior, _namespace in scopes):
            fail("catalog scope pointers overlap")
        namespaces.add(scope["namespace"])
        scopes.append((tokens, scope["namespace"]))
    result = []
    used = set()
    for path, identifier in _catalog_occurrences(value, field["name"]):
        matches = [namespace for tokens, namespace in scopes if path[:len(tokens)] == tokens]
        if len(matches) != 1:
            fail("catalog scopes must cover every identifier occurrence exactly once")
        if not isinstance(identifier, str) or IDENTIFIER.fullmatch(identifier) is None:
            fail("scoped catalog identifiers must be valid original identifiers")
        used.add(matches[0])
        result.append(matches[0] + ":" + identifier)
    if used != namespaces:
        fail("catalog scopes must contain identifier occurrences")
    return result


def validate_bundle(project: Path, manifest_path: str, expected_sha256: str, *, specs=True):
    relative_path(manifest_path)
    if not manifest_path.startswith("docs/"):
        fail("portable manifests must live under docs")
    data = read_source(project, manifest_path)
    if hashlib.sha256(data).hexdigest() != expected_sha256:
        fail("source manifest changed; accept a new objective revision")
    value = json.loads(data, object_pairs_hook=_unique_object)
    if (not isinstance(value, dict) or set(value) != {"schema", "sources", "coverage", "conflicts", "planning"}
            or value["schema"] != SCHEMA or value["conflicts"] != []
            or not isinstance(value["sources"], list) or not value["sources"]
            or not isinstance(value["coverage"], list)):
        fail("manifest shape or unresolved normative conflicts are invalid")
    paths, identifiers, size = set(), set(), len(data)
    obligation_sources = {}
    references = []
    for source in value["sources"]:
        if (not isinstance(source, dict) or set(source) != {"path", "sha256", "authority", "role", "ids", "references", "id_field"}
                or not isinstance(source["authority"], str) or source["authority"] not in {"normative", "informative"}
                or not isinstance(source["role"], str) or source["role"] not in {"requirements", "design", "contract", "acceptance", "context"}
                or not isinstance(source["ids"], list) or not isinstance(source["references"], list)
                or SHA.fullmatch(str(source["sha256"])) is None):
            fail("source inventory entry is invalid")
        relative_path(source["path"])
        report_context = (
            source["path"].startswith("docs/reports/")
            and source["authority"] == "informative"
            and source["role"] == "context"
            and not source["ids"]
            and source["id_field"] is None
        )
        if not source["path"].startswith("docs/contracts/") and not report_context:
            fail("sources require docs/contracts or identifier-free informative context under docs/reports")
        if source["path"] in paths or source["path"] == manifest_path:
            fail("duplicate or self-referencing source path")
        paths.add(source["path"])
        body = read_source(project, source["path"])
        size += len(body)
        if size > MAX_BUNDLE or hashlib.sha256(body).hexdigest() != source["sha256"]:
            fail("source bytes changed or package exceeds its bound")
        ids = source["ids"]
        if any(not isinstance(i, str) or IDENTIFIER.fullmatch(i) is None for i in ids) or len(ids) != len(set(ids)):
            fail("source identifiers are invalid or duplicated")
        if (source["authority"] == "normative" and source["path"].endswith(".json")
                and source["id_field"] is None):
            fail("normative JSON catalogs require exact identifier extraction")
        if source["id_field"] is not None:
            extracted = _catalog_ids(json.loads(body, object_pairs_hook=_unique_object), source["id_field"])
            if any(not isinstance(i, str) for i in extracted) or len(extracted) != len(set(extracted)) or set(extracted) != set(ids):
                fail("catalog inventory omits or duplicates source identifiers")
        elif any(i.encode() not in body for i in ids):
            fail("source identifier is absent from its declared document")
        if source["authority"] == "normative":
            if identifiers.intersection(ids):
                fail("multiple normative definitions own the same identifier")
            identifiers.update(ids)
            obligation_sources.update({identifier: source["sha256"] for identifier in ids})
        references.extend(source["references"])
    if any(not isinstance(p, str) or p not in paths for p in references):
        fail("source reference closure is incomplete")
    if specs:
        pair = inspect_pair_bytes(read_source(project, "docs/requirements.md"), read_source(project, "docs/design.md"))
        if not pair["requirements"]["managed"] or not pair["design"]["managed"]:
            fail("canonical source mappings require owner-managed specifications")
        reqs = {r["id"] for r in pair["requirements"]["records"]}
        feats = {f["id"]: set(f["requirements"]) for f in pair["design"]["records"]}
    seen = set()
    for row in value["coverage"]:
        if (not isinstance(row, dict) or set(row) != {"source_id", "kind", "disposition", "requirements", "features", "reason"}
                or not isinstance(row["source_id"], str)
                or row["source_id"] not in identifiers or row["source_id"] in seen
                or not isinstance(row["kind"], str) or row["kind"] not in {"acceptance", "scoped-check", "release-gate", "decision", "contract"}
                or not isinstance(row["disposition"], str) or row["disposition"] not in {"required", "deferred", "rejected"}
                or not isinstance(row["reason"], str) or not row["reason"].strip()
                or not isinstance(row["requirements"], list) or not isinstance(row["features"], list)):
            fail("coverage identity or disposition is invalid")
        seen.add(row["source_id"])
        for field, prefix in (("requirements", "REQ"), ("features", "FEAT")):
            entries = row[field]
            if (any(not isinstance(v, str) or re.fullmatch(prefix + r"-[0-9]{3,}", v) is None for v in entries)
                    or len(entries) != len(set(entries))):
                fail("coverage mappings require unique canonical identifiers")
        if row["disposition"] == "required" and (not row["requirements"] or not row["features"]):
            fail("required source obligations need requirement and feature mappings")
        if specs and (not set(row["requirements"]) <= reqs or any(f not in feats for f in row["features"])
                      or not set(row["requirements"]) <= set().union(*(feats[f] for f in row["features"]))):
            fail("source mapping disagrees with canonical requirements/design")
    if seen != identifiers:
        fail("every normative identifier needs an explicit coverage disposition")
    planning = validate_planning(value["planning"], paths, value["coverage"])
    obligation_basis = {row["source_id"]: {"source_sha256": obligation_sources[row["source_id"]],
                        "coverage_sha256": hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()}
                        for row in value["coverage"]}
    return {"sha256": expected_sha256, "coverage": value["coverage"], "obligation_basis": obligation_basis,
            "planning": planning,
            "paths": sorted(paths | {manifest_path}),
            "source_count": len(paths), "obligation_count": len(seen)}
