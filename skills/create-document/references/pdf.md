# PDF Export And Inspection

Choose one authoritative PDF source. If a DOCX or PPTX is requested, or a native
Office template controls the result, export that authored artifact. Otherwise
author the chosen doc/report/presentation/resume/portfolio profile in HTML and print it using
Playwright. Multiple exports share facts/theme; geometry can differ by format.

`scripts/export_pdf.py INPUT --output OUTPUT.pdf` handles HTML, DOCX or PPTX.
It never overwrites outputs or installs tools. It reports failures without
copying renderer logs or source content into reusable artifacts.

The HTML route uses [Playwright page.pdf](https://playwright.dev/python/docs/api/class-page#page-pdf)
with print media, print backgrounds and CSS page sizing. Define complete
`@media print` and `@page` rules. Preserve selectable text, working links and
readable graphics. Embedded document outlines/tagging are helpful but do not
constitute PDF accessibility certification.

The Office route uses [LibreOffice headless conversion](https://help.libreoffice.org/latest/en-US/text/shared/guide/start_parameters.html)
with a disposable isolated profile. Set geometry in the native source before
conversion. Do not regenerate a different HTML design and call it an exact
Office export. Missing Office rendering remains an explicit unmet check.

Run `inspect_artifact.py OUTPUT.pdf --render-dir FRESH_DIRECTORY` to produce
one PNG per page with pypdfium2. Open and inspect every PNG. Check page count,
clipping, missing glyphs, overflowing tables, diagram labels, source notes and
blank pages. Validate selectable text separately. After a change, rerender the
affected source and final PDF; an older preview is not current evidence.
