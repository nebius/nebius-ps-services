"""Fixed installed-module child; no commands, callbacks or environment inputs."""

import sys

from ._resource_measurement_protocol import INPUT_LIMIT, encode_result, parse_request
from .resource_measurements import read_cgroup_measurements


def main():
    try:
        if len(sys.argv) != 1:
            raise ValueError
        directory, expected, duration = parse_request(sys.stdin.buffer.read(INPUT_LIMIT + 1))
        result = read_cgroup_measurements(
            directory,
            expected_identity=expected,
            max_duration_ms=duration,
        )
        sys.stdout.buffer.write(encode_result(result))
        sys.stdout.buffer.flush()
        return 0
    except Exception:
        pass
    # Never print input paths, file contents or traceback details.
    sys.stderr.write("cgroup_measurement_unavailable\n")
    return 65


if __name__ == "__main__":
    raise SystemExit(main())
