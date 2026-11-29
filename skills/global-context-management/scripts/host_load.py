#!/usr/bin/env python3
"""Observe conservative host CPU-load headroom for new heavy admissions only."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
import os
import sys

METHOD = "host_load_average_1m"
LOAD_FRACTION = 0.8
MAX_AGE_SECONDS = 60
HOST_METHODS = ("linux_memavailable", "darwin_reclaimable_estimate")


def _fresh(value: object) -> bool:
    try:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(value)).total_seconds()
    except (TypeError, ValueError):
        return False
    return 0 <= age <= MAX_AGE_SECONDS


def _number(value: object) -> bool:
    try:
        return type(value) in {int, float} and math.isfinite(value) and value >= 0
    except OverflowError:
        return False


def _host_visible(memory: object) -> bool:
    return (isinstance(memory, dict)
            and memory.get("status") in ("normal", "warning", "critical")
            and memory.get("method") in HOST_METHODS
            and type(memory.get("available_bytes")) is int
            and memory["available_bytes"] >= 0
            and _fresh(memory.get("observed_at")))


def admits(observation: object) -> bool:
    """Recheck freshness and values; a caller-supplied healthy label is not proof."""
    if not isinstance(observation, dict):
        return False
    cpus = observation.get("logical_cpus")
    load = observation.get("load_average_1m")
    return (observation.get("status") == "normal"
            and observation.get("method") == METHOD
            and observation.get("host_method") in HOST_METHODS
            and _fresh(observation.get("observed_at"))
            and _fresh(observation.get("host_observed_at"))
            and type(cpus) is int and 0 < cpus <= 2**20
            and _number(load)
            and observation.get("load_limit") == LOAD_FRACTION * cpus
            and load < LOAD_FRACTION * cpus)


def sample(memory: dict) -> dict:
    """Reuse the memory owner's current physical-host visibility observation.

    Load average measures queued work, not CPU utilization or reserved cores.
    Pressure denies new admission; this helper never stops an existing job.
    """
    observed = datetime.now(timezone.utc).isoformat()
    unknown = {"status": "unknown", "observed_at": observed,
               "reason": "host_load_measurement_unavailable"}
    if (sys.platform not in {"darwin", "linux"} or not _host_visible(memory)
            or "PYTHON_CPU_COUNT" in os.environ or "cpu_count" in sys._xoptions):
        return unknown
    try:
        cpus = os.cpu_count()
        averages = os.getloadavg()
        if (type(cpus) is not int or not 0 < cpus <= 2**20
                or len(averages) != 3 or not all(_number(value) for value in averages)):
            return unknown
        load = averages[0]
    except (AttributeError, OSError, TypeError, ValueError, OverflowError):
        return unknown
    limit = LOAD_FRACTION * cpus
    return {"status": "normal" if load < limit else "busy", "method": METHOD,
            "observed_at": observed, "host_observed_at": memory["observed_at"],
            "host_method": memory["method"], "logical_cpus": cpus,
            "load_average_1m": load, "load_limit": limit}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["snapshot"])
    parser.parse_args()
    import host_memory
    observation = sample(host_memory.sample())
    print(json.dumps(observation, sort_keys=True))
    return 0 if admits(observation) else 75


if __name__ == "__main__":
    raise SystemExit(main())
