from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

from nebius_cxcli import soperator_campaign_cli


def _load_target(reported, frozen):
    node = next(
        n
        for n in ast.walk(ast.parse(Path(soperator_campaign_cli.__file__).read_text()))
        if isinstance(n, ast.FunctionDef) and n.name == "_load_target"
    )
    used = []
    cli = SimpleNamespace(
        Any=object,
        Path=Path,
        load_soperator_release_snapshot=lambda _path: reported,
        soperator_release_snapshot_path=lambda reports, target: reports / target,
        ensure_soperator_release_source=lambda snapshot: (
            used.append(snapshot) or SimpleNamespace(source_dir="source")
        ),
        _rendered_soperator_upstream_values=lambda _flux: {},
        compile_checks_policy=lambda _source, _values: "policy",
        _soperator_upgrade_expected_static_slurm_nodes=lambda _values: (),
    )
    environment = {
        "cli": cli,
        "paths": SimpleNamespace(reports_dir=Path("reports")),
        "intent": SimpleNamespace(target_ref="mk8s"),
        "frozen": SimpleNamespace(snapshot=frozen),
        "target_paths": SimpleNamespace(flux_dir=Path("flux")),
    }
    module = ast.fix_missing_locations(ast.Module(body=[node], type_ignores=[]))
    exec(compile(module, "<campaign-checks-target>", "exec"), environment)
    return environment["_load_target"], used


def _snapshot(**changes):
    fields = {
        "release": "4.1.18",
        "commit": "c" * 40,
        "archive_sha256": "sha256:" + "a" * 64,
        "capability_sha256": "sha256:" + "b" * 64,
        "snapshot_sha256": "sha256:" + "1" * 64,
    }
    return SimpleNamespace(**{**fields, **changes})


def test_final_reconcile_readmission_of_the_same_release_keeps_the_campaign_target():
    frozen = _snapshot()
    # The accepted generation admitted the same artifacts under its own request.
    load, used = _load_target(_snapshot(snapshot_sha256="sha256:" + "2" * 64), frozen)
    assert load() == ("policy", (), ())
    assert used == [frozen]


@pytest.mark.parametrize("field", ["release", "commit", "archive_sha256", "capability_sha256"])
def test_another_release_behind_the_campaign_target_is_refused(field):
    load, used = _load_target(_snapshot(**{field: "other"}), _snapshot())
    with pytest.raises(RuntimeError, match="target release identity changed"):
        load()
    assert used == []
