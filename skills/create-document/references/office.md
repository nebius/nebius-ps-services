# DOCX And PPTX

Use Python libraries directly; no installed document/presentation skill is
required. Read the relevant current official API when extending the examples.

## DOCX

Use [python-docx](https://python-docx.readthedocs.io/en/latest/user/documents.html)
to create native paragraphs, heading styles, lists and tables. A compatible
DOCX template can be opened directly, retaining styles, sections and headers.
Inspect and remove template sample content deliberately; never wipe useful
layout or retain unintended private material. Other formats are visual references.

Start from assets/office_starters.py's document function, supplying the resolved
document style, page size and orientation. Its resume profile uses compact
native text. Its portfolio profile uses case-study headings. For performance
feedback use the [summary and evidence workflow](performance-feedback-report.md)
with the validated subtitle and sections. Keep the combined statistics in one
shaded paragraph. Use a [line break](https://python-docx.readthedocs.io/en/latest/api/text.html#docx.text.run.Run.add_break)
after the bold role inside each PR bullet. Keep headings, summary paragraphs,
section rules and links editable. Set page dimensions,
margins, typography and palette from the resolved brief. Use real heading levels,
captions and hyperlinks where needed. Tables need deliberate widths, repeated
headers for long tables and flexible row heights. Use semantic text rather than
page screenshots. Charts/diagrams may be embedded graphics with explanations;
DOCX chart editability is not promised by this baseline library route.

## PPTX

Use [python-pptx](https://python-pptx.readthedocs.io/en/latest/user/quickstart.html)
for native text, shapes and tables. Compatible template decks supply masters and
layouts; map layouts by inspected names/placeholders rather than assuming
template-specific numeric indices. Do not execute macros or embedded objects.

Without a cover, keep the deck title visible alongside a distinct first
heading. Use a matching first heading to avoid repetition on a tight slide.

Use 16:9 or 4:3 dimensions. Keep one main message per slide and split crowded
content instead of shrinking it to unreadable size. Prefer native shapes for
simple diagrams and [native charts](https://python-pptx.readthedocs.io/en/latest/user/charts.html)
where supported, preserving chart data. Include native notes when the resolved
brief calls for them; explicit --no-notes always excludes them.
Use images for photos/complex artwork, not entire text-heavy slides.

The starter is a small authoring example. Adapt content/layout to the brief;
do not use sample bullets as a substitute for complete work. Supported templates
are ordinary DOCX/PPTX files, not macro-enabled or arbitrary executable packages.

## Render And Inspect

Run inspect_artifact.py for ZIP/XML and content sanity, then export through
LibreOffice into a fresh task directory using export_pdf.py. Render the PDF to
images using inspect_artifact.py and visually review every page/slide. Inspect
native text/tables/charts separately to confirm editable content. Native Office
applications may render fonts/layout differently; identify the tested renderer.

LibreOffice uses an isolated profile and bounded subprocess; no persistent
interactive session is reused or terminated. The helper rejects macros,
embedded objects and automatic external relationships before conversion.
It is not a security sandbox for arbitrary hostile documents. When LibreOffice
is unavailable, report render QA unavailable; do not imply structural checks
proved visual fidelity. Do not automatically install a system Office application.
