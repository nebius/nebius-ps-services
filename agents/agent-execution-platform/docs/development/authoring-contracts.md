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
canonical, packaged backend and deployment schemas must agree exactly. The
backend checks the exact set of 14 generated browser definitions, including
the tool installation reference, setup context, write and record. Each must
match its canonical definition. The frontend runs the applicable examples
through Ajv without coercion, default insertion or property removal. Neither
validator may mutate its input.

The start, admission, tool-setup and selection-write declarations retain tenant
and project paths, their canonical request type, required idempotency/CSRF/contract
headers and the existing operation permission owner. These are declaration checks,
not executed start/setup commands or authorization decisions. Format checking is
explicit in the Python owner; see the current
[jsonschema validation documentation](https://python-jsonschema.readthedocs.io/en/stable/validate/).

The current authoring suites pass 142 Python checks, including all 136
original examples, and 33 frontend checks. The earlier native HTTPS/PostgreSQL
trial covered four draft controls including immutable save/replay, concurrent creation
and revision CAS, exact revision-type rejection before admission/replay, and
malformed settings/mutation guards without writes. The current draft fixture
checks the ordinary Application ledger through version 71 and observes the two
empty invocation tables created by version 68. It issues no additional table
creation or observer grant. In the current trial, project creation failed before
draft operations. The earlier replay and concurrency results apply only to
their original candidate.

This is scoped S019/W-01-C-WT contract evidence. The design validator's synthetic
tool-setup receipts and workspace joins remain distinct from database atomicity,
agent execution, workspace allocation, package installation and qualified model
routing. Full WT-01/03/04/06/16 runtime acceptance and dependent program gates
remain open.

The later [saved tool-setup API](agent-tool-setup.md) adds original context
transactions and native storage tests. That separate implementation does not
change the proof boundary of these contract regression checks.
