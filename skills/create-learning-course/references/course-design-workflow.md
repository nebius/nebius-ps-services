# Course Design Workflow

## Design From What Learners Must Be Able To Do

Start with a real task, decision or explanation the learner should produce.
Use observable verbs: explain a mechanism, diagnose a cause, implement a
solution, compare alternatives or defend a choice. "Understand networking" is
not an assessable outcome; "trace a request and identify which link limits it"
is. Match the assessment to that verb: recall questions alone do not assess
diagnosis or design. The research basis is in `research-basis.md`.

Map each outcome to the necessary topics, a realistic decision and a success
criterion. Compare the outline with all in-scope source material. Account for
each distinct concept and reconcile conflicting claims before writing.
Use this mapping for author review, not a published source-coverage table.
Estimate guided effort from setup, teaching, core practice and feedback, with
reasonable learner uncertainty. Show only the concise estimate in the banner;
do not publish the arithmetic or count optional reading as required time.

## Entry And Competency Progression

A mixed-audience course is not an advanced course with a glossary attached.

1. State the subject, problem it solves, inputs, outputs and whole workflow.
2. Define the smallest vocabulary needed to follow that workflow.
3. For an unfamiliar process, trace a small example with its assumptions.
4. Teach the mechanism, components and distinctions from related concepts.
5. Demonstrate a complete task and explain the decisions.
6. Guide a similar task, then fade support for independent transfer.
7. Add optimization, exceptions and advanced trade-offs after prerequisites.

Build a prerequisite graph before lesson numbers. Check every technical noun,
equation and required tool at its first meaningful use. Put the needed
prior idea and its connection inside the topic that depends on it. Use the
objective to state the action and the topic links to preview the route.
A readiness check lets experienced learners skip familiar explanations while
still reviewing new evidence.

Keep one primary competency per lesson where practical. Split an overloaded
lesson at a real conceptual boundary; do not split merely to hit a word limit.
A short paragraph can define a simple term; a complex mechanism needs enough
connected explanation and worked reasoning to support the stated outcome.

## Explanations That Teach

Use the subject as the heading. Start with its meaning or defining relationship.
A question makes a good quiz once the learner has the context to answer it.
For experienced readers, use familiar vocabulary directly. For new mechanisms,
identify what each part acts on and what it produces.
Explain its operation before applications. Contrast likely confusions: a
logical abstraction versus physical machinery, capacity versus rate, modeled
bound versus measured outcome, or an interface versus its implementation.

Use everyday language without distorting meaning. Introduce symbols after
plain-language relationships, define units and boundaries, and show arithmetic
or decision steps. State when an analogy stops applying. Each example needs
inputs, assumptions, reasoning, result and interpretation.

Do not manufacture depth with repeated "this matters" paragraphs. Add useful
mechanism, examples, counterexamples, failure analysis or constraints. Avoid
unexplained acronyms, ambiguous pronouns, fragments, mixed units and claims
that exceed supplied code. Review wording in context, not with replacement
lists that can silently change meaning.

## Topic Quizzes, Tips And Retention

Test one consequential judgment per topic. For example, after explaining
controlled comparisons, ask whether a faster run on a smaller input proves
an improvement. In the answer, name the competing explanation and describe
a fair comparison. In Tips, suggest recording the input order so another
person can reproduce the comparison. Each part teaches something distinct.

- Work through unfamiliar reasoning before asking learners to transfer it.
  Gradually reduce hints as the learner gains experience.
- Include short retrieval prompts and delayed review after intervening topics.
  Give feedback or an answer key after a genuine attempt opportunity.
- Mix related problem types once foundational procedures are established.
  Explain how to choose a method, not only how to carry it out.
- Ask explanatory questions: why did this result occur, what alternative
  explanation remains, and what observation would distinguish the two?
- End with an authentic transfer assessment using changed inputs or constraints.
  Publish success criteria, correctness checks and reasoning expectations.
- Offer equivalent accessible ways to demonstrate a competency when the
  particular response medium is not itself the competency being assessed.

Do not promise universal learning gains or label students by supposed fixed
visual/auditory learning styles. These are evidence-informed design choices,
not a guarantee that every course or learner benefits equally.

## Preservation And Topic Ownership

Before a redesign, inspect complete affected prose, implementation, guide and
diagram sources. Inventory unique concepts, assumptions, worked examples,
failure explanations, supported experiment capabilities and safety checks.
Use a private, bounded task audit when permitted, not learner-facing history.
Group the definitions, prerequisites, purpose, mechanism and limitations
of each subject under its own heading. Keep essential teaching visible before
the quiz. Move operational procedures, evidence and troubleshooting to the
correct guide. Retain an independent question, reasoned answer and useful
advice in every topic, even if several topics share the same lab.

Consolidate onward learning into one course Where to Go Next and taught terms
into one course Glossary. Merge repeated entries without losing distinct
meanings or useful onward options. Preserve first-use explanations in lessons,
sort glossary keys A–Z and keep optional lesson References last. Optional study
adds no required prerequisites or completion gates; remove local appendix
headings after moving their content, without leaving compatibility copies.

For each candidate duplicate ask whether it has the same learning purpose and
adds no distinct reasoning. Keep a purposeful recall cue, preview or advanced
application and label its role. Consolidate truly repeated material into one
primary lesson; relocate all associated labs, diagrams, helper files and
references with it. Recheck links and practical readiness afterward.

Default to one canonical new path when restructuring. Do not create redirects,
aliases or compatibility wrappers unless requested. Never silently discard
material just because the new outline is shorter. When removing published mission
and syllabus sections, compare their prerequisites, readiness, scope and safety
qualifications with the retained orientation and teaching; relocate unique
content before omitting them. Shared typography and semantic lists should
standardize presentation without reducing explanations to fit a template.

## Course Profiles And Series

Record domain choices separately from format: learner language, example
language, target hardware/OS, available services, dependency isolation,
numerical tolerances, realistic scale, cost and authorized runtime actions.
Verify version-sensitive official guidance; distinguish candidate versions
from versions actually installed and exercised.

Non-code courses still need practice, evidence and feedback, but may use a
case analysis, role-play, calculation or annotated artifact instead of code.
Do not create empty toolchain or cluster sections. In a series, prerequisites
are competency relationships, not simply the visual catalog order.

## Attribution

Before reusing third-party text or code, check the license and preserve any
required notices.
