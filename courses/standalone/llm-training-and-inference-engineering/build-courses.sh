#!/usr/bin/env bash
# Rebuild the standalone textbook and verify its bytes.
set -euo pipefail
show_help() {
  cat <<'USAGE'
Usage: build-courses.sh [-h | --help]
Build the offline textbook and verify freshness.
Requires Bash, Python 3.10 or later and the dependency in requirements-build.txt.
Run using the path to this script from any working directory.
  -h, --help  Show help without building or requiring Python
  --          End options; no positional arguments are accepted
Unchanged inputs produce identical output bytes. This command does not install
packages, run learner programs, synchronize remote files or publish a website.
USAGE
}
if [[ $# -eq 1 && ( $1 == -h || $1 == --help ) ]]; then show_help; exit 0; fi
if [[ $# -eq 1 && $1 == -- ]]; then shift; fi
if [[ $# -ne 0 ]]; then show_help >&2; exit 2; fi
if ! command -v python3 >/dev/null 2>&1; then
  printf 'ERROR: Required command not found: python3\n' >&2; exit 1
fi
script_dir="$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
builder="$script_dir/tools/build_course_html.py"
if [[ ! -r $builder ]]; then printf 'ERROR: Missing course builder\n' >&2; exit 1; fi
if python3 -B "$builder"; then :; else status=$?; exit "$status"; fi
printf '\nChecking...\n'
if python3 -B "$builder" --check; then :; else status=$?; exit "$status"; fi
printf 'Textbook rebuilt and verified.\n'
