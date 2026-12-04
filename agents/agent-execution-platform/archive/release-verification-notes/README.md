# Release-verification design notes — unfinished

An earlier isolated qualification harness never became a coherent runnable
candidate. Its selected sources still had stale bootstrap pins, missing generated
inputs, incomplete import provenance and unresolved ownership after failed
cleanup. Its private Python, bootstrap manifests and machine-specific inventories
are deliberately not copied here.

The useful lessons to preserve are:

- Record a resource immediately when acquisition returns, before fallible path
  resolution or further inspection can lose the original reference.
- Keep attempted acquisition, successful acquisition, cleanup and uncertain
  cleanup outcomes distinct. A missing return value does not prove no effect.
- Preserve ownership of partially constructed directories, descriptors and
  child processes. Cleanup must use their actual original handles and records.
- Do not replay a completed close or signal against a descriptor number or
  process identity that may have been reused.
- Distinguish successful operation completion, failed operation with proven
  cleanup, and unresolved retained resources. Cleanup never turns a failed
  functional check into a passing one.

The unresolved decision was who owns remaining resources when finite cleanup
cannot establish closure. Process exit, a new timeout or another agent was not
proven to resolve that ownership. A future implementation needs an explicit
answer and meaningful tests before enabling the affected execution path.

These are design lessons only. They provide neither a replacement harness nor
current test, release, runtime or production qualification.
