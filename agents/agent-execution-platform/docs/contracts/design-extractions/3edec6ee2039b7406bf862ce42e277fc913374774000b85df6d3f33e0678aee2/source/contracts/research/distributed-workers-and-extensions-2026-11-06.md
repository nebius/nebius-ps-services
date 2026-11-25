# Distributed workers and hosted extensions — evidence

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

Reviewed 6 November 2026 for edition 1.28. This register records design evidence,
not application delivery, deployed isolation or fleet qualification. Local inspection
covered the existing contracts/preview and the supplied SDLC/worktree skill sources;
no internal messaging source or live infrastructure was required.

| Primary evidence | Observation | Design decision |
| --- | --- | --- |
| [OpenAI SDK orchestration](https://openai.github.io/openai-agents-python/multi_agent) | Manager/specialist tools, handoffs and application-controlled orchestration compose agent calls. | SDK runs inside each agent runtime; application ownership supplies distributed dispatch and fencing. |
| [SDK 0.24.0 package](https://github.com/openai/openai-agents-python/blob/v0.24.0/pyproject.toml) | Exact package metadata and dependency ranges are inspectable. | Preserve the existing pin; qualify the complete deployed tuple, rather than claiming compatibility from a version range. |
| [Temporal SDK integration](https://docs.temporal.io/develop/python/integrations/openai-agents) | Integration introduces Activity retries/history contents and prerelease sandbox semantics. | Retain the existing controller/workflow boundary; direct plugin adoption needs separate effect/credential/recovery qualification. |
| [Temporal child workflows](https://docs.temporal.io/design-patterns/child-workflows) and [Continue-As-New](https://docs.temporal.io/develop/python/workflows/continue-as-new) | Child histories and rollover help bound durable execution; fan-out still needs bounds. | Groups of at most 100 tasks are an ASA policy, not an SDK limit; keep opaque artifact references outside large histories. |
| [Git worktrees](https://git-scm.com/docs/git-worktree) | Linked worktrees share repository references/configuration. | One private repository per writing task; task-local worktrees and immutable-object caches only. |
| [Agent Skills](https://agentskills.io/specification) | Portable SKILL.md packages can include scripts, references/assets and progressive loading. | Accept executable resources under a separately enforced isolation/access profile. Instruction metadata cannot grant permission. |
| [MCP transport](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http) and [changelog](https://modelcontextprotocol.io/specification/2026-07-28/changelog) | The selected revision changes transport/lifecycle behavior. | Preserve 2026-07-28 and qualify exact tuples; do not silently emulate earlier session/initialization behavior. |
| [MCP Registry charter](https://modelcontextprotocol.io/community/registry/charter) | Registry is metadata/catalog infrastructure. | Catalog discovery is not code admission or a trust guarantee. |
| [Claude hooks](https://code.claude.com/docs/en/hooks) | Hook configuration and event semantics depend on the host. | ASA owns a versioned event manifest and explicit import reports; unsupported semantics fail validation. |
| [OpenAI hook guidance](https://developers.openai.com/cookbook/examples/agents_sdk/migrate-from-claude-agent-sdk/readme#what-you-migrate) | SDK lifecycle hooks are observational integration points. | Deterministic authorization and isolated blocking handlers own enforcement; SDK callbacks cannot grant authority. |
| [Kubernetes multi-tenancy](https://kubernetes.io/docs/concepts/security/multi-tenancy/) | Namespace and shared-kernel controls alone do not establish hostile-code isolation. | Executable tenant uploads require a qualified isolation boundary before activation for execution. |
| [Nebius node groups](https://docs.nebius.com/terraform-provider/reference/resources/mk8s_v1_node_group) | max_pods defaults to 110; increasing it affects Pod address allocation. | Hundreds of agents per node is a measured workload target; agents, sessions and Pods are distinct counters. |

The supplied wave implementation freezes assignments, detects dependency/write-claim
conflicts, and requires exact returned heads, independent validation and writer
quiescence before completion. Its worktree contract explicitly assumes one host.
ASA retains those transaction predicates while replacing local path/process ownership
with durable assignments, epochs, private repository artifacts and fenced integration.
No skill script was copied into a hosted service or executed against user repositories.

The 10,000-agent mixed-workload target, self-service installation, executable hooks,
mandatory tenant inheritance and safe-point updates are product decisions. None is
an upstream throughput guarantee. Build, sandbox, provider, quality and fleet tests
remain the unexecuted DW/EX acceptance gates in the canonical package.
