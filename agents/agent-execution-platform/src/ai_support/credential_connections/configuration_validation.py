"""Pure checks on schema-admitted connection declarations; no credential resolution."""

import re
from datetime import datetime


def _validate_connection_text(value: object) -> None:
    """Validate text values; the original schema owns structure and string bounds."""
    if isinstance(value, str):
        if "\x00" in value:
            raise ValueError("connection_configuration") from None
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            raise ValueError("connection_configuration") from None
    elif isinstance(value, dict):
        for item in value.values():
            _validate_connection_text(item)
    elif isinstance(value, list):
        for item in value:
            _validate_connection_text(item)


def _validate_smtp_configuration(request: dict) -> None:
    """Check declared modes and calendar syntax, without a clock or OAuth lookup."""
    smtp = request["smtp_profile"]
    if smtp is not None:
        expected = {
            "smtp_password": "password",
            "smtp_app_password": "app_password",
            "smtp_expiring_token": "expiring_token",
            "service_oauth": "oauth",
            "delegated_oauth": "oauth",
        }
        if smtp["authentication"]["kind"] != expected.get(request["auth_profile"]):
            raise ValueError("connection_configuration") from None
        if smtp["authentication"]["kind"] == "expiring_token":
            timestamp = smtp["authentication"]["expires_at"]
            if (
                re.fullmatch(
                    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-5][0-9]"
                    r"(?:\.[0-9]+)?(?:[Zz]|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])",
                    timestamp,
                )
                is None
            ):
                raise ValueError("connection_configuration") from None
            try:
                datetime.fromisoformat(timestamp.upper())
            except ValueError:
                raise ValueError("connection_configuration") from None
