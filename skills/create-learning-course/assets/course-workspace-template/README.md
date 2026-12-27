# Course Authoring Starter

This folder contains authoring templates, not a finished course. Replace every
brace-delimited instruction with substantive content. Do not publish unresolved
placeholders or treat the illustrative metadata as a runtime API.

1. Establish the mission, outcomes, prerequisites and course profile.
2. Adapt the two-topic example in `COURSE.md`. Match the numbered title and
   short, emphasized Objective in `SYLLABUS.md`. Start each topic by naming
   and explaining the idea. Under Quiz, ask one practical question followed
   by `**Answer.**` and the reasoning. Give a useful check or pitfall under
   Tips. Only optional numbered References follow the final topic.
3. Register the ordered topics in `reference/course.json`. Link any lab by
   exact number and title before the relevant quiz and keep the full guide
   once under `reference/labs/`. The first sample topic uses the bundled SVG.
   For original figures use `reference/diagrams/` and record the lesson and
   exact topic title. Omit diagrams and lab links where they add no value.
4. Reuse the shell, stylesheet and both lesson and topic fragments in
   `tools/assets/`. Generate the topic links from the headings. Place each
   answer under an initially closed **Read the answer** disclosure and leave
   Tips visible. Verify that the heading, feedback and figure associations
   survive rendering. Omit empty practical sections and navigation.
5. Configure `tools/course_adapter.py` with the existing project renderer and
   explicit course registration, then run `./build-courses.sh`. The supplied
   adapter fails clearly until configured. It renders complete canonical prose,
   inline CSS/SVG, full escaped source and matching TOC/anchors. The provided
   builder owns atomic output replacement and the read-only freshness check;
   renderer-specific tests establish full prose and source parity.
6. Maintain a JSON source allowlist and run the bundled read-only checker.
7. Verify subject accuracy, then read every text element for grammar and
   consistency. Check browser behavior, safety and applicable runtime targets
   separately. Replace the sample content and remove unused template files.

Building requires Bash and Python 3, plus any declared renderer dependencies.
Git is needed only for Git inventory. The starter imposes no learner hardware
or infrastructure requirement. For a
technical course, add executable sources, tests, version records, isolated
environments and smoke procedures appropriate to the declared target. For a
nontechnical course, use cases, worksheets or other authentic assessment.

Keep planning and review records out of the learner page. Preserve the
unique learner context from the mission and syllabus in the orientation
or teaching. Use one course Where to Go Next with bulleted options, followed
by one Glossary and numbered Official references. Keep only the course
title and estimated guided hours in the banner.

The copied `tools/assets` contains the shared shell, CSS and fragments, so a
configured project can build without the installed skill. `tools/publication.py`
provides explicit-inventory ZIP assembly, configured size budgets, safe paths
and atomic per-file replacement. `python3 -B tools/build_course_html.py --check`
only compares outputs. See the skill portable-publication reference for the
adapter contract, exact companion-link allowlist and hosting limits.
No script installs dependencies or publishes; declare renderer requirements in
the project. Self-contained reading does not require embedding bulky downloads.

Run `python3 -B -m unittest discover -s tests` for the copied packaging checks.
Add complete prose, source and navigation parity tests for your renderer.
