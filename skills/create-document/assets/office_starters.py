"""Small native authoring seeds. Adapt layouts/content; never flatten pages to images."""

from pathlib import Path


def document(path, title, sections, *, style, page_size, orientation, accent="4458D5"):
    from docx import Document
    from docx.shared import Mm, Pt, RGBColor

    if style not in {"doc", "report", "resume", "portfolio"}:
        raise ValueError("expected a document style")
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
    normal.paragraph_format.space_after = Pt(4 if style == "resume" else 8)
    normal.paragraph_format.line_spacing = 1.06 if style == "resume" else 1.15
    for name in ("Title", "Heading 1", "Heading 2"):
        doc.styles[name].font.name = "Arial"
        doc.styles[name].font.color.rgb = RGBColor.from_string(accent)
    doc.add_heading(title, 0)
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


def presentation(path, title, slides, *, aspect_ratio, accent="4458D5"):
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
    for heading, paragraphs in slides:
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        width = deck.slide_width - Inches(1.2)
        box = slide.shapes.add_textbox(Inches(0.6), Inches(0.5), width, Inches(1.2))
        box.text_frame.text = heading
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
