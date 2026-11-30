# Provider authentication evidence — 5 November 2026

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

Scope: administrator-configured model access and Tavily remote MCP. Primary
documentation was retrieved on this date; no key, login, paid inference probe,
provider-resource mutation or runtime qualification was performed.

## Findings and provenance

Local evidence: the edition 1.25 main design, administration/integration/runtime
behavior, domain schemas, configuration ownership and UI preview. The package
contains contracts and synthetic validators, not application services. Local
documents decide product ownership; vendor sources decide authentication facts.
Slack/Confluence were skipped because no unresolved organizational question
required them. The user supplied the intended Token Factory system-identity
ownership and the correction removing Tavily's service account.

OpenAI documentation search/retrieval was used directly. Nebius documentation
search returned AI Cloud IAM material but did not answer Token Factory key
ownership. Tavily Search/Extract therefore retrieved Token Factory's separate
official site, and the official Anthropic and Tavily pages. No community evidence
or generated research report was used to establish decisive claims.

| Source | Officially documented finding | Design consequence / evidence limit |
| --- | --- | --- |
| [Token Factory API authentication](https://docs.tokenfactory.nebius.com/api-reference/introduction) | Create an API key in the console; send it using Bearer authorization; the full value is shown at creation. | Administrator creates and securely submits a key. An identity name alone is not authentication. |
| [Token Factory groups](https://docs.tokenfactory.nebius.com/team-access/groups), [organizations and projects](https://docs.tokenfactory.nebius.com/team-access/org-projects) | Users/service accounts require group access; API keys and dedicated endpoints belong to projects. | Keep DEV/PROD and project grants separate. These pages do not prove the exact on-behalf-of key issuance flow or the deployment's identity mapping. |
| [OpenAI API keys and service accounts](https://developers.openai.com/api/docs/guides/api-keys) | A service account is a nonhuman project identity; its key authenticates requests. Deployed applications should use their own service account. Admin keys have a separate management purpose. | Use project service-account inference keys; do not collect an organization Admin key in ASA. |
| [OpenAI production key guidance](https://developers.openai.com/api/docs/guides/production-best-practices#api-keys) | Protect server-side keys, restrict permissions, use expiration and rotation. | Write-only enrollment and staged replacement; no saved-key readback. |
| [Anthropic authentication](https://platform.claude.com/docs/en/manage-claude/authentication), [API overview](https://platform.claude.com/docs/en/api/overview) | Current guidance favors identity-backed keys; unattended workloads use service-account keys. Console creation can scope a key to one workspace. Direct requests use Bearer authorization; an unscoped key needs explicit workspace selection. | Choose an application service account and workspace. Pin the version/header contract. The older workspace-key and x-api-key examples are not the selected new design path. |
| [Anthropic OpenAI SDK compatibility](https://platform.claude.com/docs/en/cli-sdks-libraries/libraries/openai-sdk) | The documented interface uses Chat Completions; function-call strictness and other semantics differ. | A base URL/key change is not proof of compatibility with ASA's Responses runtime. Native Claude support requires an explicit adapter and conformance release. |
| [Tavily remote MCP](https://docs.tavily.com/documentation/mcp), [header example](https://docs.tavily.com/documentation/integrations/kiro) | The remote server accepts an API key in the Authorization header; OAuth is optional. OAuth key selection can prefer a personal key. | Select the organization's intended billing key explicitly; no separate service-account login prerequisite. Use a header, never a credential-bearing URL. |
| [Tavily key management](https://docs.tavily.com/documentation/best-practices/api-key-management) | Keep keys out of source/client code; rotate and revoke compromised keys. | Keep the value only in protected credential custody and expose replace/disconnect operations. |

## Interpretation and limitations

A service account and API key are complementary: the account owns permissions
and attribution; the key proves possession on a request. They do not identify
the Kubernetes execution identity or authorize an ASA user/agent action.
This distinction is documented directly by OpenAI and reflected in Anthropic's
current identity-backed key model. Token Factory's exact operator workflow for
the requested system identity remains a deployment verification item.

The Tavily conclusion means no **separate service-account provisioning** is
needed for the selected key flow. It does not mean anonymous access: record
the real account/team, key owner and billing context in private metadata.
Do not assert that a successful search proves those facts if the provider does
not expose them; require qualified provider/admin evidence or remain unverified.

API keys are the selected common setup flow, not the only authentication method
every vendor offers. Provider-supported OAuth or workload federation can be
considered later through explicit admitted profiles. No access mode is silently
substituted, and Nebius AI Cloud federation does not authenticate Token Factory
or Tavily by implication.

## Design recommendation and acceptance

Use the existing trusted model/MCP gateways, protected Secret lifecycle and
deterministic Admin API. Separate connection credentials from per-purpose model
profiles. Keep model-editor authority distinct from the existing MCP editor.
The [model administration contract](../behavior/model-provider-administration.md)
owns the workflow, component dispositions, implementation sequence and tests.

Official documentation supports the authentication choices. Actual key ownership,
workspace/project permissions, billing, model availability, retention/residency,
SDK compatibility, rotation/revocation and end-to-end behavior remain unmeasured.
Revalidate the provider adapter and documentation when API/SDK/auth versions,
model revision, endpoint or provider account policies change.
