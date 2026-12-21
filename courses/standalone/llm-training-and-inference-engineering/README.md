# LLM Training and Inference Engineering

[Open the textbook](index.html). The complete course works offline from that
single file. Start with a short prompt, follow a model through training, then
trace what happens when the model receives a request. Compare training, prefill
and decode on the same tokens, divide a worker’s memory between weights, working
space and cache, then use a heat map of 100 requests to test a serving choice.

The course assumes you have typed a prompt. You can read it without programming
experience, special hardware or an account. Each lesson includes a worked example
and a short question with an answer you can reveal.

## Authoring

Edit the [lesson text](COURSE.md), glossary, references and diagrams in this
directory. When adding, moving or renaming a lesson, update its heading in the
[syllabus](SYLLABUS.md) and its title and subject position in the
[course metadata](reference/course.json). Register each lesson’s figures in
the order they appear in its explanation. The [publication review](PUBLICATION-REVIEW.md)
records the checks on the delivered edition. The project contract is in
[requirements](docs/requirements.md) and [design](docs/design.md).

The build checks the syllabus against the table of contents. Put each figure
in its own Markdown paragraph in **How it works**, with the registered caption
and path. Figure syntax in a code example appears literally. An omitted or
misplaced figure stops the build before it replaces the previous textbook.

With Python 3.10 or later and the dependency in `requirements-build.txt`
available, run `./build-courses.sh` from this directory. To check freshness
without changing files, run `python3 -B tools/build_course_html.py --check`.
Run `python3 -B -m unittest discover -s tests -p test_build.py` to exercise
the authoring checks on disposable copies. The browser check is described in
the publication review. Readers need only the generated HTML.
