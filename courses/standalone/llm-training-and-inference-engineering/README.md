# LLM Training and Inference Engineering

[Open the textbook](index.html). The complete course works offline from that
single file. Start with a short prompt, follow a model through training, then
trace what happens when the model receives a request. The sections on
quantization and serving build from simple examples to engineering tradeoffs.

The course assumes you have typed a prompt. You can read it without programming
experience, special hardware or an account. Each lesson includes a worked example
and a short question with an answer you can reveal.

## Authoring

Edit the [lesson text](COURSE.md), glossary, references and diagrams in this
directory. When adding, moving or renaming a lesson, update its heading in the
[syllabus](SYLLABUS.md) and its title, subject position and diagram mapping
in the [course metadata](reference/course.json). The [publication review](PUBLICATION-REVIEW.md)
records the checks on the delivered edition. The project contract is in
[requirements](docs/requirements.md) and [design](docs/design.md).

The build checks every subject and lesson heading in the syllabus against the
table of contents, including its title and position.

With Python 3.10 or later and the dependency in `requirements-build.txt`
available, run `./build-courses.sh` from this directory. To check freshness
without changing files, run `python3 -B tools/build_course_html.py --check`.
Run `python3 -B -m unittest discover -s tests -p test_build.py` to exercise
the authoring checks on disposable copies. The browser check is described in
the publication review. Readers need only the generated HTML.
