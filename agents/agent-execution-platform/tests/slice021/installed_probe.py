"""Invoked with isolated Python outside source; imports only installed product."""

import hashlib
import importlib.metadata
import importlib.resources
import importlib.util
import json
import sys
from pathlib import Path


def main():
    payload = json.loads(Path(sys.argv[1]).read_bytes())
    import ai_support
    import ai_support.contracts as contracts
    import ai_support.specialist_contracts as owner

    prefix = Path(sys.prefix).resolve()
    assert Path.cwd().resolve().is_relative_to(Path(payload["fixture_root"]).resolve())
    assert all(
        not Path.cwd().resolve().is_relative_to(Path(root).resolve())
        for root in payload["source_roots"]
    )
    assert all(not prefix.is_relative_to(Path(root).resolve()) for root in payload["source_roots"])
    for module in (ai_support, contracts, owner):
        locations = list(getattr(module, "__path__", ()))
        if getattr(module, "__file__", None):
            locations.append(module.__file__)
        assert locations and all(Path(path).resolve().is_relative_to(prefix) for path in locations)
    assert importlib.metadata.version(payload["distribution"]) == payload["version"]
    for resource, expected in payload["resources"].items():
        data = importlib.resources.files("ai_support").joinpath(resource).read_bytes()
        assert hashlib.sha256(data).hexdigest() == expected
    corpus = json.loads(Path(payload["corpus"]).read_bytes())
    catalog = json.loads(Path(payload["catalog"]).read_bytes())
    consumer = owner.SpecialistContracts()
    for profile in catalog["profiles"]:
        reference = {key: profile[key] for key in ("profile_id", "revision", "digest")}
        assert consumer.profile(reference) == profile
    calls = 0
    for case in corpus["wire_cases"]:
        if case["consumer"] == "frontend":
            continue
        for call in case["calls"]:
            validator = (
                contracts.ContractRegistry().validate
                if call["boundary"] == "contract"
                else consumer.validate_input
                if call["boundary"] == "input"
                else consumer.validate_result
            )
            value = call["value"]
            before = json.dumps(value, sort_keys=True)
            if call["accepted"]:
                assert validator(call["selector"], value) is value
            else:
                try:
                    validator(call["selector"], value)
                except ValueError:
                    pass
                else:
                    raise AssertionError("Installed consumer admitted a declared negative")
            assert json.dumps(value, sort_keys=True) == before
            calls += 1
    # Only independent fixture construction is loaded from a private test file.
    # Product imports above remain isolated and authenticated to this venv.
    spec = importlib.util.spec_from_file_location(
        "s21_installed_fixture", payload["binding_fixture"]
    )
    assert spec is not None and spec.loader is not None
    fixture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture)
    case = fixture.scenario(194, corpus, catalog)
    context = owner.BindingContext(
        **case["scope"],
        slots=tuple(owner.TrustedBindingSlot(**row) for row in case["slots"]),
        purpose_defaults=case["defaults"],
        eligible_selections=tuple(case["eligible"]),
    )
    result = consumer.choose_bindings(case["requested"], context)
    assert isinstance(result, tuple) and [row.slot_id for row in result] == [
        row["slot_id"] for row in case["requested"]
    ]
    for choice in result:
        source, selection = case["expected"][choice.slot_id]
        assert choice.source == source and choice.selection == selection
    print(
        json.dumps(
            {
                "installed_consumer": "passed",
                "wire_calls": calls,
                "profiles": 9,
                "origin": "isolated_artifact",
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
