"""Assemble the standalone textbook from its Markdown, metadata and passive SVGs."""

from html import escape
import json
import math
from pathlib import Path
import re
from xml.etree import ElementTree

from markdown_it import MarkdownIt
from markdown_it.token import Token

from course_checks import check_reader_links, check_syllabus
from publication import contained_path


PUBLICATION_ROOT = Path(__file__).resolve().parents[1]
INVENTORY = "directory"
MAX_FILE_BYTES = None
MAX_SITE_BYTES = None
MARKDOWN = MarkdownIt("commonmark", {"html": False})
FIELDS = ("Objective", "How it works", "Practice", "Mental model")
FIELD_CLASSES = ("lesson-outcome", "how-it-works", "practice-links", "mental-model")


def markdown_body(root: Path, name: str, title: str) -> str:
    source = (root / name).read_text(encoding="utf-8")
    first, _, body = source.partition("\n")
    if first != f"# {title}" or not body.strip():
        raise ValueError(f"{name} needs its declared title and body")
    return body.strip()


def rendered_resources(root: Path) -> str:
    body = markdown_body(root, "RESOURCES.md", "Official references")
    tokens = MARKDOWN.parse(body)
    for token in tokens:
        if token.type in ("heading_open", "heading_close"):
            if token.tag != "h2":
                raise ValueError("References must be grouped under topic headings")
            token.tag = "h3"
    return MARKDOWN.renderer.render(tokens, MARKDOWN.options, {})


def render_diagram(root: Path, diagram: dict) -> str:
    path = diagram["path"]
    caption = diagram["caption"]
    if not re.fullmatch(r"reference/diagrams/[a-z0-9-]+\.svg", path):
        raise ValueError(f"Invalid diagram path: {path}")
    svg = contained_path(root, path).read_text(encoding="utf-8").strip()
    if "<?" in svg or "<!" in svg:
        raise ValueError(f"Unexpected XML declaration in {path}")
    tree = ElementTree.fromstring(svg)
    permitted = {"svg", "title", "desc", "rect", "text", "path"}
    attributes = {
        "viewBox", "role", "aria-labelledby", "font-family", "id", "x", "y",
        "width", "height", "rx", "fill", "stroke", "font-size", "font-weight",
        "d", "stroke-width",
    }
    for node in tree.iter():
        if (node.tag.removeprefix("{http://www.w3.org/2000/svg}") not in permitted
                or set(node.attrib) - attributes
                or any("url(" in value.lower() for value in node.attrib.values())):
            raise ValueError(f"Unsupported content in {path}")
    if (tree.tag != "{http://www.w3.org/2000/svg}svg"
            or tree.findtext("{*}title") != caption or not tree.findtext("{*}desc")):
        raise ValueError(f"Missing or mismatched diagram description: {path}")
    return f'<figure class="concept">{svg}<figcaption>{escape(caption)}</figcaption></figure>'


def render_illustrated_text(root: Path, body: str, diagrams: list[dict]) -> str:
    env = {}
    tokens = MARKDOWN.parse(body, env)
    image_paragraphs = [
        i for i, token in enumerate(tokens)
        if token.type == "inline" and token.level == 1
        and tokens[i - 1].type == "paragraph_open"
        and token.children and len(token.children) == 1 and token.children[0].type == "image"
    ]
    expected = [f'![{d["caption"]}]({d["path"]})' for d in diagrams]
    if [tokens[i].content for i in image_paragraphs] != expected:
        raise ValueError("Missing, repeated or misplaced diagram: use registered inline diagrams in lesson order")

    # Replace whole paragraphs from the end so earlier token positions stay valid.
    for i, diagram in zip(reversed(image_paragraphs), reversed(diagrams), strict=True):
        figure = Token("html_block", "", 0)
        figure.content = render_diagram(root, diagram)
        tokens[i - 1:i + 2] = [figure]
    return MARKDOWN.renderer.render(tokens, MARKDOWN.options, env)


def render_lesson(root: Path, body: str, number: int, lesson: dict, diagrams: list[dict]) -> str:
    sections = re.split(r"^### (.+)$", body, flags=re.MULTILINE)
    if sections[0].strip() or tuple(sections[1::2]) != FIELDS or any(
        not value.strip() for value in sections[2::2]
    ):
        raise ValueError(f"Lesson {number} needs all four ordered sections")
    markup = [
        f'<section class="lesson" id="{lesson["id"]}">',
        f'<h2>{number}. {escape(lesson["title"])}</h2>',
    ]
    for field, css_class, value in zip(FIELDS, FIELD_CLASSES, sections[2::2], strict=True):
        if field == "How it works":
            rendered = render_illustrated_text(root, value, diagrams)
        elif field == "Practice":
            question, marker, answer = value.partition("\n\n**Answer.** ")
            if not marker or not answer.strip() or not question.strip():
                raise ValueError(f"Lesson {number} needs a question and worked answer")
            rendered = (
                MARKDOWN.render(question)
                + "<details><summary>Read the answer</summary>"
                + MARKDOWN.render(answer)
                + "</details>"
            )
        else:
            rendered = MARKDOWN.render(value)
        markup.append(f'<div class="{css_class}"><h3>{field}</h3>{rendered}</div>')
    return "\n".join([*markup, "</section>"])


def table_of_contents(subjects: list[dict], lessons: list[dict]) -> str:
    first = [subject["first"] for subject in subjects]
    if not first or first != sorted(set(first)) or first[0] != 1 or first[-1] > len(lessons):
        raise ValueError("Subject ranges must partition the complete lesson sequence")
    groups = []
    for subject, start, stop in zip(subjects, first, first[1:] + [len(lessons) + 1], strict=True):
        items = [
            f'<li><a href="#{lesson["id"]}">{escape(lesson["title"])}</a></li>'
            for lesson in lessons[start - 1:stop - 1]
        ]
        groups.append(
            f'<details class="subject"><summary>{escape(subject["title"])}</summary>'
            f'<ol start="{start}">{"".join(items)}</ol></details>'
        )
    return "\n".join(groups)


def glossary_html(root: Path) -> str:
    rows = []
    keys = []
    for line in markdown_body(root, "GLOSSARY.md", "Glossary").splitlines():
        match = re.fullmatch(r"- \*\*(.+?)\*\* — (.+)", line)
        if not match:
            raise ValueError(f"Invalid glossary entry: {line}")
        key, definition = match.groups()
        keys.append(key.casefold())
        rows.append(f"<dt>{escape(key)}</dt><dd>{MARKDOWN.renderInline(definition)}</dd>")
    if keys != sorted(set(keys)):
        raise ValueError("Glossary keys must be unique and sorted")
    return "<dl>\n" + "\n".join(rows) + "\n</dl>"


def plan_outputs(project_root: Path) -> dict[str, bytes]:
    root = project_root
    metadata = json.loads((root / "reference/course.json").read_text(encoding="utf-8"))
    hours = metadata["estimated_guided_hours"]
    if type(hours) not in (int, float) or not math.isfinite(hours) or hours <= 0:
        raise ValueError("Estimated guided hours must be a positive, finite number")
    lessons = metadata["lessons"]
    diagrams = {lesson["id"]: [] for lesson in lessons}
    for diagram in metadata["diagrams"]:
        if diagram["lesson"] not in diagrams:
            raise ValueError("Diagram registered to an unknown lesson")
        diagrams[diagram["lesson"]].append(diagram)
    course = markdown_body(root, "COURSE.md", metadata["title"])
    parts = re.split(r"^## (\d+)\. (.+)$", course, flags=re.MULTILINE)
    if not lessons or len(parts) != 1 + 3 * len(lessons) or not all(diagrams.values()):
        raise ValueError("Lesson text, identities and diagrams must correspond")
    check_syllabus(root, lessons, metadata["subjects"])
    rendered = []
    for number, lesson in enumerate(lessons, 1):
        index, heading, body = parts[3 * number - 2:3 * number + 1]
        if (index != str(number) or heading != lesson["title"]
                or lesson["id"] != f"lesson-{number:02}"):
            raise ValueError(f"Lesson identity mismatch at {number}")
        rendered.append(render_lesson(root, body, number, lesson, diagrams[lesson["id"]]))
    assets = root / "tools/assets"
    shell = (assets / "textbook-shell.html").read_text(encoding="utf-8")
    slots = {
        "COURSE_TITLE": escape(metadata["title"]),
        "GUIDED_HOURS": str(hours),
        "INLINE_CSS": (assets / "styles.css").read_text(encoding="utf-8"),
        "LESSON_TOC": table_of_contents(metadata["subjects"], lessons),
        "ORIENTATION_HTML": MARKDOWN.render(parts[0]),
        "LESSONS_HTML": "\n".join(rendered),
        "NEXT_STEPS_HTML": MARKDOWN.render(markdown_body(root, "NEXT-STEPS.md", "Where to Go Next")),
        "GLOSSARY_HTML": glossary_html(root),
        "RESOURCES_HTML": rendered_resources(root),
    }
    if set(re.findall(r"{{([A-Z_]+)}}", shell)) != set(slots):
        raise ValueError("Unresolved or missing textbook shell slot")
    page = re.sub(r"{{([A-Z_]+)}}", lambda match: slots[match[1]], shell)
    check_reader_links(page)
    return {"index.html": page.encode("utf-8")}
