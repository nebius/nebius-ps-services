"""Synthetic performance profile checks. No account, network or home writes."""

from datetime import datetime
from copy import deepcopy
import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from resolve_options import normalize, resolve
from feedback import check_access, check_docx, prepare_report, resolve_self
from feedback_text import render_html, render_markdown
from preflight import capabilities


STYLE = "performance-feedback-report"
ZONE = ZoneInfo("America/Los_Angeles")
NOW = datetime(2024, 5, 31, 11, 30, tzinfo=ZONE)


class FeedbackOptions(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.home = Path(root.name).resolve()
        env = patch.dict("os.environ", HOME=str(self.home))
        env.start()
        self.addCleanup(env.stop)

    def brief(self, **options):
        return resolve({"style": STYLE, **options}, self.home, now=NOW)

    def git(self, *args):
        subprocess.run(
            ["git", "-C", self.home, *args],
            env={
                "PATH": os.environ.get("PATH", os.defpath),
                "HOME": str(self.home),
                "GIT_CONFIG_NOSYSTEM": "1",
            },
            check=True,
        )

    def checkout(self, remote, name="origin"):
        self.git("init", "-q")
        self.git_config(name, remote)

    def git_config(self, name, remote):
        self.git("config", "--local", "--add", f"remote.{name}.url", remote)

    def test_checkout_default_uses_invocation_directory(self):
        child = self.home / "sub directory"
        child.mkdir()
        unrelated = self.home / "unrelated.git"
        with patch.dict(os.environ, GIT_DIR=str(unrelated), GIT_WORK_TREE=str(child)):
            self.checkout("git@github.com:Example/Platform.git")
            self.git_config("upstream", "https://github.com/other/project")
            brief = resolve({}, child, selections={"style": STYLE}, now=NOW)
        self.assertFalse(unrelated.exists())
        self.assertEqual(brief["repo"], ["Example/Platform"])
        self.assertEqual(brief["sources"], ["jira", "confluence", "github"])
        self.assertEqual(self.brief(sources="github")["repo"], brief["repo"])
        self.assertEqual(self.brief(user="Morgan")["repo"], brief["repo"])
        with self.assertRaisesRegex(ValueError, "repository coverage"):
            check_access(
                brief, SUBJECT, {k: fixtures()[k] for k in ("jira", "confluence")}
            )

    def test_checkout_unique_fallback_and_ambiguous_sources(self):
        self.checkout("https://github.com/example/core.git/", "upstream")
        self.assertEqual(self.brief()["repo"], ["example/core"])
        self.git_config("mirror", "ssh://git@github.com/Example/Core.git")
        self.assertEqual(self.brief()["repo"], ["example/core"])
        self.git_config("mirror", "https://github.com/example/other")
        with self.assertRaisesRegex(ValueError, "--repo"):
            self.brief()
        self.assertEqual(self.brief(repo="demo/only")["repo"], ["demo/only"])
        self.assertEqual(self.brief(sources="jira")["repo"], [])

    def test_checkout_does_not_silently_drop_conflicting_urls(self):
        self.checkout("https://other.example/example/core")
        self.git_config("origin", "https://github.com/example/core/")
        self.git_config("origin", "https://github.com/example/other")
        with self.assertRaisesRegex(ValueError, "--repo"):
            self.brief()

    def test_checkout_ignored_for_overrides_and_other_styles(self):
        with patch("feedback_options.subprocess.run", side_effect=AssertionError):
            self.assertNotIn("repo", normalize({"style": STYLE}))
            self.assertEqual(self.brief(repo="demo/core")["repo"], ["demo/core"])
            self.assertEqual(self.brief(sources="jira,confluence")["repo"], [])
            resolve({"style": "doc", "format": "md"}, self.home)

    def test_checkout_rejects_untrusted_remote_values(self):
        self.checkout("https://github.com.invalid/a/b.git")
        for url in (
            "https://github.com.invalid/a/b.git",
            "file:///tmp/a/b",
            "https://user@github.com/a/b",
            "https://github.com/a/b?query",
            "git@github.com:a/b.git\nremote.origin.url\nhttps://github.com/x/y",
            "https://github.com/a/..",
            "ssh://git@elsewhere.example/a/b",
        ):
            with self.subTest(url=url):
                self.git("config", "--local", "remote.origin.url", url)
                self.assertEqual(self.brief()["sources"], ["jira", "confluence"])
                with self.assertRaisesRegex(ValueError, "--repo") as err:
                    self.brief(sources="github")
                self.assertNotIn(url, str(err.exception))

    def test_default_only_at_resolution(self):
        prefs = normalize({"style": STYLE})
        self.assertEqual(prefs["format"], [])
        self.assertEqual(prefs["notes"], "auto")
        result = self.brief()
        self.assertEqual(result["sources"], ["jira", "confluence"])
        self.assertEqual(result["repo"], [])
        self.assertIsNone(result["user"])
        self.assertEqual(result["start"], "2024-02-29T00:00:00-08:00")
        self.assertEqual(result["end"], "2024-05-31T11:30:00-07:00")
        self.assertEqual(result["title"], "Performance Feedback Report – 2024-05-31")
        self.assertFalse(result["cover_page"])
        self.assertFalse(self.brief(no_cover_page=True)["cover_page"])
        self.assertTrue(self.brief(cover_page=True)["cover_page"])
        self.assertEqual(result["theme"], "Simple, professional, text-focused")
        self.assertEqual(self.brief(theme="Minimal")["theme"], "Minimal")
        self.assertEqual(result["length"], "brief")
        self.assertEqual(result["page_size"], "Letter")
        self.assertEqual(result["orientation"], "portrait")
        self.assertEqual(result["citations"], "inline")
        for key in ("images", "charts", "tables", "diagrams", "notes", "toc"):
            self.assertEqual(result[key], "exclude")
        dest = self.home / "Documents" / "Performance-Feedback-Report-2024-05-31.docx"
        self.assertEqual(result["outputs"], {"docx": str(dest)})
        self.assertFalse(dest.parent.exists())
        dest.parent.mkdir()
        dest.touch()
        with self.assertRaisesRegex(ValueError, "exists"):
            self.brief()

    def test_overrides_and_scope(self):
        result = self.brief(
            since="6 weeks ago",
            repo="demo/core, demo/lib, DEMO/Core",
            sources="github, jira",
            title="Review",
            tables=True,
            toc=True,
            format="docx,pdf,md,html",
            length="standard",
            output="./review",
            page_size="A4",
            orientation="landscape",
            user="Morgan Example",
        )
        self.assertEqual(result["start"][:10], "2024-04-19")
        self.assertEqual(result["repo"], ["demo/core", "demo/lib"])
        self.assertEqual(result["sources"], ["github", "jira"])
        self.assertEqual(result["tables"], "emphasize")
        self.assertEqual(result["toc"], "emphasize")
        self.assertEqual(result["page_size"], "A4")
        self.assertEqual(result["outputs"]["pdf"], str(self.home / "review.pdf"))
        self.assertEqual(result["user"], "Morgan Example")
        self.assertEqual(self.brief(since="30 days ago")["start"][:10], "2024-05-01")
        self.assertEqual(
            self.brief(since="2024-03-10")["start"], "2024-03-10T00:00:00-08:00"
        )
        self.assertEqual(self.brief(since="2024-05-31")["start"][:10], "2024-05-31")
        self.assertIn("github", self.brief(repo="a/b")["sources"])
        self.assertEqual(self.brief(sources="confluence")["sources"], ["confluence"])
        inferred = resolve(
            {"since": "1 month ago"}, self.home, selections={"style": STYLE}, now=NOW
        )
        self.assertEqual(inferred["start"][:10], "2024-04-30")

    def test_invalid_before_reads(self):
        for options in [
            {"since": "2024-06-01"},
            {"since": "2024-02-30"},
            {"since": "yesterday"},
            {"since": "0 days ago"},
            {"since": "1.5 months ago"},
            {"since": True},
            {"user": " "},
            {"user": "a\nb"},
            {"sources": "github"},
            {"sources": []},
            {"repo": "a/b", "sources": "jira"},
            {"repo": "../a"},
            {"repo": "a/.."},
            {"sources": "gitlab"},
            {"repo": []},
            {"repo": "demo/core,"},
            {"format": "pptx"},
            {"notes": True},
            {"style": "report", "user": "Alex"},
            {"style": "report", "repo": "demo/lib"},
            {"style": "doc", "since": "2024-02-10"},
        ]:
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.brief(**options)


VIEWERS = {
    "atlassian": {"id": "a1", "name": "Morgan Example"},
    "github": {"id": "gh1", "name": "morgan-example"},
}
SUBJECT = {
    "selector": None,
    "github": "gh1",
    "atlassian": "a1",
    "name": "Morgan Example",
    "same_person": True,
}
AT = "2024-05-10T20:00:00Z"
ORIGIN = "https://team.example.org"


def stream(account, *items, **summaries):
    return dict(
        accessible=True,
        complete=True,
        viewer_id=account,
        subject_id=account,
        origin=ORIGIN,
        start="2024-02-29T00:00:00-08:00",
        end=NOW.isoformat(),
        items=list(items),
        total=len({row["id"] for row in items}),
        **summaries,
    )


def pr(number, at, **details):
    return dict(
        id=f"p{number}",
        number=number,
        merged=True,
        url=f"https://github.com/example/platform/pull/{number}",
        link_verified=True,
        at=at,
        **details,
    )


def jira_event(at=AT, subject_id="a1", kind="comment", **overrides):
    return (
        dict(at=at, subject_id=subject_id, kind=kind, reference="e1", verified=True)
        | overrides
    )


def ticket(i, at=AT, **overrides):
    return {
        **dict(
            id=str(i),
            key=f"OPS-{i}",
            status="In progress",
            events=[jira_event(at)],
            title="Investigate intermittent gateway failures",
            link_verified=True,
            url=f"{ORIGIN}/browse/OPS-{i}",
        ),
        **overrides,
    }


def fixtures():
    return {
        "github:example/platform": stream(
            "gh1",
            pr(
                2,
                "2024-02-29T08:00:00Z",
                author_id="gh1",
                important=True,
                projects=["services/cli"],
                summary="Added validation for gateway configuration before provisioning.",
            ),
            pr(3, AT, author_id="gh2", contributor_ids=[], reviewer_id="gh1"),
            pr(4, AT, author_id="gh1", important=False),
            pr(
                5,
                "2024-05-31T18:30:00Z",
                author_id="gh2",
                contributor_ids=["gh1"],
                important=True,
                projects=["services/gateway"],
                summary="Co-developed automatic failover for gateway connections.",
            ),
            project_summaries={
                "services/cli": "Morgan added configuration checks before provisioning.",
                "services/gateway": "Morgan helped add automatic connection failover.",
            },
        ),
        "github:example/lib": stream("gh1"),
        "jira": stream(
            "a1",
            ticket(2),
            ticket(2),
            ticket(1),
            ticket(
                4,
                status="Reopened",
                title="Review routing policies",
                at="2024-05-12T04:00:00Z",
            ),
            executive_summary="Morgan investigated gateway failures and reviewed routing.",
        ),
        "confluence": stream(
            "a1",
            dict(
                type="page",
                creator_id="a1",
                title="Gateway deployment guide",
                id="10",
                at=AT,
                url=ORIGIN + "/wiki/pages/10",
                link_verified=True,
            ),
            executive_summary="Morgan’s guide explains how to deploy a gateway.",
        ),
    }


class ReportTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name).resolve()
        self.brief = resolve(
            dict(
                style=STYLE, repo="example/platform,example/lib", output="feedback.docx"
            ),
            self.root,
            now=NOW,
        )
        self.data = fixtures()

    def test_self_from_selected_viewers_without_email(self):
        for sources in (["jira"], ["confluence"], ["jira", "confluence"], ["github"]):
            with self.subTest(sources=sources):
                provider = "github" if sources == ["github"] else "atlassian"
                brief = dict(self.brief, sources=sources)
                subject = resolve_self(brief, {provider: VIEWERS[provider]})
                self.assertIsNone(subject["selector"])
                self.assertEqual(subject[provider], VIEWERS[provider]["id"])
                self.assertEqual(subject["name"], VIEWERS[provider]["name"])
                streams = {
                    k: v for k, v in self.data.items() if k.split(":")[0] in sources
                }
                prepare_report(brief, subject, streams)

    def test_self_requires_verified_identity_and_provider_link(self):
        for profile in (
            None,
            {},
            {"id": "a1"},
            {"name": "Morgan Example"},
            {"id": " a1 ", "name": "Morgan Example"},
        ):
            with self.subTest(profile=profile), self.assertRaises(ValueError):
                resolve_self(dict(self.brief, sources=["jira"]), {"atlassian": profile})
        for proof in (False, None, "true", 1):
            with self.subTest(proof=proof), self.assertRaises(ValueError):
                resolve_self(self.brief, VIEWERS, same_person=proof)
        self.assertEqual(resolve_self(self.brief, VIEWERS, same_person=True), SUBJECT)
        with self.assertRaises(ValueError):
            check_access(self.brief, dict(SUBJECT, same_person=False), self.data)

    def test_self_rechecks_reader_on_empty_or_changed_streams(self):
        for key, row in self.data.items():
            for reader in (None, "other"):
                streams = {
                    **self.data,
                    key: dict(row, viewer_id=reader, items=[], total=0),
                }
                with (
                    self.subTest(key=key, reader=reader),
                    self.assertRaises(ValueError),
                ):
                    prepare_report(self.brief, SUBJECT, streams)
        self.data["confluence"]["origin"] = "https://other.example.org"
        with self.assertRaises(ValueError):
            check_access(self.brief, SUBJECT, self.data)

    def test_explicit_person_is_never_replaced_by_reader(self):
        brief = dict(self.brief, user="Morgan")
        with self.assertRaises(ValueError):
            resolve_self(brief, VIEWERS, same_person=True)
        for stream_data in self.data.values():
            stream_data["viewer_id"] = "another-reader"
        target = dict(SUBJECT, selector="Morgan")
        prepare_report(brief, target, self.data)
        with self.assertRaises(ValueError):
            check_access(brief, dict(target, same_person=False), self.data)

    def test_sorted_deduplicated_filtered(self):
        self.data["github:example/platform"]["items"][0]["contributor_ids"] = ["gh1"]
        subtitle, sections = prepare_report(self.brief, SUBJECT, self.data)
        self.assertTrue(subtitle.startswith("Morgan Example   ·   "))
        self.assertTrue(all("Morgan" in s.summaries[0].text for s in sections))
        self.assertEqual(
            [row for section in sections for row in section.statistics],
            [
                (
                    "Selected merges in example/platform",
                    "1 as author   ·   1 as contributor",
                ),
                ("Jira tickets", "3 with verified involvement"),
                ("Confluence pages", "1 created"),
            ],
        )
        self.assertIn("2024-02-29 to 2024-05-31", subtitle)
        self.assertEqual(
            [part.heading for part in sections],
            ["Deployment work", "Jira Tickets", "Confluence Pages"],
        )
        self.assertEqual([x.label for x in sections[0].bullets], ["#5", "#2"])
        self.assertEqual(
            [x.role for x in sections[0].bullets], ["Contributor", "Author"]
        )
        self.assertEqual(
            [x.label for x in sections[1].bullets], ["OPS-4", "OPS-1", "OPS-2"]
        )
        self.assertIn("2024-05-11 · Reopened", sections[1].bullets[0].after)
        self.assertEqual(sections[2].bullets[0].label, "Gateway deployment guide")

    def test_empty_and_multiple_repos(self):
        self.data["confluence"] = stream("a1")
        second = pr(
            8,
            AT,
            author_id="gh1",
            important=True,
            projects=["."],
            summary="Improved validation.",
        )
        second["url"] = "https://github.com/example/lib/pull/8"
        self.data["github:example/lib"] = stream(
            "gh1", second, project_summaries={".": "Improved input validation."}
        )
        _, sections = prepare_report(self.brief, SUBJECT, self.data)
        self.assertEqual(
            [part.heading for part in sections], ["Deployment work", "Jira Tickets"]
        )
        github = sections[0]
        self.assertEqual(
            github.statistics[1],
            ("Selected merges in example/lib", "1 as author   ·   0 as contributor"),
        )
        self.assertEqual([b.label for b in github.bullets], ["#5", "#8", "#2"])
        self.assertEqual(github.bullets[1].before, "2024-05-10 · example/lib · ")
        self.assertEqual(
            [box.project for box in github.summaries],
            [
                "example/platform · services/gateway",
                "example/lib",
                "example/platform · services/cli",
            ],
        )
        for s in self.data.values():
            s.update(items=[], total=0)
            s.pop("executive_summary", None)
            s.pop("project_summaries", None)
        self.assertEqual(prepare_report(self.brief, SUBJECT, self.data)[1], [])

    def test_project_coverage_and_one_summary_per_atlassian_source(self):
        repo = self.data["github:example/platform"]
        repo["items"][0]["projects"].append("services/gateway")
        second = ticket(
            9, key="NET-9", url=ORIGIN + "/browse/NET-9", title="Check network policy"
        )
        self.data["jira"]["items"].append(second)
        self.data["jira"]["total"] += 1
        pages = self.data["confluence"]
        pages["items"].append(
            dict(
                pages["items"][0],
                id="11",
                title="Network policy",
                url=ORIGIN + "/wiki/spaces/NET/pages/11",
            )
        )
        pages["total"] += 1
        pages["executive_summary"] = (
            "The guides cover gateway deployment and network policy."
        )
        _, (git, jira, wiki) = prepare_report(self.brief, SUBJECT, self.data)
        self.assertEqual(
            [box.project for box in git.summaries], ["services/gateway", "services/cli"]
        )
        self.assertEqual([b.label for b in git.bullets], ["#5", "#2"])
        self.assertEqual(git.statistics[0][1], "1 as author   ·   1 as contributor")
        self.assertEqual(wiki.statistics, (("Confluence pages", "2 created"),))
        for group, source, count in ((jira, "jira", 4), (wiki, "confluence", 2)):
            self.assertEqual(len(group.bullets), count)
            self.assertEqual(len(group.summaries), 1)
            self.assertFalse(group.summaries[0].project)
            self.assertEqual(
                group.summaries[0].text, self.data[source]["executive_summary"]
            )

    def test_same_day_merge_instant_and_reproducible_project_order(self):
        second = pr(
            9,
            "2024-05-31T20:00:00+02:00",
            author_id="gh1",
            important=True,
            projects=["services/cli"],
            summary="Validated input.",
        )
        second["url"] = "https://github.com/example/lib/pull/9"
        self.data["github:example/lib"] = stream(
            "gh1", second, project_summaries={"services/cli": "Added input validation."}
        )
        _, sections = prepare_report(self.brief, SUBJECT, self.data)
        self.assertEqual([b.label for b in sections[0].bullets], ["#5", "#9", "#2"])
        second["at"] = "2024-05-31T18:30:00Z"
        reversed_brief = dict(self.brief, repo=self.brief["repo"][::-1])
        reverse = prepare_report(reversed_brief, SUBJECT, self.data)[1][0]
        forward = prepare_report(self.brief, SUBJECT, self.data)[1][0]
        self.assertEqual(reverse.statistics, forward.statistics[::-1])
        self.assertEqual(reverse.summaries, forward.summaries)
        self.assertEqual(reverse.bullets, forward.bullets)

    def test_invalid_summaries_and_projects_block(self):
        repo = "github:example/platform"
        for key, changes in (
            (repo, {"project_summaries": {}}),
            (
                repo,
                {
                    "project_summaries": {
                        **self.data[repo]["project_summaries"],
                        "missing": "No PR",
                    }
                },
            ),
            (repo, {"executive_summary": "Combined."}),
            ("jira", {"executive_summary": " "}),
            ("jira", {"project_summaries": {"OPS": "Problems."}}),
            ("confluence", {"executive_summary": ["One", "Two"]}),
            ("confluence", {"executive_summary": "Hidden\u202etext"}),
        ):
            streams = deepcopy(self.data)
            streams[key].update(changes)
            with self.subTest(key=key, changes=changes), self.assertRaises(ValueError):
                prepare_report(self.brief, SUBJECT, streams)
        for paths in (
            None,
            [],
            "services/cli",
            ["a", "a"],
            ["unknown"],
            ["../x"],
            ["/x"],
        ):
            streams = deepcopy(self.data)
            streams[repo]["items"][0]["projects"] = paths
            with self.subTest(paths=paths), self.assertRaises(ValueError):
                prepare_report(self.brief, SUBJECT, streams)

    def test_missing_scope_or_partial_inventory_blocks(self):
        for key in self.data:
            for change in (
                None,
                {"total": 88},
                {"accessible": False},
                {"complete": False},
                {"start": AT},
                {"end": AT},
                {"subject_id": "other"},
                {"complete": "false"},
            ):
                streams = deepcopy(self.data)
                if change is None:
                    del streams[key]
                else:
                    streams[key].update(change)
                with (
                    self.subTest(source=key, change=change),
                    self.assertRaises(ValueError),
                ):
                    prepare_report(self.brief, SUBJECT, streams)
        with self.assertRaises(ValueError):
            check_access(dict(self.brief, user="Taylor"), SUBJECT, self.data)
        check_access(
            dict(self.brief, user="Morgan"), dict(SUBJECT, selector="Morgan"), self.data
        )

    def test_evidence_errors_and_unverified_links(self):
        for key, change in [
            ("github:example/platform", {"merged": False}),
            ("github:example/platform", {"number": 100}),
            ("github:example/platform", {"at": "2024-02-29T07:59:59Z"}),
            ("github:example/platform", {"important": None}),
            ("github:example/platform", {"author_id": None, "contributor_ids": []}),
            (
                "github:example/platform",
                {"author_id": "gh2", "contributor_ids": [None]},
            ),
            ("github:example/platform", {"author_id": 123, "contributor_ids": [45]}),
            ("jira", {"events": None}),
            ("jira", {"events": [jira_event(reference=" ")]}),
            ("jira", {"events": [jira_event(kind="updated")]}),
            ("jira", {"events": [jira_event(verified=False)]}),
            ("jira", {"url": ORIGIN + "/browse/OPS-4?auth=example"}),
            ("jira", {"url": ORIGIN + "/browse/OPS-99"}),
            ("jira", {"events": [jira_event("2024-05-31")]}),
            ("jira", {"events": [jira_event("2024-04-30T12:00:00")]}),
            ("confluence", {"type": "blogpost"}),
            ("confluence", {"creator_id": "other"}),
            ("confluence", {"url": ORIGIN + "/wiki/spaces/DEMO/pages/11/Other"}),
            ("confluence", {"link_verified": False}),
            ("confluence", {"url": "file:///private"}),
            ("confluence", {"url": "https://team.example.org@bad.example/doc"}),
            ("confluence", {"url": "https://unverified.example/doc"}),
        ]:
            streams = deepcopy(self.data)
            streams[key]["items"][-1 if key == "jira" else 0].update(change)
            with self.subTest(key=key, change=change), self.assertRaises(ValueError):
                prepare_report(self.brief, SUBJECT, streams)
        self.data["jira"]["items"][0]["title"] = "Contradictory"
        with self.assertRaisesRegex(ValueError, "conflicting"):
            prepare_report(self.brief, SUBJECT, self.data)

    def test_contributor_credit_requires_a_resolved_pr_author(self):
        row = self.data["github:example/platform"]["items"][-1]
        self.assertIn(SUBJECT["github"], row["contributor_ids"])
        for author in (None, 123, " gh1 ", "", "gh\n1"):
            row["author_id"] = author
            with self.subTest(author=author), self.assertRaises(ValueError):
                prepare_report(self.brief, SUBJECT, self.data)

    def test_one_source_only_shows_its_own_included_work(self):
        for source, label in (
            ("github", "Selected merges in example/platform"),
            ("jira", "Jira tickets"),
            ("confluence", "Confluence pages"),
        ):
            with self.subTest(source=source):
                brief = dict(self.brief, sources=[source])
                streams = {
                    k: v for k, v in self.data.items() if k.split(":")[0] == source
                }
                subtitle, (section,) = prepare_report(brief, SUBJECT, streams)
                self.assertEqual([key for key, _ in section.statistics], [label])
                html = render_html(brief, subtitle, [section])
                self.assertIn(
                    f'<div class="overview">\n<p><strong>{label}</strong>', html
                )
                self.assertIn(
                    f"\n\n> **{label}**", render_markdown(brief, subtitle, [section])
                )

    def test_jira_scopes_events_before_latest_date_summary_and_count(self):
        brief = dict(self.brief, sources=["jira"], repo=[], user="Morgan")
        target = dict(SUBJECT, selector="Morgan")
        before = "2024-02-29T07:59:59Z"
        after = "2024-05-31T18:30:01Z"
        candidate = stream(
            "a1",
            ticket(
                1,
                events=[
                    jira_event(before),
                    jira_event(subject_id="reader"),
                    jira_event(brief["start"], kind="participant_added"),
                    jira_event(after),
                ],
            ),
            ticket(2, events=[jira_event(before), jira_event(subject_id="reader")]),
            ticket(
                3,
                events=[
                    jira_event(),
                    jira_event("2024-05-31T18:30:00Z", kind="comment_edit"),
                ],
            ),
            ticket(4, events=[], updated=AT, assignee="a1"),
            ticket(5, at=after),
            executive_summary="Morgan reviewed two issues.",
        )
        candidate["viewer_id"] = "reader"
        _, (section,) = prepare_report(brief, target, {"jira": candidate})
        self.assertEqual([b.label for b in section.bullets], ["OPS-3", "OPS-1"])
        self.assertIn("2024-05-31", section.bullets[0].after)
        self.assertIn("2024-02-29", section.bullets[1].after)
        self.assertEqual(
            section.statistics, (("Jira tickets", "2 with verified involvement"),)
        )

    def test_jira_empty_after_filter_omits_summary_and_statistics(self):
        skipped = stream(
            "a1",
            ticket(1, events=[jira_event(subject_id="other")]),
            ticket(2, events=[jira_event("2024-05-31", kind="credit", recorded_at=AT)]),
        )
        self.data["jira"] = skipped
        _, sections = prepare_report(self.brief, SUBJECT, self.data)
        self.assertEqual(
            [s.heading for s in sections], ["Deployment work", "Confluence Pages"]
        )
        skipped["executive_summary"] = "Unrelated."
        with self.assertRaisesRegex(ValueError, "without reportable"):
            prepare_report(self.brief, SUBJECT, self.data)

    def test_date_only_credit(self):
        events = [
            jira_event("2024-04-29", kind="credit", recorded_at=AT),
            jira_event("2024-05-10", kind="credit", recorded_at="2024-06-01T12:00:00Z"),
        ]
        self.data["jira"]["items"] = [ticket(1, events=events)]
        self.data["jira"]["total"] = 1
        _, sections = prepare_report(self.brief, SUBJECT, self.data)
        self.assertIn("2024-04-29", sections[1].bullets[0].after)

    def test_conflicting_inventory_identities_block_delivery(self):
        first = self.data["github:example/platform"]["items"][0]
        other_repo = dict(first, url="https://github.com/example/lib/pull/2")
        for key, conflict in (
            ("jira", stream("a1", ticket(2), ticket(2, id="11"))),
            (
                "github:example/platform",
                stream("gh1", first, dict(first, id="other", important=False)),
            ),
            ("github:example/lib", stream("gh1", other_repo)),
        ):
            with (
                self.subTest(source=key),
                self.assertRaisesRegex(ValueError, "conflict"),
            ):
                prepare_report(self.brief, SUBJECT, {**self.data, key: conflict})
        # Different repositories may have the same local number.
        self.data["github:example/lib"] = stream(
            "gh1",
            dict(other_repo, id="other"),
            project_summaries={"services/cli": "Added configuration checks."},
        )
        _, sections = prepare_report(self.brief, SUBJECT, self.data)
        self.assertEqual([b.label for b in sections[0].bullets], ["#5", "#2", "#2"])

    def test_display_spaces_do_not_weaken_identifier_checks(self):
        self.data["jira"] = stream(
            "a1",
            ticket(1, title="  Service\u00a0operations  "),
            executive_summary="Reviewed service operations.",
        )
        page = self.data["confluence"]["items"][0]
        page["title"] = "Migration\u202fguide"
        _, sections = prepare_report(self.brief, SUBJECT, self.data)
        self.assertIn(" — Service operations · ", sections[1].bullets[0].after)
        self.assertEqual(sections[2].bullets[0].label, "Migration guide")
        for field, value in (
            ("title", "Hidden\u202etext"),
            ("title", "Guide\n"),
            ("id", "1\u00a00"),
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                streams = deepcopy(self.data)
                streams["confluence"]["items"][0][field] = value
                prepare_report(self.brief, SUBJECT, streams)

    def test_padded_evidence_is_rejected_before_attribution_or_counting(self):
        for source, field in (
            ("jira", "subject_id"),
            ("jira", "key"),
            ("jira", "at"),
            ("confluence", "creator_id"),
            ("confluence", "id"),
            ("github:example/platform", "id"),
            ("github:example/platform", "url"),
        ):
            streams = deepcopy(self.data)
            row = streams[source]["items"][-1]
            if source == "jira" and field in ("at", "subject_id"):
                row = row["events"][0]
            row[field] = f" {row[field]} "
            with (
                self.subTest(source=source, field=field),
                self.assertRaises(ValueError),
            ):
                prepare_report(self.brief, SUBJECT, streams)

        for provider in ("atlassian", "github"):
            subject = dict(SUBJECT)
            subject[provider] += " "
            with self.subTest(provider=provider), self.assertRaises(ValueError):
                check_access(self.brief, subject, self.data)

    def test_invalid_site_fails_preflight_even_for_empty_results(self):
        for source in ("jira", "confluence"):
            # Isolate each probe so a cross-site mismatch cannot mask a bad origin.
            brief = dict(self.brief, sources=[source], repo=[])
            for origin in (
                None,
                "http://example.org",
                "https://example.org/wiki",
                f" {ORIGIN}",
                "https://example.org?extra",
                "https://user@example.org",
                "https://example.org:",
                "https://example.org:invalid",
                "https://example.org:65536",
            ):
                streams = {source: dict(stream("a1"), origin=origin)}
                with (
                    self.subTest(source=source, origin=origin),
                    self.assertRaises(ValueError),
                ):
                    check_access(brief, SUBJECT, streams)

    def test_markdown_prose_stays_prose(self):
        self.data["jira"]["executive_summary"] = "# Incident review"
        self.data["confluence"]["executive_summary"] = "1. Initial setup and recovery."
        _, parts = prepare_report(self.brief, SUBJECT, self.data)
        md = render_markdown(self.brief, "- Morgan Example", parts)
        self.assertIn(r"\- Morgan Example", md)
        self.assertIn(r"> \# Incident review", md)
        self.assertIn(r"> 1\. Initial setup and recovery.", md)

    def test_portable_outlines_and_escaping(self):
        self.data["confluence"]["items"][0]["title"] = "Guide [A](evil) <script>"
        self.data["jira"]["executive_summary"] = "Reviewed *routing* & </p><script>."
        subtitle, parts = prepare_report(self.brief, SUBJECT, self.data)
        html = render_html(self.brief, subtitle, parts)
        md = render_markdown(self.brief, subtitle, parts)
        for result in (html, md):
            self.assertNotIn("<script>", result)
            self.assertEqual(result.count("Executive summary"), 3)
            for section in parts:
                start = result.index(section.heading)
                label = result.index("Executive summary", start)
                detail = result.index(section.detail_heading)
                self.assertLess(label, detail)
                for b in section.bullets:
                    self.assertGreater(result.index(b.url), detail)
        self.assertIn(r"Guide \[A\](evil) &lt;script&gt;", md)
        self.assertEqual(md.count("\n\n> "), 5)
        self.assertIn(
            "> **Selected merges in example/platform**   ·   1 as author   ·   1 as contributor  \n"
            "> **Jira tickets**   ·   3 with verified involvement  \n"
            "> **Confluence pages**   ·   1 created\n\n# Deployment work",
            md,
        )
        self.assertIn(
            "- 2024-05-31 · example/platform · [#5](<https://github.com/example/platform/pull/5>)"
            "   ·   **Contributor**  \n  Co-developed automatic failover",
            md,
        )
        self.assertIn("</a>   ·   <strong>Author</strong><br>Added validation", html)
        self.assertEqual(html.count('class="overview"'), 1)
        self.assertEqual(md.count("\n---\n"), 2)
        self.assertEqual(html.count('<div class="summary">'), 4)
        self.assertEqual(html.count("<h1>"), 3)
        self.assertEqual(html.count("<h2>"), 5)
        self.assertIn("size:Letter portrait", html)
        self.assertNotIn('<header class="cover">', html)
        cover = dict(
            self.brief, cover_page=True, page_size="A4", orientation="landscape"
        )
        self.assertIn('<header class="cover">', render_html(cover, subtitle, parts))
        self.assertEqual(render_markdown(cover, subtitle, parts).count("\n---\n"), 3)
        self.assertIn(
            "\n---\n\n> **Selected merges", render_markdown(cover, subtitle, parts)
        )
        for render in render_html, render_markdown:
            with self.assertRaises(ValueError):
                render(self.brief, subtitle, [])

    @unittest.skipUnless(
        capabilities(["html", "pdf"])["state"] == "READY", "browser QA unavailable"
    )
    def test_offline_sections_and_print(self):
        from browser_support import local_page, require_clean
        from export_pdf import export
        import pypdfium2 as pdfium

        subtitle, sections = prepare_report(self.brief, SUBJECT, self.data)
        path = self.root / "moved.html"
        path.write_text(render_html(self.brief, subtitle, sections), encoding="utf-8")
        with local_page(
            path, javascript=False, viewport={"width": 320, "height": 900}
        ) as (page, problems, _):
            self.assertEqual(page.locator("header + .overview p").count(), 3)
            self.assertEqual(
                page.locator("li strong").all_text_contents(), ["Contributor", "Author"]
            )
            self.assertEqual(page.locator("li strong + br").count(), 2)
            self.assertEqual(
                page.locator("h1").all_text_contents(), [s.heading for s in sections]
            )
            self.assertEqual(
                page.locator(".summary p").all_text_contents(),
                [b.text for s in sections for b in s.summaries],
            )
            self.assertEqual(
                page.locator("li a").evaluate_all("links => links.map(a => a.href)"),
                [b.url for s in sections for b in s.bullets],
            )
            self.assertFalse(
                page.evaluate("document.documentElement.scrollWidth > innerWidth + 1")
            )
            require_clean(problems)
        pdf = self.root / "print.pdf"
        export(path, pdf)
        with pdfium.PdfDocument(pdf) as pages:
            text = "".join(page.get_textpage().get_text_range() for page in pages)
        self.assertEqual(text.count("Executive summary"), 3)
        self.assertEqual(text.count("Selected merges in example/platform"), 1)
        self.assertIn("3 with verified involvement", text)
        self.assertIn("services/cli", text)
        self.assertIn("Gateway deployment guide", text)

    @unittest.skipUnless(importlib.util.find_spec("docx"), "python-docx unavailable")
    def test_cover_preserves_evidence(self):
        _, doc = self.sampled_document(True)
        self.assertEqual(len(doc.sections), 2)
        self.assertTrue(doc.paragraphs[3].text.startswith("Selected merges in "))

    def sampled_document(self, cover_page=False):
        path = self.root / "sample.docx"
        starter = Path(__file__).resolve().parents[1] / "assets/office_starters.py"
        spec = importlib.util.spec_from_file_location("office_starters", starter)
        office = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(office)
        subtitle, sections = prepare_report(self.brief, SUBJECT, self.data)
        doc = office.document(
            path,
            self.brief["title"],
            sections,
            subtitle=subtitle,
            cover_page=cover_page,
            **{k: self.brief[k] for k in ("style", "page_size", "orientation")},
        )
        check_docx(path, self.brief["title"], subtitle, sections, cover_page=cover_page)
        return path, doc

    @unittest.skipUnless(importlib.util.find_spec("docx"), "python-docx unavailable")
    def test_native_document_and_tampering(self):
        path, doc = self.sampled_document()
        self.assertEqual(sum(len(p.hyperlinks) for p in doc.paragraphs), 6)
        doc.paragraphs[-1].text = "Unlinked text"
        doc.save(path)
        with self.assertRaisesRegex(ValueError, "differ"):
            check_docx(
                path,
                self.brief["title"],
                *prepare_report(self.brief, SUBJECT, self.data),
            )

    @unittest.skipUnless(importlib.util.find_spec("docx"), "python-docx unavailable")
    def test_native_hierarchy_and_callout_tampering(self):
        from docx import Document
        from docx.oxml.ns import qn
        from docx.shared import Pt

        path, doc = self.sampled_document()
        paragraphs = doc.paragraphs
        self.assertEqual(
            [p.style.name for p in paragraphs[:10]],
            [
                "Title",
                "Normal",
                "Normal",
                "Heading 1",
                "Normal",
                "Heading 2",
                "Normal",
                "Heading 2",
                "Normal",
                "Heading 2",
            ],
        )
        self.assertEqual(
            [p.text for p in paragraphs if p.style.name == "Heading 2"],
            [
                "services/gateway",
                "services/cli",
                "Important pull requests",
                "Ticket details",
                "Published pages",
            ],
        )
        self.assertEqual(sum(p.text == "Executive summary" for p in paragraphs), 3)
        self.assertEqual(len(doc.element.xpath("//w:shd")), 5)
        self.assertEqual(len(doc.element.xpath("//w:pBdr")), 7)
        self.assertEqual(
            paragraphs[2].text,
            "Selected merges in example/platform   ·   1 as author   ·   1 as contributor\n"
            "Jira tickets   ·   3 with verified involvement\nConfluence pages   ·   1 created",
        )
        self.assertEqual(
            paragraphs[10].text,
            "2024-05-31 · example/platform · #5   ·   Contributor\n"
            "Co-developed automatic failover for gateway connections.",
        )
        self.assertEqual(
            [r.text for r in paragraphs[10].runs if r.bold], ["Contributor"]
        )
        self.assertFalse(doc.tables or doc.inline_shapes)
        self.assertEqual(len(doc.sections), 1)
        self.assertEqual(doc.styles["Heading 1"].font.size, Pt(16))
        self.assertEqual(doc.styles["Heading 2"].font.size, Pt(13))
        self.assertEqual(doc.styles["Normal"].font.size, Pt(11))
        for edit in (
            "divider",
            "shading",
            "summary",
            "style",
            "run",
            "list",
            "link",
            "counts",
            "role",
            "weight",
            "split",
        ):
            changed = Document(path)
            if edit == "divider":
                h = next(p for p in changed.paragraphs if p.text == "Jira Tickets")
                h._p.pPr.remove(h._p.pPr.find(qn("w:pBdr")))
            elif edit == "shading":
                props = changed.paragraphs[6]._p.pPr
                props.remove(props.find(qn("w:shd")))
            elif edit == "summary":
                changed.paragraphs[6].text = "Unverified outcome."
            elif edit == "run":
                changed.paragraphs[6].runs[0].font.size = Pt(24)
            elif edit == "counts":
                run = changed.paragraphs[2].runs[1]
                run.text = run.text.replace("1 as author", "2 as author")
            elif edit == "role":
                next(r for r in changed.paragraphs[10].runs if r.bold).text = "Author"
            elif edit == "weight":
                next(r for r in changed.paragraphs[10].runs if r.bold).bold = False
            elif edit == "split":
                changed.paragraphs[10].paragraph_format.keep_together = False
            elif edit == "list":
                changed.styles["List Bullet"].font.bold = True
            elif edit == "link":
                changed.paragraphs[-1].hyperlinks[0].runs[0].bold = True
            else:
                changed.styles["Heading 1"].font.size = Pt(12)
            target = self.root / (edit + ".docx")
            changed.save(target)
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                check_docx(
                    target,
                    self.brief["title"],
                    *prepare_report(self.brief, SUBJECT, self.data),
                )

    @unittest.skipUnless(
        capabilities(["docx"])["state"] == "READY", "Office render QA unavailable"
    )
    def test_render_does_not_drop_long_list(self):
        from export_pdf import export
        import pypdfium2 as pdfium

        self.data["jira"] = stream(
            "a1",
            *(ticket(i) for i in range(1, 75)),
            executive_summary="Investigated recurring gateway failures.",
        )
        path, _ = self.sampled_document()
        pdf = self.root / "report.pdf"
        export(path, pdf)
        with pdfium.PdfDocument(pdf) as pages:
            self.assertGreater(len(pages), 1)
            text = ""
            for page in pages:
                tp = page.get_textpage()
                text += tp.get_text_range()
                tp.close()
                page.close()
        self.assertEqual(text.count("OPS-"), 74)
        self.assertIn("Gateway deployment guide", text)
