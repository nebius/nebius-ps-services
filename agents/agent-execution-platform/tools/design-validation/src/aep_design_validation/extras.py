"""Fixture predicates for domain lifecycle, observability and package ownership."""

import copy

from jsonschema import FormatChecker

from .predicates.delivery_validation import implementation_errors, reopen_errors, steering_errors
from .predicates.observability_validation import catalog_errors, deployment_errors
from .schemas import validator as Draft202012Validator


def validate_extras(load, domain, check):
    components = load("components.json")["components"]
    component_keys = {c["key"] for c in components}
    acceptance = load("acceptance.json")["tests"]
    tests = {t["id"] for t in acceptance}
    implementation = load("implementation.json")
    check(
        not implementation_errors(implementation, acceptance, component_keys),
        "Implementation contract ownership",
    )
    for fixture in load("fixtures/domain.json")["predicate_policy_fixtures"]:
        for key, definition in [("predicate", "GraphPredicate"), ("assessment", "ClaimAssessment")]:
            schema = {"$defs": domain["$defs"], "$ref": "#/$defs/" + definition}
            Draft202012Validator(schema, format_checker=FormatChecker()).validate(fixture[key])
            check(True, "Predicate fixture shape")
        matches = fixture["assessment"] in fixture["predicate"]["allowed_assessments"]
        check(
            matches == fixture["expected_match"],
            f"Predicate assessment policy fixture {fixture['name']}",
        )
    for fixture in load("fixtures/domain.json")["fixtures"]:
        schema = {"$defs": domain["$defs"], "$ref": "#/$defs/" + fixture["definition"]}
        validator = Draft202012Validator(schema, format_checker=FormatChecker())
        issues = list(validator.iter_errors(fixture["value"]))
        check(
            (not issues) == fixture["expected_valid"],
            f"Fixture {fixture['name']}: {[x.message for x in issues]}",
        )
    reopen_fixtures = load("fixtures/domain.json")["reopen_semantic_fixtures"]
    for fixture in reopen_fixtures["cases"]:
        state = copy.deepcopy(reopen_fixtures[fixture.get("base", "base")])
        for patch in fixture["patches"]:
            parent = state
            for key in patch["path"][:-1]:
                parent = parent[key]
            parent[patch["path"][-1]] = patch["value"]
        issues = reopen_errors(state)
        check(issues == fixture["expected_codes"], f"Reopen fixture {fixture['name']}: {issues}")
    steering_fixtures = load("fixtures/domain.json")["steering_semantic_fixtures"]
    for fixture in steering_fixtures["cases"]:
        state = copy.deepcopy(steering_fixtures["base"])
        for patch in fixture["patches"]:
            parent = state
            for key in patch["path"][:-1]:
                parent = parent[key]
            parent[patch["path"][-1]] = patch["value"]
        check(
            steering_errors(state) == fixture["expected_codes"],
            "Steering semantics " + fixture["name"],
        )
    observability = load("observability.json")
    obs_schema = Draft202012Validator(load("schemas/observability.schema.json"))
    obs_schema.validate(observability)
    check(not catalog_errors(observability, components, tests), "Invalid observability catalog")
    for fixture in load("fixtures/domain.json")["observability_catalog_fixtures"]:
        candidate = copy.deepcopy(observability)
        if fixture["path"]:
            parent = candidate
            for part in fixture["path"][:-1]:
                parent = parent[part]
            parent[fixture["path"][-1]] = fixture["value"]
        issues = list(obs_schema.iter_errors(candidate))
        if not issues:
            issues = catalog_errors(candidate, components, tests)
        check(
            (not issues) == fixture["expected_valid"],
            f"Observability catalog fixture {fixture['name']}: {issues}",
        )
    fixture_bases = {
        fixture["name"]: fixture["value"] for fixture in load("fixtures/domain.json")["fixtures"]
    }
    for fixture in load("fixtures/domain.json")["observability_semantic_fixtures"]:
        candidate = copy.deepcopy(fixture_bases[fixture["base_fixture"]])
        for patch in fixture["patches"]:
            parent = candidate
            for part in patch["path"][:-1]:
                parent = parent[part]
            key = patch["path"][-1]
            if patch["op"] == "remove":
                del parent[key]
            elif patch["op"] == "add" and isinstance(parent, list):
                parent.insert(key, copy.deepcopy(patch["value"]))
            elif patch["op"] in {"add", "replace"}:
                parent[key] = copy.deepcopy(patch["value"])
            else:
                raise ValueError(f"Unknown fixture patch operation {patch['op']}")
        shape = {"$defs": domain["$defs"], "$ref": "#/$defs/DeploymentProfile"}
        shape_errors = list(Draft202012Validator(shape).iter_errors(candidate))
        # A few endpoint cases intentionally fail both structural and semantic layers.
        if fixture["expected_valid"]:
            check(not shape_errors, f"Positive deployment shape {fixture['name']}: {shape_errors}")
        issues = deployment_errors(candidate, observability)
        check(
            (not issues) == fixture["expected_valid"],
            f"Observability semantic fixture {fixture['name']}: {issues}",
        )
    for fixture in load("fixtures/domain.json")["fixtures"]:
        if fixture["definition"] == "DeploymentProfile" and fixture["expected_valid"]:
            issues = deployment_errors(fixture["value"], observability)
            check(not issues, f"Deployment observability {fixture['name']}: {issues}")
    for fixture in load("fixtures/implementation.json")["cases"]:
        candidate = copy.deepcopy(implementation)
        candidate_tests = copy.deepcopy(acceptance)
        for mutation in fixture["mutations"]:
            parent = candidate_tests if mutation["target"] == "acceptance" else candidate
            for part in mutation["path"][:-1]:
                parent = parent[part]
            key = mutation["path"][-1]
            if mutation.get("op") == "remove":
                del parent[key]
            else:
                parent[key] = mutation["value"]
        issues = implementation_errors(candidate, candidate_tests, component_keys)
        check(
            issues == fixture["expected_codes"],
            f"Implementation semantics {fixture['name']}: {issues}",
        )
