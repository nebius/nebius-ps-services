"""Declared accepted scan for workspace source tests. No scanner execution."""

from ai_support.cloud_workspaces.upload_store import digest
from ai_support.cloud_workspaces.upload_types import PROFILE_DIGEST


def accepted_scan(scope, row, held):
    scan_id = "scan-" + row["upload_id"]
    source = digest({"scope": scope, "upload_id": row["upload_id"], "custody": held})
    pins = {
        "scan_id": scan_id,
        "input_binding_digest": source,
        "policy_digest": PROFILE_DIGEST,
        "scanner_profile_digest": PROFILE_DIGEST,
    }
    intent = {
        **pins,
        "engine_binding_id": "fixture-scanner",
        "custody_identity": digest(held),
        "expected_sha256": held["sha256"],
        "expected_bytes": held["bytes"],
        "media_type": held["media_type"],
        "image_digest": "sha256:" + "a" * 64,
        "deadline": row["expires_at"].isoformat(),
    }
    handle = {
        "scan_id": scan_id,
        "engine_identity": "fixture-engine",
        "runtime_identity": "runtime-" + scan_id,
    }
    observed = {
        **pins,
        **handle,
        "phase": "exited",
        "verdict": "accepted",
        "actual_sha256": held["sha256"],
        "actual_bytes": held["bytes"],
        "blocking_code": None,
        "quiescent": True,
    }
    return intent, handle, observed
