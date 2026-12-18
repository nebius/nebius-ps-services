"""Performance-report selectors and a single calendar window for all sources."""

import calendar
from datetime import date, datetime, time, timedelta, timezone
import os
from pathlib import Path
import re
import subprocess
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

STYLE = "performance-feedback-report"
SELECTORS = {"repo", "sources", "since", "user"}
REPO = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}/[a-zA-Z0-9_.-]{1,100}")
RELATIVE = re.compile(r"([1-9][0-9]*) (day|week|month)s? ago", re.I)
GITHUB_REMOTE = re.compile(
    r"(?:https://github\.com/|ssh://git@github\.com/|git@github\.com:)(.+)",
    re.ASCII | re.IGNORECASE,
)


def _valid_repo(value):
    return REPO.fullmatch(value) and value.split("/")[1] not in (".", "..")


def _checkout_repo(cwd):
    """Read local fetch targets without network, URL rewriting or Git env overrides."""

    def git(*args):
        result = subprocess.run(
            ["git", *args],
            cwd=cwd,
            env={
                "PATH": os.environ.get("PATH", os.defpath),
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": os.devnull,
            },
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
        return result.stdout if result.returncode == 0 else b""

    try:
        if git("rev-parse", "--is-inside-work-tree").strip() != b"true":
            return None
        raw = git(
            "config",
            "--local",
            "--no-includes",
            "--null",
            "--get-regexp",
            r"^remote\..*\.url$",
        )
    except (OSError, subprocess.TimeoutExpired):
        return None

    # NUL-delimited values prevent a multiline URL from inventing a remote.
    remotes = {}
    for entry in raw.split(b"\0"):
        key, _, url = entry.partition(b"\n")
        if key:
            remotes.setdefault(key, []).append(url.decode("ascii", errors="replace"))
    urls = remotes.get(b"remote.origin.url")
    if urls is None:
        urls = [url for group in remotes.values() for url in group]
    targets = {}
    unsupported = False
    for url in urls:
        match = GITHUB_REMOTE.fullmatch(url)
        repo = match[1].removesuffix("/").removesuffix(".git") if match else ""
        if not _valid_repo(repo):
            unsupported = True
            continue
        targets.setdefault(repo.casefold(), repo)
    if len(targets) > 1 or (targets and unsupported):
        raise ValueError("ambiguous GitHub checkout, specify --repo OWNER/REPO")
    return next(iter(targets.values()), None)


def _local_zone():
    try:
        if os.environ.get("TZ"):
            return ZoneInfo(os.environ["TZ"])
        with Path("/etc/localtime").open("rb") as stream:
            return ZoneInfo.from_file(stream)
    except (OSError, ValueError, ZoneInfoNotFoundError):
        return timezone.utc


def _date(value, today):
    match = RELATIVE.fullmatch(value)
    try:
        if not match:
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
                raise ValueError
            start = date.fromisoformat(value)
        else:
            n, unit = int(match[1]), match[2].lower()
            if unit == "month":
                year, index = divmod(today.year * 12 + today.month - 1 - n, 12)
                day = min(today.day, calendar.monthrange(year, index + 1)[1])
                start = date(year, index + 1, day)
            else:
                start = today - timedelta(days=n * (7 if unit == "week" else 1))
        if start > today:
            raise ValueError
    except (ValueError, OverflowError) as exc:
        raise ValueError(
            "since needs a valid nonfuture YYYY-MM-DD or N days/weeks/months ago"
        ) from exc
    return start


def selectors(options, style, split_list):
    result = {}
    for key in SELECTORS:
        value = options.get(key)
        if value is None:
            continue
        if style not in (None, STYLE):
            raise ValueError(f"{key} requires {STYLE}")
        if key in ("repo", "sources"):
            items = split_list(value, key)
            if not items:
                raise ValueError(f"{key} must not be empty")
            if key == "repo":
                if not all(_valid_repo(i) for i in items):
                    raise ValueError("repo requires comma-separated OWNER/REPO values")
                unique = {}
                for item in items:
                    unique.setdefault(item.casefold(), item)
                items = list(unique.values())
            elif set(items) - {"jira", "confluence", "github"}:
                raise ValueError("sources accepts github, jira, confluence")
            result[key] = items
        else:
            if (
                not isinstance(value, str)
                or not value.strip()
                or not value.isprintable()
            ):
                raise ValueError(f"{key} requires nonempty printable text")
            result[key] = value.strip()
    return result


def apply_profile(result, visuals, cwd, now=None):
    """Apply only to the merged brief, leaving normalization preference-only."""
    if result["style"] != STYLE:
        if SELECTORS.intersection(result):
            raise ValueError(f"report selectors require {STYLE}")
        return
    end = now if now is not None else datetime.now(_local_zone())
    if end.utcoffset() is None:
        raise ValueError("collection time must have a timezone")
    since = result.setdefault("since", "3 months ago")
    start = datetime.combine(_date(since, end.date()), time.min, end.tzinfo)
    result.update(
        start=start.isoformat(),
        end=end.isoformat(),
        timezone=getattr(end.tzinfo, "key", None),
    )
    result.setdefault("user", None)
    repos = result.setdefault("repo", [])
    if not repos and ("sources" not in result or "github" in result["sources"]):
        current = _checkout_repo(cwd)
        if current:
            repos.append(current)
    sources = result.setdefault(
        "sources", ["jira", "confluence"] + (["github"] if repos else [])
    )
    if "github" in sources and not repos:
        raise ValueError("no supported GitHub checkout, specify --repo OWNER/REPO")
    if repos and "github" not in sources:
        raise ValueError("repo requires GitHub in sources")
    for key in visuals:
        if result[key] == "auto":
            result[key] = "exclude"
    for key, value in (("length", "brief"), ("citations", "inline")):
        if result[key] == "auto":
            result[key] = value
    result["format"] = result["format"] or ["docx"]
    result["title"] = result["title"] or f"Performance Feedback Report – {end.date()}"
    result["theme"] = result["theme"] or "Simple, professional, text-focused"
    result["page_size"] = result["page_size"] or "Letter"
    result["orientation"] = result["orientation"] or "portrait"
    result["output"] = result["output"] or "~/Documents/"
