"""Check the authoring outline and the standalone reader's links before writing."""

from html.parser import HTMLParser
from itertools import pairwise
from pathlib import Path
from urllib.parse import unquote, urlsplit

from markdown_it import MarkdownIt


def read_syllabus_objectives(
    root: Path, lessons: list[dict], subjects: list[dict], markdown: MarkdownIt,
) -> list[str]:
    syllabus = (root / "SYLLABUS.md").read_text(encoding="utf-8")
    subject_starts = {subject["first"]: subject["title"] for subject in subjects}
    expected = []
    for number, lesson in enumerate(lessons, 1):
        if number in subject_starts:
            expected.append(("h2", subject_starts[number]))
        expected.append(("h3", f"{number}. {lesson['title']}"))

    env = {}
    tokens = markdown.parse(syllabus, env)
    headings = []
    objectives = []
    starts = [
        i for i, token in enumerate(tokens)
        if token.type == "heading_open" and token.level == 0 and token.tag in ("h2", "h3")
    ]
    for i, end in pairwise([*starts, len(tokens)]):
        token = tokens[i]
        title = tokens[i + 1].content
        headings.append((token.tag, title))
        if token.tag == "h3":
            # The three heading tokens are followed by the complete lesson entry.
            paragraph = tokens[i + 3:end]
            if [part.type for part in paragraph] != ["paragraph_open", "inline", "paragraph_close"]:
                raise ValueError(f"SYLLABUS.md needs exactly one objective paragraph under {title}")
            objectives.append(markdown.renderer.render(paragraph, markdown.options, env))
    if headings != expected:
        raise ValueError("SYLLABUS.md headings must match the course subjects and numbered lessons")
    return objectives


class ReaderLinks(HTMLParser):
    """Collect internal destinations and distinguish navigation from resource loads."""

    def __init__(self):
        super().__init__()
        self.ids = set()
        self.targets = set()

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if "id" in attributes:
            identifier = attributes["id"]
            if not identifier or identifier in self.ids:
                raise ValueError("Empty or duplicate ID in the textbook")
            self.ids.add(identifier)
        if "aria-labelledby" in attributes:
            self.targets.update(attributes["aria-labelledby"].split())
        if {"src", "srcset", "poster", "xlink:href"} & attributes.keys():
            raise ValueError("Course media must be embedded as registered inline diagrams")
        if "href" not in attributes:
            return
        href = attributes["href"] or ""
        if tag == "a" and href.startswith("#") and len(href) > 1:
            self.targets.add(unquote(href[1:]))
            return
        url = urlsplit(href)
        if tag != "a" or url.scheme != "https" or not url.hostname:
            raise ValueError(f"Course links must target a section or an HTTPS reference: {href}")


def check_reader_links(page: str) -> None:
    parser = ReaderLinks()
    parser.feed(page)
    parser.close()
    missing = sorted(parser.targets - parser.ids)
    if missing:
        raise ValueError(f"Missing textbook destination: {missing[0]}")
