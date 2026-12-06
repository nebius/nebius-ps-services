"""Executing-runtime evidence belongs to the protected workload/process owner.

The current release reader authenticates an OCI declaration and a packaged lock.
Neither establishes that this gateway process executes that image. Until the
actual workload owner supplies and independently verifies its current process,
image and loaded-code observations, the positive load path is unavailable. This
boundary deliberately accepts no caller observation, success flag or callback.
"""

from ai_support.contracts import canonical_json, strict_json

from .contracts import GatewayError, digest, require, revision, text
from .publication import MAX_PUBLICATION_BYTES, _time, publication_record


class GatewayRuntimeUnavailable(GatewayError):
    """Signed declarations are present but actual execution has not been proved."""


def require_executing_runtime(
    *, expected_load_bytes, selected_runner_artifact_id, selected_runner_digest, runtime_lock_sha256
):
    """No synthetic digest can stand in for the missing fixed runtime observer."""
    require(
        type(expected_load_bytes) is bytes and len(expected_load_bytes) <= MAX_PUBLICATION_BYTES
    )
    issued = strict_json(expected_load_bytes, max_bytes=MAX_PUBLICATION_BYTES)
    require(
        type(issued) is dict
        and set(issued) == {"load_id", "load_generation", "issued_at", "publication"}
    )
    require(canonical_json(issued) == expected_load_bytes)
    text(issued["load_id"])
    revision(issued["load_generation"])
    publication = publication_record(canonical_json(issued["publication"]))
    require(_time(issued["issued_at"]) < _time(publication["expires_at"]))
    text(selected_runner_artifact_id)
    digest(selected_runner_digest)
    digest(runtime_lock_sha256)
    # The selected model runner OCI and the executing gateway may be different
    # artifacts. Their compatibility needs actual owner evidence, not equality
    # asserted from two expected hashes or the gateway's acknowledgement.
    raise GatewayRuntimeUnavailable("Gateway executing runtime observation unavailable")
