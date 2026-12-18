# Cover pages

Use one opening before contents only for an explicit cover request. Keep
the title inline with substantive content otherwise, including on slide one.
Adapt inherited covers instead of duplicating them. When disabled, move useful
information into the body and remove the standalone template cover in the output.

Use the resolved title, one clear secondary line and a small group of relevant
details. Derive a purpose line from the brief if identifying details are absent.
Omit unsupported fields. Match the body typography, color, language and geometry.
Use generous space, strong contrast and deliberate line breaks. Apply visual
exclusions and asset permissions here too. Never add a logo automatically.

| Style | Composition and example |
| --- | --- |
| doc | Left-align a strong title above a short purpose line. Group author, organization, version and date below. Example “Field guide” with “Designing accessible public spaces”. |
| report | Anchor the title high on the page. Group period, preparer, recipient and date separately. Example “Transit review” with “Spring 2026 · Planning team”. |
| presentation | Use a bold title and concise subtitle with presenter, event and date. Allow a relevant image with clear text contrast. Example “Moving together” with “The next decade of transit”. |
| resume | Use a quiet name-led layout with role and concise positioning. Keep name and supplied contact details in the body too. Avoid a cover letter or decorative graphics. |
| portfolio | Pair an oversized name or collection title with discipline, selected years and portfolio link. Feature one approved project image when useful and allowed. |
| performance-feedback-report | Use the dated title and verified employee and period in restrained type. Move the existing opening intact. Keep all linked evidence in the body. |

## Layout and checks

- Count the opening in exact totals. Exclude it from contents entries and
  visible numbers. Where numbers exist, start at 1 immediately after the
  cover, including contents. Match TOC references and visible totals to that
  sequence. Leave unnumbered bodies alone. Clarify incompatible requirements
  such as a mandatory numbered academic title page.
- For native starters pass `cover_page=brief["cover_page"]` and a factual
  `subtitle`. Supply only substantive sections or slides. In numbered templates
  isolate the DOCX body in a new section with independent numbering starting
  at 1 (reuse the seed body section). For PPTX hide title numbering and set
  the initial slide number to zero. Check master and footer inheritance.
- For HTML use the seed's `cover` class on the opening header, or insert
  `<section class="slide cover" id="cover"><h1>Field guide</h1><p>Urban design</p></section>`
  before the first content slide. Replace sample text, keep one h1 and
  move substantive introductory text outside the cover. Use the same semantic
  markup with JavaScript disabled. Print without browser headers and footers.
- Markdown uses an opening title and metadata block separated by a blank
  line and horizontal rule from the body. No physical page guarantee.
- Inspect every rendered export. Confirm one unclipped opening, body or
  contents on the next page, no duplicate title slide or blank page, and
  correct numbers after the cover. Check navigation, print and offline HTML.

## Guidance

[Word covers](https://support.microsoft.com/en-us/office/add-a-cover-page-in-word-79df80ec-266d-46d6-9382-6d70f1d13777),
[Word numbering](https://support.microsoft.com/en-us/office/start-page-numbering-later-in-your-document-c73e3d55-d722-4bd0-886e-0b0bd0eb3f02),
[PowerPoint numbering](https://support.microsoft.com/en-au/powerpoint/insert-or-change-the-slide-numbers-date-or-footer-for-on-screen-slides-in-powerpoint)
and [report front matter](https://pressbooks.bccampus.ca/communicating/chapter/31-report-formatting/)
inform these defaults. [APA student papers](https://apastyle.apa.org/instructional-aids/student-title-page-guide.pdf)
illustrate a different numbering requirement.
