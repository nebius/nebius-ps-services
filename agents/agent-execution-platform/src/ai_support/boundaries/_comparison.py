"""Exact local environment and reviewed distribution comparisons."""

import hashlib
import re
import stat

from ._common import entries, file_map, opened, read_file, require, strings

ENVIRONMENT_FIELDS = {
    "environment",
    "project",
    "cluster",
    "secret_namespace",
    "credential_references",
    "state_destination",
    "object_destination",
    "backup_destination",
}


def inspect_environment(binding):
    def valid(condition):
        require(condition, "ENVIRONMENT", "environment")

    valid(
        isinstance(binding, dict)
        and set(binding) == {"selected", "directory", "configured", "desired", "observed"}
    )
    valid(binding["selected"] in ("dev", "prod") and binding["configured"] is True)
    valid(binding["directory"] == "clusters/" + binding["selected"])
    for field in ("desired", "observed"):
        values = binding[field]
        valid(isinstance(values, dict) and set(values) == ENVIRONMENT_FIELDS)
        for name, value in values.items():
            if name == "credential_references":
                valid(
                    strings(value)
                    and all(re.fullmatch(r"secret:[A-Za-z0-9_./-]+", item) for item in value)
                )
            else:
                valid(isinstance(value, str) and bool(value.strip()) and "\x00" not in value)
        valid(values["environment"] == binding["selected"])
    valid(binding["desired"] == binding["observed"])


def inspect_mirror(request, budget):
    expected = file_map(request["files"])
    actual = {}

    def walk(descriptor, prefix="", depth=0):
        for name in entries(descriptor, budget, "mirror"):
            place = budget.member(depth)
            relative = prefix + "/" + name if prefix else name
            with opened(name, parent=descriptor, location=place) as (child, info):
                if stat.S_ISDIR(info.st_mode):
                    require(
                        any(path.startswith(relative + "/") for path in expected), "MIRROR", place
                    )
                    walk(child, relative, depth + 1)
                else:
                    require(relative in expected, "MIRROR", place)
                    content = read_file(child, info, budget, place)
                    actual[relative] = hashlib.sha256(content).hexdigest()

    with opened(request["root"], location="mirror") as (descriptor, info):
        require(stat.S_ISDIR(info.st_mode), "MIRROR", "mirror")
        walk(descriptor)
    require(actual == expected, "MIRROR", "mirror")
