"""Pure explicit-setting compatibility, never model eligibility or authorization.

The integrating owner must acquire authentic, current capabilities and enforce
model, grant, caching and lifecycle requirements separately. An empty diagnostic
list means only that the supplied explicit settings have no compatibility conflict.
"""

from __future__ import annotations

from typing import Any

from ai_support.contracts import ContractRegistry

_REGISTRY = ContractRegistry()


def _validate(choice: dict[str, Any], supported: dict[str, Any]) -> None:
    try:
        _REGISTRY.validate("ModelSelection", choice)
        _REGISTRY.validate("SupportedModelSettings", supported)
        # JSON Schema accepts integral floats; token limits require actual integers.
        for value in (choice["settings"]["max_output_tokens"], supported["max_output_tokens"]):
            if value is not None and type(value) is not int:
                raise ValueError
        # Keep exact digest identity even where a regex '$' admits a final newline.
        for value in (choice["settings_capability_digest"], supported["settings_digest"]):
            if value is not None and len(value) != 64:
                raise ValueError
        bounds = supported["temperature_range"]
        if bounds is not None and bounds["minimum"] > bounds["maximum"]:
            raise ValueError
        recommendation = supported["recommended_reasoning_effort"]
        if (
            recommendation is not None
            and recommendation not in supported["reasoning_effort_values"]
        ):
            raise ValueError
    except (ValueError, TypeError, KeyError, RecursionError, OverflowError):
        raise ValueError("Model settings contracts rejected") from None


def model_settings_errors(choice: dict[str, Any], supported: dict[str, Any]) -> list[str]:
    """Return detached, sorted diagnostics; reject malformed complete inputs.

    Both contracts and support consistency are checked before all-null, unavailable
    or stale shortcuts. Canonical contract validation rejects unsafe/nonfinite JSON.
    Caching is checked only as part of ModelSelection's shape, never resolved here.
    No settings are changed, recommended, defaulted or promoted to readiness.
    """
    _validate(choice, supported)
    requested = choice["settings"]
    if all(value is None for value in requested.values()):
        return []
    if supported["state"] != "qualified":
        return ["MODEL_SETTINGS_UNQUALIFIED"]
    if choice["settings_capability_digest"] != supported["settings_digest"]:
        return ["MODEL_SETTINGS_STALE"]

    errors = []
    effort = requested["reasoning_effort"]
    if effort is not None and effort not in supported["reasoning_effort_values"]:
        errors.append("MODEL_EFFORT_UNSUPPORTED")
    output = requested["max_output_tokens"]
    if output is not None and output > supported["max_output_tokens"]:
        errors.append("MODEL_OUTPUT_LIMIT")
    temperature = requested["temperature"]
    bounds = supported["temperature_range"]
    if temperature is not None and (
        bounds is None or not bounds["minimum"] <= temperature <= bounds["maximum"]
    ):
        errors.append("MODEL_TEMPERATURE_UNSUPPORTED")
    return errors
