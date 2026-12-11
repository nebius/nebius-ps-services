# Agent and workspace authoring contracts

Canonical contracts describe the agent start request, admission and receipt;
saved tool-setup context, write and record; exact installation reference; workspace
capability-selection update; and immutable capability binding. The existing
generated frontend runtime schema includes the currently selected authoring and
workspace definitions. OpenAPI routes, generator inventory, permissions, server
behavior and contract identity are unchanged by these regression checks.

The focused regression suite passes all 136 original authoring schema examples
through the product's `ContractRegistry`. Nineteen explicit authoring boundaries
must retain both accepted and rejected examples and closed object shapes. The
canonical, packaged backend and deployment schemas must agree exactly. Ten
explicit currently generated frontend boundaries must match those definitions;
the frontend runs their applicable examples through Ajv without coercion,
default insertion or property removal. Neither validator may mutate its input.

The start, admission, tool-setup and selection-write declarations retain tenant
and project paths, their canonical request type, required idempotency/CSRF/contract
headers and the existing operation permission owner. These are declaration checks,
not executed start/setup commands or authorization decisions. Format checking is
explicit in the Python owner; see the current
[jsonschema validation documentation](https://python-jsonschema.readthedocs.io/en/stable/validate/).

Focused verification on the changed source passes 178 Python cases, including
the 136 original examples, and 25 frontend authoring cases. Four separate native
HTTPS/PostgreSQL draft controls pass: immutable save/replay, concurrent creation
and revision CAS, exact revision-type rejection before admission/replay, and
malformed settings/mutation guards without writes. Their identity and grants are
declared fixture setup. Native observations cover existing draft operations, not
the future start/setup or attachment transactions.

This is scoped S019/W-01-C-WT contract evidence. The design validator's synthetic
tool-setup receipts and workspace joins remain distinct from database atomicity,
agent execution, workspace allocation, package installation and qualified model
routing. Full WT-01/03/04/06/16 runtime acceptance and dependent program gates
remain open.

The later [saved tool-setup API](agent-tool-setup.md) adds original context
transactions and native storage tests. That separate implementation does not
change the proof boundary of these contract regression checks.
