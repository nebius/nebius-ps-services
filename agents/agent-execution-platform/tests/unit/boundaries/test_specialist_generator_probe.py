"""Independent closure controls; the Node command seam is not generation proof."""

import copy
import importlib.util
import json
from pathlib import Path

import pytest


@pytest.fixture
def probe(monkeypatch):
    project = Path(__file__).resolve().parents[3]
    monkeypatch.syspath_prepend(str(project / "tests/slice021"))
    path = project / "tests/slice021/generator_probe.py"
    spec = importlib.util.spec_from_file_location("specialist_generator_probe_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def candidate(probe, tmp_path):
    for relative in (
        "docs/contracts/schemas/domain.schema.json",
        "frontend/src/lib/generated/runtime.schema.json",
    ):
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((probe.PROJECT / relative).read_bytes())
    return tmp_path


def rewrite(root, relative, mutation):
    path = root / relative
    value = json.loads(path.read_bytes())
    mutation(value["$defs"])
    path.write_text(json.dumps(value))


def test_reviewed_extensions_preserve_original_closures_and_prior_api_probe(
    probe, candidate, monkeypatch
):
    calls = []
    monkeypatch.setattr(probe, "command", lambda argv, **kwargs: calls.append((argv, kwargs)))
    probe.closure(candidate, candidate)
    assert len(calls) == 1
    argv, kwargs = calls[0]
    assert argv[:2] == ["node", "-e"]
    assert argv[-2:] == [
        str(candidate / "tests/slice021/previous-api.txt"),
        str(candidate / "frontend/src/lib/generated/api.ts"),
    ]
    assert "Prior generated member changed" in argv[2]
    assert kwargs["label"] == "prior-api-members"


def test_current_generated_members_preserve_reviewed_predecessors(probe, tmp_path):
    probe.closure(probe.PROJECT, tmp_path)


@pytest.mark.parametrize(
    "mutation",
    [
        "extra",
        "missing_model",
        "missing_federation",
        "missing_activation",
        "missing_workspace",
        "missing_authoring",
        "missing_repository_checkout",
        "missing_case_control",
        "missing_cancellation_receipt",
        "old_definition",
    ],
)
def test_runtime_additions_do_not_weaken_original_or_new_closure_checks(
    probe, candidate, monkeypatch, mutation
):
    def change(definitions):
        if mutation == "extra":
            definitions["UndeclaredFixture"] = {"type": "object"}
        elif mutation == "old_definition":
            name = next(iter(probe.corpus()["previous_runtime_definitions"]))
            definitions[name] = {"type": "null"}
        else:
            name = {
                "missing_model": "ModelConnectionCreate",
                "missing_federation": "FederationConnection",
                "missing_activation": "FederationActivate",
                "missing_workspace": "CloudWorkspace",
                "missing_authoring": "AgentAuthoringOptions",
                "missing_repository_checkout": "RepositoryCheckout",
                "missing_case_control": "CaseControl",
                "missing_cancellation_receipt": "CancellationReceipt",
            }[mutation]
            del definitions[name]

    rewrite(candidate, "frontend/src/lib/generated/runtime.schema.json", change)
    calls = []
    monkeypatch.setattr(probe, "command", lambda *args, **kwargs: calls.append(args))
    with pytest.raises((AssertionError, KeyError)):
        probe.closure(candidate, candidate)
    assert calls == []


def test_new_unreviewed_transitive_definition_is_not_implicitly_admitted(
    probe, candidate, monkeypatch
):
    def change(definitions):
        definitions["UndeclaredFixture"] = {"type": "object"}
        node = copy.deepcopy(definitions["AgentAuthoringOptions"])
        node["properties"]["unreviewed"] = {"$ref": "#/$defs/UndeclaredFixture"}
        definitions["AgentAuthoringOptions"] = node

    for relative in (
        "docs/contracts/schemas/domain.schema.json",
        "frontend/src/lib/generated/runtime.schema.json",
    ):
        rewrite(candidate, relative, change)
    calls = []
    monkeypatch.setattr(probe, "command", lambda *args, **kwargs: calls.append(args))
    with pytest.raises(AssertionError):
        probe.closure(candidate, candidate)
    assert calls == []


@pytest.mark.parametrize(
    "name",
    [
        "WorkspaceMembership",
        "WorkspaceCapabilitySelection",
        "AccessProjectLifecycleCommand",
        "AccessRoleCreate",
        "AccessRoleUpdate",
        "ProjectModelConfigurationCommand",
        "ProjectModelOperation",
        "NativeResourceCommand",
        "AdminOperation",
        "SmtpConnectionTestReceipt",
        "ConnectionCommand",
        "WorkspaceLifecycleCommand",
        "WorkOperation",
    ],
)
@pytest.mark.parametrize("mutation", ["missing", "altered"])
def test_reviewed_access_and_control_roots_require_exact_canonical_definitions(
    probe, candidate, monkeypatch, name, mutation
):
    def change(definitions):
        if mutation == "missing":
            del definitions[name]
        else:
            definitions[name]["additionalProperties"] = True

    rewrite(candidate, "frontend/src/lib/generated/runtime.schema.json", change)
    calls = []
    monkeypatch.setattr(probe, "command", lambda *args, **kwargs: calls.append(args))
    with pytest.raises((AssertionError, KeyError)):
        probe.closure(candidate, candidate)
    assert calls == []


@pytest.mark.parametrize("mutation", ["missing", "altered"])
def test_case_message_requires_exact_canonical_definition(probe, candidate, monkeypatch, mutation):
    def change(definitions):
        if mutation == "missing":
            del definitions["CaseMessage"]
        else:
            definitions["CaseMessage"]["additionalProperties"] = True

    rewrite(candidate, "frontend/src/lib/generated/runtime.schema.json", change)
    calls = []
    monkeypatch.setattr(probe, "command", lambda *args, **kwargs: calls.append(args))
    with pytest.raises((AssertionError, KeyError)):
        probe.closure(candidate, candidate)
    assert calls == []


@pytest.mark.parametrize("target", ["Case", "UndeclaredFixture"])
def test_case_message_cannot_expand_runtime_closure(probe, candidate, monkeypatch, target):
    def change(definitions):
        if target == "UndeclaredFixture":
            definitions[target] = {"type": "object"}
        definitions["CaseMessage"]["properties"]["unreviewed"] = {"$ref": "#/$defs/" + target}

    for relative in (
        "docs/contracts/schemas/domain.schema.json",
        "frontend/src/lib/generated/runtime.schema.json",
    ):
        rewrite(candidate, relative, change)
    calls = []
    monkeypatch.setattr(probe, "command", lambda *args, **kwargs: calls.append(args))
    with pytest.raises(AssertionError):
        probe.closure(candidate, candidate)
    assert calls == []


def test_activation_command_cannot_accept_an_unreviewed_field(probe, candidate, monkeypatch):
    def change(definitions):
        definitions["FederationActivate"]["properties"]["caller_says_qualified"] = {
            "type": "boolean"
        }

    rewrite(candidate, "frontend/src/lib/generated/runtime.schema.json", change)
    calls = []
    monkeypatch.setattr(probe, "command", lambda *args, **kwargs: calls.append(args))
    with pytest.raises(AssertionError):
        probe.closure(candidate, candidate)
    assert calls == []


@pytest.mark.parametrize(
    "name",
    [
        "ProjectModelConfiguration",
        "ProjectModelConfigurationPage",
        "ProjectModelConfigurationCreate",
        "ProjectModelConfigurationRevision",
        "ProjectModelSettings",
        "SupportedModelSettings",
    ],
)
@pytest.mark.parametrize("mutation", ["missing", "changed"])
def test_each_public_model_configuration_definition_is_exact(
    probe, candidate, monkeypatch, name, mutation
):
    def change(definitions):
        if mutation == "missing":
            del definitions[name]
        else:
            definitions[name] = {"type": "null"}

    rewrite(candidate, "frontend/src/lib/generated/runtime.schema.json", change)
    calls = []
    monkeypatch.setattr(probe, "command", lambda *args, **kwargs: calls.append(args))
    with pytest.raises((AssertionError, KeyError)):
        probe.closure(candidate, candidate)
    assert calls == []


def test_private_approval_reference_is_not_admitted_by_public_model_extension(
    probe, candidate, monkeypatch
):
    def change(definitions):
        definitions["ModelConfigurationDraftApproval"] = {"type": "object"}
        definitions["ProjectModelSettings"]["properties"]["approval"] = {
            "$ref": "#/$defs/ModelConfigurationDraftApproval"
        }

    for relative in (
        "docs/contracts/schemas/domain.schema.json",
        "frontend/src/lib/generated/runtime.schema.json",
    ):
        rewrite(candidate, relative, change)
    calls = []
    monkeypatch.setattr(probe, "command", lambda *args, **kwargs: calls.append(args))
    with pytest.raises(AssertionError):
        probe.closure(candidate, candidate)
    assert calls == []


@pytest.mark.parametrize(
    "name",
    [
        "UploadAdmissionCreate",
        "ExtensionUploadReceipt",
        "UploadAdmission",
        "UploadComplete",
        "WorkspaceRevisionCreate",
        "WorkspaceRevision",
        "WorkspaceFilePage",
        "ModelConnectionOperation",
        "ModelConnectionCommand",
        "ProjectModelCredentialSubmission",
        "WorkspaceFile",
        "WorkspaceManifest",
        "WorkspaceManifestEntry",
    ],
)
@pytest.mark.parametrize("mutation", ["missing", "changed"])
def test_each_workspace_file_and_credential_definition_is_exact(
    probe, candidate, monkeypatch, name, mutation
):
    def change(definitions):
        if mutation == "missing":
            del definitions[name]
        else:
            definitions[name] = {"type": "null"}

    rewrite(candidate, "frontend/src/lib/generated/runtime.schema.json", change)
    calls = []
    monkeypatch.setattr(probe, "command", lambda *args, **kwargs: calls.append(args))
    with pytest.raises((AssertionError, KeyError)):
        probe.closure(candidate, candidate)
    assert calls == []


@pytest.mark.parametrize(
    "name",
    [
        "AccessGroup",
        "AccessGroupCreate",
        "AccessGroupUpdate",
        "AccessGroupPage",
        "AccessRole",
        "AccessRolePage",
        "AccessRoleAssignment",
        "AccessRoleAssignmentCreate",
        "AccessRoleAssignmentPage",
        "AccessMutationReceipt",
        "AccessScope",
    ],
)
@pytest.mark.parametrize("mutation", ["missing", "changed"])
def test_each_project_access_definition_is_exact(probe, candidate, monkeypatch, name, mutation):
    def change(definitions):
        if mutation == "missing":
            del definitions[name]
        else:
            definitions[name] = {"type": "null"}

    rewrite(candidate, "frontend/src/lib/generated/runtime.schema.json", change)
    calls = []
    monkeypatch.setattr(probe, "command", lambda *args, **kwargs: calls.append(args))
    with pytest.raises((AssertionError, KeyError)):
        probe.closure(candidate, candidate)
    assert calls == []


@pytest.mark.parametrize(
    "name",
    [
        "AccessMembershipPage",
        "AccessMembershipCommand",
        "ProjectMemberCandidatePage",
        "AccessMembership",
        "ProjectMemberCandidate",
    ],
)
@pytest.mark.parametrize("mutation", ["missing", "changed"])
def test_each_member_projection_definition_is_exact(probe, candidate, monkeypatch, name, mutation):
    def change(definitions):
        if mutation == "missing":
            del definitions[name]
        else:
            definitions[name] = {"type": "null"}

    rewrite(candidate, "frontend/src/lib/generated/runtime.schema.json", change)
    calls = []
    monkeypatch.setattr(probe, "command", lambda *args, **kwargs: calls.append(args))
    with pytest.raises((AssertionError, KeyError)):
        probe.closure(candidate, candidate)
    assert calls == []


@pytest.mark.parametrize(
    "name",
    [
        "CaseCreate",
        "Case",
        "CommandReceipt",
        "EventCursor",
        "WorkAuthorizationState",
        "WorkSteeringState",
    ],
)
@pytest.mark.parametrize("mutation", ["missing", "changed"])
def test_each_support_ticket_definition_is_exact(probe, candidate, monkeypatch, name, mutation):
    def change(definitions):
        if mutation == "missing":
            del definitions[name]
        else:
            definitions[name] = {"type": "null"}

    rewrite(candidate, "frontend/src/lib/generated/runtime.schema.json", change)
    calls = []
    monkeypatch.setattr(probe, "command", lambda *args, **kwargs: calls.append(args))
    with pytest.raises((AssertionError, KeyError)):
        probe.closure(candidate, candidate)
    assert calls == []


@pytest.mark.parametrize("mutation", ["additional_reference", "missing_reference"])
def test_support_ticket_closure_is_independent_of_generated_definitions(
    probe, candidate, monkeypatch, mutation
):
    def change(definitions):
        if mutation == "additional_reference":
            definitions["UndeclaredFixture"] = {"type": "object"}
            definitions["Case"]["properties"]["unreviewed"] = {"$ref": "#/$defs/UndeclaredFixture"}
        else:
            definitions["Case"]["properties"]["events_cursor"] = {"type": "string"}

    for relative in (
        "docs/contracts/schemas/domain.schema.json",
        "frontend/src/lib/generated/runtime.schema.json",
    ):
        rewrite(candidate, relative, change)
    calls = []
    monkeypatch.setattr(probe, "command", lambda *args, **kwargs: calls.append(args))
    with pytest.raises(AssertionError):
        probe.closure(candidate, candidate)
    assert calls == []
