"""SOURCE ONLY until a separately declared Linux/amd64 capture trial is admitted.

This checks process-capture mechanics, not launcher/code-image/runtime authority.
"""

import json
import os
import sys
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ai_support.contracts import canonical_json
from ai_support.model_gateway.execution_capture import open_execution_capture
from ai_support.model_gateway.execution_capture_records import (
    ExecutionCaptureError,
    decode_execution_capture,
)


@pytest.mark.skipif(sys.platform != "linux", reason="separate Linux qualification required")
def test_actual_process_identity_namespace_membership_and_cleanup():
    assert os.uname().machine == "x86_64"
    now = datetime.now(UTC)
    challenge = canonical_json(
        dict(
            schema_version=1,
            kind="gateway_execution_challenge",
            challenge_id="fixture-challenge",
            operation_id="fixture-operation",
            nonce="0" * 64,
            deployment_id="fixture-deployment",
            environment_id="fixture-environment",
            registration_id="fixture-registration",
            registration_revision=1,
            designation_revision=1,
            boot_id="fixture-boot",
            boot_epoch=1,
            recovery_generation=0,
            fence_revision=1,
            process_profile_sha256="1" * 64,
            issued_at=now.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            expires_at=(now + timedelta(seconds=30)).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        )
    )
    # Independent proc readers; none invokes the product parser or fills its outputs.
    process = Path("/proc") / str(os.getpid())
    stat_raw = (process / "stat").read_bytes()
    expected_start = stat_raw[stat_raw.rfind(b") ") + 2 :].split()[19].decode("ascii")
    expected_boot = Path("/proc/sys/kernel/random/boot_id").read_text().removesuffix("\n")
    expected_namespaces = []
    for name in ("cgroup", "ipc", "mnt", "net", "pid", "user", "uts"):
        info = (process / "ns" / name).stat()
        expected_namespaces.append(dict(name=name, device=str(info.st_dev), inode=str(info.st_ino)))
    memberships = []
    for line in (process / "cgroup").read_text().splitlines():
        hierarchy, controllers, path = line.split(":", 2)
        memberships.append(
            dict(
                hierarchy_id=int(hierarchy),
                controllers=sorted(controllers.split(",")) if controllers else [],
                path=path,
            )
        )
    memberships.sort(key=lambda row: (row["hierarchy_id"], row["controllers"], row["path"]))
    before = set(os.listdir("/proc/self/fd"))
    with open_execution_capture(
        challenge, cancel_event=threading.Event(), max_duration_ms=1000
    ) as owner:
        raw = owner.snapshot()
        decoded = decode_execution_capture(raw)
        observed = json.loads(decoded.raw_bytes)
        assert observed["process"] == dict(
            pid=os.getpid(),
            start_ticks=expected_start,
            host_boot_id=expected_boot,
            namespaces=expected_namespaces,
            cgroup_memberships=memberships,
        )
        assert observed["authority_granted"] is observed["runtime_qualified"] is False
        owner.recheck()
    assert set(os.listdir("/proc/self/fd")) == before
    with pytest.raises(ExecutionCaptureError, match="gateway_execution_capture_closed"):
        owner.snapshot()
