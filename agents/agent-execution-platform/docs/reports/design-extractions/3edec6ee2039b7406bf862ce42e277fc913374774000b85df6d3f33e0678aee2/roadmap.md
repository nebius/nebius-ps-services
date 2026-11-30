# Implementation roadmap — Edition 1.41

/plan handoff. Documentation only; no coordinator, execution task graph or implementation has started. [roadmap.json](roadmap.json) binds every accepted review item to the supplied sequence. [traceability.csv](traceability.csv) retains original IDs and exact source locators.

| Package | Supplied outcome | Dependency | Scoped checks | First-owned acceptance |
| --- | --- | --- | ---: | ---: |
| W-01 | Platform, identity, contract and frontend foundations | External Dev prerequisite | 22 | 84 |
| W-02 | Durable Run admission, support intake, service effects/model gateway and external telemetry | W-01 | 16 | 93 |
| W-03 | Knowledge and temporal SQL graph | W-02 | 6 | 30 |
| W-04 | Isolated hosted agents, read-only diagnostics, extensions and qualified native builds | W-03 | 25 | 150 |
| W-05 | Independent Memory Service, governed recall and diagnostic evidence sources | W-04 | 8 | 20 |
| W-06 | Complete Web experience, controlled effects and verified native publication | W-05 | 27 | 88 |
| W-07 | Redis installation and cache qualification | W-06 | 5 | 31 |
| W-08 | Production qualification and operational handoff | W-07 | 20 | 59 |

## First ready work

1. Freeze W-01 source/contract digests, exact dependency closure (I-01), resource envelope (I-02) and identity bindings (I-04) at their stated boundaries. Resolve typed-interface gaps only for the selected dependent slice.
2. Implement strict schemas, non-owner PostgreSQL identities/RLS, explicit transactions, actor-bound idempotency and domain admission. First vertical proof: actual authentication → explicit project → durable admitted/pending request, independently observed.
3. Build deterministic configuration compiler, read-only ownership plan and signature verifier from complete pinned synthetic release inputs. Implement actual foundation handlers before testing their postconditions.
4. Establish the selected `web/` foundation: exact toolchain pins, generated OpenAPI client, runtime event validation, session/CSRF and scope/logout cache clearing. This does not close the full UI journey.
5. Investigate I-07/I-13/I-14 early with separately authorized bounded feasibility tests; do not defer discovery of impossible containment/publication constraints until dependent delivery.
6. W-02 extends the first path through durable outbox/command → Temporal → immutable service/model effect receipt → independently queried telemetry. Exercise duplicates, cancellation, loss of response and recovery.

## Planned implementation areas

Use the supplied layout, including `src/ai_support/`, `web/`, `images/`, `charts/` and the declared private environment configuration boundary. Materialize only through an explicitly requested implementation/scaffolding workflow. Domain owners and exact interfaces are indexed by canonical FEAT records and the component/data/protocol catalogs.

## Validation and release

The 129 source completion checks describe concrete evidence, not runnable commands in the empty application tree. Each planned check-group slice retains its original required_evidence. Implementation must add the corresponding real commands and independent oracles before execution. Retain all 555 full passing_evidence clauses, 34 compatibility gates and 23 readiness inputs. Source fixtures and this extraction check none of them at runtime.

W-08 contains 8A candidate readiness and 8B production qualification. Candidate readiness cannot waive incomplete source/checks or non-target defects. External Dev provisioning and installer I-00–I-10 remain separate from W-package identities. Later optional testing follows its owning workflow, without weakening product acceptance.

## Rollout, rollback and stop conditions

Introduce bounded vertical slices with exact release/configuration identities; leave dependent unqualified capabilities disabled. Stop a dependent slice for unresolved contract conflicts, unknown effect outcomes, lost writer control, denied authority or unproven containment. Roll back only through the owning configuration/data/effect protocol; never reset denials, budgets or evidence. Reconcile docs/README/changelog when application behavior is implemented.
