# Project model configuration drafts

The application API stores inert project model candidates. It implements the
existing collection/detail GET and collection/revisions POST routes under
`/v1/tenants/{tenant_id}/projects/{application_project_id}/model-configurations`.
Both writes return HTTP 200, a Location and an idempotency expiry. Reads require
current `project.models.read`; writes require `project.models.manage`.

Never-active candidates also support [atomic draft disablement](model-configuration-disablement.md).
Disabled heads reject revision, validation and probe admission.

## Startup input

The optional `Settings.model_configuration_approvals` value follows
`ModelConfigurationDraftApprovals`. It binds the SHA-256 of the complete canonical
`Settings.deployment_profile` to 1–256 exact tenant/project/environment/provider/
model/purpose approval tuples. Supplied malformed inputs fail startup. No approval
input means new saves return dependency unavailable after authorization; existing
drafts remain readable. Successful receipt replay still uses its original stored
candidate and current permissions.

Startup processing validates and detaches both inputs. The retained snapshot
contains tuple identities, declared output/cost/deadline ceilings, exact provider
revision and source hashes. Each approved model resolves uniquely to a model-kind
ServiceBinding, declares Responses or Messages and has nonempty runtime role
eligibility. The eight supported authoring purposes are general, code,
investigation, decision, troubleshooting, judging, review and verification. Runtime
agent-role membership, adapter qualification and service/memory/scoring admission
remain later checks. Names never create aliases or authority.

Requested limits must be finite exact integers within the declared ceilings;
`provider_revision` must equal the approved ModelProfile value. These limits are
operator declarations, not observed provider capabilities. The response always
reports unavailable settings/cache choices, with no options, defaults or
recommendations and unknown capability fields null.

## Ownership and admission

A candidate references a real connection owned by the same tenant and project,
with matching environment and provider profile. Tenant connection grants are not
implemented by this slice. The service locks the connection head, then reads the
exact immutable revision in a fresh statement after any lock wait.

ModelConnection stores opaque credential identity and provider metadata; it does
not establish an endpoint or credential-custody relationship. The approved complete
ServiceBinding hash and connection metadata are pinned separately. No endpoints,
SecretRefs or credentials are copied into the new draft record or response.

Each immutable revision retains the internal `ProjectModelDraftSourcePins`:
approval-policy SHA-256, deployment-profile SHA-256, connection revision and
effective-binding SHA-256. The binding digest hashes canonical tenant, project,
environment, connection ID, credential-connection ID, provider-profile ID, provider
metadata and complete ServiceBinding hash. A connection display-name change does
not change this binding digest.

The candidate digest hashes RFC 8785 canonical JSON containing `tenant_id`,
`application_project_id`, `environment_id`, complete `settings` and `source_pins`.
Changed admitted source meaning therefore changes the candidate digest even when
settings are identical. `expected_revision` remains a separate CAS requirement.
Pins and permission classifications are server-owned, never request authority.

A revision that changes the effective binding additionally requires
`project.credentials.manage`. Its original boolean classification is stored with
the immutable revision. After the existing Domain admission returns, the service
loads that exact returned revision and checks current permission before commit and
response. Receipt replay cannot bypass this check or use a later head to reclassify
the original transition. Display-name-only connection edits change the source pin
and candidate digest without requiring credential-management permission.

## Persistence and boundaries

Application migration 11 creates `project_model_configurations` heads and
`project_model_revisions`. Both enforce project RLS, including FORCE RLS. Runtime
grants allow immutable revision inserts/reads and head inserts/reads/updates.
Composite foreign keys bind project ownership and the exact connection revision.
Candidate, head and receipt writes share one transaction; a failed write rolls
back all three. Revision saves retain an independently established active
predecessor and its protected credential generation and return
`draft` / `configuration_not_checked`. Save responses and exact receipts preserve
that same generation; draft writers cannot change the protected column.

The existing Page owner supplies bounded item counts and opaque cursors bound to
current scope and authority. Server-cursor traversal retains at most the selected
page plus one lookahead row, with a one-MiB response envelope.

There are no provider calls, secret reads/writes, model probes, review operations,
active configuration verification, activation, execution or new service. Startup
approval and local draft persistence do not qualify a model for runtime use.

## Focused verification

Run the focused suites from the application root:

```bash
uv run --locked pytest tests/unit/test_project_model_configurations.py
uv run --locked pytest tests/integration/backend/test_project_model_configurations.py
```

The integration suite owns a bounded loopback PostgreSQL container and HTTPS API
fixture. Approval maps, identity grants and explicitly labelled historical active
pointers are fixture setup. HTTP saves/reads/replays and their independently
observed SQL effects are the product workflow; none of this is provider or deployed
runtime qualification. The tests cover source binding, declared bounds, downgrade
replay after later revisions, concurrency/CAS, rollback, missing input, pagination,
RLS, immutable privileges and connection foreign keys.
