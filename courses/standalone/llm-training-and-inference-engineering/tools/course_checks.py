"""Check the authoring outline and the standalone reader's links before writing."""

from html.parser import HTMLParser
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit


def check_syllabus(root: Path, lessons: list[dict], subjects: list[dict]) -> None:
    syllabus = (root / "SYLLABUS.md").read_text(encoding="utf-8")
    subject_starts = {subject["first"]: subject["title"] for subject in subjects}
    headings = [
        (level, title)
        for level, title in re.findall(r"^(#{2,3}) (.+)$", syllabus, flags=re.MULTILINE)
        if (level == "##" and title in subject_starts.values())
        or (level == "###" and re.match(r"\d+\. ", title))
    ]
    expected = []
    for number, lesson in enumerate(lessons, 1):
        if number in subject_starts:
            expected.append(("##", subject_starts[number]))
        expected.append(("###", f"{number}. {lesson['title']}"))
    if headings != expected:
        raise ValueError("SYLLABUS.md headings must match the course subjects and numbered lessons")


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
