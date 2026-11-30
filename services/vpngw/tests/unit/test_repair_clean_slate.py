"""Confirmed repair uninstalls before it reinstalls, behind a simulation guard."""

from __future__ import annotations

import os
import time

import pytest

from nebius_vpngw import repair_guest, repair_runtime

QUERY = ["dpkg-query", "-W", "-f=${binary:Package}\t${db:Status-Status}\n"]


def table(rows: dict[str, str]) -> str:
    return "".join(f"{name}\t{status}\n" for name, status in rows.items())


def fake_command(responses):
    calls = []

    def command(args, **_kwargs):
        calls.append(args)
        for match, result in responses:
            if match(args):
                return result() if callable(result) else result
        raise AssertionError(f"unexpected command: {args}")

    return command, calls


class TestPurgeExclusive:
    def test_purges_present_exclusive_packages_after_clean_simulation(self):
        installed = {"frr": "installed", "strongswan-swanctl": "installed", "nftables": "installed"}
        states = iter([table(installed), table({"nftables": "installed"})])
        command, calls = fake_command(
            [
                (lambda args: args[0] == "dpkg-query", lambda: (0, next(states))),
                (
                    lambda args: "--simulate" in args,
                    (0, "Purg frr [10.0]\nPurg strongswan-swanctl [5.9]\n"),
                ),
                (lambda args: "--assume-yes" in args, (0, "")),
            ]
        )
        purged = repair_runtime.purge_exclusive(command=command, check=lambda: None)
        assert purged == ["frr", "strongswan-swanctl"]
        assert any("--assume-yes" in args for args in calls)
        # nftables is shared infrastructure and never purged.
        assert all("nftables" not in args for args in calls if args[0] == "apt-get")

    def test_simulated_foreign_removal_aborts_before_any_change(self):
        command, calls = fake_command(
            [
                (
                    lambda args: args[0] == "dpkg-query",
                    (0, table({"frr": "installed"})),
                ),
                (lambda args: "--simulate" in args, (0, "Remv iproute2 [6.1]\n")),
            ]
        )
        with pytest.raises(RuntimeError, match="outside the product-exclusive set: iproute2"):
            repair_runtime.purge_exclusive(command=command, check=lambda: None)
        assert not any("--assume-yes" in args for args in calls)

    def test_simulated_installation_aborts(self):
        command, _calls = fake_command(
            [
                (lambda args: args[0] == "dpkg-query", (0, table({"frr": "installed"}))),
                (lambda args: "--simulate" in args, (0, "Inst frr (10.1)\n")),
            ]
        )
        with pytest.raises(RuntimeError, match="proposed an installation"):
            repair_runtime.purge_exclusive(command=command, check=lambda: None)

    def test_absent_packages_are_a_recorded_noop(self):
        command, calls = fake_command(
            [(lambda args: args[0] == "dpkg-query", (0, table({"nftables": "installed"})))]
        )
        assert repair_runtime.purge_exclusive(command=command, check=lambda: None) == []
        assert calls == [QUERY]

    def test_purge_residue_fails_closed(self):
        states = iter(
            [table({"frr": "installed"}), table({"frr": "installed"})]
        )
        command, _calls = fake_command(
            [
                (lambda args: args[0] == "dpkg-query", lambda: (0, next(states))),
                (lambda args: "--simulate" in args, (0, "Purg frr [10.0]\n")),
                (lambda args: "--assume-yes" in args, (0, "")),
            ]
        )
        with pytest.raises(RuntimeError, match="left residue: frr"):
            repair_runtime.purge_exclusive(command=command, check=lambda: None)

    def test_legacy_config_files_are_included_in_the_purge(self):
        states = iter([table({"strongswan": "config-files"}), table({})])
        command, calls = fake_command(
            [
                (lambda args: args[0] == "dpkg-query", lambda: (0, next(states))),
                (lambda args: "--simulate" in args, (0, "Purg strongswan [5.9]\n")),
                (lambda args: "--assume-yes" in args, (0, "")),
            ]
        )
        assert repair_runtime.purge_exclusive(command=command, check=lambda: None) == [
            "strongswan"
        ]
        assert any("strongswan" in args for args in calls if "--assume-yes" in args)


class TestPruneReconstructionHistory:
    def test_keeps_current_and_newest_previous_operation(self, tmp_path, monkeypatch):
        monkeypatch.setattr(repair_guest, "ROOT", tmp_path)
        monkeypatch.setattr(repair_guest.storage, "sync", lambda _path: None)
        for base in ("archives", "payload"):
            for index, name in enumerate(("op-old", "op-previous", "op-current")):
                folder = tmp_path / base / name
                folder.mkdir(parents=True)
                stamp = time.time() - (100 - index)
                os.utime(folder, (stamp, stamp))
        removed = repair_guest.prune_reconstruction_history("op-current")
        assert removed == {"archives": ["op-old"], "payload": ["op-old"]}
        for base in ("archives", "payload"):
            assert sorted(entry.name for entry in (tmp_path / base).iterdir()) == [
                "op-current",
                "op-previous",
            ]

    def test_missing_bases_are_tolerated(self, tmp_path, monkeypatch):
        monkeypatch.setattr(repair_guest, "ROOT", tmp_path)
        assert repair_guest.prune_reconstruction_history("op") == {}
