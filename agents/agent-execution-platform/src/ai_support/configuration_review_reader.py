"""Fixed, bounded provider GET observations; no review or import authority."""

from __future__ import annotations

import asyncio
import re
import ssl
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

import httpx

from ai_support import configuration_review as policy
from ai_support.contracts import canonical_json

_RESPONSE_BYTES = 1024 * 1024
_CLEANUP_SECONDS = 5
_CA_CERTIFICATES = re.compile(
    rb"\s*(?:-----BEGIN CERTIFICATE-----\r?\n[A-Za-z0-9+/=\r\n]+-----END CERTIFICATE-----\s*)+\Z"
)
_LINK = re.compile(r'<([^<>]+)>;\s*rel="(first|prev|next|last)"\Z')


def _identity(value):
    if type(value) is not int or not 1 <= value <= policy.MAX_INTEGER:
        policy._fail("incomplete_read")
    return str(value)


def _users(rows):
    if type(rows) is not list or len(rows) > 1000:
        policy._fail("incomplete_read")
    return policy._ids([_identity(row["id"]) for row in rows], empty=True)


def _sort(rows):
    identities = [row["id"] for row in rows]
    if len(set(identities)) != len(identities):
        policy._fail("incomplete_read")
    return sorted(rows, key=lambda row: int(row["id"]))


def _tls(ca_pem, expected):
    policy._sha(expected)
    if type(ca_pem) is not bytes or not 0 < len(ca_pem) <= _RESPONSE_BYTES:
        policy._fail("input_limit_exceeded")
    if policy.digest(ca_pem) != expected or not _CA_CERTIFICATES.fullmatch(ca_pem):
        policy._fail("invalid_tls_profile")
    try:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = True
        context.verify_mode = ssl.CERT_REQUIRED
        if context.cert_store_stats()["x509"] != 0 or context.keylog_filename is not None:
            policy._fail("invalid_tls_profile")
        context.load_verify_locations(cadata=ca_pem.decode("ascii"))
        if context.cert_store_stats()["x509_ca"] < 1:
            policy._fail("invalid_tls_profile")
        return context
    except (ssl.SSLError, UnicodeError, ValueError):
        raise policy.ReviewError("invalid_tls_profile") from None


def _endpoint(inputs):
    endpoint = inputs.service["endpoint"]
    parsed = urlsplit(endpoint)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or any(ord(char) < 33 or ord(char) == 127 for char in endpoint)
        or "%" in parsed.netloc
        or "\\" in endpoint
    ):
        policy._fail("invalid_endpoint")
    # Reject normalization at the protected boundary, including trailing slash.
    if inputs.policy["provider"] == "gitlab":
        if parsed.path != "/api/v4":
            policy._fail("invalid_endpoint")
    elif parsed.path not in {"", "/api/v3"}:
        policy._fail("invalid_endpoint")
    _ = parsed.port
    return endpoint


class _Read:
    def __init__(self, client, endpoint, deadline):
        self.client = client
        self.endpoint = endpoint
        self.deadline = deadline
        self.bytes_read = 0
        self.hashes = []

    def remaining(self):
        remaining = self.deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            policy._fail("deadline_exceeded")
        return remaining

    async def get(self, path, page=None):
        raw, headers = await self._body(path, page=page)
        return policy._json(raw, _RESPONSE_BYTES), headers

    async def raw(self, path, limit):
        raw, _ = await self._body(path, limit=limit, raw_blob=True)
        return raw

    async def _body(self, path, *, page=None, limit=_RESPONSE_BYTES, raw_blob=False):
        if len(self.hashes) >= 128:
            policy._fail("input_limit_exceeded")
        url = self.endpoint + path
        if page is not None:
            url += "?" + urlencode({"per_page": 100, "page": page})
        async with self.client.stream(
            "GET",
            url,
            timeout=self.remaining(),
            follow_redirects=False,
            headers={"Accept": "application/vnd.github.raw+json"} if raw_blob else None,
        ) as response:
            if response.status_code != 200:
                policy._fail("incomplete_read")
            if (
                len(response.headers.get_list("content-encoding")) > 1
                or response.headers.get("content-encoding", "identity").lower() != "identity"
            ):
                policy._fail("incomplete_read")
            lengths = response.headers.get_list("content-length")
            if (
                len(lengths) > 1
                or lengths
                and (
                    not lengths[0].isascii()
                    or not lengths[0].isdigit()
                    or len(lengths[0]) > 10
                    or int(lengths[0]) > limit
                )
            ):
                policy._fail("input_limit_exceeded")
            raw = bytearray()
            async for chunk in response.aiter_raw():
                self.remaining()
                if (
                    len(chunk) > limit - len(raw)
                    or len(chunk) > policy.OBSERVATION_BYTES - self.bytes_read
                ):
                    policy._fail("input_limit_exceeded")
                raw.extend(chunk)
                self.bytes_read += len(chunk)
            self.remaining()
            self.hashes.append(policy.digest(bytes(raw)))
            headers = response.headers
        self.remaining()
        return bytes(raw), headers

    def _links(self, headers, path):
        links = {}
        for header in headers.get_list("link"):
            if len(header) > 16 * 1024:
                policy._fail("incomplete_read")
            for part in header.split(","):
                match = _LINK.fullmatch(part.strip())
                if match is None or match[2] in links:
                    policy._fail("incomplete_read")
                target = urlsplit(match[1])
                expected = urlsplit(self.endpoint + path)
                if (
                    (target.scheme, target.netloc, target.path)
                    != (expected.scheme, expected.netloc, expected.path)
                    or target.fragment
                    or target.username
                    or target.password
                ):
                    policy._fail("incomplete_read")
                pairs = parse_qsl(target.query, keep_blank_values=True, strict_parsing=True)
                if len(pairs) != 2 or dict(pairs).keys() != {"page", "per_page"}:
                    policy._fail("incomplete_read")
                query = dict(pairs)
                if query["per_page"] != "100" or not re.fullmatch(r"[1-9][0-9]?", query["page"]):
                    policy._fail("incomplete_read")
                links[match[2]] = int(query["page"])
        return links

    async def pages(self, path, provider):
        result, seen = [], set()
        for page in range(1, 11):
            rows, headers = await self.get(path, page)
            if type(rows) is not list or len(rows) > 100:
                policy._fail("incomplete_read")
            for row in rows:
                if type(row) is not dict:
                    policy._fail("incomplete_read")
                identity = canonical_json(row.get("id", row))
                if identity in seen:
                    policy._fail("incomplete_read")
                seen.add(identity)
                result.append(row)
            links = self._links(headers, path)
            if provider == "gitlab":
                for name in ("x-page", "x-per-page", "x-next-page"):
                    if len(headers.get_list(name)) != 1:
                        policy._fail("incomplete_read")
                if headers["x-page"] != str(page) or headers["x-per-page"] != "100":
                    policy._fail("incomplete_read")
                next_page = headers["x-next-page"]
                if next_page not in {"", str(page + 1)}:
                    policy._fail("incomplete_read")
                if "next" in links and links["next"] != (page + 1 if next_page else 0):
                    policy._fail("incomplete_read")
                complete = next_page == ""
            else:
                complete = "next" not in links
                if not complete and links["next"] != page + 1:
                    policy._fail("incomplete_read")
            if (
                "first" in links
                and links["first"] != 1
                or "prev" in links
                and links["prev"] != page - 1
                or "last" in links
                and not page <= links["last"] <= 10
                or "last" in links
                and complete
                and links["last"] != page
                or "last" in links
                and not complete
                and links["last"] <= page
            ):
                policy._fail("incomplete_read")
            if complete:
                return result
            if not rows:
                policy._fail("incomplete_read")
        policy._fail("incomplete_read")


async def _gitlab_anchor(read, inputs, request_id):
    project = "/projects/" + inputs.policy["repository_id"]
    repository, _ = await read.get(project)
    mr, _ = await read.get(project + "/merge_requests/" + request_id)
    refs = mr["diff_refs"]
    anchor = {
        "repository_id": _identity(repository["id"]),
        "request_id": _identity(mr["iid"]),
        "source_repository_id": _identity(mr["source_project_id"]),
        "target_repository_id": _identity(mr["target_project_id"]),
        "target_branch": mr["target_branch"],
        "state": mr["state"],
        "draft": mr["draft"],
        "author_id": _identity(mr["author"]["id"]),
        "target_base_commit_sha": refs["start_sha"],
        "review_base_commit_sha": refs["base_sha"],
        "review_head_commit_sha": refs["head_sha"],
        "merged_commit_sha": mr["merge_commit_sha"],
        "merged": mr["state"] == "merged",
        "merge_status": mr["merge_status"],
        "detailed_merge_status": mr["detailed_merge_status"],
    }
    policy._anchor(anchor, inputs)
    if (
        anchor["request_id"] != request_id
        or _identity(mr["project_id"]) != inputs.policy["repository_id"]
    ):
        policy._fail("scope_mismatch")
    return anchor


def _levels(rows):
    if type(rows) is not list or len(rows) > 1000:
        policy._fail("incomplete_read")
    result = []
    allowed = {
        "id",
        "access_level",
        "access_level_description",
        "user_id",
        "group_id",
        "deploy_key_id",
        "member_role_id",
    }
    for row in rows:
        if set(row) - allowed or any(
            row.get(key) is not None
            for key in ("user_id", "group_id", "deploy_key_id", "member_role_id")
        ):
            policy._fail("unsupported_provider_policy")
        result.append({"id": _identity(row["id"]), "access_level": row["access_level"]})
    return _sort(result)


def _regular(row):
    if (
        row["rule_type"] != "regular"
        or row["groups"] != []
        or row["contains_hidden_groups"] is not False
        or row.get("report_type") is not None
    ):
        policy._fail("unsupported_provider_policy")


async def _gitlab_snapshot(read, inputs, request_id):
    before = await _gitlab_anchor(read, inputs, request_id)
    base = "/projects/" + inputs.policy["repository_id"]
    protections = []
    for row in await read.pages(base + "/protected_branches", "gitlab"):
        allowed = {
            "id",
            "name",
            "inherited",
            "allow_force_push",
            "code_owner_approval_required",
            "push_access_levels",
            "merge_access_levels",
            "unprotect_access_levels",
        }
        if set(row) - allowed:
            policy._fail("unsupported_provider_policy")
        protections.append(
            {
                "id": _identity(row["id"]),
                "name": row["name"],
                "inherited": row["inherited"],
                "allow_force_push": row["allow_force_push"],
                "code_owner_approval_required": row["code_owner_approval_required"],
                **{
                    name: _levels(row[name])
                    for name in (
                        "push_access_levels",
                        "merge_access_levels",
                        "unprotect_access_levels",
                    )
                },
            }
        )
    protections = _sort(protections)
    target = [row for row in protections if row["name"] == inputs.policy["target_branch"]]
    if len(target) != 1:
        policy._fail("unsupported_provider_policy")
    rules, eligible = [], {}
    for row in await read.pages(base + "/approval_rules", "gitlab"):
        applies = policy._boolean(row["applies_to_all_protected_branches"])
        branches = _users(row["protected_branches"])
        if not applies and target[0]["id"] not in branches:
            continue
        _regular(row)
        identity = _identity(row["id"])
        eligible[identity] = _users(row["eligible_approvers"])
        rules.append(
            {
                "id": identity,
                "rule_type": row["rule_type"],
                "users": _users(row["users"]),
                "approvals_required": row["approvals_required"],
                "applies_to_all_protected_branches": applies,
                "protected_branch_ids": branches,
            }
        )
    rules = _sort(rules)
    settings, _ = await read.get(base + "/merge_request_approval_setting")
    state, _ = await read.get(base + "/merge_requests/" + request_id + "/approval_state")
    state_rules = []
    for row in state["rules"]:
        _regular(row)
        identity = _identity(row["id"])
        users = _users(row["eligible_approvers"])
        if identity not in eligible:
            policy._fail("unsupported_provider_policy")
        source_rule = row.get("source_rule")
        state_rules.append(
            {
                "id": identity,
                "rule_type": row["rule_type"],
                "users": _users(row["users"]),
                "eligible_approvers": users,
                "approvals_required": row["approvals_required"],
                "approved": row["approved"],
                "approved_by": _users(row["approved_by"]),
                "overridden": row["overridden"],
                "source_rule": None if source_rule is None else _identity(source_rule["id"]),
            }
        )
    after = await _gitlab_anchor(read, inputs, request_id)
    if before != after:
        policy._fail("observation_changed")
    result = {
        "anchor": before,
        "effective_policy": {"protections": protections, "rules": rules, "settings": settings},
        "review_state": {
            "approval_rules_overwritten": state["approval_rules_overwritten"],
            "rules": _sort(state_rules),
            "project_eligible_approvers": _sort(
                [
                    {"id": identity, "eligible_approvers": users}
                    for identity, users in eligible.items()
                ]
            ),
        },
    }
    policy._snapshot(result, inputs)
    return result


def _actors(value):
    if value is None:
        return None
    if type(value) is not dict or set(value) - {
        "users",
        "teams",
        "apps",
        "url",
        "users_url",
        "teams_url",
        "apps_url",
    }:
        policy._fail("unsupported_provider_policy")
    return {key: _users(value[key]) for key in ("users", "teams", "apps")}


async def _github_anchor(read, inputs, request_id):
    repository, _ = await read.get("/repositories/" + inputs.policy["repository_id"])
    owner, name = repository["owner"]["login"], repository["name"]
    policy._id(owner)
    policy._id(name)
    path = "/repos/" + quote(owner, safe="") + "/" + quote(name, safe="")
    pr, _ = await read.get(path + "/pulls/" + request_id)
    base, head = pr["base"], pr["head"]
    policy._commit(base["sha"])
    policy._commit(head["sha"])
    comparison, _ = await read.get(path + "/compare/" + base["sha"] + "..." + head["sha"])
    if comparison["base_commit"]["sha"] != base["sha"]:
        policy._fail("scope_mismatch")
    anchor = {
        "repository_id": _identity(repository["id"]),
        "request_id": _identity(pr["number"]),
        "source_repository_id": _identity(head["repo"]["id"]),
        "target_repository_id": _identity(base["repo"]["id"]),
        "target_branch": base["ref"],
        "state": pr["state"],
        "draft": pr["draft"],
        "author_id": _identity(pr["user"]["id"]),
        "target_base_commit_sha": base["sha"],
        "review_base_commit_sha": comparison["merge_base_commit"]["sha"],
        "review_head_commit_sha": head["sha"],
        "merged_commit_sha": pr["merge_commit_sha"],
        "merged": pr["merged"],
        "merge_status": pr["mergeable_state"],
        "detailed_merge_status": None,
    }
    policy._anchor(anchor, inputs)
    if anchor["request_id"] != request_id:
        policy._fail("scope_mismatch")
    return anchor, path


def _github_protection(value):
    allowed = {
        "url",
        "enforce_admins",
        "allow_force_pushes",
        "allow_deletions",
        "required_pull_request_reviews",
        "restrictions",
        "required_status_checks",
        "required_linear_history",
        "required_conversation_resolution",
        "lock_branch",
        "allow_fork_syncing",
    }
    if type(value) is not dict or set(value) - allowed:
        policy._fail("unsupported_provider_policy")

    def enabled(item):
        if type(item) is not dict or set(item) - {"enabled", "url"}:
            policy._fail("unsupported_provider_policy")
        return policy._boolean(item["enabled"])

    reviews = value["required_pull_request_reviews"]
    review_fields = {
        "dismiss_stale_reviews",
        "require_code_owner_reviews",
        "required_approving_review_count",
        "require_last_push_approval",
        "bypass_pull_request_allowances",
        "dismissal_restrictions",
    }
    if type(reviews) is not dict or set(reviews) - review_fields - {"url"}:
        policy._fail("unsupported_provider_policy")
    review_projection = {
        key: reviews[key]
        for key in review_fields - {"bypass_pull_request_allowances", "dismissal_restrictions"}
    }
    for key in ("bypass_pull_request_allowances", "dismissal_restrictions"):
        review_projection[key] = _actors(reviews[key])
        if review_projection[key] is None:
            policy._fail("unsupported_provider_policy")
    other = {
        key: enabled(value[key])
        for key in (
            "required_linear_history",
            "required_conversation_resolution",
            "lock_branch",
            "allow_fork_syncing",
        )
    }
    checks = value["required_status_checks"]
    if checks is None:
        other["required_status_checks"] = None
    else:
        if set(checks) - {
            "url",
            "strict",
            "contexts",
            "checks",
            "contexts_url",
            "enforcement_level",
        }:
            policy._fail("unsupported_provider_policy")
        if "enforcement_level" in checks and checks["enforcement_level"] != "everyone":
            policy._fail("unsupported_provider_policy")
        if len(set(checks["contexts"])) != len(checks["contexts"]):
            policy._fail("incomplete_read")
        normalized = [
            {
                "context": row["context"],
                "app_id": None if row["app_id"] is None else _identity(row["app_id"]),
            }
            for row in checks["checks"]
        ]
        if len({(row["context"], row["app_id"]) for row in normalized}) != len(normalized):
            policy._fail("incomplete_read")
        other["required_status_checks"] = {
            "strict": checks["strict"],
            "contexts": sorted(checks["contexts"]),
            "checks": sorted(normalized, key=lambda row: (row["context"], row["app_id"] or "")),
        }
    return {
        **{
            key: enabled(value[key])
            for key in ("enforce_admins", "allow_force_pushes", "allow_deletions")
        },
        "required_pull_request_reviews": review_projection,
        "restrictions": _actors(value["restrictions"]),
        "other_rules": other,
    }


async def _github_snapshot(read, inputs, request_id):
    before, path = await _github_anchor(read, inputs, request_id)
    branch = quote(inputs.policy["target_branch"], safe="")
    protection, _ = await read.get(path + "/branches/" + branch + "/protection")
    active_rules = await read.pages(path + "/rules/branches/" + branch, "github")
    if active_rules:
        policy._fail("unsupported_provider_policy")
    reviews = []
    for row in await read.pages(path + "/pulls/" + request_id + "/reviews", "github"):
        reviews.append(
            {
                "id": _identity(row["id"]),
                "user_id": _identity(row["user"]["id"]),
                "state": row["state"],
                "submitted_at": row["submitted_at"],
                "commit_id": row["commit_id"],
            }
        )
    after, final_path = await _github_anchor(read, inputs, request_id)
    if before != after or final_path != path:
        policy._fail("observation_changed")
    result = {
        "anchor": before,
        "effective_policy": {"active_rules": [], "protection": _github_protection(protection)},
        "review_state": _sort(reviews),
    }
    policy._snapshot(result, inputs)
    return result


class ReviewCleanupPending(RuntimeError):
    """Retain the concrete client owner; recovery performs cleanup only."""

    def __init__(self, owner):
        super().__init__("configuration_review_cleanup_unconfirmed")
        self.owner = owner


class _ClientOwner:
    def __init__(self, client):
        self.client, self.task, self.quiet = client, None, False

    def __repr__(self):
        return "<PrivateConfigurationReviewClient>"

    async def close(self):
        """Boundedly observe one retained cleanup task; failure stays uncertain."""
        if self.quiet:
            return True
        if self.task is None:
            # A failed transport close may have detached unresolved connections.
            # Repeating whole-client cleanup cannot prove those owners stopped.
            pending = self.client.__aexit__(None, None, None)
            try:
                self.task = asyncio.create_task(pending)
            except BaseException:
                pending.close()
                return False
        until = asyncio.get_running_loop().time() + _CLEANUP_SECONDS
        cancelled = False
        while not self.task.done():
            remaining = until - asyncio.get_running_loop().time()
            if remaining <= 0:
                return False
            try:
                await asyncio.wait((self.task,), timeout=remaining)
            except asyncio.CancelledError:
                cancelled = True
        try:
            self.task.result()
        except BaseException:
            return False
        self.quiet = True
        if cancelled:
            raise asyncio.CancelledError
        return True


@asynccontextmanager
async def _connection(inputs, reader_credential, tls_ca_pem):
    if (
        type(reader_credential) is not bytes
        or not 0 < len(reader_credential) <= 16 * 1024
        or any(not 0x21 <= value <= 0x7E for value in reader_credential)
    ):
        policy._fail("invalid_credential")
    endpoint = _endpoint(inputs)
    context = _tls(tls_ca_pem, inputs.tls_ca_sha256)
    provider = inputs.policy["provider"]
    headers = {"Accept": "application/json", "Accept-Encoding": "identity"}
    credential = reader_credential.decode("ascii")
    if provider == "gitlab":
        headers["PRIVATE-TOKEN"] = credential
    else:
        headers.update(
            {
                "Authorization": "Bearer " + credential,
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2026-03-10",
            }
        )
    deadline = asyncio.get_running_loop().time() + min(
        inputs.repository["max_operation_seconds"], 60
    )
    started = datetime.now(UTC).isoformat()
    async with asyncio.timeout_at(deadline):
        client = httpx.AsyncClient(
            verify=context,
            trust_env=False,
            follow_redirects=False,
            limits=httpx.Limits(max_connections=1, max_keepalive_connections=0),
            headers=headers,
        )
        owner = _ClientOwner(client)
        try:
            await client.__aenter__()
            read = _Read(client, endpoint, deadline)
            yield read, started
        finally:
            if not await owner.close():
                raise ReviewCleanupPending(owner) from None


async def read_configuration_review(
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
    reader_credential: bytes,
    tls_ca_pem: bytes,
    expected_tls_ca_sha256: str,
) -> policy.ResolvedConfigurationReviewPolicy:
    """Read two complete bounded snapshots with explicit credential and CA inputs.

    The caller owns protected secret resolution. There is deliberately no public
    mutable client/context/transport injection, and no approved-review result.
    """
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
        policy.provider_id(review_request_id)
        provider = inputs.policy["provider"]
        async with _connection(inputs, reader_credential, tls_ca_pem) as (read, started):
            snapshot = _gitlab_snapshot if provider == "gitlab" else _github_snapshot
            first = await snapshot(read, inputs, review_request_id)
            second = await snapshot(read, inputs, review_request_id)
            if first != second:
                policy._fail("observation_changed")
            result = policy._resolve(
                inputs,
                canonical_json(
                    {
                        "format_version": 1,
                        "provider_profile": policy.PROFILES[provider],
                        "input_sha256": inputs.input_sha256,
                        "reader_secret_ref": inputs.reader_secret_ref,
                        "tls_ca_sha256": expected_tls_ca_sha256,
                        "started_at": started,
                        "completed_at": datetime.now(UTC).isoformat(),
                        "snapshots": [first, second],
                        "response_sha256": read.hashes,
                    }
                ),
            )
            read.remaining()
            return result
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
