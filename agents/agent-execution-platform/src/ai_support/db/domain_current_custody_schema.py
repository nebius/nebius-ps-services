"""Fixed source-only M71+gate / M3 custody catalogs; no installed successor claim.

Expected catalogs come from a separate declared reference, frozen before any
qualification target exists. Neither verifier learns or accepts a caller hash.
Historical catalog and signed-origin verification remain with their owners.
"""

import hashlib

from psycopg import sql
from psycopg.pq import TransactionStatus

from ai_support.contracts import canonical_json
from ai_support.db.current_source_registration_schema import _catalog
from ai_support.domain_budgets.enrollment_forward import _binding
from ai_support.domain_budgets.enrollment_records import DOMAINS, require

PREDECESSOR = {
    "application_db": "4d82005a2cf0ddb8f8275bc82a8f8e6cd1eb0f9db3666b6abfd739c8a2ef3884",
    "knowledge_db": "02e21b036c0860b4866e6da17eb07b555c7adc1132f10a1606b159d14edbb0b0",
    "memory_db": "a6706be86c96904b6157e14f0cff45428fe06a67af84325d9dbc9109343dc25f",
}
CURRENT = {
    "application_db": "9a4a5479512a6384d3ca82a4894013887097af0807084d21431015915d623cf8",
    "knowledge_db": "2b99e1efc949a712dd3ae754af031d28b8810a1737ac87cd5b5965cae9c46a9c",
    "memory_db": "c33e23d03908e851d9c2794a76adda64e97f13a04c973075857a7a98f598cb60",
}


def _identity(connection, binding):
    require(type(binding) is dict and binding.get("database_name") in DOMAINS)
    domain = binding["database_name"]
    ledger = sql.Identifier("aep", domain.removesuffix("_db") + "_migrations")
    actual = _binding(connection, ledger, binding["runtime_role"], domain)
    require(all(binding.get(k) == v for k, v in actual.items()), "domain_current_catalog")
    require(connection.info.transaction_status == TransactionStatus.INTRANS)
    require(
        connection.execute("SHOW search_path").fetchone() == ("pg_catalog",),
        "domain_current_catalog",
    )
    require(
        connection.execute(
            sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
        ).fetchall()
        == [(v,) for v in range(1, 72 if domain == "application_db" else 4)],
        "domain_current_predecessor",
    )
    owner, migration, runtime = (binding[k + "_role"] for k in ("owner", "migration", "runtime"))
    require(
        connection.execute(
            "SELECT pg_get_userbyid(roleid),pg_get_userbyid(member),admin_option,inherit_option,set_option FROM pg_auth_members WHERE roleid=ANY(SELECT oid FROM pg_roles WHERE rolname=ANY(%s)) OR member=ANY(SELECT oid FROM pg_roles WHERE rolname=ANY(%s)) ORDER BY 1,2",
            ([owner, migration, runtime], [owner, migration, runtime]),
        ).fetchall()
        == [(owner, migration, False, False, True)],
        "domain_current_catalog",
    )
    return domain


def verify_predecessor(connection, binding):
    domain = _identity(connection, binding)
    expected = PREDECESSOR[domain]
    require(expected is not None, "domain_current_unfrozen")
    require(
        hashlib.sha256(canonical_json(_catalog(connection, binding))).hexdigest() == expected,
        "domain_current_predecessor",
    )


def verify_catalog(connection, binding):
    domain = _identity(connection, binding)
    expected = CURRENT[domain]
    require(expected is not None, "domain_current_unfrozen")
    require(
        hashlib.sha256(canonical_json(_catalog(connection, binding))).hexdigest() == expected,
        "domain_current_catalog",
    )
