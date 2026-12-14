"""Compose generated PR prose or verify a private GitHub readback offline."""

import argparse
import json
import os
import sys
from pathlib import Path

START = "<!-- skills:create-pr:start -->"
END = "<!-- skills:create-pr:end -->"
ISSUE_START = "<!-- skills:issue-resolution:start -->"
ISSUE_END = "<!-- skills:issue-resolution:end -->"


class Conflict(ValueError):
    """A safe diagnostic that contains no PR content."""


def snapshot(path):
    data = json.loads(path.read_bytes())
    if (
        not isinstance(data, dict)
        or not all(isinstance(data.get(key), str) for key in ("id", "title", "body"))
        or not data["id"].strip()
    ):
        raise Conflict("Invalid PR readback.")
    return data


def bounds(text, start, end):
    if (
        text.count(start) != 1
        or text.count(end) != 1
        or text.index(start) >= text.index(end)
    ):
        raise Conflict("Missing or ambiguous region. Preserve the current body.")
    return text.index(start), text.index(end) + len(end)


def region(body):
    first, last = bounds(body, START, END)
    if ISSUE_START in body or ISSUE_END in body:
        left, right = bounds(body, ISSUE_START, ISSUE_END)
        if left < last and right > first:
            raise Conflict(
                "Description and issue regions overlap. Preserve the current body."
            )
    return first, last


def compose(draft, previous=None, current=None):
    """Only the caller can establish prior provenance and publication authority."""
    if not draft.strip() or any(
        tag in draft for tag in (START, END, ISSUE_START, ISSUE_END)
    ):
        raise Conflict("Provide nonempty prose without reserved markers.")
    block = f"{START}\n\n{draft.strip()}\n\n{END}"
    if previous is None and current is None:
        return block
    if previous is None or current is None or previous["id"] != current["id"]:
        raise Conflict(
            "Refresh requires verified prior and current snapshots of the same PR."
        )
    prior = previous["body"]
    body = current["body"]
    a, b = region(prior)
    start, end = region(body)
    if prior[a:b] != body[start:end]:
        raise Conflict("Generated text changed. Preserve the current body.")
    return body[:start] + block + body[end:]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    render = commands.add_parser(
        "render", help="Wrap a new draft or refresh a verified region"
    )
    render.add_argument(
        "--draft", required=True, type=Path, help="Generated Markdown only"
    )
    render.add_argument(
        "--previous", type=Path, help="Trusted last generated PR readback"
    )
    render.add_argument(
        "--current", type=Path, help="Latest PR readback, required on refresh"
    )
    render.add_argument(
        "--output", required=True, type=Path, help="New private body file"
    )
    verify = commands.add_parser(
        "verify", help="Compare exact title and body after identity checks"
    )
    verify.add_argument(
        "--current", required=True, type=Path, help="Fresh PR readback JSON"
    )
    verify.add_argument(
        "--title-file", required=True, type=Path, help="Exact expected title"
    )
    verify.add_argument(
        "--body-file", required=True, type=Path, help="Exact expected body"
    )
    args = parser.parse_args()
    try:
        current = snapshot(args.current) if args.current else None
        if args.command == "verify":
            if (
                current["title"].encode() != args.title_file.read_bytes()
                or current["body"].encode() != args.body_file.read_bytes()
            ):
                raise Conflict(
                    "Published title or body differs. Reconcile before retrying."
                )
            print("Verified title and body.")
        else:
            if os.path.lexists(args.output):
                raise Conflict("Choose a fresh output path.")
            if args.previous and args.current and args.previous.samefile(args.current):
                raise Conflict("Use independent prior and live snapshots.")
            previous = snapshot(args.previous) if args.previous else None
            body = compose(args.draft.read_bytes().decode(), previous, current)
            if current and body == current["body"]:
                print("Unchanged. Skip the body edit.")
                return 0
            data = body.encode()
            fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as target:
                target.write(data)
            print("Prepared private body file.")
        return 0
    except Conflict as exc:
        print(exc, file=sys.stderr)
    except (OSError, ValueError):
        print("Invalid input or private file error. Do not publish.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
