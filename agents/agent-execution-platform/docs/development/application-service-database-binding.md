# Application service database binding

`DeploymentProfile.spec.application_service_database_binding` is required in the
current profile. It declares four independent SQL logins for Case Jira
preparation, effect control, the dedicated initial Case writer and Case command
control. The original
`DomainDatabaseBinding` remains unchanged; its canonical application value is
pinned by SHA-256.

The closed `ApplicationServiceDatabaseBinding` contains `schema_version: 1`,
`deployment_id`, `environment_id`, `database_name: application_db` and
`domain_binding_sha256`. Each fixed prefix, `case_jira_producer`, `effect_control`,
`case_initial_writer` and `case_command_control`, has `_role`, `_secret_ref`,
`_database_access` and `_pool_limit`.
Access is exactly `[application_db]`. Pools are exact positive safe integers.
Role names use the existing lowercase PostgreSQL identifier grammar. Secret
references use the existing 1–512-character domain-binding strings and contain
no credential values.

All thirteen role names and ten secret-reference strings must be distinct.
Provisioning also reads all ten declared protected credential files and checks
actual secret separation. Files use the existing protected-file reader; credentials
remain operational material and are never returned by compilation or diagnostics.

## Validation and provisioning

The application validator is
`ai_support.db.application_service_binding.validate_binding`. The independent
deployment distribution exposes the matching validation contract in
`aep_deployment.application_service_storage`. Both require explicit expected
`deployment_id` and `environment_id`; neither derives the expected environment
from the supplied binding. The enclosing protected configuration or installation
owner must supply and authenticate that context.

Pure profile compilation checks structure, deployment correspondence with
`metadata.name`, the exact application-binding digest and aggregate pool capacity.
It cannot authenticate an environment or authorize provisioning and retains
`qualified_for_runtime: false`. Omitting the required field is an error; no
default identity or implicit activation is supplied.

`provision_application_service_roles(admin_url, bindings, service_binding,
credential_files, *, deployment_id, environment_id)` runs only against an already
provisioned dedicated cluster. It uses the existing domain-provisioning lock and
checks original database ownership, real credentials, cluster headroom and current
catalog state. It creates all four missing logins and their application `CONNECT`
grants in one transaction. Repeating the operation authenticates existing passwords
and preserves them. Unsafe existing state is rejected, never repaired or adopted.

All four logins are `NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION
NOBYPASSRLS`, with no role membership or role settings. They receive no database
`CREATE`, `TEMP`, lateral `CONNECT` or grant option. The provisioner grants no
schema, table, sequence or function privileges. Inspections include inherited
PUBLIC object access, column grants,
object ownership and declared default privileges. Built-in system catalogs and
functions retain PostgreSQL's ordinary behavior; this is not a restriction on
basic SQL expressions or system introspection.

The physical connection calculation includes all three existing domain pools,
all four service pools, migration connections and PostgreSQL's reserved connections,
leaving additional maintenance headroom. Profile capacity also includes all four
service pools and the explicitly declared critical reserve. The service logins
are not added to the general runtime pooler mapping and their credentials are not
distributed to workers.

## Evidence boundary

Local source tests use an exactly owned PostgreSQL fixture. The fixture creates
the original domains and synthetic protected credentials; the new product entry
point alone creates service logins. Separate observers inspect actual rights and
authentication. Negative controls deliberately alter fixture roles or ACLs and
prove refusal without repair. Cleanup follows the original resource owner.

This preparation changes no numbered migration, historical original, signed
configuration, installation catalog or FORCE RLS rule. It creates no application
tables, service functions, listeners or effects. New fixed owner functions and
their exact privileges, signed publication, current protected authority and full
installed-runtime qualification remain separate prerequisites. A matching binding
or successful local provisioning is not permission to dispatch an effect.

The [purpose credential guide](worker-purpose-credentials.md) describes the
separate workload preparation boundary. The [installation custody guide](domain-installation-custody.md)
owns original database/schema evidence. Neither that custody nor an accepted
local binding supplies the unfinished service functions or effect authorization.

The current `ActionTemplate.approval_requirement` also accepts `service_policy`
as a structural value for the separate [Case service contract](case-service-contracts.md).
`ActionProposal` and `ActionView` do not accept it. Public-web research continues
to require exact `task_scope`; the new value gives no Task or Run authority and
has no implicit default.
