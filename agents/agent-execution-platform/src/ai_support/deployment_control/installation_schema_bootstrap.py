"""Concrete SQL bootstrap after complete captured-package verification."""

from ._installation_capture import CAPTURE_BOOTSTRAP

BOOTSTRAP = (
    'REQUEST_FIELDS = {"manifest", "libraries", "end", "mode", "payload"}\n'
    + CAPTURE_BOOTSTRAP
    + r"""
import psycopg
from psycopg import pq
from ai_support.contracts import canonical_json
from ai_support.deployment_control.installation_database_child import _descriptor
from ai_support.deployment_control.installation_schema_child import execute

result = {"state": "unresolved", "implementation": pq.__impl__, "libpq_version": pq.version(),
          "package_files_sha256": digest(canonical_json(manifest["files"]))}
try:
    if len(sys.argv) != 3 or sys.argv[1] == sys.argv[2]:
        fail()
    password = _descriptor(sys.argv[2], 4096)
    ca_path = pathlib.Path.cwd() / "ca.pem"
    ca = _descriptor(str(os.open(ca_path, os.O_RDONLY | os.O_NOFOLLOW)), 65536)
    if digest(ca) != request["payload"]["target"]["ca_sha256"]:
        fail()
    schema = request["payload"]["schema"]
    if (schema["origin"]["migration_manifest_sha256"] != digest(canonical_json(manifest))
        or schema["origin"]["package_files_sha256"] != result["package_files_sha256"]
        or schema["origin"]["runtime_lock_sha256"] != manifest["runtime_lock_sha256"]
        or schema["origin"]["wheel_sha256"] != manifest["wheel"]["sha256"]
        or schema["origin"]["wheel_artifact_id"] != manifest["wheel"]["artifact_id"]
        or schema["units"] != [{k: u[k] for k in ("version", "checksum")} for u in manifest["units"]]):
        fail()
    result["state"] = execute(request["mode"], request["payload"], password, ca_path, request["end"])
    for name, module in tuple(sys.modules.items()):
        if name == "ai_support" or name.startswith("ai_support."):
            origin = pathlib.Path(module.__file__)
            if not origin.is_relative_to(root) or origin.relative_to(root).as_posix() not in expected:
                fail()
except (OSError, ValueError, TypeError, KeyError, RecursionError, psycopg.Error):
    result["state"] = "unresolved"
sys.stdout.buffer.write(canonical_json(result))
"""
)
