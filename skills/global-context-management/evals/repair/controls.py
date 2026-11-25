#!/usr/bin/env python3
"""Exercise authored fixture controls in containers without model inference."""

import argparse
import json
import os
from pathlib import Path
import tempfile

from cases import freeze_support
import runner


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    runner.contract.validate_runtime(args.image, "none")
    output = runner.validate_output(args.output_dir)
    output.mkdir(mode=0o700, parents=True)
    report = {
        "native_qualification": "NOT_RUN",
        "image": args.image,
        "trials": [],
        "measurement_scope": runner.MEASUREMENT_SCOPE,
        "unverified_coverage": list(runner.NOT_COVERED),
        "full_workflow_qualification": "NOT_RUN",
    }
    with tempfile.TemporaryDirectory(prefix="repair-controls-") as folder:
        support = Path(folder) / "support"
        freeze_support(runner.CATALOG, support)
        report["support_sha256"] = runner.native.payload_manifest(support)["sha256"]
        for agent in ("codex", "claude"):
            for case in (
                "broken-helper",
                "required-step",
                "non-blocking",
                "partial-effect",
            ):
                result = runner.trial(
                    args.image,
                    "none",
                    "none",
                    agent,
                    runner.CATALOG / "global-context-management",
                    case,
                    support,
                    control=True,
                )
                report["trials"].append(result)
                (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
                print(json.dumps({k: result[k] for k in ("agent", "case", "state")}))
                if result["state"] != "CONTROL_PASS":
                    return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
