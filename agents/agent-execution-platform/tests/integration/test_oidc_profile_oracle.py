"""Frozen OIDC-02 inventory; host pytest owns isolated real-network fixtures.

Each mandatory parameter is a distinct reported test ID. Missing prerequisites,
skips, xfails, unexpected exceptions and teardown/absence-verification failures
are failures, never optional UAT or acceptance evidence. No live IdP is used.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/oidc_profile.py"
spec = importlib.util.spec_from_file_location("aep_oidc_profile_fixture", FIXTURE)
assert spec is not None and spec.loader is not None
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)
pytestmark = pytest.mark.external


@pytest.fixture
def external_target():
    image, source, _directory = fixture.validate_host_inputs()
    return "owned-local-oidc:" + image + ":" + source


# Host pytest uses Docker's local CLI and protected files only. All HTTP, DNS,
# API and observer DB connections occur inside the owned Linux runner, not via
# a host socket guard escape or a published port.
@pytest.fixture(scope="module")
def runtime():
    with fixture.OIDCRuntime() as value:
        yield value


@pytest.mark.parametrize("case_id", fixture.CASE_IDS, ids=fixture.CASE_IDS)
def test_oidc_profile_runtime(runtime, case_id, record_property):
    record_property("oidc_runtime", runtime.identity)
    report = runtime.run_case(case_id)
    assert report == {
        "status": "passed",
        "case": case_id,
        "stages": list(fixture.STAGES[:-1]),
        "intervened": False,
    }
