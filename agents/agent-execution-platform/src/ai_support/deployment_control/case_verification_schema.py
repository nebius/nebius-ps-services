"""Unnumbered Case storage component. No migration catalog or runtime grants."""

from .configuration_publication_migration import SCOPE

ORIGINAL_LIMIT = 512 * 1024
OBSERVATION_LIMIT = 8 * 1024**2
REPORT_LIMIT = 256 * 1024
ORIGINALS = "configuration_case_verification_originals"
OBSERVATIONS = "configuration_case_verification_observations"


def _record(limit):
    return (
        f"record bytea NOT NULL CHECK(octet_length(record) BETWEEN 1 AND {limit}), "
        "record_sha256 text NOT NULL CHECK(record_sha256=encode(sha256(record),'hex')), "
    )


# A grant has only one durable claim. The extra unique key prevents two
# observation rows with different attempt IDs even before reconstruction.
TABLES = {
    ORIGINALS: SCOPE
    + _record(ORIGINAL_LIMIT)
    + """
        operation_id text NOT NULL,
        PRIMARY KEY(deployment_id,environment_id,operation_id),
        FOREIGN KEY(deployment_id,environment_id,operation_id)
          REFERENCES aep.configuration_verification_plans(deployment_id,environment_id,operation_id)
    """,
    OBSERVATIONS: SCOPE
    + _record(OBSERVATION_LIMIT)
    + f"""
        verification_id text NOT NULL, attempt_id text NOT NULL UNIQUE,
        operation_id text NOT NULL,
        report bytea NOT NULL CHECK(octet_length(report) BETWEEN 1 AND {REPORT_LIMIT}),
        report_sha256 text NOT NULL CHECK(report_sha256=encode(sha256(report),'hex')),
        PRIMARY KEY(deployment_id,environment_id,verification_id,attempt_id),
        UNIQUE(deployment_id,environment_id,verification_id),
        FOREIGN KEY(deployment_id,environment_id,operation_id)
          REFERENCES aep.configuration_case_verification_originals(deployment_id,environment_id,operation_id),
        FOREIGN KEY(deployment_id,environment_id,verification_id)
          REFERENCES aep.configuration_verification_grants(deployment_id,environment_id,verification_id)
    """,
}
