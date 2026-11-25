# Skills and MCP registration evidence

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

**Runtime decision superseded:** This dated register preserves the evidence and reasoning reviewed at the time. Its Codex/App Server or handwritten-loop selection, host discovery and native-support conclusions are historical. The [current SDK runtime contract](../behavior/sdk-runtime-integration.md) and [pinned SDK source register](openai-agents-sdk-2026-10-28.md) own implementation guidance. Other domain findings remain inputs subject to their stated dates and qualification limits.

Reviewed October 19, 2026. Evidence combines existing local contracts and current official specifications. Vendor capabilities are documented, not measured in this application. No remote server, credential, Git publication or application runtime was exercised.

| Evidence | Finding and design consequence |
| --- | --- |
| [Agent Skills specification](https://agentskills.io/specification), [client implementation](https://agentskills.io/client-implementation/adding-skills-support) | Portable SKILL.md packages support progressive disclosure. A separate registry service is not required; the application owns admission, artifacts, role selection and loading. |
| [Codex skills](https://learn.chatgpt.com/docs/build-skills), [App Server skills](https://learn.chatgpt.com/docs/app-server#skills) | Native discovery and explicit skill inputs support the baseline. Verify actual paths, enabled state and full mandatory attachment on the pinned host. Documentation across host formats is not a substitute for conformance. |
| [Codex MCP](https://learn.chatgpt.com/docs/extend/mcp) | MCP connection settings and exact tool allowlists assist host configuration. Application gateways still enforce credentials, resource scopes and per-call authorization. |
| [MCP Registry](https://modelcontextprotocol.io/registry/about) | Registry metadata describes packages/remote services. It is neither a trusted deployment channel nor application authorization. Import only as a candidate for review. |
| [MCP tools](https://modelcontextprotocol.io/specification/2026-07-28/server/tools), [caching](https://modelcontextprotocol.io/specification/2026-07-28/server/utilities/caching) | Tool identity is server-local; discovery is paginated and can vary by authorization. Treat descriptions/annotations as untrusted, isolate caches and detect catalog drift. Pagination alone does not guarantee a consistent snapshot. |
| [Latest MCP specification](https://modelcontextprotocol.io/specification/latest) | The current target resolves to 2026-07-28. Its changes require exact host/SDK/adapter tests; older initialization/auth examples do not establish support. No silent downgrade. |
| [Skills extension](https://modelcontextprotocol.io/extensions/skills/overview), [client support matrix](https://modelcontextprotocol.io/extensions/client-matrix) | Skills over MCP is published, but documented ChatGPT/client support does not establish selected Codex App Server compatibility. Keep conditional pending qualification. |
| [GitHub pull requests](https://docs.github.com/en/rest/pulls/pulls#create-a-pull-request), [GitHub Git trees](https://docs.github.com/en/rest/git/trees) | Provider APIs can create review requests and exact trees. Application operation identity, protected-branch policy, path limits and ambiguity reconciliation remain application responsibilities. |
| [GitLab merge requests](https://docs.gitlab.com/api/merge_requests/), [GitLab commits](https://docs.gitlab.com/api/commits/) | Commit actions and merge-request APIs support the parallel provider adapter. Concurrency and request uniqueness must be qualified; API availability is not proof of idempotent publication. |
| [App Server support guidance](https://learn.chatgpt.com/docs/app-server) | Production suitability/support for the selected use remains unresolved. Runtime qualification and support closure are required before production. |

## Selection

Extend the existing signed registry, compiler, Postgres and artifact storage. Native skills and trusted adapters fit the selected architecture with no new service or model dependency. Use product Git for reusable definitions and private Git for deployment intent; the UI is a review authoring surface. Separate immediate deny authority from Git-owned grants.

A separate registry database/service adds operational and authority duplication without a current external-host consumer. Marketplace synchronization is deferred; agent self-installation and automatic permission expansion are rejected. Skills over MCP is conditional. The selected stack, model gateway and bounded agent topology remain unchanged. This choice can be revisited when another host needs a supported catalog API, with independent threat/conformance review.

## Evidence limits

The checked-in inventory is source metadata, not a signed production release. Synthetic fixtures contain illustrative identities/digests only. Real package signatures, schemas, destination permissions, OAuth behavior, hosted implementation stability, native discovery/turn inputs and GitHub/GitLab behavior remain release qualification inputs. Internal contribution-process guidance informed ownership only; no confidential source material or private endpoints are included here.
