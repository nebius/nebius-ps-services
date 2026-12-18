"""Local-source inventory remains exact without inventing a locked version."""

import importlib.metadata
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def inventory(tmp_path, monkeypatch):
    source = Path(__file__).resolve().parents[3] / "tools/prompt-cache-validation/check.py"
    spec = importlib.util.spec_from_file_location("cache_inventory_test", source)
    driver = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(driver)
    (tmp_path / "deployment").mkdir()
    (tmp_path / "deployment/pyproject.toml").write_text(
        '[project]\nname = "aep-deployment"\ndynamic = ["version"]\n'
    )
    lock = tmp_path / "uv.lock"
    lock.write_text(
        '[[package]]\nname = "agent-execution-platform"\nsource = { editable = "." }\n'
        '[[package]]\nname = "aep-deployment"\nsource = { directory = "deployment" }\n'
        + "".join(
            f'[[package]]\nname = "{name}"\nversion = "1.0"\n'
            for name in ("pytest", "ruff", "mypy")
        )
    )
    direct_url = {"url": (tmp_path / "deployment").as_uri(), "dir_info": {"editable": False}}
    local = SimpleNamespace(
        metadata={"Name": "AEP.Deployment"},
        version="0+snapshot",
        direct_url=json.dumps(direct_url),
    )
    local.read_text = lambda _name: local.direct_url
    distributions = [
        SimpleNamespace(metadata={"Name": name}, version="1.0")
        for name in ("agent-execution-platform", "pytest", "ruff", "mypy")
    ] + [local]
    monkeypatch.setattr(importlib.metadata, "distributions", lambda: iter(distributions))
    monkeypatch.setattr(driver, "PROJECT", tmp_path)
    monkeypatch.setattr(driver, "sys", SimpleNamespace(version_info=(3, 12, 0)))
    return SimpleNamespace(
        driver=driver,
        root=tmp_path,
        lock=lock,
        local=local,
        direct_url=direct_url,
        distributions=distributions,
    )


@pytest.mark.parametrize("explicit_noneditable", [True, False])
def test_inventory_accepts_exact_noneditable_snapshot_source(
    inventory, capsys, explicit_noneditable
):
    if not explicit_noneditable:
        inventory.direct_url["dir_info"] = {}
        inventory.local.direct_url = json.dumps(inventory.direct_url)
    assert inventory.driver.child_report("python") == 0
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "passed" and report["passed"] == 5


@pytest.mark.parametrize(
    "case",
    [
        "wrong-directory",
        "editable-source",
        "unknown-versionless",
        "duplicate-name",
        "versioned-local",
        "wrong-root",
    ],
)
def test_inventory_rejects_unreviewed_local_lock_records(inventory, case):
    text = inventory.lock.read_text()
    if case == "wrong-directory":
        text = text.replace('directory = "deployment"', 'directory = "elsewhere"')
    elif case == "editable-source":
        text = text.replace('directory = "deployment"', 'editable = "deployment"')
    elif case == "unknown-versionless":
        text += '[[package]]\nname = "unreviewed"\nsource = { directory = "other" }\n'
    elif case == "duplicate-name":
        text += '[[package]]\nname = "AEP_Deployment"\nsource = { directory = "deployment" }\n'
    elif case == "versioned-local":
        text = text.replace('name = "aep-deployment"', 'name = "aep-deployment"\nversion = "1.0"')
    else:
        text = text.replace('editable = "."', 'editable = "elsewhere"')
    inventory.lock.write_text(text)
    with pytest.raises(inventory.driver.InventoryFailure) as rejected:
        inventory.driver.child_report("python")
    assert rejected.value.category == "inventory-lock-invalid"


@pytest.mark.parametrize("case", ["name", "static-version", "missing-dynamic"])
def test_inventory_rejects_local_source_project_drift(inventory, case):
    text = '[project]\nname = "aep-deployment"\ndynamic = ["version"]\n'
    if case == "name":
        text = text.replace('"aep-deployment"', '"unreviewed"')
    elif case == "static-version":
        text += 'version = "1.0"\n'
    else:
        text = text.replace('dynamic = ["version"]', "dynamic = []")
    (inventory.root / "deployment/pyproject.toml").write_text(text)
    with pytest.raises(inventory.driver.InventoryFailure) as rejected:
        inventory.driver.child_report("python")
    assert rejected.value.category == "inventory-lock-invalid"


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "malformed",
        "wrong-origin",
        "editable",
        "false-string",
        "zero",
        "archive",
        "subdirectory",
    ],
)
def test_inventory_rejects_unbound_installed_source_without_disclosing_metadata(inventory, case):
    marker = "https://private-synthetic.invalid/do-not-report"
    value = inventory.direct_url
    if case == "wrong-origin":
        value["url"] = marker
    elif case in {"editable", "false-string", "zero"}:
        value["dir_info"]["editable"] = {"editable": True, "false-string": "false", "zero": 0}[case]
    elif case == "archive":
        value["archive_info"] = value.pop("dir_info")
    elif case == "subdirectory":
        value["subdirectory"] = "other"
    inventory.local.direct_url = (
        None if case == "missing" else marker if case == "malformed" else json.dumps(value)
    )
    with pytest.raises(inventory.driver.InventoryFailure) as rejected:
        inventory.driver.child_report("python")
    report = inventory.driver.inventory_failure(rejected.value)
    assert report["category"] == "inventory-metadata-invalid"
    assert marker not in json.dumps(report)


@pytest.mark.parametrize(
    "case", ["missing-local", "duplicate-local", "missing-mandatory", "unlocked", "version"]
)
def test_inventory_preserves_presence_uniqueness_and_version_checks(inventory, case):
    if case == "missing-local":
        inventory.distributions.remove(inventory.local)
    elif case == "duplicate-local":
        inventory.distributions.append(inventory.local)
    elif case == "missing-mandatory":
        inventory.distributions.pop(2)
    elif case == "unlocked":
        inventory.distributions.append(
            SimpleNamespace(metadata={"Name": "unreviewed"}, version="1.0")
        )
    else:
        inventory.distributions[1].version = "2.0"
    with pytest.raises(inventory.driver.InventoryFailure):
        inventory.driver.child_report("python")
