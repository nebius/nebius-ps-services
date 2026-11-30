# Implementation-readiness research — 16 November 2026

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

## Executive summary

The selected architecture is suitable for incremental implementation. No retrieved
evidence justifies replacing Temporal, PostgreSQL, the application-owned authority
boundaries, OpenAI Agents SDK, or the separate execution workspace. Current public
documentation supports those responsibilities; it does not qualify the actual
dependency combination, cloud deployment, provider endpoints or workload.

The consequential uncertainty is feasibility at specific boundaries: restricted
BuildKit execution, registry distribution/conflict guarantees, exact SDK integration,
and live identity/isolation/recovery. Resolve the first two early enough to avoid
building dependent features around an unproved assumption. Keep existing activation
gates and the complete W-08 release obligations.

## Source coverage and provenance

Local evidence came first: the current architecture, 34-contract ownership/readiness
inventory, delivery catalog, API/schema/protocol/data owners, acceptance catalog,
synthetic validators and prior dated research. Focused semantic review traced Run,
Case, authorization, budgets, execution, publication and recovery boundaries. The
declared public application destination was inspected and contains no application
files. Static validators are existing executable evidence about the documents,
not implemented platform services.

OpenAI and Nebius documentation connectors supplied current original pages.
Tavily retrieved original upstream documentation for BuildKit, Kubernetes, Temporal,
PostgreSQL and OpenID Connect. Nebius's connector did not establish anonymous
registry pulls or immutable-tag/conditional-create guarantees; a bounded official-page
fallback did not close that gap. No private cloud inventory, credentials, customer
data or connected organization messages were queried. Slack/Confluence were skipped
because the remaining questions concern public behavior and explicit local design
contracts, not unresolved organizational policy. These sources were retrieved on
16 November 2026; floating upstream pages are evidence, not release locks.

## Architecture, concepts and internal mechanics

| Boundary | Verified primary evidence | Implication for this package |
| --- | --- | --- |
| Agent loop and hosting | [OpenAI agent runtimes](https://developers.openai.com/api/docs/guides/agents) | The application-hosted SDK leaves deployment/storage/runtime integration to the application. Retain the selected SDK; an OpenAI-managed service is a different ownership model. |
| Trusted harness versus executable workspace | [OpenAI Sandbox Agents](https://developers.openai.com/api/docs/guides/agents/sandboxes) | Harness and compute can be separate. SDK defaults include capabilities beyond AEP's allowed set; explicitly configure the selected capabilities. Documentation does not prove AEP's controller adapter, cancellation, checkpoint or isolation behavior. |
| Workflow rollover | [Temporal Python Continue-As-New](https://docs.temporal.io/develop/python/workflows/continue-as-new) | Carry application state into the next execution and finish message handlers before rollover. Retain application Run identities, durable cursors and receipts; do not equate a new Temporal execution with a new business operation. |
| Tenant data isolation | [PostgreSQL 18 row security](https://www.postgresql.org/docs/18/ddl-rowsecurity.html) | Superusers/BYPASSRLS and owner behavior differ from ordinary roles; integrity checks can expose information. Retain non-owner runtime roles, transaction-scoped identity, qualified RLS, composite keys and non-disclosing failures. |
| Fresh human identity | [OpenID Connect Core authentication request](https://openid.net/specs/openid-connect-core-1_0.html#AuthRequest) | `max_age` constrains authentication age and requires `auth_time` in the returned ID token. A fresh authentication proves identity; whether a durable task resumes is AEP policy. Retain explicit application reauthorization. |
| Restricted Linux execution | [Kubernetes Pod Security Standards](https://kubernetes.io/docs/concepts/security/pod-security-standards/) | Restricted execution disallows privilege escalation and unconfined seccomp. Node/runtime/version details still need qualification. |
| Image-build feasibility | [BuildKit rootless documentation](https://github.com/moby/buildkit/blob/master/docs/rootless.md) | Published examples use seccomp/AppArmor/proc relaxations; the no-process-sandbox option has termination and daemon-process risks. This is a concrete incompatibility risk to investigate, not proof that every possible gVisor composition fails. |
| Registry distribution | [Nebius registry authentication](https://docs.nebius.com/container-registry/authentication), [registry management](https://docs.nebius.com/container-registry/registries/manage) | Retrieved pages describe authenticated access and registry lifecycle; they do not establish the required anonymous-pull or server-side no-overwrite guarantees. I-07/I-14 remain open. No alternate registry is silently selected. |
| Backup/object semantics | [Nebius S3 compatibility](https://docs.nebius.com/object-storage/interfaces/s3-api-compatibility) | Native replication rules are unsupported; conditional writes have documented client behavior, and filesystem-bucket conditions are best-effort. Do not infer equivalent regular/filesystem-bucket atomicity or backup recovery from an S3-compatible label. |

## Design principles and use cases

Use deterministic code for authorization, admission, reservations, effect commitment,
reconciliation and terminal validation. Use direct model calls for bounded
classification/extraction/embedding, deterministic workflows for business progression,
and bounded agents for investigation or repair where observations determine next
steps. This four-class map is already selected and remains unchanged.

The composition fits long-lived work, human approval, sensitive sources and external
effects because reasoning cannot independently confer authority or declare success.
Its benefit is explicit custody and recoverable progress. Its costs are additional
integration work, multiple durable owners, operational complexity and the need to
prove races and failure recovery across their boundaries. A short stateless model
request does not require all of these services; AEP already has a direct-call class
for that capability.

## Operational considerations and limitations

1. Freeze exact supported versions, dependency locks, image digests and configuration
   identities in W-01. Documentation feature availability is not a tested combination.
2. Make I-13 feasibility evidence an early investigation: offline inputs, restricted
   execution, hostile builds, descendant termination and independent cleanup. Do not
   solve a failed test by enabling a privileged fallback or weakening the criterion.
3. Obtain explicit evidence for anonymous distribution and conflict-safe publication
   before dependent delivery assumptions become commitments. A local writer lock or
   preflight HEAD is insufficient against outside writers; preserve I-07/I-14.
4. Exercise real PostgreSQL transactions and RLS before trusting tenant isolation;
   add Temporal duplicate/cancel/rollover failures in W-02. Synthetic fixtures cannot
   establish either behavior.
5. Prove the exact model/SDK/adapter, identity profile and runtime tuple before
   activation. No paid model, cloud mutation or provider trial was run in this review.
6. Retain separate production gates for RPO/RTO, denial-journal recovery, accessibility,
   quality, cost and supported scale. The 10,000-agent goal remains a qualification
   target, not a measured capacity statement.

## Alternatives and recommendation

| Option | Benefit | Cost/risk | Decision |
| --- | --- | --- | --- |
| Implement the previous text unchanged | Starts immediately | Run reauthorization dead end and contradictory control/profile semantics remain | Reject; correct the contracts before dependent code. |
| Retain the architecture, repair contract gaps and validate feasibility early | Preserves existing investment and makes the first slices actionable | Requires focused boundary experiments and disciplined evidence | Selected. |
| Defer builders/publication while implementing authenticated durable Runs | Bounds early scope and avoids premature provider commitments | Does not complete the selected release scope | Valid sequencing only; unavailable capabilities and full release obligations remain explicit. |
| Replace the runtime/orchestrator or weaken containment | Might simplify a particular integration | Reopens authority, recovery and trust assumptions without current evidence | Not justified by this review; reconsider only after a reproducible failed feasibility trial. |

The [readiness review](../reviews/implementation-readiness-2026-11-16.md) records
the concrete corrections and handoff. High confidence applies to those internal
contract repairs. Provider/build feasibility and runtime correctness remain unproven.
