"""Closed catalog-control selectors; no key, URL or caller authorization."""

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control.inputs import identity

from .contracts import GatewayError, require, revision

MAX_CATALOG_COMMAND_BYTES = 524288
_BASE = {
    "tenant_id",
    "application_project_id",
    "catalog_operation_id",
    "expected_designation_revision",
    "boot_epoch",
    "boot_id",
}


def catalog_command(action, raw, registry=None):
    try:
        require(type(raw) is bytes and 0 < len(raw) <= MAX_CATALOG_COMMAND_BYTES)
        value = strict_json(raw, max_bytes=MAX_CATALOG_COMMAND_BYTES)
        fields = _BASE if action == "claim" else _BASE | {"claim_id"}
        if action == "complete":
            fields |= {"observation"}
        require(action in {"claim", "dispatch", "complete", "status"})
        require(type(value) is dict and set(value) == fields)
        for name, item in value.items():
            if name in {"expected_designation_revision", "boot_epoch"}:
                revision(item)
            elif name == "observation":
                require(registry is not None)
                registry.validate("ModelCatalogObservation", item)
                require(type(item["attempted_sends"]) is int)
                require(item["http_status"] is None or type(item["http_status"]) is int)
            else:
                identity(item)
        # Parsing must not erase invalid numeric types before the checks above.
        return strict_json(canonical_json(value), max_bytes=MAX_CATALOG_COMMAND_BYTES)
    except (KeyError, TypeError, ValueError, UnicodeError, RecursionError):
        raise GatewayError("Model catalog command refused") from None
