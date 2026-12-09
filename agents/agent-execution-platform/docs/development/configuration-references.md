# Release-bound configuration reference declarations

The composed [agent-catalog source verifier](configuration-agent-catalog-sources.md)
adds exact installed catalog content joins while retaining this component's original
inputs and proof boundaries. It grants no compiled-catalog or activation authority.

`configuration_artifacts.verify_configuration_references` consumes the original
configuration/release signature inputs accepted by `verify_and_assemble_configuration`,
plus immutable `raw_registry` and `raw_permission_catalog` bytes and the required
concrete `artifact_bytes_by_id` dictionary. It runs the same independent verification and
assembly owner, then the private pure `configuration_references` checker. Registry
validation and assembly use one captured canonical schema. Callers cannot supply a
schema override, preconstructed verified record or verification flag.

The registry must be canonical `RegistryBundle` version 3 JSON, at most 1 MiB.
Duplicate members, noncanonical encodings and invalid schema records reject with
content-free errors. Exactly one manifest artifact must have catalog family
`policy:aep-policy` and a digest matching the complete registry bytes. That carrier
must be a first-party policy blob with HTTPS transport. Its actual `artifact_id`
is retained independently from the catalog family; locations are never fetched.

The complete-byte digest differs from `RegistryBundle.digest`: the latter hashes
the canonical object excluding only `digest` and `signature_ref`. The assembled
profile's `policy_bundle_digest` must equal this independently recomputed inner
digest. The outer release signature authenticates the full bytes. No independent
registry signature is verified, and `signature_ref` is never dereferenced.

Model profile IDs and all registry wire IDs must be unique, including unselected
wires. Every configured model resolves one wire contract with matching protocol
and provider revision. Selected request/event schema and execution-policy artifact
references must resolve by exact manifest artifact ID, match schema/policy kind,
use blob digest semantics and match their declared SHA256. An execution policy
cannot select the registry carrier itself. Unselected wire artifact references are
outside this check; their records still undergo registry schema/identity validation.

Every integration profile resolves its exact service-binding and explicit
authentication-profile IDs, requires the declared authentication mode to match,
and requires that binding in the authentication profile's destination allowlist.
These common checks include REST/SMTP and anonymous profiles; anonymous mode does
not remove the explicit authentication-profile reference. Service-binding existence
does not prove its purpose or current endpoint authority.

MCP integration profiles using `stdio` or `streamable_http` additionally resolve
exact server and tool IDs. Transport, protocol revision, supported authentication
mode and authentication target must agree. REST/SMTP profile IDs remain explicitly
in `unchecked_integration_profile_ids` and never enter `mcp_references`. Their
target, tool and connection semantics remain unqualified; these common joins do
not invent an SMTP service kind or establish provider/runtime authority.

Tool identities share the existing compiler's prevalidated policy: globally unique
IDs and unique names within each server namespace. Duplicate unselected integration,
service, server, authentication and tool identities also reject. Selected MCP tools
must belong to the selected server; mixed native/domain selections are unsupported.
`allowed_read_tools` must be duplicate-free and contain exactly selected passive-read
tool names. Active/effect tools are excluded from that allowlist and gain no effects
authority from this check.

Server configuration and tool input/output schemas resolve exact schema blobs.
Model-metadata and managed-stdio executable declarations resolve exact artifact IDs
and digests while recording their manifest kind and digest kind. No content format
or executable transport policy is inferred. Neither may select the registry carrier
itself. An OCI manifest digest does not authenticate its payload contents. Artifact
observations are deduplicated and sorted, and no artifact or server is accessed.

The checker does not recompute `tool_schema_digest`, whose aggregate serialization
is not defined. Source allowlists are not interpreted as authentication resources or
scope grants. Credential/identity generations, current denials, trusted routes,
action/policy admission, hosted qualification and publisher/installer protection
retain their authoritative owners.

Optional `DeploymentProfile.spec.artifact_access` resolves each mirror's exact
artifact ID against the authenticated manifest and each explicitly selected pull
credential ID against its declared credential definitions. Duplicate mirror artifact
IDs and credential IDs reject, including unused credential definitions. Absent access
settings yield no mirror observations; absent `pull_credential_id` selects no credential.
The existing schema validates selected and unused closed `SecretRef` metadata.

`mirror_references` contains sorted immutable tuples of artifact ID, original signed
digest, kind, digest kind, optional credential ID and optional SHA256 of canonical
SecretRef metadata. No replacement repository or raw reference metadata appears in
these observations; the complete profile digest binds both. The reference digest
hashes names and consumer metadata, never secret material. Repository formats,
credential purposes, namespace authority and current consumer rights are not inferred.
Installer-host acquisition credentials and Kubernetes image-pull Secrets retain their
separate owners. Mirrors do not change signed identities or qualify artifact contents.

Workload-identity declarations use the independently verified
`assembly.configuration.environment_id`, which already matches the signed desired
revision, trust policy and expected environment. The private checker requires unique
binding and service IDs across the complete inventories, matching environments,
exact service selectors and no mixed workload-identity/SecretRef selection. The
existing closed schema rejects malformed records before semantic checking.

RegistryBundle v3 requires explicit `workload_identity_adapters` and
`workload_identity_consumers` arrays. Each adapter profile has a canonical digest
over its complete row excluding `digest`, exact revision, schema artifact/digest,
consumer, destination kind, purpose, evidence IDs and release status. Only
`qualified` release statements support bindings; disabled/revoked/unknown profiles
reject. All binding declarations close, including those unused by a service.

The consumer catalog independently maps each unique service route tuple
(`kind`, `scope_profile_id`, `capability_profile_id`) to a consumer and purpose.
The route is resolved before comparing the selected identity binding. A site
`nebius-iam-v1` route requires `read`; it cannot select a provisioning identity
merely because the identity's own fields agree. These signed route declarations
do not authenticate an executing workload or application-project entitlement.

The facade requires `workload_identity_artifact_bytes_by_id`, a concrete dictionary
of immutable bytes. Supply exactly the selected configuration, schema and evidence
artifact IDs, or an empty dictionary when there are no bindings. Limits are 120
artifacts, 1 MiB per artifact, 16 MiB total, JSON depth 32 and 100,000 parsed nodes.
Configuration/evidence use the first-party HTTPS/blob `policy:aep-policy` family;
schemas use first-party HTTPS/blob `schema:aep-schema`. Actual canonical bytes and
signed manifest digests must agree. Registry self-reference and cross-role reuse
reject. The model content collection retains its separate limits.

Configuration schemas use a finite Draft 2020-12 subset: explicit types, closed
objects, bounded arrays/strings, scalar enum/const and numeric bounds. References,
regexes, formats, combinators and unknown keywords reject. Maximum schema depth
is 16; objects have at most 100 properties, arrays at most 1,000 elements, strings
at most 4,096 characters, and enums at most 64 scalar values. Enum/const strings
are at most 512 characters. Schema and configuration evaluation share a 2,000,000
work-unit budget across every binding, with cancellation checks. Payload values
are never logged or exposed in representations.

Evidence IDs resolve exact closed `WorkloadIdentityAdapterQualification` payloads
with matching profile ID/revision/digest, schema digest, consumer, destination and
purpose, plus `scope=adapter_contract` and `result=passed`. These authenticate the
release publisher's statements; they do not independently prove test execution,
current environment qualification, current generations/denials or provider access.
The frozen `workload_identity` result records digests and consuming edges with
`qualified_for_runtime=false`. Empty inventory records exclusion only. There is
no credential read, provider/token operation, grant, import or activation.
WI-01 runtime qualification, WI-05 containment and complete SLICE013 remain open.

The result contains the assembly and immutable, sorted reference observations
under scope `model-wire-mcp-artifact-access-and-workload-identity-declaration-guard`, with
`qualified_for_runtime=false`. Private values are suppressed in representations.
It does not retrieve artifacts, qualify runtime
or provider behavior, establish complete configuration closure, compare current
bindings, traverse publisher/installer credentials, or authorize import/activation.
It cannot satisfy `dependency_closure_verified` in the import predicate.

## Model service references

After all existing reference checks, every configured model's exact `binding_id`
must resolve in the same authenticated profile's service inventory. This includes
models without agent roles. Shared services are valid, and an empty model
inventory produces no model-service observations. IDs are compared exactly,
without aliases, case folding or whitespace normalization.

`ConfigurationReferences.model_service_references` is a required immutable tuple
of sorted `(model_profile_id, binding_id)` pairs. Existing complete-inventory
duplicate-service rejection retains its original owner and priority, as do wire,
artifact, integration, workload-identity, artifact-access and project-model
reference failures. A missing model service uses the content-free
`configuration_references_model_binding` reason. Original signature validation
and schema/input bounds remain unchanged; there is no extra resource or schema
read, public input, credential lookup or network operation.

This is reference integrity only. It does not infer a mapping from model protocol
or purpose to service kind, qualify an endpoint or credential, or confer current access or
runtime authority. The existing qualification flag remains false. Positive tests
explicitly declare their synthetic service; schema-only examples and historical
signed fixtures retain their original scope.

The selected nine-module regression corpus passed the same 1,255 ordered cases in
source and ordinary noneditable application-wheel environments, with 3,765 passed
setup/call/teardown outcomes in each, no skips or expected failures, and checked
origins for all 46 loaded package modules. Input bytes and the 95 installed
distribution records stayed stable. The wheel was rebuilt from its sdist; all 395
shipped package files matched the reviewed inputs except the exact generated
version commit-attribution field. Both original native signatures, correctly
re-signed invalid references and downstream composition were exercised. This
establishes component behavior, not full configuration or runtime qualification.

## Selected MCP schema content

`verify_configuration_mcp_schemas` requires every original reference-verifier
argument plus `raw_mcp_schema_bytes_by_artifact_id`. It captures that concrete
dictionary of immutable bytes before calling the original verifier exactly once.
Both original signatures and all existing reference and content checks must pass
before the new schema stage. The result retains the actual predecessor under
`references` and frozen content observations under `mcp_schemas`, with runtime
qualification fixed false.

The dictionary must contain exactly the artifact IDs selected by MCP servers'
`configuration_schema` and tools' `input_schema` and `output_schema` edges. Each
declaration must name a schema blob and match its signed lowercase SHA256. The
same ID is hashed and parsed once while every consuming edge remains visible;
identical bytes under distinct IDs count separately. Integration membership stays
separate from deduplicated server/tool edges, including integrations sharing the
same server and tools. Metadata and executable declarations require no payload
here. If either also names a schema artifact, only that artifact's schema use is
checked. No MCP selection, including REST/SMTP-only selection, requires an empty
map and preserves the predecessor's explicitly unchecked native integration IDs.

The shared private schema-content checker enforces at most 200 artifacts, 1 MiB
per artifact, 16 MiB total, strict JSON depth 32 and 100,000 parsed nodes across
distinct artifact IDs. IDs are exact nonempty UTF-8 strings of at most 512
characters without NUL. It checks canonical JSON and the same closed offline
Draft 2020-12 profile described below for model schemas: object roots, nested
boolean schemas and local schema-node references, with all unused definitions
inspected and no external references, IDs, anchors or cycles. The added stage
does no retrieval or instance validation. Cancellation remains observable before
capture, between verification stages, during content checking and before result
publication; diagnostics contain no supplied content.

Private graph validation preserves the original inventory limits: 30 integration
profiles, 100 selected tools per profile, 500 unique tools, 30 servers, 3,090
membership triples, 1,560 artifact declarations and 1,030 schema-consuming edges.
It rejects duplicate edges, missing selected owners or fields, foreign owners and
inconsistent declarations. Original schema and reference checks remain
authoritative for transport, deployment, authentication and tool selection;
for example, a selected MCP integration must still declare at least one tool.
The retained tuples do not expose every deployment property. This stage does not
derive an aggregate `tool_schema_digest`, qualify metadata or executables, check
configuration instances or responses, or establish current endpoint, credential,
effect or runtime authority.

Focused verification uses dedicated synthetic schema artifacts, leaving the
assembly's canonical schema artifact intact. Native cases compile source and
independently sign both original inputs. They cover hosted and managed servers,
anonymous authentication, shared artifacts and integrations, native-only and
empty selection, signed invalid content, unsigned substitutions, prior failures,
signature rejection, snapshot isolation, no added I/O and cancellation. These
component checks do not qualify a live MCP server or the whole configuration.

The same seven complete modules passed 674 ordered cases and 2,022
setup/call/teardown outcomes in both source and ordinary noneditable application
wheel environments, with no skips or expected failures. All 33 loaded package
module origins were checked; input bytes and 95 installed distribution records
stayed stable. The wheel rebuilt from its sdist contained 397 package files
matching the reviewed source except the exact generated version commit-attribution
field. The corpus includes the shared support-tool validator's regression cases.

## Installed human permission vocabulary

The required `raw_permission_catalog` is concrete immutable bytes, at most 1 MiB.
The facade captures the fixed packaged `DATA/human-access.json` once, with a
bounded read, before either original signature path. No caller-selected path,
packaged snapshot, registry-carrier ID or preverified result can replace it.
Missing, empty or oversized packaged content fails before verification with
content-free diagnostics.

After assembly, reference and model checks, the existing pure human-permission
checker receives that same assembled profile, authenticated manifest, captured
catalog and immutable registry-carrier ID. The supplied bytes must exactly equal
the captured bytes. The complete raw file SHA256, including formatting, must
match the profile's required human-access digest and exactly one distinct
first-party HTTPS/blob policy artifact in `policy:aep-policy`. This digest is
neither a canonical JSON digest nor a model/agent-role catalog digest.

The private frozen `human_permission_catalog` observation retains the artifact
ID, exact bytes and raw/captured digests, with content excluded from repr and
runtime qualification fixed false. This authenticates the declared installed
vocabulary; it does not prove current grants, a running server's loaded catalog,
complete dependency closure, import eligibility or activation authority.

## Selected model content

The facade also authenticates the exact selected request/event schemas, execution
policies and nested client-tool manifests. The supplied dictionary must contain
exactly their artifact IDs and immutable bytes: at most 120 artifacts, 1 MiB per
artifact, 16 MiB total, JSON depth 32 and 100,000 parsed value/container nodes
across distinct artifacts. Custom mappings/byte subclasses, duplicate JSON members,
malformed Unicode, nonfinite numbers and noncanonical JSON reject. IDs are distinct
nonempty strings bounded to 512 characters. No omitted-input compatibility path
or artifact fetcher exists.

Each consuming edge resolves the signed manifest's exact ID, expected kind, blob
digest and actual canonical bytes. Request/event schemas may share an artifact;
policies and manifests may each be shared between compatible consumers. Cross-role
reuse, inconsistent hashes and any policy/wire runtime mismatch reject. Every ID
is read, hashed and parsed once. Selected policies use the same captured
`ModelExecutionPolicy` schema as the assembly, with exact integer and fixed
provider/SDK settings. All four wire protocols remain supported; this is not the
Responses-only request-admission predicate.

Each policy names a distinct HTTPS/blob policy artifact in `policy:aep-policy` for
its client-tool manifest. It cannot name the registry carrier or its own policy.
The explicit content profile is an array of at most 128 distinct function names;
each entry has exactly `type`, `name`, `description`, `parameters`, and `strict`.
Names are 1–64 characters, descriptions at most 4096, parameters are schema objects,
and strict is an actual boolean. An empty manifest is valid. Existing request
consumer behavior is unchanged; these declarations grant no tool execution.

Request/event/parameter schemas use a closed Draft 2020-12 keyword profile. Root
`$schema` is absent or `https://json-schema.org/draft/2020-12/schema`, corresponding
to the distinct wire literal `json-schema-2020-12`. The checker validates the schema
and all local JSON-pointer references, including unused branches, through an
explicit in-memory registry without retrieval. Targets must be schema positions.
It rejects `$id` at every schema position, anchors, dynamic/external references,
unsupported/legacy keywords and cycles involving containment or reference edges.
Standard data annotations such as `const`, `enum`, `default` and `examples` remain
data; their embedded reference-like text is not interpreted as schema. No network,
filesystem resolution or schema-instance execution occurs.

`model_artifacts` retains only frozen exact bytes, hashes and sorted wire-to-role
edges under `authenticated-selected-model-artifact-content`, with
`qualified_for_runtime=false` and content-free representations. SDK closure hashes,
other artifact payloads, model/service/memory/role joins, provider-wire compatibility,
regex execution cost, current review authority and complete dependency closure
remain outside this result. Authentication of selected bytes does not authorize
import, activation or a model/tool grant.

Run focused tests with the existing development environment:

```sh
pytest tests/unit/test_configuration_references.py
AEP_COSIGN_EXECUTABLE=/protected/path/to/pinned-cosign \
  pytest tests/unit/test_configuration_assembly.py
```

Native cases compile actual YAML and independently sign configuration and release
bytes. Re-signed malformed graphs distinguish authentication success from reference
rejection; both signature chains and a single schema snapshot remain enforced.
MCP native cases also prove both server transports, anonymous authentication, explicit
native-profile exclusion and re-signed invalid references using the same schema
capture. These are source/local-native checks, separate from installed or deployed
proof.
Artifact-access cases cover credential-free and explicit credential selection,
duplicate identities, exact-ID substitutions and re-signed malformed joins through
the same original verification path.
Workload-identity cases cover empty exclusion, duplicate IDs, foreign environments,
dangling or mixed selectors and unresolved selected/unused declarations. Actual
re-signed facade cases retain both signature chains, one schema snapshot and exact
input digests; these declaration checks establish no runtime containment or provider
qualification.
See [configuration source](configuration-source.md),
[configuration provenance](configuration-provenance.md), and the
[canonical design](../design.md).
