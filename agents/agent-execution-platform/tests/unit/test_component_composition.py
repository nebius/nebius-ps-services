"""Shared policy consumers retain independent inert component boundaries."""

import copy
import json
from dataclasses import replace
from pathlib import Path

import pytest
from tests.fixtures.task_context import documents as context_documents
from tests.fixtures.task_context import reseal
from tests.unit.test_configuration_references import documents
from tests.unit.test_knowledge_records import documents as source_documents
from tests.unit.test_knowledge_source_selection import arguments, deny_io
from tests.unit.test_memory_admission import arguments as memory_arguments
from tests.unit.test_retrieval_fusion import budget as retrieval_budget

from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.knowledge.source_selection import select_markdown_source_profile
from ai_support.memory.admission import _bind_memory_extraction
from ai_support.task_context.snapshot import inspect_head

ROOT = Path(__file__).resolve().parents[2]


def knowledge_arguments(amount):
    profile, declarations, manifest = documents()
    budget = profile["spec"]["agent_budget_profiles"][0]
    if amount == "missing":
        budget.pop("max_model_calls")
    else:
        budget["max_model_calls"] = amount
    budget["max_model_steps"] = 2
    budget["max_tool_calls"] = 3
    declarations["sources"] = [source_documents()[0]]
    return arguments((profile, declarations, manifest), ContractRegistry())


def context_head(amount):
    docs = context_documents()
    if amount == "missing":
        docs.launch["budget"].pop("max_model_calls")
    else:
        docs.launch["budget"]["max_model_calls"] = amount
    docs.launch["budget"]["max_model_steps"] = 2
    docs.launch["budget"]["max_tool_calls"] = 3
    reseal(docs.head, "original_launch", docs.launch)
    return canonical_json(docs.head)


@pytest.mark.parametrize("amount", [1, 10000])
def test_knowledge_retained_selection_consumes_explicit_model_call_ceiling(amount, monkeypatch):
    inputs = knowledge_arguments(amount)
    before = copy.deepcopy(inputs["registry"].schema)
    with monkeypatch.context() as patch:
        attempted = deny_io(patch)
        result = select_markdown_source_profile(**inputs)
    assert attempted == []
    assert result.source_profile_id == "source-example"
    assert inputs["registry"].schema == before
    assert (
        json.loads(inputs["profile_bytes"])["spec"]["agent_budget_profiles"][0]["max_model_calls"]
        == amount
    )


@pytest.mark.parametrize("amount", [1, 10000])
def test_context_validates_original_task_launch_model_call_ceiling(amount):
    raw = context_head(amount)
    inspected, limits = inspect_head(raw)
    assert inspected["context_revision"] == 0
    assert limits["idempotency_key_max_characters"] == 128
    assert canonical_json(inspected) == raw


@pytest.mark.parametrize("amount", ["missing", None, True, False, 0, -1, 1.5, 10001, "1"])
def test_knowledge_rejects_missing_or_invalid_model_call_ceiling(amount, monkeypatch):
    inputs = knowledge_arguments(amount)
    with monkeypatch.context() as patch:
        attempted = deny_io(patch)
        with pytest.raises(ValueError, match="^knowledge_source_selection_input$"):
            select_markdown_source_profile(**inputs)
    assert attempted == []


@pytest.mark.parametrize("amount", ["missing", None, True, False, 0, -1, 1.5, 10001, "1"])
def test_context_rejects_missing_or_invalid_original_model_call_ceiling(amount):
    with pytest.raises(ValueError):
        inspect_head(context_head(amount))


def test_memory_extraction_limit_remains_separate_from_public_ceiling():
    schema = (ROOT / "src/ai_support/data/schemas/domain.schema.json").read_bytes()
    inputs = memory_arguments.__wrapped__(schema)
    inputs["job"] = replace(inputs["job"], max_model_calls=1000)
    accepted = _bind_memory_extraction(**inputs)
    assert accepted.code == "bound" and not accepted.qualified_for_runtime
    with pytest.raises(ValueError, match="^memory_admission_input$"):
        _bind_memory_extraction(**(inputs | {"job": replace(inputs["job"], max_model_calls=1001)}))
    with pytest.raises(ValueError, match="^memory_admission_input$"):
        _bind_memory_extraction(**(inputs | {"job": replace(inputs["job"], max_model_calls=10000)}))


def test_retrieval_private_budget_has_no_public_model_call_adapter():
    budget = retrieval_budget()
    assert not hasattr(budget, "max_model_calls")
    with pytest.raises(TypeError):
        replace(budget, max_model_calls=100)
