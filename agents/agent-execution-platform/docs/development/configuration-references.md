# Release-bound configuration reference declarations

`configuration_artifacts.verify_configuration_references` consumes the original
configuration/release signature inputs accepted by `verify_and_assemble_configuration`,
plus immutable `raw_registry` and `raw_permission_catalog` bytes and the required
concrete `artifact_bytes_by_id` dictionary. It runs the same independent verification and
assembly owner, then the private pure `configuration_references` checker. Registry
validation and assembly use one captured canonical schema. Callers cannot supply a
schema override, preconstructed verified record or verification flag.

The registry must be canonical `RegistryBundle` version 2 JSON, at most 1 MiB.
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

Every nonempty workload-identity inventory rejects as unresolved adapter authority,
including an unused schema-valid declaration. The current contracts supply no
authenticated adapter catalog, configuration carrier/schema closure, evidence
resolver or consumer-purpose authority mapping. Plausible names, issuer URIs,
profile digests and evidence IDs cannot substitute for those owners. Empty inventory
without selectors records exclusion only. The guard returns no authority object,
reads no credentials or adapter payloads and performs no provider or token operation.
Positive workload-identity qualification, WI-01/WI-05 and SLICE013 remain open;
provider-specific WI-08 evidence applies only to a selected Nebius profile.

The result contains the assembly and immutable, sorted reference observations
under scope `model-wire-mcp-artifact-access-and-workload-identity-declaration-guard`, with
`qualified_for_runtime=false`. Private values are suppressed in representations.
It does not retrieve artifacts, qualify runtime
or provider behavior, establish complete configuration closure, compare current
bindings, traverse publisher/installer credentials, or authorize import/activation.
It cannot satisfy `dependency_closure_verified` in the import predicate.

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
