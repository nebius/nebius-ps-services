"""Validate the host's private collection handoff and build an ordered outline.

The host verifies reads, access and pagination. This module checks consistency
and coverage of that evidence. It never authenticates or stores activity.
"""

from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
import re
from unicodedata import category
from urllib.parse import unquote, urlsplit
from zoneinfo import ZoneInfo

from feedback_options import STYLE, _local_zone


@dataclass(frozen=True)
class Bullet:
    label: str
    url: str
    before: str = ""
    after: str = ""
    repo: str = ""
    projects: tuple[str, ...] = ()
    role: str = ""


@dataclass(frozen=True)
class Summary:
    text: str
    project: str = ""


@dataclass(frozen=True)
class ReportSection:
    heading: str
    summaries: tuple[Summary, ...]
    detail_heading: str
    bullets: tuple[Bullet, ...]
    statistics: tuple[tuple[str, str], ...]


HEADINGS = {
    "github": ("Deployment work", "Important pull requests"),
    "jira": ("Jira Tickets", "Ticket details"),
    "confluence": ("Confluence Pages", "Published pages"),
}


def _text(record, key):
    value = record.get(key)
    if key in {
        "name",
        "title",
        "summary",
        "executive_summary",
        "status",
    } and isinstance(value, str):
        # Normalize spacing only in prose. Never trim verified identifiers,
        # timestamps or links into a match, or strip away control characters.
        value = "".join(" " if category(c) == "Zs" else c for c in value).strip(" ")
    if (
        not isinstance(value, str)
        or not value
        or not value.isprintable()
        or value != value.strip()
    ):
        raise ValueError(f"missing or unsafe {key} in performance evidence")
    return value


def _check_origin(stream):
    origin = _text(stream, "origin")
    parsed = urlsplit(origin)
    if (
        not parsed.hostname
        or origin != f"https://{parsed.netloc}"
        or parsed.username is not None
        or parsed.port == 0
        or origin.endswith(":")
        or "\\" in origin
        or any(c.isspace() for c in origin)
    ):
        raise ValueError("expected the verified HTTPS site origin")


def _instant(value):
    try:
        at = datetime.fromisoformat(value)
        if at.utcoffset() is None:
            raise ValueError
        return at.astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise ValueError("expected a timestamp with a UTC offset") from exc


def _link(item, origin, source):
    url = _text(item, "url")
    parsed = urlsplit(url)
    path = unquote(parsed.path)
    if (
        item.get("link_verified") is not True
        or parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or "\\" in url
        or any(c.isspace() for c in url)
        or f"https://{parsed.netloc}" != origin
        or parsed.fragment
        or any(part in (".", "..") for part in path.split("/"))
        or parsed.path in ("", "/")
    ):
        raise ValueError("missing, unsafe or unverified source link")
    if source == "jira":
        key = _text(item, "key")
        if not re.fullmatch(
            r"[A-Za-z][A-Za-z0-9_]*-[1-9][0-9]*", key
        ) or not path.endswith("/browse/" + key):
            raise ValueError("Jira link does not match the current issue key")
    if source == "confluence":
        page_id = _text(item, "id")
        if not re.fullmatch(r"[0-9]+", page_id):
            raise ValueError("expected a stable Confluence page ID")
        if path.endswith("/viewpage.action") and parsed.query == "pageId=" + page_id:
            return url
        if not re.search(r"/pages/" + page_id + r"(?:/[^/]*)?$", path):
            raise ValueError("page link does not match the original page")
    if parsed.query:
        raise ValueError("use a canonical link without tracking or credentials")
    return url


def _items(stream, source, seen_pr_ids):
    if stream.get("complete") is not True:
        raise ValueError("incomplete source")
    rows = stream.get("items")
    if not isinstance(rows, list) or type(stream.get("total")) is not int:
        raise ValueError("missing item inventory or distinct count")
    unique = {}
    local_keys = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("invalid evidence item")
        stable_id = _text(row, "id")
        if stable_id in unique:
            if unique[stable_id] != row:
                raise ValueError("conflicting item snapshots")
            continue
        unique[stable_id] = row
        if source == "github":
            if stable_id in seen_pr_ids:
                raise ValueError("conflicting repositories for one PR identity")
            seen_pr_ids.add(stable_id)
            key = row.get("number")
            if type(key) is not int or key < 1:
                raise ValueError("expected a positive PR number")
        elif source == "jira":
            key = _text(row, "key").casefold()
        else:
            continue  # Confluence links are already keyed by stable page ID.
        if key in local_keys:
            raise ValueError("conflicting identities for one ticket or PR")
        local_keys.add(key)
    if len(unique) != stream["total"]:
        raise ValueError("incomplete distinct item inventory")
    return unique.values()


def _projects(row):
    paths = row.get("projects")
    if not isinstance(paths, list) or not paths:
        raise ValueError("important PR needs its affected projects")
    for path in paths:
        if (
            not isinstance(path, str)
            or not path.isprintable()
            or "\\" in path
            or (
                path != "."
                and any(
                    part.strip() != part or part in ("", ".", "..")
                    for part in path.split("/")
                )
            )
        ):
            raise ValueError("expected a repository-relative project path")
    if len(paths) != len(set(paths)):
        raise ValueError("duplicate project for one PR")
    return tuple(sorted(paths))


def _contribution(row, repo, account, url, local_date):
    number = row["number"]
    if row.get("merged") is not True:
        raise ValueError("expected a merged PR")
    if url.casefold() != f"https://github.com/{repo}/pull/{number}".casefold():
        raise ValueError("PR link does not match the selected repository and number")
    authored = _text(row, "author_id") == account
    if not authored:
        contributors = row.get("contributor_ids")
        if not isinstance(contributors, list):
            raise ValueError("missing verified commit author inventory")
        if account not in contributors:
            if any(
                not isinstance(actor, str)
                or not actor
                or not actor.isprintable()
                or actor.strip() != actor
                for actor in contributors
            ):
                raise ValueError("unresolved PR contribution identity")
            return None
    # A deliberate significance decision is required for every qualifying PR.
    if row.get("important") is False:
        return None
    if row.get("important") is not True:
        raise ValueError("PR significance has not been reviewed")
    return Bullet(
        f"#{number}",
        url,
        before=f"{local_date} · {repo} · ",
        after=_text(row, "summary"),
        repo=repo,
        projects=_projects(row),
        role="Author" if authored else "Contributor",
    )


JIRA_KINDS = {
    "creator",
    "reporter_added",
    "assignee_added",
    "participant_added",
    "field_change",
    "comment",
    "comment_edit",
    "credit",
}


def _jira_time(row, account, start, end, zone):
    """Choose only from dated, source-backed events for the resolved person."""
    evidence = row.get("events")
    if not isinstance(evidence, list):
        raise ValueError("missing Jira event inventory")
    latest = None
    for event in evidence:
        if not isinstance(event, dict) or event.get("verified") is not True:
            raise ValueError("unverified Jira involvement")
        kind = _text(event, "kind")
        if kind not in JIRA_KINDS:
            raise ValueError("unknown Jira involvement kind")
        _text(event, "reference")
        if _text(event, "subject_id") != account:
            continue
        stamp = _text(event, "at")
        if kind == "credit" and _instant(_text(event, "recorded_at")) > end:
            continue
        if kind == "credit" and re.fullmatch(r"\d{4}-\d{2}-\d{2}", stamp):
            day = date.fromisoformat(stamp)
            if datetime.combine(day, time.max, zone) > end:
                continue
            at = datetime.combine(day, time.min, zone).astimezone(timezone.utc)
        else:
            at = _instant(stamp)
        if start <= at <= end and (latest is None or at > latest):
            latest = at
    return latest


def _events(stream, source, start, end, zone, repo, seen_pr_ids):
    account = stream["subject_id"]
    origin = "https://github.com" if repo else _text(stream, "origin")
    events = []
    for row in _items(stream, source, seen_pr_ids):
        if source == "jira":
            at = _jira_time(row, account, start, end, zone)
            if at is None:
                continue
        else:
            at = _instant(_text(row, "at"))
            if not start <= at <= end:
                raise ValueError("source item outside the frozen reporting period")
        url = _link(row, origin, source)
        local_date = at.astimezone(zone).date()
        if repo:
            bullet = _contribution(row, repo, account, url, local_date)
            if bullet is None:
                continue
        elif source == "jira":
            title, status = _text(row, "title"), _text(row, "status")
            bullet = Bullet(
                _text(row, "key"), url, after=f" — {title} · {local_date} · {status}"
            )
        else:
            if row.get("type") != "page" or _text(row, "creator_id") != account:
                raise ValueError("expected an original page by the selected person")
            bullet = Bullet(_text(row, "title"), url, after=f" · {local_date}")
        events.append((at, bullet))
    return events


def _summaries(stream, source, repo, events):
    """Bind narrative to the retained inventory, never to rejected candidates."""
    if source != "github":
        if "project_summaries" in stream:
            raise ValueError("only GitHub supports project summaries")
        if events:
            return {"": _text(stream, "executive_summary")}
        if "executive_summary" in stream:
            raise ValueError("summary without reportable evidence")
        return {}
    if "executive_summary" in stream:
        raise ValueError("expected GitHub project summaries")
    summaries = stream.get("project_summaries", {})
    affected = {path for _, bullet in events for path in bullet.projects}
    if not isinstance(summaries, dict) or set(summaries) != affected:
        raise ValueError("project summaries must match important PR evidence")
    return {
        (repo, path): _text({"summary": text}, "summary")
        for path, text in summaries.items()
    }


def _statistics(source, events):
    """Count retained items in request order, before sorting or grouping by project."""
    if source == "jira":
        return (("Jira tickets", f"{len(events)} with verified involvement"),)
    if source == "confluence":
        return (("Confluence pages", f"{len(events)} created"),)
    counts = Counter((b.repo, b.role) for _, b in events)
    return tuple(
        (
            f"Selected merges in {repo}",
            f"{counts[repo, 'Author']} as author   ·   {counts[repo, 'Contributor']} as contributor",
        )
        for repo in dict.fromkeys(b.repo for _, b in events)
    )


def _section(source, events, texts):
    statistics = _statistics(source, events)
    # Preserve full timestamps until every repository has contributed.
    events.sort(key=lambda pair: (pair[1].label, pair[1].url))
    events.sort(key=lambda pair: pair[0], reverse=True)
    bullets = tuple(bullet for _, bullet in events)
    if source == "github":
        # First occurrence in the sorted evidence is the project's latest work.
        projects = dict.fromkeys((b.repo, path) for b in bullets for path in b.projects)
        multiple = len({b.repo for b in bullets}) > 1
        boxes = []
        for repo, path in projects:
            label = repo if path == "." else (f"{repo} · {path}" if multiple else path)
            boxes.append(Summary(texts[repo, path], label))
    else:
        boxes = [Summary(texts[""])]
    heading, details = HEADINGS[source]
    return ReportSection(heading, tuple(boxes), details, bullets, statistics)


def _verified_providers(brief, same_person):
    sources = brief["sources"]
    providers = []
    if "jira" in sources or "confluence" in sources:
        providers.append("atlassian")
    if "github" in sources:
        providers.append("github")
    if len(providers) > 1 and same_person is not True:
        raise ValueError("unverified link between provider accounts")
    return providers


def resolve_self(brief, viewers, *, same_person=False):
    """Build the private subject from authenticated profile reads by the host."""
    if brief["style"] != STYLE or brief["user"] is not None:
        raise ValueError("automatic identity requires a self report")
    providers = _verified_providers(brief, same_person)
    if not providers or not isinstance(viewers, dict):
        raise ValueError("missing authenticated profile")
    subject = {"selector": None}
    for provider in providers:
        profile = viewers.get(provider)
        if not isinstance(profile, dict):
            raise ValueError(f"missing authenticated {provider} profile")
        subject[provider] = _text(profile, "id")
        subject.setdefault("name", _text(profile, "name"))
    if len(providers) > 1:
        subject["same_person"] = True
    return subject


def check_access(brief, subject, streams):
    """Check the reader's probes and subject binding before pulling activity."""
    if brief["style"] != STYLE or subject.get("selector") != brief["user"]:
        raise ValueError("wrong report profile or subject")
    _text(subject, "name")
    requested = {}
    if "github" in brief["sources"]:
        for repo in brief["repo"]:
            requested["github:" + repo] = ("github", repo)
    for service in ("jira", "confluence"):
        if service in brief["sources"]:
            requested[service] = (service, "")
    if set(streams) != set(requested):
        raise ValueError("source or repository coverage differs from request")
    self_report = brief["user"] is None
    _verified_providers(brief, subject.get("same_person"))
    origins = set()
    for key, (_, repo) in requested.items():
        account = _text(subject, "github" if repo else "atlassian")
        stream = streams[key]
        if not isinstance(stream, dict) or stream.get("accessible") is not True:
            raise ValueError("requested source is inaccessible")
        if stream.get("subject_id") != account:
            raise ValueError("source account mismatch")
        if self_report and stream.get("viewer_id") != account:
            raise ValueError("self does not match the authenticated viewer")
        if not repo:
            _check_origin(stream)
            origins.add(stream["origin"])
    if len(origins) > 1:
        raise ValueError("Jira and Confluence must use the same site")
    return requested


def prepare_report(brief, subject, streams):
    """Return (subtitle, sections) only after every requested stream checks out."""
    requested = check_access(brief, subject, streams)
    name = _text(subject, "name")
    start, end = _instant(brief["start"]), _instant(brief["end"])
    zone = ZoneInfo(brief["timezone"]) if brief.get("timezone") else _local_zone()
    if start > end or any(
        instant.astimezone(zone).isoformat() != brief[key]
        for instant, key in ((start, "start"), (end, "end"))
    ):
        raise ValueError("report period or timezone changed")
    groups = {}
    seen_pr_ids = set()
    for key, (source, repo) in requested.items():
        if any(streams[key].get(field) != brief[field] for field in ("start", "end")):
            raise ValueError("incomplete or stale reporting interval")
        entries = _events(streams[key], source, start, end, zone, repo, seen_pr_ids)
        summaries = _summaries(streams[key], source, repo, entries)
        if entries:
            events, texts = groups.setdefault(source, ([], {}))
            events.extend(entries)
            texts.update(summaries)
    period = f"{brief['start'][:10]} to {brief['end'][:10]}"
    sections = [_section(source, *group) for source, group in groups.items()]
    return f"{name}   ·   {period}", sections


def _expected_paragraphs(title, subtitle, sections, cover_page):
    """Expected style, text, links, layout role and bold body runs."""
    yield "Title", title, [], "cover_title" if cover_page else "", []
    yield "Normal", subtitle, [], "cover_subtitle" if cover_page else "", []
    if cover_page:
        yield "Normal", "", [], "", []
    rows = [row for part in sections for row in part.statistics]
    overview = "\n".join(f"{label}   ·   {counts}" for label, counts in rows)
    yield "Normal", overview, [], "box", [label for label, _ in rows]
    for index, part in enumerate(sections):
        yield "Heading 1", part.heading, [], "divider" if index else "", []
        yield "Normal", "Executive summary", [], "label", ["Executive summary"]
        for box in part.summaries:
            if box.project:
                yield "Heading 2", box.project, [], "", []
            yield "Normal", box.text, [], "box", []
        yield "Heading 2", part.detail_heading, [], "", []
        for b in part.bullets:
            role = f"   ·   {b.role}\n" if b.role else ""
            text = b.before + b.label + role + b.after
            yield (
                "List Bullet",
                text,
                [(b.label, b.url)],
                "",
                [b.role] if b.role else [],
            )


def _check_frame(paragraph, role):
    from docx.oxml.ns import qn

    borders = paragraph._p.find("w:pPr/w:pBdr", paragraph._p.nsmap)
    shade = paragraph._p.find("w:pPr/w:shd", paragraph._p.nsmap)
    sides = set()
    if role == "box":
        if (
            shade is None
            or shade.get(qn("w:fill")) != "EFF5FA"
            or not paragraph.paragraph_format.keep_together
        ):
            raise ValueError("expected a shaded, unsplit summary box")
        sides = {"top", "left", "bottom", "right"}
    elif shade is not None:
        raise ValueError("unexpected report shading")
    elif role == "divider":
        sides = {"top"}
    edges = list(borders) if borders is not None else []
    if {edge.tag for edge in edges} != {qn("w:" + side) for side in sides} or any(
        edge.get(qn("w:val")) != "single" for edge in edges
    ):
        raise ValueError("incorrect section divider or summary border")


def _check_font(font, size, bold, *, inherited=False):
    from docx.shared import Pt

    names = ("Arial", None) if inherited else ("Arial",)
    sizes = (Pt(size), None) if inherited else (Pt(size),)
    weights = (bold, None) if inherited or not bold else (bold,)
    if (
        font.name not in names
        or font.size not in sizes
        or font.bold not in weights
        or font.italic
    ):
        raise ValueError("report typography differs from the default profile")


def check_docx(path, title, subtitle, sections, *, cover_page=False):
    """Compare the default native profile to the complete prepared evidence."""
    from artifact_checks import inspect_office
    from docx import Document

    inspect_office(path)
    doc = Document(path)
    if not sections or doc.tables or doc.inline_shapes:
        raise ValueError("unexpected empty, table or image content in default report")
    if len(doc.sections) != (2 if cover_page else 1):
        raise ValueError("unexpected performance cover or body section count")
    typography = {
        "Title": (21, True),
        "Heading 1": (16, True),
        "Heading 2": (13, True),
        "Normal": (11, False),
        "List Bullet": (11, False),
    }
    for name, (size, bold) in typography.items():
        profile = doc.styles[name]
        _check_font(profile.font, size, bold, inherited=name == "List Bullet")
        if name == "List Bullet" and (
            not profile.base_style or profile.base_style.name != "Normal"
        ):
            raise ValueError("expected bullets to inherit body typography")
        if bold and not profile.paragraph_format.keep_with_next:
            raise ValueError("expected headings attached to their text")
    expected = _expected_paragraphs(title, subtitle, sections, cover_page)
    for paragraph, (style, text, links, role, emphasis) in zip(
        doc.paragraphs, expected, strict=True
    ):
        actual_links = [(link.text, link.url) for link in paragraph.hyperlinks]
        if (paragraph.style.name, paragraph.text, actual_links) != (style, text, links):
            raise ValueError(
                "report headings, summaries, bullet text or link targets differ from evidence"
            )
        _check_frame(paragraph, role)
        if role == "label" and not paragraph.paragraph_format.keep_with_next:
            raise ValueError("expected an attached executive summary label")
        if style == "List Bullet" and not paragraph.paragraph_format.keep_together:
            raise ValueError("expected the linked bullet to stay together")
        size, bold = typography[style]
        size = {"cover_title": 28, "cover_subtitle": 15}.get(role, size)
        runs = paragraph.runs + [
            run for link in paragraph.hyperlinks for run in link.runs
        ]
        if not bold and [r.text for r in runs if r.bold] != emphasis:
            raise ValueError("incorrect emphasis on report labels or PR roles")
        for run in runs:
            _check_font(run.font, size, bold or bool(run.bold), inherited=True)
