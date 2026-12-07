"""Fixed isolated bootstrap: verify captured bytes before first-party imports."""

# Executed with -I -B -S: trusted dependency directories are explicit, without
# site startup, .pth files, user packages, PYTHONPATH or ambient first-party code.
BOOTSTRAP = r"""
import hashlib, json, os, pathlib, stat, sys, time

def fail():
    raise ValueError("migration_description_refused")

def pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            fail()
        result[key] = value
    return result

def digest(raw):
    return hashlib.sha256(raw).hexdigest()

if not sys.flags.isolated or not sys.flags.dont_write_bytecode or not sys.flags.no_site:
    fail()
with os.fdopen(int(sys.argv[1]), "rb") as stream:
    request = json.loads(stream.read(2 * 1024**2 + 65537), object_pairs_hook=pairs)
if set(request) != {"manifest", "libraries", "end"} or time.monotonic() >= request["end"]:
    fail()
if any(name == "ai_support" or name.startswith("ai_support.") for name in sys.modules):
    fail()
manifest = request["manifest"]
root = pathlib.Path.cwd() / "package"
expected = {row["path"]: row for row in manifest["files"]}
actual = {}
for directory, directories, names in os.walk(root, followlinks=False):
    for name in directories:
        if not stat.S_ISDIR((pathlib.Path(directory) / name).lstat().st_mode):
            fail()
    for name in names:
        path = pathlib.Path(directory) / name
        relative = path.relative_to(root).as_posix()
        info = path.lstat()
        if relative not in expected or not stat.S_ISREG(info.st_mode) or info.st_mode & 0o222:
            fail()
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            raw = stream.read(8 * 1024**2 + 1)
        record = {"path": relative, "bytes": len(raw), "sha256": digest(raw)}
        if record != expected[relative]:
            fail()
        actual[relative] = record
if set(actual) != set(expected) or time.monotonic() >= request["end"]:
    fail()
libraries = request["libraries"]
if type(libraries) is not list or not 1 <= len(libraries) <= 2:
    fail()
for location in libraries:
    path = pathlib.Path(location)
    if not path.is_absolute() or not path.is_dir() or path.resolve() != path:
        fail()
sys.path[:] = [str(root), *sys.path, *libraries]
from ai_support.db.migration_inventory import application_inventory
from ai_support.contracts import canonical_json
units = [{"version": unit.version, "entrypoint": unit.entrypoint,
          "source_paths": list(unit.source_paths)} for unit in application_inventory()]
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
