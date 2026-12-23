# Case Jira qualification and operation records

These selected records complete the representation contract used with
[Case service policy](case-service-contracts.md). They do not establish genuine
qualification, current authority or permission to create an issue. The protected
publication, C10, C13 committing owner and C15 effect owner remain separate.

The source now implements the closed records, pure eligibility and preparation,
canonical payload/readback comparison and immutable historical replay checks.
The shared schema and generated client types include all seventeen definitions;
existing definitions are unchanged. Current consumers retain exact schema digest
and byte-length pins. Integration deadlines constrain both create and readback.
These checks establish representation consistency, not live qualification.

## Types and bounds

Every object below is closed and every listed field is required. `I` is a UTF-8
identifier of 1–512 characters without NUL or surrogate code points. `H` is
exactly 64 lowercase hexadecimal digits. `P` is an exact built-in integer from
1 through 2^53−1; `N` includes zero. Booleans are not integers. `T` is canonical
UTC `YYYY-MM-DDTHH:MM:SS.ffffffZ`. Null is allowed only where specified.

`Path` contains 1–16 nonempty object-key strings, each at most 128 characters.
Paths traverse objects only, without array indexes, wildcards, expressions or
interpolation. `J` is JSON with exact built-in scalars and safe-integer numbers:
no floats, non-finite values, duplicate keys or invalid Unicode. Its maximum
depth is 32 and maximum node count is 100,000. Apply byte limits before parsing
and structural bounds before hashing. Reuse `contracts.canonical_json`; do not
introduce another canonicalizer.

`Artifact` means the existing closed artifact contract, with the same tenant and
application project as its containing record. Verify retained artifact bytes,
byte count and digest where bytes are required. These records contain no
credential values, SecretRef contents or bearer material.

## Immutable qualification

`CaseJiraQualification` has exactly:

```text
schema_version:1
kind:"case_jira_qualification"
qualification_id:H
qualification_digest:H
qualification_generation:P
tenant_id:I
application_project_id:I
deployment_id:I
environment_id:I
configuration_digest:H
release_manifest_digest:H
recovery_generation:I
destination:Destination
execution:Execution
scope:Scope
capability:Capability
verification_id:I
verification_artifact:Artifact
publisher_registration_id:I
publisher_registration_revision:P
observed_at:T
published_at:T
expires_at:T
```

`Destination` has exactly:

```text
destination_binding_id:I
service_binding_digest:H
integration_profile_id:I
integration_profile_digest:H
connection_id:I
connection_generation:P
authorization_generation:P
credential_generation:P
authentication_profile_id:I
authentication_profile_digest:H
identity_id:I
identity_generation:P
identity_intent_digest:H
scope_profile_id:I
capability_profile_id:I
residency:I
```

The first profile requires a project-owned active `CredentialConnection`, a
project-owned verified `IntegrationIdentity`, and a non-null promoted credential
generation. Unsupported credential modes remain unavailable; workload identity
cannot be represented by inventing a credential generation. Actual authentication
must satisfy the selected profile, approved resources/permissions and exact
destination/MCP target. Parsing these associations authenticates none of them.

`Execution` has exactly:

```text
action_template_id:I
action_template_digest:H
mcp_server_id:I
mcp_server_digest:H
protocol_revision:I
tool_schema_digest:H
create_tool_id:I
create_tool_digest:H
readback_tool_id:I
readback_tool_digest:H
create_input_schema_digest:H
create_output_schema_digest:H
readback_input_schema_digest:H
readback_output_schema_digest:H
writer_route_id:I
readback_adapter_id:I
```

Record digests hash complete canonical records. Schema digests hash exact
retained artifact bytes, matching `ToolDefinition`; these conventions are
distinct. `Scope` and `Capability` have exactly:

```text
Scope:
  generation:P
  digest:H
  site_id:I
  project_id:I
  issue_type_id:I
Capability:
  generation:P
  digest:H
  create_static_arguments:J-object
  readback_static_arguments:J-object
  mapping:Mapping
  limits:Limits
  cost:Cost
```

`Mapping` has exactly:

```text
create_site_path:Path
create_project_path:Path
create_issue_type_path:Path
create_summary_path:Path
create_correlation_path:Path
create_result_issue_id_path:Path
readback_correlation_argument_path:Path
readback_items_path:Path
readback_total_count_path:Path
readback_next_cursor_path:Path
item_issue_id_path:Path
item_site_path:Path
item_project_path:Path
item_issue_type_path:Path
item_summary_path:Path
item_correlation_path:Path
reviewed_fields:[{create_path:Path,item_path:Path}]
```

There are 0–100 reviewed-field mappings. Static create arguments contain exact
site, project and issue-type values at their paths, plus reviewed constant
required-field values. Summary and correlation leaves are absent and their
parent objects already exist. Those insertion paths cannot collide with or
contain another mapped create path. Insert exactly `"Case " + case_id` and the
lowercase operation ID; never read or summarize the seed message. Refuse arguments
that fail the exact qualified input schema, including length limits.

Readback arguments have an absent correlation leaf with an existing parent.
Insert the same operation ID. This profile admits no query-language template,
string substitution, REST fallback or second property write. Qualification must
demonstrate that create persists correlation atomically with issue creation;
the mapping declaration is not that proof.

Every reviewed persisted static field is mapped to its authoritative readback
location and compared by exact canonical value. Scope, summary and correlation
use their dedicated mappings. Successful readback requires exactly one item,
`total_count=1`, `next_cursor=null`, and exact equality for every mapped value.
Issue ID is a nonempty string and must match a usable create-response ID when
one was obtained. Zero/multiple items, incomplete coverage, malformed output or
disagreement remain unresolved and never authorize another create. This profile
has no definitive-rejection classifier; provider errors remain unknown.

`Limits` has exactly:

```text
create_calls:1
read_calls:P                         # at most 6
reconciliation_entries:P             # at most 3
create_timeout_seconds:P             # at most 20
read_entry_timeout_seconds:P         # at most 15
reconciliation_window_seconds:P      # at most 120
payload_bytes:P                      # at most 65536
observation_bytes:P                  # at most 262144
active_transports:P                  # 2 through 4
active_creates:P                     # at most 3 and less than active_transports
unresolved_actions:P                 # at most 64
submitted_creates_per_window:P       # at most 30
submission_window_seconds:60
reserved_tool_calls:7
reserved_model_calls:0
reserved_model_tokens:0
```

Other Case ceilings remain: 4-KiB request, 32-KiB operation metadata, 16-KiB
service intent/receipt, 2-MiB stored input and 4-MiB admission working set.
Narrower allowances never replenish on retry. Reservation remains seven tool
calls even when qualification narrows actual reads. `Cost` has exactly:

```text
kind:"zero_cost" | "bounded_cost"
worst_case_cost_microunits:N
pricing_artifact:Artifact
```

Zero cost requires zero plus explicit evidence. Bounded cost requires a positive
amount covering one create and six reads under pinned provider/pricing terms.
Unknown cost is unavailable; the effective ceiling must also satisfy policy.

Qualification identity hashes canonical
`{schema_version:1,kind:"case_jira_qualification_id",tenant_id,
application_project_id,deployment_id,environment_id,destination_binding_id}`.
`scope.digest` hashes the scope excluding only `digest`; `capability.digest`
hashes capability excluding only `digest`. `qualification_digest` hashes the
qualification excluding only `qualification_digest`.

The complete qualification is at most 256 KiB. Require
`observed_at <= published_at < expires_at`; expiry cannot exceed authenticated
evidence, connection, identity-review or publication bounds. It attaches to an
already identified configuration; its bytes are excluded from that
configuration's digest preimage.

## Separately owned current head

`CaseJiraQualificationHead` has exactly:

```text
schema_version:1
kind:"case_jira_qualification_head"
tenant_id:I
application_project_id:I
deployment_id:I
environment_id:I
destination_binding_id:I
revision:P
recovery_generation:I
scope_generation:P
scope_digest:H
capability_generation:P
capability_digest:H
qualification_generation:P
qualification_id:H|null
qualification_digest:H|null
updated_at:T
```

The nullable qualification fields are both null or both populated. The protected
configuration/destination qualification publication owner owns this head and its
immutable snapshots. These are selected records, not existing implemented tables.
The owner independently advances scope/capability generations when their canonical
contents change; neither is copied from connection generation. Qualification
generation advances for a new observation/publication. Every head replacement
uses exact revision CAS and increments revision once. Invalidation clears the
qualification reference, preserving history and counters; recovery resets none.

A genuine publisher authenticates the approved trial, independent evidence,
current configuration, destination, credential/identity custody and observations.
Failed/interrupted trials remain separate. Current consumers compare the live
head to the complete retained qualification under their selected locks. Neither
a parsed snapshot nor a caller-supplied head establishes currentness.

## Preparation and committed operation

Reuse `cases.initial_original.InitialCreateOriginal` directly. The pure interface
is `prepare_case_jira(original: InitialCreateOriginal, inputs:
CaseJiraPreparationInput) -> CaseJiraCandidate`. It does not fetch, publish, reserve
or authorize an effect. The internal preparation input has exactly:

```text
qualification:CaseJiraQualification
qualification_head:CaseJiraQualificationHead
deployment_profile:DeploymentProfile
registry_bundle:RegistryBundle
connection:CredentialConnection
identity:IntegrationIdentity
authority:CaseJiraAuthoritySnapshot
schemas:{create_input:SchemaDocument,create_output:SchemaDocument,
         readback_input:SchemaDocument,readback_output:SchemaDocument}
now:T
generation_deadline:T
```

Each `SchemaDocument` has exactly `artifact:Artifact, raw_bytes:bytes`, at most
256 KiB. Verify actual byte count/digest before parsing. Schema resolution is
local and closed; unavailable external references refuse without network access.
Existing profile/registry types retain their own schemas and numeric rules.

`CaseJiraAuthoritySnapshot` has exactly:

```text
principal_id:I
principal_authorization_revision:N
tenant_authorization_revision:N
project_authorization_revision:N
audience_id:I
audience_digest:H
source_binding_id:I|null
source_binding_revision:P|null
source_binding_digest:H|null
principal_grant_digest:H|null
audience_grant_digest:H|null
source_expires_at:T|null
c10_head_digest:H
c10_observation_digest:H
policy_id:I
policy_digest:H
producer_registration_id:I
producer_registration_revision:P
producer_enrollment_digest:H
producer_enrollment_expires_at:T
recovery_generation:I
cancellation_generation:N
effect_admission_generation:N
```

The six nullable source fields are either all null for source-free input or all
populated. Current protected source/audience and producer-enrollment owners supply
these observations, including the actual enrollment expiry. No session hash or
session expiry appears. Pure comparisons authenticate no supplied authority.
The protected current C10 configuration/registration owner supplies `policy_id`
and `policy_digest` from the same authenticated observation as the C10 head.
Resolve exactly that policy in the supplied current registry. The historical
initial-Case policy and a sole registry entry cannot substitute for these pins.

Derive operation identity before building arguments as SHA256 of canonical
`{schema_version:1,kind:"case_jira_operation_id",tenant_id,
application_project_id,case_id,generation:1,workflow_binding_id,
transition_sequence:1,operation:"jira_create"}`. Exclude retry identity,
timestamps, qualifications, policy, payload and credentials. Publication enforces
both `(tenant,project,binding,transition,operation)` and
`(tenant,project,case,operation)` uniqueness. Reopening a generation cannot create
a second issue.

`CaseJiraPayload` has exactly:

```text
schema_version:1
kind:"case_jira_payload"
operation_id:H
create_arguments:J-object
readback_arguments:J-object
```

The complete canonical payload is at most 64 KiB and also satisfies any narrower
qualification bound. Its digest hashes the complete document. Its manifest ID
hashes canonical `{schema_version:1,kind:"case_jira_payload_id",operation_id}`.
C13 owns this immutable manifest; C15 resolves it without rebuilding arguments.

`CaseJiraOperationBinding` has exactly:

```text
schema_version:1
owner_kind:"case_jira"
operation:"jira_create"
operation_id:H
tenant_id:I
application_project_id:I
case_id:I
generation:1
workflow_binding_id:I
command_id:I
transition_sequence:1
input_digest:H
decision_digest:H
receipt_digest:H
projection_digest:H
event_digest:H
policy_id:I
policy_digest:H
action_template_id:I
action_template_digest:H
qualification_id:H
qualification_generation:P
qualification_digest:H
destination_binding_id:I
payload_manifest_id:H
payload_digest:H
authority:CaseJiraAuthoritySnapshot
expires_at:T
```

Original digests come from the historical reader, never reconstructed caller
declarations. Expiry is the earliest generation deadline, qualification expiry,
non-null connection expiry, identity `review_due_at`, applicable source expiry
and retained producer-enrollment expiry. It must be later than preparation time
and stays fixed; a retry adds no time. The expired initial human command deadline
does not become the later service deadline.

`CaseJiraCandidate` is exactly `{binding:CaseJiraOperationBinding,
binding_digest:H,payload:CaseJiraPayload}`; binding digest hashes the complete
canonical binding. Only the committing C13 owner produces `CaseJiraOperation`:

```text
schema_version:1
kind:"case_jira_operation"
binding:CaseJiraOperationBinding
binding_digest:H
committed_at:T
operation_digest:H
```

Operation digest hashes the operation excluding only `operation_digest`.
The complete committed operation is at most 32 KiB. This is an acyclic chain:
identity, arguments/payload, binding, committed operation. Preparation requires
no committed timestamp or pre-existing operation.

## Eligibility, replay and proof limits

Apply the exact policy/template/destination associations and prohibitions in
the Case service contract. The pure result establishes only internal eligibility
of supplied records. C13 authenticates current TLS, publication, qualification,
source/audience and fences before preparation and again before commit. Current
denial/cancellation precedes historical lookup. Replay reauthorizes first, then
compares the complete canonical candidate binding with the saved binding.
Equality returns the original committed result; any semantic difference conflicts.
Never regenerate `committed_at`, renew expiry or retarget payload during replay.
Changed authority revisions do not silently refresh an existing operation.
C15 retains its single authorization/reservation/action ledger.

Required source controls cover closed fields/types/bounds, Boolean integers,
Unicode, every generation/digest join, mapping collisions/overwrites, exact schema
bytes, absent external resolution, complete readback matching/ambiguity, cost
evidence and narrower limits. Include golden acyclic digest vectors, retry/payload
independence of identity, conflicting policy/destination/qualification/payload
under one identity, expired original-session irrelevance, and separation of
candidate, committed record and current authority.

Source parsers and fixtures do not qualify a real provider's atomic correlation,
the publication owner, current-head production, C10, installed worker application
or C13 commit. Each requires its actual owner and independently verified evidence.
