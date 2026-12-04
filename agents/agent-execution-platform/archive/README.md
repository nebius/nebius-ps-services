# Archived development proposals

This folder preserves a small selection of potentially useful unfinished work.
It is not application code, an active implementation plan, or proof that a
feature passed validation. Review each proposal against the current canonical
requirements and design before reusing it. At project completion, review this
folder and delete material that is no longer useful.

- [Workload identity](workload-identity-proposal/README.md): proposed interfaces,
  authority boundaries and module decomposition that have not been implemented.
- [Release verification](release-verification-notes/README.md): reusable resource
  ownership lessons and unresolved questions from an incomplete test harness.

The application source distribution uses an explicit include list, Python test
discovery starts at `tests`, and frontend compilation starts at `frontend/src`.
None includes this folder. Do not import these proposals into the application or
extend build/test discovery to execute them.

Superseded implementations, workflow state, raw logs and private machine paths
remain outside this repository. This archive does not reactivate any prior
worker ownership, workflow receipt or validation allowance.
