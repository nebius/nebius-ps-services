"""Historical fixture guards and immutable rejection of incomplete prior data."""

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.local_network
ROOT = Path(__file__).resolve().parents[3]
FIXTURES = ROOT / "tests/fixtures/oidc_login"
spec = importlib.util.spec_from_file_location(
    "identity_migration_fixture", FIXTURES / "identity.py"
)
assert spec is not None and spec.loader is not None
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


def test_declared_snapshots_use_the_unchanged_retained_contract():
    historical = json.loads(
        (FIXTURES / "historical_v1_3/src/ai_support/data/schemas/domain.schema.json").read_text()
    )["$defs"]
    current = json.loads((ROOT / "src/ai_support/data/schemas/domain.schema.json").read_text())[
        "$defs"
    ]
    for name in ("FederationConnection", "OIDCProviderProfile", "FederationCredentialMetadata"):
        assert current[name] == historical[name]
    assert hashlib.sha256((FIXTURES / "historical_v1_3/produce.py").read_bytes()).hexdigest() == (
        "c211feb6242fa007603ca7860e4aa815d12cc0f777cbf5f833f39194ebb9a883"
    )


def test_sparse_historical_snapshot_rejects_without_partial_migration():
    with fixture.MalformedHistoricalIdentityDatabaseFixture() as database:
        tenant = database.prerequisite["tenant_id"]

        def snapshot():
            return {
                "ledgers": database.ledger_rows(),
                "providers": database.observe(
                    "SELECT tenant_id,identity_provider_id,state,revision,connection,profile,"
                    "sha256(convert_to(credential_ciphertext,'UTF8')) "
                    "FROM aep.identity_providers WHERE tenant_id=%s",
                    (tenant,),
                ),
                "principals": database.observe(
                    "SELECT row_to_json(p) FROM aep.principals p WHERE tenant_id=%s", (tenant,)
                ),
                "columns": database.observe(
                    "SELECT table_name,column_name,data_type,is_nullable FROM information_schema.columns "
                    "WHERE table_schema='aep' ORDER BY table_name,column_name"
                ),
                "security": database.observe(
                    "SELECT relname,pg_get_userbyid(relowner),relrowsecurity,relforcerowsecurity "
                    "FROM pg_class WHERE relnamespace='aep'::regnamespace ORDER BY relname"
                ),
            }

        before = snapshot()
        assert [row[0] for row in before["ledgers"]["application"]] == [1, 2, 3]
        assert before["providers"][0][4] == {
            "tenant_id": tenant,
            "identity_provider_id": database.prerequisite["provider_id"],
            "state": "disabled",
            "revision": 7,
        }
        assert before["providers"][0][5] == {}
        with pytest.raises(ValueError, match="Contract rejected"):
            database.migrate_current()
        assert snapshot() == before
        assert database.observe(
            "SELECT to_regclass('aep.federation_revisions'),to_regclass('aep.federation_audit'),"
            "to_regclass('aep.federation_outbox')"
        ) == [(None, None, None)]
