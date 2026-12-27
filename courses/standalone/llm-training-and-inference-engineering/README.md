# An Intuitive Guide to LLM Training and Inference

Open the [offline textbook](index.html) in a browser. You can save the HTML
file on its own. The [published course](https://nebius.github.io/nebius-ps-services/courses/standalone/llm-training-and-inference-engineering/)
is updated separately.

This course is for researchers and engineers familiar with AI. Follow a
training example through tokenization and a weight update. Trace how an
attention head uses context and how decoding reuses cached keys and values.
Divide a worker’s memory among weights, workspace and cache, and use
a heat map of 100 requests to test a serving decision.

The 30 lessons have linked topics under each objective. Every topic ends
with a practical **Quiz**, an answer you can reveal immediately and **Tips**
for applying the idea. Reading requires no account, code or special hardware.

## Authoring

1. Edit the [introduction](MISSION.md) and [lessons](COURSE.md). Give each
   numbered lesson a descriptive title. Under `### Objective`, write one
   short sentence naming the decision or mechanism and bold its key term.
2. Match the title, objective and emphasis in the [syllabus](SYLLABUS.md).
   Keep lesson titles, numbers and subject groups in the same order in the
   [course metadata](reference/course.json). The builder generates the
   contents and each lesson’s topic links from these sources.
3. Give each topic its own `###` heading. Explain the idea immediately.
   Keep simple distinctions brief. For a difficult mechanism, trace a single
   example through the relevant steps. Add a diagram only where it helps.
4. Under `#### Quiz`, ask a practical question about that topic. Start a
   separate paragraph with `**Answer.**` followed by a space and the reasoning.
   The builder puts it in a disclosure. Follow it with `#### Tips` and a
   concise diagnostic, tradeoff or pitfall.
5. Register each figure in reading order in the course metadata. Set
   `lesson` to its lesson ID and `topic` to the exact topic heading. Match
   the caption and path to the image in the explanation. Give the image its
   own paragraph. Check its SVG title, description and labels against the
   example. A lesson can use prose alone.
6. Update the [glossary](GLOSSARY.md), [references](RESOURCES.md) and
   [next steps](NEXT-STEPS.md) as needed. In the opening and next steps,
   link to `index.html#lesson-12` or a specific topic in the same file.
   The builder converts those links to fragments so the file can be renamed.

## Building and checking

Use Python 3.10 or later with the dependency in
[requirements-build.txt](requirements-build.txt). Run these commands here.

```sh
./build-courses.sh
python3 -B tools/build_course_html.py --check
python3 -B -m unittest discover -s tests -p test_build.py
playwright test --config=tests/playwright.config.cjs
```

The first command rebuilds and checks the page. The second checks freshness
without writing. Both reject misplaced figures and missing visible text in
an explanation, question, answer or tip. The builder ignores lesson headings
and answer markers inside fenced code examples. Builder tests use disposable
copies. The browser tests use Playwright Test and Chrome to open an isolated
copy offline. They follow each link in the table of contents and each
lesson’s Objective section by keyboard. They check that each destination
heading is visible, compare link labels and order with the sections, and
open and close every answer at desktop and mobile widths.

Check public references separately before sharing an updated edition. Follow
redirects and confirm that each destination covers the linked subject. Even a
page that returns HTTP 200 may cover a different version or feature.

The [edition review](PUBLICATION-REVIEW.md) records the results. See the
[requirements](docs/requirements.md) and [design](docs/design.md) for the
course contract.
