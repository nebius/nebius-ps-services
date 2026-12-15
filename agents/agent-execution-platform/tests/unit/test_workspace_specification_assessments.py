"""Contract and transaction/transfer orchestration, without external services."""

import copy
import hashlib
import json
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from ai_support.cloud_workspaces import specification_assessments as api
from ai_support.cloud_workspaces import specification_readiness as parser
from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.domain import Domain

FIXTURE = (
    Path(__file__).parents[2] / "docs/contracts/fixtures/workspace-specification-readiness.json"
)
ALL = {
    "project.workspaces.read",
    "project.specifications.read",
    "project.specifications.write",
    "project.specifications.accept",
}


def sample(*, requirements=None):
    document = json.loads(FIXTURE.read_text())
    if requirements is not None:
        document["requirements"] = requirements
    contents = [document[key].encode() for key in ("requirements", "design")]
    scope = {
        "tenant_id": "tenant",
        "application_project_id": "project",
        "cloud_workspace_id": "workspace",
    }
    source = {
        **scope,
        "source_revision_id": "source",
        "source_manifest_digest": "a" * 64,
        **{
            name: {
                "file_id": name,
                "artifact_id": "artifact-" + name,
                "sha256": hashlib.sha256(raw).hexdigest(),
            }
            for name, raw in zip(("requirements", "design"), contents, strict=True)
        },
        "acceptance_ids": document["acceptance_ids"],
    }
    proposal = {
        **scope,
        "specification_id": "proposal",
        "revision": 1,
        "digest": hashlib.sha256(canonical_json(source)).hexdigest(),
    }
    preview, content = parser.build_preview(proposal, source, *contents)
    command = {
        "expected_revision": 1,
        "digest": proposal["digest"],
        "preview_digest": preview["preview_digest"],
        **document["semantic_review"],
    }
    return proposal, source, contents, preview, content, command


def test_public_contracts_accept_real_pure_parser_shapes_and_exact_compact_identity():
    proposal, _, contents, preview, raw, command = sample()
    registry = ContractRegistry()
    registry.validate("SpecificationReadinessPreview", preview)
    registry.validate("SpecificationReadinessAssessmentCreate", command)
    semantic_review, codes = parser.validate_review(command, preview, *contents)
    assert not preview["machine_blocking_codes"] and codes == []
    semantic, canonical, digest = parser.assessment_identity(
        "assessment",
        proposal,
        preview["preview_digest"],
        semantic_review,
        codes,
        {"tenant_id": "tenant", "principal_id": "person"},
        "2026-01-01T00:00:00.000000Z",
    )
    registry.validate("SpecificationReadinessAssessment", {**semantic, "digest": digest})
    assert hashlib.sha256(raw).hexdigest() == preview["preview_digest"]
    assert hashlib.sha256(canonical).hexdigest() == digest and "inventory" not in semantic
    assert (
        semantic_review["review_statement"]["anchors"][0]["sha256"]
        == hashlib.sha256(contents[0][:4]).hexdigest()
    )


@pytest.mark.parametrize("kind", ["sections", "acceptance"])
def test_blocked_preview_preserves_duplicate_structural_facts(kind):
    document = json.loads(FIXTURE.read_text())["requirements"]
    if kind == "sections":
        document = document.replace(
            "#### Acceptance Criteria\n",
            "#### Acceptance Criteria\n- AC-2: Preserve this first section.\n#### Acceptance Criteria\n",
        )
        blocker = "SPECIFICATION_SECTION_DUPLICATE"
    else:
        document = document.replace(
            "<!-- /REQUIREMENT", "- AC-1: Duplicate definition.\n<!-- /REQUIREMENT"
        )
        blocker = "SPECIFICATION_ID_DUPLICATE"
    preview = sample(requirements=document)[3]
    assert blocker in preview["machine_blocking_codes"]
    ContractRegistry().validate("SpecificationReadinessPreview", preview)


@pytest.mark.parametrize("value", [True, 1.0, 0, -1, 9007199254740992])
def test_revision_guards_reject_coercion_and_unsafe_values(value):
    with pytest.raises(HTTPException) as error:
        api.guards(
            {"expected_revision": value, "digest": "a" * 64}, {"revision": 1, "digest": "a" * 64}
        )
    assert error.value.status_code == 422


@pytest.mark.parametrize("missing", sorted(ALL - {"project.specifications.accept"}))
def test_independent_assessment_permissions_deny_before_sql(missing):
    events = []
    session = {
        "tenant_id": "tenant",
        "principal_id": "person",
        "expires_at": (datetime.now(UTC) + timedelta(minutes=1)).isoformat(),
        "project_permissions": {"permissions": sorted(ALL - {missing})},
    }
    service = api.SpecificationAssessments(
        SimpleNamespace(execute=lambda *_: events.append("sql")),
        None,
        session,
        "project",
        "workspace",
    )
    with pytest.raises(HTTPException) as error:
        service.authorize_review("project.specifications.write", documents=True, lock=True)
    assert error.value.status_code == 403 and events == []


class Harness:
    """Real route/parser/admission code; explicit in-memory persistence/transfer doubles."""

    def __init__(self, monkeypatch, *, available=True):
        self.proposal, self.source, self.contents, self.preview, _, self.command = sample()
        self.permissions, self.depth, self.transfers, self.after_read = set(ALL), 0, [], None
        self.saved, self.receipts, self.events = None, {}, []
        self.registry = ContractRegistry()
        owner = self

        class DB:
            def execute(self, statement, parameters):
                if "pg_advisory" in statement:
                    owner.events.append("admission-lock")
                    return None
                if statement.startswith("SELECT request_digest"):
                    owner.events.append("receipt-read")
                    return SimpleNamespace(fetchone=lambda: owner.receipts.get(parameters))
                if statement.startswith("INSERT INTO aep.idempotency_requests"):
                    owner.receipts[parameters[:5]] = (
                        parameters[5],
                        parameters[6],
                        parameters[7].obj,
                        parameters[8],
                        parameters[9],
                    )
                    owner.events.append("receipt-insert")
                    return SimpleNamespace(fetchone=lambda: (owner.receipts[parameters[:5]][2],))
                if "FROM aep.cloud_workspaces" in statement:
                    return SimpleNamespace(
                        fetchone=lambda: (
                            {
                                "owner_principal_id": "person",
                                "state": "active",
                                "visibility": "private",
                            },
                        )
                    )
                raise AssertionError(statement)

        class Service(api.SpecificationAssessments):
            def load(self, identity):
                if identity != owner.proposal["specification_id"]:
                    raise HTTPException(404)
                return copy.deepcopy(owner.proposal), copy.deepcopy(owner.source)

            def unassessed(self, _):
                if owner.saved is not None:
                    raise HTTPException(409)

            def save(self, record, content, preview):
                self.unassessed(record["proposal"]["specification_id"])
                owner.saved = record
                owner.events.append("assessment-insert")
                return 201, record, "/assessment"

            def assessment(self, identity):
                if owner.saved is None:
                    raise HTTPException(404)
                return owner.saved

        class DomainDouble:
            registry = owner.registry
            admitted = Domain.admitted
            lookup_admission = staticmethod(Domain.lookup_admission)

            @contextmanager
            def session(self, *_args, **_kwargs):
                owner.depth += 1
                try:
                    yield (
                        DB(),
                        {
                            "tenant_id": "tenant",
                            "principal_id": "person",
                            "expires_at": (datetime.now(UTC) + timedelta(minutes=1)).isoformat(),
                            "project_permissions": {"permissions": sorted(owner.permissions)},
                        },
                        [],
                    )
                finally:
                    owner.depth -= 1

            def mutation(self, request, _session, _permission, _origin):
                return request.headers["idempotency-key"]

        class Transfers:
            async def read_specification_document(self, _request, scope, file_id):
                assert owner.depth == 0 and scope == ("tenant", "project", "workspace")
                owner.transfers.append(file_id)
                if owner.after_read:
                    owner.after_read()
                return owner.contents[("requirements", "design").index(file_id)]

        async def body(request, definition, *, limit):
            raw = await request.body()
            if len(raw) > limit:
                raise HTTPException(413)
            value = strict_json(raw, max_bytes=limit)
            try:
                return owner.registry.validate(definition, value)
            except ValueError:
                raise HTTPException(422) from None

        def query(request, allowed=()):
            if set(request.query_params) - set(allowed) or any(
                len(request.query_params.getlist(k)) != 1 for k in request.query_params
            ):
                raise HTTPException(400)

        from starlette.responses import JSONResponse

        app = FastAPI()
        monkeypatch.setattr(api, "SpecificationAssessments", Service)
        api.install_routes(
            app,
            DomainDouble(),
            Transfers() if available else None,
            body=body,
            query=query,
            output=lambda name, value: JSONResponse(owner.registry.validate(name, value)),
            admitted_response=lambda result: JSONResponse(result[1], status_code=result[0]),
            origin="https://example.invalid",
        )
        self.client = TestClient(app)
        self.base = (
            "/v1/tenants/tenant/projects/project/workspaces/workspace/specifications/proposal"
        )

    def post(self, command=None, key="original-key-1234"):
        return self.client.post(
            self.base + "/readiness-assessment",
            json=command or self.command,
            headers={"Idempotency-Key": key},
        )


def test_route_reads_between_transactions_and_historical_replay_has_zero_io(monkeypatch):
    harness = Harness(monkeypatch)
    first = harness.post()
    assert first.status_code == 201
    assert harness.transfers == ["requirements", "design"]
    assert harness.post().json() == first.json()
    assert harness.transfers == ["requirements", "design"]
    assert harness.events.count("assessment-insert") == harness.events.count("receipt-insert") == 1
    assert harness.post(key="different-key-123").status_code == 409
    assert harness.client.get(harness.base + "/readiness-assessment").json() == first.json()
    assert harness.transfers == ["requirements", "design"]


@pytest.mark.parametrize("field", ["revision", "anchor"])
def test_historical_assessment_cannot_normalize_integral_float_input(monkeypatch, field):
    harness = Harness(monkeypatch)
    assert harness.post().status_code == 201
    malformed = copy.deepcopy(harness.command)
    if field == "revision":
        malformed["expected_revision"] = 1.0
    else:
        malformed["review_statement"]["anchors"][0]["start_byte"] = 0.0
    assert canonical_json(malformed) == canonical_json(harness.command)
    before = list(harness.events)
    assert harness.post(malformed).status_code == 422
    assert harness.events == before and len(harness.transfers) == 2


@pytest.mark.parametrize(
    "value",
    [
        {"nested": [float("inf")]},
        {"nested": [1.0]},
        {"nested": [9007199254740992]},
        {"text": "bad\x00text"},
        {"text": "bad\ud800text"},
    ],
)
def test_command_scalar_validation_is_exact_before_canonical_lookup(value):
    with pytest.raises(HTTPException) as error:
        api.checked_command(value)
    assert error.value.status_code == 422


@pytest.mark.parametrize("missing", sorted(ALL - {"project.specifications.accept"}))
def test_current_permission_denial_precedes_replay_and_transfer(monkeypatch, missing):
    harness = Harness(monkeypatch)
    assert harness.post().status_code == 201
    before = len(harness.events)
    harness.permissions.remove(missing)
    assert harness.post().status_code == 403
    assert len(harness.events) == before and len(harness.transfers) == 2


def test_lost_authority_during_transfer_leaves_no_fact_or_receipt(monkeypatch):
    harness = Harness(monkeypatch)
    harness.after_read = lambda: harness.permissions.discard("project.specifications.write")
    assert harness.post().status_code == 403
    assert harness.saved is None and harness.receipts == {}


def test_stale_preview_does_not_persist_and_new_runtime_absence_is_unavailable(monkeypatch):
    harness = Harness(monkeypatch)
    assert harness.post({**harness.command, "preview_digest": "f" * 64}).status_code == 409
    assert harness.saved is None and harness.receipts == {}
    unavailable = Harness(monkeypatch, available=False)
    assert unavailable.post().status_code == 503
    assert unavailable.saved is None and unavailable.receipts == {}


def test_preview_query_is_closed_and_requires_safe_exact_revision(monkeypatch):
    harness = Harness(monkeypatch)
    path = harness.base + "/readiness-preview"
    good = "?expected_revision=1&digest=" + harness.proposal["digest"]
    for suffix, status in [
        ("", 422),
        (good + "&extra=1", 400),
        (good + "&digest=x", 400),
        (good.replace("revision=1", "revision=1.0"), 422),
        (good.replace("revision=1", "revision=2"), 409),
    ]:
        assert harness.client.get(path + suffix).status_code == status
    assert harness.transfers == []
    response = harness.client.get(path + good)
    assert response.status_code == 200 and response.json() == harness.preview
    assert harness.saved is None and harness.receipts == {}
