# Completed candidate evidence updates

This internal coordinator path closes required canonical evidence reconciliation
after implementation. It is not a public command, a source-repair substitute or
authority to change acceptance. Use existing material-revision owners for changed
requirements, normative design, status, mappings, source manifests or plans.

## Admission and immutable scope

`factory-evidence-prepare --run-dir PATH --expected-epoch SHA --candidate JSON`
derives the entire active candidate cohort; the caller cannot omit a peer. Each
candidate must be integrated, unfinalized, clean, on its recorded branch/HEAD,
with all original waves satisfied and all writers, validators and runtime leases
quiescent. Recovery must be resolved, suspended repairs completed and any repair
revalidation cursor still zero. Candidates with prior authoring checkpoints are
outside this narrow path and retain their existing lineage owner.

The private candidate contains `features`, `pair` and `review`. `features` names
existing feature IDs. `pair` has `requirements` and `design` entries; each entry
and `review` is a `{path, sha256}` reference under private run context/evidence.
References use raw-file SHA-256. The review is coordinator-authored evidence,
not a machine-derived assertion that the prose is true. Review every claim
against the original receipts and retain qualification limits.

Requirements remain byte-exact. Only prose bodies under existing selected
`Implementation Evidence` and `Verification Evidence` headings can change.
Headings, markers, statuses, versions, mappings and all other bytes remain exact.
Structural directives, code fences and oversized bodies are rejected. Preparation
freezes the aggregate parent, all candidate parents/bindings, plans, bases, repair
state and historical producer records, then queues the exact proposal through
the existing whole-epoch owner. It does not publish documents.

## Publication, adoption and interrupted effects

Use the sole paired publisher at the returned aggregate project, with the exact
objective, parent and old document hashes, and no execution-basis selector. Then
invoke `factory-evidence-adopt --run-dir PATH --transaction SHA --operation-id ID
--message SUBJECT`. Adoption verifies that exact publication and all cohort
members before any effect. It journals a canonical-only aggregate commit, stages
from the repository root, preserves file modes and records managed promotion.
The existing epoch owner advances only after that publication and commit.

Each candidate receives a journaled merge of that aggregate commit. Git computes
the expected tree before mutation; exact parents, tree, canonical bytes and
changed paths must match. The owner appends a binding generation and advances the
coordinator head. It never removes assignments or rewrites old wave receipts,
recovery records, bases, plans or spent attempts. Replay accepts only exact frozen
or journal-authorized partial states, including death after a commit, merge or
binding write. Unrelated drift is rejected before another effect; conflicts and
interrupted records remain available for diagnosis.

Git's [merge-tree](https://git-scm.com/docs/git-merge-tree) computes a tree without
updating the index/worktree. [Merge with `--no-ff`](https://git-scm.com/docs/git-merge)
retains the two-parent relationship used by the adoption proof.

## Fresh proof after adoption

The sealed transaction is source-transition evidence, never a passing product
check. Review and settle semantic impact through its normal owner, refresh
steering and admit a fresh execution basis with the unchanged plan. Then run
`validate-candidate`, all affected phase/revalidation gates, aggregate composition
and delivery acceptance. Existing wave PASS remains historical evidence of its
original tree. No phase gate, repair completion or delivery is advanced by this
transaction. A caller must complete repairs before preparation; qualifying a
helper repair locally does not establish native activation or product delivery.

`test_workflow_factory_evidence.py` exercises real Git candidates, ordinary task
and wave producers, paired publication, epoch/binding owners, guarded replay and
fresh validation. Native identity, capacity and fixture phase readiness are
synthetic seams; these tests do not prove live coordinator or product activation.
