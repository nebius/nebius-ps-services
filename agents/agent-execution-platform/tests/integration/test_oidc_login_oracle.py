"""Whole OIDC-01 oracle; separate from all 33 retained OIDC-02 cases.

Only the fixture module is loaded during collection. Product imports, keys,
services and sockets occur after the explicit external-target/runtime gates.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[1] / "fixtures/oidc_login/full_runtime.py"
_SPEC = importlib.util.spec_from_file_location("aep_oidc_login_full_runtime", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
fixture = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(fixture)
pytestmark = pytest.mark.external


@pytest.fixture
def external_target():
    image, source, _directory = fixture.base.validate_host_inputs()
    return "owned-local-oidc-login:" + image + ":" + source


@pytest.fixture(scope="module")
def runtime():
    with fixture.LoginRuntime() as value:
        yield value


@pytest.mark.parametrize("case_id", fixture.CASE_IDS, ids=fixture.CASE_IDS)
def test_oidc_login_runtime(runtime, case_id, record_property):
    record_property("oidc_login_runtime", runtime.identity)
    assert runtime.run_case(case_id) == {
        "status": "passed",
        "case": case_id,
        "stages": list(fixture.base.STAGES[:-1]),
        "intervened": False,
    }
