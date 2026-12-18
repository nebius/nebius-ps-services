"""Small native authoring seeds. Adapt layouts/content; never flatten pages to images."""

from pathlib import Path


def _linked_bullet(doc, entry):
    """A reader-activated Word link with editable display text."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    from docx.shared import RGBColor

    paragraph = doc.add_paragraph(style="List Bullet")
    paragraph.paragraph_format.keep_together = True
    if entry.before:
        paragraph.add_run(entry.before)
    link = OxmlElement("w:hyperlink")
    link.set(
        qn("r:id"), paragraph.part.relate_to(entry.url, RT.HYPERLINK, is_external=True)
    )
    run = paragraph.add_run(entry.label)
    run.underline = True
    run.font.color.rgb = RGBColor.from_string("195A85")
    link.append(run._r)
    paragraph._p.append(link)
    if entry.role:
        paragraph.add_run("   ·   ")
        paragraph.add_run(entry.role).bold = True
        paragraph.add_run().add_break()
    if entry.after:
        paragraph.add_run(entry.after)


def _feedback_border(paragraph, *, box=False):
    """Keep the rule or callout in the text flow, including on page breaks."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt

    properties = paragraph._p.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    for side in ("top", "left", "bottom", "right") if box else ("top",):
        edge = OxmlElement("w:" + side)
        for key, value in (
            ("val", "single"),
            ("sz", "5"),
            ("space", "6"),
            ("color", "B4C9DA"),
        ):
            edge.set(qn("w:" + key), value)
        borders.append(edge)
    properties.append(borders)
    if box:
        shade = OxmlElement("w:shd")
        shade.set(qn("w:val"), "clear")
        shade.set(qn("w:fill"), "EFF5FA")
        properties.append(shade)
        fmt = paragraph.paragraph_format
        fmt.left_indent = fmt.right_indent = Pt(8)
        fmt.space_before = Pt(8)
        fmt.space_after = Pt(12)
        fmt.keep_together = True


def _feedback_body(doc, sections):
    overview = doc.add_paragraph()
    _feedback_border(overview, box=True)
    rows = (row for part in sections for row in part.statistics)
    for index, (label, counts) in enumerate(rows):
        if index:
            overview.add_run().add_break()
        overview.add_run(label).bold = True
        overview.add_run(f"   ·   {counts}")
    for index, part in enumerate(sections):
        heading = doc.add_heading(part.heading, 1)
        if index:
            _feedback_border(heading)
        label = doc.add_paragraph()
        label.add_run("Executive summary").bold = True
        label.paragraph_format.keep_with_next = True
        for box in part.summaries:
            if box.project:
                doc.add_heading(box.project, 2)
            paragraph = doc.add_paragraph(box.text)
            _feedback_border(paragraph, box=True)
            if len(part.bullets) == len(part.summaries) == 1:
                paragraph.paragraph_format.keep_with_next = True
        doc.add_heading(part.detail_heading, 2)
        for entry in part.bullets:
            _linked_bullet(doc, entry)


def document(
    path,
    title,
    sections,
    *,
    style,
    page_size,
    orientation,
    accent=None,
    subtitle=None,
    cover_page=False,
):
    from docx import Document
    from docx.shared import Mm, Pt, RGBColor

    feedback = style == "performance-feedback-report"
    if not feedback and style not in {"doc", "report", "resume", "portfolio"}:
        raise ValueError("expected a document style")
    if feedback and (
        not subtitle
        or not sections
        or any(not s.summaries or not s.bullets for s in sections)
    ):
        raise ValueError(
            "a performance report needs a subject, period and nonempty sections"
        )
    if cover_page and not accent:
        accent = {"portfolio": "14665F", "resume": "23435E", "report": "173861"}.get(
            style
        )
    accent = accent or ("203448" if feedback else "4458D5")
    if page_size not in {"A4", "Letter"} or orientation not in {
        "portrait",
        "landscape",
    }:
        raise ValueError("select A4/Letter and portrait/landscape")
    path = Path(path)
    if path.exists() or path.is_symlink():
        raise FileExistsError("stage document into a fresh path")
    doc = Document()
    section = doc.sections[0]
    width, height = (210, 297) if page_size == "A4" else (215.9, 279.4)
    if orientation == "landscape":
        width, height = height, width
        from docx.enum.section import WD_ORIENT

        section.orientation = WD_ORIENT.LANDSCAPE
    section.page_width, section.page_height = Mm(width), Mm(height)
    section.top_margin = section.bottom_margin = Mm(16 if style == "resume" else 20)
    section.left_margin = section.right_margin = Mm(18 if style == "resume" else 22)
    normal = doc.styles["Normal"]
    normal.font.name = "Arial"
    normal.font.size = Pt(11)
    compact = style == "resume" or feedback
    normal.paragraph_format.space_after = Pt(4 if compact else 8)
    normal.paragraph_format.line_spacing = 1.06 if compact else 1.15
    for name in ("Title", "Heading 1", "Heading 2"):
        doc.styles[name].font.name = "Arial"
        doc.styles[name].font.color.rgb = RGBColor.from_string(accent)
    if feedback:
        from docx.oxml.ns import qn

        normal.font.color.rgb = RGBColor.from_string("243749")
        for name, size in (("Title", 21), ("Heading 1", 16), ("Heading 2", 13)):
            profile = doc.styles[name]
            # The stock theme's heading font takes precedence over a named font.
            fonts = profile.element.rPr.rFonts
            for attr in ("asciiTheme", "hAnsiTheme"):
                fonts.attrib.pop(qn("w:" + attr), None)
            profile.font.size = Pt(size)
            profile.font.bold = True
            profile.paragraph_format.keep_with_next = True
            profile.paragraph_format.space_before = Pt(18 if name == "Heading 1" else 5)
            profile.paragraph_format.space_after = Pt(4)
        title_props = doc.styles["Title"].element.pPr
        for border in title_props.findall(qn("w:pBdr")):
            title_props.remove(border)
    if cover_page and not sections:
        raise ValueError("a cover requires body content")
    opening = doc.add_heading(title, 0)
    if cover_page:
        size, offset = {
            "doc": (35, 0.20),
            "report": (38, 0.14),
            "portfolio": (44, 0.26),
            "resume": (32, 0.30),
            "performance-feedback-report": (28, 0.22),
        }[style]
        from docx.enum.text import WD_ALIGN_PARAGRAPH

        section.top_margin = Mm(height * (offset + 0.07))
        if style in {"resume", "performance-feedback-report"}:
            opening.alignment = WD_ALIGN_PARAGRAPH.CENTER
        if style == "portfolio":
            opening.paragraph_format.right_indent = Mm(width * 0.32)
        opening.runs[0].font.size = Pt(size)
        opening.runs[0].bold = True
        opening.paragraph_format.keep_with_next = bool(subtitle)
    if feedback or (cover_page and subtitle):
        line = doc.add_paragraph(subtitle)
        line.paragraph_format.keep_with_next = not cover_page
        if cover_page:
            line.alignment = opening.alignment
            line.runs[0].font.size = Pt(15)
            line.paragraph_format.space_before = Pt(14)
        line.runs[0].font.color.rgb = RGBColor.from_string("425466")
    if cover_page:
        body = doc.add_section()
        body.top_margin = body.bottom_margin
    if feedback:
        _feedback_body(doc, sections)
    else:
        for heading, paragraphs in sections:
            doc.add_heading(heading, 1)
            for paragraph in paragraphs:
                doc.add_paragraph(paragraph)
    doc.core_properties.title = title
    doc.core_properties.author = ""
    doc.core_properties.last_modified_by = ""
    with path.open("xb") as stream:
        doc.save(stream)
    return doc


def presentation(
    path,
    title,
    slides,
    *,
    aspect_ratio,
    accent="4458D5",
    cover_page=False,
    subtitle=None,
):
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.util import Inches, Pt

    path = Path(path)
    if path.exists() or path.is_symlink():
        raise FileExistsError("stage presentation into a fresh path")
    if aspect_ratio not in {"16:9", "4:3"}:
        raise ValueError("expected 16:9 or 4:3")
    deck = Presentation()
    deck.slide_width = Inches(13.333 if aspect_ratio == "16:9" else 10)
    deck.slide_height = Inches(7.5)
    if cover_page:
        if not slides:
            raise ValueError("a cover requires content slides")
        cover = deck.slides.add_slide(deck.slide_layouts[0])
        cover.shapes.title.text = title
        run = cover.shapes.title.text_frame.paragraphs[0].runs[0]
        run.font.bold = True
        run.font.color.rgb = RGBColor.from_string(accent)
        cover.placeholders[1].text = subtitle or ""
    for number, (heading, paragraphs) in enumerate(slides):
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        width = deck.slide_width - Inches(1.2)
        box = slide.shapes.add_textbox(Inches(0.6), Inches(0.5), width, Inches(1.2))
        show_title = not number and not cover_page and title.strip() != heading.strip()
        box.text_frame.word_wrap = True
        box.text_frame.text = f"{title} — {heading}" if show_title else heading
        for paragraph in box.text_frame.paragraphs:
            paragraph.font.size = Pt(34)
            paragraph.font.bold = True
            paragraph.font.color.rgb = RGBColor.from_string(accent)
        body = slide.shapes.add_textbox(
            Inches(0.6), Inches(1.9), width, Inches(4.8)
        ).text_frame
        body.word_wrap = True
        for index, text in enumerate(paragraphs):
            paragraph = body.paragraphs[0] if index == 0 else body.add_paragraph()
            paragraph.text = text
            paragraph.font.size = Pt(24)
            paragraph.space_after = Pt(18)
    deck.core_properties.title = title
    deck.core_properties.author = ""
    deck.core_properties.last_modified_by = ""
    with path.open("xb") as stream:
        deck.save(stream)
    return deck
