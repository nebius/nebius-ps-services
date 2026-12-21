<!-- markdownlint-disable MD001 MD024 -->
<!-- maintain-project-specs:design:start schema=maintain-project-specs/design-v2 -->
# Project Design

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-001 reqs=REQ-001 status=ready delivery=verified priority=P0 version=4 -->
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
Compare the same causal example at training, prefill and decode. Connect a
worked weight and cache budget to scheduling. Use a counted input/output
heat map to test a workload-specific engine configuration against actual
arrivals. Explain hardware, kernels, servers and deployment in their owning
lessons, then transfer the reasoning to speech, embedding and diffusion jobs.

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

The 30 lessons compare the same prompt during training, prefill and decode.
The hardware and serving lessons work through an 80 GB device budget and a
100-request joint length distribution. Practice follows changes in cache
demand, traffic mix and answer quality. The public references document the
mechanisms and runtime choices. The renderer embeds 32 registered diagrams
in lesson order in one offline HTML file. It recognizes each figure in its own
Markdown paragraph and preserves image syntax inside code examples.

#### Verification Evidence

Separate technical and editorial reviews covered all lessons and checked the
corrected examples against their figures and exercises. An independent source
comparison matched the prose, glossary, references and all embedded SVGs.
The deterministic rebuild, freshness check, structure check and builder
regression tests passed. A regression test checks that a code example cannot
satisfy the requirement for a figure. Offline headless Chrome passed all three
viewport cases, including keyboard navigation, internal targets, diagram text bounds
and small-screen reflow. PUBLICATION-REVIEW.md identifies the checked artifact.

<!-- /FEATURE: FEAT-001 -->
<!-- maintain-project-specs:design:end -->
<!-- markdownlint-enable MD001 MD024 -->
