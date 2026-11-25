# Administrator connections and identity evidence

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

Current credential selection is updated by [provider authentication evidence, 5 November 2026](provider-authentication-2026-11-05.md): Tavily uses an account/team API key without a separate service account; OAuth remains a documented alternative. The entries below retain their original evidence context.

Reviewed October 22, 2026 using local contracts, official documentation and private organizational guidance. These sources justify the selected contract; they do not prove a configured tenant, supported grant, endpoint pin, permission assignment or live runtime result.

| Evidence | Design consequence |
| --- | --- |
| [Microsoft service-account governance](https://learn.microsoft.com/entra/architecture/govern-service-accounts) | Distinguish managed identities, application service principals and user accounts used for service purposes. Use native machine identities when supported; inventory owner, scope and review lifecycle. |
| [Atlassian supported tools](https://developer.atlassian.com/cloud/rovo-mcp/guides/supported-tools/) | Jira/Confluence read/search/write agent-interface scope groups; exact-tool authorization remains necessary. Flat catalog can support complete gateway discovery. |
| [Atlassian OAuth](https://support.atlassian.com/atlassian-ai-gateway/docs/configure-oauth-2-1/) and [API-token authentication](https://support.atlassian.com/atlassian-ai-gateway/docs/configure-authentication-via-api-token/) | Interactive provider login is separate from headless token access. User tokens and native service-account keys use different header schemes. An Entra-created user is not inferred to be a native Atlassian service account. |
| [Tavily MCP](https://docs.tavily.com/documentation/mcp) | OAuth and API-key modes are separately selected; OAuth key selection can prefer personal keys. Verify billing organization/key; use header credentials. Refresh lifetime is not assumed. |
| [Slack MCP](https://docs.slack.dev/ai/slack-mcp-server/) | Confidential user OAuth for live MCP remains separate from Slack bot installation. |
| [GitHub MCP App authentication](https://github.com/github/github-mcp-server/blob/main/docs/github-app-auth.md) | Qualified local server can use GitHub App installation authentication; repository grants and renewal remain explicit. |
| [GitLab MCP](https://docs.gitlab.com/user/model_context_protocol/mcp_server/) | Provider-specific OAuth setup/version qualification; internal installation support remains unknown. |
| [Grafana service accounts](https://grafana.com/docs/grafana/latest/administration/service-accounts/) | Native organization-scoped identity/token; no substitute Entra user is needed for this exception. |
| [Nebius AI documentation access](https://docs.nebius.com/docs-ai) | Public docs MCP URL is configured without credentials; this grants no cloud control-plane access. |
| [Copilot Studio MCP onboarding](https://learn.microsoft.com/microsoft-copilot-studio/mcp-add-existing-server-to-agent) | Useful separation of server, supported authentication method and connection. Its product-specific auth choices do not establish support for another server. |
| [Agent Skills specification](https://agentskills.io/specification) | SKILL.md and declared package resources. ASA deliberately restricts its baseline to instruction-only content. |
| [MCP authorization](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization), [client registration](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization/client-registration), [security](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization/security-considerations) | Explicit anonymous mode, protected-resource/issuer validation, PKCE, exact redirects, token audience/resource binding and qualified client registration. Refresh and client_credentials support are not universal. |
| [Kubernetes Secret practices](https://kubernetes.io/docs/concepts/security/secrets-good-practices/) | Verify encryption at rest and restricted consumers/backup custody; base64 is not encryption. PostgreSQL stores references rather than token values. |

Private organizational evidence identifies Atlassian and GitLab corporate Microsoft access and Slack SSO. Tavily guidance requires enabling the enterprise connection on its MCP authentication application, separately from dashboard SSO. Retrieved GitHub material described a migration and did not establish current federation. These are documentary findings only; the deployment owner must retain private approval/evidence references in IntegrationIdentity. Private page URLs, directory contents and configuration values are intentionally excluded from this reusable artifact.

Qualification still required: actual Entra enterprise-app assignments; target product licenses and effective inherited permissions; Tavily organization/billing identity; provider account proof and supported token renewal; exact MCP server schemas, conditional Confluence version writes and Jira correlation/readback; cluster Secret encryption/RBAC and recovery. No live Entra, SaaS grant or cluster changes were made.
