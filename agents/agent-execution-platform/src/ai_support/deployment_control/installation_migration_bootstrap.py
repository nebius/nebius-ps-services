"""Fixed isolated non-SQL description after complete captured-file verification."""

from ._installation_capture import CAPTURE_BOOTSTRAP

BOOTSTRAP = (
    'REQUEST_FIELDS = {"manifest", "libraries", "end"}\n'
    + CAPTURE_BOOTSTRAP
    + r"""
from ai_support.db.migration_inventory import domain_inventory
from ai_support.deployment_control.installation_domain_profiles import domain_profile
profile = domain_profile(manifest["domain"])
if (manifest["format"] != profile.manifest_format or manifest["runner"] != profile.runner
    or manifest["target_version"] != profile.target_version
    or manifest["postconditions_version"] != profile.postconditions_version):
    fail()
from ai_support.contracts import canonical_json
units = [{"version": unit.version, "entrypoint": unit.entrypoint,
          "source_paths": list(unit.source_paths)} for unit in domain_inventory(profile.domain)]
expected_units = [{key: row[key] for key in ("version", "entrypoint", "source_paths")}
                  for row in manifest["units"]]
if units != expected_units or any(name == "psycopg" or name.startswith("psycopg.")
                                 for name in sys.modules):
    fail()
origins = []
for name, module in sorted(tuple(sys.modules.items())):
    if name != "ai_support" and not name.startswith("ai_support."):
        continue
    origin = pathlib.Path(module.__file__)
    if not origin.is_relative_to(root) or origin.relative_to(root).as_posix() not in expected:
        fail()
    origins.append([name, origin.relative_to(root).as_posix()])
if time.monotonic() >= request["end"]:
    fail()
result = {"state": "described", "inventory_sha256": digest(canonical_json(units)),
          "package_files_sha256": digest(canonical_json([actual[p] for p in sorted(actual)])),
          "runtime_lock_sha256": actual["ai_support/data/agent-runtime.uv.lock"]["sha256"],
          "origins": origins}
sys.stdout.buffer.write(canonical_json(result))
"""
)
