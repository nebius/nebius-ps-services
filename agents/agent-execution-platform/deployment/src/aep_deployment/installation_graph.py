"""Structural installation graph: release delivery is distinct from step readiness.

This boundary performs no IO, signatures, owner handoff or lifecycle effects.
The caller must supply independently authorized inputs before any apply owner
may consume the eventual complete plan. A structural result grants no authority.
"""

import json
from dataclasses import dataclass, field
from hashlib import sha256

import rfc8785

from aep_deployment.instance_bindings import _bounded_json, _validate
from aep_deployment.plan import installation_order


@dataclass(frozen=True, slots=True, repr=False)
class InstallationGraph:
    canonical_bytes: bytes
    sha256: str
    event_order: tuple[tuple[str, str], ...]
    authenticated: bool = field(default=False, init=False)
    qualified_for_apply: bool = field(default=False, init=False)
    qualified_for_runtime: bool = field(default=False, init=False)

    @property
    def plan(self):
        return json.loads(self.canonical_bytes)


def _snapshot(value):
    _bounded_json(value)
    try:
        return json.loads(rfc8785.dumps(value))
    except (ValueError, TypeError, RecursionError):
        raise ValueError("installation_json") from None


def compile_installation_graph(
    *, plan, candidate_worker_builds, retained_worker_builds, expected_release_owners
):
    """Bind explicit release owners and the required worker union without effects.

    Owner inputs are protected-plan selections, not observations or fencing proof.
    Retained-build inputs belong to the existing reachability/recovery owner;
    values omission cannot retire them. Both remain unauthenticated here.
    """
    plan = _snapshot(plan)
    candidate = _snapshot(candidate_worker_builds)
    retained = _snapshot(retained_worker_builds)
    expected = _snapshot(expected_release_owners)
    _validate(plan, "deployment-plan", "ProductInstallationPlan")
    order = installation_order(
        plan=plan,
        candidate_worker_builds=candidate,
        retained_worker_builds=retained,
        expected_release_owners=expected,
    )
    content = rfc8785.dumps(plan)
    return InstallationGraph(content, sha256(content).hexdigest(), order)
