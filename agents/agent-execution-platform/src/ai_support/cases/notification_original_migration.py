"""Unnumbered original-only contribution; ordinary registration is separate."""

from ai_support.cases.notification_original_schema import install_schema


def migrate_case_notification_original(connection, runtime):
    """Run only under actual existing migration custody; no numbering/backfill."""
    install_schema(connection, runtime)
