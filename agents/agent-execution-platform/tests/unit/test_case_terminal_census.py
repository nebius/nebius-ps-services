"""Finite SQL declaration controls; runtime custody and visibility require SQL tests."""

from ai_support.cases import terminal_census_sql as census


def test_fixed_scope_and_lock_order_preserve_fresh_void_contract():
    body = census.body()
    assert census.ARGUMENTS == (
        "case_id text,workflow_binding_id text,peer_certificate_sha256 text,"
        "peer_not_before timestamptz,peer_not_after timestamptz"
    )
    assert "current_setting('transaction_isolation')<>'read committed'" in body
    assert (
        body.index("aep.foundation.migration")
        < body.index("FROM aep.case_fences")
        < body.index("FROM aep.workflow_bindings")
    )
    positions = [body.index("LOCK TABLE aep." + name + " IN SHARE MODE") for name in census.TABLES]
    assert positions == sorted(positions)
    assert "pid=pg_backend_pid()" in body and "mode='ShareLock'" in body
    assert "FOR pass IN 1..2 LOOP" in body and "current_original IS DISTINCT FROM retained" in body
    assert body.endswith("  RETURN;\nEND\n") and "RETURN result" not in body
    for name in census.TABLES:
        assert (
            "EXISTS(SELECT 1 FROM aep."
            + name
            + " WHERE tenant_id=tenant AND application_project_id=project)"
            in body
        )
    assert "aep.case_loader_worker_bytes" not in body
    assert "'credential_purpose','seal_case_generation'" in body
    assert "SECURITY DEFINER" not in body


def test_project_policy_requires_both_pinned_roles_without_principal_selector():
    assert census.POLICY_EXPRESSION.startswith(
        "SESSION_USER=@LOGIN@::name AND CURRENT_USER=@OWNER@::name AND "
    )
    assert (
        "aep.tenant_id" in census.POLICY_EXPRESSION and "aep.project_id" in census.POLICY_EXPRESSION
    )
    assert "principal" not in census.POLICY_EXPRESSION
    assert census.worker_record_checks().count("seal_case_generation") >= 2
