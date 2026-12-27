# Create Learning Course

## Using this skill

From the course project in its task worktree, run `$create-learning-course` with the
audience, learning objectives and delivery format. Review the lesson sequence and run
only the exercises authorized for the project.

Invoke the skill explicitly for any subject. The default output is a light,
self-contained HTML textbook with a side table of contents, optional SVG
diagrams and practical guides.

```text
$create-learning-course Create a beginner-to-advanced course on <subject>
$create-learning-course Revise <course-folder> without losing useful explanations
$create-learning-course --help
```

Each numbered lesson names the subject, gives one short **Objective** with
its key concept in bold and links to its topics in reading order. Match the
title, objective and emphasis in the syllabus. Give each topic a direct
heading and introduce the concept immediately. Keep familiar material brief.
Explain difficult mechanisms step by step and add diagrams where they help.

Every topic ends with a **Quiz**, one practical question, a collapsed
**Read the answer** disclosure with the reasoning, and visible **Tips**.
Link each related lab by number and title just before the quiz. Keep its
complete seven-part guide once in Practical work. A topic can stand alone
without a diagram or lab. Optional lesson References come last.

Each course has exactly one **Where to Go Next** and one **Glossary**, shared
by all lessons and guides, before final Official references. Onward options
relate to completed competencies and add no required dependencies or gates.
Glossary entries cover all taught key terms and abbreviations with expansions
and definitions, sorted A–Z by displayed key ignoring case. Merge duplicates
without losing distinct meanings; do not create local copies. Lesson-only
revisions update owning course sections where available; standalone lessons
keep terms in context and onward suggestions in the handoff without adding
appendices or an unrequested package.

All courses share typography and heading roles. Official references use numbered
lists; each Where to Go Next option is a bullet. The course-wide Glossary has
its own section. Mission and syllabus remain authoring inputs: preserve their
unique prerequisites, readiness and safety context in the orientation or owning
lesson, without rendering those planning sections or navigation entries.

The format preserves complete canonical teaching and source, not summaries.
Practical guides explain purpose, prerequisites, architecture, steps, result
checks, investigation, failure diagnosis and transferable lessons. Nontechnical
courses use appropriate cases or exercises without invented runtime machinery.

## Resources

- [Instruction core](SKILL.md)
- [Teaching and preservation](references/course-design-workflow.md)
- [Course format and generation contract](references/course-format.md)
- [Practical-work standard](references/practical-work.md)
- [Publication safety and evidence](references/publication-safety.md)
- [Research basis](references/research-basis.md)
- [Build alignment evidence](references/build-validation.md)
- [Portable reading, downloads and build tools](references/portable-publication.md)
- [Course starter](assets/course-workspace-template/README.md)
- [HTML shell](assets/textbook-shell.html) and [light styles](assets/styles.css)
- [Lesson](assets/lesson-fragment.html) and [topic](assets/topic-fragment.html) fragments
- [Worked two-topic example](assets/course-workspace-template/COURSE.md)

The shell is not a complete course or Markdown renderer. A future course
retains its renderer or implements the provided adapter, with full prose-parity
tests. The starter now includes a build/check wrapper, safe publication helpers,
deterministic explicit-inventory ZIP assembly and configurable hosting budgets.
The bundled checker is deliberately read-only and dependency-light.

## Browser Verification

Permitted full-course browser checks default to headless Playwright Test with
an owned Chrome process and isolated context. Keep desktop, 390px and 320px
coverage, keyboard use, zoom/reflow, mobile TOC, local scrollers and visual
diagram review. Test local topic and lab links offline. Open and close quiz
answers by keyboard and confirm that Tips remain visible. Record the inspected
artifact, actual browser/version,
headless mode, viewports, assertions, screenshots/traces and cleanup in the
publication review; close owned browser resources even when checks fail.

Optional headless, isolated Playwright MCP exploration is separate from
repeatable acceptance checks. Screen unlock, foreground windows and monitor
selection are not prerequisites. If browser execution is unavailable or
denied, continue permitted authoring and keep the required gate pending.
Review-only and lesson-only requests gain no implicit browser work. This
default grants no installation, publication or lab-execution authority and
does not promise execution through sleep, a closed lid or a multi-day run.
See the [browser evidence contract](references/publication-safety.md#browser-verification).

## Local Checks

```bash
python3 scripts/check_course.py /path/to/course/index.html \
  --course-root /path/to/course \
  --sources-manifest /path/to/course/reference/sources.json
python3 -B -m unittest discover -s scripts -p 'test_*.py' -v
```

The manifest lists every UTF-8 file expected in an embedded listing. Use an
empty JSON array for a course without source listings. Keep `lesson_layout.py`
beside `check_course.py`. Together they check the rendered page for the following.

- Numbered lessons, emphasized objectives and ordered links to local topics.
- Explanations, contextual figures when present, a question with one initially
  closed answer and visible Tips in every topic. Optional References come last.
- Exact lab titles and targets, seven guide headings and local IDs. Courses
  without labs omit Practical work from both the page and the contents.
- Lesson numbers and titles in the contents, including lists that restart
  at a specified number for each group.
- One bulleted Where to Go Next followed by a Glossary with unique A–Z terms
  and nonempty definitions, then numbered Official references. The checker
  rejects local appendix copies and published mission or syllabus sections.
- Selected HTML safety, accessibility and embedded-source byte checks.

The checker excludes text hidden by HTML attributes or explicit inline styles
from required content. It still inspects markup, CSS and source listings.
Each SVG needs a shape or nonempty text outside its definitions. Check the
actual visibility, diagram meaning and final numbering in a browser.

The renderer and its tests own complete Markdown parity, syllabus agreement,
diagram registration and source mapping. Review subject accuracy, grammar,
quiz quality, glossary coverage and visual layout separately. Static checks
cannot establish secret freedom, browser behavior or target execution.

Exit status is 0 for passing bounded checks, 1 for course-format violations,
and 2 for invalid arguments or unreadable/invalid input files. Malformed
required HTML attributes produce validation failures rather than tracebacks.
Malformed reference URLs are also course-format failures (exit 1). Source
listings reject unescaped comments, declarations and processing instructions;
the same text is accepted when properly escaped as literal source.
Reference links reject both `ping` tracking and `attributionsrc` reporting,
including empty or valueless attributes; ordinary HTTPS links remain allowed.
Help requires no course files and performs no course inspection.

Strict skill structure and evaluation definitions are checked separately with
the repository's skill validator. See [evaluation cases](evals/process-cases.md)
for runtime and comparative quality lanes. Updating this source does not
install or activate the skill.

For external companion links, supply `--links-manifest` with a JSON array of
exact relative hrefs, and `--publication-root` when a guide is shared outside
the course. These are checker arguments, not skill flags. Targets must exist,
fragments must resolve and paths must remain symlink-free inside the root.
