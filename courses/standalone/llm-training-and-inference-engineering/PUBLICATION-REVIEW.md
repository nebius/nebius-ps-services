# Publication review

The local offline edition passed the technical and English-language reviews.
It contains 30 lessons, 30 original diagrams and an optional comprehension
question with a worked answer in every lesson. Guided time is an author estimate.

## Technical accuracy

A technical reviewer read all lessons, diagrams and answers, then checked the
corrected text and the glossary. The prefill example distinguishes the final
prompt position, the first selected output token and the next model step.
The quantization sequence distinguishes codes, scales, calibration, training
and kernel support. Two corrections affected the engineering decisions.

- The distributed-training example now separates freeing other resident state
  from splitting a layer that is itself too large for one device.
- The shared-prefix example preserves the ticket number in a model-visible
  message and checks the formatted tokens before attributing a gain to reuse.

The embedding diagram now shows that repeated token IDs select the same
learned row. The post-training quantization diagram identifies calibration
as method-dependent. Both labels were checked against the primary documentation.
[PyTorch embedding lookup](https://docs.pytorch.org/docs/stable/generated/torch.nn.Embedding.html)
and [Hugging Face quantization concepts](https://huggingface.co/docs/transformers/quantization/concept_guide).

The pass covers the conceptual explanations against primary documentation
and primary research. All timing and workload examples are illustrative.

## English and teaching clarity

A separate reviewer read all 30 lessons for grammar, definition order,
question and answer agreement, and intuitive progression. The revised edition
explains a quantization scale with the concrete round trip from a weight of
0.43 to code 4 and back to approximately 0.4. It defines an attention head at
first use, clarifies the purpose of batching and consistently identifies the
station in the final scenario. The introduction and onward reading use the
same terminology and spelling as the lessons. This is an editorial assessment.
Learning outcomes and completion time have not been measured with learners.

## Source and build

The source checks matched all instructional paragraphs, answers, glossary
definitions, public references and diagram files to the reading edition.
The numbered identities match the syllabus. The course structure checker,
Markdown lint, Python lint, ShellCheck, shell syntax and browser-test syntax
checks passed. Rebuilding produced the same HTML bytes. A separate local
fixture confirmed that the read-only check detects changed lesson text without
rewriting the artifact and that rebuilding refreshes it. The course-owned
regression tests also confirmed that syllabus drift, undeclared image dependencies,
relative file links and missing section targets are reported before the previous HTML can be replaced.

- Artifact: `index.html`, 174,231 bytes.
- SHA-256: `b004db2bc6d81ef89985b9e0703c7d889ff9cb0cfde7f16b90205cd8c9c6837b`.
- Author build: Python 3.12 with markdown-it-py 4.0.0.
- Learner environment: an offline browser. The course has no installation,
  model runtime, lab or live target to qualify.

## Browser and visual review

Playwright Test launched an isolated headless Chrome 159.0.8154.112. Each
test opened a copy of the HTML alone, with network access and page JavaScript
disabled. All three cases passed at viewport widths of 1440, 390 and 320 pixels
and a height of 900 pixels. Chrome and the test contexts closed when the runner
finished.

Each isolated page requested only the local HTML document.
The checks exercised keyboard access to the skip link, contents disclosure,
subject links and answer disclosure. They resolved every internal link and
checked every diagram label against its enclosing shape. There was no horizontal
page overflow at the tested widths or in the desktop 200 percent CSS zoom
check. The page contains no code or table scrollers requiring separate
navigation. Visual inspection of the opening, prefill trace and rounding example
led to larger labels and tighter figure margins on small screens.

To repeat the author check with Playwright Test and Chrome available, run
`playwright test --config=tests/playwright.config.cjs` from this directory.
The runner prints a temporary evidence directory for each viewport. It holds
`opening.png`, `lesson-12.png`, `lesson-19.png`, `trace.zip` and the
isolated HTML under `standalone/index.html`.

## Project records

The requirements and design pair passed schema and traceability checks.
The repository tracking check reports the new documents as untracked in this
local delivery.
