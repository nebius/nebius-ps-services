# Options And Output Rules

The public interface is inventoried in SKILL.md. Extract structured options
from the request; the helper validates that extraction, not natural language.
Do not execute the request string. Pass a JSON object to `resolve_options.py`;
keys use underscores instead of hyphens. Repeatable `input` and `theme_source`
are arrays. `format` and `color` accept comma-separated strings or arrays.
Boolean pairs use `diagrams: true` / `no_diagrams: true`, and similarly for the
other pairs. Omitted/null values are unspecified. Unknown keys fail.
The `input` and `theme_source` lists may be empty to express no preference.
An explicit performance `sources` or `repo` list must be nonempty. Empty strings,
booleans, numbers and objects are invalid sources. Unresolvable named-home paths fail
with an actionable input error before authoring.

Normalize preferences with `--normalize-only`; this preserves unspecified
values and does not select formats, style, dimensions or output paths. The host
agent then chooses suitable settings from the brief, audience, content and
template. For performance feedback, omit generic host guesses to retain the
profile defaults. Pass choices as a second JSON file using `--selections`, or
pass the preferences directly. Final validation requires style, formats and
applicable geometry before authoring. These are private helper controls, not
public skill flags. Do not pass the normalizer's returned mode strings as
boolean switches: both input files use the public option-key convention above.

Keep supplied preferences distinct from agent selections. Explicit values and
positive/negative switches override the corresponding selections. `auto` for
length/citations, nulls and empty supported lists express no preference.
Literal text such as a title of "auto" remains explicit. Invalid values fail.
Choose all other unspecified presentation preferences semantically, without
requesting confirmation for routine choices. Output preservation, attribution
and confidentiality rules are constraints, never optional preferences.

## Precedence And Compatibility

1. An explicit flag overrides inferred preferences. Translate an unambiguous
   natural-language request into the same option when no flag supplies it.
   Clarify contradictory explicit instructions; never silently choose one.
2. A personal performance feedback report selects `performance-feedback-report`.
   Benchmark and system performance reports remain ordinary reports.
   A resume request selects resume;
   a portfolio document selects portfolio; slide-deck intent selects presentation.
   HTML alone does not imply presentation. One style applies to all outputs.
3. PDF, HTML and Markdown support all styles. DOCX supports doc/report/resume/
   portfolio/performance-feedback-report. PPTX supports presentation only. Portfolio decks use presentation
   style and portfolio content guidance. DOCX+HTML can use any document style.
   DOCX+PPTX requires separate requests. Reject incompatible combinations.
4. Opposing positive/negative flags fail. Positive visuals resolve to
   `emphasize`, negative to `exclude`, omitted to `auto` before profile defaults, including notes and
   contents. Notes are presentation-only; page size/orientation apply to all
   document styles; aspect ratio is presentation-only. Geometry is unnecessary
   for Markdown-only document output and cannot guarantee Markdown appearance.

## Cover preference

Map explicit requests for a cover, title page or dedicated title slide to
`cover_page: true` and explicit exclusions to `no_cover_page: true`.
A title alone never enables a cover. Opposing switches fail. Normalization
preserves omission as null. Final resolution uses only user intent and
defaults to false for every style regardless of host or template choices.
Discard host cover suggestions before checking the page budget.
Reject a one-page total with a separate cover. Follow [cover layouts](covers.md).

## Performance Preferences

Only this style accepts `since`, `user`, `repo` and `sources`. Extract each at
most once. Reject bare, repeated or empty selectors before connector reads.
Use nonempty comma-separated strings or lists for repositories and sources.
Translate unambiguous GitHub repository URLs in prose to `OWNER/REPO`.
An explicit list replaces the checkout. Deduplicate names case-insensitively
in first-seen order. A supplied repo requires GitHub in any explicit source
list. Excluding GitHub skips checkout discovery entirely.

Without a list, resolve once from the user's invocation directory, including
subdirectories of a [Git worktree](https://git-scm.com/docs/git-rev-parse).
Use the [local fetch URL](https://git-scm.com/docs/git-config) of `origin`,
or one unambiguous target across remotes if `origin` is absent. Accept
[GitHub HTTPS and SSH](https://docs.github.com/en/get-started/git-basics/about-remote-repositories)
forms such as `https://github.com/example/core.git`, `git@github.com:example/core.git`
and `ssh://git@github.com/example/core.git`. Never expose raw remote URLs or
infer account access from Git. Resolve ambiguous targets with `--repo`.
If no supported checkout is available, keep Jira and Confluence by default.
Tell the user GitHub was omitted and how to supply a repository. If GitHub
was explicitly requested, obtain a repository before proceeding.

Only final resolution adds brief length, a simple professional theme, inline links,
Letter portrait, DOCX, the dated title and six exclusions when unspecified.
The default parent is `~/Documents/` even for other compatible exports.
Explicit relative paths still resolve against cwd. Source links are content
even with citations suppressed. See the [performance profile](performance-feedback-report.md)
for date, authentication, coverage and publication requirements.

## Length And Exact Pagination

`--length` controls depth only: auto/brief/standard/detailed. Numeric length
values such as `"2 pages"` or `"4 slides"` fail with guidance to use
`--num-of-pages`; there is no alias. Translate unambiguous natural-language
page/slide requests to `num_of_pages` when no explicit flag supplies it.

`--num-of-pages N` requests exactly N pages, not a ceiling or approximate target.
Extract a supplied whole number as a JSON integer. Omitted, null or a bare flag
means no count preference; do not consume the next flag as its value. Supplied
zero, negatives, fractions, booleans or malformed text fail. A bare flag does
not erase a clear count elsewhere in the request. Other value-taking flags
still require their documented value when present.

Count every cover, contents page, appendix, reference page and separately
paginated note. For presentations, one slide represents one page; native
speaker notes add no pages unless separately paginated in an export. Each
paginated output must meet the count independently. An explicit count and
qualitative length must both be honored; explain a genuine conflict.

Verify PDF page counts directly, DOCX through its actual rendered PDF, PPTX
slide counts plus rendered output, and HTML through a temporary print PDF.
Report the renderer and chosen geometry; editable Office pagination may vary
between applications. Markdown-only numeric requests fail; with mixed exports,
Markdown shares content but has no promised page count. Never add an unrequested
delivered PDF solely to make Markdown paginated.

Write accurate content first, then select and organize relevant material,
adjust spacing and introduce useful page breaks. Never fabricate facts, add
blank/filler pages, shrink text until unreadable or discard essential evidence
to hit a count. If the sources and constraints cannot support it, explain the
conflict before claiming delivery. With no count preference, let content and
readability determine length; do not enforce a universal one-page resume or
fixed number of portfolio projects.

## Output Names And Revisions

With no output option, use a safe title-derived stem in cwd except for the
performance profile above. A single-format
output may name an exact matching file. Multiple formats accept an extensionless
stem or directory. An existing directory or trailing slash selects a directory;
append the title-derived stem. A filename extension must match the only format.
Deduplicate repeated formats in first-occurrence order.

All output paths must differ from local inputs and the template. Refuse any
existing output or dangling symlink and paths traversing symlinked directories.
Do not silently add version numbers or overwrite unrelated work. For an explicit
revision, generate into a fresh task-owned staging directory and replace the
authorized file only after checking that its original bytes have not changed.
Outside performance feedback, independent successful exports may be delivered after a partial failure, with
each failed or unverified output named accurately.

PDF exports publish completed staged bytes with an exclusive hard link on the
destination filesystem. Unsupported filesystems fail without falling back to a
partial copy or removing a competing output.

Native templates control styles/layouts where compatible. Other supported
formats are visual references, not promises of exact conversion. Explicit
theme/color choices override the corresponding appearance; retain everything
else useful. Resolve a conflicting native template/style before authoring.
Use only the intended content from a template: remove samples, private metadata,
comments and inherited notes that are not meant for the recipients.

The helper's JSON is a task-local resolved brief, not a public document schema.
It reports settings and output paths; it does not create artifacts or apply
themes. Do not persist private source material in reusable skill files.
