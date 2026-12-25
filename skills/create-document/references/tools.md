# Local Tools

Python 3.11+ is required for helpers. Use an existing suitable environment or
announce dependency preparation in an isolated task environment. Install only
selected requirements; helpers never install packages or change applications.
Revalidate direct library APIs before changing pins.

The render requirements build Pillow from the SHA-256-pinned
[upstream ImageMath fix](https://github.com/python-pillow/Pillow/pull/10641)
until a patched release is available. This requires a C compiler and
development headers for Python, libjpeg and zlib. On Debian or Ubuntu, use `build-essential`,
`libjpeg-dev`, `zlib1g-dev` and headers matching the selected Python. On macOS,
use Xcode Command Line Tools and Homebrew `jpeg-turbo`. If the compiler cannot
find JPEG, set `CPPFLAGS` and `LDFLAGS` to include its header and library paths.
See [Pillow build instructions](https://pillow.readthedocs.io/en/stable/installation/building-from-source.html).

| Route | Python requirements | Additional capability |
| --- | --- | --- |
| HTML and HTML-derived PDF | scripts/requirements-html.txt and scripts/requirements-render.txt | Local Chromium/Chrome or Playwright's installed Chromium |
| DOCX | scripts/requirements-docx.txt and scripts/requirements-render.txt | LibreOffice for actual rendering |
| PPTX | scripts/requirements-pptx.txt and scripts/requirements-render.txt | LibreOffice for actual rendering |
| PDF page inspection | scripts/requirements-render.txt | None; PDFium is packaged by pypdfium2 |
| Markdown/options/sync | Standard library | Intended Markdown viewer for visual checks |

Example isolated setup (use actual task paths, not literal placeholders):

```bash
python3 -m venv /absolute/task-directory/venv
/absolute/task-directory/venv/bin/python -m pip install -r scripts/requirements-html.txt -r scripts/requirements-render.txt
```

The current browser/Office helper discovers standard Linux executables and
macOS application locations. An explicit export helper executable path may
select another installation. Playwright may use its own installed Chromium.
No browser download is automatic. Do not silently install LibreOffice or alter
global applications to remove a QA limitation.

For Word reports, prepare the DOCX and render requirements together. A verified
temporary LibreOffice distribution can supply `soffice` on the task's private
`PATH`. Keep that environment for preflight, export and page inspection.
Clean up task-owned mounts and files after review. If rendering is unavailable,
hold the performance report and explain which capability is missing.

## Helper Commands

Capture the invocation directory first. Run option resolution there using
the absolute skill script path, or pass that directory as `cwd` to
`resolve(options, cwd=invocation_dir, selections=choices)`. This preserves
the user's checkout and relative paths even when staging files elsewhere.
The remaining examples use paths relative to the skill folder.

```bash
python /absolute/skill/scripts/resolve_options.py /absolute/task-directory/request.json
python /absolute/skill/scripts/resolve_options.py /absolute/task-directory/preferences.json --normalize-only
python /absolute/skill/scripts/resolve_options.py /absolute/task-directory/preferences.json --selections /absolute/task-directory/choices.json
python scripts/preflight.py --format html,pdf
python scripts/preflight.py --format docx,pdf --pdf-source docx
python scripts/check_html.py /absolute/task-directory/report.html --screenshots /absolute/task-directory/new-previews --expect-text "Key finding"
python scripts/export_pdf.py /absolute/task-directory/report.html --output /absolute/task-directory/report.pdf
python scripts/inspect_artifact.py /absolute/task-directory/report.pdf --render-dir /absolute/task-directory/new-pages
python scripts/inspect_artifact.py /absolute/task-directory/report.pdf --expected-pages 3
python scripts/inspect_artifact.py /absolute/task-directory/report.docx
```

Each helper has private `--help`; these are not additional skill flags.
The first options command requires a brief with concrete format, style and
applicable geometry after any performance defaults. Alternatively normalize
preferences, select missing settings and validate with a separate choices file. Normalization
alone is not authoring readiness. For explicit counts, inspect PDF/HTML print
and Office-rendered PDF with `--expected-pages`; PPTX also supports a native
slide-count check. DOCX XML alone cannot establish pagination.
Options/preflight/checks return structured summaries, with 0 for success and
2 for invalid/unavailable operation. Export success is not visual QA success.
Rendering may create task-owned previews; do not deliver them unless requested.
Use the viewer/image tool to inspect all produced PNGs.

The offline browser helper allows the source file and embedded data only,
blocks other requests and WebSockets, and reports attempted activity. It uses
a fresh isolated context, not a personal browser profile. It is a bounded
observation tool, not a security sandbox or proof against delayed malicious
scripts. Only run it on task-authored/reviewed HTML. Review templates as data
and rebuild trusted interaction before execution.

Office checks reject macros, unsafe external relationships and embedded objects.
Native chart workbooks receive a bounded nested package check with shared size
and entry-count limits. XML must be UTF-8 without DTDs or entity declarations;
unsupported encodings fail explicitly. Rendering is local and does not prove
identical output in every Office application.

HTML-only preflight also checks PDF inspection libraries: complete printing
and page-count verification require a temporary PDF even when it is not a
requested deliverable. Markdown-only output does not require that route.

## Source Maintenance And Evaluations

From the source catalog, `python create-document/scripts/sync_html_contract.py`
refreshes the bundled HTML contract. `--check` compares bytes without writes.
This is source maintenance only; an installed standalone skill does not need
its sibling source. Do not edit the bundled copy independently.

Run focused tests with `python -B -m unittest discover -s scripts -p 'test_*.py'`.
Run render tests with the declared dependencies and available Chrome; missing
capabilities are reported as skips, not passes. Review every generated page
separately before claiming output quality. Trigger/quality cases live in evals/.

Source CI runs helper tests, lint and bundled HTML-contract parity. Its isolated
environment installs the declared Python requirements and Chromium using
[Playwright's CI setup](https://playwright.dev/python/docs/ci); HTML/PDF preflight
must succeed before tests. Office/Markdown structure checks run independently
of Chromium. Office rendering remains an explicit skip when LibreOffice is
unavailable. CI checks do not replace visual inspection or native skill evals.

References: [Playwright PDF](https://playwright.dev/python/docs/api/class-page#page-pdf),
[PDFium Python API](https://pypdfium2.readthedocs.io/en/stable/python_api.html),
[python-docx](https://python-docx.readthedocs.io/en/latest/),
[python-pptx](https://python-pptx.readthedocs.io/en/latest/).
