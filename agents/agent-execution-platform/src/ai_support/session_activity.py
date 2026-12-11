"""Server-owned browser idle deadlines; authority observations never renew them."""

from datetime import datetime, timedelta

IDLE_WINDOW = timedelta(minutes=30)


class IdleSessionError(ValueError):
    def __init__(self, outcome):
        super().__init__("Browser activity unavailable")
        self.outcome = outcome


def read_activity(db, tenant, session_id, absolute_expiry, *, lock=False):
    row = db.execute(
        "SELECT idle_expires_at FROM aep.session_activity "
        "WHERE tenant_id=%s AND session_hash=%s" + (" FOR UPDATE" if lock else ""),
        (tenant, session_id),
    ).fetchone()
    # Read wall time after any row-lock wait, never transaction-start time.
    now = db.execute("SELECT clock_timestamp()").fetchone()[0]
    if row is None or not isinstance(row[0], datetime) or row[0] > absolute_expiry:
        raise IdleSessionError("unavailable")
    if min(row[0], absolute_expiry) <= now:
        raise IdleSessionError("expired")
    return row[0], now


def record_activity(db, current):
    previous, now = read_activity(
        db, current.tenant_id, current.session_id, current.expires_at, lock=True
    )
    deadline = min(current.expires_at, max(previous, now + IDLE_WINDOW))
    db.execute(
        "UPDATE aep.session_activity SET idle_expires_at=%s WHERE tenant_id=%s AND session_hash=%s",
        (deadline, current.tenant_id, current.session_id),
    )


def issue_activity(db, tenant, session_id, validated_at, expires_at):
    db.execute(
        "INSERT INTO aep.session_activity(tenant_id,session_hash,idle_expires_at) "
        "VALUES (%s,%s,%s)",
        (tenant, session_id, min(expires_at, validated_at + IDLE_WINDOW)),
    )


def browser_activity(request):
    # Repeated checks within one request (download chunks, custody I/O, etc.)
    # do not constitute new browser activity. Streaming requests are conservative.
    return (
        not request.scope.get("aep.activity_recorded", False)
        and request.method in {"GET", "POST", "PUT", "PATCH", "DELETE"}
        and "text/event-stream" not in request.headers.get("accept", "").lower()
    )
