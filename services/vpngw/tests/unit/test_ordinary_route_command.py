from types import SimpleNamespace as NS

import pytest
from test_ordinary_route_plan import world  # noqa: F401
from tests.sdk_boundary import cloud_client

from nebius_vpngw.deploy import ordinary_route_command as command
from nebius_vpngw.deploy.ordinary_route_plan import intent
from nebius_vpngw.deploy.route_manager import RouteManagementError


@pytest.fixture
def composed(request, monkeypatch):
    state, journal, policy, _plan, read = request.getfixturevalue("world")
    learned = {"peer": ("192.168.1.0/24",)}

    def observe():
        return {**read(), "policy": policy, "active_tables": ("table",), "conversions": []}

    def learn(_policy):
        if learned.get("fail"):
            raise RouteManagementError("incomplete observation")
        return learned

    discovery = NS(
        journal=journal,
        observe=observe,
        learned=learn,
        force_copy=False,
        isolate_tables=True,
        routing_admission=lambda: {"gateway": "a" * 64},
    )
    manager = NS(project_id="project", auth_token=None, _get_client=cloud_client)
    discovery.manager = manager
    monkeypatch.setattr(command, "Discovery", lambda *args, **kwargs: discovery)
    deployment = NS(vm_ha=None, gateway_group=NS(name="gateway"))

    def prepare(runtime=False, *, selected_policy=None):
        nonlocal policy
        if selected_policy is not None:
            policy = selected_policy
        return command.prepare(
            manager, deployment, {}, ssh_policy=None, runtime_changes=runtime, journal=journal
        )

    return state, journal, learned, prepare


def test_workstation_recreating_the_same_static_route_gets_a_fresh_key(composed, tmp_path):
    from nebius_vpngw.deploy.apply_command import CommandJournal
    from nebius_vpngw.deploy.ordinary_command import inspect
    from nebius_vpngw.deploy.ordinary_route_policy import Connection, Policy

    state, routes, learned, prepare = composed
    learned.clear()
    parent = CommandJournal("project", "gateway", root=tmp_path / "command")
    static = Connection("vpn", "static", 0, (), ("192.168.1.0/24",), 1)

    def preview(enabled):
        policy = Policy((static,) if enabled else (), ("10.0.0.0/16",))
        return inspect(
            parent,
            local={"static": enabled},
            targets={"gateway-0": ("compute", "target")},
            plans={},
            attachments=None,
            attachment_pending=None,
            artifact_sha256="a" * 64,
            routes=prepare(selected_policy=policy),
        )

    for enabled in (True, False, True):
        command = preview(enabled)
        assert preview(enabled).approval == command.approval
        with parent:
            command.begin()
        # Restart between recording the intent and issuing its request.
        resumed = preview(enabled)
        assert resumed.approval == command.approval
        with parent:
            resumed.begin()
            parent.started("routes")
            parent.verified("routes", resumed.routes.finish(resumed.approval))
            parent.complete()
        assert bool(state.routes) == enabled
    assert len(state.effects) == 3
    assert state.effects[0][1] != state.effects[2][1]
    assert set(routes.inventory()) == set(state.routes)


def test_bgp_policy_is_persisted_before_runtime_then_selects_fresh_destinations(composed):
    state, journal, _learned, prepare = composed
    prepared = prepare(runtime=True)
    assert prepared.required
    assert not prepared.preview["requests"]
    prepared.begin("a" * 64)
    assert journal.transaction()["plan"] is None
    assert journal.transaction()["intent"] == prepared.intent
    receipt = prepared.finish("a" * 64)
    assert receipt["connectivity"] == "observed"
    assert len(state.effects) == 1
    assert intent(journal.transaction()["plan"]) == prepared.intent
    assert journal.transaction()["phase"] == "complete"
    before = journal.path.read_bytes()
    unchanged = prepare()
    assert not unchanged.required
    unchanged.finish("b" * 64)
    assert journal.path.read_bytes() == before


def test_lost_reply_resumes_original_selection_not_newly_learned_destinations(composed):
    state, journal, learned, prepare = composed
    prepared = prepare(runtime=True)
    prepared.begin("a" * 64)
    state.lost = True
    with pytest.raises(TimeoutError):
        prepared.finish("a" * 64)
    learned["peer"] = ("192.168.1.0/24", "192.168.2.0/24")
    resumed = prepare()
    assert resumed.intent == prepared.intent
    resumed.finish("a" * 64)
    assert len(state.effects) == 1
    assert {route.spec.destination.cidr for route in state.routes.values()} == {"192.168.1.0/24"}
    assert prepare().required  # The newly learned prefix belongs to a new command.


def test_unknown_bgp_evidence_has_no_route_effects_or_journal(composed):
    state, journal, learned, prepare = composed
    learned["fail"] = True
    prepared = prepare()
    assert prepared.connectivity_unknown
    assert not prepared.required
    prepared.finish("a" * 64)
    assert not journal.root.exists()
    assert state.effects == []


def test_pending_routes_reject_another_commands_approval(composed):
    state, journal, _learned, prepare = composed
    prepared = prepare(runtime=True)
    prepared.begin("a" * 64)
    with pytest.raises(RuntimeError, match="not bound"):
        prepared.finish("b" * 64)
    assert state.effects == []
    assert journal.transaction()["approval"] == "a" * 64


def test_workstation_cannot_mutate_routes_on_an_unadmitted_guest(composed):
    state, journal, _learned, prepare = composed
    prepared = prepare()

    def missing():
        raise RuntimeError("normal apply admission required")

    prepared.discovery.routing_admission = missing
    with pytest.raises(RuntimeError, match="normal apply admission"):
        prepared.finish("a" * 64)
    assert state.effects == []
    assert journal.transaction() is None


def test_workstation_rechecks_admission_before_each_cloud_effect(composed):
    state, _journal, learned, prepare = composed
    learned["peer"] = ("192.168.1.0/24", "192.168.2.0/24")
    prepared = prepare()
    values = iter(
        ({"gateway": "a" * 64}, {"gateway": "a" * 64}, {"gateway": "b" * 64})
    )
    prepared.discovery.routing_admission = lambda: next(values)
    with pytest.raises(RuntimeError, match="admission changed"):
        prepared.finish("a" * 64)
    assert len(state.effects) == 1


@pytest.mark.parametrize("whitelist", [True, False])
def test_review_exposes_deferred_bgp_authority_without_resolving_routes(composed, whitelist):
    state, journal, _learned, prepare = composed
    prepared = prepare(runtime=True)
    if not whitelist:
        prepared.intent["policy"]["connections"][0]["prefixes"] = ()
    original_digest = prepared.request_sha256
    text = "\n".join(prepared.review_lines())
    assert "BGP peers 169.254.1.2" in text
    assert "maximum 10 prefixes" in text
    assert (
        "subprefixes of 192.168.0.0/16"
        if whitelist
        else "all eligible prefixes learned from these configured peers"
    ) in text
    assert "exclude local/VPC destinations: 10.0.0.0/16" in text
    assert "target route tables: table" in text
    assert prepared.request_sha256 == original_digest
    assert not prepared.preview["requests"]
    assert not journal.root.exists()
    assert state.effects == []


@pytest.mark.parametrize("runtime_changes", [False, True])
@pytest.mark.parametrize("explicit", [None, False])
def test_apply_retains_runtime_summary_policy_but_manual_choice_is_explicit(
    request, monkeypatch, runtime_changes, explicit
):
    from dataclasses import replace

    state, journal, policy, _plan, read = request.getfixturevalue("world")
    discovery_calls = []
    manager = NS(project_id="project", auth_token=None, _get_client=cloud_client)
    deployment = NS(vm_ha=None, gateway_group=NS(name="gateway"))
    publication = NS(
        observed={"authority": {"binding": {"policy": {"summarize": True}}}},
        journal=NS(pending=lambda: None),
        released=lambda: False,
    )

    def discovery(*args, **kwargs):
        discovery_calls.append(kwargs["summarize"])
        selected = replace(policy, summarize=kwargs["summarize"])
        return NS(
            journal=journal,
            manager=manager,
            force_copy=False,
            isolate_tables=True,
            observe=lambda: {
                **read(),
                "policy": selected,
                "active_tables": ("table",),
                "conversions": [],
            },
            learned=lambda p: {"peer": ()},
        )

    monkeypatch.setattr(command, "Discovery", discovery)
    prepared = command.prepare(
        manager,
        deployment,
        {},
        ssh_policy=None,
        runtime_changes=runtime_changes,
        journal=journal,
        summarize=explicit,
        publication=publication,
    )
    assert discovery_calls == [explicit is None]
    assert prepared.intent["policy"]["summarize"] is (explicit is None)
    assert state.effects == []
    if runtime_changes:
        prepared.begin("a" * 64)
        # The durable pending intent wins even if the installed binding still
        # represents an older policy. Resuming cannot silently change selection.
        publication.observed["authority"]["binding"]["policy"]["summarize"] = False
        resumed = command.prepare(
            manager,
            deployment,
            {},
            ssh_policy=None,
            runtime_changes=True,
            journal=journal,
            publication=publication,
        )
        assert resumed.intent == prepared.intent
