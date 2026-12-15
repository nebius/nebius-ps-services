"""Exact local service-storage fixture; product alone provisions service roles."""

from __future__ import annotations

import importlib.util
import json
import os
import secrets
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "aep_service_storage_foundation", Path(__file__).with_name("foundation.py")
)
assert spec is not None and spec.loader is not None
foundation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(foundation)


class ServiceDatabase(foundation.DatabaseFixture):
    """Original domain setup precedes the declared new service provisioning trial."""

    def __init__(self):
        super().__init__(migrate_schemas=False)
        self.service_files = {}

    def observe_resources(self, phase):
        path = os.environ.get("AEP_SERVICE_STORAGE_EVIDENCE")
        if path:
            record = {
                "phase": phase,
                "owner": self.owner,
                "container_id": self.container_id,
                "volume_ids": list(self.volume_ids),
                "directory": str(self.directory),
            }
            with Path(path).open("a") as stream:
                stream.write(json.dumps(record, sort_keys=True) + "\n")

    def __enter__(self):
        super().__enter__()
        self.observe_resources("allocated")
        return self

    def credentials(self, binding):
        for prefix in (
            "case_jira_producer",
            "effect_control",
            "case_initial_writer",
            "case_command_control",
        ):
            reference = binding[prefix + "_secret_ref"]
            path = self.directory / (prefix + ".credential")
            foundation.protected_file(path, secrets.token_urlsafe(40).encode())
            self.service_files[reference] = path
        return {**self.credential_files, **self.service_files}

    def close(self):
        if hasattr(self, "directory"):
            self.observe_resources("closing")
        super().close()
        self.service_files.clear()
        if hasattr(self, "directory"):
            assert not self.directory.exists()
            self.observe_resources("absent")
