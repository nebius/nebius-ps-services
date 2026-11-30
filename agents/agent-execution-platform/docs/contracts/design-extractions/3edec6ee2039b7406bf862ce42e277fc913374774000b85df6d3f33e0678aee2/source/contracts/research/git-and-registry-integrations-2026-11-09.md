# Git and registry integration evidence — 9 November 2026

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

## Decision and provenance

Local edition 1.33 contracts already select project-scoped credentials, isolated
repository workspaces, deterministic effects and durable Runs. Inspection found
MCP-only connection targets, no native Git/registry build contracts, and public
product-build wording that needs separation from protected customer builds.
No application implementation or live provider qualification exists in this package.
Internal organization systems were not queried: this is a portable product capability,
and the local design plus direct user decisions supply the organizational scope.

Official documentation was retrieved on 9 November 2026 using Tavily Search/Extract;
Nebius documentation used the available Nebius documentation tools. Sources below
establish documented mechanisms, not tenant availability, configured rights, commercial
plan eligibility, exact runtime compatibility or observed publication success.

## Authentication and transport findings

| Evidence | Design consequence |
| --- | --- |
| [GitHub App installations](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/authenticating-as-a-github-app-installation) issue one-hour installation tokens, can narrow repositories/permissions, and support Git over HTTPS with Contents permission. | Prefer the App identity for GitHub automation; independently qualify each API endpoint and permission. |
| [GitLab token scopes](https://docs.gitlab.com/security/tokens/access_token_scopes) distinguish Git-over-HTTP write_repository from API scopes. [Deploy tokens](https://docs.gitlab.com/user/project/deploy_tokens) offer repository reads and separate registry read/write scopes. [Deploy keys](https://docs.gitlab.com/user/project/deploy_keys) support scoped SSH read/write. | Do not treat every token as equivalent or a deploy token as repository-write authority. Bind offering/version and actual scope. |
| [Bitbucket repository tokens](https://support.atlassian.com/bitbucket-cloud/docs/using-access-tokens) support scoped Git and API access; [API tokens](https://support.atlassian.com/bitbucket-cloud/docs/api-tokens) are a separate user credential mechanism. | Distinguish repository-owned and user-owned identities, Cloud and self-hosted offerings; use current token profiles, not retired app passwords. |
| [Distribution token authentication](https://distribution.github.io/distribution/spec/auth/token/) uses a challenge with token realm, service and resource scope. | Treat the challenge as untrusted routing input; independently approve token endpoints and request only intended repository operations. |
| [GHCR authentication](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry) documents classic PAT authentication for external clients and a workflow-specific GITHUB_TOKEN path. | GitHub App repository access is not a reusable GHCR credential. AEP uses the supported external-client profile; no Actions execution backend is selected. |
| [Docker access token reference](https://docs.docker.com/security/access-tokens/reference) separates organization/repository scopes and includes pull within push. | Prefer appropriately scoped automation identities; do not request delete or administration just to publish. |
| [Nebius registry authentication](https://docs.nebius.com/container-registry/authentication) supports service-account short-lived access tokens and registry-specific static keys, with Docker and Helm login examples. | Reuse the existing qualified workload/credential owner. Exact role/resource isolation and renewal require live proof; no provisioning occurs here. |

SSH authenticates Git transport, not hosting APIs or registries. An “API key” is a
provider-defined credential, not a universally interchangeable Git/OCI mechanism.
Anonymous reads are an explicit profile, not a fallback after an authorization error.

## Registries, charts and builders

[OCI Distribution 1.1.1](https://github.com/opencontainers/distribution-spec/blob/v1.1.1/spec.md)
defines content-addressed blobs/manifests and separates pull, push, discovery and
management. Compatibility with one category is not proof of all operations. The
design therefore qualifies exact capabilities and does not assume a universal
conditional tag-create API. Server immutability or conditional creation must be
proven independently before promising no-overwrite publication.

[Helm OCI guidance](https://helm.sh/docs/topics/registries) requires a packaged chart,
infers basename/version from chart metadata, and supports digest-addressed references.
[Classic Helm repositories](https://helm.sh/docs/topics/chart_repository) use an
index and chart downloads, while [ChartMuseum](https://github.com/helm/chartmuseum)
provides its own upload API and overwrite-related controls. The existence of those
controls is not concurrency proof. Static index writers and other upload protocols
need their own adapter contract and qualification.

[BuildKit OCI export](https://docs.docker.com/build/exporters/oci-docker/) separates
building from registry publication. [Rootless BuildKit](https://github.com/moby/buildkit/blob/master/docs/rootless.md)
documents kernel, namespace and process-sandbox constraints. Its Kubernetes examples
are not evidence of compatibility with AEP's selected restricted gVisor boundary.
The exact composition remains a blocking qualification input, including staged
private base-image/dependency consumption with network disabled.

[Build secret mounts](https://docs.docker.com/build/building/secrets/) expose secrets
to build instructions. They therefore do not satisfy AEP's rule that untrusted
builds receive no upstream credentials. Initial AEP builds stage admitted immutable
inputs instead; no unrestricted authenticated dependency proxy is selected.

## Existing skill inspection

publish-image, publish-helm and publish-release currently depend on direct local
Git/gh/Helm/Docker operations, desktop credentials and nested publication/review
owners. Image/chart helpers observe publication performed by GitHub workflows;
release helpers retain local checkpoints and provider-specific assumptions.
Their useful invariants are exact reviewed/merged source, protected tags, bounded
waiting/reconciliation and artifact verification. Importing SKILL.md alone cannot
make the executable closure hosted-compatible. AEP adaptations must preserve those
invariants through typed tools and durable AEP state. Existing skill sources are not
changed by this design-package update.

## Alternatives and remaining limits

The prior MCP-shaped connection model cannot describe native protocols accurately.
Injecting credentials into arbitrary scripts is simpler but violates the selected
workspace boundary. Read-only Git plus OCI-only publication would reduce delivery
work, but omits the requested private builds and classic Helm support. The selected
design reuses existing owners with typed protocol adapters and staged inputs.

No new application or AI stack is needed. BuildKit/Helm are bounded execution-tool
choices, and hosted skill adaptation remains implementation work. The design review
added explicit customer-build classification, server-side conflict protection, exact
merge-result build binding and per-artifact partial/unknown reconciliation.

GitHub/GitLab/Bitbucket editions, registry scopes, OCI media types, ChartMuseum race
behavior, network routes, encryption, builder isolation and real skill execution
remain unqualified. Documentation and synthetic validation establish none of these.
Agents in GitHub Actions are wholly outside the AEP design and roadmap.
