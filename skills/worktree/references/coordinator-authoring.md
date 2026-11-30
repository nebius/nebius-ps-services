# Independent Initial TDD Authoring

The sole coordinator may prepare initial tests for an independent candidate
while workers implement another candidate. This creates ready work without
delegating shared workflow state or editing a worker's checkout.

Before this parallel lane, the locked plan declares repository-relative test
or fixture paths in its header, before the task graph:

```markdown
- Initial TDD write claims: exact: tests/test_boundary.py; prefix: tests/fixtures/boundary
```

The declaration is frozen by the ordinary plan digest. Only descendants of
`tests`, `test`, `fixtures` or `__tests__` directories qualify for this narrow
lane. Other layouts continue through ordinary serial TDD until explicitly
designed; do not rename production code or widen claims to obtain admission.
Shared canonical specifications, instructions, installation and production
implementation remain outside this lane.

Run the canonical `observe-initial-tdd-authoring` transition with `--run-dir`
and `--execution` immediately before authoring and after the bounded edit
batch. The owner authenticates the coordinator under the project lock and
checks the registered running `sdlc-tdd` phase, prepared unsealed candidate,
current plan/basis/epoch, exact Git checkout/branch/HEAD, and absence of any
allocated task or active wave in that candidate. Existing changed paths must
all match the declared test claims. The checkout must differ from each peer
checkout, and task claims and all original conflict domains are checked against
every active or reserved writer. Unknown or conflicting ownership denies.

This is a read-only observation, not a persistent lease. The sole coordinator
must finish its bounded authoring batch before admitting a worker to that
candidate or changing the observed plan/epoch. A fresh observation is required
when peer admission changes. Never infer current permission from an old report.
Initial TDD sealing remains mandatory before its workers can be admitted.

Runtime tests are separate operations. An authoring observation grants no
database, container, network or other shared runtime effect. Obtain the existing
resource owner's authority and preserve its exclusion rules. Scoped database
claims require the separate [resource isolation review](resource-scopes.md);
ordinary global migration/database claims still exclude peer writers.

After a worker outcome or admission change, the coordinator reconciles native
termination and ordinary result admission, refreshes dispatch status, and
refills eligible slots. When capacity is available but no task is ready, it
advances a dependency-ready candidate through context, plan and initial TDD.
It records whether the remaining constraint is preparation, a dependency,
an actual claim conflict, native capacity, memory or a running check. Occupancy
alone is not a reason to create artificial tasks or bypass acceptance.

## Typed data custody

`workflow_author_operations.py run` admits one protected, digest-bound `apply`
or unchanged `capture` batch. It accepts literal file data only, under exact
frozen test/fixture claims. Current run identity and pure custody bookkeeping
precede actual preflight children; full canonical authorization, current basis,
claim compatibility and candidate/index CAS precede every data effect. No native
terminal attestation is required before the original process can act.

The executable entry invokes the canonical `workflow_author_operations` module.
Its data subjects, private seals and custody contexts therefore have the same
identity as those used by cross-owner imports. Exact class and seal checks remain
mandatory; a foreign or reconstructed subject grants no authority.

Preflight permits the existing corrected-history ancestry read only as
`git merge-base --is-ancestor` with exactly two full lowercase 40-hex commit IDs.
The original caller still interprets Git's result and refuses unsatisfied
ancestry. Other merge-base forms and configuration reads receive no new authority.
A refused inspection records only the exact command digest, canonical working
directory and `rejected` status with no result before the command can launch.
The original owned group must still prove its birth, membership and closure.
Only the pending-work quiescence guard may recognize that closed refusal;
successful preflight, inspection, body and closure proofs always reject it.
This preserves failed-prefix evidence without manufacturing an admitted operation.

For this pinned child-free body, the subject uses only the batch's exact paths.
It retains canonical conflict checks for incomplete ownership, equal/prefix
claims, peer singleton domains and equal intended/current checkouts in both
admission orders. Only its own union of future task domains is absent. Ordinary
observation and future task/runtime ownership remain unchanged. The body and
process-custody guard establish this narrow proof; they are not a general sandbox
for arbitrary injected Python.

The operation remains pending after its data body. A separate `close` must verify
its exact original native exec/empty-poll chain and complete stdout JSON, actual
owned child quiescence, current candidate and fresh authority. The strict native
reader supports the canonical wrapper and a contiguous tool chain; an outer
completion marker does not prove nested exec termination. A fresh close inspection
has separate child custody and cannot replace original author history.

Native evidence is selected from the archive's initial byte prefix by bounded
streaming reads. The same prefix is read and hashed again before any proof is
returned; file identity, safe ancestry, ownership, permissions and link checks
remain mandatory. Later append does not expire historical proof, including when
the archive grows beyond 256 MiB. Every complete record in the captured prefix
still receives JSON/session validation. Selected call and output identities must
remain unique across that entire prefix, including outside the terminal chain.
A partial last record cannot prove termination. Terminal receipt fields remain
unchanged, so a benign append does not change a previously closed receipt.

Each line is limited to 16 MiB, terminal stdout to 1 MiB, and the contiguous
chain to 1024 calls. Historical reviewers select at most 256 exact rows with
at most 256 MiB of selected raw evidence. These payload bounds do not describe
an exact process memory ceiling. Both complete prefix scans remain necessary;
this is neither a cached authority decision nor a constant-time reader. The
unchanged trust boundary is sampled same-user filesystem integrity.

`reconcile` can record a caught failed invocation only from its authentic original
terminal result and exact per-file journals. It never reruns or restores data.
Abrupt death with missing result or uncertain child custody remains unresolved.
A receipt-before-state interruption preserves the first immutable receipt and
finishes only its state projection after full checks. Current capture is a CAS
baseline, never a retrospective authorship or product acceptance claim.
