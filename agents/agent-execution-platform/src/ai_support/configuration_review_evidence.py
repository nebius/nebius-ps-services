"""Current merged GitHub content observations, never retained import authority."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from urllib.parse import quote

import httpx

from ai_support import configuration_review as policy
from ai_support import configuration_review_reader as reader
from ai_support.configuration_source import compile_configuration_source
from ai_support.contracts import canonical_json

PROFILE = "github-rest-2026-03-10-merged-content-explicit-users-v1"
_GIT_SHA = re.compile(r"[0-9a-f]{40}\Z")
_MODES = {
    "040000": "tree",
    "100644": "blob",
    "100755": "blob",
    "120000": "blob",
    "160000": "commit",
}
_FILE_LIMITS = {"application.yaml": 1024 * 1024, "release.yaml": 16 * 1024}


def _sha(value):
    if type(value) is not str or not _GIT_SHA.fullmatch(value):
        policy._fail("incomplete_read")
    return value


def _time(value):
    return policy._timestamp(value).isoformat()


async def _anchor(read, inputs, path, request_id):
    pr, _ = await read.get(path + "/pulls/" + request_id)
    branch = inputs.policy["target_branch"]
    ref, _ = await read.get(path + "/git/ref/heads/" + quote(branch, safe=""))
    if (
        reader._identity(pr["number"]) != request_id
        or reader._identity(pr["base"]["repo"]["id"]) != inputs.policy["repository_id"]
        or reader._identity(pr["head"]["repo"]["id"]) != inputs.policy["repository_id"]
        or pr["base"]["ref"] != branch
        or pr["merged"] is not True
        or pr["state"] != "closed"
        or pr["draft"] is not False
        or ref["ref"] != "refs/heads/" + branch
        or ref["object"]["type"] != "commit"
        or _sha(ref["object"]["sha"]) != _sha(pr["merge_commit_sha"])
    ):
        policy._fail("scope_mismatch")
    return {
        "request_id": request_id,
        "repository_id": inputs.policy["repository_id"],
        "target_branch": branch,
        "author_id": reader._identity(pr["user"]["id"]),
        "review_head_commit_sha": _sha(pr["head"]["sha"]),
        "merge_commit_sha": _sha(pr["merge_commit_sha"]),
        "merged_at": _time(pr["merged_at"]),
    }


async def _commit(read, path, sha):
    value, _ = await read.get(path + "/git/commits/" + sha)
    if _sha(value["sha"]) != sha or type(value["parents"]) is not list:
        policy._fail("incomplete_read")
    parents = [_sha(row["sha"]) for row in value["parents"]]
    if len(set(parents)) != len(parents) or sha in parents:
        policy._fail("incomplete_read")
    return {"sha": sha, "tree_sha": _sha(value["tree"]["sha"]), "parents": parents}


async def _tree(read, path, sha):
    value, _ = await read.get(path + "/git/trees/" + sha)
    if (
        _sha(value["sha"]) != sha
        or value["truncated"] is not False
        or type(value["tree"]) is not list
        or len(value["tree"]) > 1000
    ):
        policy._fail("incomplete_read")
    rows = {}
    for row in value["tree"]:
        name = policy._id(row["path"])
        if name in rows or name in {".", ".."} or "/" in name or "\x00" in name:
            policy._fail("incomplete_read")
        if type(row["mode"]) is not str or _MODES.get(row["mode"]) != row["type"]:
            policy._fail("incomplete_read")
        rows[name] = {
            "path": name,
            "mode": row["mode"],
            "type": row["type"],
            "sha": _sha(row["sha"]),
        }
    return rows


async def _source(read, inputs, path, commit, directory, raw_manifest):
    sha = commit["tree_sha"]
    trees = []
    for component in (*directory.split("/"), None):
        rows = await _tree(read, path, sha)
        trees.append({"sha": sha, "entries": [rows[key] for key in sorted(rows)]})
        if component is None:
            break
        selected = rows.get(component)
        if selected is None or selected["mode"] != "040000" or selected["type"] != "tree":
            policy._fail("invalid_source")
        sha = selected["sha"]
    if set(rows) != set(_FILE_LIMITS):
        policy._fail("invalid_source")
    files, blobs = [], []
    for name, limit in _FILE_LIMITS.items():
        row = rows[name]
        if row["type"] != "blob" or row["mode"] != "100644":
            policy._fail("invalid_source")
        raw = await read.raw(path + "/git/blobs/" + row["sha"], limit)
        # SHA-1 is the provider's Git object identity, not a security digest.
        framing = b"blob " + str(len(raw)).encode("ascii") + b"\0"
        if hashlib.sha1(framing + raw, usedforsecurity=False).hexdigest() != row["sha"]:
            policy._fail("invalid_source")
        files.append((name, raw))
        blobs.append({"path": name, "git_sha": row["sha"], "sha256": policy.digest(raw)})
    try:
        compiled = compile_configuration_source(
            files=tuple(files),
            raw_manifest=raw_manifest,
            expected_repository_binding_id=inputs.policy["repository_binding_id"],
            expected_environment_id=inputs.policy["environment_id"],
            expected_deployment_id=inputs.deployment_id,
        )
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise policy.ReviewError("invalid_source") from None
    if compiled.schema_sha256 != inputs.schema_sha256:
        policy._fail("observation_changed")
    projection = {
        "trees": trees,
        "blobs": blobs,
        "configuration_digest": compiled.payload_sha256,
        "release_manifest_digest": compiled.release_manifest_digest,
        "schema_sha256": compiled.schema_sha256,
        "payload_schema_sha256": compiled.payload_schema_sha256,
    }
    return tuple(files), compiled, projection


def _reviews(rows, inputs, anchor):
    result, seen = [], set()
    for row in rows:
        identity = reader._identity(row["id"])
        if identity in seen:
            policy._fail("incomplete_read")
        seen.add(identity)
        state = row["state"]
        if type(state) is not str or state not in {
            "APPROVED",
            "CHANGES_REQUESTED",
            "DISMISSED",
            "COMMENTED",
            "PENDING",
        }:
            policy._fail("incomplete_read")
        submitted = row.get("submitted_at")
        if submitted is None and state != "PENDING":
            policy._fail("incomplete_read")
        result.append(
            {
                "id": identity,
                "user_id": reader._identity(row["user"]["id"]),
                "state": state,
                "submitted_at": None if submitted is None else _time(submitted),
                "commit_id": _sha(row["commit_id"]),
            }
        )
    rule = inputs.policy["rules"][0]
    configured = set(rule["user_ids"])
    latest, timestamps = {}, set()
    for row in sorted(result, key=lambda item: (item["submitted_at"] or "", int(item["id"]))):
        user, state, submitted = row["user_id"], row["state"], row["submitted_at"]
        if state == "PENDING":
            if user in configured:
                policy._fail("approval_not_established")
            continue
        if (user, submitted) in timestamps:
            policy._fail("incomplete_read")
        timestamps.add((user, submitted))
        if state != "COMMENTED":
            if policy._timestamp(submitted) > policy._timestamp(anchor["merged_at"]):
                policy._fail("approval_not_established")
            # A dismissal is a new substantive state, never an older approval's resurrection.
            latest[user] = row
    if any(row["state"] == "CHANGES_REQUESTED" for row in latest.values()):
        policy._fail("approval_not_established")
    counted = sorted(
        (
            row
            for user, row in latest.items()
            if user in configured
            and user != anchor["author_id"]
            and row["state"] == "APPROVED"
            and row["commit_id"] == anchor["review_head_commit_sha"]
        ),
        key=lambda row: int(row["user_id"]),
    )
    if len(counted) < rule["required_approvals"]:
        policy._fail("approval_not_established")
    return sorted(result, key=lambda row: int(row["id"])), counted


async def _pass(read, inputs, request_id, directory, raw_manifest, prior, expected_route=None):
    repository, _ = await read.get("/repositories/" + inputs.policy["repository_id"])
    if reader._identity(repository["id"]) != inputs.policy["repository_id"]:
        policy._fail("scope_mismatch")
    owner, name = policy._id(repository["owner"]["login"]), policy._id(repository["name"])
    path = "/repos/" + quote(owner, safe="") + "/" + quote(name, safe="")
    if expected_route is not None and path != expected_route:
        policy._fail("observation_changed")
    before = await _anchor(read, inputs, path, request_id)
    branch = quote(inputs.policy["target_branch"], safe="")
    protection, _ = await read.get(path + "/branches/" + branch + "/protection")
    rules, _ = await read.get(path + "/rules/branches/" + branch)
    effective = {"active_rules": rules, "protection": reader._github_protection(protection)}
    policy._github_policy(effective, inputs)
    if effective["protection"]["required_pull_request_reviews"]["require_last_push_approval"]:
        policy._fail("unsupported_provider_policy")
    merged = await _commit(read, path, before["merge_commit_sha"])
    head = before["review_head_commit_sha"]
    if len(merged["parents"]) != 2 or merged["parents"][1] != head:
        policy._fail("scope_mismatch")
    base = merged["parents"][0]
    compare, _ = await read.get(path + "/compare/" + base + "..." + head)
    if _sha(compare["base_commit"]["sha"]) != base:
        policy._fail("scope_mismatch")
    review_base = _sha(compare["merge_base_commit"]["sha"])
    ancestry = None
    if prior is not None:
        value, _ = await read.get(path + "/compare/" + prior + "..." + merged["sha"])
        if (
            _sha(value["base_commit"]["sha"]) != prior
            or _sha(value["merge_base_commit"]["sha"]) != prior
            or value["status"] not in {"identical", "ahead"}
        ):
            policy._fail("scope_mismatch")
        ancestry = {
            "prior_commit_sha": prior,
            "merge_commit_sha": merged["sha"],
            "status": value["status"],
        }
    source_commit = await _commit(read, path, head)
    h_files, h_compiled, h_source = await _source(
        read, inputs, path, source_commit, directory, raw_manifest
    )
    m_files, m_compiled, m_source = await _source(
        read, inputs, path, merged, directory, raw_manifest
    )
    objects = {}
    for source in (h_source, m_source):
        for kind, rows, identity in (
            ("tree", source["trees"], "sha"),
            ("blob", source["blobs"], "git_sha"),
        ):
            for row in rows:
                key = (kind, row[identity])
                content = row["entries"] if kind == "tree" else row["sha256"]
                if key in objects and objects[key] != content:
                    policy._fail("observation_changed")
                objects[key] = content
    if (
        h_files != m_files
        or h_compiled.payload_bytes != m_compiled.payload_bytes
        or h_compiled.release_manifest_digest != m_compiled.release_manifest_digest
    ):
        policy._fail("invalid_source")
    reviews, counted = _reviews(
        await read.pages(path + "/pulls/" + request_id + "/reviews", "github"), inputs, before
    )
    after = await _anchor(read, inputs, path, request_id)
    if before != after:
        policy._fail("observation_changed")
    return {
        "repository_route": path,
        "anchor": before,
        "effective_policy": effective,
        "target_base_commit_sha": base,
        "review_base_commit_sha": review_base,
        "head_commit": source_commit,
        "merge_commit": merged,
        "ancestry": ancestry,
        "head_source": h_source,
        "merge_source": m_source,
        "review_state": reviews,
        "counted_approvals": counted,
    }, h_compiled


@dataclass(frozen=True, slots=True, repr=False)
class MergedConfigurationReviewObservation:
    evidence_bytes: bytes
    evidence_digest: str
    intent_bytes: bytes
    candidate_digest: str
    review_policy_digest: str
    input_sha256: tuple[tuple[str, str], ...]
    schema_sha256: str
    release_manifest_digest: str
    review_head_commit_sha: str
    merge_commit_sha: str
    target_base_commit_sha: str
    review_base_commit_sha: str
    counted_approvals: tuple[tuple[str, str], ...]
    provider_profile: str
    started_at: str
    completed_at: str
    qualified_for_runtime: bool = field(default=False, init=False)


async def read_configuration_review_evidence(
    *,
    raw_policy: bytes,
    raw_repository_binding: bytes,
    raw_service_binding: bytes,
    raw_reader_secret_ref: bytes,
    raw_expected_review_scope: bytes,
    expected_repository_binding_id: str,
    expected_environment_id: str,
    expected_deployment_id: str,
    review_request_id: str,
    application_directory: str,
    raw_manifest: bytes,
    reader_credential: bytes,
    tls_ca_pem: bytes,
    expected_tls_ca_sha256: str,
    prior_desired_commit_sha: str | None = None,
) -> MergedConfigurationReviewObservation:
    """Observe current exact merged content; no durable artifact or import permission."""
    try:
        inputs = policy._inputs(
            raw_policy=raw_policy,
            raw_repository_binding=raw_repository_binding,
            raw_service_binding=raw_service_binding,
            raw_reader_secret_ref=raw_reader_secret_ref,
            raw_expected_review_scope=raw_expected_review_scope,
            expected_repository_binding_id=expected_repository_binding_id,
            expected_environment_id=expected_environment_id,
            expected_deployment_id=expected_deployment_id,
            expected_tls_ca_sha256=expected_tls_ca_sha256,
        )
        if inputs.policy["provider"] != "github":
            policy._fail("unsupported_approval_provenance")
        policy.provider_id(review_request_id)
        policy._id(application_directory)
        parts = application_directory.split("/")
        if application_directory not in inputs.repository["allowed_config_paths"] or any(
            part in {"", ".", ".."} for part in parts
        ):
            policy._fail("scope_mismatch")
        if (
            len(parts) > 16
            or type(raw_manifest) is not bytes
            or not 0 < len(raw_manifest) <= 1024 * 1024
        ):
            policy._fail("input_limit_exceeded")
        if prior_desired_commit_sha is not None:
            _sha(prior_desired_commit_sha)
        async with reader._connection(inputs, reader_credential, tls_ca_pem) as (read, started):
            first, compiled = await _pass(
                read,
                inputs,
                review_request_id,
                application_directory,
                raw_manifest,
                prior_desired_commit_sha,
            )
            second, _ = await _pass(
                read,
                inputs,
                review_request_id,
                application_directory,
                raw_manifest,
                prior_desired_commit_sha,
                first["repository_route"],
            )
            if first != second:
                policy._fail("observation_changed")
            resolved = policy._policy_bytes(
                inputs, first["effective_policy"], policy.PROFILES["github"]
            )
            policy_digest = policy.digest(resolved)
            anchor = first["anchor"]
            intent = policy._intent_bytes(
                inputs,
                compiled,
                application_directory,
                review_request_id,
                first["target_base_commit_sha"],
                first["review_base_commit_sha"],
                anchor["review_head_commit_sha"],
                policy_digest,
            )
            completed = datetime.now(UTC).isoformat()
            evidence = canonical_json(
                {
                    "format_version": 1,
                    "provider_profile": PROFILE,
                    "input_sha256": inputs.input_sha256,
                    "schema_sha256": inputs.schema_sha256,
                    "release_manifest_digest": compiled.release_manifest_digest,
                    "reader_secret_ref": inputs.reader_secret_ref,
                    "tls_ca_sha256": inputs.tls_ca_sha256,
                    "review_policy_digest": policy_digest,
                    "candidate_digest": policy.digest(intent),
                    "started_at": started,
                    "completed_at": completed,
                    "snapshots": [first, second],
                    "response_sha256": read.hashes,
                }
            )
            if len(evidence) > policy.OBSERVATION_BYTES:
                policy._fail("input_limit_exceeded")
            read.remaining()
            return MergedConfigurationReviewObservation(
                evidence,
                policy.digest(evidence),
                intent,
                policy.digest(intent),
                policy_digest,
                tuple(sorted(inputs.input_sha256.items())),
                inputs.schema_sha256,
                compiled.release_manifest_digest,
                anchor["review_head_commit_sha"],
                anchor["merge_commit_sha"],
                first["target_base_commit_sha"],
                first["review_base_commit_sha"],
                tuple((row["user_id"], row["id"]) for row in first["counted_approvals"]),
                PROFILE,
                started,
                completed,
            )
    except policy.ReviewError:
        raise
    except (TimeoutError, httpx.TimeoutException):
        raise policy.ReviewError("deadline_exceeded") from None
    except (
        httpx.HTTPError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        RecursionError,
        OverflowError,
    ):
        raise policy.ReviewError("incomplete_read") from None
