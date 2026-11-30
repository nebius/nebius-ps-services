# Theme Discovery

Treat a theme as typography, hierarchy, palette, spacing, shape, density and
imagery. Keep one resolved theme across formats; adapt geometry to each format.

1. Parse brand/entity keywords, design descriptors and explicit color preferences.
   Descriptions such as “quiet editorial layout with warm neutrals and generous
   spacing” can be used directly. Mixed keywords are complementary inputs, not
   a requirement to find one website containing every word.
2. For keywords needing discovery, search broadly enough to identify plausible
   references, then inspect a small relevant set. Prefer official brand sites,
   design systems and media kits. Use supplied theme-source URLs first. Do not
   stop at search snippets; inspect the actual source and its visual appearance.
3. Use exposed documentation/search tools; use Playwright for browser inspection
   when local policy requires it. Look at headings, body text, backgrounds,
   accents, geometry and spacing. A text extract cannot prove exact colors or
   typography. Verify exact values from observed styles/assets when needed.
4. Resolve ambiguous company names only if the choice materially affects the
   result. Stop expanding research once the visual direction is clear. Never
   submit confidential document content as a search query.
5. Record a short task-local theme recipe: source URLs/date, observed cues,
   inferred choices, palette roles, font fallback, spacing and visual density.
   If retrieval fails, use supplied descriptions or a clearly labeled provisional
   interpretation; do not claim verified brand fidelity.

`--theme nebius` or `--theme nvidia` means visual inspiration, not endorsement,
official publication or automatic logo inclusion. Use current sources rather
than a hardcoded brand palette. For example, [Nebius's media kit](https://nebius.com/media-kit)
provides official assets when a logo is actually requested. Observe relevant
asset usage terms; do not recolor a logo merely to satisfy a color preference.

Generic “professional” emphasizes typography, hierarchy, restrained decoration
and useful whitespace. “Technical” emphasizes readable code/data, precise
relationships and navigable detail. These are design directions, not rigid
templates or synonyms for dense text and dark backgrounds.

Apply colors as preferences across accent roles, surfaces and visual categories.
Retain readable foreground/background pairs. Check actual pairs against
[W3C contrast guidance](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html):
4.5:1 for normal text and 3:1 for qualifying large text. Essential graphical cues
need sufficient contrast and a non-color explanation. Never claim full WCAG
conformance from a palette check. Prefer installed/system fonts; disclose
substitutions and embed fonts only when licensing and output support permit.

When theme and color are unspecified, choose them for the content and audience.
The bundled seeds illustrate restrained palettes; they are not mandatory
defaults. Explicit theme, template and color directions take precedence.
