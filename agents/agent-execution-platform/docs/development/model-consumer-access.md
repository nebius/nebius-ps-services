# Activation model consumer access

Selected implementation contract. This contribution reads current stored inputs;
activation, model consumption and Run issuance retain their separate owners.

## Owned files and interfaces

All eight paths are new; preimage is absence:

```text
src/ai_support/agents/model_consumer_access.py
src/ai_support/model_configurations/consumer_access_records.py
src/ai_support/model_configurations/consumer_access_sql.py
src/ai_support/model_configurations/consumer_access_schema.py
src/ai_support/model_configurations/consumer_access_catalog.py
tests/unit/test_model_consumer_access.py
tests/integration/backend/test_model_consumer_access.py
tests/fixtures/model_consumer_access.py
```

Python:

```python
admit_activation_model_consumer(
    authority: CurrentAgentInvocationAuthority,
    invocation_id: str,
) -> ModelConsumerAuthority
```

Admission performs fresh-entry preparation, SQL acquisition/read, strict result validation and final
authority/cancellation checks before returning. The result privately retains the actual authority,
preparation, connection, backend PID, transaction ID, original invocation bytes, SQL snapshot
bytes/digest and fixed expiry.

`read_inputs()` first rechecks, then returns a detached copy of the retained snapshot. `recheck()`
never replaces retained facts or extends expiry. No public constructor, restoration, pickling,
supplied connection, role, model list or callback. No Run issuer in this packet.

SQL has exactly five functions:

| Function | Return | Security/behavior |
|---|---|---|
| `model_consumer_ascii_json(text)` | `text` | Invoker, immutable, strict, parallel safe; bounded JSON string encoding matching Python `json.dumps(..., ensure_ascii=True)` |
| `model_consumer_mapping_bytes(jsonb)` | `bytea` | Invoker, immutable, strict, parallel safe; fixed bounded encoder for the array of existing `ProjectModelPublication` declarations |
| `model_consumer_snapshot(text,text,text,text,boolean)` | `jsonb` | Invoker, volatile, parallel unsafe; internal acquisition/read implementation |
| `model_consumer_activation_inputs(text,text,text,text)` | `jsonb` | Definer, volatile, parallel unsafe; acquisition entry |
| `model_consumer_activation_recheck(text,text,text,text,text)` | `jsonb` | Definer, volatile, parallel unsafe; no-new-lock recheck entry |

The first four locator arguments are tenant, project, invocation ID and **stored
`agent_invocation_originals.original_sha256`**. Recheck’s fifth argument is the retained SQL
snapshot digest. These are correspondence inputs, not authority. The internal Boolean controls lock
acquisition only; runtime receives no EXECUTE permission on that helper.

## Closed representation and bounds

Common scalar types:

- `ID`: string, 1–512 Unicode characters, valid UTF-8, no NUL or surrogate.
- `SHA`: exactly 64 lowercase hexadecimal characters.
- `REV`: actual integer 1–9,007,199,254,740,991; reject Boolean and raw `1.0`.
- `REV0`: same, allowing zero.
- `TIME`: UTC `YYYY-MM-DDTHH:MM:SS.ffffffZ`.
- Transaction ID: decimal string representing positive unsigned 64-bit value.
- PID: integer 1–2,147,483,647.

All objects are closed. Snapshot depth ≤24; nodes ≤20,000. Snapshot encoding ≤2 MiB−4 KiB; complete
SQL envelope ≤2 MiB. No truncation.

SQL envelope:

```text
{
  schema_version: 1,
  snapshot: Snapshot,
  snapshot_sha256: SHA,
  observed_at: TIME
}
```

`snapshot_sha256 = SHA256(convert_to(snapshot::text, 'UTF8'))`, using PostgreSQL 18’s JSONB text
representation. This is explicitly **not** an RFC8785 digest. The Python query retrieves the exact
snapshot text bytes from the single evaluated SQL result and verifies their hash before decoding. It
may use RFC8785 for detached application copies, without relabeling that digest.

`Snapshot` has exactly:

```text
schema_version: 1
kind: "activation_model_access_inputs"
tenant_id: ID
application_project_id: ID
invocation_id: ID
invocation_original_sha256: SHA
invocation_bytes_sha256: SHA
server_contract_identity_sha256: SHA
invocation_head_revision: 1
cancellation_generation: 0
backend_pid: PID
transaction_id: decimal string
human: existing exact invocation HUMAN_FIELDS object
idle_expires_at: TIME
expires_at: TIME
slots: [root Slot, reviewer Slot, verifier Slot]
```

The two invocation digests deliberately differ:

- `invocation_original_sha256`: existing stored digest over the original’s selected digest input.
- `invocation_bytes_sha256`: SHA256 of complete `original_bytes`.

Do not substitute `CurrentActivationBindingContext.original_sha256`, which currently hashes the
complete bytes, for the SQL argument’s stored digest.

`human` retains exactly the existing fields: principal ID, session hash, identity-provider ID,
provider/principal/tenant/project authorization revisions, recovery generation, original session
expiry and identity-validation time. No authentication proof, token or cookie enters the projection.

`expires_at` is fixed at acquisition to the minimum of invocation expiry, original session expiry,
observed idle expiry and the registration/certificate/load expiries of retained slots. Qualification
expiry is not renewed or treated as a fresh lease for an active predecessor.

Each `Slot` has exactly:

```text
slot: "root" | "reviewer" | "verifier"
definition: {
  agent_definition_id: ID,
  revision: REV,
  candidate_digest: SHA,
  author_principal_id: ID
}
parent_agent_definition_id: null for root, root definition ID otherwise
purpose: one of the existing eight activation/default purposes
selection_source: "configured" | "purpose_default" | "parent"
selection: exact existing ModelSelection
default_provenance: exact preparation provenance
active: Unavailable | RetainedInputs
```

`ModelSelection` remains the existing closed four-field schema: `configuration_id`, `settings`,
`caching`, `settings_capability_digest`. Preserve its exact settings/cache limits and strict integer
handling. Bound each encoded selection to 64 KiB.

`default_provenance` has exactly `state,purpose,revision,record_sha256,member`. Use existing
`unconsulted`, `absent` and `present` meanings. A present member retains exactly
`purpose,selection,configuration_id,configuration_revision,candidate_digest`; null selection
requires the other three model-reference fields null. Configured selections do not consult defaults.

Unavailable variant:

```text
{"state": "unavailable", "code": CODE}
```

Codes, in precedence order:

```text
model_missing
model_disabled
no_active_revision
profile_unsupported
connection_unavailable
publication_unavailable
gateway_unavailable
qualification_unavailable
```

Absent or unsupported inputs may produce these variants. Malformed records, contradictory joins,
duplicate associations, invalid hashes or exceeded bounds refuse the **whole read**, rather than
becoming unavailable.

Retained variant has exactly:

```text
state: "retained_inputs"
configuration: {
  configuration_id, desired_revision, active_revision, environment_id,
  state, candidate_digest, settings, source_pins,
  requires_credentials_manage: false, credential_generation: null
}
connection: {
  connection_id, owner_scope: "project", revision, active_revision,
  state, candidate_digest, credential_connection_id,
  credential_generation: null
}
declaration: exact existing ProjectModelPublication
publication: {
  deployment_id, environment_id, active_generation, publication_id,
  configuration_digest, release_manifest_digest,
  import_record_sha256, original_inputs_sha256, activation_record_sha256
}
qualification: {
  qualification_id, operation_id,
  canonical_bytes: {encoding: "base64", data, sha256},
  completion_sha256, valid_until,
  approval_sha256, request_sha256, response_sha256,
  transcript_sha256, observation_sha256
}
gateway: {
  registration_id, registration_revision, certificate_sha256,
  certificate_not_before, certificate_not_after, registration_expires_at,
  designation_revision, boot_id, boot_epoch,
  load_id, load_generation, load_sha256, issued_at, expires_at,
  acknowledgement_sha256, acknowledged_at, declared_runtime_digest
}
```

All identity/digest/revision/time fields use the types above; nullable connection `active_revision`
follows the existing source. Model and connection states use their existing closed enums. `settings`
and `source_pins` use the pinned `ProjectModelSettings` and `ProjectModelDraftSourcePins` schemas.

Bounds: configuration ≤64 KiB; connection ≤16 KiB; declaration ≤64 KiB; publication ≤16 KiB; Gateway
≤64 KiB. Qualification decoded bytes are 1–262,144 bytes; canonical base64 ≤349,528 characters,
without whitespace. Preserve those original bytes exactly and validate through the existing pure
qualification decoder. Do not return request, response, transcript, observation or approval bodies.

`retained_inputs` means selected stored inputs were read and joined. It is never eligibility,
executing-runtime evidence or a consumption original.

## Exact relational correspondence

Let `T/P/I` be the checked locators, `O` the stored invocation and `S` a derived slot.

- Read `agent_invocation_originals` and `agent_invocation_heads` by
  `(tenant_id,application_project_id,invocation_id)`. Require original/head digest agreement,
  pending revision 1, cancellation generation 0 and null result-version fields. Verify full-byte
  hash separately.
- Join `sessions` by `(T,O.session_hash)`; then `principals` and `identity_providers` through the
  session’s actual identifiers. Compare every retained human field. Join `session_activity` by the
  same session; join `tenants(T)` and `access_projects(T,P)`.
- Join each `agent_definition_heads(T,P,definition_id)` to
  `agent_definitions(T,P,definition_id,revision)` selected by O. Require current revision,
  non-disabled head, candidate/settings digest agreement, exact author and active author principal.
- Join `duty_assignment_heads/originals` by T/P/root/assignment ID/revision from O; join
  `duty_policy_heads/originals` by T/P/publication ID. Require the exact existing original hashes,
  published policy, all three references and author-separation rules.
- Consult `project_agent_default_heads` only when at least one authored selection is null. Join its
  exact revision to `project_agent_default_revisions`; verify bytes/hash/record correspondence. Read
  only the distinct consulted purposes from `project_agent_default_members`. Verify their exact
  pinned `project_model_revisions`, candidate digest and authored purpose.
- Derive the selected configuration IDs from these originals; never accept them as SQL parameters.
- Read `project_model_configurations(T,P,configuration_id)`. Resolve through `active_revision`,
  **not desired `revision`**. Join that immutable `project_model_revisions` row. Keep desired
  revision and default-member authored revision as separate provenance; impose no new equality
  between them and active revision.
- From the active revision’s `connection_id/connection_revision`, join
  `model_connections(T,owner_key=P,connection_id)` and
  `model_connection_revisions(T,P,connection_id,revision)`. Require project ownership, current
  connection revision matching the pinned revision, matching environment/provider,
  non-disabled/non-revoked state and null promoted credential generation.
- Find the unique `model_gateway_load_heads` association matching
  T/P/configuration/environment/active revision with nonnull `active_load_id`. Derive deployment
  from this association. Ambiguous deployment associations refuse.
- Join `local_platforms(deployment,environment)` for recovery correspondence. Join
  `configuration_publication_heads` and its **active generation** to
  `configuration_publication_imports` and `configuration_publication_activations`.
- Verify import `record_sha256` and `original_inputs_sha256`. Decode only the bounded
  `original_inputs.bytes.raw_payload` path: original-input container ≤32 MiB, decoded payload ≤1
  MiB. Select exactly one `spec.project_model_publications` declaration for
  T/P/environment/configuration. Never return the complete payload.
- Join `model_gateway_loads` by the association’s load ID and deployment/environment. Verify bounded
  bytes/hash/record equality. Its publication configuration digest must equal the active imported
  configuration digest. Select exactly one matching mapping declaration; require equality with the
  selected imported declaration and active configuration pins.
- Join `model_gateway_designations`, `lifecycle_registrations`, `model_gateway_boots` and
  `model_gateway_boot_history` using their actual
  deployment/environment/registration/designation/boot keys. Require model-gateway service role,
  current registration, no revocation, current certificate and matching load references.
- Join `model_gateway_acknowledgements` by load ID. Verify bytes/hash/record equality and the
  existing `_load_matches` correspondence: load/generation, designation, boot,
  configuration/release/runtime digests and mapping digest. Compute the latter using the fixed
  bounded declaration encoder; do not expose other mappings.
- Join `project_model_qualifications` using the declaration’s qualification ID plus
  T/P/configuration/active revision/deployment/environment. Require
  candidate/declaration/qualification digest agreement and succeeded anonymous profile. Verify
  completion receipt, approval-policy/profile hashes, transcript/observation hashes and
  request/response hashes using the exact checks in `_read_retained_qualification`. Do not invoke
  its publisher-authority wrapper.

A newer desired model draft does not replace the active predecessor. Configured or parent-fallback
selection does not gain a new purpose-eligibility check in this access packet.

## Permission and purpose parity

Freeze builtin roles, permission metadata, agent templates/profiles and mandatory-duty policy from
the pinned installed package into the source-generated SQL body. Do not infer expected values from
the target database.

For permissions, reproduce `Domain.assigned_permissions`,
`access.roles.current_roles/validate_custom` and `resolve_permissions`:

- Join assignments → memberships → groups using tenant/group; require the original principal and the
  existing group-scope condition.
- Resolve builtin IDs from the packaged map first. Resolve other IDs from nondeleted
  `custom_access_roles` in T.
- Validate the complete closed custom record, matching tenant/role identity, project/tenant scope,
  true integer revision, unique permission array ≤44, and exact
  known/custom-assignable/scope-compatible permissions.
- Preserve Python’s whitespace-only-name rejection, including Unicode whitespace; plain SQL
  `btrim(name)` is insufficient.
- Union project permissions only from project roles assigned to P. Tenant permissions do not satisfy
  project requirements.
- Require `project.agents.read`, `project.agents.manage`, `project.models.read`. Do not add
  `project.models.manage`, credentials-manage or model-use authority.

Recheck active principal/provider, exact authorization revisions, project suspension, session
revocation/expiry and idle deadline. Read idle state without renewal.

Purpose mapping remains exact: reviewer→review; verifier→verification; managed-agent without
profile→general, coding→code, research→investigation, other valid managed profiles→general;
support-agent→investigation; decision-advisor→decision; troubleshooter→troubleshooting;
judge→judging. Validate profile ID/revision/digest/template/output-contract correspondence before
using it.

## Acquisition and recheck order

Admission first verifies genuine type, actual backend/transaction/identity and fresh entry, then
calls existing preparation. Its earlier locks remain held.

SQL acquisition repeats only those same earlier identities/modes:

1. Tenant, session, provider, principal, project: SHARE.
2. Three agent heads: SHARE, UTF-8 identity order.
3. Existing shared policy advisory key and policy head SHARE.
4. Existing shared assignment advisory key and assignment head SHARE.
5. Consulted defaults’ existing shared advisory identity guard.
6. Exact invocation head: UPDATE.
7. Distinct derived deployment/environment lifecycle guards, sorted.
8. Designation → registration → boot, matching existing Gateway order/modes.
9. All distinct connection heads: SHARE, sorted.
10. All selected model heads: UPDATE, sorted.
11. Final access sentinel advisory lock.

Discover later keys without locking, then rederive after locks. Changed discovery refuses and
requires fresh entry; do not acquire a newly discovered earlier key late. Negative absence results
remain observations, not leases.

The defaults key must be byte-identical to:

```python
json.dumps(("aep.project-agent-defaults.v1", tenant, project))
```

That includes default spaces and ASCII escaping. Test non-ASCII and supplementary-plane characters.
Other existing keys retain their canonical encodings.

Sentinel identity:

```text
canonical_json(["model-consumer-access-v1", T, P, I, stored_original_sha256])
```

Acquire it last. Before recheck, require the same actual PID/xid/scope/runtime identity and the
exact held bigint advisory lock. A released sentinel refuses before any parent recheck.

The SQL recheck entry calls the internal snapshot helper with acquisition disabled: **no `FOR
SHARE`, `FOR UPDATE` or advisory acquisition**. It checks current time, reconstructs the snapshot
and requires the expected snapshot digest. Then Python calls the retained preparation’s recheck,
whose identities were just verified and whose earlier locks remain held. Finish with current
time/cancellation checks. Return the original snapshot and original expiry.

A savepoint rollback that releases the sentinel cannot be repaired by reacquisition. A changed
snapshot, including an extended deadline, cannot silently renew the capability.

## Catalog and privilege contract

Install only through the protected existing application owner in an explicit transaction. Verify
bound database/owner/migration/runtime identities and existing predecessor catalog first.

The five functions must have exact source-generated bodies, signatures, return types, argument
names, volatility, strictness, parallel flags and definer flags above. All use fixed
`search_path=pg_catalog,pg_temp`; no other function settings, defaults, variadics, support function,
SQL-body form, leakproof flag or set-returning behavior.

Require exactly those five names/signatures under `model_consumer_`; no overloads or extra prefixed
objects. No new tables, views, triggers, sequences, policies or role memberships.

Revoke PUBLIC EXECUTE atomically with creation. Grant runtime EXECUTE without grant option only on
the two entrypoints. Helpers have owner-only execution. Verify effective grants and runtime
membership paths; verify original protected-table grants remain unchanged.

Runtime entry requires exact runtime `session_user`; definer execution requires exact application
owner `current_user`. Python checks runtime identity before/after. Preserve FORCE RLS and scope GUCs
without switching or rewriting them. Global private tables receive explicit selected-scope joins.

The fixed runtime credential remains a trusted workload boundary. SQL locators/GUCs do not
authenticate a human or distinguish trusted application code from compromise of that credential.

## Genuine fixture and bounded checks

Reuse the actual existing fixture route:

- `InvocationDatabase` applies the historical application migrations through
  M70 and verifies the exact ledger and resource catalog before the trial.
  Ordinary migration advances to M71. The historical fixture grants no
  current enrollment or installation evidence.
- Draft preparation checks the original numeric types. A floating-point
  safeguard limit fails even when its canonical digest matches an integer.
  The SQL encoder tests observe numeric conversion separately using bound
  values outside the application tables.
- Install only this unnumbered contribution through `database.connect()`’s existing migration/owner
  custody, before the protocol trial.
- Compose the existing `test_activation_model_preparation.protocol` setup and its supported `model`,
  `configured`, `save_defaults`, `admit` helpers.
- Agent creation/revision, policy publication, assignment publication and `/activate` remain genuine
  HTTP operations.
- Obtain authority with `test_agent_invocations.current(trial)`, which calls
  `InvocationRoutes._context`.
- Bind assertions to the **returned `actual.db`**, not the outer fixture’s preparatory context.
- Never construct the private issuer or insert invocation originals/heads for this positive trial.

The first positive oracle is three genuine selections with explicit unavailable active inputs,
unchanged product tables and no outbound/model effects. Separate fixture-only private-row trials may
prove projection mechanics and exclusion; they confer no genuine qualification/consumption credit.

Proposed focused selectors:

```text
unit:
closed_projection_and_variant_bounds
invocation_digest_domains
qualification_base64_exact_bytes
strict_numeric_controls
default_ascii_key_correspondence
mapping_encoder_correspondence
permission_parity
purpose_parity
detached_snapshot_is_not_authority

native:
genuine_pending_invocation_same_transaction
configured_default_parent_provenance
permission_revocation_and_custom_role_parity
direct_sql_scope_and_original_join_refusals
runtime_table_denial_and_entry_acl
set_role_session_refusal
active_predecessor_with_new_desired_draft
selected_projection_excludes_other_project
corrupt_private_join_refuses_whole_read
savepoint_release_refuses_before_recheck
recheck_acquires_no_new_locks
expiry_cancellation_and_no_renewal
catalog_mutations_refuse_without_repair
```

Run only the two new test files initially, with the repository’s existing local-network guardrails
and explicit mark expression. Use existing exact resource cleanup/absence assertions. Ordinary
registration, package integration and downstream consumption remain separate work.

## Source adoption evidence

The eight-path contribution is integrated after independent review with no
confirmed findings. Its packaged domain-schema digest now binds the current
schema; the generator's eight schema roots retain the same nineteen-definition
closure. All five generated SQL function declarations and bodies match the
retained inputs exactly. Strict input-digest mismatch refusal remains intact.
The original unit run retains 39 passes and one real schema-pin mismatch;
seven added regression cases and the complete 47-case cohort then pass. The
actual destination repeats all 47 cases and 141 setup/call/teardown phases,
with source and dependency inputs preserved. The seven regressions overlap
that cohort and are not additional coverage.

This delivery proves source compatibility and deterministic generation only.
Historical native component controls remain separate evidence; the complete
retained relational positive still lacks genuine enrollment source-owner
qualification. Ordinary registration, downstream consumption, installed
integration, successful activation and runtime authority remain unfinished.
