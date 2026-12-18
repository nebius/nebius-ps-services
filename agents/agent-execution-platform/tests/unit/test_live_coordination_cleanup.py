"""Prove destructive fixture cleanup refuses foreign and replaced resources."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from tests.integration.test_live_deployment_coordination import Observer


def observer(*responses):
    owner = object.__new__(Observer)
    owner.runtime = SimpleNamespace(namespace="aep-coord-test-synthetic")
    owner.request = AsyncMock(side_effect=responses)
    return owner


def namespace(*, uid="owned-uid", annotations=None):
    return {
        "metadata": {
            "uid": uid,
            "annotations": {"test-owner": "owned"} if annotations is None else annotations,
        }
    }


@pytest.mark.parametrize(
    "value",
    [
        namespace(uid="replacement"),
        namespace(annotations={}),
        namespace(annotations={"test-owner": "foreign"}),
    ],
)
def test_changed_identity_never_reaches_delete(value):
    owner = observer((200, value))
    with pytest.raises(AssertionError, match="^cleanup_identity_changed$"):
        asyncio.run(owner.cleanup({"test-owner": "owned"}, "owned-uid"))
    assert [c.args[0] for c in owner.request.call_args_list] == ["GET"]


@pytest.mark.parametrize("known_uid", ["owned-uid", None])
def test_cleanup_uses_observed_uid_and_waits_for_absence(known_uid):
    owner = observer((200, namespace()), (202, {}), (404, {}))
    asyncio.run(owner.cleanup({"test-owner": "owned"}, known_uid))
    assert [c.args[0] for c in owner.request.call_args_list] == ["GET", "DELETE", "GET"]
    body = owner.request.call_args_list[1].args[2]
    assert body == {
        "apiVersion": "v1",
        "kind": "DeleteOptions",
        "preconditions": {"uid": "owned-uid"},
        "propagationPolicy": "Foreground",
    }


def test_absence_never_reaches_delete():
    owner = observer((404, {}))
    asyncio.run(owner.cleanup({"test-owner": "owned"}, "owned-uid"))
    assert [c.args[0] for c in owner.request.call_args_list] == ["GET"]


def test_replacement_after_delete_stops_without_deleting_replacement():
    owner = observer((200, namespace()), (202, {}), (200, namespace(uid="replacement")))
    with pytest.raises(AssertionError, match="^cleanup_replacement_seen$"):
        asyncio.run(owner.cleanup({"test-owner": "owned"}, "owned-uid"))
    assert [c.args[0] for c in owner.request.call_args_list] == ["GET", "DELETE", "GET"]
