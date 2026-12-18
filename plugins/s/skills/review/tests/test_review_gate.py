#!/usr/bin/env python3
"""Tests for review_gate.py — the mechanical PR poster for /s:review verdicts.

Every network boundary is the injectable ``gh`` command seam; no test spawns a
real ``gh`` process or touches the network. ``FakeGh`` is a stateful dispatcher
that answers the exact ``gh`` invocations the poster makes and records the
writes (status payload, review payloads, comment bodies, protection PATCH) for
assertions. ``FakeGit`` is the matching stub for the base-guard's ``git`` seam;
``setUpModule`` patches ``review_gate._default_git`` to one for the whole
module, so every pre-existing ``post(...)`` call below — none of which passes
``git=`` — exercises the guard against a merge base that matches `_review`'s
default ``endpoints.merge_base``, rather than shelling out to a real ``git``
that has never heard of these fake SHAs.
"""

import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "scripts"))
sys.path.insert(0, SCRIPTS)
ROOM_SCRIPTS = os.path.normpath(
    os.path.join(HERE, "..", "..", "room", "scripts"))
sys.path.insert(0, ROOM_SCRIPTS)
sys.path.insert(0, os.path.normpath(
    os.path.join(HERE, "..", "..", "room", "tests")))

import review_gate  # noqa: E402
import room_claim  # noqa: E402
from test_room_claim import FakeClaimStore  # noqa: E402
import room_schema  # noqa: E402
import semdiff  # noqa: E402

PLUGIN_S_ROOT = os.path.normpath(os.path.join(HERE, "..", "..", ".."))
COPILOT_GATE_YML = os.path.join(
    PLUGIN_S_ROOT, "integrations", "copilot", "copilot-review-gate.yml")


def _read_gate_yml():
    with open(COPILOT_GATE_YML) as fh:
        return fh.read()


# A 40-character placeholder commit id — never a real object — that every
# pre-existing test's `FakeGit` default merge-base answer matches, since
# `_review`'s own default `endpoints.merge_base` is the same constant.
DEFAULT_MERGE_BASE = "deadbeef" * 5


class FakeGit:
    """A stateful fake of the ``git`` runner seam `post`'s base guard uses to
    compute the pull request's own merge base. Call signature mirrors
    ``_default_git``: ``git(args) -> (returncode, stdout, stderr)``. Ignores
    its arguments and always answers with the one configured merge base —
    sufficient for every test here, which only ever cares whether that
    answer matches (or mismatches) the review payload's own."""

    def __init__(self, merge_base=DEFAULT_MERGE_BASE):
        self.merge_base = merge_base
        self.calls = []

    def __call__(self, args):
        self.calls.append(list(args))
        return 0, self.merge_base + "\n", ""


_fake_git_patcher = None


def setUpModule():
    # Every pre-existing call to `review_gate.post(...)` below omits `git=`,
    # so it falls to `post`'s lazy `_default_git` lookup. Patching the module
    # attribute here — rather than relying on a frozen default argument —
    # means those calls see a deterministic stub instead of shelling out to a
    # real `git` that has never heard of these fake SHAs.
    global _fake_git_patcher
    _fake_git_patcher = mock.patch.object(review_gate, "_default_git", FakeGit())
    _fake_git_patcher.start()
    # A shell that sets SHIPD_REVIEW_BYLINE (the factory does) would add a
    # byline to every rendered body; the tests run with it unset.
    global _byline_env_patcher
    _byline_env_patcher = mock.patch.dict(os.environ)
    _byline_env_patcher.start()
    os.environ.pop(review_gate.BYLINE_ENV, None)


def tearDownModule():
    _fake_git_patcher.stop()
    _byline_env_patcher.stop()


MARKER = "<!-- shipd-semantic-review -->"
LEGACY_MARKER = "<!-- am-semantic-review -->"


class FakeGh:
    """A stateful fake of the ``gh`` CLI seam.

    Call signature mirrors the production runner: ``gh(args, input=None) ->
    (returncode, stdout, stderr)`` where ``args`` is everything after ``gh``.
    """

    def __init__(self, *, head_sha="abc123", base_sha="base456", number=7,
                 repo="o/r",
                 pr_url="https://github.com/o/r/pull/7",
                 default_branch="main", contexts=("ci",),
                 conversation_resolution=False, strict=True,
                 protection_get_error=None, also_checks=False,
                 checks_only=False,
                 files=None, existing_comments=None, review_fail_times=0,
                 viewer="gate-bot", review_threads=None, commits=None,
                 user_login="mikkel", user_fail=False,
                 variable_get_enabled=False, merge_call_fails=False,
                 pr_author="pr-author", author_fail=False,
                 reject_decisions=0, pr_body="", timeline=None,
                 linked_pulls=None, timeline_fail=False,
                 search_results=None, timeline_raw=None):
        self.pr_author = pr_author
        # `linked` verb state: the reviewed pull request's body, its issue
        # timeline events, the per-pull-request reads keyed
        # ``"<owner>/<repo>#<n>"`` (a pull dict, or a ``(rc, stdout, stderr)``
        # triple for a failed read), a failing timeline read, the open
        # pull requests ``gh pr list --repo`` answers (returned unchanged,
        # the call itself recorded in ``calls``), and ``timeline_raw``: when
        # set, the timeline read's stdout verbatim, so a test can hand back
        # the back-to-back arrays ``gh api --paginate`` prints.
        self.pr_body = pr_body
        self.timeline = list(timeline or [])
        self.timeline_raw = timeline_raw
        self.linked_pulls = dict(linked_pulls or {})
        self.timeline_fail = timeline_fail
        self.search_results = list(search_results or [])
        self.author_fail = author_fail
        # Count of APPROVE/REQUEST_CHANGES review POSTs answered with a 422.
        self._reject_decisions = reject_decisions
        self.head_sha = head_sha
        self.base_sha = base_sha
        self.number = number
        self.repo = repo
        self.pr_url = pr_url
        self.default_branch = default_branch
        self.contexts = tuple(contexts)
        self.conversation_resolution = conversation_resolution
        self.strict = strict
        # GitHub's real GET response carries both the legacy ``contexts`` list
        # and the ``checks`` list it derives from a write, alongside each
        # other — never only one. ``also_checks`` reproduces that shape so a
        # test can pin that the reader (which takes ``contexts``) still works
        # once the writer stops sending it.
        self.also_checks = also_checks
        # When set, the protection GET carries only the ``checks`` field —
        # no legacy ``contexts`` at all — reproducing GitHub's announced
        # deprecation of ``contexts`` so a test can pin that the reader
        # falls forward onto ``checks`` rather than reading back as empty.
        self.checks_only = checks_only
        # When set, a ``(rc, stdout, stderr)`` triple the protection GET answers
        # with instead of a protection object — how an unprotected branch (404)
        # or a denied read (403) looks at this seam. A successful PUT clears it:
        # the branch is protected from then on.
        self.protection_get_error = protection_get_error
        self.files = files if files is not None else []
        self.calls = []                 # list of (args, input)
        self.posted_status = None       # last statuses payload
        self.review_posts = []          # list of parsed review payloads
        self.protect_put = None         # last full-protection PUT body
        self._comments = [dict(c) for c in (existing_comments or [])]
        self._next_comment_id = 1000
        self._clock_writes = 0
        self._review_fail_remaining = review_fail_times
        # Thread model (GraphQL) state. ``viewer`` is the authenticated login —
        # i.e. the account the gate posts as, so gate-authored == root comment
        # authored by ``viewer``. ``review_threads`` is a list of thread dicts
        # (see ``_thread``); ``commits`` is a list of ISO-8601 committedDates.
        self.viewer = viewer
        self.user_login = user_login    # what ``gh api user`` answers
        self.user_fail = user_fail
        self.threads = [dict(t, comments=[dict(c) for c in t["comments"]])
                        for t in (review_threads or [])]
        self.commits = list(commits or [])
        self.resolved_thread_ids = []   # thread node ids passed to the mutation
        self.reply_posts = []           # parsed in_reply_to reply payloads
        # Fast-pass variable control
        self.variable_get_enabled = variable_get_enabled
        self.merge_call_fails = merge_call_fails

    def _stamp(self):
        """An incrementing fixed clock: 2026-10-17T12:00:00Z, then one more
        minute per issue-comment write."""
        n = self._clock_writes
        self._clock_writes += 1
        return "2026-10-17T%02d:%02d:00Z" % (12 + n // 60, n % 60)

    # -- dispatch -----------------------------------------------------------

    def __call__(self, args, input=None):
        args = list(args)
        self.calls.append((args, input))
        if args[:2] == ["pr", "view"] and "author" in args:
            if self.author_fail:
                return 1, "", "gh: could not read author"
            return 0, json.dumps({"author": {"login": self.pr_author}}), ""
        if args[:2] == ["pr", "view"] and "body" in args:
            return 0, json.dumps({"body": self.pr_body}), ""
        if args[:2] == ["pr", "view"]:
            return 0, json.dumps({"number": self.number,
                                  "baseRefOid": self.base_sha,
                                  "headRefOid": self.head_sha,
                                  "url": self.pr_url}), ""
        if args[0] == "repo" and "nameWithOwner" in args:
            return 0, json.dumps({"nameWithOwner": self.repo}), ""
        if args[0] == "repo" and "defaultBranchRef" in args:
            return 0, json.dumps(
                {"defaultBranchRef": {"name": self.default_branch}}), ""
        if args[:3] == ["variable", "get", "SHIPD_FAST_PASS"]:
            return (0, "true", "") if self.variable_get_enabled else (1, "", "variable not set")
        if args[:3] == ["pr", "merge", str(self.number)] and "--auto" in args:
            return (1, "", "merge failed") if self.merge_call_fails else (0, "", "")
        if args[:2] == ["pr", "list"] and "--repo" in args:
            return 0, json.dumps(self.search_results), ""
        if args[0] == "api":
            return self._api(args, input)
        return 1, "", "unexpected gh call: %r" % (args,)

    def _method(self, args):
        return args[args.index("-X") + 1] if "-X" in args else "GET"

    def _graphql_fields(self, args):
        """Collect ``-f``/``-F`` ``key=value`` pairs from a ``gh api graphql``
        invocation into a dict."""
        fields = {}
        i = 0
        while i < len(args):
            if args[i] in ("-f", "-F") and i + 1 < len(args):
                key, _, val = args[i + 1].partition("=")
                fields[key] = val
                i += 2
            else:
                i += 1
        return fields

    def _graphql(self, args, input):
        fields = self._graphql_fields(args)
        query = fields.get("query", "")
        if "resolveReviewThread" in query:
            tid = fields.get("threadId")
            hit = next((t for t in self.threads if t["id"] == tid), None)
            if hit is None:
                return 1, "", "no such thread %r" % tid
            hit["isResolved"] = True
            self.resolved_thread_ids.append(tid)
            return 0, json.dumps({"data": {"resolveReviewThread": {
                "thread": {"isResolved": True}}}}), ""
        # Otherwise the reviewThreads listing query.
        nodes = []
        for t in self.threads:
            nodes.append({
                "id": t["id"],
                "isResolved": t["isResolved"],
                "path": t.get("path", ""),
                "comments": {"nodes": [
                    {"databaseId": c["databaseId"],
                     "author": {"login": c["author"]},
                     "createdAt": c["createdAt"],
                     "body": c.get("body", "")}
                    for c in t["comments"]]}})
        data = {"data": {
            "viewer": {"login": self.viewer},
            "repository": {"pullRequest": {
                "commits": {"nodes": [
                    {"commit": {"committedDate": d}} for d in self.commits]},
                "reviewThreads": {"nodes": nodes}}}}}
        return 0, json.dumps(data), ""

    def _api(self, args, input):
        endpoint = args[1]
        if endpoint == "user":
            if self.user_fail:
                return 1, "", "HTTP 401: Bad credentials"
            return 0, json.dumps({"login": self.user_login}), ""
        if endpoint == "graphql":
            return self._graphql(args[2:], input)
        path = endpoint.split("?", 1)[0]
        query = dict(kv.split("=", 1) for kv in
                     endpoint.split("?", 1)[1].split("&")) if "?" in endpoint else {}

        def page_of(items):
            # GitHub's list paging: per_page defaults to 30, page to 1.
            size = int(query.get("per_page", 30))
            start = (int(query.get("page", 1)) - 1) * size
            return items[start:start + size]
        method = self._method(args)

        if path.endswith("/timeline"):
            if self.timeline_fail:
                return 1, "", "HTTP 404: Not Found"
            if self.timeline_raw is not None:
                return 0, self.timeline_raw, ""
            return 0, json.dumps(self.timeline), ""
        pull = re.match(r"^repos/([^/]+/[^/]+)/pulls/(\d+)$", path)
        if pull and method == "GET":
            key = "%s#%s" % (pull.group(1), pull.group(2))
            answer = self.linked_pulls.get(key)
            if answer is None:
                return 1, "", "HTTP 404: Not Found"
            if isinstance(answer, tuple):
                return answer
            return 0, json.dumps(answer), ""

        # A threaded reply — POST repos/.../pulls/<n>/comments with in_reply_to.
        # Distinct from the issue-comment summary path (repos/.../issues/...).
        if "/pulls/" in path and path.endswith("/comments") and method == "POST":
            payload = json.loads(input)
            root_id = payload.get("in_reply_to")
            target = next((t for t in self.threads
                           if t["comments"]
                           and t["comments"][0]["databaseId"] == root_id), None)
            if target is None:
                return 422, "", "HTTP 422: no such review comment %r" % root_id
            cid = self._next_comment_id
            self._next_comment_id += 1
            target["comments"].append(
                {"databaseId": cid, "author": self.viewer,
                 "createdAt": "2099-01-01T00:00:00Z",
                 "body": payload["body"]})
            reply = {"id": cid, "in_reply_to_id": root_id,
                     "html_url": "%s#discussion_r%d" % (self.pr_url, cid),
                     "body": payload["body"]}
            self.reply_posts.append(reply)
            return 0, json.dumps(reply), ""

        if path.endswith("/protection"):
            if method == "GET":
                if self.protection_get_error is not None:
                    return self.protection_get_error
                # A nested GET-shaped protection object, including a field the
                # verb must preserve untouched across the write.
                if self.checks_only:
                    rsc = {"strict": self.strict,
                           "checks": [{"context": c, "app_id": None}
                                      for c in self.contexts]}
                else:
                    rsc = {"strict": self.strict, "contexts": list(self.contexts)}
                    if self.also_checks:
                        rsc["checks"] = [{"context": c, "app_id": None}
                                         for c in self.contexts]
                return 0, json.dumps({
                    "required_status_checks": rsc,
                    "required_conversation_resolution": {
                        "enabled": self.conversation_resolution},
                    "enforce_admins": {"enabled": True},
                    "required_linear_history": {"enabled": True}}), ""
            if method == "PUT":
                payload = json.loads(input)
                self.protect_put = payload
                rsc = payload.get("required_status_checks") or {}
                self.contexts = tuple(c["context"] for c in rsc.get("checks") or [])
                self.strict = bool(rsc.get("strict", self.strict))
                self.conversation_resolution = bool(
                    payload.get("required_conversation_resolution"))
                self.protection_get_error = None
                return 0, json.dumps(payload), ""

        if path.endswith("/reviews"):
            payload = json.loads(input)
            self.review_posts.append(payload)
            if self._review_fail_remaining > 0:
                self._review_fail_remaining -= 1
                return 1, "", "HTTP 422: Unprocessable Entity"
            if (self._reject_decisions > 0
                    and payload.get("event") in ("APPROVE", "REQUEST_CHANGES")):
                self._reject_decisions -= 1
                return 1, "", "HTTP 422: Unprocessable Entity"
            return 0, json.dumps({"id": 55, "state": "COMMENTED"}), ""

        if "/statuses/" in path:
            payload = json.loads(input)
            self.posted_status = payload
            return 0, json.dumps({"id": 1, "state": payload["state"]}), ""

        if path.endswith("/files"):
            return 0, json.dumps(page_of(self.files)), ""

        if "/issues/comments/" in path:  # PATCH an existing comment in place
            cid = int(path.rsplit("/", 1)[1])
            payload = json.loads(input)
            for c in self._comments:
                if c["id"] == cid:
                    c["body"] = payload["body"]
                    c["updated_at"] = self._stamp()
                    return 0, json.dumps(c), ""
            return 1, "", "no such comment %d" % cid

        if path.endswith("/comments"):
            if method == "GET":
                return 0, json.dumps(page_of(self._comments)), ""
            payload = json.loads(input)  # POST create
            cid = self._next_comment_id
            self._next_comment_id += 1
            comment = {"id": cid, "body": payload["body"],
                       "html_url": "%s#issuecomment-%d" % (self.pr_url, cid),
                       "updated_at": self._stamp()}
            self._comments.append(comment)
            return 0, json.dumps(comment), ""

        return 1, "", "unhandled api endpoint: %s" % endpoint

    # -- assertion helpers --------------------------------------------------

    def marker_comments(self):
        # Either marker identifies a gate summary comment: a PR predating the
        # rename still carries the legacy one until the next upsert rewrites it.
        return [c for c in self._comments
                if MARKER in c["body"] or LEGACY_MARKER in c["body"]]

    def summary_body(self):
        marked = self.marker_comments()
        return marked[-1]["body"] if marked else None

    def comment_patch_calls(self):
        return [(a, i) for a, i in self.calls
                if a[0] == "api" and "/issues/comments/" in a[1]
                and "-X" in a and a[a.index("-X") + 1] == "PATCH"]

    def comment_create_calls(self):
        """The POST creates of a new issue comment (the non-upsert path)."""
        return [(a, i) for a, i in self.calls
                if a[0] == "api" and a[1].split("?", 1)[0].endswith("/comments")
                and "/issues/" in a[1]
                and "-X" in a and a[a.index("-X") + 1] == "POST"]


PATCH_A = (
    "@@ -1,2 +1,6 @@\n"
    " a\n"
    "+b\n"
    "+c\n"
    "+d\n"
    "+e\n"
)


def _review(verdict="pass", effort=2, findings=None, **extra):
    obj = {"verdict": verdict, "effort": effort,
           "findings": findings or [], "could_not_verify": [],
           # Matches the module-patched `FakeGit`'s default answer, so every
           # pre-existing caller below clears `post`'s base guard unchanged.
           "endpoints": {"merge_base": DEFAULT_MERGE_BASE}}
    obj.update(extra)
    return obj


class CommentableLinesTest(unittest.TestCase):
    def test_right_side_lines_from_patch(self):
        patch = (
            "@@ -1,3 +1,4 @@\n"
            " line1\n"
            "-old2\n"
            "+new2\n"
            "+new3\n"
            " line4\n"
        )
        # Context + added lines carry RIGHT-side line numbers; removed do not.
        self.assertEqual(review_gate.commentable_lines(patch), {1, 2, 3, 4})

    def test_multiple_hunks_track_new_line_numbers(self):
        patch = (
            "@@ -1,1 +1,1 @@\n"
            "+top\n"
            "@@ -10,1 +20,2 @@\n"
            " ctx\n"
            "+added\n"
        )
        self.assertEqual(review_gate.commentable_lines(patch), {1, 20, 21})


class SummaryFooterTest(unittest.TestCase):
    """A clean review says "No problems found." in place of the table, and
    every summary closes with one stat line counted from the PR's own file
    list — GitHub's per-file additions and deletions — never from the
    reviewer's account of itself."""

    FILES = [{"filename": "a.py", "patch": PATCH_A,
              "additions": 12, "deletions": 3},
             {"filename": "b.py", "patch": "", "additions": 100,
              "deletions": 0}]

    def _last_line(self, body):
        return [ln for ln in body.split("\n") if ln.strip()][-1]

    def test_clean_review_says_no_problems_found(self):
        body = review_gate.render_summary(_review(verdict="pass"), [])
        self.assertIn(review_gate.NO_PROBLEMS, body)
        self.assertIn("No problems found.", body)
        self.assertNotIn("No findings", body)
        self.assertNotIn("| # |", body)

    def test_footer_closes_the_body_with_files_and_lines(self):
        body = review_gate.render_summary(_review(verdict="pass"), [],
                                          files=self.FILES)
        self.assertEqual(self._last_line(body),
                         "Reviewed 2 files, +112 -3 lines.")

    def test_footer_follows_the_additional_findings_section(self):
        finding = {"id": "f1", "severity": "medium", "locations": ["z.py:1"],
                   "what": "boom", "why": "w", "fix": "x"}
        body = review_gate.render_summary(
            _review(verdict="changes-requested", findings=[finding]),
            [finding], files=self.FILES)
        self.assertLess(body.index("Additional findings"),
                        body.index("Reviewed 2 files"))
        self.assertEqual(self._last_line(body),
                         "Reviewed 2 files, +112 -3 lines.")

    def test_single_file_is_singular(self):
        self.assertEqual(review_gate.review_footer(self.FILES[:1]),
                         "Reviewed 1 file, +12 -3 lines.")

    def test_files_without_counts_drop_the_line_counts(self):
        files = [{"filename": "a.py", "patch": PATCH_A}]
        self.assertEqual(review_gate.review_footer(files),
                         "Reviewed 1 file.")

    def test_bool_counts_are_not_line_counts(self):
        files = [{"filename": "a.py", "additions": True, "deletions": 3}]
        self.assertEqual(review_gate.review_footer(files),
                         "Reviewed 1 file, +0 -3 lines.")

    def test_no_files_means_no_footer(self):
        self.assertIsNone(review_gate.review_footer(None))
        self.assertIsNone(review_gate.review_footer([]))
        self.assertIsNone(review_gate.review_footer(["junk"]))
        body = review_gate.render_summary(_review(verdict="pass"), [])
        self.assertNotIn("Reviewed", body)

    def test_post_carries_the_footer_from_the_pr_file_list(self):
        gh = FakeGh(files=self.FILES)
        review_gate.post("7", _review(verdict="pass"), gh)
        body = gh.summary_body()
        self.assertIn("No problems found.", body)
        self.assertEqual(self._last_line(body),
                         "Reviewed 2 files, +112 -3 lines.")

    def test_folded_repost_keeps_the_footer(self):
        gh = FakeGh(files=self.FILES, review_fail_times=1)
        findings = [{"id": "f1", "severity": "high", "locations": ["a.py:5"],
                     "what": "boom", "why": "w", "fix": "x"}]
        review_gate.post(
            "7", _review(verdict="changes-requested", findings=findings), gh)
        self.assertEqual(self._last_line(gh.summary_body()),
                         "Reviewed 2 files, +112 -3 lines.")


class SummaryBrandTest(unittest.TestCase):
    """The summary body opens its visible content with the ☕ brand line, while
    the hidden marker line stays byte-identical so upsert matching is unmoved."""

    BRAND = "**☕ shipd** semantic review"

    def _lines(self, review, unanchored=(), **kw):
        return review_gate.render_summary(review, list(unanchored), **kw).split("\n")

    def test_brand_line_precedes_verdict_header(self):
        for verdict in ("pass", "changes-requested"):
            lines = self._lines(_review(verdict=verdict))
            self.assertEqual(lines[0], MARKER)
            rest = [ln for ln in lines[1:] if ln.strip()]
            self.assertEqual(rest[0], self.BRAND)
            self.assertTrue(rest[1].startswith("## Findings:"))

    def test_brand_line_survives_disposition_and_model(self):
        findings = [{"id": "f1", "severity": "high", "locations": ["z.py:1"],
                     "what": "boom", "why": "w", "fix": "x"}]
        lines = self._lines(_review(verdict="changes-requested",
                                    findings=findings),
                            unanchored=findings,
                            disposition="high-only", model="opus")
        self.assertEqual(lines[0], MARKER)
        rest = [ln for ln in lines[1:] if ln.strip()]
        self.assertEqual(rest[0], self.BRAND)
        self.assertTrue(rest[1].startswith("## Findings:"))

    def test_posted_and_reposted_bodies_both_carry_the_brand(self):
        gh = FakeGh()
        review_gate.post("7", _review(verdict="pass"), gh)
        self.assertIn(self.BRAND, gh.summary_body())
        review_gate.post("7", _review(verdict="pass"), gh)
        self.assertTrue(gh.comment_patch_calls())
        self.assertIn(self.BRAND, gh.summary_body())
        # The machine surfaces stay unbranded.
        self.assertEqual(gh.posted_status["context"], "semantic-review")
        self.assertNotIn("☕", gh.posted_status["context"])
        self.assertNotIn("☕", MARKER)


class BylineTest(unittest.TestCase):
    """SHIPD_REVIEW_BYLINE names who a bot-posted review runs for: one line
    under the summary's brand line and one under the review body's speaker
    heading. Unset, blank or multi-line renders nothing."""

    BYLINE = "Requested by @mikkel-sc \u00b7 GitHub Fan \u2192 Grok Build automation"

    def _post(self, value, **kw):
        env = {} if value is None else {review_gate.BYLINE_ENV: value}
        gh = FakeGh(head_sha="dbc5a97a171186")
        lines = []
        with mock.patch.dict(os.environ, env):
            if value is None:
                os.environ.pop(review_gate.BYLINE_ENV, None)
            review_gate.post("7", _review(verdict="pass"), gh,
                             out=lines.append, **kw)
        return gh, lines

    def test_summary_and_review_body_carry_the_byline(self):
        gh, _ = self._post(self.BYLINE)
        summary = gh.summary_body().split("\n")
        self.assertEqual(summary[0], MARKER)
        rest = [ln for ln in summary[1:] if ln.strip()]
        self.assertEqual(rest[:2], [review_gate.BRAND_LINE, self.BYLINE])
        self.assertTrue(rest[2].startswith("## Findings:"))
        body = gh.review_posts[0]["body"].split("\n")
        self.assertTrue(body[0].startswith("### "))
        self.assertEqual(body[1:4], ["", self.BYLINE, ""])
        self.assertEqual(body[4],
                         "**\u2705 Ship it** \u2014 no findings \u00b7 commit `dbc5a97`")
        self.assertEqual(body[5], "Semantic review posted. Full report in the "
                                  "summary comment.")

    def test_reposting_edits_the_same_summary_with_the_marker_first(self):
        gh, _ = self._post(self.BYLINE)
        with mock.patch.dict(os.environ,
                             {review_gate.BYLINE_ENV: self.BYLINE}):
            review_gate.post("7", _review(verdict="pass"), gh)
        self.assertTrue(gh.comment_patch_calls())
        self.assertEqual(len(gh.comment_create_calls()), 1)
        self.assertEqual(gh.summary_body().split("\n")[0], MARKER)
        self.assertEqual(gh.summary_body().count(self.BYLINE), 1)

    def test_room_review_body_carries_the_byline_once(self):
        gh, _ = self._post(self.BYLINE, room_agent="reviewer-b")
        body = gh.review_posts[0]["body"]
        self.assertEqual(body.count(self.BYLINE), 1)
        self.assertEqual(body.split("\n")[2], self.BYLINE)
        self.assertIn("## Findings:", body)

    def test_unset_blank_and_multiline_post_unchanged_bodies(self):
        plain, plain_lines = self._post(None)
        for value in ("", "   ", "first\nsecond", "first\r\nsecond",
                      "first\u2028second", "first\x85second"):
            gh, lines = self._post(value)
            self.assertEqual(gh.summary_body(), plain.summary_body(), value)
            self.assertEqual(gh.review_posts[0]["body"],
                             plain.review_posts[0]["body"], value)
            warned = [l for l in lines
                      if l == review_gate.BYLINE_MULTILINE_WARNING]
            self.assertEqual(len(warned),
                             1 if len(value.splitlines()) > 1 else 0, value)
        self.assertNotIn(review_gate.BYLINE_MULTILINE_WARNING, plain_lines)


class PostTest(unittest.TestCase):
    def test_pass_verdict_creates_comment_and_success_status(self):
        gh = FakeGh()
        result = review_gate.post("7", _review(verdict="pass"), gh)
        self.assertEqual(len(gh.marker_comments()), 1)
        self.assertEqual(gh.posted_status["state"], "success")
        self.assertEqual(gh.posted_status["context"], "semantic-review")
        # The status points at the summary comment.
        self.assertEqual(gh.posted_status["target_url"],
                         gh.marker_comments()[0]["html_url"])
        self.assertEqual(result["state"], "success")

    def test_repost_updates_single_marker_comment(self):
        gh = FakeGh()
        review_gate.post("7", _review(verdict="pass"), gh)
        review_gate.post("7", _review(verdict="pass"), gh)
        # Exactly one marker comment survives, and the second run edited it.
        self.assertEqual(len(gh.marker_comments()), 1)
        self.assertTrue(gh.comment_patch_calls())

    def test_red_verdict_anchors_inline_and_folds_out_of_diff(self):
        gh = FakeGh(files=[{"filename": "a.py", "patch": PATCH_A}])
        findings = [
            {"id": "f1", "severity": "high", "locations": ["a.py:5"],
             "what": "boom in a", "why": "w", "fix": "x"},
            {"id": "f2", "severity": "medium", "locations": ["b.py:99"],
             "what": "boom in b", "why": "w", "fix": "x"},
        ]
        review_gate.post(
            "7", _review(verdict="changes-requested", findings=findings), gh)
        self.assertEqual(gh.posted_status["state"], "failure")
        # Exactly one review posted, carrying the in-diff finding inline.
        self.assertEqual(len(gh.review_posts), 1)
        comments = gh.review_posts[0]["comments"]
        self.assertEqual([(c["path"], c["line"]) for c in comments],
                         [("a.py", 5)])
        self.assertEqual(comments[0]["side"], "RIGHT")
        self.assertEqual(gh.review_posts[0]["event"], "REQUEST_CHANGES")
        self.assertEqual(gh.review_posts[0]["commit_id"], gh.head_sha)
        # The out-of-diff finding folded into the summary, not lost.
        body = gh.summary_body()
        self.assertIn("boom in b", body)
        self.assertIn("Additional findings", body)

    def test_review_422_retries_without_inline(self):
        gh = FakeGh(files=[{"filename": "a.py", "patch": PATCH_A}],
                    review_fail_times=1)
        findings = [{"id": "f1", "severity": "high", "locations": ["a.py:5"],
                     "what": "boom", "why": "w", "fix": "x"}]
        review_gate.post(
            "7", _review(verdict="changes-requested", findings=findings), gh)
        # Two review POSTs: the first with inline comments, the retry without.
        self.assertEqual(len(gh.review_posts), 2)
        self.assertTrue(gh.review_posts[0]["comments"])
        self.assertEqual(gh.review_posts[1].get("comments", []), [])
        # After the failure the anchored finding is folded into the summary.
        self.assertIn("boom", gh.summary_body())

    def test_submission_body_carries_the_speaker_heading(self):
        gh = FakeGh(files=[{"filename": "a.py", "patch": PATCH_A}])
        findings = [
            {"id": "f1", "severity": "high", "locations": ["a.py:5"],
             "what": "boom", "why": "w", "fix": "x"},
            {"id": "f2", "severity": "medium", "locations": ["a.py:3"],
             "what": "bang", "why": "w", "fix": "x"}]
        review_gate.post(
            "7", _review(verdict="changes-requested", findings=findings), gh)
        lines = gh.review_posts[0]["body"].split("\n")
        self.assertEqual(
            lines[0],
            "### \u2615 shipd \u00b7 semantic-review \u00b7 reviewer "
            "(for @mikkel)")
        self.assertEqual(
            lines[1], "**❌ Fix required** — 1 high, 1 medium "
            "· commit `abc123`")
        self.assertEqual(
            lines[2], "Semantic review: 2 inline comments. Full report in "
            "the summary comment.")
        self.assertNotIn("see the summary comment for the full report",
                         gh.review_posts[0]["body"])

    def test_failed_login_read_drops_the_for_segment_and_still_posts(self):
        gh = FakeGh(files=[{"filename": "a.py", "patch": PATCH_A}],
                    user_fail=True, viewer=None)
        findings = [{"id": "f1", "severity": "high", "locations": ["a.py:5"],
                     "what": "boom", "why": "w", "fix": "x"}]
        review_gate.post(
            "7", _review(verdict="changes-requested", findings=findings), gh)
        post = gh.review_posts[0]
        self.assertEqual(
            post["body"].split("\n")[0],
            "### \u2615 shipd \u00b7 semantic-review \u00b7 reviewer")
        self.assertNotIn("(for @", post["body"])
        self.assertEqual(post["event"], "COMMENT")

    def test_no_findings_posts_a_body_only_approval(self):
        gh = FakeGh(files=[{"filename": "a.py", "patch": PATCH_A}])
        review_gate.post("7", _review(verdict="pass"), gh)
        self.assertEqual(len(gh.review_posts), 1)
        self.assertEqual(gh.review_posts[0]["event"], "APPROVE")
        self.assertEqual(gh.review_posts[0]["comments"], [])


class ReviewBodyVerdictTest(unittest.TestCase):
    """gate-review-submission-body: the body's second line states the
    verdict, the counts and the reviewed commit; the pointer follows it."""

    POINTER = "Semantic review posted. Full report in the summary comment."

    def test_a_failing_review_states_its_verdict(self):
        gh = FakeGh(head_sha="064b2ee1c0ffee",
                    files=[{"filename": "a.py", "patch": PATCH_A}])
        findings = [
            _finding(locations=["b.py:99"]),
            dict(_finding(locations=["b.py:98"], severity="low",
                          what="minor"), id="f2")]
        review_gate.post(
            "7", _review(verdict="changes-requested", findings=findings), gh)
        lines = gh.review_posts[0]["body"].split("\n")
        self.assertEqual(
            lines[1],
            "**❌ Fix required** — 1 high, 1 low · commit "
            "`064b2ee`")
        self.assertEqual(lines[2], self.POINTER)
        self.assertEqual(len(lines), 3)

    def test_a_passing_review_states_its_verdict(self):
        gh = FakeGh(head_sha="dbc5a97a171186")
        review_gate.post("7", _review(verdict="pass"), gh)
        lines = gh.review_posts[0]["body"].split("\n")
        self.assertEqual(
            lines[1],
            "**✅ Ship it** — no findings · commit `dbc5a97`")
        self.assertEqual(lines[2], self.POINTER)

    def test_a_room_reviewer_keeps_the_full_summary(self):
        gh = FakeGh(head_sha="dbc5a97a171186")
        review_gate.post("7", _review(verdict="pass"), gh,
                         room_agent="reviewer-b")
        body = gh.review_posts[0]["body"]
        self.assertIn("## Findings:", body)
        self.assertNotIn("· commit `dbc5a97`", body)
        self.assertNotIn(self.POINTER, body)

    def test_the_authors_clean_pass_still_posts_a_review(self):
        gh = FakeGh(pr_author="mikkel")
        result = review_gate.post("7", _review(verdict="pass"), gh,
                                  out=lambda _line: None)
        self.assertEqual(len(gh.review_posts), 1)
        self.assertEqual(gh.review_posts[0]["event"], "COMMENT")
        self.assertEqual(gh.review_posts[0]["comments"], [])
        self.assertTrue(gh.review_posts[0]["body"])
        self.assertEqual(result["review_event"], "COMMENT")


class PostBaseGuardTest(unittest.TestCase):
    """`post`'s base guard: aborts before any GitHub write when the review
    payload's ``endpoints.merge_base`` does not match the pull request's own
    merge base — computed through the injectable ``git`` seam — or is
    missing outright, and stays invisible when it matches."""

    def test_mismatched_merge_base_aborts_before_any_write(self):
        gh = FakeGh()
        git = FakeGit(merge_base="f" * 40)
        with self.assertRaises(review_gate.ReviewGateError) as caught:
            review_gate.post(
                "7", _review(verdict="pass",
                             endpoints={"merge_base": "a" * 40}),
                gh, git=git)
        self.assertIn("a" * 40, str(caught.exception))
        self.assertIn("f" * 40, str(caught.exception))
        self.assertEqual(gh.marker_comments(), [])
        self.assertIsNone(gh.posted_status)
        self.assertEqual(gh.review_posts, [])

    def test_absent_merge_base_aborts_before_any_write(self):
        gh = FakeGh()
        git = FakeGit(merge_base="f" * 40)
        with self.assertRaises(review_gate.ReviewGateError) as caught:
            review_gate.post("7", _review(verdict="pass", endpoints={}),
                             gh, git=git)
        self.assertIn("merge_base", str(caught.exception))
        self.assertEqual(gh.marker_comments(), [])
        self.assertIsNone(gh.posted_status)
        self.assertEqual(gh.review_posts, [])

    def test_matching_merge_base_posts_exactly_as_before(self):
        gh = FakeGh(files=[{"filename": "a.py", "patch": PATCH_A}])
        git = FakeGit(merge_base=DEFAULT_MERGE_BASE)
        findings = [{"id": "f1", "severity": "high", "locations": ["a.py:5"],
                     "what": "boom", "why": "w", "fix": "x"}]
        result = review_gate.post(
            "7", _review(verdict="changes-requested", findings=findings),
            gh, git=git)
        self.assertEqual(gh.posted_status["state"], "failure")
        self.assertEqual(len(gh.review_posts), 1)
        self.assertEqual(len(gh.marker_comments()), 1)
        self.assertEqual(result["state"], "failure")


SUGGESTION_FENCE = "```suggestion"


def _finding(locations=None, *, severity="high", what="boom",
             suggestion=None):
    if locations is None:
        locations = ["a.py:5"]
    elif isinstance(locations, str):
        # Support the old API for backwards compatibility during migration
        locations = [locations]
    f = {"id": "f1", "severity": severity, "locations": locations,
         "what": what, "why": "w", "fix": "x"}
    if suggestion is not None:
        f["suggestion"] = suggestion
    return f


def _post_finding(finding, files=None):
    """Post a one-finding red review and hand back the fake, so every
    suggestion assertion runs through the real eligibility gate rather than a
    hand-built call to the renderer."""
    gh = FakeGh(files=files if files is not None
                else [{"filename": "a.py", "patch": PATCH_A}])
    review_gate.post(
        "7", _review(verdict="changes-requested", findings=[finding]), gh)
    return gh


def _inline_comments(gh):
    return gh.review_posts[0]["comments"] if gh.review_posts else []


class SuggestionTest(unittest.TestCase):
    """A confident, contiguous whole-line replacement that anchors carries a
    committable ```suggestion block; every other shape degrades to prose."""

    # The eligible shape the degradation cases below vary one field of.
    OK = {"confident": True, "start_line": 5, "end_line": 5,
          "lines": ["    return None"]}

    def _degrades(self, suggestion):
        """Assert a suggestion shape still renders an ordinary inline comment:
        prose, today's single-line anchor, and no fenced block."""
        comment = _inline_comments(_post_finding(_finding(
            suggestion=suggestion)))[0]
        self.assertNotIn(SUGGESTION_FENCE, comment["body"])
        self.assertEqual((comment["path"], comment["line"]), ("a.py", 5))
        self.assertNotIn("start_line", comment)

    def test_confident_whole_line_fix_becomes_committable(self):
        comment = _inline_comments(_post_finding(_finding(
            suggestion=dict(self.OK))))[0]
        self.assertIn("```suggestion\n    return None\n```", comment["body"])
        # A single-line replacement keeps the single-`line` anchor shape.
        self.assertEqual((comment["path"], comment["line"]), ("a.py", 5))
        self.assertEqual(comment["side"], "RIGHT")

    def test_multi_line_replacement_carries_every_line(self):
        comment = _inline_comments(_post_finding(_finding(suggestion={
            "confident": True, "start_line": 3, "end_line": 5,
            "lines": ["one", "two", "three"]})))[0]
        self.assertIn("```suggestion\none\ntwo\nthree\n```", comment["body"])
        # The comment spans the replaced range: GitHub applies a suggestion to
        # the lines its comment covers.
        self.assertEqual((comment["start_line"], comment["line"]), (3, 5))
        self.assertEqual((comment["start_side"], comment["side"]),
                         ("RIGHT", "RIGHT"))

    def test_a_replacement_may_change_the_line_count(self):
        # len(lines) need not equal the range: a fix may add or remove lines.
        comment = _inline_comments(_post_finding(_finding(suggestion={
            "confident": True, "start_line": 3, "end_line": 5,
            "lines": ["collapsed"]})))[0]
        self.assertIn("```suggestion\ncollapsed\n```", comment["body"])
        self.assertEqual((comment["start_line"], comment["line"]), (3, 5))

    def test_unanchorable_confident_fix_is_folded_and_carries_no_suggestion(
            self):
        gh = _post_finding(_finding(locations=["b.py:99"], suggestion={
            "confident": True, "start_line": 99, "end_line": 99,
            "lines": ["fixed"]}))
        self.assertEqual(_inline_comments(gh), [])
        body = gh.summary_body()
        self.assertIn("Additional findings", body)
        self.assertNotIn(SUGGESTION_FENCE, body)

    def test_partial_line_replacement_renders_no_suggestion(self):
        # A column key declares an edit inside a line, which a whole-line
        # suggestion cannot express.
        self._degrades(dict(self.OK, start_column=4, end_column=12))
        self._degrades(dict(self.OK, end_column=12))

    def test_unconfident_replacement_renders_no_suggestion(self):
        self._degrades(dict(self.OK, confident=False))
        self._degrades({k: v for k, v in self.OK.items() if k != "confident"})
        self._degrades(dict(self.OK, confident="true"))

    def test_malformed_or_discontiguous_ranges_render_no_suggestion(self):
        self._degrades({k: v for k, v in self.OK.items() if k != "lines"})
        self._degrades(dict(self.OK, lines=[]))
        self._degrades(dict(self.OK, lines="one line"))
        self._degrades(dict(self.OK, start_line=5, end_line=3))
        self._degrades(dict(self.OK, start_line="5"))
        self._degrades({k: v for k, v in self.OK.items() if k != "end_line"})

    def test_a_range_leaving_the_diff_renders_no_suggestion(self):
        # PATCH_A makes a.py:1–5 commentable; 6 and 7 are outside it, and a
        # comment spanning them would be rejected by GitHub outright.
        self._degrades(dict(self.OK, start_line=5, end_line=7))

    def test_suggestion_body_still_opens_with_the_severity_marker(self):
        for sev in ("high", "medium"):
            comment = _inline_comments(_post_finding(_finding(
                severity=sev, suggestion=dict(self.OK))))[0]
            self.assertIn(SUGGESTION_FENCE, comment["body"])
            self.assertEqual(review_gate.parse_severity(comment["body"]), sev)

    def test_a_finding_without_a_suggestion_is_unchanged(self):
        comment = _inline_comments(_post_finding(_finding()))[0]
        self.assertNotIn(SUGGESTION_FENCE, comment["body"])
        self.assertEqual((comment["path"], comment["line"]), ("a.py", 5))
        self.assertNotIn("start_line", comment)


class PagedListingTest(unittest.TestCase):
    """GitHub returns a list endpoint one page at a time. A pull request over
    one page of files once lost the rest: a medium finding on file 105 of 109
    was filed as outside the diff, and the gate posted `success`."""

    def _files(self, count):
        return [{"filename": "f%03d.py" % i, "patch": PATCH_A}
                for i in range(count)]

    def test_a_finding_past_the_first_page_of_files_still_blocks(self):
        gh = FakeGh(files=self._files(109))
        finding = _finding(locations=["f105.py:5"], severity="medium")
        result = review_gate.post(
            "7", _review(verdict="changes-requested", findings=[finding]), gh)
        self.assertEqual(result["state"], "failure")
        self.assertEqual(gh.posted_status["state"], "failure")
        self.assertEqual([(c["path"], c["line"])
                          for c in gh.review_posts[0]["comments"]],
                         [("f105.py", 5)])

    def test_every_page_of_files_is_read(self):
        gh = FakeGh(files=self._files(250))
        self.assertEqual(len(review_gate._pr_files(gh, "o/r", 7)), 250)

    def test_a_full_last_page_ends_on_an_empty_page(self):
        gh = FakeGh(files=self._files(200))
        self.assertEqual(len(review_gate._pr_files(gh, "o/r", 7)), 200)

    def test_a_summary_past_the_first_page_of_comments_is_edited(self):
        chatter = [{"id": 1000 + i, "body": "note %d" % i,
                    "html_url": "https://github.com/o/r/pull/7#issuecomment-%d"
                                % (1000 + i)} for i in range(120)]
        summary = {"id": 42, "body": MARKER + "\n\n## Findings: ✅ Ship it\n",
                   "html_url": "https://github.com/o/r/pull/7#issuecomment-42"}
        gh = FakeGh(existing_comments=chatter + [summary])
        review_gate.post("7", _review(verdict="pass"), gh)
        self.assertTrue(gh.comment_patch_calls())
        self.assertEqual(gh.comment_create_calls(), [])
        self.assertEqual(len(gh.marker_comments()), 1)


class FailingPageGh(FakeGh):
    """A FakeGh whose GET of one list endpoint fails from a given page on."""

    def __init__(self, *, fail_suffix, fail_from_page, **kw):
        super().__init__(**kw)
        self.fail_suffix = fail_suffix
        self.fail_from_page = fail_from_page

    def __call__(self, args, input=None):
        endpoint = args[1] if len(args) > 1 else ""
        path, _, query = endpoint.partition("?")
        page = dict(kv.split("=", 1) for kv in query.split("&") if "=" in kv
                    ).get("page")
        if (args[0] == "api" and input is None and "-X" not in args
                and path.endswith(self.fail_suffix)
                and page is not None and int(page) >= self.fail_from_page):
            return 1, "", "HTTP 502: Bad Gateway"
        return super().__call__(args, input=input)


class PartialListingTest(unittest.TestCase):
    """A listing cut short must stop the post. Read as complete, a short file
    list hides a blocking finding, and a short comment list hides the summary
    and posts a second one."""

    def _files(self, count):
        return [{"filename": "f%03d.py" % i, "patch": PATCH_A}
                for i in range(count)]

    def test_a_failed_later_page_of_files_stops_the_post(self):
        gh = FailingPageGh(fail_suffix="/files", fail_from_page=2,
                           files=self._files(150))
        with self.assertRaises(review_gate.ReviewGateError) as ctx:
            review_gate.post("7", _review(verdict="pass"), gh)
        self.assertIn("fetching PR files failed", str(ctx.exception))
        self.assertIsNone(getattr(gh, "posted_status", None))

    def test_a_failed_later_page_of_comments_stops_the_post(self):
        chatter = [{"id": 1000 + i, "body": "note %d" % i,
                    "html_url": "https://github.com/o/r/pull/7#issuecomment-%d"
                                % (1000 + i)} for i in range(120)]
        summary = {"id": 42, "body": MARKER + "\n\n## Findings: ✅ Ship it\n",
                   "html_url": "https://github.com/o/r/pull/7#issuecomment-42"}
        gh = FailingPageGh(fail_suffix="/comments", fail_from_page=2,
                           existing_comments=chatter + [summary])
        with self.assertRaises(review_gate.ReviewGateError) as ctx:
            review_gate.post("7", _review(verdict="pass"), gh)
        self.assertIn("fetching PR comments failed", str(ctx.exception))
        self.assertEqual(gh.comment_create_calls(), [])

    def test_a_listing_past_the_page_cap_is_an_error(self):
        calls = []

        def endless(args, input=None):
            calls.append(args[1])
            return 0, json.dumps([{"n": 1}] * review_gate._PAGE_SIZE), ""

        items, err = review_gate._paged(endless, "repos/o/r/pulls/7/files")
        self.assertEqual(len(calls), review_gate._MAX_PAGES)
        self.assertIn("exceeds", err)


class OneCommentListingTest(unittest.TestCase):
    """One post lists the comments once. Its later summary updates run after
    the status is set, so a listing that failed there stopped the post
    part-way: the status posted, the result line never printed."""

    @staticmethod
    def _listings(gh):
        return [a for a, i in gh.calls
                if a[0] == "api" and "/issues/" in a[1]
                and a[1].split("?", 1)[0].endswith("/comments")
                and "-X" not in a]

    def test_a_post_lists_the_comments_once(self):
        gh = FakeGh(files=[{"filename": "a.py", "patch": PATCH_A}])
        review_gate.post("7", _review(verdict="pass"), gh)
        self.assertEqual(len(self._listings(gh)), 1)
        self.assertEqual(len(gh.marker_comments()), 1)

    def test_a_listing_that_fails_after_the_first_does_not_stop_the_post(self):
        class SecondListingFails(FakeGh):
            def __call__(inner, args, input=None):
                if (args[0] == "api" and len(args) > 1 and "/issues/" in args[1]
                        and args[1].split("?", 1)[0].endswith("/comments")
                        and "-X" not in args):
                    inner.listings = getattr(inner, "listings", 0) + 1
                    if inner.listings > 1:
                        return 1, "", "HTTP 502: Bad Gateway"
                return super().__call__(args, input=input)

        gh = SecondListingFails(files=[{"filename": "a.py", "patch": PATCH_A}])
        result = review_gate.post("7", _review(verdict="pass"), gh)
        self.assertEqual(result["state"], "success")
        self.assertEqual(gh.posted_status["state"], "success")
        self.assertEqual(len(gh.marker_comments()), 1)

    def test_a_new_summary_is_edited_not_reposted_by_later_updates(self):
        gh = FakeGh(files=[{"filename": "a.py", "patch": PATCH_A}])
        review_gate.post("7", _review(verdict="pass"), gh)
        self.assertEqual(len(gh.comment_create_calls()), 1)

    def test_a_create_that_answers_no_id_is_not_created_twice(self):
        # GitHub made the comment but the answer carried no id. The next
        # update must list the comments again and edit that one.
        class CreateAnswersNoId(FakeGh):
            def __call__(inner, args, input=None):
                rc, out, err = super().__call__(args, input=input)
                if (rc == 0 and args[0] == "api" and "POST" in args
                        and "/issues/" in args[1]
                        and args[1].endswith("/comments")):
                    return 0, "", ""
                return rc, out, err

        gh = CreateAnswersNoId(files=[{"filename": "a.py", "patch": PATCH_A}])
        known = {"id": None}
        body = "%s\nfirst" % review_gate.MARKER
        review_gate._upsert_summary(gh, "o/r", 7, body, known=known)
        self.assertNotIn("id", known)
        review_gate._upsert_summary(gh, "o/r", 7, body + " again", known=known)
        self.assertEqual(len(gh.comment_create_calls()), 1)
        self.assertEqual(len(gh.marker_comments()), 1)
        self.assertIsNotNone(known.get("id"))

    def test_an_edit_that_answers_no_id_keeps_the_known_id(self):
        # The id of a comment just edited is still correct. Dropping it would
        # make the next update list the comments again for nothing.
        class EditAnswersNoId(FakeGh):
            def __call__(inner, args, input=None):
                rc, out, err = super().__call__(args, input=input)
                if (rc == 0 and args[0] == "api" and "PATCH" in args
                        and "/issues/comments/" in args[1]):
                    return 0, "", ""
                return rc, out, err

        summary = {"id": 42, "body": MARKER + "\n\nfirst\n",
                   "html_url": "https://github.com/o/r/pull/7#issuecomment-42"}
        gh = EditAnswersNoId(existing_comments=[summary])
        known = {"id": 42}
        review_gate._upsert_summary(
            gh, "o/r", 7, "%s\nsecond" % review_gate.MARKER, known=known)
        self.assertEqual(known, {"id": 42})
        self.assertEqual(OneCommentListingTest._listings(gh), [])
        self.assertEqual(gh.comment_create_calls(), [])


class ReviewEventTest(unittest.TestCase):
    """The review event follows the `semantic-review` status the poster sets
    (`APPROVE` on success, `REQUEST_CHANGES` on failure) and is never a
    decision when the acting login is the PR author or either is unreadable."""

    FINDINGS = [
        _finding(locations=["a.py:5"]),
        _finding(locations=["b.py:99"], severity="medium", what="out of diff"),
    ]
    MEDIUMS = [_finding(locations=["a.py:5"], severity="medium")]

    def _gh(self, **kw):
        return FakeGh(files=[{"filename": "a.py", "patch": PATCH_A}], **kw)

    def _events(self, gh):
        return [p["event"] for p in gh.review_posts]

    def _post(self, gh, review, **kw):
        lines = []
        result = review_gate.post("7", review, gh, out=lines.append, **kw)
        return result, lines

    def test_constants(self):
        self.assertEqual(review_gate.DECISION_EVENTS,
                         {"success": "APPROVE", "failure": "REQUEST_CHANGES"})
        self.assertEqual(review_gate.NEUTRAL_EVENT, "COMMENT")
        self.assertFalse(hasattr(review_gate, "REVIEW_EVENT"))

    def test_clean_pass_approves_without_comments(self):
        gh = self._gh()
        result, _ = self._post(gh, _review(verdict="pass"))
        self.assertEqual(self._events(gh), ["APPROVE"])
        self.assertEqual(gh.review_posts[0]["comments"], [])
        self.assertEqual(result["review_event"], "APPROVE")

    def test_failing_verdict_requests_changes_with_inline_comment(self):
        gh = self._gh()
        result, _ = self._post(gh, _review(verdict="changes-requested",
                                           findings=self.FINDINGS))
        self.assertEqual(self._events(gh), ["REQUEST_CHANGES"])
        self.assertEqual([(c["path"], c["line"])
                          for c in gh.review_posts[0]["comments"]],
                         [("a.py", 5)])
        self.assertEqual(result["review_event"], "REQUEST_CHANGES")

    def test_high_only_over_mediums_approves(self):
        gh = self._gh()
        self._post(gh, _review(verdict="changes-requested",
                               findings=self.MEDIUMS),
                   disposition="high-only")
        self.assertEqual(gh.posted_status["state"], "success")
        self.assertEqual(self._events(gh), ["APPROVE"])

    def test_event_follows_status_under_every_scope(self):
        for scope in review_gate.DISPOSITIONS:
            gh = self._gh()
            self._post(gh, _review(verdict="changes-requested",
                                   findings=self.FINDINGS), disposition=scope)
            want = DECISIONS[gh.posted_status["state"]]
            self.assertEqual(self._events(gh), [want], scope)

    def test_author_equal_to_login_submits_no_decision(self):
        for author in ("mikkel", "MIKKEL"):
            gh = self._gh(pr_author=author)
            result, lines = self._post(gh, _review(
                verdict="changes-requested", findings=self.FINDINGS))
            self.assertEqual(self._events(gh), ["COMMENT"], author)
            self.assertEqual(result["review_event"], "COMMENT")
            said = [l for l in lines if "self-approval" in l]
            self.assertEqual(len(said), 1)
            self.assertIn("mikkel", said[0])

    def test_author_clean_pass_submits_a_body_only_comment(self):
        gh = self._gh(pr_author="mikkel")
        result, lines = self._post(gh, _review(verdict="pass"))
        self.assertEqual(self._events(gh), ["COMMENT"])
        self.assertEqual(gh.review_posts[0]["comments"], [])
        self.assertEqual(result["review_event"], "COMMENT")
        self.assertEqual(len([l for l in lines if "self-approval" in l]), 1)

    def test_rejected_body_only_comment_is_not_retried(self):
        gh = self._gh(pr_author="mikkel", review_fail_times=3)
        result, lines = self._post(gh, _review(verdict="pass"))
        self.assertEqual(self._events(gh), ["COMMENT"])
        self.assertEqual(gh.review_posts[0]["comments"], [])
        self.assertIsNone(result["review_event"])
        self.assertEqual(
            [l for l in lines if "not recorded" in l],
            ["review was not recorded; the comment review was rejected"])

    def test_rejected_inline_comment_is_retried_once_body_only(self):
        gh = self._gh(pr_author="mikkel", review_fail_times=3)
        result, lines = self._post(gh, _review(
            verdict="changes-requested", findings=self.FINDINGS))
        self.assertEqual(self._events(gh), ["COMMENT", "COMMENT"])
        self.assertTrue(gh.review_posts[0]["comments"])
        self.assertEqual(gh.review_posts[1]["comments"], [])
        self.assertIsNone(result["review_event"])
        self.assertIn(
            "review was not recorded; the comment review was rejected", lines)

    def test_rejected_inline_comment_retry_can_succeed(self):
        gh = self._gh(pr_author="mikkel", review_fail_times=1)
        result, _ = self._post(gh, _review(
            verdict="changes-requested", findings=self.FINDINGS))
        self.assertEqual(self._events(gh), ["COMMENT", "COMMENT"])
        self.assertEqual(gh.review_posts[1]["comments"], [])
        self.assertEqual(result["review_event"], "COMMENT")

    def test_app_token_login_falls_back_to_the_graphql_viewer(self):
        # A GitHub App installation token is refused ``gh api user``; the
        # GraphQL viewer names the bot, so a clean pass still approves.
        gh = self._gh(user_fail=True, viewer="cursor[bot]")
        result, _ = self._post(gh, _review(verdict="pass"))
        self.assertEqual(self._events(gh), ["APPROVE"])
        self.assertEqual(result["review_event"], "APPROVE")
        self.assertTrue(any(a[:2] == ["api", "graphql"] and
                            "query={viewer{login}}" in a
                            for a, _ in gh.calls))

    def test_user_token_login_skips_the_graphql_viewer(self):
        gh = self._gh()
        self._post(gh, _review(verdict="pass"))
        self.assertFalse(any("query={viewer{login}}" in a
                             for a, _ in gh.calls))

    def test_app_author_matches_its_bot_login(self):
        # ``gh pr view`` names an App author ``app/<slug>``; the viewer
        # names it ``<slug>[bot]``. They are one account: no self-approval.
        gh = self._gh(user_fail=True, viewer="cursor[bot]",
                      pr_author="app/cursor")
        result, lines = self._post(gh, _review(verdict="pass"))
        self.assertEqual(self._events(gh), ["COMMENT"])
        self.assertEqual(result["review_event"], "COMMENT")
        self.assertEqual(len([l for l in lines if "self-approval" in l]), 1)

    def test_unreadable_login_falls_back_to_comment(self):
        # Neither ``gh api user`` nor the GraphQL viewer names a login.
        gh = self._gh(user_fail=True, viewer=None)
        self._post(gh, _review(verdict="changes-requested",
                               findings=self.FINDINGS))
        self.assertEqual(self._events(gh), ["COMMENT"])
        gh = self._gh(user_fail=True, viewer=None)
        result, _ = self._post(gh, _review(verdict="pass"))
        self.assertEqual(self._events(gh), ["COMMENT"])
        self.assertEqual(gh.review_posts[0]["comments"], [])
        self.assertEqual(result["review_event"], "COMMENT")

    def test_unreadable_author_falls_back_to_comment(self):
        gh = self._gh(author_fail=True)
        self._post(gh, _review(verdict="changes-requested",
                               findings=self.FINDINGS))
        self.assertEqual(self._events(gh), ["COMMENT"])

    def test_retry_keeps_the_event(self):
        gh = self._gh(reject_decisions=1)
        result, _ = self._post(gh, _review(verdict="changes-requested",
                                           findings=self.FINDINGS))
        self.assertEqual(self._events(gh),
                         ["REQUEST_CHANGES", "REQUEST_CHANGES"])
        self.assertEqual(gh.review_posts[1]["comments"], [])
        self.assertEqual(result["review_event"], "REQUEST_CHANGES")

    def test_double_rejection_ends_in_body_only_comment(self):
        gh = self._gh(reject_decisions=2)
        result, lines = self._post(gh, _review(verdict="changes-requested",
                                               findings=self.FINDINGS))
        self.assertEqual(self._events(gh),
                         ["REQUEST_CHANGES", "REQUEST_CHANGES", "COMMENT"])
        self.assertEqual(gh.review_posts[2]["comments"], [])
        self.assertEqual(result["review_event"], "COMMENT")
        self.assertTrue(any("not recorded" in l for l in lines))

    def test_double_rejection_of_a_clean_approve(self):
        gh = self._gh(reject_decisions=2)
        _, lines = self._post(gh, _review(verdict="pass"))
        self.assertEqual(self._events(gh), ["APPROVE", "APPROVE", "COMMENT"])
        self.assertTrue(any("not recorded" in l for l in lines))

    def test_fallback_comment_also_rejected(self):
        gh = self._gh(review_fail_times=3)
        result, lines = self._post(gh, _review(verdict="changes-requested",
                                               findings=self.FINDINGS))
        self.assertEqual(len(gh.review_posts), 3)
        self.assertIsNone(result["review_event"])
        self.assertTrue(any("fallback comment review was also rejected" in l
                            for l in lines))
        self.assertFalse(any("submitted a comment review instead" in l
                             for l in lines))

    def test_body_only_rejection_does_not_fold(self):
        gh = self._gh(reject_decisions=1)
        _, lines = self._post(gh, _review(verdict="pass"))
        self.assertEqual(self._events(gh), ["APPROVE", "APPROVE"])
        self.assertFalse(any("inline review rejected" in l for l in lines))


class CountedFindingsTest(unittest.TestCase):
    """`post` derives the verdict from counted findings: lows never block and
    never thread, and findings in untouched code are reported, not counted."""

    def _post(self, review, **kw):
        gh = FakeGh(files=[{"filename": "a.py", "patch": PATCH_A}])
        lines = []
        result = review_gate.post("7", review, gh, out=lines.append, **kw)
        return gh, result, lines

    @staticmethod
    def _f(sev, loc, **extra):
        f = {"id": "f", "severity": sev, "locations": [loc], "what": "w",
             "why": "y", "fix": "x"}
        f.update(extra)
        return f

    def test_low_only_changes_requested_approves(self):
        gh, result, lines = self._post(_review(
            verdict="changes-requested", findings=[self._f("low", "a.py:3")]))
        self.assertEqual(gh.posted_status["state"], "success")
        self.assertEqual(result["review_event"], "APPROVE")
        self.assertIn("## Findings: \u2705 Ship it", gh.summary_body())
        self.assertEqual(
            len([l for l in lines if l.startswith("verdict reconciled:")]), 1)

    def test_pass_with_medium_on_changed_line_fails(self):
        gh, result, _ = self._post(_review(
            verdict="pass", findings=[self._f("medium", "a.py:3")]))
        self.assertEqual(gh.posted_status["state"], "failure")
        self.assertEqual(result["review_event"], "REQUEST_CHANGES")

    def test_high_in_untouched_file_is_already_there(self):
        gh, result, _ = self._post(_review(
            verdict="changes-requested",
            findings=[self._f("high", "install.sh:12",
                              category="security")]))
        self.assertEqual(gh.posted_status["state"], "success")
        self.assertEqual(result["review_event"], "APPROVE")
        body = gh.summary_body()
        self.assertIn("### Already there, reached by this change", body)
        self.assertIn("(already there)", body)
        self.assertNotIn("### Additional findings", body)
        self.assertIn("1 already there", gh.posted_status["description"])

    def test_medium_outside_hunk_of_changed_file_is_already_there(self):
        gh, _, _ = self._post(_review(
            verdict="changes-requested",
            findings=[self._f("medium", "a.py:40", category="bug")]))
        self.assertEqual(gh.posted_status["state"], "success")

    def test_range_overlapping_hunk_is_touched(self):
        patch = ("@@ -8,3 +8,5 @@\n a\n+b\n+c\n+d\n e\n")
        gh = FakeGh(files=[{"filename": "a.py", "patch": patch}])
        review_gate.post("7", _review(
            verdict="pass", findings=[self._f("high", "a.py:9-20",
                                              category="bug")]),
            gh, out=lambda _l: None)
        self.assertEqual(gh.posted_status["state"], "failure")

    def test_range_outside_every_hunk_is_already_there(self):
        patch = ("@@ -8,3 +8,5 @@\n a\n+b\n+c\n+d\n e\n")
        gh = FakeGh(files=[{"filename": "a.py", "patch": patch}])
        review_gate.post("7", _review(
            verdict="changes-requested",
            findings=[self._f("high", "a.py:20-30", category="bug")]),
            gh, out=lambda _l: None)
        self.assertEqual(gh.posted_status["state"], "success")

    def test_medium_on_context_line_counts(self):
        gh, _, _ = self._post(_review(
            verdict="pass",
            findings=[self._f("medium", "a.py:1", category="bug")]))
        self.assertEqual(gh.posted_status["state"], "failure")

    def test_untouched_caller_counts(self):
        gh, _, _ = self._post(_review(
            verdict="pass",
            findings=[self._f("high", "install.sh:12",
                              category="untouched-caller")]))
        self.assertEqual(gh.posted_status["state"], "failure")

    def test_contract_and_test_coverage_in_untouched_file_count(self):
        for category in ("contract", "test-coverage"):
            with self.subTest(category=category):
                gh, _, _ = self._post(_review(
                    verdict="pass",
                    findings=[self._f("high", "package.json:3",
                                      category=category)]))
                self.assertEqual(gh.posted_status["state"], "failure")

    def test_location_without_line_counts(self):
        gh, _, _ = self._post(_review(
            verdict="pass",
            findings=[self._f("high", "install.sh", category="bug")]))
        self.assertEqual(gh.posted_status["state"], "failure")

    def test_unmet_scenario_blocks(self):
        gh, _, _ = self._post(_review(
            verdict="pass",
            spec_coverage=[{"scenario": "s", "state": "unmet"}]))
        self.assertEqual(gh.posted_status["state"], "failure")

    def test_unknown_severity_blocks(self):
        gh, _, _ = self._post(_review(
            verdict="pass", findings=[self._f("critical", "a.py:3")]))
        self.assertEqual(gh.posted_status["state"], "failure")

    def test_consistent_low_pass_prints_no_reconciliation(self):
        gh, _, lines = self._post(_review(
            verdict="pass", findings=[self._f("low", "a.py:3")]))
        self.assertEqual(gh.posted_status["state"], "success")
        self.assertFalse(any("verdict reconciled" in l for l in lines))

    def test_low_on_changed_line_posts_no_inline_comment(self):
        gh, _, _ = self._post(_review(
            verdict="pass", findings=[self._f("low", "a.py:3")]))
        for post in gh.review_posts:
            self.assertEqual(post.get("comments", []), [])
        body = gh.summary_body()
        self.assertIn("### Additional findings", body)
        self.assertIn("\U0001F7E1 low", body)

    def test_low_only_review_leaves_nothing_unresolved(self):
        gh, _, _ = self._post(_review(
            verdict="pass", findings=[self._f("low", "a.py:3")]))
        self.assertEqual(review_gate.resolve("7", gh)["unresolved"], 0)

    def test_autoreply_still_answers_a_legacy_low_thread(self):
        threads = [_gate_thread(1, "low")]
        gh = FakeGh(review_threads=threads)
        result = review_gate.autoreply("7", gh, "high-only")
        self.assertEqual(result["replied"], 1)


DECISIONS = {"success": "APPROVE", "failure": "REQUEST_CHANGES"}


class PostDispositionTest(unittest.TestCase):
    """`post --disposition <scope>` maps the commit status by merge policy while
    the summary body and verdict stay severity-honest."""

    HIGH = {"id": "f1", "severity": "high", "locations": ["z.py:1"],
            "what": "high boom", "why": "w", "fix": "x"}
    MEDIUM = {"id": "f2", "severity": "medium", "locations": ["z.py:2"],
              "what": "medium boom", "why": "w", "fix": "x"}
    LOW = {"id": "f3", "severity": "low", "locations": ["z.py:3"],
           "what": "low boom", "why": "w", "fix": "x"}

    def test_all_scope_keeps_verdict_mapping(self):
        gh = FakeGh()
        review_gate.post("7", _review(verdict="pass"), gh, disposition="all")
        self.assertEqual(gh.posted_status["state"], "success")

        gh = FakeGh()
        review_gate.post("7", _review(verdict="changes-requested",
                                      findings=[self.MEDIUM]), gh,
                         disposition="all")
        self.assertEqual(gh.posted_status["state"], "failure")

    def test_omitted_scope_defaults_to_all(self):
        gh = FakeGh()
        review_gate.post(
            "7", _review(verdict="changes-requested", findings=[self.LOW]), gh)
        self.assertEqual(gh.posted_status["state"], "success")
        # Default scope leaves the summary free of policy provenance.
        self.assertNotIn("Disposition:", gh.summary_body())
        self.assertNotIn("Model:", gh.summary_body())

    def test_high_only_greens_over_medium_and_low(self):
        gh = FakeGh()
        result = review_gate.post(
            "7", _review(verdict="changes-requested",
                         findings=[self.MEDIUM, self.LOW]), gh,
            disposition="high-only")
        self.assertEqual(gh.posted_status["state"], "success")
        self.assertEqual(result["state"], "success")
        # The status description names the acting scope ...
        self.assertIn("high-only", gh.posted_status["description"])
        # ... and the summary stays severity-honest about the findings.
        body = gh.summary_body()
        self.assertIn("Disposition: high-only", body)
        self.assertIn("medium boom", body)
        self.assertIn("low boom", body)
        self.assertIn("Fix required", body)

    def test_high_only_stays_red_on_a_high(self):
        gh = FakeGh()
        review_gate.post(
            "7", _review(verdict="changes-requested",
                         findings=[self.HIGH, self.MEDIUM]), gh,
            disposition="high-only")
        self.assertEqual(gh.posted_status["state"], "failure")
        self.assertIn("Disposition: high-only", gh.summary_body())

    def test_none_is_always_green_and_stays_honest(self):
        gh = FakeGh()
        review_gate.post(
            "7", _review(verdict="changes-requested", findings=[self.HIGH]),
            gh, disposition="none", model="low")
        self.assertEqual(gh.posted_status["state"], "success")
        self.assertIn("none", gh.posted_status["description"])
        body = gh.summary_body()
        self.assertIn("high boom", body)          # the finding is still there
        self.assertIn("Disposition: none", body)
        self.assertIn("Model: low", body)

    def test_model_recorded_verbatim_and_absent_when_omitted(self):
        gh = FakeGh()
        review_gate.post("7", _review(verdict="pass"), gh, model="low")
        self.assertIn("Model: low", gh.summary_body())

        gh = FakeGh()
        review_gate.post("7", _review(verdict="pass"), gh)
        self.assertNotIn("Model:", gh.summary_body())

    def test_cli_passes_disposition_and_model_through(self):
        import tempfile
        gh = FakeGh()
        with tempfile.NamedTemporaryFile("w", suffix=".json",
                                         delete=False) as fh:
            json.dump(_review(verdict="changes-requested",
                              findings=[self.MEDIUM]), fh)
            path = fh.name
        try:
            code, out = _run_main(
                ["post", "7", "--from", path,
                 "--disposition", "high-only", "--model", "medium"], gh)
        finally:
            os.unlink(path)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["state"], "success")
        self.assertEqual(gh.posted_status["state"], "success")
        self.assertIn("Model: medium", gh.summary_body())


class ProtectionPutBodyTest(unittest.TestCase):
    """`_protection_put_body` writes `checks`, not the legacy `contexts` field,
    so a status posted by any source — including a human, not only the app
    pinned to a `contexts` entry — can satisfy the required check."""

    def test_the_write_carries_checks_with_a_null_app_id_and_no_contexts(self):
        current = {"required_status_checks": {"strict": True,
                                               "contexts": ["ci"]}}
        body = review_gate._protection_put_body(
            current, ["ci", "semantic-review"], True)
        rsc = body["required_status_checks"]
        self.assertNotIn("contexts", rsc)
        checks = {c["context"]: c["app_id"] for c in rsc["checks"]}
        self.assertEqual(checks, {"ci": None, "semantic-review": None})

    def test_strict_and_other_fields_are_still_preserved(self):
        current = {"required_status_checks": {"strict": True,
                                               "contexts": ["ci", "lint"]},
                  "enforce_admins": {"enabled": True},
                  "required_linear_history": {"enabled": True}}
        body = review_gate._protection_put_body(
            current, ["ci", "lint", "semantic-review"], True)
        rsc = body["required_status_checks"]
        self.assertTrue(rsc["strict"])
        self.assertEqual({c["context"] for c in rsc["checks"]},
                         {"ci", "lint", "semantic-review"})
        self.assertTrue(body["required_conversation_resolution"])
        self.assertEqual(body["enforce_admins"], True)
        self.assertEqual(body["required_linear_history"], True)

    def test_the_unprotected_branch_creation_path_also_writes_checks(self):
        # `current` is `{}` — an empty protection object — exactly what
        # `protect` builds from when the GET 404s.
        body = review_gate._protection_put_body(
            {}, ["semantic-review"], True, strict_default=False)
        rsc = body["required_status_checks"]
        self.assertNotIn("contexts", rsc)
        self.assertEqual(rsc["checks"], [{"context": "semantic-review",
                                          "app_id": None}])
        self.assertFalse(rsc["strict"])
        self.assertTrue(body["required_conversation_resolution"])


class ProtectTest(unittest.TestCase):
    def test_adds_context_and_conversation_resolution(self):
        gh = FakeGh(contexts=("ci",), conversation_resolution=False)
        result = review_gate.protect(gh)
        self.assertTrue(result["changed"])
        self.assertEqual(set(gh.contexts), {"ci", "semantic-review"})
        self.assertTrue(gh.conversation_resolution)
        self.assertTrue(result["conversation_resolution"])
        # A second run — now in the desired state — is a no-op (no write).
        gh.protect_put = None
        result2 = review_gate.protect(gh)
        self.assertFalse(result2["changed"])
        self.assertIsNone(gh.protect_put)

    def test_remove_clears_context_and_conversation_resolution(self):
        gh = FakeGh(contexts=("ci", "semantic-review"),
                    conversation_resolution=True)
        result = review_gate.protect(gh, remove=True)
        self.assertTrue(result["changed"])
        self.assertEqual(set(gh.contexts), {"ci"})
        self.assertFalse(gh.conversation_resolution)
        # Idempotent the other direction too.
        gh.protect_put = None
        result2 = review_gate.protect(gh, remove=True)
        self.assertFalse(result2["changed"])
        self.assertIsNone(gh.protect_put)

    def test_idempotent_requires_both_context_and_conversation(self):
        # Context already present but conversation resolution still off — the
        # verb must write to bring conversation resolution on.
        gh = FakeGh(contexts=("ci", "semantic-review"),
                    conversation_resolution=False)
        result = review_gate.protect(gh)
        self.assertTrue(result["changed"])
        self.assertTrue(gh.conversation_resolution)
        self.assertEqual(set(gh.contexts), {"ci", "semantic-review"})

    def test_put_preserves_strict_other_contexts_and_other_fields(self):
        gh = FakeGh(contexts=("ci", "lint"), strict=True)
        review_gate.protect(gh)
        put = gh.protect_put
        self.assertEqual({c["context"] for c in put["required_status_checks"]["checks"]},
                         {"ci", "lint", "semantic-review"})
        self.assertTrue(put["required_status_checks"]["strict"])
        self.assertTrue(put["required_conversation_resolution"])
        # An unrelated protection field survived the write, translated to the
        # PUT's boolean shape.
        self.assertEqual(put["required_linear_history"], True)
        self.assertEqual(put["enforce_admins"], True)

    def test_output_names_contexts_and_conversation_state(self):
        gh = FakeGh(contexts=("ci",))
        lines = []
        review_gate.protect(gh, out=lines.append)
        text = "\n".join(lines)
        self.assertIn("semantic-review", text)
        self.assertIn("conversation resolution", text)

    def test_a_get_carrying_both_contexts_and_checks_is_still_idempotent(self):
        # The real GitHub GET response carries `contexts` *and* `checks`
        # alongside each other, not one or the other — confirmed against a
        # live protected branch. The reader (`protect`, at the `contexts` it
        # takes off the GET) is unchanged by this feature and must still see
        # `semantic-review` already required, so this pins that a later
        # reader change cannot silently break idempotence.
        gh = FakeGh(contexts=("ci", "semantic-review"),
                    conversation_resolution=True, also_checks=True)
        result = review_gate.protect(gh)
        self.assertFalse(result["changed"])
        self.assertIsNone(gh.protect_put)

    def test_a_get_carrying_only_checks_is_idempotent(self):
        # GitHub has announced deprecation of the legacy `contexts` field. A
        # GET that carries only `checks` must still be read as
        # `semantic-review` already required, or the reader would believe no
        # check is present and drop every other required check on the write.
        gh = FakeGh(contexts=("ci", "semantic-review"),
                    conversation_resolution=True, checks_only=True)
        result = review_gate.protect(gh)
        self.assertFalse(result["changed"])
        self.assertIsNone(gh.protect_put)

    def test_a_get_carrying_only_checks_unions_in_and_keeps_other_checks(self):
        gh = FakeGh(contexts=("ci",), conversation_resolution=False,
                    checks_only=True)
        result = review_gate.protect(gh)
        self.assertTrue(result["changed"])
        put = gh.protect_put
        self.assertEqual({c["context"] for c in put["required_status_checks"]["checks"]},
                         {"ci", "semantic-review"})


# How the two protection-read failures look at the ``gh`` seam: an unprotected
# branch answers the read with a 404 naming itself, while any other denial is a
# genuine read failure the verb must not paper over.
NOT_PROTECTED = (1, "", "gh: Branch not protected (HTTP 404)\n")
READ_DENIED = (1, "", "gh: Must have admin rights to Repository. (HTTP 403)\n")


class ProtectUnprotectedBranchTest(unittest.TestCase):
    def test_creates_minimal_protection_on_a_404(self):
        gh = FakeGh(protection_get_error=NOT_PROTECTED)
        result = review_gate.protect(gh)
        self.assertTrue(result["changed"])
        self.assertEqual(result["contexts"], ["semantic-review"])
        self.assertTrue(result["conversation_resolution"])
        put = gh.protect_put
        self.assertEqual(put["required_status_checks"],
                         {"strict": False,
                          "checks": [{"context": "semantic-review",
                                     "app_id": None}]})
        self.assertTrue(put["required_conversation_resolution"])
        # Every other protection field is null (or a bare false), never carried
        # over from a protection object that does not exist.
        self.assertFalse(put["enforce_admins"])
        self.assertIsNone(put["required_pull_request_reviews"])
        self.assertIsNone(put["restrictions"])
        for field in ("required_linear_history", "allow_force_pushes",
                      "allow_deletions", "block_creations",
                      "required_signatures", "lock_branch",
                      "allow_fork_syncing"):
            self.assertNotIn(field, put)

    def test_creation_prints_the_resulting_state(self):
        gh = FakeGh(protection_get_error=NOT_PROTECTED)
        lines = []
        review_gate.protect(gh, out=lines.append)
        text = "\n".join(lines)
        self.assertIn("semantic-review", text)
        self.assertIn("conversation resolution required", text)

    def test_second_run_on_the_now_protected_branch_is_a_no_op(self):
        gh = FakeGh(protection_get_error=NOT_PROTECTED)
        review_gate.protect(gh)
        gh.protect_put = None
        result = review_gate.protect(gh)
        self.assertFalse(result["changed"])
        self.assertIsNone(gh.protect_put)

    def test_remove_on_an_unprotected_branch_writes_nothing(self):
        gh = FakeGh(protection_get_error=NOT_PROTECTED)
        result = review_gate.protect(gh, remove=True)
        self.assertFalse(result["changed"])
        self.assertIsNone(gh.protect_put)

    def test_other_read_failures_still_fail_without_writing(self):
        gh = FakeGh(protection_get_error=READ_DENIED)
        with self.assertRaises(review_gate.ReviewGateError) as caught:
            review_gate.protect(gh)
        self.assertIn("HTTP 403", str(caught.exception))
        self.assertIsNone(gh.protect_put)

    def test_existing_protection_keeps_its_strict_setting(self):
        # The creation default (strict false) must not leak onto a branch that
        # is already protected — that path preserves what it read.
        gh = FakeGh(contexts=("ci",), strict=True)
        review_gate.protect(gh)
        self.assertTrue(gh.protect_put["required_status_checks"]["strict"])


def _thread(tid, *, resolved=False, author="gate-bot", created="2024-01-01T00:00:00Z",
            replies=0, reply_bodies=None, root_id=None, body="", path="a.py"):
    """Build a FakeGh review-thread dict: a root comment authored by ``author``
    at ``created`` carrying ``body``, plus follow-up comments — either
    ``replies`` generic ones, or the exact ``reply_bodies`` list when given (so
    a test can pin a reasoned reply vs. a canonical autoreply body). ``path``
    travels alongside for ``prior`` to report."""
    root = {"databaseId": root_id if root_id is not None else 10000 + tid_num(tid),
            "author": author, "createdAt": created, "body": body}
    comments = [root]
    if reply_bodies is not None:
        for i, rb in enumerate(reply_bodies):
            comments.append({"databaseId": root["databaseId"] + 1 + i,
                             "author": author, "createdAt": created, "body": rb})
    else:
        for i in range(replies):
            comments.append({"databaseId": root["databaseId"] + 1 + i,
                             "author": author, "createdAt": created,
                             "body": "a reply"})
    return {"id": "T%s" % tid, "isResolved": resolved, "comments": comments,
            "path": path}


def tid_num(tid):
    try:
        return int(tid)
    except (TypeError, ValueError):
        return abs(hash(tid)) % 1000


def _run_main(argv, gh):
    """Run the CLI ``main`` with a fake gh, capturing (exit_code, stdout)."""
    import contextlib
    import io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = review_gate.main(argv, gh=gh)
    return code, buf.getvalue()


class ReplyTest(unittest.TestCase):
    def test_reply_posts_in_reply_to_and_prints_url(self):
        # A gate-authored thread rooted at review comment 12345.
        threads = [_thread(1, author="gate-bot", root_id=12345)]
        gh = FakeGh(review_threads=threads)
        result = review_gate.reply("7", 12345, "Deferred: pagination cap is "
                                   "documented", gh)
        # The reply landed on that root comment via in_reply_to ...
        self.assertEqual(len(gh.reply_posts), 1)
        self.assertEqual(gh.reply_posts[0]["in_reply_to_id"], 12345)
        # ... the thread grew a second comment, and the URL is returned.
        self.assertEqual(len(threads_from(gh, "T1")["comments"]), 2)
        self.assertTrue(result["url"])
        self.assertIn("discussion_r", result["url"])

    def test_reply_to_unknown_comment_exits_nonzero(self):
        gh = FakeGh(review_threads=[_thread(1, root_id=12345)])
        code, _out = _run_main(["reply", "7", "99999", "--body", "x"], gh)
        self.assertNotEqual(code, 0)


    def test_reply_with_non_numeric_comment_id_fails_cleanly(self):
        gh = FakeGh(review_threads=[_thread(1, root_id=12345)])
        code, _out = _run_main(["reply", "7", "abc", "--body", "x"], gh)
        self.assertNotEqual(code, 0)


def threads_from(gh, tid):
    return next(t for t in gh.threads if t["id"] == tid)


class ResolveTest(unittest.TestCase):
    def test_old_per_location_threads_each_resolve_on_a_later_commit(self):
        _f, threads = _old_location_threads()
        gh = FakeGh(review_threads=threads, commits=["2024-02-01T00:00:00Z"])
        result = review_gate.resolve("7", gh)
        self.assertEqual(sorted(gh.resolved_thread_ids), ["T1", "T2"])
        self.assertEqual(result["unresolved"], 0)

    def test_mutation_is_owned_by_room_schema(self):
        self.assertFalse(hasattr(review_gate, "_RESOLVE_MUTATION"))
        gh = FakeGh(review_threads=[_thread(1, author="gate-bot", replies=1)])
        review_gate.resolve("7", gh)
        queries = [a[a.index("-f") + 1] for a, _i in gh.calls
                   if "graphql" in a and "resolveReviewThread" in " ".join(a)]
        self.assertTrue(queries)
        for q in queries:
            self.assertEqual(q, "query=%s" % room_schema.RESOLVE_THREAD_MUTATION)

    def test_resolves_gate_thread_with_a_reply(self):
        threads = [_thread(1, author="gate-bot", replies=1)]
        gh = FakeGh(review_threads=threads)
        result = review_gate.resolve("7", gh)
        self.assertEqual(gh.resolved_thread_ids, ["T1"])
        self.assertEqual(result["unresolved"], 0)
        self.assertEqual(result["undispositioned"], [])

    def test_resolves_gate_thread_with_a_later_commit(self):
        # One comment, no reply, but the PR gained a commit after the thread.
        threads = [_thread(1, author="gate-bot",
                           created="2024-01-01T00:00:00Z", replies=0)]
        gh = FakeGh(review_threads=threads,
                    commits=["2024-02-01T00:00:00Z"])
        result = review_gate.resolve("7", gh)
        self.assertEqual(gh.resolved_thread_ids, ["T1"])
        self.assertEqual(result["unresolved"], 0)

    def test_refuses_undispositioned_thread(self):
        # One comment, no reply, and no commit after the thread's creation.
        threads = [_thread(1, author="gate-bot",
                           created="2024-03-01T00:00:00Z", replies=0)]
        gh = FakeGh(review_threads=threads,
                    commits=["2024-01-01T00:00:00Z"])
        code, out = _run_main(["resolve", "7"], gh)
        self.assertNotEqual(code, 0)                 # non-zero exit
        self.assertEqual(gh.resolved_thread_ids, [])  # nothing resolved
        self.assertIn("T1", out)                      # listed as undispositioned
        self.assertIn("unresolved=1", out)

    def test_never_touches_human_authored_threads(self):
        threads = [_thread(1, author="a-human", replies=1, resolved=False)]
        gh = FakeGh(review_threads=threads)
        result = review_gate.resolve("7", gh)
        self.assertEqual(gh.resolved_thread_ids, [])  # human thread untouched
        self.assertEqual(result["unresolved"], 0)      # and not counted

    def test_offset_commit_before_thread_is_not_evidence(self):
        # committedDate is a GitTimestamp and keeps the commit's local offset:
        # 13:00+02:00 is 11:00Z, BEFORE the 12:00Z thread, yet the raw string
        # compares as later. The parsed comparison must refuse it as evidence.
        threads = [_thread(1, author="gate-bot",
                           created="2024-01-01T12:00:00Z", replies=0)]
        gh = FakeGh(review_threads=threads,
                    commits=["2024-01-01T13:00:00+02:00"])
        result = review_gate.resolve("7", gh)
        self.assertEqual(gh.resolved_thread_ids, [])
        self.assertEqual(result["unresolved"], 1)

    def test_offset_commit_after_thread_is_evidence(self):
        # 15:00+02:00 is 13:00Z — genuinely after the 12:00Z thread.
        threads = [_thread(1, author="gate-bot",
                           created="2024-01-01T12:00:00Z", replies=0)]
        gh = FakeGh(review_threads=threads,
                    commits=["2024-01-01T15:00:00+02:00"])
        result = review_gate.resolve("7", gh)
        self.assertEqual(gh.resolved_thread_ids, ["T1"])
        self.assertEqual(result["unresolved"], 0)

    def test_check_counts_without_mutating(self):
        threads = [_thread(1, author="gate-bot", replies=0),
                   _thread(2, author="gate-bot", replies=0),
                   _thread(3, author="a-human", replies=0)]
        gh = FakeGh(review_threads=threads)
        code, out = _run_main(["resolve", "7", "--check"], gh)
        self.assertIn("unresolved=2", out)             # two gate threads open
        self.assertNotEqual(code, 0)                   # non-zero above zero
        self.assertEqual(gh.resolved_thread_ids, [])   # --check mutates nothing

    def test_check_exits_zero_only_at_zero(self):
        threads = [_thread(1, author="gate-bot", replies=1, resolved=True)]
        gh = FakeGh(review_threads=threads)
        code, out = _run_main(["resolve", "7", "--check"], gh)
        self.assertIn("unresolved=0", out)
        self.assertEqual(code, 0)


def _gate_thread(tid, severity, *, what="boom", path="a.py", **kw):
    """A gate-authored thread whose root body is what the poster would render
    for a finding of ``severity`` at ``path`` — so the parser (and the identity
    marker it carries) are exercised against the real renderer, never a
    hand-written imitation."""
    body = review_gate._inline_body(
        {"locations": ["%s:1" % path], "severity": severity, "what": what,
         "why": "w", "fix": "x"})
    return _thread(tid, body=body, path=path, **kw)


class SeverityParseTest(unittest.TestCase):
    def test_round_trips_every_rendered_severity(self):
        for sev in ("high", "medium", "low"):
            body = review_gate._inline_body(
                {"severity": sev, "what": "something", "why": "w", "fix": "x"})
            self.assertEqual(review_gate.parse_severity(body), sev)

    def test_rendered_marker_carries_the_matching_dot(self):
        """Each rendered marker's dot is the `_SEV_DOT` entry for that
        severity, sitting directly before the severity word — the
        round-trip above only checks that parsing recovers the severity,
        not that the dot rendered is the right one."""
        for sev in ("high", "medium", "low"):
            body = review_gate._inline_body(
                {"severity": sev, "what": "something", "why": "w", "fix": "x"})
            dot = review_gate._SEV_DOT[sev]
            self.assertIn(
                "%s %s" % (dot, sev), body,
                "expected %r directly before %r in %r" % (dot, sev, body))

    def test_dotless_marker_still_parses(self):
        """A finding comment posted before the dot existed carries no dot in
        its marker. `parse_severity` must still classify it rather than
        report it as unparseable."""
        self.assertEqual(
            review_gate.parse_severity("**high — something**"), "high")

    def test_unparseable_body_yields_none(self):
        self.assertIsNone(review_gate.parse_severity("just some prose"))
        self.assertIsNone(review_gate.parse_severity(""))


class FoldedFindingSeverityDotTest(unittest.TestCase):
    """The summary comment's folded-findings bullets carry the same dot an
    anchored inline comment does, so a finding reads the same wherever it
    lands on the PR."""

    def test_folded_medium_finding_carries_its_dot(self):
        finding = {"id": "f1", "severity": "medium", "locations": ["z.py:1"],
                   "what": "boom", "why": "w", "fix": "x"}
        body = review_gate.render_summary(
            _review(verdict="changes-requested", findings=[finding]),
            [finding])
        dot = review_gate._SEV_DOT["medium"]
        self.assertIn("%s medium" % dot, body)


class AutoreplyTest(unittest.TestCase):
    def test_none_replies_to_both_old_per_location_threads(self):
        _f, threads = _old_location_threads()
        gh = FakeGh(review_threads=threads)
        result = review_gate.autoreply("7", gh, "none")
        self.assertEqual(result["replied"], 2)
        self.assertEqual(len(gh.reply_posts), 2)

    def test_high_only_replies_below_the_threshold(self):
        threads = [_gate_thread(1, "high"), _gate_thread(2, "medium"),
                   _gate_thread(3, "low")]
        gh = FakeGh(review_threads=threads)
        result = review_gate.autoreply("7", gh, "high-only")
        self.assertEqual(result["replied"], 2)
        # The high thread keeps its lone root comment; the others gained one.
        self.assertEqual(len(threads_from(gh, "T1")["comments"]), 1)
        self.assertEqual(len(threads_from(gh, "T2")["comments"]), 2)
        self.assertEqual(len(threads_from(gh, "T3")["comments"]), 2)
        # Each reply names the acting policy scope.
        for reply in gh.reply_posts:
            self.assertIn("high-only", reply["body"])

    def test_high_only_prints_replied_count(self):
        threads = [_gate_thread(1, "high"), _gate_thread(2, "medium"),
                   _gate_thread(3, "low")]
        gh = FakeGh(review_threads=threads)
        code, out = _run_main(
            ["autoreply", "7", "--disposition", "high-only"], gh)
        self.assertEqual(code, 0)
        self.assertIn("replied=2", out)

    def test_none_replies_to_every_gate_thread(self):
        threads = [_gate_thread(1, "high"), _gate_thread(2, "medium"),
                   _gate_thread(3, "low")]
        gh = FakeGh(review_threads=threads)
        code, out = _run_main(["autoreply", "7", "--disposition", "none"], gh)
        self.assertEqual(code, 0)
        self.assertIn("replied=3", out)
        for tid in ("T1", "T2", "T3"):
            self.assertEqual(len(threads_from(gh, tid)["comments"]), 2)

    def test_none_replies_to_an_unparseable_root_too(self):
        # Under `none` severity is never consulted, so a body the parser cannot
        # read is still covered.
        threads = [_thread(1, body="free-form prose with no marker")]
        gh = FakeGh(review_threads=threads)
        result = review_gate.autoreply("7", gh, "none")
        self.assertEqual(result["replied"], 1)

    def test_rerun_is_idempotent(self):
        threads = [_gate_thread(1, "medium"), _gate_thread(2, "low")]
        gh = FakeGh(review_threads=threads)
        review_gate.autoreply("7", gh, "none")
        code, out = _run_main(["autoreply", "7", "--disposition", "none"], gh)
        self.assertEqual(code, 0)
        self.assertIn("replied=0", out)
        # No thread grew a second reply.
        self.assertEqual(len(threads_from(gh, "T1")["comments"]), 2)
        self.assertEqual(len(threads_from(gh, "T2")["comments"]), 2)

    def test_unparseable_root_is_left_for_judgment(self):
        threads = [_thread(1, body="free-form prose with no marker"),
                   _gate_thread(2, "low")]
        gh = FakeGh(review_threads=threads)
        lines = []
        result = review_gate.autoreply("7", gh, "high-only", out=lines.append)
        self.assertEqual(result["replied"], 1)
        self.assertEqual(result["unparsed"], ["T1"])
        self.assertEqual(len(threads_from(gh, "T1")["comments"]), 1)
        self.assertIn("T1", "\n".join(lines))
        self.assertIn("unparsed", "\n".join(lines))

    def test_never_touches_human_or_resolved_threads(self):
        threads = [_gate_thread(1, "medium", author="a-human"),
                   _gate_thread(2, "medium", resolved=True),
                   _gate_thread(3, "medium", replies=1)]
        gh = FakeGh(review_threads=threads)
        result = review_gate.autoreply("7", gh, "none")
        self.assertEqual(result["replied"], 0)
        self.assertEqual(gh.reply_posts, [])
        self.assertEqual(len(threads_from(gh, "T1")["comments"]), 1)
        self.assertEqual(len(threads_from(gh, "T2")["comments"]), 1)
        self.assertEqual(len(threads_from(gh, "T3")["comments"]), 2)

    def test_body_override_replaces_the_canonical_text(self):
        gh = FakeGh(review_threads=[_gate_thread(1, "low")])
        code, _out = _run_main(
            ["autoreply", "7", "--disposition", "none", "--body", "custom text"],
            gh)
        self.assertEqual(code, 0)
        self.assertEqual(gh.reply_posts[0]["body"], "custom text")

    def test_all_scope_is_rejected_by_the_cli(self):
        # `all` means per-finding judgment; there is nothing to auto-reply.
        gh = FakeGh(review_threads=[_gate_thread(1, "low")])
        with self.assertRaises(SystemExit):
            _run_main(["autoreply", "7", "--disposition", "all"], gh)


class MarkerMigrationTest(unittest.TestCase):
    """The hidden gate marker is `<!-- shipd-semantic-review -->`; the legacy
    `<!-- am-semantic-review -->` is still recognized on every read so a PR that
    predates the rename is edited in place, never duplicated."""

    def test_render_summary_opens_with_the_current_marker(self):
        body = review_gate.render_summary(_review(verdict="pass"), [])
        self.assertEqual(body.split("\n")[0], MARKER)
        self.assertNotIn(LEGACY_MARKER, body)

    def test_legacy_summary_is_patched_not_duplicated(self):
        legacy = {"id": 42,
                  "body": LEGACY_MARKER + "\n\n## Findings: ✅ Ship it\n",
                  "html_url": "https://github.com/o/r/pull/7#issuecomment-42"}
        gh = FakeGh(existing_comments=[legacy])
        review_gate.post("7", _review(verdict="pass"), gh)
        # The pre-rename comment was edited in place — no second summary POSTed.
        self.assertTrue(gh.comment_patch_calls())
        self.assertEqual(gh.comment_create_calls(), [])
        self.assertEqual(len(gh.marker_comments()), 1)
        # ... and the edited body now opens with the current marker only.
        body = gh.summary_body()
        self.assertEqual(body.split("\n")[0], MARKER)
        self.assertNotIn(LEGACY_MARKER, body)

    def test_resolve_recognizes_a_legacy_marker_rooted_thread(self):
        threads = [_thread(1, author="gate-bot", replies=1,
                           body=LEGACY_MARKER + "\n\n**high — boom**")]
        gh = FakeGh(review_threads=threads)
        result = review_gate.resolve("7", gh)
        self.assertEqual(gh.resolved_thread_ids, ["T1"])
        self.assertEqual(result["unresolved"], 0)

    def test_autoreply_recognizes_a_legacy_marker_rooted_thread(self):
        threads = [_thread(1, author="gate-bot",
                           body=LEGACY_MARKER + "\n\n**low — boom**")]
        gh = FakeGh(review_threads=threads)
        result = review_gate.autoreply("7", gh, "none")
        self.assertEqual(result["replied"], 1)
        self.assertEqual(len(threads_from(gh, "T1")["comments"]), 2)


class FindingHashTest(unittest.TestCase):
    """`_finding_hash` is the identity primitive `prior`'s matching rests on: a
    stable digest of a finding's path and normalized `what`, deliberately blind
    to the line number a diff can move."""

    def test_hash_is_twelve_lowercase_hex_chars(self):
        h = review_gate._finding_hash("a.py", "boom")
        self.assertEqual(len(h), 12)
        int(h, 16)  # raises if not valid hex
        self.assertEqual(h, h.lower())

    def test_case_and_whitespace_runs_are_normalized(self):
        h1 = review_gate._finding_hash("a.py", "Boom   Now")
        h2 = review_gate._finding_hash("a.py", "boom now")
        self.assertEqual(h1, h2)

    def test_different_path_hashes_differently(self):
        h1 = review_gate._finding_hash("a.py", "boom")
        h2 = review_gate._finding_hash("b.py", "boom")
        self.assertNotEqual(h1, h2)

    def test_different_what_hashes_differently(self):
        h1 = review_gate._finding_hash("a.py", "boom one")
        h2 = review_gate._finding_hash("a.py", "boom two")
        self.assertNotEqual(h1, h2)

    def test_extract_returns_none_without_a_marker(self):
        self.assertIsNone(review_gate._extract_finding_hash("just some prose"))
        self.assertIsNone(review_gate._extract_finding_hash(""))
        self.assertIsNone(review_gate._extract_finding_hash(None))

    def test_extract_round_trips_a_rendered_marker(self):
        h = review_gate._finding_hash("a.py", "boom")
        body = "some prose\n\n<!-- shipd-finding %s -->" % h
        self.assertEqual(review_gate._extract_finding_hash(body), h)


class IdentityMarkerTest(unittest.TestCase):
    """The hidden `<!-- shipd-finding <hash> -->` marker `_inline_body` appends
    is the last element of the body, after any suggestion fence, so the
    leading severity marker `parse_severity` reads is never disturbed."""

    def test_rendered_body_ends_with_the_marker_and_severity_still_parses(self):
        for sev in ("high", "medium", "low"):
            f = {"locations": ["a.py:5"], "severity": sev, "what": "boom",
                 "why": "w", "fix": "x"}
            body = review_gate._inline_body(f)
            lines = body.split("\n")
            self.assertRegex(lines[-1], r"^<!-- shipd-finding [0-9a-f]{12} -->$")
            self.assertEqual(lines[-2], "")  # blank line separates it from prose
            self.assertEqual(review_gate.parse_severity(body), sev)

    def test_marker_comes_after_a_suggestion_fence(self):
        f = {"locations": ["a.py:5"], "severity": "high", "what": "boom",
             "why": "w", "fix": "x"}
        suggestion = (5, 5, ["    return None"])
        body = review_gate._inline_body(f, suggestion)
        self.assertLess(body.index("```suggestion"),
                        body.index("<!-- shipd-finding "))
        self.assertTrue(body.rstrip().endswith("-->"))
        self.assertEqual(review_gate.parse_severity(body), "high")

    def test_a_moved_line_number_hashes_identically(self):
        f1 = {"locations": ["a.py:5"], "severity": "high", "what": "boom"}
        f2 = {"locations": ["a.py:99"], "severity": "high", "what": "boom"}
        h1 = review_gate._extract_finding_hash(review_gate._inline_body(f1))
        h2 = review_gate._extract_finding_hash(review_gate._inline_body(f2))
        self.assertIsNotNone(h1)
        self.assertEqual(h1, h2)

    def test_a_reworded_what_hashes_differently(self):
        f1 = {"locations": ["a.py:5"], "severity": "high", "what": "boom one"}
        f2 = {"locations": ["a.py:5"], "severity": "high", "what": "boom two"}
        h1 = review_gate._extract_finding_hash(review_gate._inline_body(f1))
        h2 = review_gate._extract_finding_hash(review_gate._inline_body(f2))
        self.assertNotEqual(h1, h2)


def _old_location_threads(extras=None):
    """One finding posted by an earlier gate at two files: each thread carries
    the per-location identity (the index hashed from the second site on)."""
    f = {"id": "f1", "locations": ["a.py:5", "b.py:9"], "what": "boom",
         "severity": "high", "why": "w", "fix": "x"}
    threads = []
    for i, path in enumerate(("a.py", "b.py")):
        extra = (extras or {}).get(i, {})
        body = review_gate._inline_body(f, location_index=i)
        body = body.replace(
            review_gate._finding_hash(path, "boom"),
            review_gate._finding_hash(path, "boom", i))
        threads.append(_thread(i + 1, body=body, path=path, **extra))
    return f, threads


class PriorTest(unittest.TestCase):
    """`review_gate.py prior <pr>` reports each gate thread's identity,
    severity, `what`, and disposition class — deciding nothing about
    suppression and mutating nothing."""

    CANONICAL_NONE = review_gate._AUTOREPLY_BODY["none"]
    CANONICAL_HIGH_ONLY = review_gate._AUTOREPLY_BODY["high-only"]

    def test_old_per_location_threads_map_to_their_finding(self):
        f, threads = _old_location_threads()
        gh = FakeGh(review_threads=threads)
        entries = review_gate.prior("7", gh, findings=[f])
        self.assertEqual([e["finding"] for e in entries], ["f1", "f1"])

    def test_reply_on_a_later_location_thread_names_the_finding(self):
        f, threads = _old_location_threads(
            {1: {"reply_bodies": ["Not applicable"]}})
        gh = FakeGh(review_threads=threads)
        entries = review_gate.prior("7", gh, findings=[f])
        replied = [e for e in entries if e["disposition"] == "replied"]
        self.assertEqual(len(replied), 1)
        self.assertEqual(replied[0]["finding"], "f1")

    def test_without_findings_entries_carry_no_finding_key(self):
        _f, threads = _old_location_threads()
        gh = FakeGh(review_threads=threads)
        for e in review_gate.prior("7", gh):
            self.assertNotIn("finding", e)

    def test_cli_from_tags_entries(self):
        import tempfile
        f, threads = _old_location_threads()
        gh = FakeGh(review_threads=threads)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "review.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(_review(findings=[f]), fh)
            code, out = _run_main(["prior", "7", "--from", path], gh)
        self.assertEqual(code, 0)
        self.assertEqual([e["finding"] for e in json.loads(out)],
                         ["f1", "f1"])

    def test_finding_identities_lists_current_and_legacy_hashes(self):
        f = {"locations": ["a.py:5", "a.py:9"], "what": "boom"}
        self.assertEqual(review_gate.finding_identities(f), [
            review_gate._finding_hash("a.py", "boom")] + [
            review_gate._finding_hash("a.py", "boom", i)
            for i in range(1, 16)])

    def test_split_grouped_findings_inherit_the_old_threads(self):
        _f, threads = _old_location_threads()
        split = [
            {"id": "f1", "locations": ["a.py:5"], "what": "boom",
             "severity": "high", "group": "g1"},
            {"id": "f2", "locations": ["b.py:9"], "what": "boom",
             "severity": "high", "group": "g1"}]
        gh = FakeGh(review_threads=threads)
        entries = review_gate.prior("7", gh, findings=split)
        self.assertEqual([e["finding"] for e in entries], ["f1", "f2"])

    def test_a_reasoned_reply_classifies_replied(self):
        threads = [_gate_thread(1, "high", what="reasoned finding",
                                reply_bodies=["Deferred: not applicable here"])]
        gh = FakeGh(review_threads=threads)
        entries = review_gate.prior("7", gh)
        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(entry["disposition"], "replied")
        self.assertEqual(entry["severity"], "high")
        self.assertEqual(entry["what"], "reasoned finding")
        self.assertEqual(entry["path"], "a.py")
        self.assertEqual(entry["thread_id"], "T1")
        self.assertFalse(entry["resolved"])
        self.assertIsNotNone(entry["hash"])

    def test_a_canonical_autoreply_classifies_autoreplied(self):
        for body in (self.CANONICAL_NONE, self.CANONICAL_HIGH_ONLY):
            threads = [_gate_thread(2, "medium", reply_bodies=[body])]
            gh = FakeGh(review_threads=threads)
            entries = review_gate.prior("7", gh)
            self.assertEqual(entries[0]["disposition"], "autoreplied")

    def test_a_later_commit_with_no_reply_classifies_commit_only(self):
        threads = [_gate_thread(3, "low", created="2024-01-01T00:00:00Z")]
        gh = FakeGh(review_threads=threads, commits=["2024-02-01T00:00:00Z"])
        entries = review_gate.prior("7", gh)
        self.assertEqual(entries[0]["disposition"], "commit-only")

    def test_neither_reply_nor_later_commit_classifies_none(self):
        threads = [_gate_thread(4, "low", created="2024-03-01T00:00:00Z")]
        gh = FakeGh(review_threads=threads, commits=["2024-01-01T00:00:00Z"])
        entries = review_gate.prior("7", gh)
        self.assertEqual(entries[0]["disposition"], "none")

    def test_hash_is_none_when_the_body_carries_no_marker(self):
        threads = [_thread(5, author="gate-bot", body="free-form prose")]
        gh = FakeGh(review_threads=threads)
        entries = review_gate.prior("7", gh)
        self.assertIsNone(entries[0]["hash"])

    def test_mutates_nothing(self):
        threads = [_gate_thread(6, "high", reply_bodies=["a reasoned reply"])]
        gh = FakeGh(review_threads=threads)
        review_gate.prior("7", gh)
        self.assertEqual(gh.resolved_thread_ids, [])
        self.assertEqual(gh.reply_posts, [])
        self.assertFalse(threads_from(gh, "T6")["isResolved"])


CLASSIFIER_START = "# The verdict is the LAST line, scanned backwards"
CLASSIFIER_END = '\n          if [[ -n "$state" ]]; then'
CLASSIFIER_INDENT = " " * 10


def _extract_classifier_bash(yml_text):
    """The verdict-classification bash from `copilot-review-gate.yml`: the
    backwards scan and the marker comparisons, dedented to real shell
    source. Stops short of the `gh`-calling `post_status` invocation, which
    the test suite never calls."""
    marker_pos = yml_text.index(CLASSIFIER_START)
    start = yml_text.rfind("\n", 0, marker_pos) + 1
    end = yml_text.index(CLASSIFIER_END, start)
    block = yml_text[start:end]
    lines = []
    for line in block.split("\n"):
        if line.startswith(CLASSIFIER_INDENT):
            lines.append(line[len(CLASSIFIER_INDENT):])
        elif not line.strip():
            lines.append("")
        else:
            raise AssertionError(
                "classifier line under-indented relative to its "
                "10-space block: %r" % line)
    return "\n".join(lines)


def _classify(body, fail_open="false", findings=None, files=None):
    """Run the extracted classifier bash on ``body`` in a real subprocess
    shell, returning ``(state, description, classes)``. ``body`` is written to
    a workspace file and read back with ``$(<file)``, exactly as the workflow
    itself does — never piped, never passed through the environment.
    ``findings`` and ``files`` are written as the reviewer's findings file and
    the pull request's file list; ``classes`` is the parsed
    `shipd-gate-finding-classes.json`, or None where it was not written."""
    script = _extract_classifier_bash(_read_gate_yml())
    with tempfile.TemporaryDirectory() as d:
        body_path = os.path.join(d, "body.md")
        with open(body_path, "w") as fh:
            fh.write(body)
        files_path = os.path.join(d, "files.json")
        with open(files_path, "w") as fh:
            if files is not None:
                json.dump(files, fh)
        if findings is not None:
            with open(os.path.join(
                    d, "shipd-copilot-review-findings.json"), "w") as fh:
                json.dump(findings, fh)
        wrapper = (
            "set -euo pipefail\n"
            'HEAD_SHA=deadbeef\n'
            f'RUNNER_TEMP="{d}"\n'
            f'py_bin="{sys.executable}"\n'
            f'files_file="{files_path}"\n'
            'ungrounded=\n'
            f'body="$(<"{body_path}")"\n'
            + script +
            '\nprintf "STATE=%s\\nDESC=%s\\n" "${state:-}" "${description:-}"\n'
        )
        env = dict(os.environ)
        env["SHIPD_GATE_FAIL_OPEN"] = fail_open
        r = subprocess.run(["bash", "-c", wrapper],
                            capture_output=True, text=True, env=env)
        classes = None
        classes_path = os.path.join(d, "shipd-gate-finding-classes.json")
        if os.path.exists(classes_path):
            with open(classes_path) as fh:
                classes = json.load(fh)
    if r.returncode != 0:
        raise AssertionError(f"classifier script failed: {r.stderr}")
    state = desc = None
    for line in r.stdout.splitlines():
        if line.startswith("STATE="):
            state = line[len("STATE="):]
        elif line.startswith("DESC="):
            desc = line[len("DESC="):]
    return state, desc, classes


class FixRequiredReclassifyTest(unittest.TestCase):
    """A `fix-required` marker greens when the findings file shows nothing
    counted blocks; a `ship-it` marker is never turned into `failure`."""

    FIX = "<!-- shipd-verdict: fix-required -->"
    SHIP = "<!-- shipd-verdict: ship-it -->"
    GREEN = "Copilot code review: ship it (only low or already-there findings)."
    DOCS = [{"filename": "docs/e2e.md",
             "patch": "@@ -0,0 +1,2 @@\n+a\n+b"}]
    SRC = [{"filename": "src/a.py",
            "patch": "@@ -1,2 +1,3 @@\n a\n+b\n c"}]

    @staticmethod
    def _entry(severity, path, line=12, category="security", **extra):
        e = {"severity": severity, "path": path, "start_line": line,
             "end_line": line + 2, "detail": "d"}
        if category is not None:
            e["category"] = category
        e.update(extra)
        return e

    def _run(self, rows, findings, files=None, marker=None):
        body = "## Findings\n\n" + "".join(
            "| %d | %s | x |\n" % (i, r) for i, r in enumerate(rows, 1))
        body += "\n" + (marker or self.FIX) + "\n"
        return _classify(body, findings=findings,
                         files=self.DOCS if files is None else files)

    def test_only_low_findings_green(self):
        state, desc, classes = self._run(
            ["\U0001F7E1 low", "\U0001F7E1 low"],
            [self._entry("low", "src/a.py", 1),
             self._entry("low", "src/a.py", 2)], files=self.SRC)
        self.assertEqual((state, desc), ("success", self.GREEN))
        self.assertTrue(classes["reclassified"])

    def test_high_in_untouched_file_greens_and_is_listed(self):
        state, desc, classes = self._run(
            ["\U0001F534 high"], [self._entry("high", "install.sh")])
        self.assertEqual((state, desc), ("success", self.GREEN))
        self.assertEqual(classes, {"already_there": [0],
                                   "reclassified": True})

    def test_medium_on_changed_line_keeps_failure(self):
        state, _, classes = self._run(
            ["\U0001F7E0 med"],
            [self._entry("low", "src/a.py", 1),
             self._entry("medium", "src/a.py", 2, category="bug")],
            files=self.SRC)
        self.assertEqual(state, "failure")
        self.assertFalse(classes["reclassified"])

    def test_uncategorized_off_diff_finding_keeps_failure(self):
        state, _, _ = self._run(
            ["\U0001F534 high"],
            [self._entry("high", "install.sh", category=None)])
        self.assertEqual(state, "failure")

    def test_contract_finding_in_untouched_file_keeps_failure(self):
        state, _, _ = self._run(
            ["\U0001F534 high"],
            [self._entry("high", "package.json", category="contract")])
        self.assertEqual(state, "failure")

    def test_untouched_caller_keeps_failure(self):
        state, _, _ = self._run(
            ["\U0001F534 high"],
            [self._entry("high", "install.sh", category="untouched-caller")])
        self.assertEqual(state, "failure")

    def test_missing_findings_file_keeps_failure(self):
        state, _, classes = self._run(["\U0001F7E1 low"], None)
        self.assertEqual(state, "failure")
        self.assertIsNone(classes)

    def test_body_rating_more_blocking_findings_keeps_failure(self):
        state, _, _ = self._run(
            ["\U0001F7E1 low", "\U0001F7E0 med"],
            [self._entry("low", "src/a.py", 1)], files=self.SRC)
        self.assertEqual(state, "failure")

    def test_ship_it_is_never_turned_into_failure(self):
        state, _, _ = self._run(
            ["\U0001F534 high"], [self._entry("high", "src/a.py", 1)],
            files=self.SRC, marker=self.SHIP)
        self.assertEqual(state, "success")

    def test_unreadable_diff_classifies_nothing(self):
        state, _, _ = _classify(
            "| 1 | \U0001F534 high | x |\n" + self.FIX + "\n",
            findings=[self._entry("high", "install.sh")], files=[])
        self.assertEqual(state, "failure")


class VerdictBackwardsScanTest(unittest.TestCase):
    """The classifier scans backwards for the last line equal to a verdict
    marker, rather than requiring the literal last non-empty line to be one.
    ``SHIPD_GATE_FAIL_OPEN=false`` makes a parsed verdict's state non-empty
    and an unparsed one empty, so each case's outcome is unambiguous."""

    SHIP_IT = "<!-- shipd-verdict: ship-it -->"
    FIX_REQUIRED = "<!-- shipd-verdict: fix-required -->"

    def test_marker_then_narration_still_parses(self):
        body = (
            "## Findings\n\nNone.\n\n"
            f"{self.SHIP_IT}\n"
            "Writing the findings file to the workspace now...\n"
        )
        state, _, _ = _classify(body)
        self.assertEqual(state, "success")

    def test_marker_quoted_midsentence_no_verdict(self):
        body = (
            f"Per the skill, end with `{self.SHIP_IT}` verbatim.\n"
            "No further verdict is given here.\n"
        )
        state, _, _ = _classify(body)
        self.assertEqual(state, "")

    def test_marker_inside_transcript_line_no_verdict(self):
        body = (
            f"│ echo '{self.SHIP_IT}'\n"
            "That's the end of the transcript.\n"
        )
        state, _, _ = _classify(body)
        self.assertEqual(state, "")

    def test_marker_with_trailing_text_no_verdict(self):
        body = f"{self.SHIP_IT} (all clear)\n"
        state, _, _ = _classify(body)
        self.assertEqual(state, "")

    def test_no_marker_at_all_no_verdict(self):
        body = "Everything checks out from what I can tell.\n"
        state, _, _ = _classify(body)
        self.assertEqual(state, "")

    def test_fix_required_last_with_ship_it_earlier_is_fix_required(self):
        body = (
            f"{self.SHIP_IT}\n\nOn reflection:\n\n{self.FIX_REQUIRED}\n"
        )
        state, _, _ = _classify(body)
        self.assertEqual(state, "failure")

    def test_marker_with_trailing_spaces_parses(self):
        body = f"{self.SHIP_IT}   \n"
        state, _, _ = _classify(body)
        self.assertEqual(state, "success")

    def test_indented_marker_parses(self):
        body = f"    {self.SHIP_IT}\n"
        state, _, _ = _classify(body)
        self.assertEqual(state, "success")


class GateInstructionPinningTest(unittest.TestCase):
    """The reviewer's instructions are pinned by overwriting the checkout's
    own `$skill_path` with the base ref's copy — materializing it elsewhere
    and asking the reviewer to prefer it leaves the pinning advisory, since
    the CLI's own skill discovery would still find the live, reviewed copy."""

    def test_base_ref_copy_overwrites_the_checkout_skill_path(self):
        text = _read_gate_yml()
        # Isolate the base-ref materialization block, between the
        # `base_commit` resolution and the CLI invocation.
        start = text.index('base_commit="$(git rev-parse')
        end = text.index("copilot -p ", start)
        block = text[start:end]
        self.assertRegex(
            block, r'>\s*"\$skill_path"',
            "the base ref's skill content is never written over $skill_path "
            "in the checkout")

    def test_reviewer_invocation_carries_add_dir(self):
        text = _read_gate_yml()
        idx = text.index("copilot -p ")
        # The invocation may wrap across lines; scan a bounded window after
        # it for the flag.
        window = text[idx:idx + 400]
        self.assertIn("--add-dir", window)


class FastPassEligibleTest(unittest.TestCase):
    """Tests for the `fast_pass_eligible` predicate that determines whether
    a pull request is eligible for automatic merging without human review."""

    def test_eligible_review(self):
        """An eligible review has: completed location, pass verdict, every
        spec_coverage state met, and variable true."""
        review = _review(
            verdict="pass",
            change={"slug": "test-change", "location": "completed", "dir": ".shipd/completed/2026-01-01-test-change"},
            spec_coverage=[
                {"scenario": "WHEN x THEN y", "state": "met"},
                {"scenario": "WHEN a THEN b", "state": "met"}
            ]
        )
        self.assertTrue(review_gate.fast_pass_eligible(review))

    def test_cant_tell_state(self):
        """A review with cant-tell state is ineligible."""
        review = _review(
            verdict="pass",
            change={"slug": "test-change", "location": "completed", "dir": ".shipd/completed/2026-01-01-test-change"},
            spec_coverage=[
                {"scenario": "WHEN x THEN y", "state": "met"},
                {"scenario": "WHEN a THEN b", "state": "cant-tell"}
            ]
        )
        self.assertFalse(review_gate.fast_pass_eligible(review))

    def test_unmet_state(self):
        """A review with unmet state is ineligible."""
        review = _review(
            verdict="pass",
            change={"slug": "test-change", "location": "completed", "dir": ".shipd/completed/2026-01-01-test-change"},
            spec_coverage=[
                {"scenario": "WHEN x THEN y", "state": "met"},
                {"scenario": "WHEN a THEN b", "state": "unmet"}
            ]
        )
        self.assertFalse(review_gate.fast_pass_eligible(review))

    def test_planned_location(self):
        """A review with planned location is ineligible."""
        review = _review(
            verdict="pass",
            change={"slug": "test-change", "location": "planned", "dir": ".shipd/planned/test-change"},
            spec_coverage=[
                {"scenario": "WHEN x THEN y", "state": "met"}
            ]
        )
        self.assertFalse(review_gate.fast_pass_eligible(review))

    def test_empty_spec_coverage(self):
        """A review with empty spec_coverage is ineligible."""
        review = _review(
            verdict="pass",
            change={"slug": "test-change", "location": "completed", "dir": ".shipd/completed/2026-01-01-test-change"},
            spec_coverage=[]
        )
        self.assertFalse(review_gate.fast_pass_eligible(review))

    def test_absent_change_member(self):
        """A review without a change member is ineligible."""
        review = _review(
            verdict="pass",
            spec_coverage=[
                {"scenario": "WHEN x THEN y", "state": "met"}
            ]
        )
        self.assertFalse(review_gate.fast_pass_eligible(review))

    def test_changes_requested_verdict_none_disposition(self):
        """A review with changes-requested verdict under none disposition is
        ineligible — the predicate reads the review's own `verdict`, never the
        disposition-mapped status state, so `status_state`'s `success` under
        `none` never fast-passes a review that itself requested changes."""
        review = _review(
            verdict="changes-requested",
            disposition="none",
            change={"slug": "test-change", "location": "completed", "dir": ".shipd/completed/2026-01-01-test-change"},
            spec_coverage=[
                {"scenario": "WHEN x THEN y", "state": "met"}
            ]
        )
        self.assertFalse(review_gate.fast_pass_eligible(review))

    def test_variable_read_exits_non_zero(self):
        """The variable read is not part of the pure predicate — it is
        `post()`'s job. A review that is otherwise fully eligible by every
        predicate-checked field stays predicate-eligible regardless of the
        variable; `post()` is what arms nothing when the variable read fails."""
        review = _review(
            verdict="pass",
            change={"slug": "test-change", "location": "completed", "dir": ".shipd/completed/2026-01-01-test-change"},
            spec_coverage=[
                {"scenario": "WHEN x THEN y", "state": "met"}
            ]
        )
        self.assertTrue(review_gate.fast_pass_eligible(review))
        gh = FakeGh()  # variable_get_enabled defaults to False
        review_gate.post("7", review, gh)
        merge_calls = [call for call in gh.calls
                      if len(call[0]) > 2 and call[0][:3] == ["pr", "merge", "7"]]
        self.assertEqual(merge_calls, [])
        self.assertIn("not armed", gh.summary_body())


class FastPassPostTest(unittest.TestCase):
    """Tests for fast-pass auto-merge in the post function."""

    def test_eligible_review_runs_variable_get_and_merge(self):
        """An eligible review with SHIPD_FAST_PASS enabled runs variable get
        and pr merge --auto, with status set before merge. The summary comment
        records that fast-pass is armed."""
        gh = FakeGh(variable_get_enabled=True)
        review = _review(
            verdict="pass",
            change={"slug": "test-change", "location": "completed", "dir": ".shipd/completed/2026-01-01-test-change"},
            spec_coverage=[
                {"scenario": "WHEN x THEN y", "state": "met"}
            ]
        )
        review_gate.post(7, review, gh)

        # Assert that variable get was called
        var_get_calls = [call for call in gh.calls if call[0][:3] == ["variable", "get", "SHIPD_FAST_PASS"]]
        self.assertEqual(len(var_get_calls), 1, "variable get SHIPD_FAST_PASS should be called exactly once")

        # Assert that merge was called
        merge_calls = [call for call in gh.calls if len(call[0]) > 2 and call[0][:3] == ["pr", "merge", "7"] and "--auto" in call[0]]
        self.assertEqual(len(merge_calls), 1, "pr merge --auto should be called exactly once")

        # Assert that status was set before the merge call (by checking call order)
        status_calls = [i for i, call in enumerate(gh.calls) if "/statuses/" in str(call[0])]
        merge_call_indices = [i for i, call in enumerate(gh.calls) if len(call[0]) > 2 and call[0][:3] == ["pr", "merge", "7"]]
        if status_calls and merge_call_indices:
            self.assertTrue(max(status_calls) < min(merge_call_indices),
                          "status should be set before merge is called")

        # Assert that the summary comment records that fast-pass is armed
        summary_body = gh.summary_body()
        self.assertIsNotNone(summary_body, "summary comment should be created")
        self.assertIn("Fast-pass", summary_body, "summary should mention fast-pass")
        self.assertIn("armed", summary_body, "summary should state that fast-pass is armed")

    def test_ineligible_review_no_merge_call(self):
        """An ineligible review (changes-requested verdict) runs no merge call
        and the summary comment names the unmet condition."""
        gh = FakeGh(variable_get_enabled=True)
        review = _review(
            verdict="changes-requested",
            findings=[{"id": "f1", "severity": "medium",
                       "locations": ["z.py:1"], "what": "boom", "why": "w",
                       "fix": "x"}],
            change={"slug": "test-change", "location": "completed", "dir": ".shipd/completed/2026-01-01-test-change"},
            spec_coverage=[
                {"scenario": "WHEN x THEN y", "state": "met"}
            ]
        )
        review_gate.post(7, review, gh)

        # Assert that no merge call was made
        merge_calls = [call for call in gh.calls if len(call[0]) > 2 and call[0][:3] == ["pr", "merge", "7"]]
        self.assertEqual(len(merge_calls), 0, "no merge call should be made for ineligible review")

        # Assert that the summary comment names the unmet condition
        summary_body = gh.summary_body()
        self.assertIsNotNone(summary_body, "summary comment should be created")
        self.assertIn("Fast-pass", summary_body, "summary should mention fast-pass")
        self.assertIn("not armed", summary_body, "summary should state that fast-pass is not armed")
        self.assertIn("verdict", summary_body, "summary should mention the verdict condition")

    def test_merge_call_exit_non_zero(self):
        """When the merge call exits non-zero, post() does not raise. The posted
        status stands unchanged. The summary comment reflects that fast-pass
        did not arm due to the merge failure."""
        gh = FakeGh(variable_get_enabled=True, merge_call_fails=True)
        review = _review(
            verdict="pass",
            change={"slug": "test-change", "location": "completed", "dir": ".shipd/completed/2026-01-01-test-change"},
            spec_coverage=[
                {"scenario": "WHEN x THEN y", "state": "met"}
            ]
        )

        # This should not raise an exception
        result = review_gate.post(7, review, gh)

        # Assert that the merge was attempted
        merge_calls = [call for call in gh.calls if len(call[0]) > 2 and call[0][:3] == ["pr", "merge", "7"]]
        self.assertEqual(len(merge_calls), 1, "merge should be attempted")

        # Assert that the returned state is unchanged (not affected by the merge failure)
        self.assertEqual(result["state"], "success", "status should be success for pass verdict")

        # Assert that the summary comment reflects the merge failure
        summary_body = gh.summary_body()
        self.assertIsNotNone(summary_body, "summary comment should be created")
        self.assertIn("Fast-pass", summary_body, "summary should mention fast-pass")
        self.assertIn("not armed", summary_body, "summary should state that fast-pass is not armed")
        self.assertIn("merge", summary_body, "summary should mention merge failure")


class GateTemplateDifftPinTest(unittest.TestCase):
    """The gate template's difftastic download names a pinned release
    version rather than the unversioned `releases/latest/download/` asset
    name, which difftastic stopped publishing after 0.65.0."""

    def test_names_a_pinned_version_not_latest(self):
        text = _read_gate_yml()
        self.assertNotIn(
            "releases/latest/download/", text,
            "the gate template still names the unversioned asset")
        self.assertIn(
            semdiff.DIFFT_VERSION, text,
            "the gate template does not name the pinned difftastic version")

    def test_the_ci_workflow_pins_the_same_version(self):
        """The third pin. `DIFFT_VERSION` binds the engine's installer and,
        above, the gate template — but CI carries its own literal. Without
        this, bumping the constant leaves CI installing the previous release
        with nothing to announce it, and the engine reads difftastic's JSON
        under `DFT_UNSTABLE=yes`, whose shape that release is free to change.
        """
        repo_root = os.path.normpath(
            os.path.join(PLUGIN_S_ROOT, "..", ".."))
        path = os.path.join(repo_root, ".github", "workflows", "ci.yml")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        self.assertNotIn(
            "releases/latest/download/", text,
            "the ci workflow names the unversioned asset")
        self.assertIn(
            semdiff.DIFFT_VERSION, text,
            "the ci workflow does not pin the same difftastic version as "
            "the engine's DIFFT_VERSION")


class MultiLocationFindingTest(unittest.TestCase):
    """A finding with multiple `locations` names every site where the defect
    recurs. Each anchorable location gets its own inline comment with a shared
    finding hash that includes the location index. Suggestions attach only to
    the locations[0] comment."""

    def test_two_anchorable_locations_post_one_inline_comment(self):
        """Two locations, both in diff, post one comment naming the other."""
        finding = _finding(locations=["a.py:5", "a.py:3"])
        gh = _post_finding(finding)
        comments = _inline_comments(gh)
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0]["path"], "a.py")
        self.assertEqual(comments[0]["line"], 5)
        body = comments[0]["body"]
        self.assertIn("boom", body)
        self.assertIn("Also recurs at: a.py:3", body)
        self.assertEqual(review_gate._extract_finding_hash(body),
                         review_gate._finding_hash("a.py", "boom"))

    def test_two_sites_in_one_file_post_one_comment(self):
        """The 2026-11-21 case: one file, two sites, one comment."""
        finding = _finding(locations=["a.py:2", "a.py:4"], severity="medium")
        gh = _post_finding(finding)
        comments = _inline_comments(gh)
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0]["line"], 2)
        self.assertIn("Also recurs at: a.py:4", comments[0]["body"])

    def test_one_anchorable_one_off_diff_location_posts_one_comment(self):
        """Mixed anchorable/off-diff locations post only the anchorable one."""
        finding = _finding(locations=["a.py:5", "a.py:99"])
        gh = _post_finding(finding)
        comments = _inline_comments(gh)
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0]["path"], "a.py")
        self.assertEqual(comments[0]["line"], 5)
        # Not folded into "Additional findings"
        body = gh.summary_body()
        self.assertNotIn("Additional findings", body)

    def test_all_off_diff_locations_folded_whole(self):
        """All locations off-diff, folded into summary."""
        finding = _finding(locations=["z.py:99", "z.py:88"])
        gh = _post_finding(finding)
        comments = _inline_comments(gh)
        self.assertEqual(len(comments), 0)
        body = gh.summary_body()
        self.assertIn("Additional findings", body)

    def test_folded_finding_names_every_location(self):
        """A folded multi-location finding names every location."""
        finding = _finding(locations=["z.py:99", "z.py:88", "z.py:77"])
        gh = _post_finding(finding)
        self.assertEqual(len(_inline_comments(gh)), 0)
        body = gh.summary_body()
        self.assertIn("Additional findings", body)
        self.assertIn("- **z.py:99** [", body)
        self.assertIn("  - Also recurs at: z.py:88, z.py:77", body)
        self.assertIn("z.py:99 (+2 more)", body)

    def test_folded_already_there_finding_names_every_location(self):
        finding = dict(_finding(locations=["z.py:99", "z.py:88"]),
                       already_there=True, category="bug")
        gh = _post_finding(finding)
        body = gh.summary_body()
        self.assertIn("- **z.py:99** [", body)
        self.assertIn("  - Also recurs at: z.py:88", body)

    def test_suggestion_only_on_locations_zero_comment(self):
        """The one comment anchors at locations[0] and carries the suggestion."""
        finding = _finding(
            locations=["a.py:5", "a.py:3"],
            suggestion={"confident": True, "start_line": 5, "end_line": 5,
                       "lines": ["    return None"]})
        gh = _post_finding(finding)
        comments = _inline_comments(gh)
        self.assertEqual(len(comments), 1)
        self.assertIn(SUGGESTION_FENCE, comments[0]["body"])

    def test_off_diff_first_location_anchors_next_site(self):
        finding = _finding(
            locations=["a.py:99", "a.py:5"],
            suggestion={"confident": True, "start_line": 5, "end_line": 5,
                       "lines": ["    return None"]})
        gh = _post_finding(finding)
        comments = _inline_comments(gh)
        self.assertEqual(len(comments), 1)
        self.assertEqual((comments[0]["path"], comments[0]["line"]), ("a.py", 5))
        body = comments[0]["body"]
        self.assertNotIn(SUGGESTION_FENCE, body)
        self.assertIn("Also recurs at: a.py:99", body)
        self.assertEqual(review_gate._extract_finding_hash(body),
                         review_gate._finding_hash("a.py", "boom"))

    def test_summary_shows_plus_n_more_for_multi_location(self):
        """Summary table and folded findings show locations[0] + (+N more)."""
        findings = [
            _finding(locations=["a.py:5", "a.py:3", "a.py:4"]),
            _finding(locations=["x.py:1"], what="single"),
        ]
        gh = FakeGh(files=[{"filename": "a.py", "patch": PATCH_A}])
        review_gate.post("7", _review(findings=findings), gh)
        body = gh.summary_body()
        # Multi-location finding should show "(+2 more)"
        self.assertIn("(+2 more)", body)
        # Single-location finding should not
        self.assertNotIn("single(+", body)


class RoomImportTest(unittest.TestCase):
    """`review_gate.py` imports `room_schema` from the room skill's scripts
    directory and nothing beyond the standard library otherwise."""

    def _source(self):
        with open(os.path.join(SCRIPTS, "review_gate.py")) as fh:
            return fh.read()

    def test_inserts_room_scripts_on_sys_path(self):
        import ast
        tree = ast.parse(self._source())
        self.assertTrue(any(
            isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "ROOM_SCRIPTS"
                    for t in node.targets)
            for node in tree.body), "no module-level ROOM_SCRIPTS")
        self.assertEqual(
            os.path.normpath(review_gate.ROOM_SCRIPTS), ROOM_SCRIPTS)
        self.assertIn(ROOM_SCRIPTS, [os.path.normpath(p) for p in sys.path])
        self.assertIn("sys.path.insert(0, ROOM_SCRIPTS)", self._source())

    def test_imports_room_schema_and_stdlib_only(self):
        import ast
        tree = ast.parse(self._source())
        top = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                top.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                top.add(node.module.split(".")[0])
        self.assertIn("room_schema", top)
        self.assertTrue(any(
            isinstance(node, ast.Import)
            and any(a.name == "room_schema" for a in node.names)
            for node in tree.body), "room_schema not imported at module scope")
        # ``room_claim`` is imported lazily, only for a room claim fence;
        # ``room`` lazily, for the acting login and the same-account match.
        outside = sorted(
            name for name in top - {"room_schema", "room_claim", "room"}
            if name not in sys.stdlib_module_names)
        self.assertEqual(outside, [])
        self.assertIs(review_gate.room_schema, room_schema)


ROOM = {"context": "o/r#7", "agent": "semantic-review"}
PLUGIN_MANIFEST = os.path.join(PLUGIN_S_ROOT, ".claude-plugin", "plugin.json")


def _manifest_version():
    with open(PLUGIN_MANIFEST, encoding="utf-8") as fh:
        return json.load(fh)["version"]


class RoomSummaryTest(unittest.TestCase):
    """With a ``room``, the summary carries only the gate's Agent Card
    directly above the footer block (no Message, so it is not a task);
    without one it is unchanged."""

    FILES = [{"filename": "a.py", "patch": PATCH_A,
              "additions": 12, "deletions": 3}]
    FINDING = {"id": "f1", "severity": "high", "locations": ["z.py:1"],
               "what": "boom", "why": "w", "fix": "x"}

    def _lines(self, review, unanchored=(), **kw):
        body = review_gate.render_summary(review, list(unanchored), **kw)
        return body.rstrip("\n").split("\n")

    def test_markers_sit_between_body_and_footer(self):
        lines = self._lines(_review(verdict="pass"), files=self.FILES,
                            room=ROOM)
        self.assertEqual(lines[0], MARKER)
        self.assertEqual([ln for ln in lines[1:] if ln.strip()][0],
                         review_gate.BRAND_LINE)
        self.assertEqual(lines[-1], "Reviewed 1 file, +12 -3 lines.")
        self.assertEqual(lines[-2], "")
        self.assertTrue(lines[-3].startswith("<!-- shipd-room-card "))

    def test_without_files_the_markers_close_the_body(self):
        lines = self._lines(_review(verdict="pass"), room=ROOM)
        self.assertTrue(lines[-1].startswith("<!-- shipd-room-card "))
        self.assertEqual(lines[-2], "")

    def test_card_parses_back(self):
        lines = self._lines(_review(verdict="pass"), files=self.FILES,
                            room=ROOM)
        card = room_schema.parse_comment(lines[-3])
        self.assertIsInstance(card, room_schema.AgentCard)
        self.assertEqual(card.name, "semantic-review")
        self.assertEqual(card.skills, ("semantic-review",))
        self.assertEqual(card.description, "shipd semantic-review gate")
        self.assertEqual(card.version, _manifest_version())

    def test_summary_parses_to_one_card_and_no_message(self):
        body = review_gate.render_summary(
            _review(verdict="pass"), [], files=self.FILES, room=ROOM)
        parsed = room_schema.parse_comments(body)
        self.assertEqual(len(parsed), 1)
        self.assertIsInstance(parsed[0], room_schema.AgentCard)
        self.assertNotIn("<!-- shipd-room ", body)

    def test_without_room_no_room_text(self):
        body = review_gate.render_summary(
            _review(verdict="changes-requested", findings=[self.FINDING]),
            [self.FINDING], files=self.FILES)
        self.assertNotIn("shipd-room", body)


class RoomFindingTest(unittest.TestCase):
    """With a ``room``, an anchored inline body carries one Message line that
    opens an ``input-required`` `review-finding` task, placed above the blank
    line before the closing finding marker; without one it is unchanged."""

    def _finding(self, sev="high", locations=("a.py:5",)):
        return {"locations": list(locations), "severity": sev,
                "what": "boom", "why": "w", "fix": "x"}

    def _data(self, msg):
        data = [p for p in msg.parts if p.get("kind") == "data"]
        self.assertEqual(len(data), 1)
        return data[0]["data"]

    def test_body_keeps_its_frame_around_the_room_line(self):
        for sev in ("high", "medium", "low"):
            with self.subTest(severity=sev):
                f = self._finding(sev)
                plain = review_gate._inline_body(f)
                body = review_gate._inline_body(f, room=ROOM)
                self.assertEqual(review_gate.parse_severity(body), sev)
                self.assertEqual(review_gate._parse_what(body),
                                 review_gate._parse_what(plain))
                digest = review_gate._extract_finding_hash(body)
                self.assertEqual(digest,
                                 review_gate._extract_finding_hash(plain))
                lines = body.split("\n")
                self.assertRegex(lines[-1],
                                 r"^<!-- shipd-finding [0-9a-f]{12} -->$")
                self.assertEqual(lines[-2], "")
                msg = room_schema.parse_comment(lines[-3])
                self.assertIsInstance(msg, room_schema.Message)
                self.assertEqual(msg.role, "agent")
                self.assertEqual(msg.agent, "semantic-review")
                self.assertEqual(msg.context_id, "o/r#7")
                self.assertIsNone(msg.task_id)
                self.assertEqual(msg.state, "input-required")
                self.assertIsNone(msg.to)
                self.assertEqual(msg.skill, "review-finding")
                self.assertEqual(msg.round, 1)
                self.assertEqual(msg.text, "boom")
                self.assertEqual(self._data(msg), {
                    "severity": sev, "path": "a.py", "line": 5,
                    "hash": digest, "why": "w", "fix": "x",
                    "locations": ["a.py:5"]})

    def test_suggestion_fence_precedes_the_room_line(self):
        body = review_gate._inline_body(
            self._finding(), (5, 5, ["    return None"]), room=ROOM)
        self.assertLess(body.index("```suggestion"),
                        body.index("<!-- shipd-room "))
        self.assertLess(body.index("<!-- shipd-room "),
                        body.index("<!-- shipd-finding "))

    def test_second_location_carries_its_own_site(self):
        f = self._finding(locations=("a.py:5", "b.py:9"))
        body = review_gate._inline_body(f, location_index=1, room=ROOM)
        msg = room_schema.parse_comment(body.split("\n")[-3])
        data = self._data(msg)
        self.assertEqual(data["path"], "b.py")
        self.assertEqual(data["line"], 9)
        self.assertEqual(data["locations"], ["a.py:5", "b.py:9"])
        self.assertEqual(data["hash"],
                         review_gate._extract_finding_hash(body))

    def test_task_id_is_the_inline_comment_id(self):
        m1 = room_schema.parse_comment(
            review_gate._inline_body(self._finding("high"), room=ROOM)
            .split("\n")[-3])
        m2 = room_schema.parse_comment(
            review_gate._inline_body(self._finding("low"), room=ROOM)
            .split("\n")[-3])
        tasks = room_schema.build_tasks([(101, m1), (102, m2)])
        self.assertEqual([t.id for t in tasks], [101, 102])
        for task in tasks:
            self.assertEqual(task.opener, "semantic-review")
            self.assertEqual(task.state, "input-required")
            self.assertEqual(task.skill, "review-finding")

    def test_without_room_no_room_text(self):
        self.assertNotIn("shipd-room",
                         review_gate._inline_body(self._finding()))


CARD_PREFIX = "<!-- shipd-room-card "
MESSAGE_PREFIX = "<!-- shipd-room {"


class RoomPostTest(unittest.TestCase):
    """`post` passes the room to every summary upsert and every review POST,
    so the final summary and each anchored inline comment carry markers."""

    FILES = [{"filename": "a.py", "patch": PATCH_A}]

    def _findings(self):
        return [
            {"id": "f1", "severity": "high", "locations": ["a.py:2"],
             "what": "first", "why": "w", "fix": "x"},
            {"id": "f2", "severity": "medium", "locations": ["a.py:4"],
             "what": "second", "why": "w", "fix": "x"},
            {"id": "f3", "severity": "low", "locations": ["b.py:99"],
             "what": "third", "why": "w", "fix": "x"},
        ]

    def _assert_summary_markers(self, body):
        self.assertEqual(body.count(CARD_PREFIX), 1)
        self.assertEqual(body.count(MESSAGE_PREFIX), 0)
        parsed = room_schema.parse_comments(body)
        self.assertEqual(len(parsed), 1)
        self.assertIsInstance(parsed[0], room_schema.AgentCard)

    def test_pass_review_summary_carries_card_only(self):
        gh = FakeGh(files=self.FILES)
        review_gate.post("7", _review(verdict="pass"), gh)
        self._assert_summary_markers(gh.summary_body())

    def test_anchored_findings_each_open_one_task(self):
        gh = FakeGh(files=self.FILES)
        review_gate.post(
            "7", _review(verdict="changes-requested",
                         findings=self._findings()), gh)
        self.assertEqual(len(gh.review_posts), 1)
        review = gh.review_posts[0]
        self.assertEqual(len(review["comments"]), 2)
        for comment in review["comments"]:
            self.assertEqual(comment["body"].count(MESSAGE_PREFIX), 1)
        self.assertNotIn("shipd-room", review["body"])
        self._assert_summary_markers(gh.summary_body())
        self.assertNotIn("third", "".join(
            c["body"] for c in review["comments"]))

    def test_multi_location_finding_opens_one_task(self):
        gh = FakeGh(files=self.FILES)
        f = {"id": "f1", "severity": "high", "locations": ["a.py:2", "a.py:4"],
             "what": "dup", "why": "w", "fix": "x"}
        review_gate.post(
            "7", _review(verdict="changes-requested", findings=[f]), gh,
            room_agent="author")
        comments = gh.review_posts[0]["comments"]
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0]["body"].count("<!-- shipd-room "), 1)

    def test_rejected_review_keeps_summary_markers(self):
        gh = FakeGh(files=self.FILES, review_fail_times=1)
        review_gate.post(
            "7", _review(verdict="changes-requested",
                         findings=self._findings()), gh)
        self._assert_summary_markers(gh.summary_body())
        self.assertEqual(len(gh.review_posts), 2)
        self.assertEqual(gh.review_posts[1]["comments"], [])
        self.assertNotIn("shipd-room", json.dumps(gh.review_posts[1]))

    def test_repost_patches_in_place_and_keeps_markers(self):
        gh = FakeGh(files=self.FILES)
        review_gate.post("7", _review(verdict="pass"), gh)
        review_gate.post("7", _review(verdict="pass"), gh)
        self.assertEqual(len(gh.marker_comments()), 1)
        self.assertTrue(gh.comment_patch_calls())
        self._assert_summary_markers(gh.summary_body())

    def test_summary_is_a_card_not_a_task_in_room_parse(self):
        import room
        gh = FakeGh(files=self.FILES)
        review_gate.post(
            "7", _review(verdict="changes-requested",
                         findings=self._findings()), gh)
        inline = []
        for n, comment in enumerate(gh.review_posts[0]["comments"]):
            inline.append({"id": 2000 + n, "body": comment["body"],
                           "_room_endpoint": "review"})
        summary = dict(gh.marker_comments()[-1])
        summary.setdefault("id", 1000)
        cards, tasks, _raw = room._parse_room([summary] + inline)
        self.assertEqual([c.name for c in cards], ["semantic-review"])
        self.assertEqual(len(tasks), len(inline))
        self.assertEqual({t.id for t in tasks},
                         {c["id"] for c in inline})


class WorkflowReadGh(FakeGh):
    """``FakeGh`` that also answers the gate-workflow contents read: ``rc 0``
    (present), or the ``(rc, stderr)`` pair given as ``contents_fail``."""

    def __init__(self, *, contents_fail=None, **kwargs):
        super().__init__(**kwargs)
        self.contents_fail = contents_fail

    def __call__(self, args, input=None):
        args = list(args)
        if (args[:1] == ["api"] and len(args) > 1
                and "/contents/.github/workflows/copilot-review-gate.yml"
                in args[1]):
            self.calls.append((args, input))
            if self.contents_fail is None:
                return 0, "{}", ""
            return 1, "", self.contents_fail
        return super().__call__(args, input)

    def contents_reads(self):
        return [a for a, _i in self.calls
                if a[:1] == ["api"] and "/contents/" in a[1]]

    def status_calls(self):
        return [a for a, _i in self.calls if "/statuses/" in str(a)]

    def merge_calls(self):
        return [a for a, _i in self.calls if a[:2] == ["pr", "merge"]]


NOT_FOUND = "gh: Not Found (HTTP 404)"
FORBIDDEN = "gh: Forbidden (HTTP 403)"


class RoomReviewerPostTest(unittest.TestCase):
    """gate-poster-room-mode: ``--status``, ``--room-agent``, ``--room-to``."""

    FILES = [{"filename": "a.py", "patch": PATCH_A}]

    def _red(self):
        return _review(verdict="changes-requested", findings=[
            {"id": "f1", "severity": "high", "locations": ["a.py:2"],
             "what": "first", "why": "w", "fix": "x"},
            {"id": "f2", "severity": "medium", "locations": ["b.py:99"],
             "what": "second", "why": "w", "fix": "x"}])

    def _gh(self, **kwargs):
        kwargs.setdefault("files", self.FILES)
        return WorkflowReadGh(**kwargs)

    def _eligible(self):
        return _review(
            verdict="pass",
            change={"slug": "c", "location": "completed",
                    "dir": ".shipd/completed/2026-01-01-c"},
            spec_coverage=[{"scenario": "WHEN x THEN y", "state": "met"}])

    def _post(self, gh, review, **kwargs):
        lines = []
        result = review_gate.post("7", review, gh, out=lines.append, **kwargs)
        return result, lines

    def test_auto_with_the_gate_present_sets_no_status(self):
        gh = self._gh(variable_get_enabled=True)
        result, lines = self._post(gh, self._eligible(), status="auto")
        self.assertEqual(len(gh.contents_reads()), 1)
        self.assertIn("ref=base456", gh.contents_reads()[0][1])
        self.assertEqual(gh.status_calls(), [])
        self.assertEqual(gh.merge_calls(), [])
        self.assertNotIn("**Fast-pass:**", gh.summary_body())
        self.assertIn("semantic-review status: not set (gate workflow "
                      "present)", lines)
        self.assertEqual(gh.review_posts[-1]["event"], "APPROVE")
        self.assertEqual(result["review_event"], "APPROVE")

    def test_auto_with_the_gate_absent_sets_the_status(self):
        gh = self._gh(contents_fail=NOT_FOUND)
        self._post(gh, self._red(), status="auto")
        self.assertEqual(gh.posted_status["state"], "failure")
        self.assertEqual(gh.review_posts[-1]["event"], "REQUEST_CHANGES")

    def test_auto_with_an_unreadable_path_sets_no_status_and_warns(self):
        gh = self._gh(contents_fail=FORBIDDEN)
        _result, lines = self._post(gh, self._red(), status="auto")
        self.assertEqual(gh.status_calls(), [])
        warnings = [ln for ln in lines if "403" in ln or "unreadable" in ln]
        self.assertEqual(len(warnings), 2, lines)  # warning + status line
        self.assertEqual(sum("warning" in ln for ln in lines), 1, lines)

    def test_off_never_reads_the_workflow_path(self):
        gh = self._gh(variable_get_enabled=True)
        _result, lines = self._post(gh, self._red(), status="off")
        self.assertEqual(gh.contents_reads(), [])
        self.assertEqual(gh.status_calls(), [])
        self.assertEqual(gh.merge_calls(), [])
        self.assertIn("semantic-review status: not set (--status off)", lines)
        self.assertEqual(gh.review_posts[-1]["event"], "REQUEST_CHANGES")

    def test_room_flags_address_the_finding_task(self):
        import room
        gh = self._gh()
        self._post(gh, self._red(), room_agent="reviewer-b",
                   room_to="author-a")
        comments = gh.review_posts[0]["comments"]
        self.assertEqual(len(comments), 1)
        entries = [(101, room_schema.parse_comments(comments[0]["body"])[0])]
        message = entries[0][1]
        self.assertEqual(message.agent, "reviewer-b")
        self.assertEqual(message.metadata.get("to"), "author-a")
        self.assertEqual(message.skill, "review-finding")
        self.assertEqual(message.state, "input-required")
        cards = [m for m in room_schema.parse_comments(gh.summary_body())
                 if isinstance(m, room_schema.AgentCard)]
        self.assertEqual([c.name for c in cards], ["semantic-review"])
        tasks = room_schema.build_tasks(entries)
        skills = ("review-finding",)
        self.assertEqual(
            [t.id for t in room.actionable_tasks(tasks, "author-a", skills)],
            [101])
        self.assertEqual(
            room.actionable_tasks(tasks, "reviewer-b", skills), [])

    def test_the_room_review_body_carries_the_full_summary(self):
        gh = self._gh()
        self._post(gh, self._red(), room_agent="reviewer-b")
        body = gh.review_posts[0]["body"]
        self.assertEqual(
            body.splitlines()[0],
            "### \u2615 shipd \u00b7 reviewer-b \u00b7 reviewer "
            "(for @mikkel)")
        self.assertEqual(body.splitlines()[1], "")
        self.assertIn(review_gate.BRAND_LINE, body)
        self.assertIn("## Findings: \u274c Fix required", body)
        self.assertIn("| 1 | ", body)
        self.assertIn("### Additional findings", body)
        self.assertIn("Reviewed ", body)
        self.assertNotIn("<!-- shipd-semantic-review", body)
        self.assertNotIn("Earlier reviews", body)

    def test_a_rejected_inline_review_retries_with_the_folded_summary(self):
        gh = self._gh(review_fail_times=1)
        self._post(gh, self._red(), room_agent="reviewer-b")
        retry = gh.review_posts[1]
        self.assertEqual(retry["comments"], [])
        self.assertIn("| 2 | ", retry["body"])
        self.assertNotIn("<!-- shipd-semantic-review", retry["body"])

    def test_a_re_review_edits_one_summary_and_adds_a_full_review(self):
        gh = self._gh()
        gh.head_sha = "a" * 40
        self._post(gh, self._red(), room_agent="reviewer-b")
        gh.head_sha = "b" * 40
        self._post(gh, _review(verdict="pass"), room_agent="reviewer-b")
        self.assertEqual(len(gh.marker_comments()), 1)
        summary = gh.summary_body()
        self.assertIn("Earlier reviews", summary)
        self.assertIn("`aaaaaaa`", summary)
        self.assertEqual(len(gh.review_posts), 2)
        second = gh.review_posts[1]["body"]
        self.assertIn("## Findings: \u2705 Ship it", second)
        self.assertNotIn("Earlier reviews", second)

    def test_room_to_alone_is_refused(self):
        gh = self._gh()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "r.json")
        with open(path, "w") as handle:
            json.dump(_review(), handle)
        with mock.patch("sys.stderr"), self.assertRaises(SystemExit) as ctx:
            review_gate.main(["post", "7", "--from", path,
                              "--room-to", "author-a"], gh=gh)
        self.assertEqual(ctx.exception.code, 2)
        self.assertEqual(gh.calls, [])


class ClaimGh:
    """The poster's ``gh`` seam over a ``FakeGh`` plus a ``FakeClaimStore``:
    claim, ref and status calls go to the store, every other call to the
    gate's own fake. ``after_summary`` runs once after the first summary
    comment write."""

    def __init__(self, gate, store, after_summary=None):
        self.gate = gate
        self.store = store
        self.after_summary = after_summary

    def __call__(self, args, input=None):
        args = list(args)
        if (args[:1] == ["api"] and self.store.handles(args)
                and "/statuses/" not in " ".join(args[1:])
                or "/statuses/" in " ".join(args)
                and "room-review/" in (input or "")):
            return self.store(args, input)
        result = self.gate(args, input)
        if (self.after_summary is not None and "POST" in args
                and any("/issues/" in a for a in args)):
            hook, self.after_summary = self.after_summary, None
            hook()
        return result


def claim_done_ref(store):
    return next(r for r in store.refs if r.endswith("/done")) \
        if any(r.endswith("/done") for r in store.refs) else "no-done-ref"


class PosterClaimFenceTest(unittest.TestCase):
    """gate-poster-room-claim-fence"""

    FILES = [{"filename": "a.py", "patch": PATCH_A}]
    AGENT = "rev-b"

    def setUp(self):
        self.store = FakeClaimStore("o/r")
        self.gate = WorkflowReadGh(files=self.FILES)
        self.head = self.gate.head_sha
        self.gh = ClaimGh(self.gate, self.store)
        patcher = mock.patch.dict(os.environ, {}, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop(room_claim.CLAIM_ENV, None)

    def _claim(self):
        kind, claim = room_claim.acquire(
            self.store, "o/r", 7, self.AGENT, self.head, "holder-1")
        self.assertEqual(kind, "won")
        os.environ[room_claim.CLAIM_ENV] = claim.to_env()
        return claim

    def _post(self, **kwargs):
        lines = []
        result = review_gate.post("7", _review(verdict="pass"), self.gh,
                                  out=lines.append, room_agent=self.AGENT,
                                  **kwargs)
        return result, lines

    def _assert_nothing_posted(self):
        self.assertIsNone(self.gate.summary_body())
        self.assertEqual(self.gate.review_posts, [])
        self.assertIsNone(self.gate.posted_status)
        self.assertEqual(self.store.statuses, [])

    def test_a_newer_generation_stops_the_post(self):
        self._claim()
        self.store.seed(7, self.AGENT, self.head, 2, "rival", "claimed")
        with self.assertRaises(review_gate.ReviewGateError) as ctx:
            self._post()
        self.assertTrue(str(ctx.exception).startswith("room claim lost"))
        self.assertIn("nothing posted", str(ctx.exception))
        self._assert_nothing_posted()

    def test_an_old_heartbeat_stops_the_post(self):
        self._claim()
        self.store.now += 301
        with self.assertRaises(review_gate.ReviewGateError) as ctx:
            self._post()
        self.assertTrue(str(ctx.exception).startswith("room claim lost"))
        self._assert_nothing_posted()

    def test_a_fresh_claim_posts_and_is_marked_done(self):
        claim = self._claim()
        self.store.now += 20
        result, _lines = self._post()
        self.assertEqual(result["review_event"], "APPROVE")
        self.assertEqual(len(self.gate.review_posts), 1)
        self.assertEqual(self.store.tip_info(claim.prefix + "/done")["state"],
                         "done")
        self.assertEqual(self.store.statuses[-1][1]["context"],
                         "room-review/rev-b")
        self.assertEqual(self.store.statuses[-1][1]["state"], "success")
        self.assertEqual(self.store.statuses[-1][0], self.head)

    def test_the_claim_is_checked_before_the_summary_and_the_review(self):
        self._claim()
        before = len([a for a, _i in self.store.calls if "PATCH" in a])
        self._post()
        patches = len([a for a, _i in self.store.calls if "PATCH" in a])
        self.assertEqual(patches - before, 2)    # fence, fence
        self.assertIn(claim_done_ref(self.store), self.store.refs)

    def test_claim_required_without_a_claim_writes_nothing(self):
        os.environ["SHIPD_ROOM_CLAIM_REQUIRED"] = "1"
        self.addCleanup(os.environ.pop, "SHIPD_ROOM_CLAIM_REQUIRED", None)
        with self.assertRaises(review_gate.ReviewGateError) as ctx:
            self._post()
        self.assertTrue(str(ctx.exception).startswith("room claim lost"))
        self.assertIn("holds no claim", str(ctx.exception))
        self._assert_nothing_posted()
        self.assertEqual(self.store.calls, [])

    def test_a_moved_head_stops_the_post(self):
        self._claim()
        self.gate.head_sha = "d" * 40
        with self.assertRaises(review_gate.ReviewGateError) as ctx:
            self._post()
        self.assertTrue(str(ctx.exception).startswith("room claim lost"))
        self.assertIn("nothing posted", str(ctx.exception))
        self._assert_nothing_posted()

    def test_a_comment_only_post_still_finishes_the_claim(self):
        claim = self._claim()
        with mock.patch.object(review_gate, "_acting_login",
                               return_value="author-x"), \
                mock.patch.object(review_gate, "_pr_author",
                                  return_value="author-x"):
            result, _lines = self._post()
        self.assertEqual([p["event"] for p in self.gate.review_posts],
                         ["COMMENT"])
        self.assertEqual(self.gate.review_posts[0]["comments"], [])
        self.assertEqual(result["review_event"], "COMMENT")
        self.assertIn(claim.prefix + "/done", self.store.refs)
        self.assertEqual(self.store.statuses[-1][1]["state"], "success")

    def test_the_second_failure_says_the_summary_was_posted(self):
        self._claim()
        gh = ClaimGh(self.gate, self.store, after_summary=lambda: (
            self.store.seed(7, self.AGENT, self.head, 2, "rival",
                            "claimed")))
        with self.assertRaises(review_gate.ReviewGateError) as ctx:
            review_gate.post("7", _review(verdict="pass"), gh,
                             room_agent=self.AGENT)
        self.assertIn("summary posted, review not submitted",
                      str(ctx.exception))

    def test_a_claim_lost_before_the_review_posts_no_review(self):
        self._claim()
        gh = ClaimGh(self.gate, self.store, after_summary=lambda: (
            self.store.seed(7, self.AGENT, self.head, 2, "rival",
                            "claimed")))
        with self.assertRaises(review_gate.ReviewGateError) as ctx:
            review_gate.post("7", _review(verdict="pass"), gh,
                             room_agent=self.AGENT)
        self.assertTrue(str(ctx.exception).startswith("room claim lost"))
        self.assertEqual(self.gate.review_posts, [])
        self.assertEqual(self.store.statuses, [])

    def test_without_the_variable_no_claim_call_is_made(self):
        result, _lines = self._post()
        self.assertEqual(result["review_event"], "APPROVE")
        self.assertEqual(self.store.calls, [])
        self.assertEqual(len(self.gate.review_posts), 1)

    def test_the_variable_without_a_room_agent_is_ignored(self):
        self._claim()
        calls = len(self.store.calls)
        review_gate.post("7", _review(verdict="pass"), self.gh)
        self.assertEqual(len(self.store.calls), calls)

    def test_the_cli_prints_one_room_claim_lost_line(self):
        self._claim()
        self.store.now += 301
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "r.json")
        with open(path, "w") as handle:
            json.dump(_review(), handle)
        err = io.StringIO()
        with mock.patch("sys.stderr", err):
            code = review_gate.main(
                ["post", "7", "--from", path, "--room-agent", self.AGENT],
                gh=self.gh)
        self.assertEqual(code, 1)
        lines = err.getvalue().splitlines()
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith("room claim lost"), lines)


class EarlierReviewsTest(unittest.TestCase):
    """summary-earlier-reviews: a re-posted summary keeps a collapsed list
    of the verdicts it replaced."""

    FILES = [{"filename": "a.py", "patch": PATCH_A}]
    SHAS = ("a" * 40, "b" * 40, "c" * 40)
    HEAD_RE = r"<!-- shipd-semantic-review-head (\S+) -->"

    def _fail(self):
        return _review(verdict="changes-requested", findings=[
            {"id": "f1", "severity": "high", "locations": ["a.py:2"],
             "what": "first", "why": "w", "fix": "x"}])

    def _post(self, gh, review, sha):
        gh.head_sha = sha
        review_gate.post("7", review, gh)
        return gh.summary_body()

    def _earlier(self, body):
        start = body.index("<summary>Earlier reviews</summary>")
        end = body.index("</details>", start)
        return [ln for ln in body[start:end].splitlines()
                if ln.startswith("- ")]

    def test_first_post_has_no_earlier_list(self):
        gh = FakeGh(files=self.FILES)
        body = self._post(gh, _review(verdict="pass"), self.SHAS[0])
        self.assertNotIn("Earlier reviews", body)
        self.assertEqual(re.findall(self.HEAD_RE, body), [self.SHAS[0]])

    def test_pass_after_fix_required_keeps_the_old_verdict(self):
        gh = FakeGh(files=self.FILES)
        self._post(gh, self._fail(), self.SHAS[0])
        body = self._post(gh, _review(verdict="pass"), self.SHAS[1])
        self.assertIn("## Findings: ✅ Ship it", body)
        entries = self._earlier(body)
        self.assertEqual(len(entries), 1)
        self.assertTrue(
            entries[0].startswith("- ❌ Fix required — `%s`"
                                  % self.SHAS[0][:7]), entries[0])

    def test_entries_carry_forward_newest_first(self):
        gh = FakeGh(files=self.FILES)
        self._post(gh, self._fail(), self.SHAS[0])
        self._post(gh, self._fail(), self.SHAS[1])
        body = self._post(gh, _review(verdict="pass"), self.SHAS[2])
        entries = self._earlier(body)
        self.assertEqual(len(entries), 2)
        self.assertIn("`%s`" % self.SHAS[1][:7], entries[0])
        self.assertIn("`%s`" % self.SHAS[0][:7], entries[1])
        self.assertEqual(body.count("Earlier reviews"), 1)

    def test_time_comes_from_the_comment_stamp(self):
        previous = {"body": "## Findings: ✅ Ship it\n"
                            "<!-- shipd-semantic-review-head %s -->\n"
                            % self.SHAS[0],
                    "updated_at": "2026-10-17T12:34:56Z"}
        entries = review_gate.earlier_reviews(previous)
        self.assertEqual(len(entries), 1)
        self.assertTrue(entries[0].endswith("— 2026-10-17 12:34 UTC"),
                        entries[0])

    def test_legacy_summary_without_head_names_unknown(self):
        previous = {"body": "## Findings: ✅ Ship it\n",
                    "created_at": "2026-10-17T12:00:00Z"}
        entries = review_gate.earlier_reviews(previous)
        self.assertIn("`unknown`", entries[0])

    def test_no_previous_summary_yields_nothing(self):
        self.assertEqual(review_gate.earlier_reviews(None), [])


# --- the `linked` verb ------------------------------------------------------
# Fixture names are invented: acme/consumer is the consumer repository and
# pull request 406 its migration. The reviewed pull request is FakeGh's own
# o/r#7.

CONSUMER = "acme/consumer"
MIGRATION_SHA = "1111111111111111111111111111111111111111"


def _xref(repo, number):
    """A timeline ``cross-referenced`` event from a pull request."""
    return {"event": "cross-referenced",
            "source": {"type": "issue", "issue": {
                "number": number,
                "html_url": "https://github.com/%s/pull/%d" % (repo, number),
                "state": "open",
                "pull_request": {"url": "https://api.github.com/repos/%s/"
                                        "pulls/%d" % (repo, number)},
                "repository": {"full_name": repo}}}}


def _pull(repo, number, sha, state="open", merged=False):
    return {"head": {"sha": sha}, "state": state, "merged": merged,
            "html_url": "https://github.com/%s/pull/%d" % (repo, number)}


class LinkedTest(unittest.TestCase):
    def _run(self, argv, fake):
        import contextlib
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code, out = _run_main(["linked"] + argv, fake)
        return code, out, err.getvalue()

    def test_cross_referenced_migration_listed_with_head(self):
        fake = FakeGh(timeline=[_xref(CONSUMER, 406)],
                      linked_pulls={"acme/consumer#406": _pull(
                          CONSUMER, 406, MIGRATION_SHA)})
        code, out, _ = self._run(["7", "--repo", CONSUMER], fake)
        self.assertEqual(code, 0)
        entries = json.loads(out)
        self.assertEqual(len(entries), 1)
        e = entries[0]
        self.assertEqual(e["repo"], CONSUMER)
        self.assertEqual(e["number"], 406)
        self.assertEqual(e["state"], "open")
        self.assertEqual(e["source"], "cross-reference")
        self.assertEqual(e["head_sha"], MIGRATION_SHA)
        self.assertEqual(e["url"], "https://github.com/acme/consumer/pull/406")

    def test_body_link_listed(self):
        # The body also links the reviewed pull request itself, which the
        # verb never lists.
        body = ("Migration: https://github.com/acme/consumer/pull/406\n"
                "Self: https://github.com/o/r/pull/7\n")
        fake = FakeGh(pr_body=body, linked_pulls={
            "acme/consumer#406": _pull(CONSUMER, 406, MIGRATION_SHA)})
        code, out, _ = self._run(["7"], fake)
        self.assertEqual(code, 0)
        entries = json.loads(out)
        self.assertEqual([(e["repo"], e["number"], e["source"])
                          for e in entries],
                         [(CONSUMER, 406, "body")])
        self.assertEqual(entries[0]["head_sha"], MIGRATION_SHA)

    def test_duplicate_listed_once_under_cross_reference(self):
        fake = FakeGh(
            timeline=[_xref(CONSUMER, 406)],
            pr_body="See https://github.com/acme/consumer/pull/406",
            linked_pulls={"acme/consumer#406": _pull(
                CONSUMER, 406, MIGRATION_SHA)})
        code, out, _ = self._run(["7"], fake)
        self.assertEqual(code, 0)
        entries = json.loads(out)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["source"], "cross-reference")

    def test_repo_filter_drops_other_repositories(self):
        fake = FakeGh(
            timeline=[_xref(CONSUMER, 406), _xref("acme/other", 12)],
            linked_pulls={
                "acme/consumer#406": _pull(CONSUMER, 406, MIGRATION_SHA),
                "acme/other#12": _pull("acme/other", 12, "2" * 40)})
        code, out, _ = self._run(["7", "--repo", CONSUMER], fake)
        self.assertEqual(code, 0)
        entries = json.loads(out)
        self.assertEqual([(e["repo"], e["number"]) for e in entries],
                         [(CONSUMER, 406)])

    def test_open_pull_request_found_by_search(self):
        fake = FakeGh(search_results=[{
            "number": 410,
            "url": "https://github.com/acme/consumer/pull/410",
            "headRefOid": "3" * 40}])
        code, out, _ = self._run(
            ["7", "--repo", CONSUMER, "--search", "expectedRevision"], fake)
        self.assertEqual(code, 0)
        entries = json.loads(out)
        self.assertEqual(len(entries), 1)
        e = entries[0]
        self.assertEqual((e["repo"], e["number"], e["source"], e["state"]),
                         (CONSUMER, 410, "search", "open"))
        self.assertEqual(e["head_sha"], "3" * 40)
        lists = [a for a, _ in fake.calls if a[:2] == ["pr", "list"]]
        self.assertEqual(len(lists), 1)
        self.assertIn("expectedRevision", lists[0])

    def test_unreadable_linked_pull_request_stays_visible(self):
        fake = FakeGh(timeline=[_xref(CONSUMER, 406)], linked_pulls={
            "acme/consumer#406": (1, "", "HTTP 403: Forbidden\nmore\n")})
        code, out, _ = self._run(["7"], fake)
        self.assertEqual(code, 0)
        entries = json.loads(out)
        self.assertEqual(len(entries), 1)
        e = entries[0]
        self.assertIsNone(e["head_sha"])
        self.assertEqual(e["state"], "unknown")
        self.assertEqual(e["error"], "HTTP 403: Forbidden")

    def test_failed_timeline_read_fails_the_verb(self):
        fake = FakeGh(timeline_fail=True)
        code, out, err = self._run(["7"], fake)
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertTrue(err.strip())

    def test_nothing_linked_prints_empty_array(self):
        fake = FakeGh()
        code, out, _ = self._run(["7"], fake)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), [])

    def _listing_call(self, fake):
        lists = [a for a, _ in fake.calls if a[:2] == ["pr", "list"]]
        self.assertEqual(len(lists), 1)
        return lists[0]

    def _search_results(self, count):
        return [{"number": 1000 + i,
                 "url": "https://github.com/acme/consumer/pull/%d" % (1000 + i),
                 "headRefOid": "%040d" % i} for i in range(count)]

    def test_body_shorthand_reference_listed(self):
        fake = FakeGh(pr_body="Migration lives in acme/consumer#407.\n",
                      linked_pulls={"acme/consumer#407": _pull(
                          CONSUMER, 407, MIGRATION_SHA)})
        code, out, _ = self._run(["7"], fake)
        self.assertEqual(code, 0)
        entries = json.loads(out)
        self.assertEqual([(e["repo"], e["number"], e["source"])
                          for e in entries],
                         [(CONSUMER, 407, "body")])
        self.assertEqual(entries[0]["head_sha"], MIGRATION_SHA)

    def test_listing_call_carries_search_and_limit(self):
        fake = FakeGh(search_results=self._search_results(1))
        code, _out, _ = self._run(
            ["7", "--repo", CONSUMER, "--search", "expectedRevision"], fake)
        self.assertEqual(code, 0)
        call = self._listing_call(fake)
        self.assertEqual(call[call.index("--search") + 1], "expectedRevision")
        self.assertEqual(call[call.index("--limit") + 1], "200")

    def test_repo_without_search_lists_open_pull_requests(self):
        fake = FakeGh(search_results=self._search_results(3))
        code, out, _ = self._run(["7", "--repo", CONSUMER], fake)
        self.assertEqual(code, 0)
        call = self._listing_call(fake)
        self.assertNotIn("--search", call)
        self.assertEqual(call[call.index("--limit") + 1], "200")
        entries = json.loads(out)
        self.assertEqual([(e["number"], e["source"]) for e in entries],
                         [(1000, "search"), (1001, "search"),
                          (1002, "search")])

    def test_full_listing_warns(self):
        fake = FakeGh(search_results=self._search_results(200))
        code, out, err = self._run(["7", "--repo", CONSUMER], fake)
        self.assertEqual(code, 0)
        self.assertEqual(len(json.loads(out)), 200)
        lines = err.splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("warning", lines[0])
        self.assertIn("200", lines[0])
        self.assertIn(CONSUMER, lines[0])

    def test_short_listing_stays_silent(self):
        fake = FakeGh(search_results=self._search_results(199))
        code, out, err = self._run(["7", "--repo", CONSUMER], fake)
        self.assertEqual(code, 0)
        self.assertEqual(len(json.loads(out)), 199)
        self.assertEqual(err, "")

    def test_url_in_another_repository_reads_that_repository(self):
        # The checkout's repository is FakeGh's default o/r; the reviewed
        # pull request lives in other/repo.
        fake = FakeGh(pr_url="https://github.com/other/repo/pull/7",
                      timeline=[_xref(CONSUMER, 406)],
                      linked_pulls={"acme/consumer#406": _pull(
                          CONSUMER, 406, MIGRATION_SHA)})
        code, out, _ = self._run(["7"], fake)
        self.assertEqual(code, 0)
        self.assertEqual([e["number"] for e in json.loads(out)], [406])
        apis = [a[1] for a, _ in fake.calls if a and a[0] == "api"]
        self.assertIn("repos/other/repo/issues/7/timeline", apis)
        self.assertFalse(any(a[:2] == ["repo", "view"]
                             for a, _ in fake.calls))

    def test_enterprise_host_url_reads_that_repository(self):
        fake = FakeGh(pr_url="https://ghe.corp.example/corp/app/pull/7")
        code, _out, _ = self._run(["7"], fake)
        self.assertEqual(code, 0)
        apis = [a[1] for a, _ in fake.calls if a and a[0] == "api"]
        self.assertIn("repos/corp/app/issues/7/timeline", apis)
        self.assertFalse(any(a[:2] == ["repo", "view"]
                             for a, _ in fake.calls))

    def test_unparseable_url_fails_the_verb(self):
        fake = FakeGh(pr_url="not-a-url")
        code, out, err = self._run(["7"], fake)
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertTrue(any("not-a-url" in ln for ln in err.splitlines()))

    def test_timeline_spanning_two_pages_read_whole(self):
        raw = (json.dumps([_xref(CONSUMER, 406)]) + "\n"
               + json.dumps([_xref(CONSUMER, 408)]) + "\n")
        fake = FakeGh(timeline_raw=raw, linked_pulls={
            "acme/consumer#406": _pull(CONSUMER, 406, MIGRATION_SHA),
            "acme/consumer#408": _pull(CONSUMER, 408, "4" * 40)})
        code, out, _ = self._run(["7"], fake)
        self.assertEqual(code, 0)
        self.assertEqual([(e["number"], e["source"])
                          for e in json.loads(out)],
                         [(406, "cross-reference"), (408, "cross-reference")])

    def test_merged_pull_request_reads_as_merged(self):
        fake = FakeGh(timeline=[_xref(CONSUMER, 406)], linked_pulls={
            "acme/consumer#406": _pull(CONSUMER, 406, MIGRATION_SHA,
                                       state="closed", merged=True)})
        code, out, _ = self._run(["7"], fake)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)[0]["state"], "merged")

    def test_search_without_repo_is_refused(self):
        import contextlib
        fake = FakeGh()
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                review_gate.main(["linked", "7", "--search", "foo"], gh=fake)
        self.assertNotEqual(ctx.exception.code, 0)
        self.assertEqual(fake.calls, [])


def _vfinding(**over):
    f = {"id": "f1", "severity": "medium", "category": "bug",
         "locations": ["a.py:3"], "what": "w", "why": "y", "fix": "x",
         "status": "open", "note": ""}
    f.update(over)
    return f


class ValidateJsonTest(unittest.TestCase):
    """`review-gate validate-json <path>` checks the machine payload."""

    def _run(self, payload, raw=None):
        import contextlib
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "out.json")
            with open(path, "w") as fh:
                fh.write(raw if raw is not None else json.dumps(payload))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = review_gate.main(["validate-json", path])
        return code, buf.getvalue()

    def _payload(self, findings=None, verdict=None, **extra):
        findings = [_vfinding()] if findings is None else findings
        if verdict is None:
            verdict = review_gate.effective_verdict(findings, None)
        return _review(verdict=verdict, findings=findings, **extra)

    def test_valid_payload_prints_ok(self):
        code, out = self._run(self._payload())
        self.assertEqual((code, out.strip()), (0, "OK"))

    def test_range_group_and_refuted_are_valid(self):
        payload = self._payload(
            [_vfinding(locations=["a.py:3-9"], group="g1")],
            refuted=[{"id": "f2", "reason": "not reachable"}])
        code, out = self._run(payload)
        self.assertEqual((code, out.strip()), (0, "OK"))

    def test_fenced_payload_is_a_parse_error(self):
        raw = "```json\n" + json.dumps(self._payload()) + "\n```"
        code, out = self._run(None, raw=raw)
        self.assertEqual(code, 1)
        self.assertIn("parse error", out)

    def test_two_path_finding_names_its_id(self):
        code, out = self._run(self._payload(
            [_vfinding(id="f7", locations=["a.py:3", "b.py:9"])]))
        self.assertEqual(code, 1)
        self.assertIn("f7", out)

    def test_bad_severity(self):
        code, out = self._run(self._payload(
            [_vfinding(severity="critical")], verdict="pass"))
        self.assertEqual(code, 1)
        self.assertIn("severity", out)

    def test_unknown_category(self):
        code, out = self._run(self._payload([_vfinding(category="vibes")]))
        self.assertEqual(code, 1)
        self.assertIn("category", out)

    def test_empty_locations(self):
        code, out = self._run(self._payload([_vfinding(locations=[])]))
        self.assertEqual(code, 1)
        self.assertIn("locations", out)

    def test_verdict_contradicting_findings(self):
        code, out = self._run(self._payload(
            [_vfinding(category="contract")], verdict="pass"))
        self.assertEqual(code, 1)
        self.assertIn("verdict", out)

    def test_unknown_verdict_reports_the_enum(self):
        code, out = self._run(self._payload(verdict="bogus"))
        self.assertEqual(code, 1)
        self.assertIn("verdict must be one of pass, changes-requested", out)
        self.assertNotIn("contradicts", out)

    def test_non_string_group(self):
        code, out = self._run(self._payload([_vfinding(group=3)]))
        self.assertEqual(code, 1)
        self.assertIn("group", out)

    def test_pass_with_out_of_hunk_eligible_blocking_finding_is_valid(self):
        # validate-json cannot see the diff, so a non-exempt blocking
        # finding may be already-there and not count: `pass` stands.
        code, out = self._run(self._payload(
            [_vfinding(category="bug", severity="medium")], verdict="pass"))
        self.assertEqual((code, out.strip()), (0, "OK"))

    def test_pass_with_exempt_blocking_finding_is_contradiction(self):
        code, out = self._run(self._payload(
            [_vfinding(category="untouched-caller", severity="high")],
            verdict="pass"))
        self.assertEqual(code, 1)
        self.assertIn("verdict", out)

    def test_pass_with_unmet_spec_coverage_is_contradiction(self):
        code, out = self._run(self._payload(
            [], verdict="pass",
            spec_coverage=[{"id": "r1", "state": "unmet"}]))
        self.assertEqual(code, 1)
        self.assertIn("verdict", out)

    def test_changes_requested_without_blocking_finding_is_error(self):
        code, out = self._run(self._payload(
            [_vfinding(severity="low")], verdict="changes-requested"))
        self.assertEqual(code, 1)
        self.assertIn("verdict", out)

    def test_changes_requested_with_eligible_blocking_finding_is_valid(self):
        code, out = self._run(self._payload(
            [_vfinding(category="bug", severity="high")],
            verdict="changes-requested"))
        self.assertEqual((code, out.strip()), (0, "OK"))


class RangeAndGroupTest(unittest.TestCase):
    """`path:START-END` ranges, one-path findings and `group` numbering."""

    def test_range_location_parses_end_and_start(self):
        self.assertEqual(review_gate._parse_location("a.py:10-14"),
                         ("a.py", 14))
        self.assertEqual(review_gate._parse_location_range("a.py:10-14"),
                         ("a.py", 10, 14))
        self.assertEqual(review_gate._parse_location_range("a.py:7"),
                         ("a.py", 7, 7))

    def test_range_anchors_a_multi_line_comment(self):
        gh = _post_finding(_finding(locations=["a.py:2-5"]))
        comment = _inline_comments(gh)[0]
        self.assertEqual((comment["start_line"], comment["line"]), (2, 5))
        self.assertEqual(comment["start_side"], "RIGHT")

    def test_range_across_two_hunks_anchors_the_end_line_only(self):
        patch = ("@@ -1,2 +1,3 @@\n a\n+b\n c\n"
                 "@@ -20,2 +21,3 @@\n x\n+y\n z\n")
        gh = _post_finding(
            _finding(locations=["a.py:2-22"]),
            files=[{"filename": "a.py", "patch": patch}])
        comment = _inline_comments(gh)[0]
        self.assertEqual(comment["line"], 22)
        self.assertNotIn("start_line", comment)

    def test_multi_path_finding_is_refused_and_nothing_posted(self):
        import contextlib
        gh = FakeGh(files=[{"filename": "a.py", "patch": PATCH_A}])
        payload = _review(verdict="changes-requested", findings=[
            _finding(locations=["a.py:5", "b.py:9"])])
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "r.json")
            with open(path, "w") as fh:
                json.dump(payload, fh)
            with contextlib.redirect_stderr(io.StringIO()) as err:
                code, _out = _run_main(["post", "7", "--from", path], gh)
        self.assertNotEqual(code, 0)
        self.assertIn("f1", err.getvalue())
        self.assertEqual(gh.review_posts, [])
        self.assertIsNone(gh.summary_body())
        self.assertEqual([c for c in gh.calls if "-X" in c[0]], [])

    def test_grouped_findings_number_as_3a_3b(self):
        findings = [
            dict(_finding(what="one"), id="f1"),
            dict(_finding(what="two"), id="f2"),
            dict(_finding(what="three", locations=["a.py:2"]), id="f3",
                 group="g1"),
            dict(_finding(what="four", locations=["a.py:4"]), id="f4",
                 group="g1"),
            dict(_finding(what="five"), id="f5")]
        body = review_gate.render_summary(
            _review(verdict="changes-requested", findings=findings), [])
        rows = [ln.split("|")[1].strip() for ln in body.splitlines()
                if ln.startswith("| ") and "---" not in ln][1:]
        self.assertEqual(rows, ["1", "2", "3a", "3b", "4"])

    def test_group_members_stay_consecutive(self):
        findings = [
            dict(_finding(what="one"), group="g"),
            dict(_finding(what="two")),
            dict(_finding(what="three"), group="g")]
        rows = [label for label, _f in review_gate._numbered_rows(findings)]
        self.assertEqual(rows, ["1a", "1b", "2"])


def _cand(fid, loc, what, *, severity="low", category="bug", why="w"):
    return {"id": fid, "severity": severity, "category": category,
            "locations": [loc], "what": what, "why": why, "fix": "x"}


class MergeFindingsTest(unittest.TestCase):
    def test_exact_duplicates_collapse(self):
        a = _cand("f1", "a.py:10", "the loop skips the last item")
        merged = review_gate.merge_findings([a, dict(a, id="f2")])
        self.assertEqual(len(merged), 1)

    def test_near_lines_same_category_merge_to_higher_severity(self):
        merged = review_gate.merge_findings([
            _cand("f1", "a.py:10", "loop bound skips the last item",
                  severity="low"),
            _cand("f2", "a.py:13", "the loop bound skips last item",
                  severity="medium")])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["severity"], "medium")
        self.assertEqual(set(merged[0]["locations"]),
                         {"a.py:10", "a.py:13"})

    def test_distinct_defects_near_each_other_stay_two(self):
        merged = review_gate.merge_findings([
            _cand("f1", "x.py:10", "loop bound skips the last item"),
            _cand("f2", "x.py:14", "user may be None before .name")])
        self.assertEqual(len(merged), 2)

    def test_same_what_in_different_files_stays_two(self):
        merged = review_gate.merge_findings([
            _cand("f1", "a.py:10", "same text here"),
            _cand("f2", "b.py:10", "same text here")])
        self.assertEqual(len(merged), 2)

    def test_jaccard_merges_across_categories(self):
        merged = review_gate.merge_findings([
            _cand("f1", "a.py:10", "the cache key omits the tenant id",
                  category="bug"),
            _cand("f2", "a.py:90", "cache key omits the tenant id here",
                  category="security")])
        self.assertEqual(len(merged), 1)

    def test_distant_different_findings_stay_two(self):
        merged = review_gate.merge_findings([
            _cand("f1", "a.py:10", "alpha beta gamma"),
            _cand("f2", "a.py:90", "one two three", category="bug")])
        self.assertEqual(len(merged), 2)

    def test_longer_why_is_kept(self):
        merged = review_gate.merge_findings([
            _cand("f1", "a.py:10", "loop skips last item", why="short"),
            _cand("f2", "a.py:11", "loop skips last item",
                  why="a much longer reason")])
        self.assertEqual(merged[0]["why"], "a much longer reason")

    def test_merge_command_prints_compact_array(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "c.json")
            with open(path, "w") as fh:
                json.dump([_cand("f1", "a.py:10", "x y"),
                           _cand("f2", "a.py:10", "x y")], fh)
            code, out = _run_main(["merge", path], FakeGh())
        self.assertEqual(code, 0)
        self.assertEqual(len(json.loads(out)), 1)
        self.assertNotIn(", ", out)


if __name__ == "__main__":
    unittest.main()
