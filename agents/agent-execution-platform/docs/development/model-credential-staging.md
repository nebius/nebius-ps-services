# Model credential staging

The API stages one immutable API key for an existing model connection and
exposes safe recovery metadata. Staging does not qualify a provider, activate a
model, promote a generation or authorize a model request. Local HTTP/PostgreSQL and TLS fixtures qualify this staging path; deployed
Kubernetes custody and provider qualification remain separate.

## Protected startup approval

`model_credential_approvals` is optional protected startup input validated against
[the canonical schema](../contracts/schemas/model-credential-approvals.schema.json),
packaged at `ai_support/data/schemas/model-credential-approvals.schema.json`.
Its required fields are `schema_version: 1`, `deployment_profile_sha256` and
`approvals` (at most 100 rows). Each closed row requires:

- `tenant_id`, `owner_scope` and `application_project_id` (null for tenant owners).
- `environment_id`, `provider_profile_id` and `model_service_binding_id`.
- A complete `authentication_profile` using the existing
  `ProviderAuthenticationProfile` shape.

The schema identifier is
`https://schemas.example.com/agent-execution-platform/model-credential-approvals-v1.json`;
it is an offline identity, not a retrieval endpoint. Register the packaged domain
resource under the URL obtained by resolving `domain.schema.json` against that
identifier, then crawl its canonical resource identity. Use a registry with no
network retriever. The complete profile is reused, not copied into a reduced
staging profile.

Startup validation also rejects duplicate selector tuples, duplicate JSON keys,
invalid identities and ambiguous bindings. Validate the full DeploymentProfile
and its canonical digest, select exactly one named `kind: model` service, and
reject workload identity in this API-key slice. Require `service_api_key`,
`bearer_api_key`, `target.kind: model_provider`, no client registration and no
refresh policy. The chosen binding must appear in the full authentication
profile's allowed destinations. Other destinations confer no authority.

Provider-profile selection explicitly associates that profile with the target;
identifier equality is not assumed. Store source hashes for the entire selected approval row,
authentication profile, binding and deployment profile. Verifier/qualification
references do not prove current admission or provider validity. Sibling approval
changes do not invalidate an otherwise unchanged selected row. Missing approval
keeps credential staging unavailable after authorization; malformed configured
input fails startup. Connection metadata editing is independent.

## Wire routes and recovery

Owner bases are `/v1/tenants/{tenant_id}` and
`/v1/tenants/{tenant_id}/projects/{application_project_id}`. Each route below is
relative to its owner base.

| Method and suffix | Body | Result |
| --- | --- | --- |
| `POST /model-connections/{id}/credentials` | `ProjectModelCredentialSubmission` | `202 ModelConnectionOperation` |
| `GET /model-connections/operations/{id}` | None | `200 ModelConnectionOperation` |
| `GET /model-connections/{id}/credentials/operations/{operation_key}` | None | `200 ModelConnectionOperation` plus canonical operation `Location` |
| `POST /model-connections/operations/{id}/reconcile` | `ModelConnectionCommand` | `200 ModelConnectionOperation` |

Only the originating owner's current credential-management permission is needed
for credential operations, with current scope, stored ownership and the
initiating principal checked again. Generic operation polling retains its
originating-operation permission dispatcher for other command kinds.

Before consuming ingress material, check authorization, contract identity,
Origin/CSRF, key syntax, known-key recovery, retained custody and approval.
A known key or retained attempt returns `409` with its safe operation `Location`
without consuming another secret. CAS uses the current candidate revision/digest
and promoted credential generation, not a proposed journal generation.
Expected integers are positive and bounded by 9,007,199,254,740,991; generation
may also be null. Runtime admission enforces exact integer tokens without
coercion in addition to schema bounds.

Keep 1–65,536 secret characters unchanged, with 262,144 UTF-8 bytes, 1 MiB JSON
ingress and 512 KiB custody-response bounds. The model-specific parser is
independent of login credentials. Material remains transient and outside
receipts, database metadata, audit and logs. Use the deployment-owned transport
and one immutable Opaque Secret containing exactly `data.api_key`; callers never
choose its namespace, locator, key or endpoint.

Only a definite committed accepted-to-uncertain transition permits one Secret
POST outside database transactions. An ambiguous commit permits no send.
Reconciliation can fence an undispatched attempt or inspect its exact immutable
custody and operation-bound HMAC; it cannot resend or bind a replacement object.
Authorization and original fences are checked after waits and custody I/O.
Reads are database-only. Missing lookup, Secret `404`, changed candidates and
expired sessions never prove absence or writer quiescence.

`kind: credentials` exposes accepted, reconciliation-required, succeeded or
failed staging states. Succeeded means staged material only; connection state,
active revision, promoted credential generation and provider blockers remain
unchanged. Terminal history stays immutable.

The initial eligibility window is 24 hours and limits promotion, not physical
retention. Keep one custody slot across success, expiry, candidate edits and
uncertainty. Release it only on proven no-send or definitive no-create rejection.
Failed status alone is insufficient. No automatic orphan cleanup is provided.
Later deletion needs original-sender completion evidence, exact never-promoted
UID/retirement fencing, conditional deletion outside locks and independent absence
verification.

## Local implementation and verification

Application migration 14 follows workspace migration 13. The journal preserves
immutable terminal receipts and owner scope, with one retained custody slot per
connection. Original-session and eligibility checks run after retry-lock waits
and again before a new staged result or dispatch commits. Metadata reads perform
no custody I/O. The adapter uses the deployment-owned KubernetesRuntime and
existing HTTP client; no model provider endpoint is contacted.

The focused local suite passes 142 distinct cases across staging, approval and
custody bounds, actual PostgreSQL transitions, tenant/project isolation, concurrent
admission, rollback, delayed senders, original-key recovery and current authority.
Controlled-clock tests use real advisory-lock waits to check original-session and
eligibility expiry independently of the current caller. The project recovery case
also explicitly checks both project recovery routes. Historical model migration
setup defers its dependent credential migration until the existing upgrade step.

A local TLS-socket test uses the real HTTP client to POST and GET full-bound Unicode
material and reject an oversized streamed response. PostgreSQL cases use controlled
custody responses. These results do not qualify a real Kubernetes cluster, provider
key, physical deletion, credential promotion or complete model administration.
The separate contract/build checks retain their original inventories and do not
constitute a full prompt-cache, specialist or login acceptance rerun.
