# Saved agent configuration check

Open a saved agent in Agent Execution and choose **Check configuration**. The
action requires current agent read and management access, a saved draft or
validated candidate, and a revision different from its active revision. Save
local edits first. Checking never saves those edits, activates an agent, starts
work, creates a workspace, or calls a provider.

The existing validation endpoint receives only the saved `expected_revision` and
`candidate_digest`. The UI accepts an HTTP 200 AgentDefinition only when its
identity, settings, revision, digest, creation time and active predecessor are
unchanged. The current implementation returns draft with sorted, unique, closed
diagnostic codes, including unavailable current model authority. Human-readable
blockers distinguish missing configuration, invalid references or safeguards,
excess requested budgets, and unavailable model, installation or capability
authority. A check does not establish runtime eligibility.

An uncertain response retains its original path, body and retry key in component
memory. Only an explicit retry inside the server-advertised window resends it.
Visibility/page interruptions invalidate retry permission; no automatic retry,
browser persistence, raw error display or caller-supplied validation facts are
used. A definitive first conflict requires a fresh detail read before a new
check. A conflict or rejection after an uncertain attempt does not erase the
uncertainty. An ordinary detail GET cannot establish which check committed.

The existing session marker mechanism keeps a project-scoped unconfirmed-check
barrier across component navigation and access refresh, separate from new-agent
creation. It stores no request body or key. Current access loss clears protected
content and late responses cannot restore it. Explicit session logout/disposal
retains the shared client's existing marker lifecycle. Successful checks leave
the active revision and editor contents unchanged.

Focused adapter and component controls verify these boundaries with synthetic
HTTP responses and the real session client. They do not qualify the backend
signature checks, PostgreSQL concurrency, provider authority, a browser journey
or agent activation. Backend and native acceptance remain separate gates.

## Local browser evidence

One frozen ordinary-login browser/API/PostgreSQL journey now passes. Check
configuration shows the two declared unavailable blockers and reload retains
them; 35 requests, responses and completions are observed. Separate original-key
API replay is verified, without claiming a UI retry. Independent SQL across
50 tables confirms diagnostics-only changes and one receipt, unchanged revision,
head and active pointer, and no change from replay. Eighteen cleanup checks and
five process-absence checks pass, monitoring joins, and original source, runtime
and assets remain exact. This fixture intentionally lacks a protected validation
candidate; configured success, provider execution and activation remain unproven.
