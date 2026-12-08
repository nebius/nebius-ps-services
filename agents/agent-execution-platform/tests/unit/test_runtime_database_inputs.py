"""Protected input separation; models do not prove runtime admission or SQL/TLS."""

import copy
import pickle

import pytest
from tests.fixtures.lifecycle_identity import protected
from tests.unit.test_installation_database import database as database
from tests.unit.test_installation_issuer import issuance as issuance
from tests.unit.test_installation_journal import journal as journal
from tests.unit.test_installation_originals import original as original
from tests.unit.test_installation_originals import preflight as preflight
from tests.unit.test_installation_witness import witness_owner as witness_owner
from tests.unit.test_installation_witness import world as world
from tests.unit.test_local_journal import inputs as inputs

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import installation_database_authority as installer
from ai_support.deployment_control import runtime_database_inputs as runtime
from ai_support.local_operators.journal import digest


@pytest.fixture
def custody(database):
    w = database
    binding = strict_json(w.originals.profile)["spec"]["domain_databases"]["application"]
    w.runtime_custody = {
        "format": "aep.runtime-database-custody.v1",
        "database_authority_sha256": digest(canonical_json(w.database_authority)),
        "profile_sha256": digest(w.originals.profile),
        "runtime_secret_ref": binding["runtime_secret_ref"],
    }
    protected(w.root / "runtime-database-custody.json", canonical_json(w.runtime_custody))
    protected(w.root / "runtime-database-password", b"unit-only-runtime-material")
    return w


def load(w, loader=runtime._load):
    return loader(
        w.root,
        w.kwargs["runtime"],
        w.kwargs["witness"],
        w.kwargs["original_inputs"],
        w.kwargs["selection"],
        w.kwargs["review_inputs"],
        w.kwargs["verifier"],
    )[0]


def recheck(w, result):
    result.recheck(w.kwargs["runtime"], w.kwargs["witness"])


def test_runtime_capture_and_recheck_never_read_installer_credential(custody, monkeypatch):
    w = custody
    (w.root / "database-password").unlink()
    read = installer.protected
    paths = []

    def deny_migration(path, *args):
        assert path.name != "database-password"
        paths.append(path.name)
        return read(path, *args)

    monkeypatch.setattr(installer, "protected", deny_migration)
    monkeypatch.setattr(runtime, "protected", deny_migration)
    result = load(w)
    assert type(result.database) is installer._DatabaseRecords
    assert not hasattr(result.database, "password")
    assert result.password == b"unit-only-runtime-material"
    assert result.database.value == w.database_authority
    recheck(w, result)
    assert paths.count("runtime-database-password") == 3
    assert not w.calls and not w.store.writes and not w.sql.calls and w.posts == 0


@pytest.mark.parametrize("filename", ["runtime-database-custody.json", "runtime-database-password"])
def test_runtime_missing_input_never_falls_back_to_installer(custody, filename):
    w = custody
    (w.root / filename).unlink()
    with pytest.raises((OSError, ValueError)):
        load(w)
    assert not w.calls and not w.store.writes and not w.sql.calls


@pytest.mark.parametrize(
    "field",
    ["format", "database_authority_sha256", "profile_sha256", "runtime_secret_ref", "extra"],
)
def test_runtime_handoff_is_closed_and_bound_to_original_records(custody, field):
    w = custody
    value = copy.deepcopy(w.runtime_custody)
    value[field] = "different"
    protected(w.root / "runtime-database-custody.json", canonical_json(value))
    with pytest.raises(ValueError):
        load(w)


def test_runtime_handoff_must_be_canonical(custody):
    w = custody
    protected(w.root / "runtime-database-custody.json", canonical_json(w.runtime_custody) + b"\n")
    with pytest.raises(ValueError):
        load(w)


@pytest.mark.parametrize("value", [b"", b"nul\0value", b"\xff", b"a" * 4097])
def test_runtime_credential_bounds_and_encoding(custody, value):
    w = custody
    protected(w.root / "runtime-database-password", value)
    with pytest.raises((OSError, ValueError)):
        load(w)


@pytest.mark.parametrize("filename", ["runtime-database-custody.json", "runtime-database-password"])
@pytest.mark.parametrize("unsafe", ["public", "symlink"])
def test_runtime_material_requires_protected_regular_files(custody, filename, unsafe):
    w = custody
    path = w.root / filename
    if unsafe == "public":
        path.chmod(0o644)
    else:
        target = w.root / "relocated-input"
        path.rename(target)
        path.symlink_to(target)
    with pytest.raises((OSError, ValueError)):
        load(w)


@pytest.mark.parametrize(
    "filename",
    [
        "runtime-database-password",
        "runtime-database-custody.json",
        "database-authority.json",
        "database-ca.pem",
        "journal-authority.json",
    ],
)
def test_captured_inputs_reject_post_capture_drift(custody, filename):
    w = custody
    result = load(w)
    protected(w.root / filename, b"changed")
    with pytest.raises((OSError, ValueError)):
        recheck(w, result)


def test_runtime_material_is_redacted_and_not_pickleable(custody):
    result = load(custody)
    assert "unit-only-runtime-material" not in repr(result)
    assert "unit-only-password" not in repr(result.database)
    with pytest.raises(TypeError, match="cannot be serialized"):
        pickle.dumps(result)


def test_installer_still_requires_and_rechecks_its_own_credential(custody):
    w = custody
    result = load(w, installer._load)
    assert result.password == b"unit-only-password"
    protected(w.root / "database-password", b"changed")
    with pytest.raises(ValueError):
        installer._recheck(result, w.kwargs["runtime"], w.kwargs["witness"])
    (w.root / "database-password").unlink()
    with pytest.raises((OSError, ValueError)):
        load(w, installer._load)
    assert load(w).password == b"unit-only-runtime-material"
