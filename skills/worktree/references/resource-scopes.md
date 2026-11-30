# Reviewed source-only resource scopes

Existing `migration:*`, `database:*`, `external:*`, `kubernetes:*`,
`publication:*` and `terraform:*` domains remain global singleton exclusions.
Their task representation and historical digests do not change.

A future task may declare `resource:database:<runtime-id>` together with the
exact `runtime:<runtime-id>` domain. The runtime ID uses the canonical runtime
lease grammar: one lowercase letter or digit, then up to 127 lowercase letters,
digits, dots, underscores, colons or hyphens. The entire identity is compared;
there is no truncation or prefix matching. One scoped database identity is
allowed per task. Equal runtime identities and overlapping file claims still
conflict. A global singleton on either task still excludes overlap.

This declaration authorizes only the reviewed source ownership. Shared database
effects require their ordinary runtime lease and check owners. It neither
acquires a lease nor changes task acceptance, native capacity or worker identity.

Checkout-local final-check concurrency uses the separate
[validation isolation review](final-validation-isolation.md). Runtime lease
admission and consumption still check the exact reviewed subject; an unknown
runtime or global check remains exclusive.

## Plan and review binding

Before the first task heading, the plan includes exactly one line:

```text
- Resource scopes SHA256: <canonical-review-digest>
```

The adjacent file `<plan>.resource-scopes.json` is an owner-private bounded
JSON object with these exact fields:

| Field | Contract |
| --- | --- |
| `schema` | `workflow/resource-scopes-v1` |
| `execution_id` | The selected execution |
| `prior_plan` | `null`, or `{path, sha256}` for the exact retained predecessor |
| `acceptance_sha256` | Canonical digest of the adjacent acceptance sidecar |
| `validation_sha256` | Canonical digest of the adjacent validation sidecar |
| `tasks` | Exact map of every task declaring a scoped database resource |

Each task row contains `task_sha256`, `runtime_id`, `replaces`, `source_only`,
`shared_effects` and `evidence`. The task digest uses the ordinary unchanged task
projection. `source_only` is `true`; `shared_effects` is
`canonical-runtime-lease`. Each evidence reference is `{path, sha256}` beneath
the run's `evidence/` directory. JSON references use canonical digests; predecessor
plans and retained source copies use byte digests.

An initial scoped plan has no predecessor and an empty `replaces` list.
Replacing an existing task's global database or migration domain requires the
exact predecessor plan path and byte digest. Its acceptance and validation
sidecars remain identical. Only the listed `database:*` or `migration:*` domains
may be removed and the scoped token added. Write claims, all runtime domains and
every other task field and domain remain exact. The list must explain every
removed singleton. Omitting the scoped marker does not permit an unexplained
singleton removal. Other future task edits retain ordinary replanning rules.
Later plans may append tasks and checks while preserving the existing scoped
task projections. Their review binds the new sidecars; whole predecessor-sidecar
equality is required when actually replacing a global singleton. Normal frozen
task and acceptance-policy guards still protect earlier work.
An existing task's scoped resource and runtime domains cannot later be removed
by omitting the review header or by substituting ordinary code domains. There is
no implicit de-scoping operation.

The plan binds the review digest while the review binds task projections rather
than the whole new plan, avoiding a digest cycle. No TaskPlan field, second
publisher, automatic relabel or compatibility branch is introduced.

## Retained isolation evidence

Each evidence object uses `workflow/resource-isolation-evidence-v1` and binds
`execution_id`, `task_id`, `task_sha256`, `runtime_id`, `source_only`,
`shared_effects`, `source_files` and `findings`. Its exact source and runtime
assertions match the task row. Findings explain why source authoring is isolated
and why all shared effects remain under the existing runtime lease owners.

`source_files` is a nonempty map from safe repository-relative paths to
`{path, sha256}` retained copies under `evidence/`. The reader checks the actual
copy bytes, not just a boolean assertion. These are reviewed source snapshots;
neither admission nor historical verification rereads mutable product files.
The review remains an evidence-backed ownership assessment, not a signature or
an automatic proof of arbitrary source behavior.

The reader permits at most 256 scoped tasks, eight evidence objects per task,
256 source entries per evidence object, 128 total evidence/copy reads, eight MiB
total evidence/copy bytes and four MiB per file. Findings are limited to 8192
characters. Symlinks, hard-linked files, foreign owners, unsafe paths, missing
copies and changed digests fail closed.

Readiness obtains an invocation-local set of exact source paths and raw byte
digests only after this complete owner verification succeeds. It uses those
digests only for already-enumerated files beneath the selected execution's
`evidence/<execution>/` subtree. Every other file retains ordinary document
screening, including identical unreferenced copies. Broader retained evidence
paths remain valid for resource verification but confer no readiness exception
outside the selected subtree. No extension, directory, cached result or copied
proof grants authority. The complete proof is read again after enumeration;
changes to raw plan, review, sidecar, evidence or source identity reject the
invocation, even if a replacement proof is internally consistent. This reader
also supports normal pre-lock planning; it adds no new lock prerequisite.

The typed readiness capability screens sources with the document secret rules,
including independent,
overlapping provider and private-key matches. Two bounded Python expressions
can prove a generic assignment match is code rather than a credential literal:
a runtime subscript lookup, or a direct `secrets.token_urlsafe(integer)` call
with an unshadowed direct module import. The binding and expression must occupy
one line in complete parseable source, with exact UTF-8 source coordinates.
Visible module uses must be direct calls to documented public `secrets`
functions; module/function aliases, escapes and mutation paths are rejected.
Those other calls do not acquire a credential-expression exception.
Literal assignments, comments, malformed syntax, unsupported calls and ambiguous
contexts still fail closed. This is structural source screening, not execution
or a proof of arbitrary runtime behavior. Hashes always cover the original
bytes; no redacted or normalized source projection is persisted.
Ordinary resource verification retains its existing custody and digest checks;
it does not export this capability. Unscoped draft plans remain document inputs
without acquiring a new task-parsing prerequisite.

## Normal owner integration

Preparation verifies the review before policy initialization, prepared-base
publication or resource allocation. Replanning verifies it before settlement,
including the same-plan early return. Ordinary resource-free future-wave and
allocated-task guards still run: an isolation review cannot rewrite an allocated,
started or completed task. Historical old plans, tasks, assignments, acceptance
and results remain intact. Runtime leases are acquired only through their
existing owners after normal task admission.
