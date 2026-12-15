"""Check the real current suffix after disposable grant fixture setup."""

from psycopg import sql

from ai_support.db.application_migrations import migrate_application


def advance_to_current(database, expected):
    ledger = sql.Identifier("aep", "application_migrations")
    with database.connect() as db:
        before = db.execute(
            "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
        ).fetchall()
        assert [version for version, _ in before] == list(range(1, expected + 1))
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended('aep.foundation.migration',0))")
        migrate_application(db, ledger, database.bindings["application"])
    after = database.observe(
        "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
    )
    assert after[:expected] == before
    assert [version for version, _ in after] == list(range(1, 72))
