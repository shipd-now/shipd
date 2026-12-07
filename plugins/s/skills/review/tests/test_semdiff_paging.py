#!/usr/bin/env python3
"""Tests for compact, byte-budgeted, pageable `semdiff` output and the
`semdiff files` line totals. Fixture repositories live in temp directories."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.normpath(os.path.join(HERE, "..", "scripts", "semdiff.py"))


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True,
                          text=True, check=True)


def raw_semdiff(repo, *args):
    """(returncode, raw stdout, stderr) of semdiff.py run inside ``repo``."""
    r = subprocess.run([sys.executable, "-B", SCRIPT, *args], cwd=repo,
                       capture_output=True, text=True)
    return r.returncode, r.stdout, r.stderr


def body(n, edit):
    """A 200-line file whose every 25th line is edited when ``edit``."""
    return "".join(
        f"line {i} {'EDIT' if edit and i % 25 == 0 else ''}\n"
        for i in range(1, 201))


class PagingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="semdiff-paging-")
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        subprocess.run(["git", "-c", "init.defaultBranch=main", "init", "-q",
                        self.repo], check=True, capture_output=True)
        git(self.repo, "config", "user.email", "t@example.com")
        git(self.repo, "config", "user.name", "Test")
        git(self.repo, "config", "commit.gpgsign", "false")
        for name in ("a.py", "b.py", "c.py"):
            self._write(name, body(0, False))
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "init")
        for name in ("a.py", "b.py", "c.py"):
            self._write(name, body(0, True))
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "edit")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, rel, text):
        with open(os.path.join(self.repo, rel), "w") as fh:
            fh.write(text)

    def _diff(self, *extra):
        rc, out, err = raw_semdiff(self.repo, "diff", "HEAD~1", "HEAD",
                                   *extra)
        self.assertEqual(rc, 0, err)
        return out, json.loads(out)

    def test_files_output_has_no_indentation(self):
        rc, out, err = raw_semdiff(self.repo, "files", "HEAD~1", "HEAD")
        self.assertEqual(rc, 0, err)
        self.assertNotIn("\n ", out)
        self.assertEqual(out.count("\n"), 1)

    def test_diff_output_has_no_indentation(self):
        raw, _ = self._diff()
        self.assertNotIn("\n ", raw)

    def test_max_bytes_truncates_and_marks(self):
        full_raw, full = self._diff("--max-bytes", "10000000")
        raw, out = self._diff("--max-bytes", "2000")
        self.assertLess(len(raw), len(full_raw))
        truncated = [f for f in out["files"] if f.get("truncated")]
        self.assertTrue(truncated)
        for f in truncated:
            self.assertIn("hunks_total", f)
            self.assertIn("lines_added", f)
            self.assertIn("lines_deleted", f)
            self.assertGreater(f["hunks_total"], len(f["hunks"]))
        self.assertEqual([f["path"] for f in out["files"]],
                         [f["path"] for f in full["files"]])
        self.assertEqual(out["summary"], full["summary"])

    def test_untruncated_files_are_unmarked(self):
        _, out = self._diff("--max-bytes", "10000000")
        self.assertFalse(any(f.get("truncated") for f in out["files"]))

    def test_file_not_in_diff_fails(self):
        rc, out, err = raw_semdiff(self.repo, "diff", "HEAD~1", "HEAD",
                                   "--file", "nope.py")
        self.assertNotEqual(rc, 0)
        self.assertIn("nope.py", err)

    def test_from_hunk_past_end_fails(self):
        rc, out, err = raw_semdiff(self.repo, "diff", "HEAD~1", "HEAD",
                                   "--file", "a.py", "--from-hunk", "999")
        self.assertNotEqual(rc, 0)
        self.assertIn("hunks_total", err)

    def test_file_from_hunk_pages(self):
        _, full = self._diff("--max-bytes", "10000000")
        full_a = [f for f in full["files"] if f["path"] == "a.py"][0]
        self.assertGreater(len(full_a["hunks"]), 2)
        _, out = self._diff("--file", "a.py", "--from-hunk", "1")
        self.assertEqual([f["path"] for f in out["files"]], ["a.py"])
        self.assertEqual(out["files"][0]["hunks"][0], full_a["hunks"][1])

    def test_oversized_first_hunk_still_emitted(self):
        self._write("big.py", "".join(f"old {i}\n" for i in range(3000)))
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "big")
        self._write("big.py", "".join(f"new {i}\n" for i in range(3000)))
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "big edit")
        _, out = self._diff("--max-bytes", "2000", "--file", "big.py",
                            "--from-hunk", "0")
        entry = out["files"][0]
        self.assertEqual(len(entry["hunks"]), 1)

    def test_new_file_content_survives_small_budget(self):
        self._write("fresh.py", "".join(
            f"value_{i} = '{'x' * 90}'\n" for i in range(500)))
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "fresh")
        _, out = self._diff("--max-bytes", "2000", "--file", "fresh.py")
        entry = out["files"][0]
        self.assertEqual(entry["kind"], "added")
        self.assertIn("content", entry)
        self.assertGreater(len(entry["content"]), 40000)

    def test_zero_max_bytes_disables_budget(self):
        _, out = self._diff("--max-bytes", "0")
        self.assertFalse(any(f.get("truncated") for f in out["files"]))
        self.assertTrue(all(f["hunks"] for f in out["files"]))

    def test_summary_totals_in_files(self):
        self._write("a.py", body(0, True) + "x1\nx2\nx3\nx4\nx5\n")
        lines = body(0, True).split("\n")
        self._write("b.py", "\n".join(lines[2:]))
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "totals")
        rc, out, err = raw_semdiff(self.repo, "files", "HEAD~1", "HEAD")
        self.assertEqual(rc, 0, err)
        summary = json.loads(out)["summary"]
        self.assertEqual(summary["insertions"], 5)
        self.assertEqual(summary["deletions"], 2)


    def _untracked_from_subdir(self):
        os.makedirs(os.path.join(self.repo, "sub"))
        self._write("root_new.txt", "one\ntwo\nthree\n")
        return os.path.join(self.repo, "sub")

    def test_untracked_root_file_counted_from_subdirectory(self):
        sub = self._untracked_from_subdir()
        rc, out, err = raw_semdiff(sub, "files", "HEAD")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["summary"]["insertions"], 3)
        self.assertIn("root_new.txt", data["cohorts"]["root"])

    def test_changed_paths_lists_root_relative_from_subdirectory(self):
        sub = self._untracked_from_subdir()
        sys.path.insert(0, os.path.dirname(SCRIPT))
        import semdiff
        old = os.getcwd()
        try:
            os.chdir(sub)
            self.assertIn("root_new.txt", semdiff.changed_paths(None, ["HEAD"]))
        finally:
            os.chdir(old)


if __name__ == "__main__":
    unittest.main()
