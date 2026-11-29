from __future__ import annotations

import json
from dataclasses import replace

import pytest
from test_vm_ha_lifecycle import _missing_standby_state

from nebius_vpngw.deploy.rolling_upgrade import (
    AUTHORITY,
    FINAL,
    PREPARE,
    ROLES_REFRESHED_PREFIX,
    SUPERSEDED_PREFIX,
    TAIL,
    authority,
    authority_value,
    leg_effect,
    progress,
    recorded_releases,
    refresh_roles,
    release_record,
    release_record_key,
    restore_effect,
    supersede,
    transfer_effect,
    validate_checkpoint,
    validate_release_record,
    validate_rolling_effects,
    validate_rolling_roles_refresh,
    validate_rolling_supersession,
)
from nebius_vpngw.deploy.vm_ha_lifecycle import (
    VMHALifecycleStatus,
    _validate_successor,
    vm_ha_activation_effect_is_host_only,
    vm_ha_effective_resource_bindings,
    vm_ha_rolling_owner_binding_key,
    vm_ha_rolling_owner_sequences,
)

ARTIFACT_KEY = "heartbeat-upgrade-artifact"
OWNER, STANDBY = "node-0", "node-1"


def marker(**overrides):
    values = {
        "artifact": "a" * 64,
        "owner_node": OWNER,
        "standby_node": STANDBY,
        "wire_capability": "independent-heartbeat-v6",
        "mtls_identity": "d" * 64,
    }
    values.update(overrides)
    return authority_value(**values)


def owner_bindings(sequence=1):
    return {
        vm_ha_rolling_owner_binding_key("instance", sequence): "gateway-1",
        vm_ha_rolling_owner_binding_key("compute", sequence): "vm-1",
        vm_ha_rolling_owner_binding_key("nic", sequence): "eth0",
    }


def rolling_state(*, completed=(), pending=None, bindings=None, with_marker=True):
    active = _missing_standby_state(prior_artifact_key=ARTIFACT_KEY, start_replacement=False)
    merged = dict(active.transaction.resource_bindings)
    if with_marker:
        merged[AUTHORITY] = marker()
    merged.update(bindings or {})
    return replace(
        active,
        status=VMHALifecycleStatus.ACTIVATING,
        transaction=replace(
            active.transaction,
            pending_effect=pending,
            completed_effects=tuple(sorted(set(completed))),
            resource_bindings=tuple(sorted(merged.items())),
        ),
    )


STAGED = (PREPARE, f"stage-{OWNER}", f"stage-{STANDBY}")
STANDBY_LEG = STAGED + tuple(
    leg_effect("standby", phase, STANDBY) for phase in ("lock", "stop-writers", "install", "verify")
)
TRANSFERRED = STANDBY_LEG + (transfer_effect(STANDBY),)
RESTORED = TRANSFERRED + (restore_effect(OWNER),)
OWNER_LEG = RESTORED + tuple(
    leg_effect("owner", phase, OWNER) for phase in ("lock", "stop-writers", "install", "verify")
)


class TestAuthority:
    def test_round_trip_and_member_validation(self):
        state = rolling_state(completed=STAGED)
        record = authority(state)
        assert record["owner_node"] == OWNER and record["standby_node"] == STANDBY
        assert record["mtls_identity"] == "d" * 64

    def test_foreign_member_is_rejected(self):
        state = rolling_state(
            completed=STAGED,
            bindings={AUTHORITY: marker(standby_node="node-9")},
        )
        with pytest.raises(ValueError, match="foreign member"):
            authority(state)

    @pytest.mark.parametrize(
        "overrides",
        [
            {"artifact": "zz"},
            {"owner_node": ""},
            {"mtls_identity": "short"},
            {"mtls_identity": ""},
            {"owner_node": STANDBY},
        ],
    )
    def test_invalid_marker_values_are_rejected(self, overrides):
        with pytest.raises(ValueError, match="rolling upgrade authority"):
            marker(**overrides)

    def test_absent_marker_returns_none(self):
        assert authority(rolling_state(with_marker=False)) is None


class TestReleaseRecord:
    def test_round_trip(self):
        raw = release_record(
            version="0.7.2.dev11",
            wheel_sha256="b" * 64,
            verified_at="2026-11-28T16:00:00+00:00",
            operation_id="c" * 64,
        )
        assert validate_release_record(raw)["version"] == "0.7.2.dev11"

    @pytest.mark.parametrize(
        "mutate",
        [
            lambda value: value.pop("schema"),
            lambda value: value.update(schema="other"),
            lambda value: value.update(wheel_sha256="short"),
            lambda value: value.update(version=""),
            lambda value: value.update(extra="x"),
        ],
    )
    def test_invalid_records_are_rejected(self, mutate):
        value = json.loads(
            release_record(
                version="1.0",
                wheel_sha256="b" * 64,
                verified_at="2026-11-28T16:00:00+00:00",
                operation_id="c" * 64,
            )
        )
        mutate(value)
        with pytest.raises(ValueError, match="release record"):
            validate_release_record(json.dumps(value))

    def test_recorded_releases_reads_member_records_only(self):
        record = release_record(
            version="1.0",
            wheel_sha256="b" * 64,
            verified_at="2026-11-28T16:00:00+00:00",
            operation_id="c" * 64,
        )
        state = rolling_state(
            completed=STANDBY_LEG,
            bindings={release_record_key(STANDBY): record},
        )
        assert set(recorded_releases(state)) == {STANDBY}
        assert recorded_releases(None) == {}


class TestValidateCheckpoint:
    @pytest.mark.parametrize(
        "completed,pending",
        [
            (STAGED, leg_effect("standby", "lock", STANDBY)),
            (STANDBY_LEG, transfer_effect(STANDBY)),
            (RESTORED, leg_effect("owner", "lock", OWNER)),
            (OWNER_LEG, FINAL),
        ],
    )
    def test_each_leg_frontier_is_admitted(self, completed, pending):
        bindings = owner_bindings() if transfer_effect(STANDBY) in completed else {}
        state = rolling_state(completed=completed, pending=pending, bindings=bindings)
        assert validate_checkpoint(state)["standby_node"] == STANDBY

    def test_missing_marker_is_rejected(self):
        with pytest.raises(ValueError, match="authority marker"):
            validate_checkpoint(rolling_state(completed=STAGED, with_marker=False))

    def test_artifact_divergence_is_rejected(self):
        state = rolling_state(completed=STAGED, bindings={ARTIFACT_KEY: "f" * 64})
        with pytest.raises(ValueError, match="original retained pair and artifact"):
            validate_checkpoint(state)

    def test_restoration_before_transfer_is_rejected(self):
        state = rolling_state(completed=STANDBY_LEG + (restore_effect(OWNER),))
        with pytest.raises(ValueError, match="before the transfer settled"):
            validate_checkpoint(state)

    def test_owner_leg_before_restoration_is_rejected(self):
        state = rolling_state(
            completed=TRANSFERRED,
            pending=leg_effect("owner", "lock", OWNER),
            bindings=owner_bindings(),
        )
        with pytest.raises(ValueError, match="before restoration settled"):
            validate_checkpoint(state)

    def test_transfer_before_standby_verification_is_rejected(self):
        state = rolling_state(
            completed=STAGED + (transfer_effect(STANDBY),),
            bindings=owner_bindings(),
        )
        with pytest.raises(ValueError, match="before standby verification"):
            validate_checkpoint(state)

    def test_transfer_without_owner_bindings_is_rejected(self):
        state = rolling_state(completed=TRANSFERRED)
        with pytest.raises(ValueError, match="owner bindings"):
            validate_checkpoint(state)

    def test_owner_bindings_without_transfer_are_rejected(self):
        state = rolling_state(completed=STANDBY_LEG, bindings=owner_bindings())
        with pytest.raises(ValueError, match="owner bindings"):
            validate_checkpoint(state)

    def test_coordinated_lock_effect_outside_tail_is_rejected(self):
        state = rolling_state(completed=STAGED + (f"install-apply-lock-{STANDBY}",))
        with pytest.raises(ValueError, match="coordinated stopped-pair effects"):
            validate_checkpoint(state)

    def test_tail_admits_coordinated_frontier(self):
        state = rolling_state(
            completed=STANDBY_LEG
            + (
                f"install-apply-lock-{STANDBY}",
                f"install-apply-lock-{OWNER}",
                f"stop-upgrade-writers-{OWNER}",
            ),
            pending=f"activate-{STANDBY}",
            bindings={TAIL: "parity-divergence"},
        )
        assert validate_checkpoint(state)["owner_node"] == OWNER

    def test_tail_admits_pending_heartbeat_preparation(self):
        # The coordinated tail journals prepare-heartbeat-upgrade before its
        # locks; a crash on that frontier must stay resumable under TAIL.
        state = rolling_state(
            completed=STANDBY_LEG,
            pending="prepare-heartbeat-upgrade",
            bindings={TAIL: "parity-divergence"},
        )
        assert validate_checkpoint(state)["owner_node"] == OWNER

    def test_completed_heartbeat_preparation_outside_tail_is_rejected(self):
        state = rolling_state(completed=STAGED + ("prepare-heartbeat-upgrade",))
        with pytest.raises(ValueError, match="coordinated stopped-pair effects"):
            validate_checkpoint(state)

    def test_tail_cannot_mix_with_transfer_legs(self):
        state = rolling_state(
            completed=TRANSFERRED,
            bindings={TAIL: "parity-divergence", **owner_bindings()},
        )
        with pytest.raises(ValueError, match="tail cannot mix"):
            validate_checkpoint(state)

    def test_release_frontier_requires_tail(self):
        state = rolling_state(completed=OWNER_LEG, bindings=owner_bindings())
        released = replace(
            state,
            transaction=replace(
                state.transaction,
                completed_effects=tuple(
                    sorted(
                        {
                            *state.transaction.completed_effects,
                            "verify-active-forwarding-and-routes",
                        }
                    )
                ),
            ),
        )
        with pytest.raises(ValueError, match="coordinated"):
            validate_checkpoint(released)

    def test_foreign_pending_effect_is_rejected(self):
        state = rolling_state(completed=STAGED, pending="prepare-heartbeat-upgrade")
        with pytest.raises(ValueError, match="host frontier is unsafe"):
            validate_checkpoint(state)

    def test_progress_reports_leg_frontier(self):
        state = rolling_state(
            completed=RESTORED,
            pending=leg_effect("owner", "lock", OWNER),
            bindings=owner_bindings(),
        )
        view = progress(state)
        assert view.standby_leg_done and view.transfer_done and view.restore_done
        assert not view.owner_leg_done and view.tail is None


class TestValidateRollingEffects:
    def test_owner_bindings_require_completed_transfer(self):
        previous = rolling_state(completed=STANDBY_LEG)
        successor = rolling_state(completed=STANDBY_LEG, bindings=owner_bindings())
        with pytest.raises(ValueError, match="completed transfer"):
            validate_rolling_effects(previous, successor)

    def test_owner_bindings_with_completed_transfer_are_admitted(self):
        previous = rolling_state(completed=STANDBY_LEG, pending=transfer_effect(STANDBY))
        successor = rolling_state(completed=TRANSFERRED, bindings=owner_bindings())
        validate_rolling_effects(previous, successor)

    def test_partial_owner_binding_sequence_is_rejected(self):
        previous = rolling_state(completed=STANDBY_LEG, pending=transfer_effect(STANDBY))
        partial = dict(owner_bindings())
        partial.pop(vm_ha_rolling_owner_binding_key("nic", 1))
        successor = rolling_state(completed=TRANSFERRED, bindings=partial)
        with pytest.raises(ValueError, match="completed transfer"):
            validate_rolling_effects(previous, successor)

    def test_marker_addition_requires_preparation_effect(self):
        previous = rolling_state(with_marker=False)
        successor = rolling_state(completed=(f"stage-{OWNER}",))
        with pytest.raises(ValueError, match="preparation effect"):
            validate_rolling_effects(previous, successor)

    def test_marker_addition_with_preparation_is_admitted(self):
        previous = rolling_state(with_marker=False)
        successor = rolling_state(completed=(PREPARE,))
        validate_rolling_effects(previous, successor)

    def test_tail_addition_requires_verified_standby(self):
        previous = rolling_state(completed=STAGED)
        successor = rolling_state(completed=STAGED, bindings={TAIL: "parity-divergence"})
        with pytest.raises(ValueError, match="verified standby"):
            validate_rolling_effects(previous, successor)

    def test_release_record_addition_outside_rolling_is_validated(self):
        previous = rolling_state(with_marker=False)
        record = release_record(
            version="1.0",
            wheel_sha256="b" * 64,
            verified_at="2026-11-28T16:00:00+00:00",
            operation_id="c" * 64,
        )
        successor = rolling_state(
            with_marker=False, bindings={release_record_key(OWNER): record}
        )
        validate_rolling_effects(previous, successor)
        foreign = rolling_state(
            with_marker=False, bindings={release_record_key("node-9"): record}
        )
        with pytest.raises(ValueError, match="foreign member"):
            validate_rolling_effects(previous, foreign)


class TestLifecycleIntegration:
    def test_effective_bindings_overlay_latest_rolling_owner(self):
        state = rolling_state(
            completed=TRANSFERRED,
            bindings={
                **owner_bindings(),
                release_record_key(STANDBY): release_record(
                    version="1.0",
                    wheel_sha256="b" * 64,
                    verified_at="2026-11-28T16:00:00+00:00",
                    operation_id="c" * 64,
                ),
            },
        )
        effective = vm_ha_effective_resource_bindings(
            dict(state.transaction.resource_bindings)
        )
        assert effective["shared-allocation-owner-compute"] == "vm-1"
        assert effective["shared-allocation-owner-nic"] == "eth0"
        assert not any(key.startswith("rolling-") for key in effective)
        assert not any(key.startswith("runtime-release-record:") for key in effective)

    def test_rolling_owner_sequences_require_complete_kinds(self):
        partial = dict(owner_bindings())
        partial.pop(vm_ha_rolling_owner_binding_key("nic", 1))
        assert vm_ha_rolling_owner_sequences(partial) == ()
        assert vm_ha_rolling_owner_sequences(owner_bindings()) == (1,)

    @pytest.mark.parametrize(
        "effect,host_only",
        [
            (PREPARE, True),
            (FINAL, True),
            (leg_effect("standby", "lock", STANDBY), True),
            (leg_effect("owner", "verify", OWNER), True),
            (transfer_effect(STANDBY), False),
            (restore_effect(OWNER), False),
        ],
    )
    def test_host_only_registration(self, effect, host_only):
        assert vm_ha_activation_effect_is_host_only(effect) is host_only

    def test_upgrade_recovery_rejects_rolling_marker(self):
        from nebius_vpngw.deploy.vm_ha_upgrade_recovery import (
            validate_checkpoint as validate_upgrade_recovery,
        )

        state = rolling_state(
            completed=(f"install-apply-lock-{OWNER}", f"install-apply-lock-{STANDBY}"),
            bindings={TAIL: "parity-divergence"},
        )
        with pytest.raises(ValueError, match="rolling release transition"):
            validate_upgrade_recovery(state)

    def test_stopped_upgrade_readback_refuses_rolling_marker(self):
        from nebius_vpngw.deploy.stopped_upgrade import admitted

        state = rolling_state(
            completed=(
                f"install-apply-lock-{OWNER}",
                f"install-apply-lock-{STANDBY}",
                f"stop-upgrade-writers-{STANDBY}",
            ),
            bindings={TAIL: "parity-divergence"},
        )
        assert admitted(state, STANDBY, "a" * 64, resumed=True) is False


class TestCompletedActivationImmutability:
    def test_completed_activation_release_record_refuses_recompletion(self):
        # Regression pin for the coordinated-tail resume path: a completed
        # activate-<node> effect carries its verified-release record, so a
        # resume that re-completes it with a freshly timestamped record is
        # refused. The activation loop must therefore skip completed
        # activation effects on every resume path, including the tail
        # rerun, which re-enters the loop without resuming_activation.
        from nebius_vpngw.deploy.vm_ha_lifecycle import VMHALifecycleJournal

        def record(verified_at):
            return release_record(
                version="0.7.2",
                wheel_sha256="a" * 64,
                verified_at=verified_at,
                operation_id="operation-1",
            )

        effect = f"activate-{STANDBY}"
        journal = VMHALifecycleJournal.__new__(VMHALifecycleJournal)
        journal.state = rolling_state(
            completed=STANDBY_LEG + (effect,),
            bindings={
                TAIL: "parity-divergence",
                release_record_key(STANDBY): record("2026-11-29T00:00:00+00:00"),
            },
        )
        journal.complete(
            effect,
            resource_updates={release_record_key(STANDBY): record("2026-11-29T00:00:00+00:00")},
        )
        with pytest.raises(ValueError, match="completed effect resource identity changed"):
            journal.complete(
                effect,
                resource_updates={
                    release_record_key(STANDBY): record("2026-11-29T00:00:01+00:00")
                },
            )


class TestWriteTimeModeExclusion:
    def test_gated_effect_without_tail_is_refused_at_write_time(self):
        previous = rolling_state(completed=STAGED)
        successor = rolling_state(completed=STAGED + (f"install-apply-lock-{STANDBY}",))
        with pytest.raises(ValueError, match="without the disclosed tail"):
            validate_rolling_effects(previous, successor)

    def test_pending_gated_effect_without_tail_is_refused(self):
        previous = rolling_state(completed=STAGED)
        successor = rolling_state(completed=STAGED, pending="prepare-heartbeat-upgrade")
        with pytest.raises(ValueError, match="without the disclosed tail"):
            validate_rolling_effects(previous, successor)

    def test_gated_effect_under_tail_is_admitted(self):
        previous = rolling_state(
            completed=STANDBY_LEG, bindings={TAIL: "parity-divergence"}
        )
        successor = rolling_state(
            completed=STANDBY_LEG + (f"install-apply-lock-{STANDBY}",),
            bindings={TAIL: "parity-divergence"},
        )
        validate_rolling_effects(previous, successor)

    def test_rolling_effects_stay_admitted_without_tail(self):
        previous = rolling_state(completed=STAGED)
        successor = rolling_state(
            completed=STAGED + (leg_effect("standby", "lock", STANDBY),)
        )
        validate_rolling_effects(previous, successor)

    def test_replacement_owner_keys_cannot_join_a_marker_transaction(self):
        previous = rolling_state(completed=STAGED)
        successor = rolling_state(
            completed=STAGED,
            bindings={"standby-replacement-1-owner-instance": "gateway-1"},
        )
        with pytest.raises(ValueError, match="standby-replacement ownership"):
            validate_rolling_effects(previous, successor)

    def test_marker_cannot_join_replacement_ownership(self):
        replacement = {
            "standby-replacement-1-owner-instance": "gateway-1",
            "standby-replacement-1-owner-compute": "vm-1",
            "standby-replacement-1-owner-nic": "eth0",
        }
        previous = rolling_state(with_marker=False, bindings=replacement)
        successor = rolling_state(completed=(PREPARE,), bindings=replacement)
        with pytest.raises(ValueError, match="precludes a rolling authority marker"):
            validate_rolling_effects(previous, successor)


class TestRollingSupersession:
    def test_member_absent_supersession_round_trips_through_lifecycle_validation(self):
        previous = rolling_state(completed=STAGED)
        missing = previous.members[1].instance_name
        successor = supersede(
            previous, reason="member-absent", evidence={"missing": [missing]}
        )
        bindings = dict(successor.transaction.resource_bindings)
        assert AUTHORITY not in bindings
        assert validate_rolling_supersession(previous, successor) is True
        _validate_successor(previous, successor)
        record = json.loads(bindings[SUPERSEDED_PREFIX + "1"])
        assert record["reason"] == "member-absent"
        assert record["evidence"] == {"missing": [missing]}
        assert json.loads(record["marker"])["owner_node"] == OWNER

    def test_supersession_requires_admitted_reason_and_evidence(self):
        previous = rolling_state(completed=STAGED)
        with pytest.raises(ValueError, match="reason is not admitted"):
            supersede(previous, reason="operator-whim")
        with pytest.raises(ValueError, match="absent member evidence"):
            supersede(previous, reason="member-absent", evidence={"missing": ["node-x"]})

    def test_supersession_cannot_cross_transfer_or_tail(self):
        with pytest.raises(ValueError, match="committed transfer"):
            supersede(
                rolling_state(completed=TRANSFERRED, bindings=owner_bindings()),
                reason="recreate-requested",
            )
        with pytest.raises(ValueError, match="coordinated tail"):
            supersede(
                rolling_state(
                    completed=STANDBY_LEG, bindings={TAIL: "parity-divergence"}
                ),
                reason="recreate-requested",
            )

    def test_tampered_supersession_record_is_refused(self):
        # The displaced marker inside the audit record must be the
        # predecessor's exact marker; a divergent copy cannot validate.
        previous = rolling_state(completed=STAGED)
        successor = supersede(previous, reason="recreate-requested")
        bindings = dict(successor.transaction.resource_bindings)
        record = json.loads(bindings[SUPERSEDED_PREFIX + "1"])
        record["marker"] = marker(owner_node=STANDBY, standby_node=OWNER)
        bindings[SUPERSEDED_PREFIX + "1"] = json.dumps(
            record, sort_keys=True, separators=(",", ":")
        )
        tampered = replace(
            successor,
            transaction=replace(
                successor.transaction,
                resource_bindings=tuple(sorted(bindings.items())),
            ),
        )
        with pytest.raises(ValueError, match="exact successor authority"):
            validate_rolling_supersession(previous, tampered)

    def test_supersession_unblocks_coordinated_effects_at_write_time(self):
        previous = rolling_state(completed=STAGED)
        superseded = supersede(previous, reason="recreate-requested")
        follower = replace(
            superseded,
            transaction=replace(
                superseded.transaction,
                revision=superseded.transaction.revision + 1,
                completed_effects=tuple(
                    sorted({*superseded.transaction.completed_effects, "prepare-heartbeat-upgrade"})
                ),
            ),
        )
        # With the marker retired, the write-time exclusion no longer applies.
        validate_rolling_effects(superseded, follower)


class TestRollingRolesRefresh:
    def test_refresh_swaps_roles_and_round_trips(self):
        previous = rolling_state(completed=STAGED)
        successor = refresh_roles(previous, observation={"owner": STANDBY})
        record = authority(successor)
        assert (record["owner_node"], record["standby_node"]) == (STANDBY, OWNER)
        assert validate_rolling_roles_refresh(previous, successor) is True
        _validate_successor(previous, successor)
        audit = json.loads(
            dict(successor.transaction.resource_bindings)[ROLES_REFRESHED_PREFIX + "1"]
        )
        assert json.loads(audit["marker"])["owner_node"] == OWNER
        assert audit["observation"] == {"owner": STANDBY}

    def test_refresh_is_refused_after_any_leg_effect(self):
        state = rolling_state(completed=STAGED + (leg_effect("standby", "lock", STANDBY),))
        with pytest.raises(ValueError, match="before any leg effect"):
            refresh_roles(state, observation={"owner": STANDBY})

    def test_refresh_requires_the_promoted_standby_observation(self):
        with pytest.raises(ValueError, match="promoted-standby observation"):
            refresh_roles(rolling_state(completed=STAGED), observation={"owner": OWNER})

    def test_tampered_refresh_marker_is_refused(self):
        previous = rolling_state(completed=STAGED)
        successor = refresh_roles(previous, observation={"owner": STANDBY})
        bindings = dict(successor.transaction.resource_bindings)
        record = json.loads(bindings[ROLES_REFRESHED_PREFIX + "1"])
        record["marker"] = marker(mtls_identity="e" * 64)
        bindings[ROLES_REFRESHED_PREFIX + "1"] = json.dumps(
            record, sort_keys=True, separators=(",", ":")
        )
        tampered = replace(
            successor,
            transaction=replace(
                successor.transaction,
                resource_bindings=tuple(sorted(bindings.items())),
            ),
        )
        with pytest.raises(ValueError, match="exact successor authority"):
            validate_rolling_roles_refresh(previous, tampered)


class TestRollingDriftWindow:
    def test_marker_bearing_transactions_tolerate_controller_drift(self):
        # Effects never refresh the trusted observation, so any resume of a
        # marker-bearing transaction may legitimately observe controller-owned
        # movement: before the legs (automatic failover, recovered by the role
        # refresh), during them (auto-healing) and permanently after the
        # transfer and restoration.
        from nebius_vpngw.deploy.rolling_upgrade import rolling_drift_window

        assert rolling_drift_window(rolling_state(completed=STAGED)) is True
        assert (
            rolling_drift_window(
                rolling_state(completed=STANDBY_LEG, pending=transfer_effect(STANDBY))
            )
            is True
        )
        assert (
            rolling_drift_window(
                rolling_state(completed=RESTORED, bindings=owner_bindings())
            )
            is True
        )

    def test_window_never_opens_under_tail_or_without_the_marker(self):
        from nebius_vpngw.deploy.rolling_upgrade import rolling_drift_window

        assert (
            rolling_drift_window(
                rolling_state(completed=STANDBY_LEG, bindings={TAIL: "parity-divergence"})
            )
            is False
        )
        assert rolling_drift_window(rolling_state(with_marker=False)) is False


class TestRefreshAndSupersessionRewinds:
    def test_refresh_tolerates_and_rewinds_the_pending_standby_lock(self):
        lock = leg_effect("standby", "lock", STANDBY)
        previous = rolling_state(completed=STAGED, pending=lock)
        successor = refresh_roles(previous, observation={"owner": STANDBY})
        assert successor.transaction.pending_effect is None
        audit = json.loads(
            dict(successor.transaction.resource_bindings)[ROLES_REFRESHED_PREFIX + "1"]
        )
        assert audit["displaced_pending"] == lock
        assert validate_rolling_roles_refresh(previous, successor) is True
        _validate_successor(previous, successor)

    def test_refresh_refuses_any_other_pending_effect(self):
        foreign = leg_effect("standby", "stop-writers", STANDBY)
        with pytest.raises(ValueError, match="before any leg effect"):
            refresh_roles(
                rolling_state(completed=STAGED, pending=foreign),
                observation={"owner": STANDBY},
            )

    def test_supersession_rewinds_a_pending_leg_intent_with_audit(self):
        lock = leg_effect("standby", "lock", STANDBY)
        previous = rolling_state(completed=STAGED, pending=lock)
        successor = supersede(previous, reason="recreate-requested")
        assert successor.transaction.pending_effect is None
        audit = json.loads(
            dict(successor.transaction.resource_bindings)[SUPERSEDED_PREFIX + "1"]
        )
        assert audit["displaced_pending"] == lock
        assert validate_rolling_supersession(previous, successor) is True
        _validate_successor(previous, successor)
