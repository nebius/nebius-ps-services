"""Exact retained catalog inputs for the original signed SLICE008 release.

These test-only bytes preserve the predecessor inventory's meaning. Current
installation composition uses the separate product-preview originals fixture.
"""

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = (
    ROOT
    / "docs/contracts/design-extractions"
    / "3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2"
    / "source/contracts"
)


def catalog_bytes():
    manifest = json.loads(
        (ROOT / "deployment/tests/fixtures/slice008/crypto/original-manifest.json").read_bytes()
    )
    result = {}
    for name in ("packaging", "deployment"):
        raw = (SOURCE / (name + ".json")).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == manifest[name + "_catalog_digest"]
        result[name + "_catalog_bytes"] = raw
    return result
