# Signed project-model publication mapping

`configuration_project_models.py` owns the bounded declaration used to place an
immutable project-model candidate in a whole signed configuration. The optional
`DeploymentProfile.spec.project_model_publications` collection is nonempty when
present, contains at most 256 mappings, and has one canonical entry per scoped
configuration. Each entry is at most 64 KiB; the whole canonical payload remains
bounded to 1 MiB. Absence publishes no project model and leaves static model
profiles unchanged.

Entries use the existing `canonical_json` implementation. The deterministic
`publication_id` hashes the complete entry excluding that ID. The project
`candidate_digest` continues to hash its original settings and source pins. It
is distinct from the signed whole-payload digest and the review-intent digest.
Canonical ordering is tenant, project, environment, then configuration ID.
Strict integer and identity checks reject coercion, NUL and surrogate text.
The initial profile is a project-owned self-hosted Responses target using
`auth_profile=none`, without credential generation or connection grants.

## Readers and compiler

`parse_project_model_publications(raw_payload=...)` returns immutable bounded
entry bytes and selectors. `mapping_for_publication(raw_authenticated_payload,
publication_id=...)` performs exact lookup. Neither function authenticates its
input, checks current database authority, or establishes model qualification.
The existing configuration-source and assembly policy paths share declaration
checks. The authenticated reference facade additionally joins the exact model,
service and authentication profile, wire revision and environment.

The private `_compile_project_model_publication` consumes original project and
connection revisions, original base profile and draft approvals, target payload,
registry and qualification bytes. It reuses the qualification owner's closed
decoder and the existing draft candidate/source-pin formulas. Q's configuration
and release digests must also equal original B's digests; an internally consistent
rehashed grant/completion chain cannot replace that join. It does not replace
C's original base-profile pin with the later publication digest, insert Q into the
static profile, or permit changed execution inputs through equivalent-looking
hashes. The returned qualification cutoff is the original finite cutoff; it is
not renewable by compilation or retry.

The protected publication owner must itself invoke the real immutable-row and
qualification readers before compilation. Supplied Q bytes, a successful status,
matching hashes, or a constructed result object provide no authority. New or
changed mappings require the original qualification window and current scope,
permission, recovery and revocation checks again after waits at final commit.
The actual current-head owner may carry an exact unchanged active mapping forward
under the selected contract; the compiler accepts no carryover flag. Whole-P
verification, real P-bound gateway loading, complete affected-set checks and
atomic activation remain separate owner responsibilities.

## Verification boundary

Focused tests exercise strict shapes, canonical IDs and order, source and target
joins, byte limits, and the existing compilation/reference entry points using
explicitly synthetic declarations. Such fixtures establish comparison behavior,
not qualification, grants, reservations, current C10 authority or activation.
The qualification decoder and authenticated reader are separate implementation
inputs. No public route, database migration, runtime grant, provider call or
credential effect is introduced by this mapping module.
