"""Check one rendered lesson, guide or contents list at a time.

The caller supplies balanced HTMLParser events. TreeBuilder only groups those
events by parent. It never parses an XML document or loads resources.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import unquote
from xml.etree.ElementTree import Element, TreeBuilder

GUIDE_HEADINGS = (
    "Before you start",
    "Concepts and code path",
    "Run the experiment",
    "Check your results",
    "Investigate the behavior",
    "If something goes wrong",
    "Takeaways and next step",
)
RETIRED = {"how-it-works", "practice-links", "mental-model"}
RESERVED = {
    "objective",
    "how it works",
    "practice",
    "mental model",
    "references",
    "quiz",
    "tips",
}
ROLES = {
    "lesson-outcome",
    "topic-links",
    "topic",
    "topic-labs",
    "quiz",
    "tips",
    "lesson-references",
}
HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}


def classes(node: Element) -> set[str]:
    return set(node.get("class", "").split())


def text(node: Element) -> str:
    return " ".join("".join(node.itertext()).split())


def stray(node: Element) -> bool:
    """Bare text between structural blocks has no owner."""
    return bool((node.text or "").strip() or any((n.tail or "").strip() for n in node))


def has_prose(blocks: list[Element]) -> bool:
    """A heading, diagram, link or answer summary cannot supply the teaching."""
    pending = list(blocks)
    while pending:
        node = pending.pop()
        if node.tag in HEADINGS | {
            "a",
            "summary",
            "figure",
            "svg",
            "pre",
            "details",
            "style",
            "title",
        }:
            continue
        if (node.text or "").strip() or any(
            (child.tail or "").strip() for child in node
        ):
            return True
        pending.extend(node)
    return False


def links(block: Element) -> list[tuple[str, str]]:
    return [(unquote(a.get("href", "")), text(a)) for a in block.iter("a")]


def navigation_links(nav: Element, targets: set[str]) -> list[tuple[str, str]]:
    """Include decimal markers only when comparing numbered lesson titles."""
    markers = {}
    for ordered in nav.iter("ol"):
        if not any(unquote(a.get("href", "")) in targets for a in ordered.iter("a")):
            continue
        items = ordered.findall("li")
        reverse = "reversed" in ordered.attrib
        number = int(ordered.get("start", len(items) if reverse else 1))
        for item in items:
            if item.get("type", ordered.get("type", "1")) != "1":
                raise ValueError("Expected decimal list markers")
            number = int(item.get("value", number))
            for anchor in item.iter("a"):
                markers[anchor] = number
            number += -1 if reverse else 1
    entries = []
    for anchor in nav.iter("a"):
        key, label = unquote(anchor.get("href", "")), text(anchor)
        if key in targets and anchor in markers:
            label = f"{markers[anchor]}. {label}"
        entries.append((key, label))
    return entries


def link_list(block: Element) -> bool:
    return (
        block.tag == "ul"
        and len(block) > 0
        and not stray(block)
        and all(
            n.tag == "li" and len(n) == 1 and n[0].tag == "a" and not stray(n)
            for n in block
        )
    )


def labeled(node: Element, tag: str, label: str) -> bool:
    return (
        len(node) > 0
        and node[0].tag == tag
        and text(node[0]) == label
        and not stray(node)
    )


@dataclass
class LessonParts:
    """Record valid structural positions while checking direct children."""

    owners: set[Element] = field(default_factory=set)
    headings: list[Element] = field(default_factory=list)
    disclosures: list[Element] = field(default_factory=list)
    figures: set[Element] = field(default_factory=set)
    lab_anchors: set[Element] = field(default_factory=set)


class LessonLayout:
    """Keep the ordered lesson and guide identities for the final link checks."""

    def __init__(self, errors: list[str]):
        self.errors = errors
        self.lessons: list[tuple[str, str]] = []
        self.navigation: Element | None = None
        self.practical_sections = 0
        self.guides: dict[str, str] = {}
        self.related: list[tuple[str, str]] = []
        self.other_links: set[str] = set()
        self.answer_names: set[str] = set()
        self.tree: TreeBuilder | None = None
        self.depth = 0

    def start(
        self, tag: str, attrs: dict[str, str], stack: list[str], in_practical: bool
    ) -> None:
        roles = set(attrs.get("class", "").split())
        lesson = "lesson" in roles
        lab = "lab" in roles
        if lesson and (tag != "section" or stack[-1:] != ["main"]):
            self.errors.append("Lessons must be direct main sections")
        if lab and (tag != "article" or not in_practical):
            self.errors.append("A lab must be an article in Practical work")
        if tag == "nav" or lesson or lab:
            if self.tree is not None or (lesson and lab):
                self.errors.append(
                    "Nested lessons, navigation or guides are not allowed"
                )
            else:
                self.tree = TreeBuilder()
                self.depth = len(stack)
        if self.tree is not None:
            self.tree.start(tag, attrs)
        elif roles & ROLES:
            self.errors.append("Topic content must belong to a lesson")

    def data(self, data: str) -> None:
        if self.tree is not None:
            self.tree.data(data)

    def end(self, tag: str, depth: int) -> None:
        if self.tree is None:
            return
        self.tree.end(tag)
        if self.depth != depth:
            return
        root = self.tree.close()
        self.tree = None
        if "lesson" not in classes(root) and any(
            classes(n) & ROLES for n in root.iter()
        ):
            self.errors.append("Topic content must belong to a lesson")
        if root.tag == "nav":
            # Resolve links after the last lesson, when all target IDs are known.
            self.navigation = root
        elif "lab" in classes(root):
            self.guide(root)
        else:
            self.lesson(root)

    def guide(self, guide: Element) -> None:
        title = text(guide[0]) if len(guide) and guide[0].tag == "h3" else ""
        if not guide.get("id", "").strip() or not re.fullmatch(r"Lab \d+: .+", title):
            self.errors.append("Lab needs a unique ID and numbered title")
        self.guides["#" + guide.get("id", "")] = title
        headings = [i for i, node in enumerate(guide) if node.tag == "h4"]
        if (
            len(guide) < 2
            or guide[1].tag != "p"
            or not has_prose([guide[1]])
            or tuple(text(guide[i]) for i in headings) != GUIDE_HEADINGS
        ):
            self.errors.append("Lab needs its purpose and seven ordered guide headings")
            return
        for start, end in zip(headings, headings[1:] + [len(guide)]):
            if not has_prose(guide[start + 1 : end]):
                self.errors.append(
                    "Each lab guide section needs instructions or feedback"
                )

    def lesson(self, lesson: Element) -> None:
        title = text(lesson[0]) if len(lesson) and lesson[0].tag == "h2" else ""
        number = len(self.lessons) + 1
        if not lesson.get("id", "").strip() or not re.fullmatch(
            rf"{number}\. .+", title
        ):
            self.errors.append("Lesson needs a unique ID and an opening numbered title")
        self.lessons.append(("#" + lesson.get("id", ""), title))
        if any(classes(n) & RETIRED for n in lesson.iter()):
            self.errors.append("Lesson has a retired section")
        if len(lesson) < 3 or stray(lesson):
            self.errors.append("Lesson needs Objective and at least one topic")
            return
        objective = lesson[1]
        if (
            objective.tag != "div"
            or "lesson-outcome" not in classes(objective)
            or not labeled(objective, "h3", "Objective")
            or len(objective) != 3
            or objective[1].tag != "p"
            or not any(text(s) for s in objective[1].iter("strong"))
            or "topic-links" not in classes(objective[2])
            or not link_list(objective[2])
        ):
            self.errors.append(
                "Objective needs one paragraph with emphasis and a list of topic links"
            )
            return

        parts = LessonParts(
            owners={objective, objective[2]}, headings=[lesson[0], objective[0]]
        )
        topics = lesson[2:]
        refs = None
        if "lesson-references" in classes(topics[-1]):
            refs = topics.pop()
            if (
                refs.tag != "div"
                or not labeled(refs, "h3", "References")
                or len(refs) != 2
                or refs[1].tag != "ol"
            ):
                self.errors.append(
                    "Optional lesson References must be last and labeled"
                )
            else:
                parts.owners.add(refs)
        expected = []
        for position, topic in enumerate(topics, 1):
            start = len(self.errors)
            link = self.topic(topic, parts)
            if link is not None:
                expected.append(link)
            for i in range(start, len(self.errors)):
                self.errors[i] = f"Lesson {number}, topic {position}: {self.errors[i]}"

        if not expected or links(objective[2]) != expected:
            self.errors.append(
                f"Lesson {number}: topic links must match the headings and targets in order"
            )
        if len({name.casefold() for _, name in expected}) != len(expected):
            self.errors.append(f"Lesson {number}: give each topic a distinct title")
        if refs is not None and len(refs):
            parts.headings.append(refs[0])
        self.check_ownership(lesson, parts)

    def topic(self, topic: Element, parts: LessonParts) -> tuple[str, str] | None:
        if (
            topic.tag != "section"
            or "topic" not in classes(topic)
            or not topic.get("id", "").strip()
            or len(topic) < 4
            or topic[0].tag != "h3"
            or stray(topic)
        ):
            self.errors.append(
                "Each topic needs a unique ID, heading, explanation, Quiz and Tips"
            )
            return None
        name = text(topic[0])
        if not name or name.casefold() in RESERVED:
            self.errors.append("Use a descriptive topic heading")
        quiz, tips = topic[-2:]
        parts.owners.update((topic, quiz, tips))
        parts.headings.append(topic[0])
        teaching = topic[1:-2]
        if "topic-labs" in classes(teaching[-1]):
            related = teaching.pop()
            parts.owners.add(related)
            targets = links(related)
            parts.lab_anchors.update(related.iter("a"))
            if not link_list(related) or len({k for k, _ in targets}) != len(targets):
                self.errors.append("List each related lab immediately before its quiz")
            self.related.extend(targets)
        if not has_prose(teaching):
            self.errors.append("Topic needs explanatory text outside figures and links")
        if not self.valid_quiz(quiz):
            self.errors.append(
                "Quiz needs a question and a closed disclosure with a worked answer"
            )
        else:
            parts.headings.append(quiz[0])
            parts.disclosures.extend((quiz[2], quiz[2][0]))
            group = quiz[2].get("name")
            if group:
                if group in self.answer_names:
                    self.errors.append("Quiz answers must open independently")
                self.answer_names.add(group)
        if (
            tips.tag != "div"
            or "tips" not in classes(tips)
            or not labeled(tips, "h4", "Tips")
            or not has_prose(tips[1:])
        ):
            self.errors.append("Each topic must end with visible Tips")
        else:
            parts.headings.append(tips[0])
        for part in teaching:
            parts.figures.update(part.iter("figure"))
        return "#" + topic.attrib["id"], name

    def check_ownership(self, lesson: Element, parts: LessonParts) -> None:
        """Catch nested or extra markup outside the validated positions."""
        nodes = list(lesson.iter())
        if any(
            classes(n) & ROLES
            and (n not in parts.owners or len(classes(n) & ROLES) > 1)
            for n in nodes
        ):
            self.errors.append("Unexpected or misplaced lesson section")
        if [n for n in nodes if n.tag in HEADINGS] != parts.headings:
            self.errors.append("Unexpected or misplaced lesson heading")
        if [n for n in nodes if n.tag in {"details", "summary"}] != parts.disclosures:
            self.errors.append("Only quiz answers belong in lesson disclosures")
        if set(lesson.iter("figure")) != parts.figures:
            self.errors.append("Figures belong in the topic explanation")
        for fig in parts.figures:
            if (
                not fig.get("id")
                or len(fig.findall("svg")) != 1
                or len(fig.findall("figcaption")) != 1
            ):
                self.errors.append(
                    "A topic figure needs an ID, one inline SVG and a caption"
                )
        self.other_links.update(
            unquote(a.get("href", ""))
            for a in lesson.iter("a")
            if a not in parts.lab_anchors
        )

    @staticmethod
    def valid_quiz(quiz: Element) -> bool:
        if (
            quiz.tag != "div"
            or "quiz" not in classes(quiz)
            or len(quiz) != 3
            or not labeled(quiz, "h4", "Quiz")
            or quiz[1].tag != "p"
            or not has_prose([quiz[1]])
        ):
            return False
        answer = quiz[2]
        return (
            answer.tag == "details"
            and "open" not in answer.attrib
            and labeled(answer, "summary", "Read the answer")
            and not answer[0].get("tabindex", "").strip().startswith("-")
            and has_prose(answer[1:])
        )

    def finish(self) -> None:
        if not self.lessons:
            self.errors.append("Expected at least one lesson")
        targets = {key for key, _ in self.lessons}
        if self.navigation is None:
            self.errors.append("Missing course navigation")
            return
        try:
            navigation = navigation_links(self.navigation, targets)
        except ValueError:
            self.errors.append("Invalid number in the lesson contents")
            return
        toc = [(key, label) for key, label in navigation if key in targets]
        if toc != self.lessons:
            self.errors.append(
                "Lesson TOC must match the ordered numbers, titles and IDs"
            )
        practical_navigation = any(
            n.tag in HEADINGS and text(n).casefold() == "practical work"
            for n in self.navigation.iter()
        ) or any(
            key not in targets and label.casefold() == "practical work"
            for key, label in navigation
        )
        if self.practical_sections != (1 if self.guides else 0) or (
            practical_navigation and not self.guides
        ):
            self.errors.append(
                "Include Practical work only when it contains lab guides"
            )
        if self.other_links.intersection(self.guides):
            self.errors.append(
                "Place lesson links to guides immediately before the relevant quiz"
            )
        if any(self.guides.get(target) != title for target, title in self.related):
            self.errors.append(
                "Topic lab links must match a practical guide number, title and target"
            )
        if set(self.guides) != {target for target, _ in self.related}:
            self.errors.append(
                "Every practical guide needs a link from a relevant topic"
            )
        if [(key, title) for key, title in navigation if key in self.guides] != list(
            self.guides.items()
        ):
            self.errors.append(
                "Practical work navigation must match the lab titles and targets"
            )
