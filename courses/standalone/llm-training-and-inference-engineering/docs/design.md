<!-- markdownlint-disable MD001 MD024 -->
<!-- maintain-project-specs:design:start schema=maintain-project-specs/design-v2 -->
# Project Design

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-001 reqs=REQ-001 status=ready delivery=verified priority=P0 version=16 -->
### FEAT-001: A prompt and its model from training to serving

#### Requirements Covered

- REQ-001: Independent conceptual textbook.

#### Context Evidence

Reading happens in a browser. Source editing and rebuilding are author tasks.
The audience knows AI terminology and may enter by topic. A first reading
follows one prompt through training and serving without requiring setup.

#### Design Details

Introduce the tokenizer with a small example vocabulary. Follow the same prompt
through token IDs and embedding lookup, then use the model’s next-token scores
to illustrate selection and conversion of a generated token ID back to text.
Continue with model layers. Follow examples through data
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
explanation in one HTML file. Use concrete examples to identify the input, operation, state and result.
Distinguish a common implementation from an architectural requirement, and
label hypothetical measurements. Use brief comprehension questions with answers
and a final worked decision. Group navigation by subject. Display one course
title above a short reader-facing introduction drawn from the learning mission.
Place both before “Start here” and let the heading reflow on narrow screens.
In Lesson 1, show the app supplying the latest board entry and the model
answering from it. Use a departure time and a boarding rule to illustrate how
the same model can also derive an answer during inference.
Use one station notice to compare tasks that reuse a foundation model with
the single job a task-specific model learns to do. Distinguish the
field of training from the range of tasks. Ask readers to decide what they
can infer about the model when an app uses it for just one job.
Use one sentence with a bold focal concept for each Objective. Derive local
topic links from the subject headings, keeping the numbered lesson anchors
in the main contents. Group navigation by the same ranges as the syllabus.
Compare visible emphasis and wording after Markdown rendering, allowing
ordinary line wrapping. Reject missing, extra or mismatched objectives.

Within each lesson use a sequence of named topics. Define each topic first.
Place worked reasoning and registered illustrations inside the explanation.
Use the query at a single position to trace attention over earlier positions
and show why later steps reuse keys and values. Distinguish inference modes,
model purpose, domain and weight updates before discussing serving choices.
Close every topic with a Quiz about a changed input or engineering decision,
a native disclosure containing the answer and rationale, then brief Tips.
Derive the heading, anchor and link from one source. Validate the sequence,
diagram placement and destinations before replacing the offline artifact.
Check each figure against its registered topic as well as the lesson and
reading order. An explanation can stand on its own without a diagram.
Read structural markers from Markdown blocks so examples remain literal.
Check for visible teaching, question, answer and tip text after parsing.

#### Alternatives Considered

Executable demonstrations require equipment and setup. A topic outline leaves
the learner to supply the reasoning. Worked examples support independent reading.

#### Implementation Boundaries

All instructional text, diagrams, local authoring tools, styles and metadata
belong to this package. Public primary references are optional reading.

#### Test-First Success Criteria

- TDD-001: Each lesson has a short objective and named topics. Each topic
  contains teaching, a Quiz with a worked answer and Tips in that order.
  Each diagram appears in the explanation it supports.
- TDD-002: Moving the built HTML alone preserves the complete reading experience.

#### Validation Plan

Rebuild, compare exact output bytes, inspect representative browser layouts
and verify complete source and diagram inclusion.

#### Test Plan

Check navigation, keyboard focus, small-screen reflow, figure labels and
absence of network dependencies. Test malformed topic sequences and
independent answer controls. Exercise a figure moved between topics,
blank rendered feedback and examples of Markdown inside code fences.
Check public link destinations separately.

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

COURSE.md and SYLLABUS.md share all 30 lesson titles and objectives.
The builder derives navigation for 113 topics, validates the teaching, Quiz,
answer and Tips sequence and embeds 33 registered diagrams. The new query
diagram in Lesson 12 separates cached keys and values from the current
position. The offline index.html contains the full text and all feedback.
Each figure registration identifies its lesson and topic. The builder
uses Markdown blocks to distinguish headings and answers from examples.
It checks visible text before replacing the offline file.
The lessons use consistent token labels across training and generation.
The worked answers state the assumptions behind the cache, precision and
latency calculations. The glossary defines the terms used in those examples.

The browser suite opens each subject, follows every contents and Objective
link by keyboard and checks that the destination heading is visible.
It compares subject sizes, list numbering and link labels with their
sections. Reduced motion is set on the browser context for repeatable
checks. The final case isolates prompt order from prefix reuse by
comparing both orders with reuse disabled and enabled.

#### Verification Evidence

The build, freshness check, topic-based course checker and 15 builder
tests passed. The syllabus, nine subject groups, 30 numbered lessons,
113 Objective links and 34 contents links match the rendered headings
and order. Independent comparison verified all teaching and feedback,
417 glossary entries and 33 diagrams. The browser tests followed all
159 internal links in a renamed offline copy at 1440, 390 and 320 pixels
and verified that the intended headings were in view. Test copies with
links to valid but incorrect sections failed. Separate checks covered
normal scrolling, keyboard use of all 113 answers and visual inspection
of every diagram at 320 pixels.

The technical review verified mechanisms, assumptions and calculations
against primary research and implementation documentation. A separate
language pass covered the course and its supporting text. All 187 public
references and the separate README course link returned HTTP 200 after
redirects. PUBLICATION-REVIEW.md identifies the reviewed HTML and records
the source, browser and editorial checks.

<!-- /FEATURE: FEAT-001 -->
<!-- maintain-project-specs:design:end -->
<!-- markdownlint-enable MD001 MD024 -->
