"""Assemble the standalone textbook from its Markdown, metadata and passive SVGs."""

from html import escape
import json
import math
from pathlib import Path
import re
from xml.etree import ElementTree

from markdown_it import MarkdownIt
from markdown_it.token import Token

from course_checks import check_reader_links, read_syllabus_objectives
from publication import contained_path


PUBLICATION_ROOT = Path(__file__).resolve().parents[1]
INVENTORY = "directory"
MAX_FILE_BYTES = None
MAX_SITE_BYTES = None
MARKDOWN = MarkdownIt("commonmark", {"html": False})
Section = tuple[str, str, str]  # Heading level, heading text and Markdown body.


def markdown_body(root: Path, name: str, title: str) -> str:
    source = (root / name).read_text(encoding="utf-8")
    first, _, body = source.partition("\n")
    if first != f"# {title}" or not body.strip():
        raise ValueError(f"{name} needs its declared title and body")
    return body.strip()


def reader_navigation(body: str) -> str:
    """Keep links valid from Markdown, even when readers rename the offline file."""
    env = {}
    tokens = MARKDOWN.parse(body, env)
    for token in tokens:
        for child in token.children or ():
            if child.type == "link_open" and child.attrs["href"].startswith("index.html#"):
                child.attrs["href"] = child.attrs["href"].removeprefix("index.html")
    return MARKDOWN.renderer.render(tokens, MARKDOWN.options, env)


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
    return (f'<figure class="concept" id="figure-{Path(path).stem}">{svg}'
            f'<figcaption>{escape(caption)}</figcaption></figure>')


def render_illustrated_text(root: Path, topic: str, body: str, remaining: list[dict]) -> str:
    env = {}
    tokens = MARKDOWN.parse(body, env)
    image_paragraphs = [
        i for i, token in enumerate(tokens)
        if token.type == "inline" and token.level == 1
        and tokens[i - 1].type == "paragraph_open"
        and token.children and len(token.children) == 1 and token.children[0].type == "image"
    ]
    # Consume only the next figures in this lesson's registered order.
    diagrams = remaining[:len(image_paragraphs)]
    expected = [f'![{d["caption"]}]({d["path"]})' for d in diagrams]
    if ([tokens[i].content for i in image_paragraphs] != expected
            or any(d.get("topic") != topic for d in diagrams)):
        raise ValueError(f"Missing, repeated or misplaced diagram: check the registered inline diagrams for {topic}")

    del remaining[:len(diagrams)]
    # Replace whole paragraphs from the end so earlier token positions stay valid.
    for i, diagram in zip(reversed(image_paragraphs), reversed(diagrams), strict=True):
        figure = Token("html_block", "", 0)
        figure.content = render_diagram(root, diagram)
        tokens[i - 1:i + 2] = [figure]
    return render_prose(tokens, env, topic)


def has_text(inline: Token, *, bold: bool = False) -> bool:
    depth = 0
    for child in inline.children or ():
        if child.type == "strong_open":
            depth += 1
        elif child.type == "strong_close":
            depth -= 1
        elif (not bold or depth) and child.type in ("text", "code_inline"):
            if any(c.isprintable() and not c.isspace() for c in child.content):
                return True
    return False


def render_prose(tokens: list[Token], env: dict, label: str) -> str:
    if not any(has_text(token) for token in tokens if token.type == "inline"):
        raise ValueError(f"{label} needs visible text")
    return MARKDOWN.renderer.render(tokens, MARKDOWN.options, env)


def render_objective(value: str, syllabus_objective: str, number: int) -> str:
    env = {}
    tokens = MARKDOWN.parse(value, env)
    if [token.type for token in tokens] != ["paragraph_open", "inline", "paragraph_close"]:
        raise ValueError(f"Lesson {number} Objective must be one paragraph")
    if not has_text(tokens[1], bold=True):
        raise ValueError(f"Lesson {number} Objective needs a bold term")
    rendered = MARKDOWN.renderer.render(tokens, MARKDOWN.options, env)
    # Ordinary Markdown line wrapping does not change a paragraph's wording.
    if rendered.replace("\n", " ") != syllabus_objective.replace("\n", " "):
        raise ValueError(f"SYLLABUS.md objective for lesson {number} must match COURSE.md")
    return rendered


def course_sections(course: str) -> tuple[str, list[tuple[str, list[Section]]]]:
    """Group real Markdown headings by lesson, ignoring examples inside fences."""
    lines = course.splitlines()
    tokens = MARKDOWN.parse(course)
    headings = [
        (token, tokens[i + 1].content)
        for i, token in enumerate(tokens) if token.type == "heading_open"
    ]
    if not headings or headings[0][0].tag != "h2":
        raise ValueError("The first course heading after the introduction must be a lesson")
    orientation = "\n".join(lines[:headings[0][0].map[0]])
    lessons: list[tuple[str, list[Section]]] = []
    for i, (heading, title) in enumerate(headings):
        stop = headings[i + 1][0].map[0] if i + 1 < len(headings) else len(lines)
        value = "\n".join(lines[heading.map[1]:stop]).strip()
        if heading.level:
            raise ValueError(f"Unexpected nested heading: {title}")
        if heading.tag == "h2":
            if value:
                raise ValueError(f"{title} must start with Objective")
            lessons.append((title, []))
        else:
            if not value:
                raise ValueError(f"Lesson {len(lessons)} needs content under each heading")
            lessons[-1][1].append((heading.tag, title, value))
    return orientation, lessons


def render_quiz(body: str, label: str) -> str:
    """Only a top-level answer paragraph starts the disclosure."""
    env = {}
    tokens = MARKDOWN.parse(body, env)
    marker = "**Answer.** "
    answers = [
        i for i, token in enumerate(tokens)
        if token.type == "inline" and token.level == 1 and tokens[i - 1].type == "paragraph_open"
        and token.content.startswith(marker)
    ]
    if len(answers) != 1:
        raise ValueError(f"{label} needs one question and worked answer")
    i = answers[0]
    question = render_prose(tokens[:i - 1], env, f"{label} question")
    # Remove only the marker. Keep the rest of the paragraph and any later blocks.
    first = tokens[i]
    first.content = first.content.removeprefix(marker)
    first.children = MARKDOWN.parseInline(first.content, env)[0].children
    answer = render_prose(tokens[i - 1:], env, f"{label} answer")
    return (
        f'<div class="quiz"><h4>Quiz</h4>{question}'
        f'<details><summary>Read the answer</summary>{answer}</details></div>'
    )


def render_lesson(
    root: Path, sections: list[Section], number: int, lesson: dict, diagrams: list[dict], syllabus_objective: str,
) -> str:
    if not sections or sections[0][:2] != ("h3", "Objective"):
        raise ValueError(f"Lesson {number} must start with Objective")
    if len(sections) < 4 or (len(sections) - 1) % 3:
        raise ValueError(f"Lesson {number} needs named topics with Quiz and Tips")
    objective = render_objective(sections[0][2], syllabus_objective, number)
    remaining = diagrams.copy()
    links, topics = [], []
    for i in range(1, len(sections), 3):
        (level, title, prose), quiz, tips = sections[i:i + 3]
        slug = re.sub("[^a-z0-9]+", "-", title.casefold()).strip("-")
        if (level != "h3" or not slug or slug in
                {"objective", "how-it-works", "practice", "mental-model", "quiz", "tips"}
                or quiz[:2] != ("h4", "Quiz") or tips[:2] != ("h4", "Tips")):
            raise ValueError(f"Lesson {number} needs a named topic followed by Quiz and Tips")
        tips_env = {}
        advice = render_prose(MARKDOWN.parse(tips[2], tips_env), tips_env, f"{title} tips")
        anchor = f'{lesson["id"]}-{slug}'
        links.append(f'<li><a href="#{anchor}">{escape(title)}</a></li>')
        topics.append(
            f'<section class="topic" id="{anchor}"><h3>{escape(title)}</h3>'
            f'{render_illustrated_text(root, title, prose, remaining)}'
            f'{render_quiz(quiz[2], title)}'
            f'<div class="tips"><h4>Tips</h4>{advice}</div></section>'
        )
    if remaining:
        raise ValueError(f"Lesson {number} has a missing or misplaced diagram")
    return "\n".join([
        f'<section class="lesson" id="{lesson["id"]}">',
        f'<h2>{number}. {escape(lesson["title"])}</h2>',
        f'<div class="lesson-outcome"><h3>Objective</h3>{objective}',
        f'<ul class="topic-links" aria-label="In this lesson">{"".join(links)}</ul></div>',
        *topics, "</section>",
    ])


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
    orientation, parts = course_sections(course)
    if not lessons or len(parts) != len(lessons):
        raise ValueError("Lesson text and identities must correspond")
    objectives = read_syllabus_objectives(root, lessons, metadata["subjects"], MARKDOWN)
    rendered = []
    entries = zip(lessons, objectives, parts, strict=True)
    for number, (lesson, objective, (heading, sections)) in enumerate(entries, 1):
        if heading != f'{number}. {lesson["title"]}' or lesson["id"] != f"lesson-{number:02}":
            raise ValueError(f"Lesson identity mismatch at {number}")
        rendered.append(render_lesson(root, sections, number, lesson, diagrams[lesson["id"]], objective))
    assets = root / "tools/assets"
    shell = (assets / "textbook-shell.html").read_text(encoding="utf-8")
    slots = {
        "COURSE_TITLE": escape(metadata["title"]),
        "INTRODUCTION_HTML": MARKDOWN.render(markdown_body(root, "MISSION.md", "Learning mission")),
        "GUIDED_HOURS": str(hours),
        "INLINE_CSS": (assets / "styles.css").read_text(encoding="utf-8"),
        "LESSON_TOC": table_of_contents(metadata["subjects"], lessons),
        "ORIENTATION_HTML": reader_navigation(orientation),
        "LESSONS_HTML": "\n".join(rendered),
        "NEXT_STEPS_HTML": reader_navigation(markdown_body(root, "NEXT-STEPS.md", "Where to Go Next")),
        "GLOSSARY_HTML": glossary_html(root),
        "RESOURCES_HTML": rendered_resources(root),
    }
    if set(re.findall(r"{{([A-Z_]+)}}", shell)) != set(slots):
        raise ValueError("Unresolved or missing textbook shell slot")
    page = re.sub(r"{{([A-Z_]+)}}", lambda match: slots[match[1]], shell)
    check_reader_links(page)
    return {"index.html": page.encode("utf-8")}
