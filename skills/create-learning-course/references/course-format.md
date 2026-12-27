# Standard Course Format

This is the reusable presentation and authoring contract. It fixes the reading
experience, not the subject, course length, hardware or programming language.

## Package And Single Source Of Truth

Start with the files in `assets/course-workspace-template/`.

| Artifact | Authority |
| --- | --- |
| `MISSION.md` | Authoring input: audience, real-world goal, constraints and exclusions |
| `SYLLABUS.md` | Ordered lesson titles and emphasized objectives, prerequisites and readiness checks |
| `COURSE.md` | Complete canonical lesson prose, not an outline |
| `GLOSSARY.md` | The course's single A–Z glossary for all lessons and guides |
| `RESOURCES.md` | Public official/primary references grouped by topic |
| `NEXT-STEPS.md` | The course's single Where to Go Next, containing optional self-study |
| `PUBLICATION-REVIEW.md` | Review gates, evidence and unresolved limitations |
| `reference/course.json` | Lesson and topic order, IDs, lab links and figure associations |
| `reference/labs/` | Authored practical guides |
| `reference/diagrams/` | Original SVG sources |
| `index.html` | Generated complete self-contained publication |

For runnable work add `labs/`, tests, isolated environment definitions and
`VERSIONS.md`. Add launchers and target-smoke procedures only if appropriate.
For a multi-course series add a catalog and prerequisite map. No cross-course
runtime imports; package required helpers with their owning course.

Do not ship learner histories, source-coverage tables or comparisons with
superseded courses. Keep design/audit notes out of the public reading path.
A user-requested partial artifact need not contain every full-course file.

Do not render Syllabus or Course mission sections, headings or navigation
entries in a full course. These planning files may remain in the source package;
an explicitly requested syllabus-only deliverable is still supported. Before
removing their published sections, move unique audience, scope, prerequisites,
readiness checks, outcomes and safety qualifications into the orientation or
owning lesson. Compare against the working source so a presentation change
never discards distinct teaching or practical context.

## Lesson Pattern

Give learners a map before asking them to reason. Follow the same pattern for
the first lesson, every later lesson and a standalone lesson. Use plain
headings without trailing periods. See the [two-topic example](../assets/course-workspace-template/COURSE.md).

1. Start with `## 1. {Conceptual title}`. Number lessons in prerequisite order.
2. Write `### Objective` and one short, action-oriented sentence. Emphasize the
   **key concept**. Repeat the exact title, number, sentence and emphasis in
   the syllabus. In HTML, generate topic links immediately below the sentence
   from the same ordered headings that introduce the topics.
3. Use a distinct `### {Topic title}` for each subject within the lesson.
   Introduce the named concept immediately, then explain it. Include a figure only if it helps.
   End the explanation with links to any related practical guides.
4. Under `#### Quiz`, write one practical question in one paragraph. Ask the
   learner to choose, predict, diagnose or interpret evidence. Follow it
   immediately with a paragraph starting with `**Answer.**` followed by a space and the reasoning.
   Show why the answer follows or which missing evidence would decide it.
5. Use `#### Tips` for concise, visible advice. Choose a useful diagnostic,
   trade-off, exception or failure to avoid. Do not repeat the answer.
6. Repeat steps 3–5 for every topic. Only an optional `### References` with
   a numbered list of public sources may follow the final topic.

In a standalone Markdown response, put each answer in a native disclosure
when the medium supports it. In canonical course Markdown keep the answer
marker as the renderer input. The published answer starts closed. In formats
without disclosures, keep the answer immediately after the question.

### Course Appendices

Each complete course has exactly one **Where to Go Next** and one **Glossary**,
shared by all lessons and practical guides. Place them after teaching and
practical work, in that order, before final **Official references**. Never
create lesson-local or guide-local copies.

- **Where to Go Next**: give concrete optional onward learning tied to completed
  course competencies. Use one complete option per bullet, keeping its purpose,
  question, links and limitations together. Optional study adds no required
  prerequisites, installations, runtime dependencies or completion gates.
- **Glossary**: collect all taught key terms and abbreviations, with concise
  definitions and full expansions where applicable. Merge repeated entries
  without losing distinct contextual meanings. Sort A–Z, case-insensitively by
  displayed term or abbreviation, not expansion (FIFO precedes WIP). Include
  ordinary terms when no abbreviations are used; never invent abbreviations.
  Keep first-use explanations in each lesson; a glossary cannot replace teaching.

For a lesson-only revision, update the owning course appendices when available.
For a standalone lesson, explain terms in context and put onward suggestions
in the handoff, without adding these appendices inside the lesson or creating
an unrequested full course. Keep the practical guide's Takeaways and next step
for activity reflection and transfer; it is not another course appendix.

### Conceptual Titles

Name the idea, relationship or capability taught. Avoid enumerating every
technology, component or command in a lesson title. For example, use "GPU
execution software layers" rather than "Read the driver, runtime, toolkit,
PTX, SASS and framework stack"; use "Tracing a request" rather than a list of
protocols and tools. Keep a technology name when it is the actual subject.
"Overview", "Basics" and "Concepts" alone are usually too vague. Use one exact
title across syllabus, TOC and lesson; update affected references on revision.

### Connected Explanations

Start with the idea behind the heading. A reader scanning the topic list
should know which section answers their question. For example, group
**Inputs and results** and **Controlled comparisons** under a lesson about
evaluating a process. A step in the same explanation can stay in a paragraph
or list. Give a distinct decision its own topic, quiz and tips.

Keep simple definitions short for readers who know the field. For mixed
audiences, orient newcomers to the workflow and offer a readiness check for
experienced readers. Briefly reconnect a prior idea where it becomes necessary.
For a classification, identify the dimensions, explain overlapping categories
and show how a choice depends on the task.

For a difficult mechanism, follow one input through the actual steps. Name
the role of each part, what it receives, what it contributes and how that
affects the next step. For example, when teaching a lookup, distinguish the
request, the attribute used to match stored entries and the information each
match supplies. Explain what happens if two entries match. Only then introduce
notation that helps answer the learner's question. Define units, assumptions
and limits. Check the explanation against authoritative sources.

Expand unfamiliar abbreviations at first meaningful use in each lesson and
explain their meaning or role. For example, introduce
[Parallel Thread Execution (PTX)](https://docs.nvidia.com/cuda/parallel-thread-execution/)
before relying on PTX; GPU and CPU need no expansion for an audience that
already knows them. A term with no authoritative expansion needs a clear
explanation, not an invented full name. Check ambiguous abbreviations and
product names in context; never apply blind global substitutions. The glossary
reinforces the local explanation and never replaces it.

### Source And Rendered Structure

Use the [lesson](../assets/lesson-fragment.html) and
[topic](../assets/topic-fragment.html) fragments as the shared HTML structure.
Parse Markdown blocks by level and parent. Read structural markers only at
the top level of their own section. Literal examples in code, quotations or
nested lists cannot start a topic or supply its answer. Reject missing,
duplicate, empty or out-of-order sections. Preserve all supported prose,
links, lists, tables, code and emphasis.

- Each `main > section.lesson` has a unique ID and a direct numbered `h2`.
  Follow with `div.lesson-outcome` containing `h3` Objective, one `p` with
  `strong` emphasis and `ul.topic-links`. Use one `li > a` per topic with
  its exact title and local target. The course TOC links to the lessons in
  order. Show each number once. With an ordered list, use decimal markers
  and the title alone in the link. Set `start` on each later group to its
  first lesson number. Without a numbered list, include the number in the
  link label. Check any `li` value overrides against the lesson sequence.
- Repeat `section.topic` as a direct child of the lesson. Give each a unique,
  stable ID and direct `h3` title. Include explanatory prose before feedback.
  Place figures and worked examples inside that explanation. Reserve lesson
  `h4` headings for Quiz and Tips. Use paragraphs or lists for intermediate steps.
- In Markdown, link the guide file by its full label, for example
  `[Lab 01: Compare two cases](reference/labs/lab-01.md)`. Resolve the path
  through metadata to the guide ID (`#lab-01`) in the published page.
  Render one optional `ul.topic-labs` of `li > a`
  links immediately before the quiz. Omit it for topics without a lab.
- Render `div.quiz` with `h4` Quiz, one question `p` and one native `details`
  without `open`. Its first child is `<summary>Read the answer</summary>`.
  Render the worked answer inside it, consuming the Markdown marker. Follow
  with a visible sibling `div.tips` containing `h4` Tips and substantive advice.
  The quiz and tips are the last two children of each topic.
- End the lesson after its topics or with one `div.lesson-references` containing
  `h3` References and an `ol`. Keep appendices outside the lesson.

Render the single course Glossary as one direct `dl` after its heading, containing alternating
nonempty `dt`/`dd` pairs. Put only the term or abbreviation in `dt`; put its
expansion and definition in `dd`. Normalize whitespace and compare keys
case-insensitively for A–Z ordering; do not repeat a key within the course.
Inline emphasis or code in entries is allowed. Give each course appendix its own
`main > section`, a direct `h2` labeled Where to Go Next or Glossary, and one
TOC entry. Neither may be nested under lessons, practical work, course guides
or another appendix. Render next-step options as `ul > li` and references as
`ol > li`; do not simulate list markers in paragraphs or CSS. Subordinate
procedures may use numbered steps inside a next-step bullet without changing
the outer option list. The bundled shell supplies example anchors; existing builders may retain their
own stable IDs when the TOC targets the actual sections.

Register a figure with its lesson ID, exact topic title, path and caption.
Render it only where that topic references it. Compare metadata with the
actual Markdown and output to catch missing, repeated or misplaced figures.

Use the shared styles for each section. The bundled checker
verifies this bounded structure for a complete standard HTML course. It does
not evaluate title quality, concept accuracy, prose completeness, glossary
coverage, abbreviation meaning or diagram usefulness. Review those semantically. Syllabus-only and
review-only requests do not require this complete-HTML checker.

## Practical Guide Pattern

Put each `article.lab` directly under the Practical work section. Use its
stable ID, exact numbered `h3` title and a detailed purpose paragraph. Link
each lab from the TOC and every relevant topic. Keep one full guide even if
several topics use it. Omit the Practical work section and its navigation
when there are no guides. Use these seven direct `h4` headings in order.

1. Before you start
2. Concepts and code path
3. Run the experiment
4. Check your results
5. Investigate the behavior
6. If something goes wrong
7. Takeaways and next step

For non-code activities, "code path" explains the case/process/artifact flow;
state that no code is involved. Keep the recognizable headings, but do not
invent machinery. Full content rules are in `practical-work.md`.

## Light Digital-Textbook Layout

Reuse `assets/styles.css` and `assets/textbook-shell.html`. The palette is
white/paper with pale mint and blue, dark readable text and restrained amber
warnings. Preserve the existing design tokens unless the user requests a new
identity. Keep essential meaning independent of color.

Use one shared stylesheet across a series. Keep the same system font stack,
type scale, line height, reading measure, spacing and heading weights for
equivalent roles. Use one banner h1, h2 for lessons and main sections, h3 for
named topics and lab titles, and h4 for Quiz, Tips and guide sections. Keep prose, lists, tables, code and glossary definitions consistent
across subjects; do not add per-course fonts or one-off heading overrides.

- Banner: main course title and a short estimated guided-hours line only.
  No status badges, marketing text, author details or timing calculations.
- Desktop: wide centered layout, up to 1800px, with a 240px persistent side TOC
  and flexible content. Paragraphs have an approximately 88ch reading measure;
  figures and source panels may use the full content width.
- TOC: meaningful section groups, ordered lesson titles and exact lab titles.
  Generate it from the same identities as body anchors. Use a native details
  control on smaller screens; keep everything usable without JavaScript.
- Small screens: one column, wrapping navigation, readable text and no
  page-level horizontal scrolling. Test 390px and 320px as well as desktop.
- Use semantic headings, a skip link, visible focus, adequate contrast and
  keyboard-accessible local table/code scrollers.
- No repeated Back to contents links or Read the diagram in text expanders.
  Essential diagram meaning still belongs in adjacent visible prose.
- End with supporting material, Where to Go Next, Glossary and Official references.
  Do not show a research-review dateline. Optional reading adds no silent core
  prerequisites, runtime dependencies or required guided hours.

## Diagram Contract

Use an original diagram when a reader needs to see a sequence, dependency,
comparison or decision that prose alone makes hard to follow. A topic or an
entire lesson may have no figures. Multiple figures are useful when they
explain distinct relationships. Remove decorative or redundant figures while
preserving any unique information in the text.

Each figure has a unique ID, one inline SVG with a viewBox, accessible title and description,
visible caption, readable labels and one primary inline placement immediately
after the relevant explanation. Include a drawing or visible text outside
SVG definitions. A title, description and marker alone leave a blank figure.
Secondary mentions link to the primary figure.
Define the notation: arrows mean a stated flow/order/dependency, boxes mean
stated entities/containment, scales have units. Do not draw arrows between
unrelated list items or imply physical wiring for a logical relationship.

Explain essential relationships and conclusions in the surrounding text.
Use text/tspan labels, deliberate line breaks, padding and enough whitespace;
expand a box or split a complex view before shrinking type. Keep labels and
arrowheads away from boundaries and other objects. Distinguish intentional
containment/edge connections from unintended overlap.

Use responsive SVG containment with no forced minimum width. Narrow diagrams
must remain readable; use stacked or split views when downscaling makes labels
tiny. A geometry check is not a browser font-fit check. Inspect rendered assets
and the integrated page independently. Default target contrast is WCAG 2.2 AA:
4.5:1 normal text, 3:1 large text; meaningful non-text boundaries also need
sufficient contrast. Do not claim conformance from a scanner alone.

## Builder And Parity Contract

The bundled shell is deliberately renderer-neutral. For each full course,
reuse its existing builder or create a small course-owned generator using the
project's established Markdown tooling. Do not create a new LMS, remote build
service or custom Markdown dialect merely for this format.

Use the executable workspace scaffold and project-owned renderer adapter described
in [Portable publication](portable-publication.md). Reuse existing project tooling.

The generator must:

1. Read the canonical prose, guides, metadata, CSS, diagrams and explicit
   learner-source allowlist; never glob private outputs into a publication.
2. Render all supported Markdown blocks without dropping paragraphs, tables,
   fences, lists or links. Reject unsupported input instead of truncating it.
3. Generate unique stable IDs, the TOC and local reference rewrites together.
   Generate the topic index from the headings and verify the full lesson
   sequence and emphasized objectives against the syllabus. Check every lab
   link, figure registration and local target against its owner.
   Preserve external official links and internal destinations.
4. Embed CSS, original SVGs and complete escaped source files. Include helpers
   needed to understand/run a lab; no ellipses standing in for real source.
5. Keep bulky downloads outside HTML using exact declared local companion links;
   keep offline reading complete. Create one page with no remote scripts, fonts, trackers, assets or automatic
   requests. Normal user-followed public reference links are allowed.
6. Render/validate fully before atomically replacing `index.html`; reject
   symlinked or out-of-package input/output targets.
7. Provide a read-only `--check` that fails when generated output is stale.
   Include round-trip checks for full prose and exact source bytes, not only a
   heading count or a checksum of a source the page did not actually render.

Mark embedded source as `<code data-source="labs/example.py">...</code>`.
Use one such marker per included file; repeat mentions link to the primary
listing. `scripts/check_course.py` checks exact UTF-8 bytes after HTML entity
decoding against a separate allowlist, along with selected navigation/safety
properties, topic order, quiz disclosures, lab links, glossary order and
placement of optional figures. The course generator and its tests must also
verify the Markdown, syllabus, metadata and full prose parity.

The starter's metadata is illustrative, not a prescribed runtime API. A course
may retain a sound existing schema while satisfying these same invariants.
