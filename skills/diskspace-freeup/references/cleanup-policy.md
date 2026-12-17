# Eligibility and cleanup order

Automatic authority is limited to the classes below after fresh safety checks.
An unfamiliar class stays held unless an existing exact request covers its
disposition and all safety checks pass. Do not routinely solicit broader scope;
ask only for unresolved safety-critical ambiguity necessary to fulfill the request.
An exact decision does not silently extend future skill policy.

<!-- markdownlint-disable MD013 -->

| Class | Automatic eligibility | Hold or decision |
| --- | --- | --- |
| uv/npm cache | Native removal affects only unused reconstructible entries; no configured/runtime dependency or required offline copy | Held lock, cache-backed MCP environment, unknown affected set or broader purge |
| Selected pip wheels | Native selector's complete frozen match set is proven unused and reproducible; owner remains quiescent; no offline or dormant-tool need | Broad purge, expanding selector, missing local build inputs or unknown consumers |
| Temporary build/test cache | Known owner and completed lifecycle, no consumers, reproducible content and no unique evidence | Names or age alone; current/paused project artifacts |
| Docker image/build cache | Verified local daemon, exact identities, no protected references, reliable use evidence outside the last 10 days | Incomplete last-use history; creation dates are not use dates |
| Retired Docker builder | Exact retired owner, no builds/current-project references, exclusive disposable cache and complete removal effects | Ordinary stopped containers, persistent volumes or unknown cache mounts |
| Completed lab/workflow/task-state artifact | Known terminal owner, independently preserved required outputs, no unique source/history/evidence and maintained quiescence | Paused/unresolved work, foreign dependencies, unknown ignored files, recovery bundles |
| Unique inactive history or backup | Never automatic | Exact disposition approval after explaining unique content and loss |
| Agent chat history | Never automatic; consider last | Exact native deletion approval; preserve active, pinned, paused and recent chats |

<!-- markdownlint-enable MD013 -->

## Three outcomes

- **AUTO_ELIGIBLE:** Every safety check is complete and the exact operation falls
  within an automatic class. Manual skill invocation supplies its authority.
- **NEEDS_DISPOSITION_DECISION:** Identity, ownership and inactivity are proven,
  but retained value or a new cleanup class needs the user's choice. Show exact
  objects, estimated size and consequences as held; this is not a prompt mandate.
  Reuse approval for unchanged objects. Ask only for necessary safety-critical
  clarification, not optional extra reclamation.
- **PROTECTED_OR_UNKNOWN:** Live use, necessary dependencies, ambiguous identity,
  missing current safety visibility or uncertain ownership. Approval alone cannot
  fix a safety
  gap. Seek the missing information or leave it in place; intentional retirement
  of active work is a separate owner-controlled operation.

Historical-use uncertainty alone is different from uncertain current safety.
For Docker images, once all current ownership, dependency, keep-list and identity
checks pass, a missing ten-day use history is a retention-policy decision:
classify NEEDS_DISPOSITION_DECISION and explain the alternative criterion.
Approval can accept that exact reviewed criterion; never claim the missing
history was verified. Any missing current safety check remains protected.

## Evidence required before each effect

Establish the real owner and lifecycle; current project, process, session,
configuration, container, mount and scheduled references; unique tracked,
untracked and ignored content; and any independent destination required for
preservation. Verify required destination bytes/hashes and usability rather than
assuming a repository or backup exists. A backup is not proof of delivery.

Use native session/owner observations plus relevant process/open-file checks.
Neither an old completed note nor an empty process search proves quiescence.
Keep the owner quiescent throughout removal. If that cannot be established,
skip the object. Do not acquire/release someone else's workflow locks.

Freeze exact identities and operation effects, then recheck immediately before
mutation. A namespace/name match never substitutes for identity. Prefer native
operations that refuse referenced resources; never use force to defeat refusal.
Do not expand a failed operation's scope or repeat an ambiguous mutation.

## Persistent exclusions

Keep OS-managed data and service stores out of raw deletion, including macOS
`/private/var` and Linux `/var`, `/proc`, `/sys`, `/dev` and `/run`. Native Docker
operations may manage its verified local development store; never remove that
store directly. No sudo, system package cleanup, journal vacuum, swap removal,
Time Machine/snapshot purge, application reset or automatic Trash emptying.

Keep user documents, source checkouts, `.git`, registered worktrees, installed
tools, authentication/configuration, application databases, current summaries
and active recovery evidence. Discover selected agent homes and protected paths
each run, including custom locations. An inaccessible path is unknown, not empty.

No new backups are required for proven disposable data. If unique content is
not wanted, an exact informed decision may discard it after safety checks; if
preservation is required, retain it or agree a destination before cleanup.
