"""Unexecuted Case-worker binding DDL; root owns numbered migration and catalog proof."""

from psycopg import sql

from . import worker_registration_records as records

TABLE = "case_worker_bindings"
IDENTITY_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$"
DIGEST_PATTERN = r"^[0-9a-f]{64}$"
UTC_PATTERN = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$"
UTC6_PATTERN = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z$"
_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_IMAGE = (
    r"^[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?(?::[1-9][0-9]{0,4})?"
    r"(?:/[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*)+@sha256:[0-9a-f]{64}$"
)


def _all(*clauses):
    return "(" + " AND ".join(clauses) + ")"


def _text(value, pattern, maximum):
    value = f"({value})"
    return _all(
        f"jsonb_typeof({value})='string'",
        f"length({value}#>>'{{}}') BETWEEN 1 AND {maximum}",
        f"({value}#>>'{{}}') ~ '{pattern}'",
    )


def _integer(value, low, high):
    value = f"({value})"
    return _all(
        f"jsonb_typeof({value})='number'",
        f"({value}#>>'{{}}') ~ '^(0|[1-9][0-9]*)$'",
        f"({value}#>>'{{}}')::numeric BETWEEN {low} AND {high}",
    )


def _closed(value, fields):
    value = f"({value})"
    names = "ARRAY[" + ",".join("'" + name + "'" for name in sorted(fields)) + "]::text[]"
    return _all(
        f"jsonb_typeof({value})='object'",
        f"{value} ?& {names}",
        f"{value} - {names} = '{{}}'::jsonb",
    )


def _constant(value, expected):
    value = f"({value})"
    return f"{value} = '{expected}'::jsonb"


def _object(value, *, namespace=False, pod=False):
    value = f"({value})"
    fields = {"name", "uid"} | (
        {"container_name", "service_account_name", "image"} if pod else set()
    )
    clauses = [
        _closed(value, fields),
        _text(
            f"{value}->'name'",
            "^" + (_LABEL if namespace else rf"{_LABEL}(?:\.{_LABEL})*") + "$",
            63 if namespace else 253,
        ),
        _text(f"{value}->'uid'", IDENTITY_PATTERN, 128),
    ]
    if pod:
        clauses += [
            _text(f"{value}->'container_name'", "^" + _LABEL + "$", 63),
            _text(f"{value}->'service_account_name'", rf"^{_LABEL}(?:\.{_LABEL})*$", 253),
            _text(f"{value}->'image'", _IMAGE, 512),
        ]
    return _all(*clauses)


def _observed(value, *, namespace=False):
    value = f"({value})"
    return _all(
        _closed(value, {"name", "uid", "resource_version"}),
        _object(f"({value}-'resource_version')", namespace=namespace),
        _text(f"{value}->'resource_version'", r"^[!-~]+$", 128),
    )


_ENROLLMENT_IDENTITIES = (
    "command_id",
    "registration_id",
    "deployment_id",
    "environment_id",
    "tenant_id",
    "application_project_id",
    "cluster_binding",
    "temporal_namespace",
    "worker_deployment_name",
    "worker_build_id",
    "recovery_generation",
)
_ENROLLMENT_FIELDS = set(_ENROLLMENT_IDENTITIES) | {
    "schema_version",
    "expected_revision",
    "service_role",
    "audience",
    "operation",
    "expires_at",
    "release_manifest_digest",
    "configuration_digest",
    "namespace",
    "deployment",
    "replica_set",
    "pod",
}
_E = "enrollment_record"
_V = "evidence_record"
_enrollment = [
    _closed(_E, _ENROLLMENT_FIELDS),
    *[_text(f"{_E}->'{name}'", IDENTITY_PATTERN, 128) for name in _ENROLLMENT_IDENTITIES],
    *[
        _text(f"{_E}->'{name}'", DIGEST_PATTERN, 64)
        for name in ("release_manifest_digest", "configuration_digest")
    ],
    _constant(f"{_E}->'schema_version'", "1"),
    _constant(f"{_E}->'expected_revision'", "0"),
    _constant(f"{_E}->'service_role'", '"asa-case-worker"'),
    _constant(f"{_E}->'audience'", '"asa-case-application"'),
    _constant(f"{_E}->'operation'", '"commit_initial_create"'),
    _text(f"{_E}->'expires_at'", UTC_PATTERN, 20),
    *[
        _object(f"{_E}->'{name}'", namespace=name == "namespace", pod=name == "pod")
        for name in ("namespace", "deployment", "replica_set", "pod")
    ],
    f"{_E}->>'registration_id'=registration_id",
    f"{_E}->>'tenant_id'=tenant_id",
    f"{_E}->>'application_project_id'=application_project_id",
]


def _observation(value, *, worker):
    value = f"({value})"
    fields = records.WORKER_FIELDS if worker else records.INSTALLER_FIELDS
    objects = (
        ("namespace", "deployment", "replica_set", "pod")
        if worker
        else ("coordination_namespace", "workload_namespace", "lease", "job", "pod")
    )
    times = ("started_at", "completed_at", "expires_at") + (
        () if worker else ("initial_renew_time", "latest_renew_time")
    )
    numbers = (
        {
            "deployment_generation": (1, 9007199254740991),
            "replica_set_generation": (1, 9007199254740991),
        }
        if worker
        else {"lease_duration_seconds": (1, 86400), "lease_transitions": (0, 2147483647)}
    )
    special = (
        set(objects)
        | set(times)
        | set(numbers)
        | {
            "release_manifest_digest",
            "configuration_digest",
            "holder_identity",
            "container_name",
            "service_account_name",
            "declared_image",
            "observed_image_id",
        }
    )
    clauses = [_closed(value, fields)]
    clauses += [
        _text(f"{value}->'{name}'", IDENTITY_PATTERN, 128) for name in sorted(fields - special)
    ]
    clauses += [
        _observed(f"{value}->'{name}'", namespace=name.endswith("namespace")) for name in objects
    ]
    clauses += [_text(f"{value}->'{name}'", UTC6_PATTERN, 27) for name in times]
    clauses += [_integer(f"{value}->'{name}'", low, high) for name, (low, high) in numbers.items()]
    clauses += [
        _text(
            f"{value}->'release_manifest_digest'",
            DIGEST_PATTERN if worker else "^sha256:[0-9a-f]{64}$",
            64 if worker else 71,
        ),
        _text(f"{value}->'container_name'", "^" + _LABEL + "$", 63),
        _text(f"{value}->'service_account_name'", rf"^{_LABEL}(?:\.{_LABEL})*$", 253),
        _text(f"{value}->'declared_image'", _IMAGE, 512),
        _text(f"{value}->'observed_image_id'", r"^[!-~]+$", 1024),
        f"({value}->>'started_at')::timestamptz <= ({value}->>'completed_at')::timestamptz",
        f"({value}->>'completed_at')::timestamptz < ({value}->>'expires_at')::timestamptz",
        f"({value}->>'completed_at')::timestamptz-({value}->>'started_at')::timestamptz <= interval '60 seconds'",
        f"{value}->>'registration_instance_id'={value}->'pod'->>'uid'",
    ]
    for name in ("deployment_id", "environment_id", "cluster_binding"):
        clauses.append(f"{value}->>'{name}'={_E}->>'{name}'")
    if worker:
        clauses += [_text(f"{value}->'configuration_digest'", DIGEST_PATTERN, 64)]
        for name in (
            "registration_id",
            "tenant_id",
            "application_project_id",
            "temporal_namespace",
            "worker_deployment_name",
            "worker_build_id",
            "recovery_generation",
            "release_manifest_digest",
            "configuration_digest",
        ):
            clauses.append(f"{value}->>'{name}'={_E}->>'{name}'")
        for name in objects:
            clauses.append(
                f"(({value}->'{name}')-'resource_version')=(({_E}->'{name}')"
                + ("-'container_name'-'service_account_name'-'image')" if name == "pod" else ")")
            )
        clauses += [
            f"{value}->>'container_name'={_E}->'pod'->>'container_name'",
            f"{value}->>'service_account_name'={_E}->'pod'->>'service_account_name'",
            f"{value}->>'declared_image'={_E}->'pod'->>'image'",
            f"({value}->>'expires_at')::timestamptz=({_E}->>'expires_at')::timestamptz",
        ]
    else:
        clauses += [
            _text(f"{value}->'holder_identity'", r"^[!-~]+$", 128),
            f"{value}->>'release_manifest_digest'='sha256:'||({_E}->>'release_manifest_digest')",
            f"(({value}->'workload_namespace')-'resource_version')={_E}->'namespace'",
            f"({value}->'coordination_namespace'->>'name'<>{value}->'workload_namespace'->>'name' OR "
            f"{value}->'coordination_namespace'->>'uid'={value}->'workload_namespace'->>'uid')",
            f"({value}->>'initial_renew_time')::timestamptz<({value}->>'latest_renew_time')::timestamptz",
        ]
    return _all(*clauses)


_response = f"{_V}->'install_response'"
_response_checks = [
    _closed(_response, records.INSTALL_RESPONSE_FIELDS),
    _constant(f"{_response}->'schema_version'", "1"),
    _constant(f"{_response}->'operation'", '"install"'),
    *[
        _text(f"{_response}->'{name}'", DIGEST_PATTERN, 64)
        for name in (
            "enrollment_digest",
            "request_digest",
            "csr_sha256",
            "spki_sha256",
            "certificate_sha256",
            "certificate_chain_digest",
        )
    ],
    *[
        _text(f"{_response}->'{name}'", IDENTITY_PATTERN, 128)
        for name in ("registration_id", "pod_uid")
    ],
    _text(f"{_response}->'expires_at'", UTC_PATTERN, 20),
    f"{_response}->>'registration_id'=registration_id",
    f"{_response}->>'pod_uid'={_E}->'pod'->>'uid'",
    f"{_response}->>'expires_at'={_E}->>'expires_at'",
    f"{_response}->>'enrollment_digest'=enrollment_sha256",
    *[
        f"{_response}->>'{name}'={_V}->>'{name}'"
        for name in ("csr_sha256", "spki_sha256", "certificate_sha256", "certificate_chain_digest")
    ],
]
_evidence = [
    _closed(_V, records.EVIDENCE_FIELDS),
    _constant(f"{_V}->'schema_version'", "1"),
    *[
        _text(f"{_V}->'{name}'", DIGEST_PATTERN, 64)
        for name in sorted(
            records.EVIDENCE_FIELDS
            - {
                "schema_version",
                "recovery_generation",
                "install_response",
                "worker_before",
                "worker_after",
                "installer_observation",
            }
        )
    ],
    _text(f"{_V}->'recovery_generation'", IDENTITY_PATTERN, 128),
    f"{_V}->>'recovery_generation'={_E}->>'recovery_generation'",
    f"{_V}->>'enrollment_sha256'=enrollment_sha256",
    _observation(f"{_V}->'worker_before'", worker=True),
    _observation(f"{_V}->'worker_after'", worker=True),
    _observation(f"{_V}->'installer_observation'", worker=False),
    *_response_checks,
    f"({_V}->'worker_before'->>'completed_at')::timestamptz<=({_V}->'worker_after'->>'started_at')::timestamptz",
    *[
        f"{_V}->'worker_before'->'{name}'={_V}->'worker_after'->'{name}'"
        for name in ("deployment_generation", "replica_set_generation", "observed_image_id")
    ],
]
TABLE_COLUMNS = (
    ("registration_id", "text NOT NULL"),
    ("tenant_id", "text NOT NULL"),
    ("application_project_id", "text NOT NULL"),
    ("enrollment_record", "jsonb NOT NULL"),
    ("enrollment_bytes", "bytea NOT NULL"),
    ("enrollment_sha256", "text NOT NULL"),
    ("evidence_record", "jsonb NOT NULL"),
    ("evidence_bytes", "bytea NOT NULL"),
    ("evidence_sha256", "text NOT NULL"),
)
TABLE_CONSTRAINTS = (
    ("case_worker_bindings_pkey", "PRIMARY KEY (registration_id)"),
    (
        "case_worker_binding_registration",
        "FOREIGN KEY (registration_id) REFERENCES aep.lifecycle_registrations(registration_id) DEFERRABLE INITIALLY DEFERRED",
    ),
    (
        "case_worker_binding_project",
        "FOREIGN KEY (tenant_id,application_project_id) REFERENCES aep.access_projects(tenant_id,application_project_id)",
    ),
    ("case_worker_binding_enrollment", "CHECK (" + _all(*_enrollment) + " IS TRUE)"),
    ("case_worker_binding_evidence", "CHECK (" + _all(*_evidence) + " IS TRUE)"),
    (
        "case_worker_binding_bytes",
        "CHECK ((octet_length(enrollment_bytes) BETWEEN 1 AND 8192 AND octet_length(evidence_bytes) BETWEEN 1 AND 32768 AND enrollment_sha256=encode(sha256(enrollment_bytes),'hex') AND evidence_sha256=encode(sha256(evidence_bytes),'hex') AND convert_from(enrollment_bytes,'UTF8')::jsonb=enrollment_record AND convert_from(evidence_bytes,'UTF8')::jsonb=evidence_record) IS TRUE)",
    ),
)
CREATE_TABLE = (
    "CREATE TABLE aep.case_worker_bindings ("
    + ",".join(name + " " + kind for name, kind in TABLE_COLUMNS)
    + ","
    + ",".join("CONSTRAINT " + name + " " + definition for name, definition in TABLE_CONSTRAINTS)
    + ")"
)
REGISTRY_ROLE_CONSTRAINT = (
    "lifecycle_registrations_service_role_check",
    "CHECK (service_role IN ('lifecycle-jobs','model-gateway','model-probe-relay','asa-case-worker'))",
)
IMMUTABILITY_BODY = (
    "BEGIN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Immutable worker binding'; END;"
)
CONSISTENCY_BODY = """
DECLARE
  registration aep.lifecycle_registrations%ROWTYPE;
  binding aep.case_worker_bindings%ROWTYPE;
BEGIN
  IF TG_TABLE_SCHEMA <> 'aep' OR TG_TABLE_NAME NOT IN ('lifecycle_registrations','case_worker_bindings') OR TG_OP NOT IN ('INSERT','UPDATE') THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid worker binding trigger';
  END IF;
  SELECT * INTO registration FROM aep.lifecycle_registrations WHERE registration_id=NEW.registration_id FOR KEY SHARE;
  IF NOT FOUND THEN
    RAISE EXCEPTION USING ERRCODE='23503', MESSAGE='Missing worker registration';
  END IF;
  SELECT * INTO binding FROM aep.case_worker_bindings WHERE registration_id=NEW.registration_id FOR KEY SHARE;
  IF registration.service_role='asa-case-worker' THEN
    IF binding.registration_id IS NULL OR
       (binding.enrollment_record->>'deployment_id',binding.enrollment_record->>'environment_id',binding.enrollment_record->'pod'->>'uid') IS DISTINCT FROM
       (registration.deployment_id,registration.environment_id,registration.instance_id) OR
       (binding.enrollment_record->>'expires_at')::timestamptz IS DISTINCT FROM registration.expires_at OR
       binding.evidence_record->>'certificate_sha256' IS DISTINCT FROM registration.certificate_sha256 THEN
      RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Worker registration binding mismatch';
    END IF;
  ELSIF binding.registration_id IS NOT NULL THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Unexpected worker binding';
  END IF;
  RETURN NULL;
END;
""".strip()
FUNCTION_BODIES = (
    ("guard_case_worker_binding", IMMUTABILITY_BODY),
    ("require_case_worker_binding", CONSISTENCY_BODY),
)
FUNCTIONS = tuple(
    "CREATE FUNCTION aep."
    + name
    + "() RETURNS trigger LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SECURITY INVOKER SET search_path=pg_catalog AS $$"
    + body
    + "$$"
    for name, body in FUNCTION_BODIES
)
TRIGGERS = (
    "CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON aep.case_worker_bindings FOR EACH ROW EXECUTE FUNCTION aep.guard_case_worker_binding()",
    "CREATE TRIGGER immutable_truncate BEFORE TRUNCATE ON aep.case_worker_bindings FOR EACH STATEMENT EXECUTE FUNCTION aep.guard_case_worker_binding()",
    "CREATE CONSTRAINT TRIGGER case_worker_binding_consistent AFTER INSERT OR UPDATE ON aep.case_worker_bindings DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION aep.require_case_worker_binding()",
    "CREATE CONSTRAINT TRIGGER lifecycle_worker_binding_consistent AFTER INSERT OR UPDATE ON aep.lifecycle_registrations DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION aep.require_case_worker_binding()",
)
# The primary key owns this unique index; there is no second fingerprint namespace.
INDEXES = (("case_worker_bindings_pkey", ("registration_id",), True),)
PUBLIC_REVOKES = ("REVOKE ALL ON aep.case_worker_bindings FROM PUBLIC",) + tuple(
    "REVOKE ALL ON FUNCTION aep." + name + "() FROM PUBLIC" for name, _ in FUNCTION_BODIES
)
# The numbered owner formats only a checked sql.Identifier, never raw role text.
RUNTIME_GRANT = sql.SQL("GRANT SELECT ON aep.case_worker_bindings TO {}")
OWNERSHIP = (sql.SQL("ALTER TABLE aep.case_worker_bindings OWNER TO {}"),) + tuple(
    sql.SQL("ALTER FUNCTION aep." + name + "() OWNER TO {}") for name, _ in FUNCTION_BODIES
)
