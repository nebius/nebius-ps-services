<!-- markdownlint-disable MD001 MD024 -->
<!-- maintain-project-specs:design:start schema=maintain-project-specs/design-v2 -->
# Project Design

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-001 reqs=REQ-001 status=ready delivery=verified priority=P0 version=3 -->
### FEAT-001: A prompt and its model from training to serving

#### Requirements Covered

- REQ-001: Independent conceptual textbook.

#### Context Evidence

Reading happens in a browser. Source editing and rebuilding are author tasks.
The entry route assumes familiarity with typing a question into a computer.

#### Design Details

Begin with text, tokens and model layers. Follow examples through data
preparation, learning, adaptation, distributed training and evaluation.
Trace one request through prefill and decoding. Group cache management,
generation, quantization, scheduling and production decisions by mechanism.
Use multimodal examples to identify which parts of the text workflow carry over.

#### Selected Option

Keep the full text in Markdown and embed each original diagram beside its
explanation in one HTML file. Use brief comprehension questions with answers
and a final worked decision. Group navigation by subject.

#### Alternatives Considered

Executable demonstrations require equipment and setup. A topic outline leaves
the learner to supply the reasoning. Worked examples support independent reading.

#### Implementation Boundaries

All instructional text, diagrams, local authoring tools, styles and metadata
belong to this package. Public primary references are optional reading.

#### Test-First Success Criteria

- TDD-001: Each lesson has an observable objective, causal explanation,
  contextual diagram, comprehension question with feedback and mental model.
- TDD-002: Moving the built HTML alone preserves the complete reading experience.

#### Validation Plan

Rebuild, compare exact output bytes, inspect representative browser layouts
and verify complete source and diagram inclusion.

#### Test Plan

Check navigation, keyboard focus, small-screen reflow, figure labels and
absence of network dependencies.

#### Evaluation Plan

Read all lessons twice. Verify mechanisms, assumptions and tradeoffs in the
technical pass. Check first-use definitions, grammar and clarity in the prose pass.

#### Rollout And Rollback

The local HTML is generated from the accompanying source. Rebuilding refreshes
the single artifact atomically. Distribution is a separate action.

#### Done Definition

The offline edition and its sources are complete, both reviews pass and the
publication review records the checks actually performed.

#### Implementation Evidence

The package contains 30 lessons in COURSE.md, 30 contextual SVGs, a glossary,
primary references, a local builder and the generated offline index.html.
All reader-facing assets are embedded in the HTML. The builder checks syllabus
subjects and lesson identities against the registered order and verifies
reader links and diagram label targets before replacing the previous edition.

#### Verification Evidence

Technical and editorial reviewers passed the revised text. An independent
source comparison matched the complete instruction and figures. The stale
check, structure and lint checks passed. Playwright opened the file alone
offline in headless Chrome at desktop and two phone widths and checked
keyboard navigation, answers, labels and reflow. PUBLICATION-REVIEW.md
identifies the artifact and records the scoped evidence.
Three course-owned build regression tests cover syllabus drift, undeclared
reading dependencies, and stale-output detection and recovery. Three offline
browser cases passed on the revised diagrams, with each isolated copy
requesting only its own HTML file.

<!-- /FEATURE: FEAT-001 -->
<!-- maintain-project-specs:design:end -->
<!-- markdownlint-enable MD001 MD024 -->
