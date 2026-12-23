# Portable HTML Creation

Read the bundled portable-html-contract.md for the full ten-check acceptance
contract. It is generated from Design's source reference, not independently
edited. The skill remains usable without Design installed. The maintainer
sync/check helper is not a runtime dependency.

For performance feedback use [the profile](performance-feedback-report.md)
and its `feedback_text.render_html` helper with assets/feedback.html.
Place the shared statistics box after the title block or cover and before
the H1 sections. Keep H2 subheadings and distinct summary boxes. Keep the
bold role and outcome in one list item with a line break between them.
Start from assets/document.html for doc/report,
assets/resume.html for resume,
assets/portfolio.html for portfolio, or assets/presentation.html for presentation.
Replace illustrative page geometry with the resolved settings in every seed.
Replace the example content and theme tokens with the complete
artifact; these are authoring seeds, not finished documents. Escape inserted
text and attributes, and use safe serialization for any embedded data. Never
paste retrieved HTML or scripts directly into executable contexts.

Embed all required CSS, JavaScript, images, SVG and data. Use local system fonts
unless permitted fonts are embedded. No CDN, remote imports, neighboring assets,
fetch initialization, frames, telemetry, prefetch or storage dependency. External
citations may remain ordinary reader-followed links.

Keep essential content in semantic HTML. Presentation enhancement may select
slides after initialization, but all slides must remain readable without JS.
Use real heading/fragment links, visible keyboard focus and safe key handling.
Do not intercept typing or normal browser shortcuts. Print every slide, notes
when requested, and all evidence, independent of the currently selected slide.

Use inline SVG for sharp diagrams and charts; embed raster images as data URLs.
Provide labels and nearby textual explanations. Reflow surrounding prose at
320 CSS pixels; constrain horizontal scrolling to genuinely two-dimensional
content. Respect reduced-motion settings and maintain readable contrast.

For PDF, export using export_pdf.py with print CSS. For direct HTML verification,
use check_html.py and inspect the screenshot/print pages separately. The helper
checks network attempts, relocation, no-JavaScript text and basic reflow; it
does not certify arbitrary interactions, keyboard behavior, visual quality or
data correctness. Exercise every visible control explicitly with Playwright.

The templates deliberately use small native HTML/CSS/JS, not a slide framework.
Add interactive controls only when they help the reader and can be tested.
