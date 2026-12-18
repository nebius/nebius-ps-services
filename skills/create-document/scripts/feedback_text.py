"""Default portable HTML and Markdown from the reviewed performance outline."""

from html import escape
from pathlib import Path
import re
from string import Template


def render_html(brief, subtitle, sections):
    """Return offline HTML, also used for PDF when Office is not the source."""
    size, orientation = brief["page_size"], brief["orientation"]
    if size not in ("Letter", "A4") or orientation not in ("portrait", "landscape"):
        raise ValueError("invalid feedback print geometry")
    if not sections:
        raise ValueError("no reportable work")
    overview = "\n".join(
        f"<p><strong>{escape(label)}</strong>   ·   {escape(counts)}</p>"
        for section in sections
        for label, counts in section.statistics
    )
    parts = []
    for section in sections:
        compact = (
            ' class="compact"'
            if len(section.bullets) == len(section.summaries) == 1
            else ""
        )
        parts.append(f"<section{compact}><h1>{escape(section.heading)}</h1>")
        parts.append('<p class="label"><strong>Executive summary</strong></p>')
        for box in section.summaries:
            parts.append('<div class="summary">')
            if box.project:
                parts.append(f"<h2>{escape(box.project)}</h2>")
            parts.append(f"<p>{escape(box.text)}</p></div>")
        parts.append(f"<h2>{escape(section.detail_heading)}</h2><ul>")
        for item in section.bullets:
            role = (
                f"   ·   <strong>{escape(item.role)}</strong><br>" if item.role else ""
            )
            parts.append(
                f'<li>{escape(item.before)}<a href="{escape(item.url)}">'
                f"{escape(item.label)}</a>{role}{escape(item.after)}</li>"
            )
        parts.append("</ul></section>")
    seed = Path(__file__).resolve().parents[1] / "assets" / "feedback.html"
    return Template(seed.read_text(encoding="utf-8")).substitute(
        title=escape(brief["title"]),
        subtitle=escape(subtitle),
        cover=' class="cover"' if brief["cover_page"] else "",
        page_size=size,
        orientation=orientation,
        overview=overview,
        sections="\n".join(parts),
    )


def _inline(text):
    # Keep titles, paths and evidence literal, including link-like source text.
    literal = escape(" ".join(text.splitlines()), quote=False)
    literal = re.sub(r"([\\`*_{}\[\]|~])", r"\\\1", literal)
    # A summary is at the start of a quoted line. Escape block syntax too.
    if literal.startswith(("# ", "##", "-", "+", "=")):
        return "\\" + literal
    return re.sub(r"^(\d{1,9})([.)])(?=\s|$)", r"\1\\\2", literal)


def _markdown_bullet(item):
    link = f"[{_inline(item.label)}](<{escape(item.url, quote=False)}>)"
    role = f"   ·   **{_inline(item.role)}**  \n  " if item.role else ""
    return f"- {_inline(item.before)}{link}{role}{_inline(item.after)}"


def render_markdown(brief, subtitle, sections):
    if not sections:
        raise ValueError("no reportable work")
    parts = [f"**{_inline(brief['title'])}**", _inline(subtitle)]
    if brief["cover_page"]:
        parts.append("---")
    parts.append(
        "  \n".join(
            f"> **{_inline(label)}**   ·   {_inline(counts)}"
            for section in sections
            for label, counts in section.statistics
        )
    )
    for index, section in enumerate(sections):
        if index:
            parts.append("---")
        parts.extend((f"# {section.heading}", "**Executive summary**"))
        for box in section.summaries:
            if box.project:
                parts.append("## " + _inline(box.project))
            parts.append("> " + _inline(box.text))
        parts.append("## " + section.detail_heading)
        parts.append("\n".join(_markdown_bullet(b) for b in section.bullets))
    return "\n\n".join(parts) + "\n"
