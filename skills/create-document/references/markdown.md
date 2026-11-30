# Markdown

Create readable Markdown with meaningful headings, paragraphs, lists, links
and ordinary pipe tables when enabled. Presentation style uses one slide
heading per section, separated by horizontal rules; it is a slide outline,
not a promise of a specific slideshow renderer.

Markdown cannot reliably enforce colors, fonts, page size, pagination or
interactive presentation controls. Express the theme through structure,
language and visual assets; explain those limits rather than embedding a
large HTML application in an .md file.

Store needed image/diagram/chart files in a neighboring `<stem>.assets/`
directory with relative links. Deliver that directory with the Markdown file.
Check paths after relocating the complete package. Images must have useful
alternative text, and complex visuals need explanatory prose. A diagram image
remains allowed under --no-images unless diagrams are also excluded.
Do not rely on Mermaid rendering unless the user specifies a capable reader.

Use inline Markdown links or an end reference list for citations. A contents
section uses real heading anchors checked against the intended reader. Speaker
notes, when included in the resolved brief, are clearly labeled sections. Validate content coverage,
links, assets and rendering in the intended viewer when available; report
viewer limitations separately from text checks.
