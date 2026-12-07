#!/usr/bin/env python3
"""Unit tests for `semdiff diff` — endpoint resolution, working-tree vs ref
comparison, whitespace filtering, and text-engine degradation.

Fixture git repositories are built in temporary directories; no network access
occurs. difft-dependent assertions skip when difftastic is absent, so the suite
exercises the text engine on a difft-less machine (CI has no difft)."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "scripts"))
SCRIPT = os.path.join(SCRIPTS, "semdiff.py")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import semdiff  # noqa: E402

HAVE_DIFFT = shutil.which("difft") is not None


def git(repo, *args, env=None):
    """Run a git command in ``repo`` with the ambient environment."""
    return subprocess.run(
        ["git", "-C", repo, *args],
        capture_output=True, text=True, check=True, env=env)


def _difft_absent_bindir(base):
    """A bin directory holding only a ``git`` symlink, so a process run with
    ``PATH`` set to it cannot find ``difft`` (or ``rg``) at all. Used to
    exercise the hard failure `semdiff diff` now raises when difftastic is
    missing outright."""
    bindir = os.path.join(base, "absentbin")
    os.makedirs(bindir, exist_ok=True)
    git_path = shutil.which("git")
    link = os.path.join(bindir, "git")
    if not os.path.exists(link):
        os.symlink(git_path, link)
    return bindir


def _difft_stub_bindir(base):
    """A bin directory holding a real ``git`` and a ``difft`` stub that always
    produces output `difft_json` cannot parse. `have("difft")` succeeds, so
    `semdiff diff` does not hard-fail on a missing binary, but every per-file
    difft invocation retries through the text engine exactly like a genuine
    parse failure would — this is how the suite exercises the fallback
    without difft ever being absent from PATH."""
    bindir = os.path.join(base, "stubbin")
    os.makedirs(bindir, exist_ok=True)
    git_path = shutil.which("git")
    git_link = os.path.join(bindir, "git")
    if not os.path.exists(git_link):
        os.symlink(git_path, git_link)
    stub = os.path.join(bindir, "difft")
    if not os.path.exists(stub):
        with open(stub, "w") as fh:
            fh.write("#!/bin/sh\necho 'not difft json'\nexit 1\n")
        os.chmod(stub, 0o755)
    return bindir


def run_semdiff(repo, *args, stub_difft=False, remove_difft=False, home=None):
    """Invoke semdiff.py inside ``repo`` and return (returncode, parsed_json,
    stderr). When ``stub_difft`` is set, PATH carries a ``difft`` that always
    fails to parse, forcing the per-file text-engine retry while difft stays
    present and `semdiff diff` does not hard-fail. When ``remove_difft`` is
    set, PATH carries no ``difft`` at all, exercising the hard failure."""
    env = dict(os.environ)
    if remove_difft:
        bindir = _difft_absent_bindir(home or repo)
        env["PATH"] = bindir
        env["HOME"] = home or repo
    elif stub_difft:
        bindir = _difft_stub_bindir(home or repo)
        env["PATH"] = bindir
        env["HOME"] = home or repo
    r = subprocess.run(
        [sys.executable, SCRIPT, *args],
        cwd=repo, capture_output=True, text=True, env=env)
    parsed = None
    if r.stdout.strip():
        try:
            parsed = json.loads(r.stdout)
        except json.JSONDecodeError:
            parsed = None
    return r.returncode, parsed, r.stderr


def _added_line_numbers(hunks):
    """After-side line numbers of every `+` entry across ``hunks``."""
    out = []
    for h in hunks:
        n = h["after"][0]
        for entry in h["lines"]:
            if entry[0] in "+ ":
                if entry[0] == "+":
                    out.append(n)
                n += 1
    return out


class DiffTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="semdiff-diff-")
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        self._init_repo()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, rel, text):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(text)

    def _init_repo(self):
        subprocess.run(["git", "-c", "init.defaultBranch=main", "init", "-q",
                        self.repo], check=True, capture_output=True)
        git(self.repo, "config", "user.email", "t@example.com")
        git(self.repo, "config", "user.name", "Test")
        git(self.repo, "config", "commit.gpgsign", "false")
        # Initial commit on main.
        self._write("src/code.py", "def a():\n    return 1\n\n\ndef b():\n    return 2\n")
        self._write("src/ws.py", "def c():\n    return 3\n")
        self._write("keep.txt", "hello\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "init")
        git(self.repo, "branch", "-M", "main")
        # A feature branch with a distinct edit to code.py.
        git(self.repo, "checkout", "-q", "-b", "feature")
        self._write("src/code.py",
                    "def a():\n    return 1\n\n\ndef feature_only():\n    return 99\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "feature edit")
        git(self.repo, "checkout", "-q", "main")
        # Working-tree edits on main: a content edit, a whitespace-only edit,
        # and an untracked file.
        self._write("src/code.py",
                    "def a():\n    return 1\n\n\ndef worktree_only():\n    return 7\n")
        # ws.py: reindent only — content is identical modulo whitespace.
        self._write("src/ws.py", "def c():\n        return 3\n")
        self._write("src/new.py", "def brand_new():\n    return 0\n")

    def test_git_diff_config_is_ignored(self):
        """diff.external, textconv and color.diff must not reach hunks."""
        rc, ref, err = run_semdiff(self.repo, "diff", "main")
        self.assertEqual(rc, 0, err)
        git(self.repo, "config", "diff.external", "/bin/false")
        git(self.repo, "config", "color.diff", "always")
        git(self.repo, "config", "color.ui", "always")
        rc, out, err = run_semdiff(self.repo, "diff", "main")
        self.assertEqual(rc, 0, err)
        by_ref = {f["path"]: f["hunks"] for f in ref["files"]}
        by_out = {f["path"]: f["hunks"] for f in out["files"]}
        self.assertEqual(by_out, by_ref)
        self.assertTrue(by_out["src/code.py"])
        for hunks in by_out.values():
            for h in hunks:
                for line in h["lines"]:
                    self.assertNotIn("\x1b", line)
        rc, files, err = run_semdiff(self.repo, "files", "main")
        self.assertEqual(rc, 0, err)

    def test_suppress_blank_empty_config_is_ignored(self):
        """diff.suppressBlankEmpty drops the space on blank context lines."""
        self._write("blank.py", "a = 1\n\nb = 2\n\nc = 3\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "blank base")
        self._write("blank.py", "a = 1\n\nb = 2\n\nc = 4\n")
        self._write("blank2.py", "x = 1\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "blank edit")
        rc, ref, err = run_semdiff(self.repo, "diff", "HEAD~1", "HEAD")
        self.assertEqual(rc, 0, err)
        git(self.repo, "config", "diff.suppressBlankEmpty", "true")
        rc, out, err = run_semdiff(self.repo, "diff", "HEAD~1", "HEAD")
        self.assertEqual(rc, 0, err)
        by_ref = {f["path"]: f["hunks"] for f in ref["files"]}
        by_out = {f["path"]: f["hunks"] for f in out["files"]}
        self.assertEqual(by_out, by_ref)
        self.assertIn(" ", by_out["blank.py"][0]["lines"])

    def test_empty_line_in_hunk_body_is_blank_context(self):
        hunks = semdiff._parse_unified_hunks(
            "@@ -1,3 +1,3 @@\n a\n\n-b\n+c\n")
        self.assertEqual(hunks[0]["lines"], [" a", " ", "-b", "+c"])

    # -- working-tree mode ---------------------------------------------------

    def test_working_tree_lists_modified_and_untracked(self):
        rc, out, err = run_semdiff(self.repo, "diff", "main")
        self.assertEqual(rc, 0, err)
        self.assertEqual(out["mode"], "working-tree")
        self.assertEqual(out["base"], "main")
        self.assertIsNone(out["head"])
        by_path = {f["path"]: f for f in out["files"]}
        self.assertIn("src/code.py", by_path)
        self.assertIn("src/new.py", by_path)
        self.assertEqual(by_path["src/code.py"]["kind"], "modified")
        self.assertEqual(by_path["src/new.py"]["kind"], "added")

    def test_whitespace_only_edit_filtered(self):
        rc, out, err = run_semdiff(self.repo, "diff", "main")
        self.assertEqual(rc, 0, err)
        paths = {f["path"] for f in out["files"]}
        self.assertNotIn("src/ws.py", paths)

    def test_signature_change_estimated(self):
        rc, out, err = run_semdiff(self.repo, "diff", "main")
        self.assertEqual(rc, 0, err)
        # The new `def worktree_only()` line is a declaration marker.
        self.assertGreaterEqual(out["summary"]["signature_changes"], 1)

    # -- ref comparison ------------------------------------------------------

    def test_merge_base_mode_reads_after_from_ref(self):
        rc, out, err = run_semdiff(self.repo, "diff", "main", "feature")
        self.assertEqual(rc, 0, err)
        self.assertEqual(out["mode"], "merge-base")
        self.assertTrue(out.get("merge_base"))
        self.assertEqual(out["head"], "feature")
        blob = json.dumps(out["files"])
        # After side is the feature ref, not the working tree on main.
        self.assertIn("feature_only", blob)
        self.assertNotIn("worktree_only", blob)

    def test_linear_mode(self):
        rc, out, err = run_semdiff(self.repo, "diff", "main", "feature", "--linear")
        self.assertEqual(rc, 0, err)
        self.assertEqual(out["mode"], "linear")
        self.assertEqual(out["head"], "feature")

    # -- endpoint disclosure --------------------------------------------------

    def test_endpoints_disclosed_as_commit_ids(self):
        rc, out, err = run_semdiff(self.repo, "diff", "main", "feature")
        self.assertEqual(rc, 0, err)
        # base_given is the ref as invoked, not a commit id — the other three
        # are commit ids.
        self.assertEqual(out["base_given"], "main")
        self.assertEqual(out["head_given"], "feature")
        for key in ("base_sha", "head_sha", "merge_base"):
            self.assertIn(key, out)
            self.assertEqual(len(out[key]), 40, f"{key}={out[key]!r}")

    def test_working_tree_mode_discloses_null_head_and_fork_point(self):
        rc, out, err = run_semdiff(self.repo, "diff", "main")
        self.assertEqual(rc, 0, err)
        self.assertIsNone(out["head_sha"])
        self.assertIsNone(out["head_given"])
        fork_point = git(self.repo, "merge-base", "main", "HEAD").stdout.strip()
        self.assertEqual(out["merge_base"], fork_point)

    # -- a head that adds nothing over the base is refused ------------------

    def test_empty_head_refused_by_diff_files_and_lint(self):
        # The fixture's `main` is an ancestor of `feature`, so with the two
        # swapped the head resolves to the merge base.
        for cmd in ("diff", "files", "lint"):
            rc, out, err = run_semdiff(self.repo, cmd, "feature", "main")
            self.assertEqual(rc, 1, f"{cmd}: {err}")
            self.assertIsNone(out, cmd)
            for needle in ("main", "feature", "adds nothing over base"):
                self.assertIn(needle, err, cmd)

    def test_empty_head_refused_under_linear(self):
        rc, out, err = run_semdiff(self.repo, "diff", "main", "main",
                                   "--linear")
        self.assertEqual(rc, 1, err)
        self.assertIn("adds nothing over base", err)

    def test_working_tree_mode_stays_empty_not_refused(self):
        git(self.repo, "checkout", "--", ".")
        git(self.repo, "clean", "-fdq")
        rc, out, err = run_semdiff(self.repo, "diff", "main")
        self.assertEqual(rc, 0, err)
        self.assertEqual(out["summary"]["files"], 0)

    def test_linear_mode_emits_no_merge_base(self):
        rc, out, err = run_semdiff(self.repo, "diff", "main", "feature",
                                   "--linear")
        self.assertEqual(rc, 0, err)
        self.assertNotIn("merge_base", out)

    # -- missing difft is a hard failure -------------------------------------

    def test_missing_difft_fails_the_diff(self):
        rc, out, err = run_semdiff(self.repo, "diff", "main",
                                   remove_difft=True, home=self.tmp)
        self.assertNotEqual(rc, 0, "a missing difft did not fail the diff")
        self.assertIsNone(out, "a missing difft still emitted diff JSON")
        self.assertIn("difft", err.lower())
        self.assertIn("install", err.lower())

    # -- per-file parse-failure retry -----------------------------------------

    def test_per_file_parse_failure_falls_back_to_text_engine(self):
        # difft stays present (`have("difft")` succeeds) but every per-file
        # invocation fails to parse, so each file retries through the text
        # engine rather than the whole diff hard-failing.
        rc, out, err = run_semdiff(self.repo, "diff", "main", stub_difft=True,
                                   home=self.tmp)
        self.assertEqual(rc, 0, err)
        self.assertEqual(out["summary"]["engine"], "text")
        for f in out["files"]:
            self.assertEqual(f["engine"], "text")

    @unittest.skipUnless(HAVE_DIFFT, "difftastic not installed")
    def test_difft_engine_when_available(self):
        rc, out, err = run_semdiff(self.repo, "diff", "main")
        self.assertEqual(rc, 0, err)
        self.assertEqual(out["summary"]["engine"], "difft")
        by_path = {f["path"]: f for f in out["files"]}
        self.assertEqual(by_path["src/code.py"]["engine"], "difft")
        self.assertTrue(by_path["src/code.py"]["hunks"])


class LineNumberParityTest(unittest.TestCase):
    """Both engines must agree with `git -n` truth on the 1-based line number
    of an edited line — the off-by-one this change corrects in the difft
    engine (difft's own `line_number` is 0-based)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="semdiff-lineno-")
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        subprocess.run(["git", "-c", "init.defaultBranch=main", "init", "-q",
                        self.repo], check=True, capture_output=True)
        git(self.repo, "config", "user.email", "t@example.com")
        git(self.repo, "config", "user.name", "Test")
        git(self.repo, "config", "commit.gpgsign", "false")
        self._write("ten.py", "".join(f"line{n}\n" for n in range(1, 11)))
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "init")
        # Edit only the tenth line.
        self._write("ten.py",
                    "".join(f"line{n}\n" for n in range(1, 10)) + "EDITED\n")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, rel, text):
        with open(os.path.join(self.repo, rel), "w") as fh:
            fh.write(text)

    def _after_side_line(self, **kwargs):
        rc, out, err = run_semdiff(self.repo, "diff", "HEAD", **kwargs)
        self.assertEqual(rc, 0, err)
        by_path = {f["path"]: f for f in out["files"]}
        self.assertIn("ten.py", by_path)
        return _added_line_numbers(by_path["ten.py"]["hunks"])

    def test_text_engine_reports_line_10(self):
        self.assertEqual(
            self._after_side_line(stub_difft=True, home=self.tmp), [10])

    @unittest.skipUnless(HAVE_DIFFT, "difftastic not installed")
    def test_difft_engine_reports_line_10(self):
        self.assertEqual(self._after_side_line(), [10])


class AddedFileContentTest(unittest.TestCase):
    """A newly added file with no hunks carries its numbered body inline, so
    brand-new code doesn't ship reviewed on a path and a line count alone."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="semdiff-content-")
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        subprocess.run(["git", "-c", "init.defaultBranch=main", "init", "-q",
                        self.repo], check=True, capture_output=True)
        git(self.repo, "config", "user.email", "t@example.com")
        git(self.repo, "config", "user.name", "Test")
        git(self.repo, "config", "commit.gpgsign", "false")
        self._write("keep.txt", "hello\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "init")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, rel, text):
        with open(os.path.join(self.repo, rel), "w") as fh:
            fh.write(text)

    def _entry(self, path, **kwargs):
        rc, out, err = run_semdiff(self.repo, "diff", "HEAD", **kwargs)
        self.assertEqual(rc, 0, err)
        by_path = {f["path"]: f for f in out["files"]}
        self.assertIn(path, by_path)
        return by_path[path]

    def _assert_three_line_body(self, **kwargs):
        self._write("new.py", "one\ntwo\nthree\n")
        entry = self._entry("new.py", **kwargs)
        self.assertEqual(entry["kind"], "added")
        self.assertFalse(entry["content_truncated"])
        prefixes = [line.split(":", 1)[0] for line in entry["content"].splitlines()]
        self.assertEqual(prefixes, ["1", "2", "3"])

    def test_text_engine_three_line_body(self):
        self._assert_three_line_body(stub_difft=True, home=self.tmp)

    @unittest.skipUnless(HAVE_DIFFT, "difftastic not installed")
    def test_difft_engine_three_line_body(self):
        self._assert_three_line_body()

    def _assert_oversized_body_truncated(self, **kwargs):
        self._write("big.py", "".join(f"line{n}\n" for n in range(1, 701)))
        entry = self._entry("big.py", **kwargs)
        self.assertEqual(entry["kind"], "added")
        self.assertTrue(entry["content_truncated"])
        self.assertEqual(len(entry["content"].splitlines()), 600)

    def test_text_engine_oversized_body_truncated(self):
        self._assert_oversized_body_truncated(stub_difft=True, home=self.tmp)

    @unittest.skipUnless(HAVE_DIFFT, "difftastic not installed")
    def test_difft_engine_oversized_body_truncated(self):
        self._assert_oversized_body_truncated()


class ChangedLineNumberTest(unittest.TestCase):
    """A guard for the 0-based-to-1-based line number normalization in
    `difft_changed_lines` that never depends on a `difft` binary: it calls
    the function directly on a synthetic difft-shaped `chunks` argument."""

    def test_line_number_normalized_to_one_based(self):
        chunks = [
            [
                {
                    "lhs": {"line_number": 9,
                            "changes": [{"content": "line10"}]},
                    "rhs": {"line_number": 9,
                            "changes": [{"content": "new text"}]},
                },
            ],
        ]
        self.assertEqual(semdiff.difft_changed_lines(chunks), ({10}, {10}))


GO_OLD = (
    "package audit\n\nconst maxAuditLogLimit = 100\n\n"
    "func List(limit int) int {\n"
    "\tif limit > 1000 {\n\t\treturn 0\n\t}\n"
    "\treturn limit\n}\n"
)
GO_NEW = GO_OLD.replace("limit > 1000", "limit > maxAuditLogLimit")


class HunkShapeTest(unittest.TestCase):
    """Hunks are full source lines with context and before/after ranges, the
    same shape under both engines."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="semdiff-shape-")
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        subprocess.run(["git", "-c", "init.defaultBranch=main", "init", "-q",
                        self.repo], check=True, capture_output=True)
        git(self.repo, "config", "user.email", "t@example.com")
        git(self.repo, "config", "user.name", "Test")
        git(self.repo, "config", "commit.gpgsign", "false")
        self._write("audit/list.go", GO_OLD)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "init")
        self._write("audit/list.go", GO_NEW)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "edit")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, rel, text):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(text)

    def _hunks(self, **kwargs):
        rc, out, err = run_semdiff(self.repo, "diff", "HEAD~1", "HEAD",
                                   **kwargs)
        self.assertEqual(rc, 0, err)
        by_path = {f["path"]: f for f in out["files"]}
        return by_path["audit/list.go"]

    def _assert_shape(self, entry):
        self.assertEqual(len(entry["hunks"]), 1)
        h = entry["hunks"][0]
        self.assertEqual(set(h), {"before", "after", "lines"})
        self.assertIn("\tif limit > maxAuditLogLimit {", [
            l[1:] for l in h["lines"] if l.startswith("+")])
        self.assertIn("\tif limit > 1000 {", [
            l[1:] for l in h["lines"] if l.startswith("-")])
        context = [l for l in h["lines"] if l[0] == " "]
        self.assertTrue(context)
        self.assertLessEqual(
            len([l for l in h["lines"][:h["lines"].index(
                "-\tif limit > 1000 {")]]), 3)
        old_n = sum(1 for l in h["lines"] if l[0] in "- ")
        new_n = sum(1 for l in h["lines"] if l[0] in "+ ")
        self.assertEqual(h["before"][1], old_n)
        self.assertEqual(h["after"][1], new_n)
        # Every line byte-matches the file at head or base.
        head = subprocess.run(
            ["git", "-C", self.repo, "show", "HEAD:audit/list.go"],
            capture_output=True, text=True).stdout.split("\n")
        base = subprocess.run(
            ["git", "-C", self.repo, "show", "HEAD~1:audit/list.go"],
            capture_output=True, text=True).stdout.split("\n")
        for l in h["lines"]:
            src = base if l[0] == "-" else head
            self.assertIn(l[1:], src)
        self.assertEqual(head[h["after"][0] - 1],
                         [l[1:] for l in h["lines"] if l[0] in "+ "][0])

    def test_text_engine_shape(self):
        entry = self._hunks(stub_difft=True, home=self.tmp)
        self.assertEqual(entry["engine"], "text")
        self._assert_shape(entry)

    @unittest.skipUnless(HAVE_DIFFT, "difftastic not installed")
    def test_difft_engine_shape(self):
        entry = self._hunks()
        self.assertEqual(entry["engine"], "difft")
        self._assert_shape(entry)


REPO_ROOT = os.path.normpath(os.path.join(HERE, "..", "..", "..", "..", ".."))


class SizeAgainstGitDiffTest(unittest.TestCase):
    """`semdiff diff` over this repository's own history is no larger than
    the plain `git diff -U3` it summarizes."""

    @unittest.skipUnless(HAVE_DIFFT, "difftastic not installed")
    def test_output_no_larger_than_git_diff(self):
        pin = "3c0e57bcbfa28d66932ee702f4b7610a6e9f2db8"
        for rev in (pin, pin + "~3"):
            have = subprocess.run(
                ["git", "-C", REPO_ROOT, "cat-file", "-e", rev + "^{commit}"],
                capture_output=True)
            if have.returncode != 0:
                self.skipTest("pinned commit range not in this clone")
        raw = subprocess.run(
            ["git", "-C", REPO_ROOT, "diff", "--no-ext-diff", "--no-textconv",
             "--no-color", "-U3", f"{pin}~3...{pin}"],
            capture_output=True).stdout
        r = subprocess.run(
            [sys.executable, "-B", SCRIPT, "diff", pin + "~3", pin],
            cwd=REPO_ROOT, capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertLessEqual(len(r.stdout), len(raw))
        full = subprocess.run(
            [sys.executable, "-B", SCRIPT, "diff", "--max-bytes", "0",
             pin + "~3", pin],
            cwd=REPO_ROOT, capture_output=True)
        self.assertEqual(full.returncode, 0, full.stderr)
        self.assertLessEqual(len(full.stdout), 1.05 * len(raw))


class OneSidedTokenChangeTest(unittest.TestCase):
    """difftastic marks only the added token of `foo(a)` -> `foo(a, b)`; the
    old line must still be emitted as `-` and later hunks must keep their
    alignment, matching `git diff -U3` on starts, counts and lines."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="semdiff-onesided-")
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        subprocess.run(["git", "-c", "init.defaultBranch=main", "init", "-q",
                        self.repo], check=True, capture_output=True)
        git(self.repo, "config", "user.email", "t@example.com")
        git(self.repo, "config", "user.name", "Test")
        git(self.repo, "config", "commit.gpgsign", "false")
        old = ["foo(a)"] + [f"v{n} = {n}" for n in range(1, 30)]
        new = list(old)
        new[0] = "foo(a, b)"
        new[20] = "v20 = 99"
        self._write("m.py", "\n".join(old) + "\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "init")
        self._write("m.py", "\n".join(new) + "\n")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, rel, text):
        with open(os.path.join(self.repo, rel), "w") as fh:
            fh.write(text)

    @unittest.skipUnless(HAVE_DIFFT, "difftastic not installed")
    def test_difft_hunks_match_git_diff(self):
        rc, out, err = run_semdiff(self.repo, "diff", "HEAD")
        self.assertEqual(rc, 0, err)
        entry = {f["path"]: f for f in out["files"]}["m.py"]
        self.assertEqual(entry["engine"], "difft")
        want = semdiff._parse_unified_hunks(git(
            self.repo, "diff", "-U3", "HEAD", "--", "m.py").stdout)
        self.assertEqual(len(want), 2)
        self.assertEqual(entry["hunks"], want)


class GitHunkConstructionTest(unittest.TestCase):
    """Hunk boundaries and lines come from `git diff -U3` under difft too;
    difftastic only filters formatting-only hunks."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="semdiff-githunks-")
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        subprocess.run(["git", "-c", "init.defaultBranch=main", "init", "-q",
                        self.repo], check=True, capture_output=True)
        git(self.repo, "config", "user.email", "t@example.com")
        git(self.repo, "config", "user.name", "Test")
        git(self.repo, "config", "commit.gpgsign", "false")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, rel, text):
        with open(os.path.join(self.repo, rel), "w") as fh:
            fh.write(text)

    @unittest.skipUnless(HAVE_DIFFT, "difftastic not installed")
    def test_blank_line_insert_then_edit_matches_git(self):
        old = ["def a():", "    return 1", "", "def b(b):", "    x = 1"]
        old += [f"    y{n} = {n}" for n in range(30)]
        old += ["    return b + 1", "", "def c():", "    return 3"]
        new = list(old)
        new.insert(3, "")
        new[new.index("    return b + 1")] = "    return b + 2"
        self._write("m.py", "\n".join(old) + "\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "init")
        self._write("m.py", "\n".join(new) + "\n")
        rc, out, err = run_semdiff(self.repo, "diff", "HEAD")
        self.assertEqual(rc, 0, err)
        entry = {f["path"]: f for f in out["files"]}["m.py"]
        self.assertEqual(entry["engine"], "difft")
        want = semdiff._parse_unified_hunks(git(
            self.repo, "diff", "-U3", "HEAD", "--", "m.py").stdout)
        self.assertEqual(len(want), 2)
        # The blank-line-only hunk is formatting noise and may be dropped;
        # every hunk that is emitted is git's own, line-shifted starts and
        # all, and the real edit's hunk survives.
        self.assertTrue(entry["hunks"])
        for hunk in entry["hunks"]:
            self.assertIn(hunk, want)
        self.assertIn("+    return b + 2",
                      [l for h in entry["hunks"] for l in h["lines"]])

    @unittest.skipUnless(HAVE_DIFFT, "difftastic not installed")
    def test_reindent_only_emits_no_hunks(self):
        old = "def f(x):\n    if x:\n        return 1\n    return 2\n"
        new = "def f(x):\n  if x:\n    return 1\n  return 2\n"
        self._write("m.py", old)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "init")
        self._write("m.py", new)
        rc, out, err = run_semdiff(self.repo, "diff", "HEAD")
        self.assertEqual(rc, 0, err)
        entry = {f["path"]: f for f in out["files"]}.get("m.py")
        self.assertTrue(entry is None or entry["hunks"] == [], entry)


class EmptyEndpointTest(unittest.TestCase):
    """A file present at an endpoint with empty content is not a file absent
    from it. Emptying a tracked file is a modification, not a deletion, and
    writing into a tracked empty file is a modification, not an addition —
    both misreported while the blob reader answered ``""`` for either."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="semdiff-empty-")
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        subprocess.run(["git", "-c", "init.defaultBranch=main", "init", "-q",
                        self.repo], check=True, capture_output=True)
        git(self.repo, "config", "user.email", "t@example.com")
        git(self.repo, "config", "user.name", "Test")
        git(self.repo, "config", "commit.gpgsign", "false")
        self._write("emptied.py", "def gone():\n    return 1\n")
        self._write("filled.py", "")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "init")
        # The working tree: the non-empty file emptied, the empty file filled.
        self._write("emptied.py", "")
        self._write("filled.py", "def arrived():\n    return 2\n")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, rel, text):
        with open(os.path.join(self.repo, rel), "w") as fh:
            fh.write(text)

    def _kinds(self, **kwargs):
        rc, out, err = run_semdiff(self.repo, "diff", "HEAD", **kwargs)
        self.assertEqual(rc, 0, err)
        return {f["path"]: f["kind"] for f in out["files"]}

    def test_text_engine_classifies_both_as_modified(self):
        kinds = self._kinds(stub_difft=True, home=self.tmp)
        self.assertEqual(kinds.get("emptied.py"), "modified",
                         "an emptied tracked file was reported as deleted")
        self.assertEqual(kinds.get("filled.py"), "modified",
                         "a filled tracked empty file was reported as added")

    @unittest.skipUnless(HAVE_DIFFT, "difftastic not installed")
    def test_difft_engine_classifies_both_as_modified(self):
        kinds = self._kinds()
        self.assertEqual(kinds.get("emptied.py"), "modified",
                         "an emptied tracked file was reported as deleted")
        self.assertEqual(kinds.get("filled.py"), "modified",
                         "a filled tracked empty file was reported as added")


class StaleBaseTest(unittest.TestCase):
    """A local base behind its remote-tracking counterpart must resolve to
    that counterpart rather than being read literally — the defect this
    change fixes: a review diffing a stale local `main` reported findings in
    files the reviewed branch never touched. Built over a real local
    "remote": a bare origin, a throwaway work clone that advances it, and the
    clone under test, which only ever fetches (never pulls, merges, or
    checks out anything but its own branches)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="semdiff-stale-base-")
        self.origin = os.path.join(self.tmp, "origin.git")
        self.work = os.path.join(self.tmp, "work")
        self.clone = os.path.join(self.tmp, "clone")
        subprocess.run(["git", "init", "-q", "-b", "main", "--bare",
                        self.origin], check=True, capture_output=True)
        # Pin origin's HEAD explicitly: only `main` is ever pushed, so a
        # HEAD left to an ambient `init.defaultBranch` (e.g. `master` in
        # CI) would dangle, and the clone under test would then DWIM a
        # brand-new local `main` from an already-advanced `origin/main` —
        # silently erasing the stale-base setup below.
        subprocess.run(["git", "--git-dir", self.origin, "symbolic-ref",
                        "HEAD", "refs/heads/main"],
                       check=True, capture_output=True)

        # A throwaway work clone seeds origin's initial commit and later
        # advances it — a bare repo cannot be committed to directly.
        subprocess.run(["git", "clone", "-q", self.origin, self.work],
                       check=True, capture_output=True)
        git(self.work, "config", "user.email", "t@example.com")
        git(self.work, "config", "user.name", "Test")
        git(self.work, "config", "commit.gpgsign", "false")
        self._write(self.work, "keep.txt", "hello\n")
        git(self.work, "add", "-A")
        git(self.work, "commit", "-qm", "init")
        git(self.work, "checkout", "-q", "-B", "main")
        git(self.work, "push", "-q", "-u", "origin", "main")
        initial_sha = git(self.work, "rev-parse", "main").stdout.strip()

        # The clone under test: tracks origin/main, currently in sync. Its
        # local `main` is created explicitly at the pre-advance commit
        # rather than left to `git clone`/`checkout` DWIM, which — once
        # origin has moved on — would resolve to the wrong commit.
        subprocess.run(["git", "clone", "-q", self.origin, self.clone],
                       check=True, capture_output=True)
        git(self.clone, "config", "user.email", "t@example.com")
        git(self.clone, "config", "user.name", "Test")
        git(self.clone, "config", "commit.gpgsign", "false")
        git(self.clone, "checkout", "-q", "-B", "main", initial_sha)
        git(self.clone, "branch", "-q", "--set-upstream-to=origin/main",
            "main")

        # Advance origin by three commits through the work clone, without
        # ever fetching them into the clone under test.
        for n in range(3):
            self._write(self.work, f"advance{n}.txt", f"advance {n}\n")
            git(self.work, "add", "-A")
            git(self.work, "commit", "-qm", f"advance {n}")
        git(self.work, "push", "-q", "origin", "main")

        # Fetch in the clone: updates refs/remotes/origin/main only, leaving
        # the clone's local `main` three commits behind.
        git(self.clone, "fetch", "-q", "origin")

        # Cut `feature` from the advanced origin, with one commit of its
        # own, entirely locally — never pushed.
        git(self.clone, "checkout", "-q", "-b", "feature", "origin/main")
        self._write(self.clone, "feature.txt", "feature only\n")
        git(self.clone, "add", "-A")
        git(self.clone, "commit", "-qm", "feature edit")
        git(self.clone, "checkout", "-q", "main")

        # Precondition: the stale-base setup this fixture exists to build
        # must actually hold, or every test below would be testing
        # nothing — as happened in CI before this fixture was pinned.
        clone_main = git(self.clone, "rev-parse", "main").stdout.strip()
        clone_origin_main = git(self.clone, "rev-parse",
                                "origin/main").stdout.strip()
        self.assertNotEqual(
            clone_main, clone_origin_main,
            "fixture precondition failed: clone's main must be behind "
            "origin/main")
        behind = git(self.clone, "rev-list", "--count",
                     "main..origin/main").stdout.strip()
        self.assertEqual(
            behind, "3",
            "fixture precondition failed: clone's main must be exactly "
            "3 commits behind origin/main")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, repo, rel, text):
        path = os.path.join(repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(text)

    def test_stale_local_base_resolves_to_remote_tracking_counterpart(self):
        rc, out, err = run_semdiff(self.clone, "diff", "main", "feature")
        self.assertEqual(rc, 0, err)
        paths = {f["path"] for f in out["files"]}
        # Only feature's own commit — the three "advance" commits already
        # sit on origin/main, so they must not show up as feature's doing.
        self.assertEqual(paths, {"feature.txt"})
        origin_main = git(self.clone, "rev-parse", "origin/main").stdout.strip()
        self.assertNotEqual(out["base"], "main")
        self.assertEqual(out["base"], origin_main)

    def test_working_tree_mode_reports_only_the_edit(self):
        self._write(self.clone, "local_edit.txt", "edited\n")
        rc, out, err = run_semdiff(self.clone, "diff", "main")
        self.assertEqual(rc, 0, err)
        paths = {f["path"] for f in out["files"]}
        # Anchored on the fork point, not the resolved base's tip: the three
        # "advance" commits are the base's own advance, not local edits.
        self.assertEqual(paths, {"local_edit.txt"})

    def test_fully_qualified_ref_is_taken_as_given(self):
        rc, out, err = run_semdiff(self.clone, "diff", "refs/heads/main",
                                   "feature")
        self.assertEqual(rc, 0, err)
        paths = {f["path"] for f in out["files"]}
        # The literal local branch is used, not its remote-tracking
        # counterpart, so the three commits between it and `feature` are not
        # excluded from the comparison.
        self.assertEqual(paths, {"advance0.txt", "advance1.txt",
                                 "advance2.txt", "feature.txt"})


class CommitIdBaseTest(unittest.TestCase):
    """A commit id carries no local-branch counterpart to promote, so it is
    read exactly as given — the opt-out path, exercised with no remote at
    all to show promotion never even attempts to run."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="semdiff-commitid-base-")
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        subprocess.run(["git", "-c", "init.defaultBranch=main", "init", "-q",
                        self.repo], check=True, capture_output=True)
        git(self.repo, "config", "user.email", "t@example.com")
        git(self.repo, "config", "user.name", "Test")
        git(self.repo, "config", "commit.gpgsign", "false")
        self._write("base.txt", "base\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "init")
        git(self.repo, "checkout", "-q", "-b", "feature")
        self._write("feature.txt", "feature\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "feature edit")
        git(self.repo, "checkout", "-q", "main")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, rel, text):
        with open(os.path.join(self.repo, rel), "w") as fh:
            fh.write(text)

    def test_commit_id_base_resolves_unchanged(self):
        commit_id = git(self.repo, "rev-parse", "main").stdout.strip()
        rc, out, err = run_semdiff(self.repo, "diff", commit_id, "feature")
        self.assertEqual(rc, 0, err)
        self.assertEqual(out["base"], commit_id)
        paths = {f["path"] for f in out["files"]}
        self.assertEqual(paths, {"feature.txt"})


class UnresolvableBaseRefTest(unittest.TestCase):
    """An unknown or misspelled base ref must be named as such rather than
    blamed on history topology: `git merge-base` returning empty because the
    ref never resolved in the first place is a different failure than two
    refs that both resolve but share no common history."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="semdiff-unresolvable-base-")
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        subprocess.run(["git", "-c", "init.defaultBranch=main", "init", "-q",
                        self.repo], check=True, capture_output=True)
        git(self.repo, "config", "user.email", "t@example.com")
        git(self.repo, "config", "user.name", "Test")
        git(self.repo, "config", "commit.gpgsign", "false")
        self._write("keep.txt", "hello\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "init")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, rel, text):
        with open(os.path.join(self.repo, rel), "w") as fh:
            fh.write(text)

    def test_unknown_base_ref_named_not_unrelated_histories(self):
        rc, out, err = run_semdiff(self.repo, "diff", "no-such-ref")
        self.assertNotEqual(rc, 0, "an unresolvable base ref did not fail")
        self.assertIsNone(out, "an unresolvable base ref still emitted JSON")
        self.assertIn("no-such-ref", err)
        self.assertNotIn("unrelated histories", err.lower())


if __name__ == "__main__":
    unittest.main()
