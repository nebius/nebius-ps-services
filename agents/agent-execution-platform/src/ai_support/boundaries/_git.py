"""Read complete reachable local Git objects without filters, fetches or hooks."""

from __future__ import annotations

import os
import re
import selectors
import stat
import subprocess
import time

from ._common import Denied, entries, opened, read_file, require, strings
from ._scan import Scanner

OID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
REF = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]*\Z")


class GitScanner:
    def __init__(self, request, budget):
        self.root = request["root"]
        self.refs = request["refs"]
        require(strings(self.refs))
        require(
            all(
                REF.fullmatch(ref) and ".." not in ref and not ref.endswith("/")
                for ref in self.refs
            )
        )
        self.budget = budget
        self.scanner = Scanner(request, budget)
        self.inventory = {}

    def command(self, *args, cap):
        env = {
            "PATH": os.environ.get("PATH", os.defpath),
            "LC_ALL": "C",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_SYSTEM": os.devnull,
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_NO_LAZY_FETCH": "1",
            "GIT_NO_REPLACE_OBJECTS": "1",
            "GIT_OPTIONAL_LOCKS": "0",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_ALLOW_PROTOCOL": "",
        }
        argv = [
            "git",
            "--no-replace-objects",
            "-c",
            "core.hooksPath=" + os.devnull,
            "-c",
            "protocol.allow=never",
            *args,
        ]
        chunks = []
        size = 0
        deadline = time.monotonic() + 15
        # A byte cap bounds stdout before allocation; stderr is never emitted.
        with subprocess.Popen(
            argv,
            cwd=self.root,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ) as process:
            try:
                with selectors.DefaultSelector() as selector:
                    selector.register(process.stdout, selectors.EVENT_READ)
                    while True:
                        remaining = deadline - time.monotonic()
                        require(remaining > 0, "UNINSPECTABLE", "git")
                        require(selector.select(remaining), "UNINSPECTABLE", "git")
                        chunk = os.read(process.stdout.fileno(), min(65536, cap - size + 1))
                        if not chunk:
                            break
                        size += len(chunk)
                        require(size <= cap, "LIMIT", "git")
                        chunks.append(chunk)
                require(
                    process.wait(timeout=max(0.01, deadline - time.monotonic())) == 0,
                    "UNINSPECTABLE",
                    "git",
                )
            finally:
                if process.poll() is None:
                    process.kill()
                process.wait()
        return b"".join(chunks)

    def metadata(self, descriptor, prefix="", depth=0, *, compare=False):
        for name in entries(descriptor, self.budget, "git"):
            relative = prefix + "/" + name if prefix else name
            require(
                relative
                not in {
                    "commondir",
                    "gitdir",
                    "shallow",
                    "objects/info/alternates",
                    "objects/info/http-alternates",
                    "info/grafts",
                    "refs/replace",
                },
                "UNINSPECTABLE",
                "git",
            )
            with opened(name, parent=descriptor, location="git") as (child, info):
                signature = (
                    info.st_dev,
                    info.st_ino,
                    info.st_mode,
                    info.st_nlink,
                    info.st_size,
                    info.st_mtime_ns,
                    info.st_ctime_ns,
                )
                if compare:
                    require(self.inventory.get(relative) == signature, "UNINSPECTABLE", "git")
                else:
                    self.budget.member(depth)
                    self.inventory[relative] = signature
                if stat.S_ISDIR(info.st_mode):
                    self.metadata(child, relative, depth + 1, compare=compare)
                elif not compare and relative in {"config", "config.worktree"}:
                    content = read_file(child, info, self.budget, "git").decode("utf-8")
                    require(
                        not re.search(r"(?im)^\s*\[\s*include(?:if)?(?:\s|\])", content),
                        "UNINSPECTABLE",
                        "git",
                    )
                    require(
                        not re.search(r"(?i)partialclone|promisor|worktreeconfig", content),
                        "UNINSPECTABLE",
                        "git",
                    )

    def object(self, oid):
        require(OID.fullmatch(oid), "UNINSPECTABLE", "git")
        kind = self.command("cat-file", "-t", oid, cap=32).strip()
        size = int(self.command("cat-file", "-s", oid, cap=32).strip())
        self.budget.size(size, "git")
        require(kind in {b"commit", b"tag", b"tree", b"blob"}, "UNINSPECTABLE", "git")
        content = self.command("cat-file", kind.decode("ascii"), oid, cap=size)
        require(len(content) == size, "UNINSPECTABLE", "git")
        self.budget.take(size, "git")
        return kind, content

    def run(self):
        with opened(self.root) as (root_fd, root_info):
            require(stat.S_ISDIR(root_info.st_mode), "UNINSPECTABLE", "git")
            with opened(".git", parent=root_fd, location="git") as (git_fd, git_info):
                require(stat.S_ISDIR(git_info.st_mode), "UNINSPECTABLE", "git")
                self.metadata(git_fd)
                pending = []
                for ref in self.refs:
                    oid = (
                        self.command("rev-parse", "--verify", "--end-of-options", ref, cap=128)
                        .strip()
                        .decode("ascii")
                    )
                    require(OID.fullmatch(oid), "UNINSPECTABLE", "git")
                    pending.append((oid, "", 0, 0))
                seen = set()
                while pending:
                    oid, path, depth, mode = pending.pop()
                    if (oid, path) in seen:
                        continue
                    seen.add((oid, path))
                    place = self.budget.member(depth)
                    kind, content = self.object(oid)
                    if kind == b"blob":
                        require(path, "UNINSPECTABLE", place)
                        self.scanner.payload(content, path, mode, depth, place)
                    elif kind in {b"commit", b"tag"}:
                        text = content.decode("utf-8")
                        self.scanner.text(text, place)
                        header, separator, _ = text.partition("\n\n")
                        require(separator, "UNINSPECTABLE", place)
                        links = []
                        for line in header.splitlines():
                            field, _, value = line.partition(" ")
                            if field in ({"tree", "parent"} if kind == b"commit" else {"object"}):
                                require(OID.fullmatch(value), "UNINSPECTABLE", place)
                                links.append((value, "", 0, 0))
                        require(links, "UNINSPECTABLE", place)
                        pending.extend(links)
                    else:
                        position = 0
                        width = len(oid) // 2
                        while position < len(content):
                            end = content.index(b"\x00", position)
                            entry_mode, entry_name = content[position:end].split(b" ", 1)
                            require(
                                entry_mode in {b"40000", b"100644", b"100755"}, "UNSAFE_PATH", place
                            )
                            require(b"/" not in entry_name, "UNSAFE_PATH", place)
                            name = entry_name.decode("utf-8")
                            relative = path + "/" + name if path else name
                            self.scanner.path(relative, place, directory=entry_mode == b"40000")
                            target = content[end + 1 : end + 1 + width]
                            require(len(target) == width, "UNINSPECTABLE", place)
                            pending.append((target.hex(), relative, depth + 1, int(entry_mode, 8)))
                            require(
                                len(pending) <= self.budget.limits["max_members"], "LIMIT", place
                            )
                            position = end + 1 + width
                self.metadata(git_fd, compare=True)


def inspect_git(request, budget):
    try:
        GitScanner(request, budget).run()
    except subprocess.SubprocessError:
        raise Denied("UNINSPECTABLE", "git") from None
