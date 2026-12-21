# Publication review

The offline edition contains 30 lessons in nine subjects, 32 inline diagrams,
319 glossary entries and a comprehension question with a worked answer in
every lesson. Six guided hours is an author estimate. The station timings,
memory budgets and traffic samples are teaching examples.

## Technical accuracy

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

## English and teaching clarity

A separate editorial reviewer read the course for progression, definitions,
grammar and agreement between examples and exercises. Revisions moved the
rollout and diffusion figures beside the explanations they illustrate,
combined repeated descriptions of startup and clarified the long-context
objective. The memory and speech exercises now test the distinctions taught
in their lessons. The final editorial review passed. Learner outcomes and
reading time have not been measured.

## Source and build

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

- Artifact: `index.html`, 247,666 bytes.
- SHA-256: `424132c4e8421507dc21590f1ef817198161cc267f2da3f8f3b6c5dd878768d9`.
- Author environment: Python 3.12.16 and markdown-it-py 4.0.0.
- Learner environment: an offline browser. The conceptual course requires
  no model installation, cluster or live lab.

## Browser and visual review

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
a trace, the isolated HTML and screenshots of the opening, prefill, rounding,
memory budget and workload heat map.
