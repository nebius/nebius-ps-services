"""Pure administrator request and approval binding; no cloud, API or credential I/O."""

from __future__ import annotations

import json
from typing import Any

from .tailscale_config import VERSION, digest, grants, networks


def intent(row: dict[str, Any]) -> dict[str, Any]:
    cfg, inputs = row["tailscale"], row.get("inputs", {})
    onboarding = cfg.get("onboarding", {})
    return {
        "component": row["instance_id"],
        "infrastructure": {
            k: inputs.get(k) for k in ("parent_id", "name", "subnet_id", "network_id")
        },
        "replicas": inputs.get("replicas", 2),
        "version": inputs.get("tailscale_version", VERSION),
        "tailnet": cfg.get("tailnet", ""),
        "tags": sorted(cfg.get("tags", [])),
        "routes": networks(cfg["routes"]),
        "policy": {
            "rules": cfg.get("policy", {}).get("rules", []),
            "tag_owners": cfg.get("policy", {}).get("tag_owners", []),
            "auto_approve": cfg.get("policy", {}).get("auto_approve", True),
        },
        "approval": cfg.get("approval", "external"),
        "enrollment_mode": cfg.get("auth", {}).get("mode", "oauth"),
        "ownership": {k: onboarding.get(k, "") for k in ("owner", "purpose", "environment")},
        "admin_requirements": onboarding.get("admin_requirements", []),
    }


def fingerprint(row: dict[str, Any]) -> str:
    return digest(intent(row))


def missing(row: dict[str, Any]) -> list[str]:
    value = intent(row)
    result = [key for key in ("tailnet", "tags") if not value[key]]
    result.extend("onboarding." + k for k in ("owner", "purpose") if not value["ownership"][k])
    if not value["policy"]["rules"]:
        result.append("policy.rules")
    return result


def assert_accepted(row: dict[str, Any]) -> None:
    accepted = row["tailscale"].get("onboarding", {}).get("accepted", {})
    if missing(row):
        raise ValueError(
            "Complete the administrator request before activation: " + ", ".join(missing(row))
        )
    if accepted.get("fingerprint") != fingerprint(row) or not accepted.get("reference"):
        raise ValueError(
            "Administrator handoff is missing or stale; run tailscale onboarding configure"
        )


def assert_activation(row: dict[str, Any]) -> None:
    """Admission shared by deployment and commands that resume or change access."""
    if row["tailscale"].get("stage") != "active":
        raise ValueError("Tailscale access requires active stage after administrator handoff")
    assert_accepted(row)


def request(row: dict[str, Any], *, infrastructure: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = row["tailscale"]
    value = intent(row)
    scopes = ["auth_keys", "devices:core", "devices:routes:read"]
    if value["approval"] == "api":
        scopes[-1] = "devices:routes"
    ref = cfg.get("auth", {}).get("secretstash", {})
    return {
        "schema": 1,
        "status": "DRAFT" if missing(row) else "READY_FOR_ADMIN",
        "intent_sha256": fingerprint(row),
        "intent": value,
        "missing": missing(row),
        "request": {
            "approve_tags": value["tags"],
            "oauth_scopes": scopes,
            "access_grants": grants(cfg),
            "route_auto_approvers": {r: value["tags"] for r in value["routes"]}
            if value["approval"] == "external" and value["policy"]["auto_approve"]
            else {},
            "confirm": [
                "Exact tailnet and gateway tags",
                "Access grants and route approval",
                "Device approval and Tailnet Lock signing requirements",
                "Credential delivery and rotation owner",
            ],
            "scope_note": "These scopes do not imply every API operation is restricted to two gateway devices.",
            "policy_note": (
                "Requested access does not revoke existing grants. The tailnet administrator "
                "must remove earlier broader grants when restricting access."
            ),
        },
        "credential_delivery": {
            "storage": "SecretStash" if ref else "protected environment/file reference",
            **{
                k: ref[k]
                for k in ("project_id", "secret_id", "component_instance", "secret_name")
                if k in ref
            },
            "payload_fields": ["client_id", "client_secret"] if ref else [],
            "reader_role": "mysterybox.payload-viewer on the exact secret" if ref else "",
            "note": "Tailnet administration and Nebius reader permissions have separate owners. Never paste secrets into the request.",
        },
        "infrastructure": infrastructure
        or {
            "status": "NOT_VERIFIED",
            "note": "Resource IDs are available after infrastructure deployment.",
        },
        "next": "Send this request to the administrators; then run tailscale onboarding configure, render and deploy.",
    }


def handoff(value: dict[str, Any]) -> str:
    """Explain the existing request without reading credentials or changing intent."""
    intent, requested = value["intent"], value["request"]
    delivery = value["credential_delivery"]
    oauth = intent["enrollment_mode"] == "oauth"
    api_credentials = oauth or intent["approval"] == "api"

    def text(item: Any) -> str:
        # Render config text literally, including terminal control characters.
        encoded = json.dumps(str(item), ensure_ascii=False)[1:-1]
        return "".join(char if char.isprintable() else ascii(char)[1:-1] for char in encoded)

    def names(items: list[str]) -> str:
        return ", ".join(text(item) for item in items) or "(not set)"

    lines = ["What to do", ""]
    if value["missing"]:
        lines.append("DRAFT: complete these fields before sending: " + names(value["missing"]))
    lines.append("1. Send the administrator message below through your internal approval process.")
    if oauth:
        lines.extend(
            [
                "2. Receive an OAuth client_id and client_secret securely from the Tailscale administrator.",
                "   cxcli uses them to create single-use gateway enrollment keys and manage devices.",
            ]
        )
    else:
        lines.extend(
            [
                "2. Receive one single-use, non-ephemeral, tagged auth key and its API key ID per gateway.",
                "   Keep each key in a protected environment/file reference for enrollment.",
                "   API credentials are still required for retirement; auth keys only enroll gateways.",
            ]
        )
        if api_credentials:
            lines.append(
                "   Also obtain OAuth client_id and client_secret for delegated route approval and API management."
            )
    if api_credentials:
        if delivery["storage"] == "SecretStash":
            destination = (
                delivery.get("secret_name") or delivery.get("secret_id") or "(linked secret)"
            )
            lines.extend(
                [
                    f"   You or an authorized cloud operator stores both fields in SecretStash: {text(destination)}.",
                    "   This is the storage destination, not a credential supplied by Tailscale.",
                    "   A container reference does not prove credentials are stored; cxcli needs payload-read access.",
                ]
            )
        else:
            lines.append(
                "   Configure client_id and a protected env:NAME or file:PATH reference for client_secret."
            )
    lines.extend(
        [
            "3. Record approval with tailscale onboarding configure, then render and deploy this configuration.",
            "   Complete the infrastructure deployment before activation. Changed intent needs renewed approval.",
            "Never put secret values in the request, config YAML, chat or command arguments.",
        ]
    )
    if not intent["policy"]["tag_owners"]:
        lines.append(
            "Leave cxcli's tag_owners empty and ask the administrator to define the gateway tags"
            + (" and issue the OAuth credential for those exact tags." if api_credentials else ".")
        )
    lines.extend(
        [
            "",
            "--- Copy for the Tailscale administrator ---",
            "Draft for review; missing fields must be completed before approval."
            if value["missing"]
            else "Please approve this Tailscale subnet-gateway request.",
            f"- Owner: {text(intent['ownership']['owner'] or '(not set)')}",
            f"- Purpose: {text(intent['ownership']['purpose'] or '(not set)')}",
            f"- Environment: {text(intent['ownership']['environment'] or '(not set)')}",
            f"- Tailnet: {text(intent['tailnet'] or '(not set)')}",
            f"- Gateways: {text(intent['replicas'])}; name: {text(intent['infrastructure'].get('name') or intent['component'])}",
            f"- Exact gateway tags: {names(intent['tags'])}",
            f"- Advertised subnets: {names(intent['routes'])}",
            "- Tag owners to approve: " + names(intent["policy"]["tag_owners"])
            if intent["policy"]["tag_owners"]
            else "- Tag ownership: administrator-managed; define the tags in the tailnet policy.",
            "- Access requested (confirm each source identity exists in the tailnet policy):",
        ]
    )
    for grant in requested["access_grants"]:
        traffic = "all protocols and ports" if grant["ip"] == ["*"] else names(grant["ip"])
        lines.append(f"  {names(grant['src'])} -> {names(grant['dst'])}: {traffic}")
    if not requested["access_grants"]:
        lines.append("  (not set)")
    if intent["approval"] == "api":
        lines.append(
            "- Route approval: delegate approval of the requested routes to cxcli (devices:routes)."
        )
    elif requested["route_auto_approvers"]:
        lines.append("- Route approval: configure these autoApprovers in the tailnet policy:")
        for route, tags in requested["route_auto_approvers"].items():
            lines.append(f"  {text(route)}: {names(tags)}")
    else:
        lines.append(
            "- Route approval: manually approve the requested routes on each enrolled gateway."
        )
    if not oauth:
        lines.append(
            "- Provide one single-use, non-ephemeral auth key with the exact gateway tags,"
            " plus its API key ID, for each gateway through an approved secure channel."
        )
        lines.append(
            "- API credentials are still required for retirement; auth keys only enroll gateways."
        )
    if api_credentials:
        lines.extend(
            [
                "- Create an OAuth client for the exact gateway tags above.",
                "- OAuth scopes: " + names(requested["oauth_scopes"]),
                "- Deliver client_id and client_secret through an approved secure channel; agree on a rotation owner.",
                "- Credential destination: "
                + text(delivery["storage"])
                + (
                    "; secret: "
                    + text(
                        delivery.get("secret_name")
                        or delivery.get("secret_id")
                        or "(linked secret)"
                    )
                    if delivery["storage"] == "SecretStash"
                    else ""
                ),
                "- " + text(requested["scope_note"]),
            ]
        )
    lines.extend(
        [
            "- Confirm whether device approval or Tailnet Lock signing requires action after enrollment.",
            "- " + text(requested["policy_note"]),
        ]
    )
    lines.extend("- Additional requirement: " + text(item) for item in intent["admin_requirements"])
    lines.extend(
        [
            "- Request fingerprint (SHA256): " + text(value["intent_sha256"]),
            "Please return the approval/ticket reference, approved fingerprint and protected credential location.",
            "--- End administrator message ---",
        ]
    )
    return "\n".join(lines)


def markdown(value: dict[str, Any]) -> str:
    return (
        "# Tailscale administrator handoff\n\n"
        + value["status"]
        + "\n\n"
        + "\n".join("    " + line if line else "" for line in handoff(value).splitlines())
        + "\n\n## Complete request JSON\n\n"
        + "```json\n"
        + json.dumps(value, indent=2)
        + "\n```\n"
    )
