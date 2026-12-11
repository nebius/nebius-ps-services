# Original-bound protected local operators

`original_local_operators` authenticates retained installation originals and
borrows the original local binding key for one protected operator action.
It preserves the original profile and recovery generation through prepare,
confirm, reconcile, abandon, status, replacement and disable operations.
A diagnostic installation observation or an enrollment identifier is not an
admission credential. Public login and runtime authentication integration remain
separate work.

## Operation ownership

Enter original-key custody before original lineage acquires its reservation
witness. Both use the caller's fixed deadline, at most 420 seconds. Each SQL
transaction and external factor request refreshes the actual key and original
lineage before proceeding. Final local checks precede disclosure. These checks
detect drift; they do not atomically fence a later commit, request or file write.
Admission retains that fixed operation deadline. The separate three-second
Secret I/O budget starts after admission at the actual request hook and covers
response headers and the bounded body; slow admission cannot consume that budget.

A fixed child executes one of twelve closed SQL actions. It verifies captured
TLS/SCRAM transport, binary libpq18, authenticated schema checksums and catalog
predicates, then locks the platform and checks its exact original anchor and
journal pin. No initialization, schema repair, arbitrary SQL or caller-selected
connection string is exposed. No SQL lock spans Secret I/O or Argon work.
The HMAC key stays in the parent handle. Transient verifier/seed data crosses
only protected anonymous descriptors; child stdout contains nonsecret status.

SQL, HTTP and Argon work retain their actual cleanup owners. A cancelled Argon
waiter does not stop its underlying future, including when another borrower
shares the pool. Uncertain cleanup withholds success and retains its concrete
owner even when the key deadline expires during exit. The CLI finishes cleanup
before exiting and preserves cancellation. Releasing references is not memory
zeroization or hostile-process isolation.

## File-only CLI

Use `python -m ai_support.local_operators ACTION` with
`--installation-inputs-file` and `--command-file`. Enrollment has no initialize,
raw-key or database-URL override. Journal subcommands retain their separate
protected input interface described in [local operators](local-operators.md).

The input manifest uses `format: aep.original-local-operators-inputs.v1` and
exactly these other fields:

| Field | Contents |
| --- | --- |
| `environment_root` | Absolute path to independently retained original authority and locators |
| `private_directory` | Empty owned private workspace retained until cleanup finishes |
| `runtime` | Exact `api_origin`, `namespace`, `ca_file`, `token_file` references |
| `original_inputs` | Exact `InstallationOriginalInputs` fields; byte fields name protected files |
| `selection` | Exact `ProductPreviewSelection`; byte values name protected files |
| `review_inputs` | Exact `InstallationReviewInputs`; byte fields, including the credential, name protected files |
| `verifier` | Pinned `cosign_path` and `cosign_sha256` |
| `witness` | `binding_file`, `ca_file`, `ca_sha256` for the independent witness |
| `expires_at` | UTC `YYYY-MM-DDTHH:MM:SSZ`, within the fixed 420-second lifetime |

Carrier maps use arrays of unique two-element pairs. Historical manifest inputs
use their exact four byte-file fields. Artifact/evidence roots remain absolute
paths and their maps retain exact relative paths. The witness binding file has
all `ObjectStoreBinding` fields, including nullable `session_token` and
`ca_bundle`; `ca_bundle` must be null because trust comes from the separately
captured CA bytes. There is no supplied verified flag, transport or module.

The manifest is bounded to 1 MiB. Protected byte inputs are bounded separately;
preview values retain their existing larger bound. Action and factor files are
at most 16 KiB. Files must be owned regular files with one link, no group/other
permissions and no symlink component. Secrets remain in their protected runtime
files and are never argv values, documentation examples or ordinary output.

| Action | Exact command fields | Factor/output files |
| --- | --- | --- |
| `prepare` | `username`, `operator_id`, `expected_revision` | Existing password-only `--factor-file`; new exclusive `--output-file` |
| `confirm` | `enrollment_id`, `expected_revision` | New `--factor-file`, supplied after readiness |
| `reconcile`, `abandon`, `status` | `enrollment_id` | None |
| `disable` | `operator_id`, `expected_revision` | None |

For a new account, prepare uses null operator/revision fields. Replacement names
the existing account and its current revision. It preserves the previous usable
enrollment until confirmation commits.

For confirmation, select a new absent factor-file path. The CLI authenticates
originals, rechecks absence and prints `Ready for protected confirmation factors.`
to stderr. Only then create the protected file with `password`, current `totp`
and `confirmation_nonce`. This prevents authentication latency from consuming
the code's useful lifetime. Existing confirmation files are rejected. Waiting
shares the original deadline and refreshes custody; it holds no SQL lock or
confirmation-attempt reservation. The TOTP window is unchanged. Library callers
likewise obtain a current code after entering the authenticated context.

## Durable effects and bootstrap retirement

Only initial prepare reads the bootstrap Secret. PostgreSQL time enforces its
expiry and the enrollment deadline. The original key and profile provenance
remain independent of bootstrap Secret removal. Editing the current profile does
not rebind historical records; configuration and recovery succession require
their own selected workflows.

Prepare commits an unknown-custody state before its one Secret POST. It commits
the disclosure claim before exclusive output. Lost acknowledgments, cancellation
and late failures never refund bootstrap, resend creation or permit redisclosure.
GET-only reconcile can recover custody only from the unknown state, not recovery
codes or the output nonce. A custodied enrollment cannot be reconciled again or
redisclosed; status provides its consumed-claim readback.

Confirmation reserves capacity before Argon, then rechecks account/revision,
current enrollment, original Secret UID, seed binding and SQL-clock TOTP counter
inside its final transaction. A failed factor settles and commits before denial
reaches the parent. Known no-start refusal can settle the exact pending attempt;
cancelled or uncertain started work remains charged. Replacement and disabling
preserve session revocation, last-enabled-account protection and audit/outbox.

## Evidence boundary

Component tests use an explicitly named test-only adapter and fixture-created
anchors to exercise the canonical algorithms. They cannot prove original
admission. Native tests use genuinely produced original reservation, schema,
anchor and journal pin, independent SQL/resource observation and declared
custodian inputs. Coverage includes actual CLI enrollment and journal publication,
additional/replacement/disable after bootstrap removal, denied factors, lost
replies, original and transaction-local drift, late disclosure failures, and
actual SQL/Argon cancellation with retained cleanup ownership.

The verified native inventories contain 32 source and 37 installed-wheel cases.
Each initial run passed 17 cases before a test-oracle failure; corrected fresh
replays pass the remaining 15 and 20 cases. Exact disjoint case identities,
unchanged product inputs, import origins, package bytes and independent resource
cleanup were checked. These are combined frozen partitions; earlier failed runs
remain retained. All 276 focused unit and 93 source component cases also pass.
The ordinary package smoke passes.

Local peers and signed fixture payloads do not qualify live Kubernetes or a
released payload. This contribution does not qualify runtime authentication,
public opening, cloud provisioning, independent recovery or the complete
installation slice.
