"""Closed, transaction-local census; never a terminal writer or detached permit."""

import re

from ai_support.deployment_control import worker_seal_purpose_schema as seal

from . import command_loader_sql as loader
from . import message_application_authority_sql as authority
from . import message_application_sql as message

TABLES = (
    "task_permission_heads",
    "task_permission_records",
    "task_permission_authorities",
    "approvals",
    "task_graph_revisions",
    "task_graph_contexts",
)
GRAPH_TABLES = ("task_graph_revisions", "task_graph_contexts")
POLICY = "case_terminal_census_scope"
POLICY_EXPRESSION = (
    "SESSION_USER=@LOGIN@::name AND CURRENT_USER=@OWNER@::name AND "
    "tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND "
    "application_project_id=nullif(current_setting('aep.project_id',true),'')"
)
ARGUMENTS = (
    "case_id text,workflow_binding_id text,peer_certificate_sha256 text,"
    "peer_not_before timestamptz,peer_not_after timestamptz"
)
SIGNATURE = "aep.assert_case_terminal_census(text,text,text,timestamptz,timestamptz)"


def worker_record_checks():
    names = (
        "registration_id",
        "tenant_id",
        "application_project_id",
        "enrollment_record",
        "enrollment_sha256",
        "evidence_record",
    )
    value = " AND ".join(
        "(" + check + ")" for check in (*seal._seal_enrollment, *seal._seal_evidence)
    )
    return re.sub(r"(?<![\w'\".])(" + "|".join(names) + r")(?![\w'\"])", r"w.\1", value)


def _worker_bytes():
    """Inline the existing closed record renderer with the one selected purpose."""
    body = authority.worker_bytes_body().replace("commit_case_message", "seal_case_generation")
    assert body.startswith("BEGIN CASE kind\n") and body.endswith("END CASE; END")
    body = body.removeprefix("BEGIN ").removesuffix(" END")
    body = re.sub(r"\bkind\b", "worker_kind", body)
    body = re.sub(r"\bvalue\b", "worker_value", body)
    assert body.count("RETURN convert_to(") == 2
    return (
        "FOR worker_kind,worker_value,raw IN SELECT 'enrollment',w.enrollment_record,w.enrollment_bytes "
        "UNION ALL SELECT 'evidence',w.evidence_record,w.evidence_bytes LOOP\n"
        + body.replace("RETURN convert_to(", "expected_bytes=convert_to(")
        + " IF expected_bytes IS DISTINCT FROM raw THEN RAISE EXCEPTION 'case_census_peer' "
        "USING ERRCODE='P0403'; END IF; END LOOP;"
    )


def _intent_bytes():
    branch = message._record_branch(
        "worker_install_intent", message.RECORD_FIELDS["worker_install_intent"]
    )
    assert branch.startswith("WHEN 'worker_install_intent' THEN\n")
    branch = branch.removeprefix("WHEN 'worker_install_intent' THEN\n")
    assert branch.count("RETURN convert_to(") == 1
    branch = branch.replace("commit_case_message", "seal_case_generation")
    branch = re.sub(r"\bvalue\b", "checked", branch)
    return branch.replace("RETURN convert_to(", "expected_bytes=convert_to(")


def body():
    """Reuse only the fixed current-authority/Case join, with checked source cuts.

    The loader's request parser, pagination, output and worker purpose do not
    participate. A changed source boundary fails compilation instead of silently
    selecting another range. No runtime caller provides SQL or an authority result.
    """
    source = loader.LOAD_BODY
    prefix, separator, _ = source.partition(
        "  high_watermark=(stream->>'next_sequence')::bigint-1;"
    )
    assert separator and source.count(separator) == 1
    prefix = prefix.replace(
        "requested_case text=$1; wire bytea=$2;",
        "requested_case text=$1; requested_binding text=$2;",
    )
    begin = "  IF wire IS NULL OR octet_length(wire)=0 THEN"
    end = "  IF requested_case IS NULL OR length(requested_case) NOT BETWEEN 1 AND 512 THEN"
    before, found, tail = prefix.partition(begin)
    assert found and prefix.count(begin) == 1
    _, found, tail = tail.partition(end)
    assert found and prefix.count(end) == 1
    prefix = before + (
        "  IF requested_binding IS NULL OR length(requested_binding) NOT BETWEEN 1 AND 512 THEN "
        "RAISE EXCEPTION 'case_census_request' USING ERRCODE='P0422'; END IF;\n"
        "  request=jsonb_build_object('workflow_binding_id',requested_binding);\n" + end + tail
    )
    old = (
        "  IF w.enrollment_bytes IS DISTINCT FROM aep.case_loader_worker_bytes('enrollment',w.enrollment_record)\n"
        "    OR w.evidence_bytes IS DISTINCT FROM aep.case_loader_worker_bytes('evidence',w.evidence_record) THEN\n"
        "    RAISE EXCEPTION 'case_message_peer' USING ERRCODE='P0403'; END IF;"
    )
    assert prefix.count(old) == 1
    prefix = prefix.replace(old, _worker_bytes())
    prefix = prefix.replace(
        "'credential_purpose','load_case_commands'", "'credential_purpose','seal_case_generation'"
    )
    marker = "  IF w.evidence_record->'install_response'->>'request_digest' IS DISTINCT FROM"
    assert prefix.count(marker) == 1
    prefix = prefix.replace(marker, _intent_bytes() + marker)
    original = "aep.case_loader_canonical('worker_install_intent',checked)"
    assert prefix.count(original) == 1
    prefix = prefix.replace(original, "expected_bytes")
    # Census is not the owner of cancellation or terminal eligibility. Preserve
    # exact identity/deadline joins without imposing the loader's live-work gate.
    for line in (
        "    AND fence->'cancel_requested'='false'::jsonb AND fence->'cancellation_generation'='0'::jsonb\n",
        "    AND fence->'effect_admission_generation'='0'::jsonb",
    ):
        assert prefix.count(line) == 1
        prefix = prefix.replace(line, "")
    declaration, found, executable = prefix.partition("BEGIN\n")
    assert found
    before, found, guards = executable.partition(
        "  PERFORM pg_advisory_xact_lock(hashtextextended('aep.foundation.migration',0));"
    )
    assert found
    guards = found + guards
    locks = "\n".join("LOCK TABLE aep." + name + " IN SHARE MODE;" for name in TABLES)
    exists = " OR ".join(
        "EXISTS(SELECT 1 FROM aep."
        + name
        + " WHERE tenant_id=tenant AND application_project_id=project)"
        for name in TABLES
    )
    return declaration + (
        "  pass integer; worker_kind text; worker_value jsonb; raw bytea; expected_bytes bytea;\n"
        "  retained jsonb; current_original jsonb;\nBEGIN\n"
        + before
        + "  FOR pass IN 1..2 LOOP\n"
        + guards
        + """
  IF NOT EXISTS(SELECT 1 FROM aep.case_intakes i JOIN aep.cases c
    USING(tenant_id,application_project_id,case_id)
    WHERE i.tenant_id=tenant AND i.application_project_id=project AND i.case_id=requested_case
      AND i.workflow_binding_id=requested_binding AND c.record->>'case_id'=requested_case
      AND c.record->'generation'='1'::jsonb) THEN
    RAISE EXCEPTION 'case_census_association' USING ERRCODE='P0409'; END IF;
  current_original=jsonb_build_object('registration',registration,'observation',observation,
    'configuration',to_jsonb(configuration_head),'enrollment',w.enrollment_sha256,
    'evidence',w.evidence_sha256,'worker',to_jsonb(worker),'recovery',recovery,
    'tenant',tenant,'project',project,'fence',fence,'binding',stream);
  IF pass=1 THEN
    retained=current_original;
"""
        + locks
        + """
  ELSIF current_original IS DISTINCT FROM retained THEN
    RAISE EXCEPTION 'case_census_authority_changed' USING ERRCODE='P0403'; END IF;
  END LOOP;
  IF (SELECT count(DISTINCT relation) FROM pg_locks WHERE pid=pg_backend_pid()
      AND granted AND mode='ShareLock' AND relation=ANY(@CENSUS_RELATIONS@::regclass[]))<>6 THEN
    RAISE EXCEPTION 'case_census_locks' USING ERRCODE='P0503'; END IF;
  IF EXISTS(SELECT 1 FROM pg_policy WHERE polrelid=ANY(@CENSUS_RELATIONS@::regclass[])
      AND NOT polpermissive) THEN
    RAISE EXCEPTION 'case_census_catalog' USING ERRCODE='P0503'; END IF;
  IF (SELECT count(*) FROM pg_policy WHERE polrelid=ANY(@GRAPH_RELATIONS@::regclass[])
      AND polname='case_terminal_census_scope' AND polcmd='r' AND polpermissive
      AND polroles=ARRAY[to_regrole(@OWNER@)::oid] AND polwithcheck IS NULL
      AND pg_get_expr(polqual,polrelid)=@CENSUS_POLICY@)<>2
    OR (SELECT array_agg(relname::text ORDER BY relname) FROM pg_class
      WHERE relnamespace='aep'::regnamespace AND relkind IN ('r','p','v','m','f','S','c'))
      IS DISTINCT FROM @CATALOG_RELATIONS@::text[] THEN
    RAISE EXCEPTION 'case_census_catalog' USING ERRCODE='P0503'; END IF;
  IF """
        + exists
        + """ THEN RAISE EXCEPTION 'case_census_work_present' USING ERRCODE='P0409'; END IF;
  IF clock_timestamp()>=clock_limit OR clock_timestamp()>=least(worker.expires_at,peer_end) THEN
    RAISE EXCEPTION 'case_census_expired' USING ERRCODE='P0403'; END IF;
  RETURN;
END
"""
    )
