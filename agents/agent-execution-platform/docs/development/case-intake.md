# Private Case intake declarations

`ai_support.cases.contracts` implements the closed declaration parser and pure
deadline calculations from [Internal ticket-intake interfaces](../contracts/behavior/asa-aep-api-boundary.md#internal-ticket-intake-interfaces).
It does not install routes, write registrations or grants, start workflows, or
admit a Run. Parsing provides no activation or current-authority capability.

## Settings and scope

Call `load_case_intake_settings(raw, deployment_profile, environment_id)` with
the already decoded protected JSON object. The outer file reader must use the
existing `strict_json` boundary so duplicate JSON members cannot be discarded.
`None` returns `None` and leaves new intake disabled. Configured settings require
exactly `schema_version=1` and 1–100 registrations; an empty list is invalid.

Each registration is a frozen record. The settings retain a tuple of records,
the canonical profile digest and the selected deployment deadline ceiling.
No caller dictionary is retained. Scope joins use the full validated
DeploymentProfile's physical `metadata.name` and the explicit environment in
`spec.configuration_repositories`. The API Settings' deployment/release identity
is not a substitute. Configuration and release digests must match the profile.
Tenant/project scope keys and tenant/registration identities are unique. All
registrations use the same logical Temporal namespace for the selected environment;
the Kubernetes namespace is a separate field in the DeploymentProfile.

The destination constants remain `CaseWorkflow` and `support-control`. Unknown
fields, integer coercion, invalid Unicode, unsafe integer values and control
reserves equal to or exceeding the corresponding total are rejected.

## Deadlines and source pins

`case_deadlines(settings, registration, policy, admitted_at, hard_deadline=None)`
requires the exact selected policy identity and digest. It takes UTC instants,
reads no clock, and returns frozen absolute generation/start deadlines. The
generation duration uses the smaller deployment/policy ceiling and an optional
earlier hard deadline. Start expiry is clipped to that generation deadline.
Unsupported arithmetic rejects. Persist the result once; retry, claim renewal
and Continue-As-New cannot call this helper with a new admission time to renew it.
Human, command and source expiry remain independent owner checks.

`load_case_source_binding(raw, registration, source_profile, policy)` supports
both a complete source binding and explicit absence. Absent binding requires an
absent source profile; the current audience owner will separately resolve the
registration's `intake_audience_id`. A present binding validates the complete
ExternalEvidenceReference and SourceProfile, exact tenant/project/profile digest
joins and membership in the selected policy's allowed source profiles.
The reference is retained as immutable canonical bytes; `source_reference` returns
a detached dictionary. Revoked records remain parseable for inspection and
history; successful parsing never establishes current validity. Application and
external source epochs retain their respective owner identities.

## Remaining owners and verification

C-10 still owns approved configuration, exact release/build qualification and
current registration publication. Application identity/source owners still own
entitlement, output-audience rights, freshness, recovery and revocation checks.
C-13 owns atomic ticket/message/journal/start-intent admission; C-14/C-16 own
delivery and deterministic workflow transitions. No boolean or reusable token in
this module substitutes for those owners. Both source-present and source-absent
intake remain required for the subsequent API/database vertical.

Focused tests in `tests/unit/test_case_intake_contracts.py` cover closed shapes,
Unicode and numeric boundaries, inventory uniqueness, physical deployment scope,
declared selection joins, detached immutable values, absolute deadline clipping,
UTC/overflow rejection and source/reference isolation. These are declaration-level
checks; they do not qualify current authority, persistence, Temporal or execution.
