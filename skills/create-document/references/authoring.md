# Authoring And Verification

Use one outline, source list, semantic visual inventory and theme recipe for
all exports. Keep them task-local and small. The host agent writes the content;
there is no required universal document model or hosted generation service.

## Content Profiles

| Style | Reader journey |
| --- | --- |
| doc | Purpose, organized explanation or procedure, examples, references. Adapt to memo, manual, proposal or other requested subtype. |
| report | Scope/period, findings, evidence, implications and methodology. State units, definitions, missing data and estimates. |
| performance-feedback-report | Full name and period, one box of included totals, then personal executive summaries and linked evidence. Only GitHub uses project summaries and PR roles. Follow [the profile](performance-feedback-report.md) and hold all exports on any source or review gap. |
| presentation | A narrative sequence with one primary message per slide, readable supporting evidence and a conclusion appropriate to the audience. |
| resume | Role-relevant qualifications, experience, education, skills and supported achievements; use resume.md. |
| portfolio | Selected case studies connecting role, process, deliverables and supported outcomes; use portfolio.md. |

Write complete, accurate content before fitting it. Split or reorganize material
before shrinking text. Preserve qualifying statements and source coverage during
condensation. Never substitute marketing language for a technical explanation.
Use meaningful titles, consistent terms and natural prose. Add contents only
when they help navigation; an explicit contents flag overrides that judgment.

## Visuals And Sources

Assign each visual exactly one semantic category: diagram, image, table or
chart. Honor exclusion flags in covers, body, appendices and templates. Native
PowerPoint shapes may be diagrams; rasterizing them does not change category.
Do not use table cells merely to arrange prose. When all visual types are
excluded, rely on headings, paragraphs and lists.

Charts must retain actual values, units, denominators, time windows and sources.
Differentiate zero, missing and unavailable data. Never fabricate statistics.
Provide complex visuals with explanations of their meaningful relationships
or trends; [W3C complex-image guidance](https://www.w3.org/WAI/tutorials/images/complex/)
explains why a short image name is insufficient.

Use user-provided images first. For public images, verify relevant usage rights
and retain required attribution. Use available image-generation tools for
requested synthetic illustrations, not fabricated documentary evidence.
If useful imagery cannot be obtained, state the limitation; do not claim an
explicit visual preference was fulfilled by an empty placeholder.

Automatic citations accompany sourced factual claims. Inline citations sit near
claims; endnotes use traceable references at the end. Citation suppression does
not waive factual verification or required asset attribution. Do not expose
confidential source URLs or content to unintended recipients.

## QA And Delivery

- Preflight every requested authoring/export/inspection route. Use isolated,
  declared dependencies; don't change system applications automatically.
- Author into task-owned staging when revising existing files. Preserve inputs
  and original outputs until replacements are verified.
- Validate file structure, content coverage, counts, theme consistency and
  visual-category policy. File existence and extracted text do not prove layout.
- Render every PDF page and Office slide/page. Open all resulting images and
  inspect clipping, overlap, spacing, pagination, fonts, captions and charts.
  Fix and rerender defects. Office XML inspection cannot replace Office render QA.
- For HTML, run all ten checks in the bundled portability contract; keep
  screenshot and actual print evidence separate. Record tested browser versions.
- Compare multi-format headings, key facts, tables/chart values and references
  against the shared outline. Pagination may differ unless an exact count is
  requested for each paginated export. Missing facts are not acceptable.
  Check native Office editability independently of screenshots.
- For performance reports also review every claim, attribution, link and sentence.
  Verify each selected source is complete and recheck corrected outputs before delivery.
- Only deliver requested final files and necessary assets. Report each failed
  or unverified route. Clean exact owned staging/renders after inspection;
  retain failed evidence only with a reason and cleanup owner/deadline.

Choose speaker notes from the intended presenting workflow when unspecified;
honor explicit inclusion/exclusion. When included, use native PPTX notes; use clearly
separated note sections in HTML/Markdown and paginated PDF notes. Do not hide
essential audience content in notes. Match requested page/slide counts to the
actual output, including references and separately paginated notes.
