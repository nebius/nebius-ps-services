# Publication review

## Current offline edition

The reviewed `index.html` is 366,632 bytes with SHA-256
`8d28c6f63febcb61fdc99eb898290e82da6f8188a91105150c8dd0fa5e73248e`.
The 30 lessons in nine groups contain 113 topics. Each has a Quiz,
a collapsible answer and Tips. Six guided hours is an estimate.
Station notices, traffic, prices and timings are hypothetical.

### Technical review

The review covered each explanation, question, worked answer, tip and
diagram. The [official references](RESOURCES.md) group the supporting
papers, implementation guides and specifications by subject.

- Lessons 1–8 distinguish model scope from domain and learned projection
  weights from the queries, keys and values computed for each input.
  Packing requires checks of both attention boundaries and shifted targets.
  With 10 and 90 scored tokens, the two microbatch means contribute 10%
  and 90% to a token-weighted loss. A restart during accumulation needs
  the partial gradients and position or a replay of the unfinished step.
- Lessons 9–11 separate tests for length bias and factual errors. Model
  selection uses validation data. The held-out test measures the selected
  model against thresholds set in advance.
- Lessons 12–17 follow the three prompt positions through prefill. The
  first selected token enters the cache only when processed. A shared
  prefix of 33 tokens can fill two reusable blocks of 16 tokens each.
  In exact speculative sampling, a proposal with probabilities of 40%
  under the draft and 20% under the target passes half the time. The
  correction redistributes the probability the draft underrepresented.
- Lessons 18–22 distinguish bandwidth from arithmetic limits and storage
  from computation. The cache example uses 131,072 bytes per position
  and 512 MiB for 4,096 positions before overhead. The precision examples
  account for reduced precision near zero and differences in block scales
  that can require requantization.
- Lessons 23–27 separate engine compatibility from optimization profiles
  and controlled load tests from quality evaluation with normal stopping.
  The first token arrives after 800 ms. Two subsequent 50 ms gaps yield
  20 tokens per second during streaming. In the goodput quiz, 80 of
  100 completions meet both criteria in ten seconds.
- Lessons 28–29 check the origin of visual queries, the path from indexed
  documents to a prompt, speech timing, image conditioning and the limits
  of reusing state across video denoising steps.
- Lesson 30 compares both prompt orders with prefix reuse disabled, then
  primes independent caches using tickets outside the test set. Starting
  empty alone cannot isolate the effect of reuse across a sequence of
  requests. Each comparison checks answer quality as well as latency.

### Language and source checks

A separate English-language pass covered the introduction, syllabus,
all 113 topics and their feedback, captions, accessible descriptions,
next steps, glossary and reference descriptions. The revised glossary
contains 417 distinct entries in alphabetical order. Lesson titles,
objectives, emphasis, topic headings and section order are unchanged.

The package build, read-only freshness check, 15 builder tests and
the topic-based course checker passed with Python 3.12.16 and
markdown-it-py 4.0.0. An independent comparison matched the full teaching
text, worked answers, supporting sections, links and 33 original SVGs
to the rendered HTML. The [authoring guide](README.md) lists the commands
for the local build and browser suite.

### Navigation and browser checks

- The syllabus, metadata and rendered contents agree on the nine groups
  and 30 numbered lessons. All 159 internal links were followed, including
  34 contents links, 113 Objective links, the skip link, seven opening
  links and four next steps. Each topic link matches the heading and
  position in its own lesson. Separate test copies with a misdirected
  Objective link and a misdirected contents link both failed as expected.
- All 187 public references and the published-course link in the README
  returned HTTP 200 at review time. Checks followed HTTP and HTML redirects
  and inspected the destination pages. The TensorRT links now lead to the
  optimization profiles section and the dedicated compatibility guide.
- Playwright Test 1.57.0 opened a renamed copy offline in headless Chrome
  159.0.8154.113. Page JavaScript was disabled. All three tests passed
  at 1440, 390 and 320 pixels wide by 900 pixels high. The tests checked
  keyboard navigation, heading visibility, answer disclosures, reflow,
  figure geometry and desktop zoom at 200%. Only the document loaded.
- Two additional checks passed. Pointer navigation with normal scrolling
  reached the final lesson, its prompt-order topic, references and opening
  at all three widths. At 320 pixels the keyboard opened and closed all
  113 answers independently. Visual review covered all 33 mobile figures,
  including labels, arrows and captions, and the course opening and quizzes.
- The browser runs used temporary `llm-textbook-review-*/` directories
  with per-test `trace.zip` and PNG files. The separate mobile inspection
  used `figure-01.png` through `figure-33.png` in the review directory.
  The browser sessions closed after testing. These temporary files are
  excluded from the course package.

This conceptual course has no learner installation, model execution or
live service benchmark. The review covers the local file. The hosted
edition is distributed separately.

## Earlier edition with foundation models in Lesson 1

That edition’s `index.html` was 283,431 bytes with SHA-256
`b80d4a40da3a2bd8d49f51da7c1ffc21b6fccc5e70a14801e17f7fec5a7b37ad`.
An independent technical review checked the distinction between the tasks a
model can support and the field it specializes in. The editorial pass followed
the old and new platforms through the notice, the reply and the summary.
The practice answer explains why seeing an app do one job tells us little
about the other jobs its model could do.

The rebuild, freshness check, course structure check, Markdown lint and eight
builder tests passed. A separate comparison matched all 30 lessons and their
answers, the syllabus objectives, all 32 diagrams, the glossary, onward
options and references. Restoring just Lesson 1 and the three supporting
sections in a comparison copy reproduced the preceding HTML digest.

Playwright opened the file offline in headless Chrome 159.0.8154.113 at
1440, 390 and 320 pixels wide and 900 pixels high. Keyboard navigation,
the Lesson 1 link and answer disclosure, figure label bounds, reflow and
200 percent desktop zoom passed. The browser requested only the document.
Screenshots showed the new text wrapping within the page and the original
diagram fitting the smallest screen. The runner closed its browser contexts
and the separate Lesson 1 check closed its own browser.

Local evidence in each temporary `reading-offline-reading-at-<width>-pixels/`
directory includes `trace.zip` for the course tests and `lesson-01-definition.png`,
`lesson-01-scope.png`, `lesson-01-diagram.png` and `lesson-01-practice.png`
for the focused check. These checks cover offline reading. The examples
require no model installation or live service.

## Reasoning from the prompt in Lesson 1

The preceding `index.html` was 279,410 bytes with SHA-256
`e1832c7155a0577fb3cc2575f3ba9c43f218e9ba0dde1c92c7e0b2a0668fb780`.
The station app supplies the live platform assignment. The model can read the
platform from the prompt or work out a boarding deadline by applying a rule
to the departure time. Technical and editorial reviews checked the example
and its objective. Restoring the prior Lesson 1 objective and paragraph
reproduced the preceding HTML digest. All eight builder tests and three
offline browser checks passed.

## Technical terms in the preceding edition’s objectives

The preceding `index.html` was 279,115 bytes with SHA-256
`c655f59f9e54ed9010d4d2be31454e0bc37e93048ef84e606c9a8902a08d74e5`.
All 30 objectives name the principal methods and technologies in bold and
describe what the reader will do with them. Lesson 17, for example, follows a
speculative decoding draft to its first mismatch and compares how different
proposers make their guesses. Separate technical and editorial reviews checked
the paragraphs against the lessons. Revisions clarified who selects the next
token, what teacher forcing supplies and why the capstone uses a cold cache as
its control.

The syllabus and lesson paragraphs match, including emphasis. The generated
objectives contain all 243 marked terms and phrases. Substituting the previous
objectives in the HTML reproduced the preceding edition byte for byte. Seven
builder tests passed. Offline browser checks at 1440, 390 and 320 pixels found
bold terms in every objective and verified the displayed weight of “speculative
decoding” in Lesson 17.

A subsequent authoring check reproduced two ways an invalid edit could pass
the build. The course and syllabus could both lose their bold emphasis, or the
syllabus could acquire a second objective paragraph that the comparison skipped.
Both the build and the freshness check now identify the affected lesson and
preserve the existing HTML in either case. All eight builder tests and the three
offline browser checks passed. Rebuilding produced the same HTML digest.

## Lesson objectives before technical terms were highlighted

The preceding `index.html` was 272,072 bytes with SHA-256
`af0acd922e40803e5485785dd59e52195829a8a4fe1e4f40b86e0b8ecb8ec291`.
Each of the 30 lessons opens with a short paragraph that introduces its
technical topic and tells readers what they will trace, compare or decide.
For example, Lesson 2 follows a token ID through encoding, selection and
decoding. Lesson 26 uses a client trace to distinguish the wait for the first
token from the gaps between subsequent tokens.

Technical and editorial reviewers checked the objectives against the lesson
examples and practice questions. All 30 paragraphs matched in the lesson
source, syllabus and rebuilt textbook. A comparison with the preceding
edition confirmed that only the objectives changed in the rendered textbook.
An authoring regression test changed one syllabus objective while keeping its
heading intact. Both the build and the freshness check identified the lesson
and preserved the previous HTML. A matching revision with different Markdown
line wrapping rebuilt successfully.

## Diagram review before the objective revisions

The preceding `index.html` was 266,067 bytes with SHA-256
`72573e1444a93fef1702b7d4b6063baed17df3b7b720f7a2a30c2fb2336cefec`.
Reviewers compared all 32 figures with the examples in their 30 lessons.
They checked the visible wording, arrows, captions, accessible descriptions
and worked values. The review led to revisions in 24 figures.

- Lesson 2 follows the prompt through encoding, token selection and decoding.
  Lesson 3 keeps “bank” at the same position as its hidden state changes.
  Lesson 5 identifies the target token and shows the optimizer changing a
  weight from 0.40 to 0.38.
- The prefill figure shows two results of processing the prompt. Its keys
  and values enter the cache, and its final position supplies scores for
  the first reply token. The attention figures illustrate which positions
  a sliding window can see and when two requests can reuse a prefix.
- The serving figures distinguish splitting a model across devices from
  routing requests to replicas. The timing example measures the first
  token at 800 ms and both subsequent gaps at 50 ms. The heat map labels
  approximate token lengths on both axes and counts requests in its cells.
- The multimodal comparison identifies the vocoder that produces a waveform
  and the scheduler that uses the denoiser’s prediction to update a latent.
  The final case shows the two prompt orders being compared.

The course’s [official references](RESOURCES.md) support these mechanisms.
Each source SVG appeared exactly once in its registered lesson. Each visible
caption matched the SVG title. Chrome exposed the title and description
together as the image’s accessible name. Reviewers inspected the rendered
figures at 320 pixels. The offline browser checks passed at 1440, 390 and
320 pixels with all labels inside their boxes. The 320-pixel check also found no
overlapping labels. The freshness check, course structure check and five
builder tests passed.

## End-to-end review before the diagram revisions

The preceding `index.html` was 261,118 bytes with SHA-256
`7952b936deb0215ddf9c86bba7215bb7fbf710e72d74c34e23f13d6fb6db6ead`.
Technical reviewers read all 30 lessons with their figures, questions and
worked answers. A separate editor read the full lesson sequence, orientation
and syllabus for English usage, teaching order and terminology. The revisions
addressed the following findings.

| Lessons | Finding and revision |
| --- | --- |
| 1–11 | Distinguished learned projection parameters from attention weights computed for one input. Traced shifted token targets, a numerical optimizer step, sharded model state and the low-rank adapter calculation. Clarified what held-out perplexity measures. |
| 12–18 | Distinguished the prompt position from its token ID, model scores from token selection, and a longer output from a larger output limit. Added worked examples of attention pair counts, top-p selection and per-token KV storage. |
| 19–22 | Replaced the map-distance illustration with a stored weight code, scale and reconstructed value. Clarified activation outliers, floating-point bit layouts and the distribution assumed by NF4. |
| 23–27 | Distinguished a forward computation from a generation loop, admission from preemption, and client retry keys from server deduplication. Defined goodput with a time denominator and separated per-request token rate from aggregate throughput. |
| 28–30 | Identified which component produces visual features, retrieval vectors, generated text and denoised latents. Corrected batched guidance versus kernel launches. The final case now identifies the exact token mismatch that prevents prefix reuse. |

The [official references](RESOURCES.md) include the papers and implementation
documentation used to check these distinctions. After rebuilding, a separate
source-to-HTML comparison matched the 30 lesson bodies and worked answers,
all 32 original SVGs, every glossary term and definition, the introduction,
orientation, onward reading and references. The build freshness check,
course structure checker and five builder tests passed. Editing either the
introduction or a lesson made the freshness check flag the old HTML. Rebuilding
included the edited text. Offline Playwright tests in headless Chrome
159.0.8154.113 passed at 1440, 390 and 320 pixels. The introduction appeared
before “Start here” at all three widths. Browser checks also covered internal
navigation, answer disclosure, diagram label bounds and desktop zoom.
Visual inspection covered the revised prefill and quantization figures.
These checks cover the local textbook. The worked timings and memory budgets
use the assumptions stated in the lessons.

## Original edition’s technical review

A technical reviewer compared the complete sequence with the curriculum,
then checked the revised teaching, exercises and figure descriptions. The
training, prefill and decode example uses the same tokens throughout. The
first selected output token enters the KV cache when it is processed on the
next step. The capacity exercise accounts separately for resident weights,
working memory and cache. The four cells in the workload heat map sum to
100 requests, and the answer follows the changed request mix through to a
scheduling decision.

The runtime lesson follows a request from a server through its backend to
the device. It distinguishes current TensorRT-LLM checkpoint loading from
serialized TensorRT plans. The modality lessons distinguish learned visual
queries from text queries, and approximate reuse between denoising steps from
exact reuse of a compatible causal prefix. The technical reviewer found no
remaining material coverage gap after these corrections. Public documentation
and original research are grouped by subject in the official references.

## Original edition’s editorial review

A separate editorial reviewer read the course for progression, definitions,
grammar and agreement between examples and exercises. Revisions moved the
rollout and diffusion figures beside the explanations they illustrate,
combined repeated descriptions of startup and clarified the long-context
objective. The memory and speech exercises now test the distinctions taught
in their lessons. The final editorial review passed. Learner outcomes and
reading time have not been measured.

## Original edition’s source and build checks

The authoring workflow rebuilt the HTML atomically and the read-only freshness
check passed. An independent comparison found the text of the lessons, worked
answers, glossary, onward options and references in the HTML. All 32 original
SVGs are embedded exactly once. Every subject and lesson identity matches the
syllabus and navigation. The bounded course structure checker passed.

Five builder tests exercised normal revision, syllabus drift, unresolved reading
dependencies and multiple figures in one lesson. Invalid candidates left the
previous HTML intact. The tests include reversed figure order and a figure
removed from the metadata while still present in the prose. An additional
fixture quotes a figure marker in inline and fenced code. Both examples remain
readable beside a real figure, and a code example alone cannot supply one.

- The original full-course review covered a 247,666-byte edition of `index.html`
  with SHA-256 `424132c4e8421507dc21590f1ef817198161cc267f2da3f8f3b6c5dd878768d9`.
- Author environment: Python 3.12.16 and markdown-it-py 4.0.0.
- Learner environment: an offline browser. The conceptual course requires
  no model installation, cluster or live lab.

## Original edition’s browser and visual review

Playwright Test opened an isolated copy of the single HTML file in headless
Chrome 159.0.8154.112 with networking and page JavaScript disabled. All
three cases passed at widths of 1440, 390 and 320 pixels and a height of
900 pixels. Each page requested only its own document.

The tests exercised the keyboard skip link, contents disclosure, lesson links
and answer disclosure. They resolved internal links, checked every diagram
label against its enclosing shape and found no horizontal page overflow,
including at 200 percent desktop CSS zoom. Visual inspection covered the
opening and the two new diagrams. Each heat-map cell contains a count, so
readers can interpret it without relying on color. The memory diagram labels
all three allocations in gigabytes. The runner closed its browser and contexts.

To repeat the check with Playwright Test and Chrome available, run
`playwright test --config=tests/playwright.config.cjs` from this directory.
The runner prints its temporary output directories. Each viewport produces
a trace, the isolated HTML and screenshots of the opening, vocabulary, prefill, rounding,
memory budget and workload heat map.

## Revised opening and first two lessons

The earlier edition with the revised opening was 250,332 bytes with SHA-256
`6c41271769bc8df7bfd9429edb97253fa0f2371ef2aa63c3cdd3d9725d77eabd`.
An editorial review checked the introduction against the lesson pattern and
the transition into “Start here.” The freshness check and five builder tests
passed. Playwright checked the offline page at 1440, 390 and 320 pixels. The
heading fit on one line at 1440 pixels, and the page reflowed at both phone
widths. The browser tab and the page displayed the same title. The rendered
Train 18 example matched the lesson source and identified the prompt, the
generated reply and the fixed weights in both platform scenarios.

An independent review traced the Lesson 2 example from text to token IDs and
from a selected token ID back to text. The diagram and practice answer used
the same vocabulary in both directions. The course structure checker passed.
Offline Playwright tests in headless Chrome 159.0.8154.113 passed at all
three widths. Screenshots showed both vocabulary columns and the leading
spaces in the example pieces at each width.
