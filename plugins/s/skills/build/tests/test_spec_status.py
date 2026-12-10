#!/usr/bin/env python3
"""Tests for spec_status.py — spec lifecycle status and current-spec selection.

The CLI is driven as a black box via subprocess against a throwaway temp repo
root laid out as ``.shipd/planned/<change>/{plan.md,tasks.md}`` and passed
via ``--root`` — never against the real repo change dirs. Mirrors the
subprocess-against-temp-roots style of ``test_claim_task.py``."""

import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

# The harness exports these to switch the engine's store git off; the suite
# asserts the default behaviour, so run it (and its subprocesses) without them.
for _name in ("SHIPD_STORE_AUTOCOMMIT", "SHIPD_STORE_SYNC"):
    os.environ.pop(_name, None)

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.normpath(os.path.join(HERE, "..", "scripts", "spec_status.py"))

# The check-base tests compute expected content hashes with the very function
# the merge engine (and the verb) use, so a matching ``base:`` in a fixture
# delta stays matching regardless of the hash implementation.
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
import spec_common as sc  # noqa: E402
import spec_status as ss  # noqa: E402


class SpecStatusTestBase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="spec-status-test-")
        # Isolate $HOME so config resolution (the content directory, workspace
        # discovery) never reads the real home. Subclasses that drive the CLI
        # with an explicit env override their own HOME on top of this.
        self._base_home = tempfile.mkdtemp(prefix="spec-status-basehome-")
        self._old_home = os.environ.get("HOME")
        os.environ["HOME"] = self._base_home
        # Redirect flow-time-series capture (the write_status hook) to a
        # throwaway dir so no test writes to the real ~/.shipd/builds/flow.jsonl.
        # The CLI subprocesses inherit this env var.
        self.flow_dir = tempfile.mkdtemp(prefix="spec-status-flow-")
        self._old_flow = os.environ.get("AM_FLOW_LOG_DIR")
        os.environ["AM_FLOW_LOG_DIR"] = self.flow_dir

    def tearDown(self):
        if self._old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = self._old_home
        if self._old_flow is None:
            os.environ.pop("AM_FLOW_LOG_DIR", None)
        else:
            os.environ["AM_FLOW_LOG_DIR"] = self._old_flow
        shutil.rmtree(self.flow_dir, ignore_errors=True)
        shutil.rmtree(self._base_home, ignore_errors=True)
        shutil.rmtree(self.root, ignore_errors=True)

    def flow_records(self):
        """Every flow.jsonl record captured under this test's flow dir."""
        path = os.path.join(self.flow_dir, "flow.jsonl")
        records = []
        try:
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if line:
                        records.append(json.loads(line))
        except OSError:
            pass
        return records

    def declare_workspace(self, registry=None, root=None):
        """Declare ``registry`` (default ``{}``) as the ``workspace`` object in
        ``<root>/.shipd-config.json`` — the config-file workspace marker."""
        target = root if root is not None else self.root
        data = {"workspace": registry if registry is not None else {}}
        with open(os.path.join(target, ".shipd-config.json"), "w",
                  encoding="utf-8") as fh:
            json.dump(data, fh)

    # -- fixture helpers ---------------------------------------------------

    def make_change(self, change, status=None, tasks=None):
        """Create .shipd/planned/<change>/ with an optional plan header
        and optional tasks.md body."""
        cdir = os.path.join(self.root, ".shipd", "planned", change)
        os.makedirs(cdir)
        if status is not None:
            with open(os.path.join(cdir, "plan.md"), "w",
                      encoding="utf-8") as fh:
                fh.write("# %s\nStatus: %s\n\n## Idea\nA summary.\n\n"
                         "### Motivation\nBecause.\n\n"
                         "### Details\nThe changes.\n\n"
                         "### Non-goals\nNot that.\n\n"
                         "## Implementation\nCarefully.\n"
                         % (change, status))
        if tasks is not None:
            with open(os.path.join(cdir, "tasks.md"), "w",
                      encoding="utf-8") as fh:
                fh.write(tasks)
        return cdir

    def write_plan(self, change, text):
        cdir = os.path.join(self.root, ".shipd", "planned", change)
        os.makedirs(cdir, exist_ok=True)
        with open(os.path.join(cdir, "plan.md"), "w",
                  encoding="utf-8") as fh:
            fh.write(text)

    def read_plan(self, change):
        path = os.path.join(
            self.root, ".shipd", "planned", change, "plan.md")
        with open(path, encoding="utf-8") as fh:
            return fh.read()

    def make_valid_delta(self, change):
        """Add a lint-clean delta spec so ``lint_change`` reports no errors —
        needed for the transition guards, which require a change to validate
        before ``ready``/``active``/``complete``/``verified`` may be set."""
        specs = os.path.join(
            self.root, ".shipd", "planned", change, "specs", "example")
        os.makedirs(specs, exist_ok=True)
        with open(os.path.join(specs, "spec.md"), "w",
                  encoding="utf-8") as fh:
            fh.write(
                "## ADDED Requirements\n\n"
                "### Requirement: Example\n"
                "id: example\n\n"
                "The system SHALL do a thing.\n\n"
                "#### Scenario: It works\n"
                "- **WHEN** something happens\n"
                "- **THEN** it is handled\n")

    def cli(self, *args):
        return subprocess.run(
            ["python3", SCRIPT, "--root", self.root, *args],
            capture_output=True, text=True)

    def state(self):
        path = os.path.join(self.root, ".shipd", "state.json")
        if not os.path.exists(path):
            return None
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)


class UseCurrentTest(SpecStatusTestBase):
    def test_use_current_round_trip(self):
        self.make_change("dark-mode", status="ready")
        r = self.cli("use", "dark-mode")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "dark-mode")
        self.assertEqual(self.state(), {"current_spec": "dark-mode"})

        cur = self.cli("current")
        self.assertEqual(cur.returncode, 0)
        self.assertEqual(cur.stdout.strip(), "dark-mode")

    def test_current_empty_when_none_selected(self):
        cur = self.cli("current")
        self.assertEqual(cur.returncode, 0)
        self.assertEqual(cur.stdout.strip(), "")

    def test_unknown_change_rejected_and_selection_unchanged(self):
        self.make_change("real-one", status="ready")
        self.assertEqual(self.cli("use", "real-one").returncode, 0)

        bad = self.cli("use", "ghost")
        self.assertEqual(bad.returncode, 1)
        self.assertIn("Error:", bad.stderr)
        # Previous selection is unchanged.
        self.assertEqual(self.state(), {"current_spec": "real-one"})

    def test_completed_change_is_not_selectable(self):
        # Applied changes live in the sibling .shipd/completed/, not .shipd/planned/,
        # so `use` must reject a completed change name.
        os.makedirs(os.path.join(
            self.root, ".shipd", "completed", "2026-07-25-done-change"))
        bad = self.cli("use", "2026-07-25-done-change")
        self.assertEqual(bad.returncode, 1)
        self.assertIn("Error:", bad.stderr)

    # -- local-state ignore enforcement (statusline current-spec-selection) --

    def _git(self, *args):
        subprocess.run(["git", *args], capture_output=True, text=True,
                       check=True)

    def _init_repo(self):
        self._git("init", "-q", self.root)

    def _commit_all(self, subject):
        self._git("-C", self.root, "add", "-A")
        self._git("-C", self.root, "-c", "user.name=t", "-c",
                  "user.email=t@x", "commit", "-q", "-m", subject)

    def _ls_files(self, *paths):
        result = subprocess.run(
            ["git", "-C", self.root, "ls-files", "--", *paths],
            capture_output=True, text=True, check=True)
        return result.stdout.strip()

    def _write_state(self, body):
        os.makedirs(os.path.join(self.root, ".shipd"), exist_ok=True)
        with open(os.path.join(self.root, ".shipd", "state.json"), "w",
                  encoding="utf-8") as fh:
            fh.write(body)

    def _gitignore(self):
        path = os.path.join(self.root, ".gitignore")
        if not os.path.exists(path):
            return None
        with open(path, encoding="utf-8") as fh:
            return fh.read()

    def test_use_seeds_ignore_rules_and_untracks_a_tracked_state_file(self):
        self._init_repo()
        self._write_state('{"current_spec": "old"}\n')
        self._commit_all("seed")
        self.make_change("dark-mode", status="ready")
        r = self.cli("use", "dark-mode")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "dark-mode")
        self.assertIn("untracked .shipd/state.json", r.stderr)
        body = self._gitignore()
        self.assertIn(".shipd/state.json", body)
        self.assertIn(".shipd/autopilot/", body)
        self.assertEqual(self._ls_files(".shipd/state.json"), "")
        self.assertEqual(self.state(), {"current_spec": "dark-mode"})

    def test_use_leaves_present_rules_alone(self):
        self._init_repo()
        with open(os.path.join(self.root, ".gitignore"), "w",
                  encoding="utf-8") as fh:
            fh.write(".shipd/state.json\n.shipd/autopilot/\n")
        before = self._gitignore()
        self.make_change("dark-mode", status="ready")
        r = self.cli("use", "dark-mode")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(self._gitignore(), before)
        self.assertEqual(r.stderr, "")

    def test_use_outside_a_checkout_still_records(self):
        self.assertFalse(os.path.exists(os.path.join(self.root, ".git")))
        self.make_change("dark-mode", status="ready")
        r = self.cli("use", "dark-mode")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "dark-mode")
        self.assertEqual(self.state(), {"current_spec": "dark-mode"})


class ShowTest(SpecStatusTestBase):
    def test_show_status_and_progress(self):
        self.make_change(
            "feat", status="active",
            tasks="## 1\n- [x] 1.1 done\n- [ ] 1.2 todo\n- [~] 1.3 wip\n")
        r = self.cli("show", "feat")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "feat: active (1/3 tasks)")

    def test_show_prints_plan_stamp_lines(self):
        # The stamp keys are in METADATA_KEYS, so `show` prints them through
        # its existing metadata filter (shipd-spec-format
        # plan-header-metadata-lines).
        sha = "076a9effc1acd6acbf99b2c2209d1998fe5ab9fe"
        self.write_plan(
            "feat",
            "# feat\nStatus: ready\nEpic: e\nPlanned-at: %s\n"
            "Gated-hash: 9851e28d228d\n\n## Idea\nA summary.\n" % sha)
        r = self.cli("show", "feat")
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertIn("Epic: e", lines)
        self.assertIn("Planned-at: %s" % sha, lines)
        self.assertIn("Gated-hash: 9851e28d228d", lines)

    def test_show_omits_counts_without_tasks(self):
        self.make_change("feat", status="ready")
        r = self.cli("show", "feat")
        self.assertEqual(r.stdout.strip(), "feat: ready")

    def test_show_question_mark_for_missing_header(self):
        self.write_plan("feat", "no header here at all\n")
        r = self.cli("show", "feat")
        self.assertEqual(r.stdout.strip(), "feat: ?")

    def test_show_defaults_to_selection(self):
        self.make_change("feat", status="draft")
        self.cli("use", "feat")
        r = self.cli("show")
        self.assertEqual(r.stdout.strip(), "feat: draft")


class SetStatusTest(SpecStatusTestBase):
    def test_set_status_rewrites_existing_status(self):
        self.make_change("feat", status="ready")
        self.make_valid_delta("feat")
        r = self.cli("set-status", "active", "feat")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "active")
        self.assertIn("Status: active", self.read_plan("feat"))
        self.assertNotIn("Status: ready", self.read_plan("feat"))

    def test_set_status_invalid_value_writes_nothing(self):
        self.make_change("feat", status="ready")
        self.make_valid_delta("feat")
        before = self.read_plan("feat")
        r = self.cli("set-status", "in-progress", "feat")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Error:", r.stderr)
        self.assertEqual(self.read_plan("feat"), before)

    def test_set_status_inserts_header_when_absent(self):
        # draft has no guards, so a bare plan can still receive a header.
        self.write_plan("feat", "## Why\nreasons\n")
        r = self.cli("set-status", "draft", "feat")
        self.assertEqual(r.returncode, 0)
        text = self.read_plan("feat")
        self.assertTrue(text.startswith("# feat\nStatus: draft\n"))
        self.assertIn("## Why", text)

    def test_set_status_no_selection_errors(self):
        r = self.cli("set-status", "active")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Error:", r.stderr)

    def test_set_status_missing_plan_errors(self):
        # Change dir exists but carries no plan.md → the error names plan.md.
        self.make_change("feat")
        r = self.cli("set-status", "draft", "feat")
        self.assertEqual(r.returncode, 1)
        self.assertIn("plan.md not found for change 'feat'", r.stderr)


class GuardTest(SpecStatusTestBase):
    def test_complete_refused_while_tasks_open(self):
        # 7 of 10 done, 1 in progress → complete is refused (exit 3).
        self.make_change(
            "feat", status="active",
            tasks="## 1\n"
                  "- [x] a [req: example]\n- [x] b [req: example]\n"
                  "- [x] c [req: example]\n- [x] d [req: example]\n"
                  "- [x] e [req: example]\n- [x] f [req: example]\n"
                  "- [x] g [req: example]\n- [ ] h [req: example]\n"
                  "- [ ] i [req: example]\n- [~] j [req: example]\n")
        self.make_valid_delta("feat")
        before = self.read_plan("feat")
        r = self.cli("set-status", "complete", "feat")
        self.assertEqual(r.returncode, 3)
        self.assertTrue(r.stderr.startswith("Refused: "))
        self.assertIn("7/10 done", r.stderr)
        self.assertEqual(self.read_plan("feat"), before)

    def test_ready_refused_when_change_does_not_validate(self):
        # No specs/ dir → lint_change reports errors → ready is refused.
        self.make_change("feat", status="draft")
        before = self.read_plan("feat")
        r = self.cli("set-status", "ready", "feat")
        self.assertEqual(r.returncode, 3)
        self.assertTrue(r.stderr.startswith("Refused: "))
        # The individual validation errors follow the reason line.
        self.assertIn("delta specs", r.stderr)
        self.assertEqual(self.read_plan("feat"), before)

    def test_force_bypasses_guards(self):
        self.make_change(
            "feat", status="active",
            tasks="## 1\n- [x] a\n- [ ] b\n")
        r = self.cli("set-status", "complete", "feat", "--force")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "complete")
        self.assertIn("Status: complete", self.read_plan("feat"))

    def test_force_still_rejects_invalid_value(self):
        self.make_change(
            "feat", status="active",
            tasks="## 1\n- [ ] a\n")
        before = self.read_plan("feat")
        r = self.cli("set-status", "done", "feat", "--force")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Error:", r.stderr)
        self.assertEqual(self.read_plan("feat"), before)

    def test_draft_target_needs_no_guards(self):
        # Structurally invalid (no specs/ dir), but draft has no guards.
        self.make_change("feat", status="active")
        r = self.cli("set-status", "draft", "feat")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "draft")
        self.assertIn("Status: draft", self.read_plan("feat"))


class RejectedStatusTest(SpecStatusTestBase):
    """The sixth lifecycle status ``rejected`` (spec-status
    status-lifecycle-stages, transition-guards, status-cli): the
    context-sufficiency gate's parking state. ``set-status rejected`` carries
    no structural guard, ``sync`` never re-derives a rejected plan, and the
    invalid-value error still names all six statuses.

    Written test-first; expected to FAIL until ``rejected`` joins ``STATUSES``
    in ``spec_status.py`` (task 1.2)."""

    def test_set_status_rejected_needs_no_structural_validity(self):
        # No specs/ dir → the change fails structural validation, yet targeting
        # `rejected` requires nothing, so the write succeeds (exit 0).
        self.make_change("feat", status="draft")
        r = self.cli("set-status", "rejected", "feat")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "rejected")
        self.assertIn("Status: rejected", self.read_plan("feat"))

    def test_sync_leaves_rejected_untouched(self):
        # All tasks done would derive `complete`; a rejected plan is left as-is.
        self.make_change(
            "feat", status="rejected",
            tasks="## 1\n- [x] 1.1 done\n- [x] 1.2 done\n")
        r = self.cli("sync", "feat")
        self.assertEqual(r.stdout.strip(), "rejected")
        self.assertIn("Status: rejected", self.read_plan("feat"))

    def test_set_status_unknown_value_names_all_six(self):
        self.make_change("feat", status="draft")
        before = self.read_plan("feat")
        r = self.cli("set-status", "bogus", "feat")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Error:", r.stderr)
        for status in ("draft", "ready", "active", "complete", "verified",
                       "rejected"):
            self.assertIn(status, r.stderr)
        self.assertEqual(self.read_plan("feat"), before)


class ValidateTest(SpecStatusTestBase):
    def test_validate_ok_on_valid_change(self):
        self.make_change("feat", status="ready")
        self.make_valid_delta("feat")
        r = self.cli("validate", "feat")
        self.assertEqual(r.returncode, 0)
        self.assertIn("OK", r.stdout)

    def test_validate_reports_errors_on_invalid_change(self):
        self.make_change("feat", status="ready")  # no specs/ dir
        r = self.cli("validate", "feat")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("ERROR", r.stderr)


class StatusVerbTest(SpecStatusTestBase):
    def test_status_prints_bare_value(self):
        self.make_change("feat", status="active")
        r = self.cli("status", "feat")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "active")

    def test_status_question_mark_when_missing_or_invalid(self):
        self.write_plan("feat", "no header here at all\n")
        r = self.cli("status", "feat")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "?")

    def test_status_defaults_to_selection(self):
        self.make_change("feat", status="ready")
        self.cli("use", "feat")
        r = self.cli("status")
        self.assertEqual(r.stdout.strip(), "ready")


class SyncTest(SpecStatusTestBase):
    def test_sync_ready_to_active(self):
        self.make_change(
            "feat", status="ready",
            tasks="## 1\n- [x] 1.1 done\n- [ ] 1.2 todo\n")
        r = self.cli("sync", "feat")
        self.assertEqual(r.stdout.strip(), "active")
        self.assertIn("Status: active", self.read_plan("feat"))

    def test_sync_active_to_complete(self):
        self.make_change(
            "feat", status="active",
            tasks="## 1\n- [x] 1.1 done\n- [x] 1.2 done\n")
        r = self.cli("sync", "feat")
        self.assertEqual(r.stdout.strip(), "complete")
        self.assertIn("Status: complete", self.read_plan("feat"))

    def test_sync_demotes_complete_to_active(self):
        # A task was released (back to unchecked) after reaching complete.
        self.make_change(
            "feat", status="complete",
            tasks="## 1\n- [x] 1.1 done\n- [ ] 1.2 todo\n")
        r = self.cli("sync", "feat")
        self.assertEqual(r.stdout.strip(), "active")
        self.assertIn("Status: active", self.read_plan("feat"))

    def test_sync_ready_when_none_started(self):
        self.make_change(
            "feat", status="active",
            tasks="## 1\n- [ ] 1.1 todo\n- [ ] 1.2 todo\n")
        r = self.cli("sync", "feat")
        self.assertEqual(r.stdout.strip(), "ready")

    def test_sync_leaves_draft_untouched(self):
        self.make_change(
            "feat", status="draft",
            tasks="## 1\n- [x] 1.1 done\n- [x] 1.2 done\n")
        r = self.cli("sync", "feat")
        self.assertEqual(r.stdout.strip(), "draft")
        self.assertIn("Status: draft", self.read_plan("feat"))

    def test_sync_leaves_verified_untouched(self):
        self.make_change(
            "feat", status="verified",
            tasks="## 1\n- [ ] 1.1 todo\n- [ ] 1.2 todo\n")
        r = self.cli("sync", "feat")
        self.assertEqual(r.stdout.strip(), "verified")
        self.assertIn("Status: verified", self.read_plan("feat"))

    def test_sync_no_selection_errors(self):
        r = self.cli("sync")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Error:", r.stderr)


class MetadataPreservationTest(SpecStatusTestBase):
    """Header metadata survives status writes and surfaces in ``show``
    (spec-status metadata-preserving-status-writes)."""

    PLAN = ("# feat\nStatus: ready\nProfile: lite\nTheme: reliability\n\n"
            "## Idea\nA summary.\n\n### Motivation\nWhy.\n\n"
            "### Details\nThe changes.\n\n### Non-goals\nNot that.\n\n"
            "## Implementation\nHow.\n")

    def test_set_status_preserves_metadata_byte_for_byte(self):
        self.write_plan("feat", self.PLAN)
        # draft has no guards, so no delta setup is needed.
        r = self.cli("set-status", "draft", "feat")
        self.assertEqual(r.returncode, 0)
        text = self.read_plan("feat")
        self.assertIn("Status: draft", text)
        self.assertNotIn("Status: ready", text)
        # The metadata block is untouched, byte-for-byte.
        self.assertIn("Profile: lite\nTheme: reliability\n", text)

    def test_show_displays_metadata(self):
        self.write_plan("feat", self.PLAN)
        r = self.cli("show", "feat")
        self.assertEqual(r.returncode, 0)
        self.assertIn("Profile: lite", r.stdout)
        self.assertIn("Theme: reliability", r.stdout)


class BoardLaneTest(unittest.TestCase):
    """The shared state→lane projection ``spec_status.board_lane`` (spec-status
    epic-status-verbs): a member's lane derives from its state alone, and the
    dashboard's ``flow_lane`` consumes the very same function so the board and
    the epic report cannot drift. Pure — driven by direct import, no CLI.

    Written test-first; expected to FAIL until ``board_lane`` lands in
    ``spec_status.py`` (task 1.2)."""

    def test_archived_is_shipped(self):
        self.assertEqual(ss.board_lane("archived"), "shipped")

    def test_ready_is_ready(self):
        self.assertEqual(ss.board_lane("ready"), "ready")

    def test_unplanned_is_unplanned(self):
        self.assertEqual(ss.board_lane("unplanned"), "unplanned")

    def test_every_other_state_is_building(self):
        for state in ("draft", "active", "complete", "verified", "rejected",
                      "?"):
            self.assertEqual(ss.board_lane(state), "building", state)

    # ``dashboard.flow_lane``'s delegation to this projection is asserted in
    # ``tests_textual/test_dashboard.py`` — importing ``dashboard`` needs
    # ``textual``, which this stdlib-only suite never installs.


class EpicVerbTest(SpecStatusTestBase):
    """The three epic status verbs (spec-status epic-status-verbs):
    ``epic-show``, ``epic-sync``, ``epic-set-status``.

    Written test-first; expected to FAIL until the verbs land in
    ``spec_status.py`` (task 2.2)."""

    def make_epic(self, slug, status="draft", metadata=None, rows=None,
                  root=None):
        """Write .shipd/epics/<slug>/epic.md with a conforming header and stub
        table. ``metadata`` is a list of ``Key: value`` header lines; ``rows``
        is a list of (slug, description, (r1, r2, r3, r4)) tuples. ``root``
        defaults to the invocation root — pass a worktree root to author the
        epic there instead."""
        edir = os.path.join(root if root is not None else self.root,
                            ".shipd", "epics", slug)
        os.makedirs(edir, exist_ok=True)
        if rows is None:
            rows = [("csv-export", "Export as CSV",
                     ("low", "medium", "low", "low"))]
        table = [
            "| Change | Description | Code | Integration | Unknowns | Risk |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for rslug, desc, ratings in rows:
            # An empty ``ratings`` emits a row with no rating cells at all —
            # the "row carries no rating" fixture the report renders as `?`.
            table.append("| %s |" % " | ".join([rslug, desc] + list(ratings)))
        header = ["# %s" % slug, "Status: %s" % status]
        if metadata:
            header.extend(metadata)
        text = ("\n".join(header) + "\n\n"
                "## Introduction\n\nWhy it matters.\n\n"
                "### Non-goals\n\n- Not that.\n\n"
                "## Decisions\n\nWhy.\n\n"
                "## Design\n\nHow.\n\n"
                "## Changes\n\n" + "\n".join(table) + "\n")
        with open(os.path.join(edir, "epic.md"), "w", encoding="utf-8") as fh:
            fh.write(text)
        return edir

    def make_worktree_epic(self, worktree, slug, status="ready", metadata=None,
                           rows=None):
        """Author an epic inside ``.worktrees/<worktree>``'s content directory —
        an epic born in its own worktree, invisible to a root-only probe — and
        return that worktree root."""
        wt = os.path.join(self.root, ".worktrees", worktree)
        os.makedirs(wt, exist_ok=True)
        if rows is None:
            rows = [("member-a", "A", ("low",) * 4)]
        self.make_epic(slug, status=status, metadata=metadata, rows=rows,
                       root=wt)
        return wt

    def make_broken_worktree(self, worktree):
        """A worktree whose content-directory configuration cannot be read."""
        wt = os.path.join(self.root, ".worktrees", worktree)
        os.makedirs(wt, exist_ok=True)
        with open(os.path.join(wt, ".shipd-config.json"), "w",
                  encoding="utf-8") as fh:
            fh.write("{not valid json")
        return wt

    def write_epic_raw(self, slug, text):
        edir = os.path.join(self.root, ".shipd", "epics", slug)
        os.makedirs(edir, exist_ok=True)
        with open(os.path.join(edir, "epic.md"), "w", encoding="utf-8") as fh:
            fh.write(text)

    def read_epic(self, slug):
        with open(os.path.join(self.root, ".shipd", "epics", slug, "epic.md"),
                  encoding="utf-8") as fh:
            return fh.read()

    def make_completed(self, slug, date="2026-01-01"):
        os.makedirs(os.path.join(
            self.root, ".shipd", "completed", "%s-%s" % (date, slug)))

    # -- the board-shaped epic report --------------------------------------

    LANES = ("UNPLANNED", "READY", "BUILDING", "SHIPPED")

    def lane_headers(self, out):
        """The report's ``<LANE> (<count>)`` header lines, in order."""
        return [ln for ln in out.splitlines()
                if ln.split(" ")[0] in self.LANES and not ln.startswith(" ")]

    def member_line(self, out, slug):
        """The indented member row for ``slug``, or None when absent."""
        for line in out.splitlines():
            if line.startswith("  ") and line.split()[:1] == [slug]:
                return line
        return None

    def member_state(self, out, slug):
        """The state field of ``slug``'s member row (None when it has none)."""
        line = self.member_line(out, slug)
        return None if line is None else line.split()[1]

    def lane_of(self, out, slug):
        """The lane header ``slug``'s member row falls under."""
        lane = None
        for line in out.splitlines():
            if not line.startswith(" ") and line.split(" ")[0] in self.LANES:
                lane = line.split(" ")[0]
            elif line.startswith("  ") and line.split()[:1] == [slug]:
                return lane
        return None

    def test_epic_show_keeps_status_and_metadata_header(self):
        # Byte-compatible with the pre-report epic-show: the status line first,
        # then the epic's metadata lines.
        self.make_epic(
            "reporting-overhaul", status="active",
            metadata=["Theme: reliability", "Initiative: mvp-readiness"],
            rows=[("csv-export", "CSV", ("low",) * 4)])
        r = self.cli("epic-show", "reporting-overhaul")
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(lines[0], "reporting-overhaul: active")
        self.assertEqual(lines[1], "Theme: reliability")
        self.assertEqual(lines[2], "Initiative: mvp-readiness")

    def test_epic_show_renders_the_prd_metadata_line(self):
        # `PRD:` is a recognized epic metadata key, so the generic metadata
        # rendering carries it through untouched.
        self.make_epic(
            "reporting-overhaul", status="active",
            metadata=["Theme: reliability", "PRD: mobile-push"],
            rows=[("csv-export", "CSV", ("low",) * 4)])
        r = self.cli("epic-show", "reporting-overhaul")
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(lines[0], "reporting-overhaul: active")
        self.assertEqual(lines[1], "Theme: reliability")
        self.assertEqual(lines[2], "PRD: mobile-push")

    def test_epic_show_groups_members_into_board_lanes(self):
        self.make_epic(
            "reporting-overhaul", status="active",
            metadata=["Theme: reliability", "Initiative: mvp-readiness"],
            rows=[
                ("csv-export", "CSV", ("low", "low", "low", "low")),
                ("pdf-export", "PDF", ("high", "high", "high", "high")),
                ("new-thing", "TBD", ("low", "low", "low", "low")),
            ])
        self.make_completed("csv-export")          # archived
        self.make_change("pdf-export", status="active")  # planned, active
        # new-thing has neither a completed nor a planned dir → unplanned.
        r = self.cli("epic-show", "reporting-overhaul")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout
        self.assertEqual(self.lane_of(out, "csv-export"), "SHIPPED")
        self.assertEqual(self.lane_of(out, "pdf-export"), "BUILDING")
        self.assertEqual(self.lane_of(out, "new-thing"), "UNPLANNED")
        self.assertEqual(self.member_state(out, "csv-export"), "archived")
        self.assertEqual(self.member_state(out, "pdf-export"), "active")
        self.assertEqual(self.member_state(out, "new-thing"), "unplanned")

    def test_epic_show_lanes_print_in_board_order_with_counts(self):
        self.make_epic(
            "e", status="active",
            rows=[("csv-export", "CSV", ("low",) * 4),
                  ("new-thing", "TBD", ("low",) * 4)])
        self.make_completed("csv-export")
        r = self.cli("epic-show", "e")
        self.assertEqual(r.returncode, 0, r.stderr)
        # Board order, every lane present — empty ones included.
        self.assertEqual(
            self.lane_headers(r.stdout),
            ["UNPLANNED (1)", "READY (0)", "BUILDING (0)", "SHIPPED (1)"])

    def test_epic_show_empty_lane_has_no_member_lines(self):
        self.make_epic(
            "e", status="ready",
            rows=[("new-thing", "TBD", ("low",) * 4)])
        r = self.cli("epic-show", "e")
        lines = r.stdout.splitlines()
        idx = lines.index("READY (0)")
        # The next line is the following lane header, not a member row.
        self.assertEqual(lines[idx + 1], "BUILDING (0)")

    def test_epic_show_reports_shipped_progress(self):
        rows = [("m-%d" % i, "M%d" % i, ("low",) * 4) for i in range(7)]
        self.make_epic("e", status="active", rows=rows)
        self.make_completed("m-0")
        self.make_completed("m-1")
        r = self.cli("epic-show", "e")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("shipped 2/7", r.stdout.splitlines())

    def test_epic_show_member_line_carries_risk_rating(self):
        # The risk is the stub table's last rating cell.
        self.make_epic(
            "e", status="ready",
            rows=[("member-a", "A", ("low", "medium", "low", "high"))])
        r = self.cli("epic-show", "e")
        line = self.member_line(r.stdout, "member-a")
        self.assertIsNotNone(line)
        self.assertEqual(line.split(), ["member-a", "unplanned", "risk", "high"])

    def test_epic_show_member_without_ratings_reports_question_mark_risk(self):
        self.make_epic("e", status="ready", rows=[("member-a", "A", ())])
        r = self.cli("epic-show", "e")
        line = self.member_line(r.stdout, "member-a")
        self.assertIsNotNone(line)
        self.assertEqual(line.split(), ["member-a", "unplanned", "risk", "?"])

    # -- epic-sync ---------------------------------------------------------

    def test_epic_sync_ready_when_nothing_started(self):
        self.make_epic(
            "e", status="ready",
            rows=[("member-a", "A", ("low",) * 4),
                  ("member-b", "B", ("low",) * 4)])
        # Both members unplanned → nothing started → ready.
        r = self.cli("epic-sync", "e")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "ready")
        self.assertIn("Status: ready", self.read_epic("e"))

    def test_epic_sync_active_from_one_started_member(self):
        self.make_epic(
            "e", status="ready",
            rows=[("member-a", "A", ("low",) * 4),
                  ("member-b", "B", ("low",) * 4)])
        self.make_change("member-a", status="active")
        r = self.cli("epic-sync", "e")
        self.assertEqual(r.stdout.strip(), "active")
        self.assertIn("Status: active", self.read_epic("e"))

    def test_epic_sync_complete_when_all_archived(self):
        self.make_epic(
            "e", status="active",
            rows=[("member-a", "A", ("low",) * 4),
                  ("member-b", "B", ("low",) * 4)])
        self.make_completed("member-a")
        self.make_completed("member-b")
        r = self.cli("epic-sync", "e")
        self.assertEqual(r.stdout.strip(), "complete")
        self.assertIn("Status: complete", self.read_epic("e"))

    def test_epic_sync_never_touches_draft(self):
        self.make_epic(
            "e", status="draft",
            rows=[("member-a", "A", ("low",) * 4)])
        self.make_completed("member-a")  # would derive complete if not draft
        r = self.cli("epic-sync", "e")
        self.assertEqual(r.stdout.strip(), "draft")
        self.assertIn("Status: draft", self.read_epic("e"))

    # -- epic-sync's token breakdown aggregation ---------------------------

    def make_completed_tasks(self, slug, table=None, date="2026-01-01"):
        """An archived change whose ``tasks.md`` optionally ends with a
        ``## Token usage breakdown`` section. ``table`` is a list of
        ``(tool, calls, output)`` rows; ``None`` writes no section at all."""
        cdir = os.path.join(self.root, ".shipd", "completed",
                            "%s-%s" % (date, slug))
        os.makedirs(cdir, exist_ok=True)
        body = "## 1. Work\n\n- [x] 1.1 [req: r] Do it\n"
        if table is not None:
            lines = ["## Token usage breakdown", "",
                     "| Tool | Calls | Output tokens |", "| --- | --- | --- |"]
            total_calls = 0
            total_output = 0
            for tool, calls, output in table:
                total_calls += calls
                total_output += output
                lines.append("| %s | %d | %d |" % (tool, calls, output))
            lines.append("| **Total** | %d | %d |" % (total_calls, total_output))
            body += "\n" + "\n".join(lines) + "\n"
        with open(os.path.join(cdir, "tasks.md"), "w", encoding="utf-8") as fh:
            fh.write(body)
        return cdir

    def test_epic_sync_sums_member_tables_into_the_epic(self):
        self.make_epic(
            "e", status="active",
            rows=[("member-a", "A", ("low",) * 4),
                  ("member-b", "B", ("low",) * 4)])
        self.make_completed_tasks("member-a", table=[("Bash", 1, 100)])
        self.make_completed_tasks("member-b", table=[("Bash", 1, 100)])
        r = self.cli("epic-sync", "e")
        self.assertEqual(r.returncode, 0)
        text = self.read_epic("e")
        self.assertIn("## Token usage breakdown", text)
        self.assertIn("| Bash | 2 | 200 |", text)
        self.assertIn("| **Total** | 2 | 200 |", text)
        # The section is trailing: nothing follows it.
        self.assertLess(text.index("## Changes"),
                        text.index("## Token usage breakdown"))

    def test_epic_sync_breakdown_is_idempotent(self):
        self.make_epic(
            "e", status="active",
            rows=[("member-a", "A", ("low",) * 4),
                  ("member-b", "B", ("low",) * 4)])
        self.make_completed_tasks("member-a", table=[("Bash", 1, 100),
                                                     ("Read", 2, 40)])
        self.make_completed_tasks("member-b", table=[("Bash", 1, 100)])
        self.cli("epic-sync", "e")
        first = self.read_epic("e")
        self.cli("epic-sync", "e")
        self.assertEqual(self.read_epic("e"), first)

    def test_epic_sync_member_without_a_table_contributes_nothing(self):
        self.make_epic(
            "e", status="active",
            rows=[("member-a", "A", ("low",) * 4),
                  ("member-b", "B", ("low",) * 4)])
        self.make_completed_tasks("member-a", table=[("Bash", 1, 100)])
        self.make_completed_tasks("member-b", table=None)
        r = self.cli("epic-sync", "e")
        self.assertEqual(r.returncode, 0)
        text = self.read_epic("e")
        self.assertIn("| Bash | 1 | 100 |", text)
        self.assertIn("| **Total** | 1 | 100 |", text)

    def test_epic_sync_removes_the_section_when_no_member_has_a_table(self):
        self.make_epic(
            "e", status="active",
            rows=[("member-a", "A", ("low",) * 4)])
        self.make_completed_tasks("member-a", table=[("Bash", 1, 100)])
        self.cli("epic-sync", "e")
        self.assertIn("## Token usage breakdown", self.read_epic("e"))
        # The member's table goes away; the epic's section goes with it.
        self.make_completed_tasks("member-a", table=None)
        r = self.cli("epic-sync", "e")
        self.assertEqual(r.returncode, 0)
        text = self.read_epic("e")
        self.assertNotIn("## Token usage breakdown", text)
        self.assertIn("## Changes", text)

    def test_epic_sync_preserves_sections_after_a_prose_heading(self):
        # The literal heading appears mid-prose in ## Introduction, with real
        # sections after it. The rewrite must not treat that as the trailing
        # section and swallow ## Decisions / ## Design / ## Changes.
        self.write_epic_raw("e", (
            "# e\n"
            "Status: active\n\n"
            "## Introduction\n\n"
            "Why it matters. The build writes a section titled\n"
            "## Token usage breakdown\n"
            "into every change's tasks.md.\n\n"
            "### Non-goals\n\n- Not that.\n\n"
            "## Decisions\n\nWhy.\n\n"
            "## Design\n\nHow.\n\n"
            "## Changes\n\n"
            "| Change | Description | Code | Integration | Unknowns | Risk |\n"
            "| --- | --- | --- | --- | --- | --- |\n"
            "| member-a | A | low | low | low | low |\n"))
        self.make_completed_tasks("member-a", table=[("Bash", 1, 100)])
        r = self.cli("epic-sync", "e")
        self.assertEqual(r.returncode, 0)
        text = self.read_epic("e")
        for section in ("## Introduction", "### Non-goals", "## Decisions",
                        "## Design", "## Changes"):
            self.assertIn(section, text)
        self.assertIn("| member-a | A | low | low | low | low |", text)
        # The generated table is appended as the trailing section, after the
        # prose mention — which is left exactly where it was.
        self.assertIn("| Bash | 1 | 100 |", text)
        self.assertLess(text.index("## Changes"), text.rindex("| Bash | 1 | 100 |"))
        self.assertTrue(text.rstrip().endswith("| **Total** | 1 | 100 |"))
        # And a re-run is still idempotent against that document.
        first = self.read_epic("e")
        self.cli("epic-sync", "e")
        self.assertEqual(self.read_epic("e"), first)

    def test_epic_sync_ignores_a_members_prose_heading(self):
        # The same conservative rule on the read side: a member's tasks.md that
        # mentions the heading mid-document contributes nothing, rather than
        # parsing whatever follows.
        self.make_epic(
            "e", status="active", rows=[("member-a", "A", ("low",) * 4)])
        cdir = os.path.join(self.root, ".shipd", "completed",
                            "2026-01-01-member-a")
        os.makedirs(cdir, exist_ok=True)
        with open(os.path.join(cdir, "tasks.md"), "w", encoding="utf-8") as fh:
            fh.write("## Token usage breakdown\n\nnot a table at all\n\n"
                     "## 1. Work\n\n- [x] 1.1 [req: r] Do it\n")
        r = self.cli("epic-sync", "e")
        self.assertEqual(r.returncode, 0)
        self.assertNotIn("## Token usage breakdown", self.read_epic("e"))

    def test_epic_sync_draft_epic_file_untouched_by_the_breakdown(self):
        self.make_epic(
            "e", status="draft",
            rows=[("member-a", "A", ("low",) * 4)])
        self.make_completed_tasks("member-a", table=[("Bash", 1, 100)])
        before = self.read_epic("e")
        r = self.cli("epic-sync", "e")
        self.assertEqual(r.stdout.strip(), "draft")
        self.assertEqual(self.read_epic("e"), before)

    # -- epic-set-status ---------------------------------------------------

    def test_epic_set_status_ready_refused_on_invalid_epic(self):
        # An epic missing its ## Changes section fails structural validation.
        self.write_epic_raw(
            "e",
            "# e\nStatus: draft\n\n## Decisions\n\nWhy.\n\n## Design\n\nHow.\n")
        before = self.read_epic("e")
        r = self.cli("epic-set-status", "ready", "e")
        self.assertEqual(r.returncode, 3)
        self.assertTrue(r.stderr.startswith("Refused: "))
        self.assertEqual(self.read_epic("e"), before)

    def test_epic_set_status_invalid_value_exits_one(self):
        # `verified` is not an epic status.
        self.make_epic("e", status="draft")
        before = self.read_epic("e")
        r = self.cli("epic-set-status", "verified", "e")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Error:", r.stderr)
        self.assertEqual(self.read_epic("e"), before)

    def test_epic_set_status_ready_succeeds_on_valid_epic(self):
        self.make_epic("e", status="draft")
        r = self.cli("epic-set-status", "ready", "e")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "ready")
        self.assertIn("Status: ready", self.read_epic("e"))


class MainCheckoutWarnTest(EpicVerbTest):
    """The main-checkout epic write warning (spec-status
    main-checkout-epic-write-warning): an actual epic-file write in a main
    checkout (root ``.git`` is a directory) prints a one-line stderr warning;
    a linked worktree (``.git`` is a file), a no-op sync, and a root with no
    ``.git`` at all stay silent. Exit codes are never affected.

    Written test-first; expected to FAIL until ``_is_main_checkout`` and the
    warning land in ``spec_status.py`` (task 1.2)."""

    def make_git_dir(self):
        """Shape the temp root as a main checkout: ``.git`` is a directory."""
        os.makedirs(os.path.join(self.root, ".git"), exist_ok=True)

    def make_git_file(self):
        """Shape the temp root as a linked worktree: ``.git`` is a file."""
        with open(os.path.join(self.root, ".git"), "w",
                  encoding="utf-8") as fh:
            fh.write("gitdir: /elsewhere/.git/worktrees/wt\n")

    def test_main_checkout_write_warns(self):
        self.make_git_dir()
        self.make_epic("e", status="draft")
        r = self.cli("epic-set-status", "active", "e")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "active")
        self.assertIn("Warning:", r.stderr)
        self.assertIn("main checkout", r.stderr)
        # The warning names the epic file that was written.
        self.assertIn(
            os.path.join(".shipd", "epics", "e", "epic.md"), r.stderr)
        # One line of warning, not a wall of noise.
        warn_lines = [ln for ln in r.stderr.splitlines()
                      if "Warning:" in ln]
        self.assertEqual(len(warn_lines), 1)
        self.assertIn("Status: active", self.read_epic("e"))

    def test_worktree_write_stays_silent(self):
        self.make_git_file()
        self.make_epic("e", status="draft")
        r = self.cli("epic-set-status", "active", "e")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "active")
        self.assertNotIn("Warning:", r.stderr)
        self.assertIn("Status: active", self.read_epic("e"))

    def test_no_op_sync_stays_silent(self):
        self.make_git_dir()
        # All members unplanned → derives ``ready``; the epic already carries
        # ``ready`` → the sync writes nothing and must stay silent.
        self.make_epic(
            "e", status="ready",
            rows=[("member-a", "A", ("low",) * 4),
                  ("member-b", "B", ("low",) * 4)])
        r = self.cli("epic-sync", "e")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "ready")
        self.assertNotIn("Warning:", r.stderr)

    def test_no_git_at_root_stays_silent(self):
        # setUp's bare temp root has no .git of any kind.
        self.make_epic("e", status="draft")
        r = self.cli("epic-set-status", "active", "e")
        self.assertEqual(r.returncode, 0)
        self.assertNotIn("Warning:", r.stderr)
        self.assertIn("Status: active", self.read_epic("e"))


class MemberStateWorktreeTest(EpicVerbTest):
    """``_member_state`` probes the invocation root's ``planned/`` then each
    ``.worktrees/<name>`` directory, in sorted name order, exactly as
    ``cmd_locate`` does (spec-status epic-status-verbs).

    Exercised through ``epic-show``, whose board-shaped report carries one
    member row per stub member, naming its derived state.

    Written test-first; expected to FAIL until the worktree-aware probe lands
    in ``spec_status.py`` (task 2.2)."""

    def make_worktree_change(self, worktree, change, status):
        """Create .worktrees/<worktree>/.shipd/planned/<change>/plan.md with the
        given status — a change installed under a sibling worktree root."""
        cdir = os.path.join(
            self.root, ".worktrees", worktree, ".shipd", "planned", change)
        os.makedirs(cdir)
        with open(os.path.join(cdir, "plan.md"), "w", encoding="utf-8") as fh:
            fh.write("# %s\nStatus: %s\n\n## Idea\nA summary.\n\n"
                     "### Motivation\nBecause.\n\n### Details\nThe changes.\n\n"
                     "### Non-goals\nNot that.\n\n## Implementation\nCarefully.\n"
                     % (change, status))
        return os.path.join(self.root, ".worktrees", worktree)

    def test_member_planned_only_in_worktree_is_not_unplanned(self):
        self.make_epic(
            "e", status="ready", rows=[("member-a", "A", ("low",) * 4)])
        self.make_worktree_change("member-a", "member-a", "ready")
        r = self.cli("epic-show", "e")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.member_state(r.stdout, "member-a"), "ready")

    def test_worktree_derived_member_is_marked(self):
        self.make_epic(
            "e", status="ready", rows=[("member-a", "A", ("low",) * 4)])
        self.make_worktree_change("member-a", "member-a", "ready")
        r = self.cli("epic-show", "e")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(
            self.member_line(r.stdout, "member-a").endswith(" [worktree]"),
            r.stdout)

    def test_invocation_root_member_is_not_marked(self):
        self.make_epic(
            "e", status="ready", rows=[("member-a", "A", ("low",) * 4)])
        self.make_change("member-a", status="active")
        r = self.cli("epic-show", "e")
        self.assertNotIn("[worktree]", r.stdout)

    def test_invocation_root_wins_over_worktree(self):
        self.make_epic(
            "e", status="ready", rows=[("member-a", "A", ("low",) * 4)])
        self.make_change("member-a", status="active")
        self.make_worktree_change("member-a", "member-a", "rejected")
        r = self.cli("epic-show", "e")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.member_state(r.stdout, "member-a"), "active")

    def test_member_absent_everywhere_is_unplanned(self):
        self.make_epic(
            "e", status="ready", rows=[("member-a", "A", ("low",) * 4)])
        # A worktree exists but carries no change for this slug, so the probe
        # must fall through every candidate before landing on `unplanned`.
        self.make_worktree_change("member-a", "some-other-change", "active")
        r = self.cli("epic-show", "e")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.member_state(r.stdout, "member-a"), "unplanned")

    def test_unreadable_worktree_config_is_skipped(self):
        self.make_epic(
            "e", status="ready", rows=[("member-a", "A", ("low",) * 4)])
        wt = os.path.join(self.root, ".worktrees", "member-a")
        os.makedirs(wt)
        with open(os.path.join(wt, ".shipd-config.json"), "w",
                  encoding="utf-8") as fh:
            fh.write("{not valid json")
        r = self.cli("epic-show", "e")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.member_state(r.stdout, "member-a"), "unplanned")


class EpicDiscoveryTest(EpicVerbTest):
    """The shared root-first epic discovery seam (spec-status
    epic-status-verbs, delivery-dashboard board-aggregation):
    ``_epic_hosting_root`` and ``all_epic_slugs_with_roots`` probe the
    invocation root first, then each ``.worktrees/<name>`` directory in sorted
    name order, resolving each candidate's content directory independently and
    skipping unreadable ones. Driven by direct import — the seam is a library
    function both the status CLI and the dashboard consume.

    Written test-first; expected to FAIL until the seam lands in
    ``spec_status.py`` (task 1.2)."""

    # -- _epic_hosting_root -------------------------------------------------

    def test_hosting_root_is_the_invocation_root_when_it_hosts(self):
        self.make_epic("e1", status="ready")
        self.assertEqual(ss._epic_hosting_root(self.root, "e1"), self.root)

    def test_invocation_root_wins_over_a_worktree_copy(self):
        self.make_epic("e1", status="ready")
        self.make_worktree_epic("wt-a", "e1")
        self.assertEqual(ss._epic_hosting_root(self.root, "e1"), self.root)

    def test_hosting_root_falls_through_to_the_worktree(self):
        wt = self.make_worktree_epic("wt-a", "e1")
        self.assertEqual(ss._epic_hosting_root(self.root, "e1"), wt)

    def test_first_hosting_worktree_in_sorted_order_wins(self):
        self.make_worktree_epic("wt-b", "e1")
        first = self.make_worktree_epic("wt-a", "e1")
        self.assertEqual(ss._epic_hosting_root(self.root, "e1"), first)

    def test_hosting_root_is_none_when_no_candidate_hosts(self):
        self.make_worktree_epic("wt-a", "other")
        self.assertIsNone(ss._epic_hosting_root(self.root, "e1"))

    def test_unreadable_worktree_config_is_skipped(self):
        self.make_broken_worktree("wt-a")
        wt = self.make_worktree_epic("wt-b", "e1")
        self.assertEqual(ss._epic_hosting_root(self.root, "e1"), wt)

    def test_unreadable_worktree_config_alone_yields_none(self):
        self.make_broken_worktree("wt-a")
        self.assertIsNone(ss._epic_hosting_root(self.root, "e1"))

    # -- all_epic_slugs_with_roots ------------------------------------------

    def test_root_epics_sort_first_then_worktree_only_epics(self):
        self.make_epic("r-b", status="ready")
        self.make_epic("r-a", status="ready")
        wt_z = self.make_worktree_epic("wt-z", "w-z")
        wt_a = self.make_worktree_epic("wt-a", "w-a")
        self.assertEqual(
            ss.all_epic_slugs_with_roots(self.root),
            [("r-a", self.root), ("r-b", self.root),
             ("w-a", wt_a), ("w-z", wt_z)])

    def test_a_duplicated_slug_is_listed_once_from_the_root(self):
        self.make_epic("e1", status="ready")
        self.make_worktree_epic("wt-a", "e1")
        self.assertEqual(ss.all_epic_slugs_with_roots(self.root),
                         [("e1", self.root)])

    def test_a_slug_in_two_worktrees_takes_the_sorted_first(self):
        self.make_worktree_epic("wt-b", "e1")
        first = self.make_worktree_epic("wt-a", "e1")
        self.assertEqual(ss.all_epic_slugs_with_roots(self.root),
                         [("e1", first)])

    def test_an_unreadable_worktree_config_does_not_break_the_listing(self):
        self.make_epic("e1", status="ready")
        self.make_broken_worktree("wt-a")
        wt = self.make_worktree_epic("wt-b", "w-1")
        self.assertEqual(ss.all_epic_slugs_with_roots(self.root),
                         [("e1", self.root), ("w-1", wt)])

    def test_an_empty_workspace_lists_nothing(self):
        self.assertEqual(ss.all_epic_slugs_with_roots(self.root), [])


class EpicShowWorktreeHostTest(EpicVerbTest):
    """``epic-show`` resolves an epic hosted only under a ``.worktrees/<name>``
    worktree and marks it with a ``worktree: <name>`` line directly after the
    metadata lines, while the mutating verbs stay invocation-root-only
    (spec-status epic-status-verbs).

    Written test-first; expected to FAIL until the resolution lands in
    ``spec_status.py`` (task 2.4)."""

    def test_epic_show_resolves_a_worktree_hosted_epic(self):
        self.make_worktree_epic(
            "epic-shipd-port", "shipd-port", status="active",
            rows=[("csv-export", "CSV", ("low",) * 4),
                  ("new-thing", "TBD", ("high",) * 4)])
        self.make_completed("csv-export")
        r = self.cli("epic-show", "shipd-port")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout
        self.assertEqual(out.splitlines()[0], "shipd-port: active")
        self.assertIn("shipped 1/2", out.splitlines())
        self.assertEqual(self.lane_of(out, "csv-export"), "SHIPPED")
        self.assertEqual(self.lane_of(out, "new-thing"), "UNPLANNED")

    def test_worktree_line_follows_the_metadata_lines(self):
        self.make_worktree_epic(
            "epic-shipd-port", "shipd-port", status="active",
            metadata=["Theme: reliability", "Initiative: mvp-readiness"])
        r = self.cli("epic-show", "shipd-port")
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(lines[0], "shipd-port: active")
        self.assertEqual(lines[1], "Theme: reliability")
        self.assertEqual(lines[2], "Initiative: mvp-readiness")
        self.assertEqual(lines[3], "worktree: epic-shipd-port")

    def test_worktree_line_names_the_hosting_worktree_without_metadata(self):
        self.make_worktree_epic("epic-shipd-port", "shipd-port", status="ready")
        r = self.cli("epic-show", "shipd-port")
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(lines[0], "shipd-port: ready")
        self.assertEqual(lines[1], "worktree: epic-shipd-port")

    def test_a_root_hosted_epic_carries_no_worktree_line(self):
        self.make_epic("e", status="ready", metadata=["Theme: reliability"])
        r = self.cli("epic-show", "e")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("worktree:", r.stdout)

    def test_the_invocation_root_copy_wins_and_carries_no_marker(self):
        self.make_epic("shipd-port", status="ready",
                       rows=[("member-a", "A", ("low",) * 4)])
        self.make_worktree_epic("epic-shipd-port", "shipd-port",
                                status="complete")
        r = self.cli("epic-show", "shipd-port")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines()[0], "shipd-port: ready")
        self.assertNotIn("worktree:", r.stdout)

    def test_show_fallback_matches_epic_show_for_a_worktree_epic(self):
        self.make_worktree_epic(
            "epic-shipd-port", "shipd-port", status="active",
            metadata=["Theme: reliability"],
            rows=[("csv-export", "CSV", ("low",) * 4)])
        show = self.cli("show", "shipd-port")
        epic_show = self.cli("epic-show", "shipd-port")
        self.assertEqual(show.returncode, 0, show.stderr)
        self.assertEqual(epic_show.returncode, 0, epic_show.stderr)
        # Byte-identical: one renderer serves both verbs, worktrees included.
        self.assertEqual(show.stdout, epic_show.stdout)

    def test_an_epic_in_no_candidate_still_errors(self):
        self.make_worktree_epic("epic-other", "other", status="ready")
        r = self.cli("epic-show", "shipd-port")
        self.assertEqual(r.returncode, 1)
        self.assertIn("epic 'shipd-port' not found", r.stderr)

    # -- the mutating verbs stay invocation-root-only ----------------------

    def test_epic_set_status_refuses_a_worktree_hosted_epic(self):
        wt = self.make_worktree_epic("epic-shipd-port", "shipd-port",
                                     status="draft")
        path = os.path.join(wt, ".shipd", "epics", "shipd-port", "epic.md")
        with open(path, encoding="utf-8") as fh:
            before = fh.read()
        r = self.cli("epic-set-status", "ready", "shipd-port")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("epic 'shipd-port' not found", r.stderr)
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), before)

    def test_epic_sync_refuses_a_worktree_hosted_epic(self):
        self.make_worktree_epic("epic-shipd-port", "shipd-port",
                                status="ready")
        r = self.cli("epic-sync", "shipd-port")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("epic 'shipd-port' not found", r.stderr)


class EpicFallbackTest(EpicVerbTest):
    """``status``/``show`` fall back to the epic when their argument names no
    change but an epic of that slug exists (spec-status status-cli): ``status``
    prints the epic's status value, ``show`` prints the board-shaped report
    ``epic-show`` prints. A name matching neither keeps printing ``?``.

    Written test-first; expected to FAIL until the fallback lands in
    ``spec_status.py`` (task 3.2)."""

    def test_status_falls_back_to_the_epic(self):
        self.make_epic("shipd-port", status="active",
                       rows=[("member-a", "A", ("low",) * 4)])
        r = self.cli("status", "shipd-port")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "active")

    def test_show_falls_back_to_the_epic_report(self):
        self.make_epic(
            "shipd-port", status="active",
            metadata=["Theme: reliability"],
            rows=[("csv-export", "CSV", ("low",) * 4),
                  ("new-thing", "TBD", ("high",) * 4)])
        self.make_completed("csv-export")
        show = self.cli("show", "shipd-port")
        epic_show = self.cli("epic-show", "shipd-port")
        self.assertEqual(show.returncode, 0, show.stderr)
        self.assertEqual(epic_show.returncode, 0, epic_show.stderr)
        # Byte-identical: one renderer serves both verbs.
        self.assertEqual(show.stdout, epic_show.stdout)
        self.assertIn("shipd-port: active", show.stdout)

    def test_a_change_of_the_same_name_still_wins(self):
        self.make_epic("overlap", status="active",
                       rows=[("member-a", "A", ("low",) * 4)])
        self.make_change("overlap", status="ready")
        r = self.cli("status", "overlap")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "ready")

    def test_status_falls_back_to_a_worktree_hosted_epic(self):
        # The epic was authored in its own worktree and has not merged yet, so
        # the invocation root's content dir does not carry it at all.
        self.make_worktree_epic("epic-shipd-port", "shipd-port",
                                status="active")
        r = self.cli("status", "shipd-port")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "active")

    def test_show_falls_back_to_a_worktree_hosted_epic_report(self):
        self.make_worktree_epic(
            "epic-shipd-port", "shipd-port", status="active",
            rows=[("csv-export", "CSV", ("low",) * 4),
                  ("new-thing", "TBD", ("high",) * 4)])
        self.make_completed("csv-export")
        r = self.cli("show", "shipd-port")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout
        self.assertEqual(out.splitlines()[0], "shipd-port: active")
        self.assertIn("shipped 1/2", out.splitlines())
        self.assertEqual(self.lane_of(out, "csv-export"), "SHIPPED")
        self.assertEqual(self.lane_of(out, "new-thing"), "UNPLANNED")

    def test_the_invocation_root_epic_wins_over_a_worktree_copy(self):
        self.make_epic("shipd-port", status="ready",
                       rows=[("member-a", "A", ("low",) * 4)])
        self.make_worktree_epic("epic-shipd-port", "shipd-port",
                                status="complete")
        r = self.cli("status", "shipd-port")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "ready")

    def test_neither_change_nor_epic_stays_a_question_mark(self):
        r = self.cli("status", "no-such-thing")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "?")

    def test_a_name_in_no_candidate_stays_a_question_mark(self):
        # A worktree exists and hosts an epic of its own, so the probe walks
        # every candidate before falling through to `?`.
        self.make_worktree_epic("epic-other", "other", status="ready")
        self.make_broken_worktree("epic-broken")
        r = self.cli("status", "no-such-thing")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "?")

    def test_show_of_neither_change_nor_epic_is_unchanged(self):
        r = self.cli("show", "no-such-thing")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "no-such-thing: ?")


class WorkspaceReportTest(EpicVerbTest):
    """The workspace board report (spec-status workspace-board-report):
    ``show`` with no name given and no spec selected reports the whole
    delivery board — a totals line, ``shipped <n>/<m>``, and the four board
    lanes with an epic column on the non-shipped rows and per-epic rollups
    under ``SHIPPED``. ``status`` keeps its no-selection error.

    Written test-first; expected to FAIL until the report lands in
    ``spec_status.py`` (tasks 2.2/2.3)."""

    def make_worktree_change(self, worktree, change, status):
        """Create .worktrees/<worktree>/.shipd/planned/<change>/plan.md with the
        given status — a change installed under a sibling worktree root."""
        cdir = os.path.join(
            self.root, ".worktrees", worktree, ".shipd", "planned", change)
        os.makedirs(cdir)
        with open(os.path.join(cdir, "plan.md"), "w", encoding="utf-8") as fh:
            fh.write("# %s\nStatus: %s\n\n## Idea\nA summary.\n" % (
                change, status))
        return os.path.join(self.root, ".worktrees", worktree)

    def make_worktree_completed(self, worktree, change, date="2026-01-01"):
        """Archive ``change`` under a sibling worktree root — the only shape in
        which a standalone change reads ``archived`` (discovery walks the root's
        ``planned/`` dirs and the worktree names)."""
        cdir = os.path.join(
            self.root, ".worktrees", worktree, ".shipd", "completed",
            "%s-%s" % (date, change))
        os.makedirs(cdir)
        with open(os.path.join(cdir, "plan.md"), "w", encoding="utf-8") as fh:
            fh.write("# %s\nStatus: verified\n\n## Idea\nA summary.\n" % change)

    # -- report accessors --------------------------------------------------

    def report(self):
        r = self.cli("show")
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def rows_in(self, out, lane):
        """The indented rows printed under the ``lane`` header."""
        rows, current = [], None
        for line in out.splitlines():
            if line and not line.startswith(" ") \
                    and line.split(" ")[0] in self.LANES:
                current = line.split(" ")[0]
            elif line.startswith("  ") and current == lane:
                rows.append(line)
        return rows

    def row_for(self, out, member):
        """``(lane, row)`` for the row whose member column is ``member``."""
        for lane in self.LANES:
            for row in self.rows_in(out, lane):
                fields = row.split()
                if len(fields) > 1 and fields[1] == member:
                    return lane, row
        return None, None

    # -- the header lines --------------------------------------------------

    def test_bare_show_prints_totals_and_all_four_lanes(self):
        self.make_epic("e1", status="ready",
                       metadata=["Initiative: mvp-readiness"],
                       rows=[("m1", "A", ("low",) * 4),
                             ("m2", "B", ("low",) * 4)])
        self.make_epic("e2", status="ready",
                       metadata=["Initiative: mvp-readiness"],
                       rows=[("m3", "C", ("low",) * 4)])
        out = self.report()
        lines = out.splitlines()
        self.assertEqual(lines[0], "3 specs · 2 epics · 1 initiatives")
        self.assertEqual(lines[1], "shipped 0/3")
        self.assertEqual(lines[2], "")
        self.assertEqual(
            self.lane_headers(out),
            ["UNPLANNED (3)", "READY (0)", "BUILDING (0)", "SHIPPED (0)"])

    def test_totals_count_epic_members_not_standalone(self):
        self.make_epic("e1", status="ready",
                       rows=[("m1", "A", ("low",) * 4)])
        self.make_change("solo", status="active")
        lines = self.report().splitlines()
        # `solo` is not a spec in the totals line, but it is a rendered row.
        self.assertEqual(lines[0], "1 specs · 1 epics · 0 initiatives")
        self.assertEqual(lines[1], "shipped 0/2")

    def test_shipped_line_counts_members_and_standalone(self):
        self.make_epic("e1", status="active",
                       rows=[("m1", "A", ("low",) * 4),
                             ("m2", "B", ("low",) * 4)])
        self.make_completed("m1")
        self.make_change("solo", status="active")
        self.assertEqual(self.report().splitlines()[1], "shipped 1/3")

    def test_empty_workspace_reports_zeroes(self):
        out = self.report()
        lines = out.splitlines()
        self.assertEqual(lines[0], "0 specs · 0 epics · 0 initiatives")
        self.assertEqual(lines[1], "shipped 0/0")
        self.assertEqual(
            self.lane_headers(out),
            ["UNPLANNED (0)", "READY (0)", "BUILDING (0)", "SHIPPED (0)"])

    # -- the non-shipped rows ----------------------------------------------

    def test_member_row_carries_its_epic_state_and_risk(self):
        self.make_epic("e1", status="ready",
                       rows=[("m1", "A", ("low", "medium", "low", "high"))])
        lane, row = self.row_for(self.report(), "m1")
        self.assertEqual(lane, "UNPLANNED")
        self.assertEqual(row.split(), ["e1", "m1", "unplanned", "risk", "high"])

    def test_member_row_without_ratings_reports_question_mark_risk(self):
        self.make_epic("e1", status="ready", rows=[("m1", "A", ())])
        _lane, row = self.row_for(self.report(), "m1")
        self.assertEqual(row.split(), ["e1", "m1", "unplanned", "risk", "?"])

    def test_worktree_derived_member_row_is_marked(self):
        self.make_epic("e1", status="ready",
                       rows=[("m1", "A", ("low",) * 4)])
        self.make_worktree_change("m1", "m1", "ready")
        lane, row = self.row_for(self.report(), "m1")
        self.assertEqual(lane, "READY")
        self.assertEqual(
            row.split(), ["e1", "m1", "ready", "risk", "low", "[worktree]"])

    def test_invocation_root_member_row_is_not_marked(self):
        self.make_epic("e1", status="active",
                       rows=[("m1", "A", ("low",) * 4)])
        self.make_change("m1", status="active")
        out = self.report()
        self.assertNotIn("[worktree]", out)
        lane, row = self.row_for(out, "m1")
        self.assertEqual(lane, "BUILDING")
        self.assertEqual(row.split(), ["e1", "m1", "active", "risk", "low"])

    def test_standalone_change_folds_in_under_standalone(self):
        self.make_change("solo", status="active")
        lane, row = self.row_for(self.report(), "solo")
        self.assertEqual(lane, "BUILDING")
        self.assertEqual(
            row.split(), ["standalone", "solo", "active", "risk", "?"])

    def test_worktree_hosted_standalone_row_is_marked(self):
        self.make_worktree_change("solo", "solo", "ready")
        lane, row = self.row_for(self.report(), "solo")
        self.assertEqual(lane, "READY")
        self.assertEqual(
            row.split(),
            ["standalone", "solo", "ready", "risk", "?", "[worktree]"])

    # -- the shipped lane --------------------------------------------------

    def test_shipped_lane_rolls_up_per_epic(self):
        self.make_epic("e1", status="active",
                       rows=[("m1", "A", ("low",) * 4),
                             ("m2", "B", ("low",) * 4)])
        self.make_epic("e2", status="active",
                       rows=[("m3", "C", ("low",) * 4)])
        for slug in ("m1", "m2", "m3"):
            self.make_completed(slug)
        out = self.report()
        self.assertEqual([row.strip() for row in self.rows_in(out, "SHIPPED")],
                         ["e1 (2)", "e2 (1)"])
        # Rollups only — never a flat member row.
        self.assertIsNone(self.row_for(out, "m1")[1])
        self.assertIn("SHIPPED (3)", self.lane_headers(out))

    def test_shipped_lane_appends_standalone_rollup_last(self):
        self.make_epic("e1", status="active",
                       rows=[("m1", "A", ("low",) * 4)])
        self.make_completed("m1")
        self.make_worktree_completed("solo", "solo")
        out = self.report()
        self.assertEqual([row.strip() for row in self.rows_in(out, "SHIPPED")],
                         ["e1 (1)", "standalone (1)"])
        self.assertEqual(out.splitlines()[1], "shipped 2/2")

    # -- worktree-authored epics -------------------------------------------

    def test_worktree_authored_epic_counts_in_the_totals(self):
        self.make_epic("e1", status="ready",
                       metadata=["Initiative: mvp-readiness"],
                       rows=[("m1", "A", ("low",) * 4)])
        self.make_worktree_epic(
            "epic-shipd-port", "shipd-port", status="ready",
            metadata=["Initiative: shipd-dx"],
            rows=[("m2", "B", ("low",) * 4),
                  ("m3", "C", ("low",) * 4)])
        lines = self.report().splitlines()
        self.assertEqual(lines[0], "3 specs · 2 epics · 2 initiatives")
        self.assertEqual(lines[1], "shipped 0/3")

    def test_worktree_authored_epic_members_render_under_their_lanes(self):
        self.make_worktree_epic(
            "epic-shipd-port", "shipd-port", status="active",
            rows=[("m1", "A", ("low", "low", "low", "high")),
                  ("m2", "B", ("low",) * 4)])
        self.make_completed("m2")
        out = self.report()
        lane, row = self.row_for(out, "m1")
        self.assertEqual(lane, "UNPLANNED")
        self.assertEqual(
            row.split(), ["shipd-port", "m1", "unplanned", "risk", "high"])
        self.assertEqual([r.strip() for r in self.rows_in(out, "SHIPPED")],
                         ["shipd-port (1)"])

    def test_a_duplicated_epic_slug_is_counted_once_from_the_root(self):
        self.make_epic("shipd-port", status="ready",
                       rows=[("m1", "A", ("low",) * 4)])
        self.make_worktree_epic(
            "epic-shipd-port", "shipd-port", status="active",
            rows=[("m1", "A", ("low",) * 4),
                  ("m2", "B", ("low",) * 4)])
        lines = self.report().splitlines()
        # The root's copy — one member, not the worktree's two.
        self.assertEqual(lines[0], "1 specs · 1 epics · 0 initiatives")
        self.assertIsNone(self.row_for(self.report(), "m2")[1])

    def test_an_unreadable_worktree_config_does_not_break_the_report(self):
        self.make_epic("e1", status="ready",
                       rows=[("m1", "A", ("low",) * 4)])
        self.make_broken_worktree("epic-broken")
        self.make_worktree_epic("epic-shipd-port", "shipd-port", status="ready",
                                rows=[("m2", "B", ("low",) * 4)])
        lines = self.report().splitlines()
        self.assertEqual(lines[0], "2 specs · 2 epics · 0 initiatives")

    # -- fail-soft and the untouched neighbours ------------------------------

    def test_unreadable_epic_file_is_skipped(self):
        self.make_epic("e1", status="ready",
                       rows=[("m1", "A", ("low",) * 4)])
        # An `epic.md` that is a directory: the read raises OSError, and the
        # report skips that epic rather than failing.
        os.makedirs(os.path.join(self.root, ".shipd", "epics", "broken",
                                 "epic.md"))
        out = self.report()
        self.assertEqual(out.splitlines()[0], "1 specs · 1 epics · 0 initiatives")
        self.assertEqual(self.row_for(out, "m1")[0], "UNPLANNED")

    def test_a_selection_wins_over_the_workspace_report(self):
        self.make_epic("e1", status="ready",
                       rows=[("m1", "A", ("low",) * 4)])
        self.make_change("feat", status="draft")
        self.cli("use", "feat")
        r = self.cli("show")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "feat: draft")

    def test_bare_status_without_a_selection_still_errors(self):
        self.make_epic("e1", status="ready",
                       rows=[("m1", "A", ("low",) * 4)])
        r = self.cli("status")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no change given and no spec selected", r.stderr)


class WorkspaceBoardAggregationTest(WorkspaceReportTest):
    """Workspace-level aggregation of the board report (spec-status
    workspace-board-report, json-output): run from a root that lies inside no
    declared project repo, bare ``show`` additionally aggregates one universe
    per declared ``workspace.projects`` repo present on disk, labelling those
    rows with the owning project's slug. Run from inside a declared project
    repo — or with no registry at all — the board stays exactly what it is
    today.

    Written test-first; expected to FAIL until the aggregation lands in
    ``spec_status.py`` (tasks 2.1-2.3)."""

    def declare_projects(self, *slugs):
        """Declare one single-repo project per slug, each repo a workspace-root
        relative directory named after its project."""
        self.declare_workspace({"projects": {
            slug: {"repos": [{"path": slug}]} for slug in slugs}})

    def make_project_repo(self, slug):
        """Materialize a declared project's repo directory (with its content
        directory) and return its absolute path."""
        repo = os.path.join(self.root, slug)
        os.makedirs(os.path.join(repo, ".shipd"), exist_ok=True)
        return repo

    def make_repo_change(self, repo, change, status):
        """Plan ``change`` under a project repo's own content directory."""
        cdir = os.path.join(repo, ".shipd", "planned", change)
        os.makedirs(cdir)
        with open(os.path.join(cdir, "plan.md"), "w", encoding="utf-8") as fh:
            fh.write("# %s\nStatus: %s\n\n## Idea\nA summary.\n"
                     % (change, status))

    def make_repo_completed(self, repo, change, date="2026-01-01"):
        """Archive ``change`` under a project repo's own content directory."""
        os.makedirs(os.path.join(
            repo, ".shipd", "completed", "%s-%s" % (date, change)))

    def cli_at(self, root, *args):
        """Drive the CLI against an arbitrary root — the workspace's member
        repos, not just ``self.root``."""
        return subprocess.run(
            ["python3", SCRIPT, "--root", root, *args],
            capture_output=True, text=True)

    def report_at(self, root):
        r = self.cli_at(root, "show")
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def json_report(self, root=None):
        r = self.cli_at(root if root is not None else self.root,
                        "show", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def all_rows(self, data):
        """Every row of a ``--json`` workspace report, lane by lane."""
        return [row for lane in ("unplanned", "ready", "building", "shipped")
                for row in data["lanes"][lane]]

    # -- (1) a declared project's epic aggregates at workspace level ---------

    def test_declared_project_epic_counts_and_rows_carry_its_marker(self):
        self.declare_projects("proj-a", "proj-b")
        repo = self.make_project_repo("proj-a")
        self.make_epic("pe1", status="ready",
                       metadata=["Initiative: proj-a-mvp"],
                       rows=[("pm1", "A", ("low",) * 4),
                             ("pm2", "B", ("high",) * 4)],
                       root=repo)
        out = self.report()
        self.assertEqual(out.splitlines()[0],
                         "2 specs · 1 epics · 1 initiatives")
        self.assertEqual(out.splitlines()[1], "shipped 0/2")
        lane, row = self.row_for(out, "pm1")
        self.assertEqual(lane, "UNPLANNED")
        self.assertEqual(
            row.split(),
            ["pe1", "pm1", "unplanned", "risk", "low", "[proj-a]"])

    def test_root_and_project_universes_both_render(self):
        self.declare_projects("proj-a")
        repo = self.make_project_repo("proj-a")
        self.make_epic("e1", status="ready", rows=[("m1", "A", ("low",) * 4)])
        self.make_epic("pe1", status="ready",
                       rows=[("pm1", "A", ("low",) * 4)], root=repo)
        out = self.report()
        self.assertEqual(out.splitlines()[0],
                         "2 specs · 2 epics · 0 initiatives")
        # The invocation root's own rows stay unmarked; the project's carry it,
        # and the root universe is collected first.
        self.assertEqual(
            self.row_for(out, "m1")[1].split(),
            ["e1", "m1", "unplanned", "risk", "low"])
        self.assertEqual(
            self.row_for(out, "pm1")[1].split(),
            ["pe1", "pm1", "unplanned", "risk", "low", "[proj-a]"])
        self.assertEqual(
            [r.split()[1] for r in self.rows_in(out, "UNPLANNED")],
            ["m1", "pm1"])

    # -- (2) member states derive from the owning project repo --------------

    def test_member_state_derives_from_the_project_repo(self):
        self.declare_projects("proj-a")
        repo = self.make_project_repo("proj-a")
        self.make_epic("pe1", status="active",
                       rows=[("pm1", "A", ("low",) * 4),
                             ("pm2", "B", ("low",) * 4)],
                       root=repo)
        self.make_repo_completed(repo, "pm1")
        self.make_repo_change(repo, "pm2", "active")
        out = self.report()
        self.assertEqual(out.splitlines()[1], "shipped 1/2")
        self.assertEqual([r.strip() for r in self.rows_in(out, "SHIPPED")],
                         ["pe1 [proj-a] (1)"])
        self.assertEqual(
            self.row_for(out, "pm2")[1].split(),
            ["pe1", "pm2", "active", "risk", "low", "[proj-a]"])

    def test_shipped_rollups_keep_root_and_project_epics_apart(self):
        self.declare_projects("proj-a")
        repo = self.make_project_repo("proj-a")
        self.make_epic("e1", status="active", rows=[("m1", "A", ("low",) * 4)])
        self.make_completed("m1")
        self.make_epic("pe1", status="active",
                       rows=[("pm1", "A", ("low",) * 4)], root=repo)
        self.make_repo_completed(repo, "pm1")
        out = self.report()
        self.assertEqual([r.strip() for r in self.rows_in(out, "SHIPPED")],
                         ["e1 (1)", "pe1 [proj-a] (1)"])

    # -- (3) a project's standalone change folds in -------------------------

    def test_project_standalone_change_folds_in_with_its_marker(self):
        self.declare_projects("proj-a")
        repo = self.make_project_repo("proj-a")
        self.make_repo_change(repo, "psolo", "active")
        out = self.report()
        lane, row = self.row_for(out, "psolo")
        self.assertEqual(lane, "BUILDING")
        self.assertEqual(
            row.split(),
            ["standalone", "psolo", "active", "risk", "?", "[proj-a]"])

    def test_a_project_epic_member_is_not_also_a_standalone_row(self):
        # Exclusion sets are per universe: proj-a's epic member is excluded
        # from proj-a's standalone discovery, and the root's `pm1` change —
        # a different universe — is not suppressed by proj-a's epic.
        self.declare_projects("proj-a")
        repo = self.make_project_repo("proj-a")
        self.make_epic("pe1", status="active",
                       rows=[("pm1", "A", ("low",) * 4)], root=repo)
        self.make_repo_change(repo, "pm1", "active")
        self.make_change("pm1", status="ready")
        out = self.report()
        rows = [r.split()[:2] for r in self.rows_in(out, "BUILDING")]
        self.assertEqual(rows, [["pe1", "pm1"]])
        # The root's own same-named change still renders, as a standalone row.
        self.assertEqual(
            [r.split()[:2] for r in self.rows_in(out, "READY")],
            [["standalone", "pm1"]])

    # -- (4) an absent project repo is skipped ------------------------------

    def test_absent_project_repo_is_skipped_without_error(self):
        self.declare_projects("proj-a", "proj-b")
        repo = self.make_project_repo("proj-a")
        self.make_epic("pe1", status="ready",
                       rows=[("pm1", "A", ("low",) * 4)], root=repo)
        out = self.report()
        self.assertEqual(out.splitlines()[0],
                         "1 specs · 1 epics · 0 initiatives")
        self.assertNotIn("[proj-b]", out)

    def test_an_unloadable_registry_leaves_the_board_alone(self):
        # A `workspace` value that is not an object: the chain sees the marker
        # but `load_workspace` refuses it, so registry resolution raises —
        # display must fall back to the invocation root's own universe.
        self.declare_workspace("not-an-object")
        self.make_epic("e1", status="ready", rows=[("m1", "A", ("low",) * 4)])
        out = self.report()
        self.assertEqual(out.splitlines()[0],
                         "1 specs · 1 epics · 0 initiatives")
        self.assertNotIn("[", out)

    # -- (5) inside a declared project repo the board stays per-repo --------

    def test_inside_a_declared_project_repo_the_board_is_per_repo(self):
        self.declare_projects("proj-a", "proj-b")
        repo_a = self.make_project_repo("proj-a")
        repo_b = self.make_project_repo("proj-b")
        self.make_epic("pe1", status="ready",
                       rows=[("pm1", "A", ("low",) * 4)], root=repo_a)
        self.make_epic("pe2", status="ready",
                       rows=[("pm2", "B", ("low",) * 4)], root=repo_b)
        self.make_epic("e1", status="ready", rows=[("m1", "A", ("low",) * 4)])
        out = self.report_at(repo_a)
        self.assertEqual(out.splitlines()[0],
                         "1 specs · 1 epics · 0 initiatives")
        self.assertNotIn("[proj-a]", out)
        self.assertNotIn("[proj-b]", out)
        self.assertIsNone(self.row_for(out, "pm2")[1])
        self.assertIsNone(self.row_for(out, "m1")[1])
        self.assertEqual(
            self.row_for(out, "pm1")[1].split(),
            ["pe1", "pm1", "unplanned", "risk", "low"])

    def test_the_workspace_root_itself_is_never_a_project_universe(self):
        # A registry declaring `.` as a repo path would otherwise aggregate the
        # invocation root twice; the entry resolving to the root is skipped.
        self.declare_workspace(
            {"projects": {"proj-a": {"repos": [{"path": "."}]}}})
        self.make_epic("e1", status="ready", rows=[("m1", "A", ("low",) * 4)])
        out = self.report()
        self.assertEqual(out.splitlines()[0],
                         "1 specs · 1 epics · 0 initiatives")

    # -- (6) the JSON rows carry their project ------------------------------

    def test_json_rows_carry_the_owning_project(self):
        self.declare_projects("proj-a")
        repo = self.make_project_repo("proj-a")
        self.make_epic("e1", status="ready", rows=[("m1", "A", ("low",) * 4)])
        self.make_epic("pe1", status="ready",
                       rows=[("pm1", "A", ("low",) * 4)], root=repo)
        data = self.json_report()
        self.assertEqual(data["totals"],
                         {"specs": 2, "epics": 2, "initiatives": 0})
        self.assertEqual(
            data["lanes"]["unplanned"],
            [{"epic": "e1", "slug": "m1", "state": "unplanned",
              "risk": "low", "worktree": False, "project": None},
             {"epic": "pe1", "slug": "pm1", "state": "unplanned",
              "risk": "low", "worktree": False, "project": "proj-a"}])

    def test_json_project_standalone_row_carries_its_project(self):
        self.declare_projects("proj-a")
        repo = self.make_project_repo("proj-a")
        self.make_repo_change(repo, "psolo", "active")
        data = self.json_report()
        self.assertEqual(
            data["lanes"]["building"],
            [{"epic": "standalone", "slug": "psolo", "state": "active",
              "risk": "?", "worktree": False, "project": "proj-a"}])

    # -- (7) no registry: byte-identical to today ---------------------------

    def test_without_a_registry_the_text_report_is_unchanged(self):
        self.make_epic("e1", status="ready", rows=[("m1", "A", ("low",) * 4)])
        self.make_change("solo", status="active")
        out = self.report()
        self.assertEqual(
            out,
            "1 specs · 1 epics · 0 initiatives\n"
            "shipped 0/2\n"
            "\n"
            "UNPLANNED (1)\n"
            "  %-20s %-22s %-12s risk %s\n"
            "READY (0)\n"
            "BUILDING (1)\n"
            "  %-20s %-22s %-12s risk %s\n"
            "SHIPPED (0)\n"
            % ("e1", "m1", "unplanned", "low",
               "standalone", "solo", "active", "?"))

    def test_without_a_registry_every_json_row_carries_a_null_project(self):
        self.make_epic("e1", status="ready", rows=[("m1", "A", ("low",) * 4)])
        self.make_change("solo", status="active")
        data = self.json_report()
        self.assertEqual([row["project"] for row in self.all_rows(data)],
                         [None, None])

    # -- (8) the same slug in two projects stays distinct -------------------

    def test_the_same_epic_slug_in_two_projects_stays_distinct(self):
        self.declare_projects("proj-a", "proj-b")
        repo_a = self.make_project_repo("proj-a")
        repo_b = self.make_project_repo("proj-b")
        self.make_epic("shared", status="ready",
                       rows=[("am1", "A", ("low",) * 4)], root=repo_a)
        self.make_epic("shared", status="ready",
                       rows=[("bm1", "B", ("low",) * 4)], root=repo_b)
        out = self.report()
        # Two epics, not one deduped slug.
        self.assertEqual(out.splitlines()[0],
                         "2 specs · 2 epics · 0 initiatives")
        self.assertEqual(
            self.row_for(out, "am1")[1].split(),
            ["shared", "am1", "unplanned", "risk", "low", "[proj-a]"])
        self.assertEqual(
            self.row_for(out, "bm1")[1].split(),
            ["shared", "bm1", "unplanned", "risk", "low", "[proj-b]"])

    def test_the_same_shipped_epic_slug_rolls_up_once_per_project(self):
        self.declare_projects("proj-a", "proj-b")
        repo_a = self.make_project_repo("proj-a")
        repo_b = self.make_project_repo("proj-b")
        self.make_epic("shared", status="active",
                       rows=[("am1", "A", ("low",) * 4)], root=repo_a)
        self.make_repo_completed(repo_a, "am1")
        self.make_epic("shared", status="active",
                       rows=[("bm1", "B", ("low",) * 4)], root=repo_b)
        self.make_repo_completed(repo_b, "bm1")
        self.assertEqual(
            [r.strip() for r in self.rows_in(self.report(), "SHIPPED")],
            ["shared [proj-a] (1)", "shared [proj-b] (1)"])


class WorkspaceUniverseVerbTest(WorkspaceBoardAggregationTest):
    """``epic-show`` (and ``show``'s epic fallback) and ``locate`` resolve
    across the declared workspace project universes the engine's shared
    universe-discovery seam yields (spec-status epic-status-verbs, locate-verb,
    json-output), the invocation root's own universe always winning first,
    while the mutating epic verbs stay invocation-root-only and the bare
    ``show`` board renders exactly as it does today.

    Written test-first; expected to FAIL until the universe resolution lands
    in ``spec_status.py`` (tasks 3.1-3.3)."""

    def blocks(self, stdout):
        """Split ``locate``'s stdout into a list of ``{key: value}`` dicts, one
        per blank-line-separated keyed block."""
        result = []
        for chunk in stdout.strip().split("\n\n"):
            block = {}
            for line in chunk.splitlines():
                if ":" in line:
                    key, _, value = line.partition(":")
                    block[key.strip()] = value.strip()
            if block:
                result.append(block)
        return result

    def json_at(self, root, *args):
        r = self.cli_at(root, *args)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def project_epic_fixture(self, status="active"):
        """A workspace root declaring ``proj-a``, whose repo hosts epic ``pe1``
        with an archived member ``pm1`` and an unplanned member ``pm2``."""
        self.declare_projects("proj-a")
        repo = self.make_project_repo("proj-a")
        self.make_epic("pe1", status=status,
                       metadata=["Theme: reliability"],
                       rows=[("pm1", "A", ("low",) * 4),
                             ("pm2", "B", ("high",) * 4)],
                       root=repo)
        self.make_repo_completed(repo, "pm1")
        return repo

    # -- (1) epic-show resolves a project-hosted epic ------------------------

    def test_epic_show_resolves_a_project_hosted_epic(self):
        self.project_epic_fixture()
        r = self.cli("epic-show", "pe1")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout
        lines = out.splitlines()
        self.assertEqual(lines[0], "pe1: active")
        self.assertEqual(lines[1], "Theme: reliability")
        self.assertEqual(lines[2], "project: proj-a")
        # Member states derive from the project repo, not the invocation root.
        self.assertIn("shipped 1/2", lines)
        self.assertEqual(self.lane_of(out, "pm1"), "SHIPPED")
        self.assertEqual(self.lane_of(out, "pm2"), "UNPLANNED")

    def test_project_line_follows_the_worktree_line(self):
        self.declare_projects("proj-a")
        repo = self.make_project_repo("proj-a")
        self.make_epic("pe1", status="ready",
                       metadata=["Theme: reliability"],
                       rows=[("pm1", "A", ("low",) * 4)],
                       root=os.path.join(repo, ".worktrees", "epic-pe1"))
        r = self.cli("epic-show", "pe1")
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(lines[0], "pe1: ready")
        self.assertEqual(lines[1], "Theme: reliability")
        self.assertEqual(lines[2], "worktree: epic-pe1")
        self.assertEqual(lines[3], "project: proj-a")

    def test_a_root_hosted_epic_carries_no_project_line(self):
        self.declare_projects("proj-a")
        self.make_project_repo("proj-a")
        self.make_epic("e1", status="ready", rows=[("m1", "A", ("low",) * 4)])
        r = self.cli("epic-show", "e1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("project:", r.stdout)

    def test_the_invocation_root_universe_wins_a_shared_slug(self):
        self.declare_projects("proj-a")
        repo = self.make_project_repo("proj-a")
        self.make_epic("shared", status="ready",
                       rows=[("m1", "A", ("low",) * 4)])
        self.make_epic("shared", status="complete",
                       rows=[("pm1", "B", ("low",) * 4)], root=repo)
        r = self.cli("epic-show", "shared")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines()[0], "shared: ready")
        self.assertNotIn("project:", r.stdout)
        self.assertIsNotNone(self.member_line(r.stdout, "m1"))
        self.assertIsNone(self.member_line(r.stdout, "pm1"))

    def test_show_fallback_matches_epic_show_for_a_project_epic(self):
        self.project_epic_fixture()
        show = self.cli("show", "pe1")
        epic_show = self.cli("epic-show", "pe1")
        self.assertEqual(show.returncode, 0, show.stderr)
        self.assertEqual(epic_show.returncode, 0, epic_show.stderr)
        # Byte-identical: one renderer serves both verbs, project universes too.
        self.assertEqual(show.stdout, epic_show.stdout)
        self.assertIn("project: proj-a", show.stdout)

    def test_inside_a_member_repo_epic_show_stays_per_repo(self):
        self.declare_projects("proj-a", "proj-b")
        repo_a = self.make_project_repo("proj-a")
        self.make_project_repo("proj-b")
        self.make_epic("pe2", status="ready",
                       rows=[("pm2", "B", ("low",) * 4)],
                       root=os.path.join(self.root, "proj-b"))
        r = self.cli_at(repo_a, "epic-show", "pe2")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("epic 'pe2' not found", r.stderr)

    # -- (2) the mutating epic verbs never reach a project universe ---------

    def test_epic_sync_refuses_a_project_hosted_epic(self):
        repo = self.project_epic_fixture(status="ready")
        path = os.path.join(repo, ".shipd", "epics", "pe1", "epic.md")
        with open(path, encoding="utf-8") as fh:
            before = fh.read()
        r = self.cli("epic-sync", "pe1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("epic 'pe1' not found", r.stderr)
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), before)

    def test_epic_set_status_refuses_a_project_hosted_epic(self):
        repo = self.project_epic_fixture(status="draft")
        path = os.path.join(repo, ".shipd", "epics", "pe1", "epic.md")
        with open(path, encoding="utf-8") as fh:
            before = fh.read()
        r = self.cli("epic-set-status", "ready", "pe1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("epic 'pe1' not found", r.stderr)
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), before)

    # -- (3) epic-show --json carries the owning project --------------------

    def test_epic_show_json_carries_the_owning_project(self):
        self.project_epic_fixture()
        data = self.json_at(self.root, "epic-show", "pe1", "--json")
        self.assertEqual(data["kind"], "epic")
        self.assertEqual(data["project"], "proj-a")
        self.assertIsNone(data["worktree"])
        self.assertEqual(data["shipped"], {"done": 1, "total": 2})

    def test_a_root_hosted_epics_json_project_is_null(self):
        self.declare_projects("proj-a")
        self.make_project_repo("proj-a")
        self.make_epic("e1", status="ready", rows=[("m1", "A", ("low",) * 4)])
        data = self.json_at(self.root, "epic-show", "e1", "--json")
        self.assertIsNone(data["project"])

    # -- (4) locate resolves across the universes ---------------------------

    def test_locate_finds_a_project_repo_change(self):
        self.declare_projects("proj-a")
        repo = self.make_project_repo("proj-a")
        self.make_repo_change(repo, "pchange", "active")
        r = self.cli("locate", "pchange")
        self.assertEqual(r.returncode, 0, r.stderr)
        blocks = self.blocks(r.stdout)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["change"], "pchange")
        self.assertEqual(blocks[0]["root"], os.path.abspath(repo))
        self.assertEqual(blocks[0]["dir"],
                         os.path.join(".shipd", "planned", "pchange"))
        self.assertEqual(blocks[0]["status"], "active")
        self.assertEqual(blocks[0]["project"], "proj-a")

    def test_locate_lists_the_root_block_before_the_project_block(self):
        self.declare_projects("proj-a")
        repo = self.make_project_repo("proj-a")
        self.make_change("both", status="ready")
        self.make_repo_change(repo, "both", "active")
        r = self.cli("locate", "both")
        self.assertEqual(r.returncode, 0, r.stderr)
        blocks = self.blocks(r.stdout)
        self.assertEqual([b["root"] for b in blocks],
                         [os.path.abspath(self.root), os.path.abspath(repo)])
        # Only the project block carries the annotation.
        self.assertNotIn("project", blocks[0])
        self.assertEqual(blocks[1]["project"], "proj-a")

    def test_locate_finds_a_change_in_a_project_repos_worktree(self):
        self.declare_projects("proj-a")
        repo = self.make_project_repo("proj-a")
        wt = os.path.join(repo, ".worktrees", "member-a")
        self.make_repo_change(wt, "member-a", "rejected")
        r = self.cli("locate", "member-a")
        self.assertEqual(r.returncode, 0, r.stderr)
        blocks = self.blocks(r.stdout)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["root"], os.path.abspath(wt))
        self.assertEqual(blocks[0]["status"], "rejected")
        self.assertEqual(blocks[0]["project"], "proj-a")

    def test_inside_a_member_repo_locate_stays_per_repo(self):
        self.declare_projects("proj-a", "proj-b")
        repo_a = self.make_project_repo("proj-a")
        repo_b = self.make_project_repo("proj-b")
        self.make_repo_change(repo_a, "x", "ready")
        self.make_repo_change(repo_b, "x", "active")
        r = self.cli_at(repo_a, "locate", "x")
        self.assertEqual(r.returncode, 0, r.stderr)
        blocks = self.blocks(r.stdout)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["root"], os.path.abspath(repo_a))
        self.assertNotIn("project", blocks[0])

    def test_locate_of_an_unknown_change_still_errors(self):
        self.declare_projects("proj-a")
        self.make_project_repo("proj-a")
        r = self.cli("locate", "no-such-change")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no-such-change", r.stderr)
        self.assertIn(os.path.abspath(self.root), r.stderr)

    # -- (5) locate --json rows always carry their project ------------------

    def test_locate_json_rows_always_carry_their_project(self):
        self.declare_projects("proj-a")
        repo = self.make_project_repo("proj-a")
        self.make_change("both", status="ready")
        self.make_repo_change(repo, "both", "active")
        rows = self.json_at(self.root, "locate", "both", "--json")
        self.assertEqual(
            rows,
            [{"change": "both", "root": os.path.abspath(self.root),
              "dir": os.path.join(".shipd", "planned", "both"),
              "status": "ready", "project": None},
             {"change": "both", "root": os.path.abspath(repo),
              "dir": os.path.join(".shipd", "planned", "both"),
              "status": "active", "project": "proj-a"}])

    # -- (6) the bare board renders exactly as it does today ----------------

    def test_the_workspace_board_renders_unchanged_through_the_seam(self):
        self.declare_projects("proj-a")
        repo = self.make_project_repo("proj-a")
        self.make_epic("e1", status="ready", rows=[("m1", "A", ("low",) * 4)])
        self.make_epic("pe1", status="ready",
                       rows=[("pm1", "B", ("low",) * 4)], root=repo)
        self.make_repo_change(repo, "psolo", "active")
        self.assertEqual(
            self.report(),
            "2 specs · 2 epics · 0 initiatives\n"
            "shipped 0/3\n"
            "\n"
            "UNPLANNED (2)\n"
            "  %-20s %-22s %-12s risk %s\n"
            "  %-20s %-22s %-12s risk %s [proj-a]\n"
            "READY (0)\n"
            "BUILDING (1)\n"
            "  %-20s %-22s %-12s risk %s [proj-a]\n"
            "SHIPPED (0)\n"
            % ("e1", "m1", "unplanned", "low",
               "pe1", "pm1", "unplanned", "low",
               "standalone", "psolo", "active", "?"))


class InitiativeVerbTest(SpecStatusTestBase):
    """The three initiative status verbs (spec-status initiative-status-verbs):
    ``initiative-show``, ``initiative-sync``, ``initiative-set-status``.

    ``self.root`` doubles as the workspace root (its ``.shipd-config.json``
    declares ``workspace`` so ``find_workspace_root`` resolves there); briefs
    live at ``<root>/.shipd/initiatives/<slug>/brief.md``. The no-workspace cases
    simply omit the declaration, and no ancestor of the system temp dir carries
    one."""

    def make_workspace(self):
        self.declare_workspace()

    def write_brief(self, slug, status="open", requirements=None,
                    metadata=None):
        bdir = os.path.join(self.root, ".shipd", "initiatives", slug)
        os.makedirs(bdir, exist_ok=True)
        if requirements is None:
            requirements = ["- [ ] Do it"]
        header = ["# %s" % slug, "Status: %s" % status]
        if metadata:
            header.extend(metadata)
        text = ("\n".join(header) + "\n\nGoal prose.\n\n## Requirements\n\n"
                + "\n".join(requirements) + "\n")
        with open(os.path.join(bdir, "brief.md"), "w", encoding="utf-8") as fh:
            fh.write(text)

    def read_brief(self, slug):
        with open(os.path.join(self.root, ".shipd", "initiatives", slug,
                               "brief.md"), encoding="utf-8") as fh:
            return fh.read()

    # -- initiative-show ---------------------------------------------------

    def test_initiative_show_lists_status_metadata_and_progress(self):
        self.make_workspace()
        self.write_brief(
            "mvp-readiness", status="open", metadata=["Project: alpha"],
            requirements=["- [x] First outcome", "- [ ] Second outcome",
                          "- [ ] Third outcome"])
        r = self.cli("initiative-show", "mvp-readiness")
        self.assertEqual(r.returncode, 0)
        out = r.stdout
        self.assertIn("mvp-readiness: open", out)
        self.assertIn("Project: alpha", out)
        self.assertIn("1/3", out)
        self.assertIn("First outcome", out)
        self.assertIn("Second outcome", out)

    # -- initiative-sync ---------------------------------------------------

    def test_initiative_sync_derives_achieved(self):
        self.make_workspace()
        self.write_brief("mvp-readiness", status="open",
                         requirements=["- [x] a", "- [x] b"])
        r = self.cli("initiative-sync", "mvp-readiness")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "achieved")
        self.assertIn("Status: achieved", self.read_brief("mvp-readiness"))

    def test_initiative_sync_derives_open_when_any_unticked(self):
        self.make_workspace()
        self.write_brief("mvp-readiness", status="achieved",
                         requirements=["- [x] a", "- [ ] b"])
        r = self.cli("initiative-sync", "mvp-readiness")
        self.assertEqual(r.stdout.strip(), "open")
        self.assertIn("Status: open", self.read_brief("mvp-readiness"))

    def test_initiative_sync_never_touches_dropped(self):
        self.make_workspace()
        self.write_brief("mvp-readiness", status="dropped",
                         requirements=["- [x] a", "- [x] b"])
        r = self.cli("initiative-sync", "mvp-readiness")
        self.assertEqual(r.stdout.strip(), "dropped")
        self.assertIn("Status: dropped", self.read_brief("mvp-readiness"))

    # -- initiative-set-status ---------------------------------------------

    def test_initiative_set_status_writes_valid_value(self):
        self.make_workspace()
        self.write_brief("mvp-readiness", status="open")
        r = self.cli("initiative-set-status", "achieved", "mvp-readiness")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "achieved")
        self.assertIn("Status: achieved", self.read_brief("mvp-readiness"))

    def test_initiative_set_status_invalid_value_errors(self):
        self.make_workspace()
        self.write_brief("mvp-readiness", status="open")
        before = self.read_brief("mvp-readiness")
        r = self.cli("initiative-set-status", "pending", "mvp-readiness")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Error:", r.stderr)
        self.assertEqual(self.read_brief("mvp-readiness"), before)

    def _git(self, *args):
        return subprocess.run(
            ["git", "-C", self.root, *args], capture_output=True, text=True,
            check=True).stdout

    def _git_workspace_with_brief(self, requirements=None):
        """A git-initialized workspace whose brief is installed and
        committed; the repo carries no `origin`, so no push is scheduled."""
        self.make_workspace()
        self.write_brief("mvp-readiness", status="open",
                         requirements=requirements)
        self._git("init", "-q")
        self._git("config", "user.email", "test@example.com")
        self._git("config", "user.name", "Test")
        self._git("add", "-A")
        self._git("commit", "-q", "-m", "seed")

    def _head(self):
        subject = self._git("log", "-1", "--format=%s").strip()
        files = sorted(p for p in self._git(
            "show", "--name-only", "--format=", "HEAD").split("\n")
            if p.strip())
        return subject, files

    def test_initiative_set_status_commits_the_brief(self):
        """shipd-workspace workspace-artifact-autocommit: `A status change
        commits the brief`."""
        self._git_workspace_with_brief()
        r = self.cli("initiative-set-status", "achieved", "mvp-readiness")
        self.assertEqual(r.returncode, 0, r.stderr)
        subject, files = self._head()
        self.assertTrue(subject.endswith(
            "shipd: initiative mvp-readiness status achieved"), subject)
        self.assertEqual(files, [".shipd/initiatives/mvp-readiness/brief.md"])

    def test_initiative_sync_commits_the_rewritten_brief(self):
        """shipd-workspace workspace-artifact-autocommit: an
        `initiative-sync` rewrite commits the brief."""
        self._git_workspace_with_brief(requirements=["- [x] a"])
        r = self.cli("initiative-sync", "mvp-readiness")
        self.assertEqual(r.returncode, 0, r.stderr)
        subject, files = self._head()
        self.assertTrue(subject.endswith(
            "shipd: initiative mvp-readiness status achieved"), subject)
        self.assertEqual(files, [".shipd/initiatives/mvp-readiness/brief.md"])

    # -- no workspace ------------------------------------------------------

    def test_verbs_require_a_workspace(self):
        # No marker written → no discoverable workspace from self.root.
        for argv in (["initiative-show", "mvp-readiness"],
                     ["initiative-sync", "mvp-readiness"],
                     ["initiative-set-status", "achieved", "mvp-readiness"]):
            r = self.cli(*argv)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("no workspace", r.stderr.lower())


class WorkspaceShowTest(SpecStatusTestBase):
    """The ``workspace-show`` and ``project-show`` status verbs (spec-status
    workspace-status-verbs).

    ``self.root`` doubles as the workspace root (its ``.shipd-config.json``
    declares ``workspace`` so ``find_workspace_root`` resolves there). Project
    repo paths are workspace-root-relative; a ``(absent)`` annotation marks a
    path that is not a directory on this machine. The no-workspace cases omit
    the declaration, and no ancestor of the system temp dir carries one."""

    def make_workspace(self, registry):
        self.declare_workspace(registry)

    def write_brief(self, slug, status="open", project=None,
                    requirements=None):
        bdir = os.path.join(self.root, ".shipd", "initiatives", slug)
        os.makedirs(bdir, exist_ok=True)
        if requirements is None:
            requirements = ["- [ ] Do it"]
        header = ["# %s" % slug, "Status: %s" % status]
        if project is not None:
            header.append("Project: %s" % project)
        text = ("\n".join(header) + "\n\nGoal prose.\n\n## Requirements\n\n"
                + "\n".join(requirements) + "\n")
        with open(os.path.join(bdir, "brief.md"), "w", encoding="utf-8") as fh:
            fh.write(text)

    def _standard_workspace(self):
        """A workspace declaring project ``alpha`` with one present repo
        (``present-repo``) and one absent repo (``absent-repo``), plus an
        initiative ``mvp-readiness`` scoped ``Project: alpha``."""
        os.makedirs(os.path.join(self.root, "present-repo"), exist_ok=True)
        self.make_workspace({"projects": {
            "alpha": {"repos": ["present-repo", "absent-repo"]}}})
        self.write_brief("mvp-readiness", status="open", project="alpha")

    def write_context(self, slug, text="Steering prose.\n"):
        cdir = os.path.join(self.root, ".shipd", "projects", slug)
        os.makedirs(cdir, exist_ok=True)
        with open(os.path.join(cdir, "context.md"), "w",
                  encoding="utf-8") as fh:
            fh.write(text)

    # -- workspace-show ----------------------------------------------------

    def test_workspace_show_lists_projects_and_initiatives(self):
        self._standard_workspace()
        r = self.cli("workspace-show")
        self.assertEqual(r.returncode, 0)
        out = r.stdout
        self.assertIn(self.root, out)          # the workspace root
        self.assertIn("alpha", out)
        self.assertIn("present-repo", out)
        self.assertIn("absent-repo", out)
        self.assertIn("(absent)", out)         # absent repo annotated
        self.assertIn("context: no", out)
        self.assertIn("mvp-readiness", out)    # initiative with status + scope
        self.assertIn("open", out)
        # The current repo (== ws root) resolves to no declared project.
        self.assertIn("implicit default", out)

    def test_workspace_show_reports_context_present(self):
        self._standard_workspace()
        self.write_context("alpha")
        r = self.cli("workspace-show")
        self.assertEqual(r.returncode, 0)
        self.assertIn("context: yes", r.stdout)

    def test_workspace_show_prints_focus_when_declared(self):
        os.makedirs(os.path.join(self.root, "present-repo"), exist_ok=True)
        self.make_workspace({"focus": "alpha", "projects": {
            "alpha": {"repos": ["present-repo"]}}})
        r = self.cli("workspace-show")
        self.assertEqual(r.returncode, 0)
        self.assertIn("focus", r.stdout)
        self.assertIn("alpha", r.stdout)

    def test_workspace_show_omits_focus_when_absent(self):
        self._standard_workspace()
        r = self.cli("workspace-show")
        self.assertEqual(r.returncode, 0)
        self.assertNotIn("focus", r.stdout)

    def test_workspace_show_annotates_url_entries(self):
        os.makedirs(os.path.join(self.root, "present-repo"), exist_ok=True)
        self.make_workspace({"projects": {
            "alpha": {"repos": [
                {"path": "present-repo",
                 "url": "git@example.com:present.git"}]}}})
        r = self.cli("workspace-show")
        self.assertEqual(r.returncode, 0)
        self.assertIn("present-repo", r.stdout)
        self.assertIn("[url]", r.stdout)

    # -- project-show ------------------------------------------------------

    def test_project_show_annotates_url_and_shows_object_path(self):
        os.makedirs(os.path.join(self.root, "present-repo"), exist_ok=True)
        self.make_workspace({"projects": {
            "alpha": {"repos": [
                "absent-string",
                {"path": "present-repo",
                 "url": "git@example.com:present.git"}]}}})
        r = self.cli("project-show", "alpha")
        self.assertEqual(r.returncode, 0)
        out = r.stdout
        # Object entry's path displays exactly like a string entry.
        self.assertIn("present-repo", out)
        self.assertIn("absent-string", out)
        self.assertIn("[url]", out)

    def test_project_show_lists_repos_context_and_scoped_initiatives(self):
        self._standard_workspace()
        r = self.cli("project-show", "alpha")
        self.assertEqual(r.returncode, 0)
        out = r.stdout
        self.assertIn("present-repo", out)
        self.assertIn("absent-repo", out)
        self.assertIn("(absent)", out)
        self.assertIn("context: no", out)
        self.assertIn("mvp-readiness", out)

    def test_project_show_unknown_slug_errors_naming_declared(self):
        self._standard_workspace()
        r = self.cli("project-show", "beta")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("alpha", r.stderr)       # names the declared slugs

    # -- no workspace ------------------------------------------------------

    def test_verbs_require_a_workspace(self):
        for argv in (["workspace-show"], ["project-show", "alpha"]):
            r = self.cli(*argv)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("no workspace", r.stderr.lower())


class WorkspaceShowMemberMapTest(SpecStatusTestBase):
    """``workspace-show`` with the machine-local member map at
    ``.shipd-workspace.local.json`` (shipd-workspace workspace-member-map): a
    mapped member is probed at — and annotated with — its mapped destination, a
    map key matching no manifest member path is a note rather than an error, and
    a malformed map fails the verb naming the file.

    ``self.outside`` is a second temporary directory, so every mapped checkout
    genuinely lies outside the workspace root."""

    def setUp(self):
        super().setUp()
        self.outside = tempfile.mkdtemp(prefix="spec-status-outside-")
        self.addCleanup(shutil.rmtree, self.outside, True)

    def write_repo_map(self, repos):
        """Declare ``repos`` as the workspace root's machine-local member map."""
        self.write_raw_repo_map(json.dumps({"repos": repos}))

    def write_raw_repo_map(self, payload):
        with open(os.path.join(self.root, ".shipd-workspace.local.json"), "w",
                  encoding="utf-8") as fh:
            fh.write(payload)

    def checkout(self, name, create=True):
        """An ``outside`` path, created on disk unless ``create`` is false."""
        path = os.path.join(self.outside, name)
        if create:
            os.makedirs(path, exist_ok=True)
        return path

    def test_mapped_member_is_present_via_its_mapped_destination(self):
        target = self.checkout("shipd")
        self.declare_workspace({"projects": {"alpha": {"repos": ["shipd"]}}})
        self.write_repo_map({"shipd": target})
        r = self.cli("workspace-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("[mapped -> %s]" % target, r.stdout)
        self.assertNotIn("(absent)", r.stdout)

    def test_mapped_member_with_a_missing_destination_is_absent(self):
        target = self.checkout("gone", create=False)
        self.declare_workspace({"projects": {"alpha": {"repos": ["shipd"]}}})
        self.write_repo_map({"shipd": target})
        r = self.cli("workspace-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("(absent)", r.stdout)
        self.assertIn("[mapped -> %s]" % target, r.stdout)

    def test_mapped_member_json_carries_the_resolved_destination(self):
        target = self.checkout("shipd")
        self.declare_workspace({"projects": {"alpha": {"repos": [
            "shipd", "in-workspace"]}}})
        self.write_repo_map({"shipd": target})
        r = self.cli("workspace-show", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        repos = json.loads(r.stdout)["projects"][0]["repos"]
        self.assertEqual(repos, [
            {"path": "shipd", "present": True, "url": None, "mapped": target},
            {"path": "in-workspace", "present": False, "url": None}])

    def test_unknown_map_key_is_a_note_and_exits_zero(self):
        self.declare_workspace({"projects": {"alpha": {"repos": ["shipd"]}}})
        self.write_repo_map({"gone-member": self.checkout("gone-member")})
        r = self.cli("workspace-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("gone-member", r.stdout)
        self.assertIn("note", r.stdout)

    def test_unknown_map_key_surfaces_in_the_json_report(self):
        self.declare_workspace({"projects": {"alpha": {"repos": ["shipd"]}}})
        self.write_repo_map({"gone-member": self.checkout("gone-member")})
        r = self.cli("workspace-show", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            json.loads(r.stdout)["unknown_map_keys"], ["gone-member"])

    def test_malformed_map_fails_naming_the_file(self):
        self.declare_workspace({"projects": {"alpha": {"repos": ["shipd"]}}})
        self.write_raw_repo_map(json.dumps({"repos": []}))
        r = self.cli("workspace-show")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(".shipd-workspace.local.json", r.stderr)


class WorkspaceShowChainTest(SpecStatusTestBase):
    """``workspace-show``'s registry provenance when the project registry
    falls through the workspace chain (spec-status workspace-status-verbs,
    shipd-workspace workspace-chain-facilities). ``self.root`` is the outer
    workspace; ``self.inner`` nests beneath it and ``self.repo`` (under
    ``self.inner``) is where the verb runs from."""

    def setUp(self):
        super().setUp()
        self.inner = os.path.join(self.root, "nested")
        os.makedirs(self.inner, exist_ok=True)
        self.repo = os.path.join(self.inner, "repo")
        os.makedirs(self.repo, exist_ok=True)

    def cli_at(self, cwd, *args):
        return subprocess.run(
            ["python3", SCRIPT, "--root", cwd, *args],
            capture_output=True, text=True)

    def test_nested_workspace_with_no_projects_inherits_the_outer_registry(self):
        self.declare_workspace({"projects": {
            "alpha": {"repos": ["present-repo"]}}})  # outer, at self.root
        os.makedirs(os.path.join(self.root, "present-repo"), exist_ok=True)
        self.declare_workspace(root=self.inner)  # inner declares no projects

        r = self.cli_at(self.repo, "workspace-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("alpha", r.stdout)
        self.assertIn("present-repo", r.stdout)
        # Provenance names the outer root exactly (full-line match, since the
        # outer root is a path *prefix* of the inner one — a plain substring
        # check would pass even without real provenance).
        lines = r.stdout.splitlines()
        self.assertIn("registry: %s" % self.root, lines)

    def test_nested_workspace_with_own_projects_shows_only_its_own(self):
        self.declare_workspace({"projects": {
            "alpha": {"repos": ["outer-repo"]}}})  # outer, at self.root
        os.makedirs(os.path.join(self.root, "outer-repo"), exist_ok=True)
        os.makedirs(os.path.join(self.inner, "inner-repo"), exist_ok=True)
        self.declare_workspace(
            {"projects": {"beta": {"repos": ["inner-repo"]}}},
            root=self.inner)  # inner declares its own projects

        r = self.cli_at(self.repo, "workspace-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("beta", r.stdout)
        self.assertIn("inner-repo", r.stdout)
        self.assertNotIn("alpha", r.stdout)
        self.assertNotIn("outer-repo", r.stdout)
        # No provenance line: the effective registry is the workspace's own.
        lines = r.stdout.splitlines()
        self.assertFalse(any(line.startswith("registry: ") for line in lines))


class TestInitVerb(SpecStatusTestBase):
    """The ``init`` verb (spec-status layout-init-verb): create the content
    directory's ``verified/``/``planned/``/``completed/``/``research/`` layout
    safely, report one ``created``/``exists`` line per directory plus the ready
    summary, and never touch anything that already exists."""

    SUMMARY = "all shipd directories are ready"

    def init(self, *args):
        """Drive the verb with ``--root`` *after* the verb, the form the
        ``shipd init`` binary delegation produces."""
        return subprocess.run(
            ["python3", SCRIPT, "init", "--root", self.root, *args],
            capture_output=True, text=True)

    NAMES = ("verified", "planned", "completed", "research")

    def layout(self, content=".shipd"):
        return [os.path.join(self.root, content, name) for name in self.NAMES]

    def test_fresh_root_gets_the_full_layout(self):
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stderr)
        for path in self.layout():
            self.assertTrue(os.path.isdir(path), path)
        lines = r.stdout.splitlines()
        self.assertEqual(
            sorted(lines[:len(self.NAMES)]),
            sorted(["created %s" % os.path.join(".shipd", name) + os.sep
                    for name in self.NAMES]))
        self.assertEqual(lines[-1], self.SUMMARY)

    def test_existing_content_is_never_clobbered(self):
        spec = os.path.join(self.root, ".shipd", "verified", "example",
                            "spec.md")
        os.makedirs(os.path.dirname(spec))
        with open(spec, "w", encoding="utf-8") as fh:
            fh.write("## Requirements\n")
        report = os.path.join(self.root, ".shipd", "research", "probe",
                              "report.md")
        os.makedirs(os.path.dirname(report))
        with open(report, "w", encoding="utf-8") as fh:
            fh.write("## Sources\n")
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(spec, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "## Requirements\n")
        with open(report, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "## Sources\n")
        lines = r.stdout.splitlines()
        self.assertIn("exists %s" % os.path.join(".shipd", "verified") + os.sep,
                      lines)
        self.assertIn("exists %s" % os.path.join(".shipd", "research") + os.sep,
                      lines)
        self.assertIn(
            "created %s" % os.path.join(".shipd", "planned") + os.sep, lines)
        self.assertIn(
            "created %s" % os.path.join(".shipd", "completed") + os.sep, lines)
        self.assertEqual(lines[-1], self.SUMMARY)

    def test_second_run_is_idempotent(self):
        self.assertEqual(self.init().returncode, 0)
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        for name in self.NAMES:
            self.assertIn(
                "exists %s" % os.path.join(".shipd", name) + os.sep, lines)
        self.assertNotIn("created", r.stdout)
        self.assertEqual(lines[-1], self.SUMMARY)

    def test_file_at_the_content_directory_refuses(self):
        blocker = os.path.join(self.root, ".shipd")
        with open(blocker, "w", encoding="utf-8") as fh:
            fh.write("not a directory\n")
        r = self.init()
        self.assertEqual(r.returncode, 1)
        self.assertIn("Error:", r.stderr)
        self.assertIn(blocker, r.stderr)
        self.assertTrue(os.path.isfile(blocker))

    def test_file_at_a_target_refuses_and_creates_nothing(self):
        os.makedirs(os.path.join(self.root, ".shipd"))
        blocker = os.path.join(self.root, ".shipd", "planned")
        with open(blocker, "w", encoding="utf-8") as fh:
            fh.write("not a directory\n")
        r = self.init()
        self.assertEqual(r.returncode, 1)
        self.assertIn("Error:", r.stderr)
        self.assertIn(blocker, r.stderr)
        # Nothing is created: the check precedes every makedirs call.
        self.assertFalse(
            os.path.exists(os.path.join(self.root, ".shipd", "verified")))
        self.assertFalse(
            os.path.exists(os.path.join(self.root, ".shipd", "completed")))
        self.assertTrue(os.path.isfile(blocker))

    def test_file_at_research_refuses_and_creates_nothing(self):
        # `research` joined the created set last, so it is the target most
        # likely to be probed after the others: the refusal still precedes
        # every makedirs call.
        os.makedirs(os.path.join(self.root, ".shipd"))
        blocker = os.path.join(self.root, ".shipd", "research")
        with open(blocker, "w", encoding="utf-8") as fh:
            fh.write("not a directory\n")
        r = self.init()
        self.assertEqual(r.returncode, 1)
        self.assertIn("Error:", r.stderr)
        self.assertIn(blocker, r.stderr)
        for name in ("verified", "planned", "completed"):
            self.assertFalse(
                os.path.exists(os.path.join(self.root, ".shipd", name)))
        self.assertTrue(os.path.isfile(blocker))

    def test_configured_content_directory_is_honored(self):
        with open(os.path.join(self.root, ".shipd-config.json"), "w",
                  encoding="utf-8") as fh:
            json.dump({"dir": "specs"}, fh)
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stderr)
        for path in self.layout("specs"):
            self.assertTrue(os.path.isdir(path), path)
        self.assertFalse(
            os.path.isdir(os.path.join(self.root, ".shipd", "verified")))
        self.assertIn("created %s" % os.path.join("specs", "verified") + os.sep,
                      r.stdout.splitlines())

    def test_root_before_the_verb_still_resolves(self):
        # The shared `--root` default: the pre-verb form the rest of the suite
        # drives every verb with keeps working.
        r = self.cli("init")
        self.assertEqual(r.returncode, 0, r.stderr)
        for path in self.layout():
            self.assertTrue(os.path.isdir(path), path)

    # -- the copyable config sample ----------------------------------------

    SAMPLE_NAME = "shipd.config.example.json"
    REFERENCE = os.path.normpath(
        os.path.join(HERE, "..", "references", SAMPLE_NAME))

    def sample_path(self, content=".shipd"):
        return os.path.join(self.root, content, self.SAMPLE_NAME)

    def test_fresh_init_installs_the_config_sample(self):
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stderr)
        installed = self.sample_path()
        self.assertTrue(os.path.isfile(installed), installed)
        with open(installed, encoding="utf-8") as fh:
            got = fh.read()
        with open(self.REFERENCE, encoding="utf-8") as fh:
            self.assertEqual(got, fh.read())
        lines = r.stdout.splitlines()
        expected = "created %s" % os.path.join(".shipd", self.SAMPLE_NAME)
        # Between the four directory lines and the ready summary, and with no
        # trailing separator — it is a file, not a directory.
        self.assertEqual(lines[len(self.NAMES)], expected)
        self.assertEqual(lines[-1], self.SUMMARY)

    def test_existing_sample_copy_is_never_rewritten(self):
        self.assertEqual(self.init().returncode, 0)
        installed = self.sample_path()
        with open(installed, "w", encoding="utf-8") as fh:
            fh.write('{"dir": "mine"}\n')
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(installed, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), '{"dir": "mine"}\n')
        lines = r.stdout.splitlines()
        self.assertEqual(
            lines[len(self.NAMES)],
            "exists %s" % os.path.join(".shipd", self.SAMPLE_NAME))
        self.assertEqual(lines[-1], self.SUMMARY)

    def test_missing_reference_warns_without_failing(self):
        # An engine copy whose sibling `references/` is absent — the shape a
        # broken plugin snapshot presents. The layout, not the sample, is the
        # verb's contract, so the run still succeeds.
        engine = tempfile.mkdtemp(prefix="spec-status-engine-")
        self.addCleanup(shutil.rmtree, engine, True)
        scripts = os.path.join(engine, "scripts")
        shutil.copytree(os.path.dirname(SCRIPT), scripts)
        probed = os.path.normpath(
            os.path.join(scripts, "..", "references", self.SAMPLE_NAME))
        r = subprocess.run(
            ["python3", os.path.join(scripts, "spec_status.py"),
             "init", "--root", self.root],
            capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        for path in self.layout():
            self.assertTrue(os.path.isdir(path), path)
        self.assertFalse(os.path.exists(self.sample_path()))
        warnings = [line for line in r.stderr.splitlines() if line.strip()]
        self.assertEqual(len(warnings), 1, r.stderr)
        self.assertIn(probed, warnings[0])
        lines = r.stdout.splitlines()
        self.assertEqual(lines[-1], self.SUMMARY)

    # -- the local-state ignore rules --------------------------------------

    RULES = (".shipd/state.json", ".shipd/autopilot/")

    def gitignore(self):
        path = os.path.join(self.root, ".gitignore")
        if not os.path.exists(path):
            return None
        with open(path, encoding="utf-8") as fh:
            return fh.read()

    def _git(self, *args):
        subprocess.run(["git", *args], capture_output=True, text=True,
                       check=True)

    def test_fresh_init_seeds_the_ignore_rules(self):
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stderr)
        body = self.gitignore()
        self.assertIsNotNone(body)
        for rule in self.RULES:
            self.assertIn(rule, body)
        lines = r.stdout.splitlines()
        # Directly after the config-sample line and before the summary.
        self.assertEqual(
            lines[len(self.NAMES) + 1:-1],
            ["ignored %s" % rule for rule in self.RULES])

    def test_rerun_reports_rules_exist(self):
        self.assertEqual(self.init().returncode, 0)
        before = self.gitignore()
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        for rule in self.RULES:
            self.assertIn("exists %s" % rule, lines)
        self.assertEqual(self.gitignore(), before)

    def test_init_untracks_tracked_local_state(self):
        self._git("init", "-q", self.root)
        state = os.path.join(self.root, ".shipd", "state.json")
        beat = os.path.join(
            self.root, ".shipd", "autopilot", "demo-build-heartbeat.json")
        os.makedirs(os.path.dirname(beat))
        with open(state, "w", encoding="utf-8") as fh:
            fh.write('{"current_spec": "old"}\n')
        with open(beat, "w", encoding="utf-8") as fh:
            fh.write("{}\n")
        self._git("-C", self.root, "add", "-A")
        self._git("-C", self.root, "-c", "user.name=t", "-c",
                  "user.email=t@x", "commit", "-q", "-m", "seed")
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        for path in (".shipd/state.json",
                     ".shipd/autopilot/demo-build-heartbeat.json"):
            line = "untracked %s" % path
            self.assertIn(line, lines)
            self.assertLess(lines.index(line), lines.index(self.SUMMARY))
        tracked = subprocess.run(
            ["git", "-C", self.root, "ls-files", "--", ".shipd"],
            capture_output=True, text=True, check=True)
        self.assertEqual(tracked.stdout.strip(), "")
        self.assertTrue(os.path.isfile(state))
        self.assertTrue(os.path.isfile(beat))

    def test_configured_dir_names_the_rules(self):
        with open(os.path.join(self.root, ".shipd-config.json"), "w",
                  encoding="utf-8") as fh:
            json.dump({"dir": "specs"}, fh)
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stderr)
        rules = [line for line in self.gitignore().splitlines() if line.strip()]
        self.assertEqual(len(rules), 2)
        for rule in rules:
            self.assertTrue(rule.startswith("specs/"), rule)
            self.assertFalse(rule.startswith(".shipd"), rule)
        self.assertTrue(rules[0].endswith("state.json"), rules[0])
        self.assertTrue(rules[1].endswith("autopilot/"), rules[1])


class TestInitStatusVerb(SpecStatusTestBase):
    """The ``init-status`` verb (spec-status layout-status-verb): a read-only
    verdict — ``first-run``, ``layout-missing``, or ``ready`` — plus the action
    a skill takes."""

    def run_status(self, *args, env_extra=None, root=None):
        env = dict(os.environ)
        env["HOME"] = self._base_home
        env.pop("SHIPD_UNATTENDED", None)
        env.update(env_extra or {})
        return subprocess.run(
            ["python3", SCRIPT, "init-status", "--root", root or self.root,
             *args],
            capture_output=True, text=True, env=env)

    def write_config(self, data, root=None):
        with open(os.path.join(root or self.root, ".shipd-config.json"), "w",
                  encoding="utf-8") as fh:
            fh.write(data if isinstance(data, str) else json.dumps(data))

    def test_bare_root_is_first_run_and_untouched(self):
        r = self.run_status()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines(), [
            "verdict: first-run", "content-dir: .shipd",
            "unattended: false", "action: wizard"])
        self.assertEqual(os.listdir(self.root), [])

    def test_repo_config_without_folders_is_layout_missing(self):
        self.write_config({"dir": "specs"})
        r = self.run_status()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("verdict: layout-missing", r.stdout)
        self.assertIn("content-dir: specs", r.stdout)
        self.assertIn("action: scaffold", r.stdout)

    def test_partial_layout_is_layout_missing(self):
        os.makedirs(os.path.join(self.root, ".shipd", "verified"))
        r = self.run_status()
        self.assertIn("verdict: layout-missing", r.stdout)

    def test_workspace_config_alone_is_first_run(self):
        parent = tempfile.mkdtemp(prefix="spec-status-ws-")
        self.addCleanup(shutil.rmtree, parent, ignore_errors=True)
        self.write_config({"workspace": {"members": []}}, root=parent)
        root = os.path.join(parent, "repo")
        os.makedirs(root)
        r = self.run_status(root=root)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("verdict: first-run", r.stdout)

    def test_initialized_root_is_ready(self):
        subprocess.run(["python3", SCRIPT, "init", "--root", self.root],
                       capture_output=True, text=True, check=True)
        r = self.run_status()
        self.assertIn("verdict: ready", r.stdout)
        self.assertIn("action: none", r.stdout)

    def test_unattended_env_and_flag_scaffold(self):
        for r in (self.run_status(env_extra={"SHIPD_UNATTENDED": "1"}),
                  self.run_status("--unattended")):
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("verdict: first-run", r.stdout)
            self.assertIn("unattended: true", r.stdout)
            self.assertIn("action: scaffold", r.stdout)

    def test_only_one_switches_unattended_on(self):
        r = self.run_status(env_extra={"SHIPD_UNATTENDED": "0"})
        self.assertIn("unattended: false", r.stdout)
        self.assertIn("action: wizard", r.stdout)

    def test_json_output(self):
        r = self.run_status("--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertEqual(data["verdict"], "first-run")
        self.assertEqual(os.path.realpath(data["content_dir"]),
                         os.path.realpath(os.path.join(self.root, ".shipd")))
        self.assertTrue(os.path.isabs(data["content_dir"]))
        self.assertIs(data["unattended"], False)
        self.assertEqual(data["action"], "wizard")

    def test_malformed_repo_config_is_an_error(self):
        self.write_config("{not json")
        r = self.run_status()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Error:", r.stderr + r.stdout)
        self.assertIn(".shipd-config.json", r.stderr + r.stdout)


class WorkspaceInitTest(SpecStatusTestBase):
    """The ``workspace-init <path>`` verb (spec-status workspace-init-verb).

    Unlike the other workspace verbs, ``workspace-init`` runs precisely when no
    workspace is discoverable, so it takes an explicit positional target rather
    than resolving one. No ancestor of the system temp dir declares one."""

    def marker_path(self, target):
        return os.path.join(target, ".shipd-config.json")

    def test_init_creates_and_prints_root(self):
        target = os.path.join(self.root, "ws")
        os.makedirs(target)
        r = self.cli("workspace-init", target)
        self.assertEqual(r.returncode, 0)
        self.assertIn(target, r.stdout)
        marker = self.marker_path(target)
        self.assertTrue(os.path.isfile(marker))
        with open(marker, encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(data["workspace"], {})

    def test_init_refuses_under_existing_workspace(self):
        # A workspace declared at self.root is discoverable from the target.
        self.declare_workspace()
        target = os.path.join(self.root, "nested")
        os.makedirs(target)
        r = self.cli("workspace-init", target)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(self.root, r.stderr)
        self.assertFalse(os.path.exists(self.marker_path(target)))

    # -- git option --------------------------------------------------------

    MEMBERS_BEGIN = "# >>> shipd-workspace members"
    MEMBERS_END = "# <<< shipd-workspace members"

    def _git_init(self, target):
        subprocess.run(["git", "init", target],
                       capture_output=True, text=True, check=True)

    def test_git_flag_seeds_repo_and_ignore_block(self):
        # A non-git target (the system temp dir is not a git work tree).
        target = os.path.join(self.root, "ws")
        os.makedirs(target)
        r = self.cli("workspace-init", target, "--git")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.isdir(os.path.join(target, ".git")))
        gi = os.path.join(target, ".gitignore")
        self.assertTrue(os.path.isfile(gi))
        with open(gi, encoding="utf-8") as fh:
            body = fh.read()
        self.assertIn(self.MEMBERS_BEGIN, body)
        self.assertIn(self.MEMBERS_END, body)

    def test_git_flag_inside_work_tree_does_not_reinit_or_duplicate(self):
        # self.root is a git work tree; the target is a directory inside it
        # that already carries the marked block.
        self._git_init(self.root)
        target = os.path.join(self.root, "ws")
        os.makedirs(target)
        with open(os.path.join(target, ".gitignore"), "w",
                  encoding="utf-8") as fh:
            fh.write("%s\n%s\n" % (self.MEMBERS_BEGIN, self.MEMBERS_END))
        r = self.cli("workspace-init", target, "--git")
        self.assertEqual(r.returncode, 0, r.stderr)
        # Already inside a work tree — no nested repository is created.
        self.assertFalse(os.path.isdir(os.path.join(target, ".git")))
        with open(os.path.join(target, ".gitignore"), encoding="utf-8") as fh:
            body = fh.read()
        self.assertEqual(body.count(self.MEMBERS_BEGIN), 1)
        self.assertEqual(body.count(self.MEMBERS_END), 1)

    def test_without_git_flag_no_repo_or_ignore(self):
        target = os.path.join(self.root, "ws")
        os.makedirs(target)
        r = self.cli("workspace-init", target)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.isdir(os.path.join(target, ".git")))
        self.assertFalse(os.path.exists(os.path.join(target, ".gitignore")))

    # -- nested option -------------------------------------------------------

    def test_nested_flag_creates_under_an_enclosing_workspace(self):
        # A workspace declared at self.root is discoverable from the target.
        self.declare_workspace()
        target = os.path.join(self.root, "nested")
        os.makedirs(target)
        r = self.cli("workspace-init", target, "--nested")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(target, r.stdout)
        self.assertIn(self.root, r.stdout)
        marker = self.marker_path(target)
        self.assertTrue(os.path.isfile(marker))
        with open(marker, encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(data["workspace"], {})

    def test_bare_verb_still_refuses_under_an_enclosing_workspace(self):
        self.declare_workspace()
        target = os.path.join(self.root, "nested")
        os.makedirs(target)
        r = self.cli("workspace-init", target)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(self.root, r.stderr)
        self.assertFalse(os.path.exists(self.marker_path(target)))

    # -- mandated workspaces root ------------------------------------------

    def declare_workspaces_root(self, value):
        """Declare ``workspaces_root`` in the isolated home layer — the natural
        home of the key — so the CLI subprocess resolves it from any target."""
        with open(os.path.join(self._base_home, ".shipd-config.json"), "w",
                  encoding="utf-8") as fh:
            json.dump({"workspaces_root": value}, fh)

    def cli_in(self, cwd, *args):
        """Drive the CLI from an explicit working directory, so a bare-name
        target resolves against a controlled directory rather than the
        checkout the suite runs from."""
        return subprocess.run(
            ["python3", SCRIPT, "--root", self.root, *args],
            cwd=cwd, capture_output=True, text=True)

    def test_bare_name_resolves_into_the_declared_root(self):
        ws_root = os.path.join(os.path.realpath(self.root), "workflows")
        os.makedirs(ws_root)
        self.declare_workspaces_root(ws_root)
        r = self.cli_in(self.root, "workspace-init", "acme-job")
        self.assertEqual(r.returncode, 0, r.stderr)
        printed = r.stdout.strip()
        expected = os.path.join(ws_root, "acme-job")
        self.assertEqual(
            os.path.realpath(printed), os.path.realpath(expected))
        with open(self.marker_path(expected), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["workspace"], {})

    def test_target_outside_the_declared_root_exits_non_zero(self):
        ws_root = os.path.join(os.path.realpath(self.root), "workflows")
        os.makedirs(ws_root)
        self.declare_workspaces_root(ws_root)
        outside = os.path.join(os.path.realpath(self.root), "elsewhere")
        os.makedirs(outside)
        r = self.cli_in(self.root, "workspace-init", outside)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(outside, r.stderr)
        self.assertIn(ws_root, r.stderr)
        self.assertIn("workspaces_root", r.stderr)
        self.assertFalse(os.path.exists(self.marker_path(outside)))


class ConfigShowTest(SpecStatusTestBase):
    """`config-show` prints the resolved layered configuration: per-key
    provenance, the content directory, and the workspace root or a none-note
    (spec-status config-show-verb). ``$HOME`` is isolated so the real home
    config never leaks in."""

    def setUp(self):
        super().setUp()
        self.home = tempfile.mkdtemp(prefix="spec-status-home-")

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)
        super().tearDown()

    def cli(self, *args):
        env = dict(os.environ)
        env["HOME"] = self.home
        return subprocess.run(
            ["python3", SCRIPT, "--root", self.root, *args],
            capture_output=True, text=True, env=env)

    def _write_config(self, d, payload):
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, ".shipd-config.json"), "w",
                  encoding="utf-8") as fh:
            json.dump(payload, fh)

    def test_defaults_only_succeeds(self):
        r = self.cli("config-show")
        self.assertEqual(r.returncode, 0)
        # Content directory prints as the default `.shipd`; keys show `default`.
        self.assertIn(".shipd", r.stdout)
        self.assertIn("default", r.stdout)

    def test_store_lines_show_the_environment_override(self):
        self._write_config(self.root, {"store_sync": True})
        env = {k: v for k, v in os.environ.items()
               if k not in ("SHIPD_STORE_AUTOCOMMIT", "SHIPD_STORE_SYNC")}
        env["HOME"] = self.home

        def run(**extra):
            return subprocess.run(
                ["python3", SCRIPT, "--root", self.root, "config-show"],
                capture_output=True, text=True, env=dict(env, **extra))
        plain = run().stdout.splitlines()
        self.assertIn("store-sync: true", plain)
        self.assertIn("store-autocommit: true", plain)
        forced = run(SHIPD_STORE_SYNC="off").stdout.splitlines()
        self.assertIn("store-sync: false (environment SHIPD_STORE_SYNC)",
                      forced)
        self.assertIn("store-autocommit: true", forced)

    def test_completed_retention_key_shown_with_default_provenance(self):
        # The built-in retention default is seeded into resolution, so an
        # undeclared key still reports with `default` provenance (shipd-config
        # completed-retention-key).
        r = self.cli("config-show")
        self.assertEqual(r.returncode, 0)
        line = [ln for ln in r.stdout.splitlines()
                if "completed_retention_days = 30" in ln]
        self.assertTrue(line, r.stdout)
        self.assertIn("default", line[0])

    def test_per_key_provenance_printed(self):
        self._write_config(self.root, {"valid_themes": ["reliability"]})
        r = self.cli("config-show")
        self.assertEqual(r.returncode, 0)
        self.assertIn("valid_themes", r.stdout)
        # The path of the layer that supplied the key is shown.
        self.assertIn(
            os.path.join(self.root, ".shipd-config.json"), r.stdout)

    def test_content_dir_and_workspace_reported(self):
        self._write_config(self.root, {"workspace": {}, "dir": "specs"})
        r = self.cli("config-show")
        self.assertEqual(r.returncode, 0)
        self.assertIn("specs", r.stdout)   # resolved content dir
        self.assertIn(self.root, r.stdout)  # workspace root reported

    def test_no_workspace_notes_none(self):
        self._write_config(self.root, {"valid_themes": ["x"]})
        r = self.cli("config-show")
        self.assertEqual(r.returncode, 0)
        self.assertIn("none", r.stdout.lower())

    # -- nested chain --------------------------------------------------------

    def cli_at(self, cwd, *args):
        env = dict(os.environ)
        env["HOME"] = self.home
        return subprocess.run(
            ["python3", SCRIPT, "--root", cwd, *args],
            capture_output=True, text=True, env=env)

    def test_nested_chain_reports_nearest_root_and_chain_line(self):
        self._write_config(self.root, {"workspace": {}})
        inner = os.path.join(self.root, "nested")
        self._write_config(inner, {"workspace": {}})
        repo = os.path.join(inner, "repo")
        os.makedirs(repo, exist_ok=True)
        r = self.cli_at(repo, "config-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertIn("workspace: %s" % inner, lines)
        self.assertIn("chain: %s, %s" % (inner, self.root), lines)

    def test_single_member_chain_prints_no_chain_line(self):
        self._write_config(self.root, {"workspace": {}})
        r = self.cli("config-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("chain:", r.stdout)

    # -- external store (shipd-config store-root-key) ------------------------

    def test_store_root_prints_resolved_external_content_dir(self):
        # A mis-declared store must be inspectable at a glance, so the resolved
        # absolute external content directory is printed.
        store = tempfile.mkdtemp(prefix="spec-status-store-")
        self.addCleanup(shutil.rmtree, store, True)
        self._write_config(self.root, {"store_root": store})
        r = self.cli("config-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        expected = os.path.join(store, os.path.basename(self.root))
        self.assertIn("store: %s" % expected, r.stdout.splitlines())

    def test_no_store_root_prints_no_store_line(self):
        self._write_config(self.root, {"dir": "specs"})
        r = self.cli("config-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("store:", r.stdout)

    # -- wiki: line (shipd-wiki wiki-store-layout) ---------------------------

    def test_wiki_line_names_the_workspace_store(self):
        self._write_config(self.root, {"workspace": {}})
        r = self.cli("config-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(
            "wiki: %s" % os.path.join(self.root, ".shipd", "wiki"),
            r.stdout.splitlines())

    def test_wiki_line_marks_the_repo_local_fallback(self):
        os.makedirs(os.path.join(self.root, ".shipd"), exist_ok=True)
        r = self.cli("config-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(
            "wiki: %s (repo-local fallback)"
            % os.path.join(self.root, ".shipd", "wiki"),
            r.stdout.splitlines())

    def test_wiki_line_reports_none_when_nothing_resolves(self):
        # No workspace ancestor and no content directory on disk.
        r = self.cli("config-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        wiki_lines = [ln for ln in r.stdout.splitlines()
                      if ln.startswith("wiki: ")]
        self.assertEqual(len(wiki_lines), 1, r.stdout)
        self.assertIn("none", wiki_lines[0])
        # Names both missing prerequisites.
        self.assertIn("workspace", wiki_lines[0])
        self.assertIn(os.path.join(self.root, ".shipd"), wiki_lines[0])

    # -- worktree housekeeping keys (worktree-sweep worktree-sweep-keys) -----

    def test_worktree_lines_print_on_a_default_only_resolution(self):
        r = self.cli("config-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertIn("worktree-sweep: true", lines)
        self.assertIn("worktree-idle-minutes: 30", lines)
        self.assertIn("worktree-stale-days: 7", lines)

    def test_worktree_lines_carry_a_declared_value(self):
        self._write_config(
            self.root,
            {"worktree_sweep": False, "worktree_stale_days": 14})
        r = self.cli("config-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertIn("worktree-sweep: false", lines)
        self.assertIn("worktree-stale-days: 14", lines)


class ConfigWriteVerbsTest(SpecStatusTestBase):
    """`config-set`, `config-unset`, and `config-check` (spec-status
    config-write-verbs, config-check-verb). A temp git repo and a temp
    ``$HOME`` keep every layer under the test's control."""

    def setUp(self):
        super().setUp()
        self.root = os.path.realpath(self.root)
        subprocess.run(["git", "init", "-q", self.root], check=True)
        self.home = os.path.realpath(
            tempfile.mkdtemp(prefix="spec-status-cfghome-"))
        self.repo_cfg = os.path.join(self.root, ".shipd-config.json")
        self.user_cfg = os.path.join(self.home, ".shipd-config.json")

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)
        super().tearDown()

    def cli(self, *args):
        env = dict(os.environ)
        env["HOME"] = self.home
        return subprocess.run(
            ["python3", SCRIPT, "--root", self.root, *args],
            capture_output=True, text=True, env=env)

    def put(self, path, data):
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)

    def load(self, path):
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)

    def test_bogus_pr_mode_is_rejected(self):
        r = self.cli("config-set", "pr-mode", "bogus")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertFalse(os.path.exists(self.repo_cfg))
        self.assertIn("error: ", r.stderr)
        self.assertIn("pr-mode", r.stderr)
        self.assertIn("hint: accepted values: auto, draft", r.stderr)

    def test_unknown_key_gets_a_did_you_mean(self):
        r = self.cli("config-set", "pr_mode", "draft")
        self.assertEqual(r.returncode, 1)
        self.assertRegex(r.stderr, r"error: .*pr_mode")
        self.assertRegex(r.stderr, r"hint: .*pr-mode")

    def test_default_layer_applies_when_undeclared(self):
        r = self.cli("config-set", "voice", "false")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            r.stdout, "set voice = false in %s\n" % self.user_cfg)
        self.assertEqual(self.load(self.user_cfg), {"voice": False})
        self.assertFalse(os.path.exists(self.repo_cfg))

    def test_plain_string_value_and_repo_default(self):
        r = self.cli("config-set", "pr-mode", "draft")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            r.stdout, 'set pr-mode = "draft" in %s\n' % self.repo_cfg)
        self.assertEqual(self.load(self.repo_cfg), {"pr-mode": "draft"})

    def test_winning_layer_receives_the_write(self):
        self.put(self.user_cfg, {"pr-mode": "auto"})
        r = self.cli("config-set", "pr-mode", "draft")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.load(self.user_cfg), {"pr-mode": "draft"})
        self.assertFalse(os.path.exists(self.repo_cfg))

    def test_layer_flag_overrides(self):
        r = self.cli("config-set", "voice", "true", "--layer", "repo")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.load(self.repo_cfg), {"voice": True})

    def test_workspace_layer_without_a_workspace(self):
        r = self.cli("config-set", "clone_sources", "[]", "--layer",
                     "workspace")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1)
        self.assertTrue(r.stderr.startswith("Error:"))
        self.assertIn("--root", r.stderr)

    def test_owned_key_points_at_its_verb(self):
        r = self.cli("config-set", "post-worktree-scripts", '["make"]')
        self.assertEqual(r.returncode, 1)
        self.assertIn("hint: use shipd worktree hooks add", r.stderr)
        self.assertFalse(os.path.exists(self.repo_cfg))

    def test_statusline_points_at_its_verb(self):
        r = self.cli("config-set", "statusline", '{"lines": [["spec"]]}')
        self.assertEqual(r.returncode, 1)
        self.assertIn("hint: use shipd statusline layout", r.stderr)
        self.assertFalse(os.path.exists(self.user_cfg))

    def test_another_invalid_key_blocks_a_set(self):
        self.put(self.user_cfg, {"pr-mode": "bogus"})
        with open(self.user_cfg, encoding="utf-8") as fh:
            before = fh.read()
        r = self.cli("config-set", "voice", "false")
        self.assertEqual(r.returncode, 1)
        self.assertRegex(r.stderr, r"error: .*pr-mode")
        self.assertIn("hint: fix it with shipd config set pr-mode <value> "
                      "or shipd config unset pr-mode", r.stderr)
        with open(self.user_cfg, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), before)
        self.assertFalse(os.path.exists(self.repo_cfg))

    def test_set_warns_about_an_unrelated_unknown_key(self):
        self.put(self.repo_cfg, {"vioce": False})
        r = self.cli("config-set", "voice", "true", "--layer", "repo")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("warning: ", r.stderr)
        self.assertIn("vioce", r.stderr)

    def test_unset_removes_the_declaring_layers_key(self):
        self.put(self.repo_cfg, {"pr-mode": "draft", "voice": True})
        r = self.cli("config-unset", "pr-mode")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "unset pr-mode in %s\n" % self.repo_cfg)
        self.assertEqual(self.load(self.repo_cfg), {"voice": True})

    def test_unset_of_an_undeclared_key(self):
        r = self.cli("config-unset", "pr-mode")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            r.stdout, "pr-mode is not set in %s\n" % self.repo_cfg)
        self.assertFalse(os.path.exists(self.repo_cfg))

    def test_unset_fixes_an_invalid_key(self):
        self.put(self.user_cfg, {"pr-mode": "bogus"})
        r = self.cli("config-unset", "pr-mode")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.load(self.user_cfg), {})

    def test_unset_of_an_owned_key_is_refused(self):
        r = self.cli("config-unset", "statusline")
        self.assertEqual(r.returncode, 1)
        self.assertIn("hint: use shipd statusline layout", r.stderr)

    def _assert_refused(self, r, target_cfg):
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertRegex(r.stderr, r"error: .*pr-mode")
        self.assertIn("hint: fix it with shipd config set pr-mode <value> "
                      "or shipd config unset pr-mode", r.stderr)
        self.assertFalse(os.path.exists(target_cfg))

    def test_workspace_init_refuses_while_another_key_is_invalid(self):
        self.put(self.user_cfg, {"pr-mode": "bogus"})
        target = os.path.join(self.root, "ws")
        os.makedirs(target)
        r = self.cli("workspace-init", target)
        self._assert_refused(r, os.path.join(target, ".shipd-config.json"))

    def test_workspace_project_refuses_while_another_key_is_invalid(self):
        ws = os.path.join(self.root, "ws")
        os.makedirs(ws)
        cfg = os.path.join(ws, ".shipd-config.json")
        self.put(cfg, {"workspace": {}})
        self.put(self.user_cfg, {"pr-mode": "bogus"})
        with open(cfg, encoding="utf-8") as fh:
            before = fh.read()
        r = subprocess.run(
            ["python3", SCRIPT, "--root", ws, "workspace-project", "add",
             "demo", "demo/repo"],
            capture_output=True, text=True,
            env=dict(os.environ, HOME=self.home))
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertRegex(r.stderr, r"error: .*pr-mode")
        self.assertIn("hint: fix it with shipd config set pr-mode",
                      r.stderr)
        with open(cfg, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), before)

    def test_set_and_unset_repair_an_invalid_dir(self):
        # The schema-compat gate resolves `dir`, so it must not stand between
        # the writer's `fix it with shipd config ...` hint and the fix.
        self.put(self.repo_cfg, {"dir": "/abs", "voice": True})
        r = self.cli("config-set", "dir", ".shipd")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.load(self.repo_cfg),
                         {"dir": ".shipd", "voice": True})
        self.put(self.repo_cfg, {"dir": "/abs", "voice": True})
        r = self.cli("config-unset", "dir")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "unset dir in %s\n" % self.repo_cfg)
        self.assertEqual(self.load(self.repo_cfg), {"voice": True})

    def test_check_passes_a_clean_config(self):
        r = self.cli("config-check")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "config check: 0 error(s), 0 warning(s)\n")

    def test_check_warns_on_an_unknown_key_without_failing(self):
        self.put(self.repo_cfg, {"vioce": False, "// note": 1})
        r = self.cli("config-check")
        self.assertEqual(r.returncode, 0)
        self.assertIn("warning: %s: unknown key vioce" % self.repo_cfg,
                      r.stdout)
        self.assertIn("hint: did you mean voice?", r.stdout)
        self.assertIn("config check: 0 error(s), 1 warning(s)", r.stdout)

    def test_check_fails_on_a_bad_value_in_any_layer(self):
        self.put(self.user_cfg, {"pr-mode": "bogus"})
        r = self.cli("config-check")
        self.assertEqual(r.returncode, 1)
        self.assertIn("error: %s: " % self.user_cfg, r.stdout)
        self.assertIn("hint: accepted values: auto, draft", r.stdout)
        self.assertIn("config check: 1 error(s), 0 warning(s)", r.stdout)

    def test_check_reports_a_malformed_file(self):
        with open(self.repo_cfg, "w", encoding="utf-8") as fh:
            fh.write("{nope")
        r = self.cli("config-check")
        self.assertEqual(r.returncode, 1)
        self.assertIn("error: ", r.stdout)
        self.assertIn(self.repo_cfg, r.stdout)


class PipelineShowTest(SpecStatusTestBase):
    """`pipeline-show` prints the effective autonomous pipeline: one line per
    resolved entry plus the provenance of the key, `[default]` when no layer
    declares it (spec-status pipeline-show-verb). The verb requires neither a
    workspace nor a selected change. Rendering a *declared* pipeline resolves
    it through the stdlib-only schema module, so those cases live in
    ``tests/test_pipeline_show.py``. ``$HOME`` is isolated so the real home
    config never leaks in."""

    def setUp(self):
        super().setUp()
        self.home = tempfile.mkdtemp(prefix="spec-status-home-")

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)
        super().tearDown()

    def cli(self, *args):
        env = dict(os.environ)
        env["HOME"] = self.home
        return subprocess.run(
            ["python3", SCRIPT, "--root", self.root, *args],
            capture_output=True, text=True, env=env)

    def test_defaults_only_prints_six_stages_and_default(self):
        # No layer declares the key, no workspace, no selected change.
        r = self.cli("pipeline-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        for stage in ("research", "epic", "plan", "gate", "build", "review"):
            self.assertIn(stage, r.stdout)
        self.assertIn("[default]", r.stdout)

    def test_expand_default_prints_bare_stage_json_needing_no_package(self):
        # `--expand default` resolves no config and needs no third-party
        # package: the JSON is the exact value a config may declare as a list.
        r = self.cli("pipeline-show", "--expand", "default")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            json.loads(r.stdout),
            [{"stage": name} for name in sc.PIPELINE_STAGES])
        self.assertIn("\n  ", r.stdout)   # indented, not one compact line

    def test_expand_unknown_preset_lists_known_names(self):
        r = self.cli("pipeline-show", "--expand", "turbo")
        self.assertNotEqual(r.returncode, 0)
        combined = r.stdout + r.stderr
        self.assertIn("turbo", combined)
        for name in ("basic", "default", "eco"):
            self.assertIn(name, combined)

    def test_json_defaults_only_emits_source_and_entries(self):
        # The machine contract: exactly one JSON object, `source` the raw
        # provenance value (`default`, undecorated) and `entries` the resolved
        # entries as dicts carrying exactly the keys each entry declared.
        r = self.cli("pipeline-show", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        payload = json.loads(r.stdout)
        self.assertEqual(payload["source"], "default")
        self.assertEqual(
            payload["entries"], [{"stage": name} for name in sc.PIPELINE_STAGES])

    def test_json_expand_matches_flagless_expand(self):
        # `--expand <preset> --json` keeps the entry-list array contract: the
        # flag is accepted so a machine consumer can uniformly pass it.
        flagless = self.cli("pipeline-show", "--expand", "default")
        flagged = self.cli("pipeline-show", "--expand", "default", "--json")
        self.assertEqual(flagged.returncode, 0, flagged.stderr)
        self.assertEqual(flagged.stdout, flagless.stdout)
        self.assertEqual(
            json.loads(flagged.stdout),
            [{"stage": name} for name in sc.PIPELINE_STAGES])

    def test_text_mode_unchanged_without_the_flag(self):
        # Adding the flag must not disturb the human rendering.
        r = self.cli("pipeline-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(lines[0], "pipeline (source: [default]):")
        self.assertEqual(
            lines[1:],
            ["  %d. %s" % (i, name)
             for i, name in enumerate(sc.PIPELINE_STAGES, 1)])


class EpicSetInitiativeTest(SpecStatusTestBase):
    """`epic-set-initiative <epic> <initiative>` writes/replaces exactly one
    `Initiative:` header line, preserving other header metadata and body
    (spec-status epic-set-initiative-verb). ``$HOME`` isolated so config
    resolution never reads the real home."""

    def setUp(self):
        super().setUp()
        self.home = tempfile.mkdtemp(prefix="spec-status-home-")

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)
        super().tearDown()

    def cli(self, *args):
        env = dict(os.environ)
        env["HOME"] = self.home
        return subprocess.run(
            ["python3", SCRIPT, "--root", self.root, *args],
            capture_output=True, text=True, env=env)

    def make_epic(self, slug, metadata=None):
        edir = os.path.join(self.root, ".shipd", "epics", slug)
        os.makedirs(edir, exist_ok=True)
        header = ["# %s" % slug, "Status: draft"]
        if metadata:
            header.extend(metadata)
        text = ("\n".join(header) + "\n\n"
                "## Introduction\n\nWhy it matters.\n\n"
                "### Non-goals\n\n- Not that.\n\n"
                "## Decisions\n\nWhy.\n\n"
                "## Design\n\nHow.\n\n"
                "## Changes\n\n"
                "| Change | Description | Code | Integration | Unknowns | Risk |\n"
                "| --- | --- | --- | --- | --- | --- |\n"
                "| csv-export | Export as CSV | low | medium | low | low |\n")
        with open(os.path.join(edir, "epic.md"), "w", encoding="utf-8") as fh:
            fh.write(text)
        return edir

    def read_epic(self, slug):
        with open(os.path.join(self.root, ".shipd", "epics", slug, "epic.md"),
                  encoding="utf-8") as fh:
            return fh.read()

    def _initiative_lines(self, text):
        return [ln for ln in text.splitlines()
                if ln.startswith("Initiative:")]

    def test_writes_initiative_preserving_metadata_and_body(self):
        self.make_epic("reporting-overhaul", metadata=["Theme: reliability"])
        r = self.cli("epic-set-initiative", "reporting-overhaul",
                     "mvp-readiness")
        self.assertEqual(r.returncode, 0)
        text = self.read_epic("reporting-overhaul")
        self.assertIn("Theme: reliability", text)
        self.assertEqual(self._initiative_lines(text),
                         ["Initiative: mvp-readiness"])
        self.assertIn("## Introduction", text)   # body preserved

    def test_replaces_existing_initiative_single_line(self):
        self.make_epic("reporting-overhaul",
                       metadata=["Initiative: old-goal"])
        r = self.cli("epic-set-initiative", "reporting-overhaul",
                     "new-goal")
        self.assertEqual(r.returncode, 0)
        text = self.read_epic("reporting-overhaul")
        self.assertEqual(self._initiative_lines(text),
                         ["Initiative: new-goal"])

    def test_unknown_epic_errors(self):
        r = self.cli("epic-set-initiative", "no-such-epic", "mvp-readiness")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no-such-epic", r.stderr)

    def test_non_kebab_value_errors(self):
        self.make_epic("reporting-overhaul")
        r = self.cli("epic-set-initiative", "reporting-overhaul", "Not_Kebab")
        self.assertNotEqual(r.returncode, 0)
        # The epic file is left untouched.
        self.assertEqual(
            self._initiative_lines(self.read_epic("reporting-overhaul")), [])


class CatTest(SpecStatusTestBase):
    """`cat change|verified|epic|initiative <slug>` prints the named artifact's
    content, each file preceded by a `--- <relpath>` separator (spec-io
    mediated-read-verb). ``$HOME`` isolated so config resolution never reads the
    real home."""

    def setUp(self):
        super().setUp()
        self.home = tempfile.mkdtemp(prefix="spec-status-home-")

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)
        super().tearDown()

    def cli(self, *args):
        env = dict(os.environ)
        env["HOME"] = self.home
        return subprocess.run(
            ["python3", SCRIPT, "--root", self.root, *args],
            capture_output=True, text=True, env=env)

    def declare_workspace(self):
        with open(os.path.join(self.root, ".shipd-config.json"), "w",
                  encoding="utf-8") as fh:
            json.dump({"workspace": {}}, fh)

    def test_cat_change_prints_plan_deltas_tasks(self):
        self.make_change(
            "my-change", status="draft",
            tasks="# Tasks\n\n- [ ] 1.1 [req: *] Do the thing.\n")
        self.make_valid_delta("my-change")
        r = self.cli("cat", "change", "my-change")
        self.assertEqual(r.returncode, 0, r.stderr)
        sep_plan = "--- " + os.path.join(
            ".shipd", "planned", "my-change", "plan.md")
        sep_delta = "--- " + os.path.join(
            ".shipd", "planned", "my-change", "specs", "example", "spec.md")
        sep_tasks = "--- " + os.path.join(
            ".shipd", "planned", "my-change", "tasks.md")
        for sep in (sep_plan, sep_delta, sep_tasks):
            self.assertIn(sep, r.stdout)
        self.assertIn("## Idea", r.stdout)                 # plan content
        self.assertIn("Requirement: Example", r.stdout)    # delta content
        self.assertIn("Do the thing", r.stdout)            # tasks content

    def make_archived_change(self, change, date, body="Archived idea.\n"):
        """Create `.shipd/completed/<date>-<change>/` with a plan, one delta
        spec, and tasks — the shape `spec_merge.py` leaves behind."""
        cdir = os.path.join(
            self.root, ".shipd", "completed", "%s-%s" % (date, change))
        specs = os.path.join(cdir, "specs", "example")
        os.makedirs(specs)
        with open(os.path.join(cdir, "plan.md"), "w", encoding="utf-8") as fh:
            fh.write("# %s\nStatus: verified\n\n## Idea\n%s" % (change, body))
        with open(os.path.join(specs, "spec.md"), "w",
                  encoding="utf-8") as fh:
            fh.write("## ADDED Requirements\n\n"
                     "### Requirement: Example\nid: example\n\n"
                     "The system SHALL do a thing.\n")
        with open(os.path.join(cdir, "tasks.md"), "w",
                  encoding="utf-8") as fh:
            fh.write("# Tasks\n\n- [x] 1.1 [req: *] Did the thing.\n")
        return cdir

    def test_cat_change_falls_back_to_completed_archive(self):
        """A change present only under `completed/<date>-<slug>/` still prints
        (spec-io mediated-read-verb)."""
        self.make_archived_change("my-change", "2026-08-14")
        r = self.cli("cat", "change", "my-change")
        self.assertEqual(r.returncode, 0, r.stderr)
        adir = os.path.join(".shipd", "completed", "2026-08-14-my-change")
        for sep in ("--- " + os.path.join(adir, "plan.md"),
                    "--- " + os.path.join(adir, "specs", "example", "spec.md"),
                    "--- " + os.path.join(adir, "tasks.md")):
            self.assertIn(sep, r.stdout)
        self.assertIn("Archived idea", r.stdout)
        self.assertIn("Requirement: Example", r.stdout)
        self.assertIn("Did the thing", r.stdout)

    def test_cat_change_prefers_the_newest_archive(self):
        """With several archives of one slug the lexicographically last (newest
        date prefix) wins."""
        self.make_archived_change("my-change", "2026-01-01", "Older idea.\n")
        self.make_archived_change("my-change", "2026-02-02", "Newer idea.\n")
        r = self.cli("cat", "change", "my-change")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("2026-02-02-my-change", r.stdout)
        self.assertNotIn("2026-01-01-my-change", r.stdout)
        self.assertIn("Newer idea", r.stdout)
        self.assertNotIn("Older idea", r.stdout)

    def test_cat_change_prefers_planned_over_the_archive(self):
        """`planned/<slug>/` resolves first; the archive is only a fallback."""
        self.make_change("my-change", status="active")
        self.make_archived_change("my-change", "2026-08-14")
        r = self.cli("cat", "change", "my-change")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(
            "--- " + os.path.join(".shipd", "planned", "my-change", "plan.md"),
            r.stdout)
        self.assertNotIn("2026-08-14-my-change", r.stdout)

    def test_cat_change_lists_one_artefact(self):
        """`cat change` lists a single artefact's path and size after the
        artifact content, printing no content of its own (spec-io
        mediated-read-verb)."""
        cdir = self.make_change(
            "my-change", status="draft",
            tasks="# Tasks\n\n- [ ] 1.1 [req: *] Do the thing.\n")
        self.make_valid_delta("my-change")
        adir = os.path.join(cdir, "artefacts")
        os.makedirs(adir)
        apath = os.path.join(adir, "policy.md")
        with open(apath, "w", encoding="utf-8") as fh:
            fh.write("Policy text.\n")
        size = os.path.getsize(apath)
        r = self.cli("cat", "change", "my-change")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("--- artefacts", r.stdout)
        rel = os.path.join(
            ".shipd", "planned", "my-change", "artefacts", "policy.md")
        self.assertIn("%s (%d bytes)" % (rel, size), r.stdout)
        self.assertNotIn("Policy text.", r.stdout)
        # The artefacts listing comes after the existing artifact output.
        self.assertLess(
            r.stdout.index("Do the thing"), r.stdout.index("--- artefacts"))

    def test_cat_change_lists_artefacts_sorted(self):
        """Two artefacts are listed sorted by path."""
        cdir = self.make_change(
            "my-change", status="draft",
            tasks="# Tasks\n\n- [ ] 1.1 [req: *] Do the thing.\n")
        self.make_valid_delta("my-change")
        adir = os.path.join(cdir, "artefacts")
        os.makedirs(adir)
        with open(os.path.join(adir, "zeta.md"), "w",
                  encoding="utf-8") as fh:
            fh.write("Z.\n")
        with open(os.path.join(adir, "alpha.md"), "w",
                  encoding="utf-8") as fh:
            fh.write("A.\n")
        r = self.cli("cat", "change", "my-change")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertLess(
            r.stdout.index("alpha.md"), r.stdout.index("zeta.md"))

    def test_cat_change_nested_artefact_uses_full_path(self):
        """A nested artefact's listed path includes its subdirectory."""
        cdir = self.make_change(
            "my-change", status="draft",
            tasks="# Tasks\n\n- [ ] 1.1 [req: *] Do the thing.\n")
        self.make_valid_delta("my-change")
        adir = os.path.join(cdir, "artefacts", "sub")
        os.makedirs(adir)
        apath = os.path.join(adir, "notes.md")
        with open(apath, "w", encoding="utf-8") as fh:
            fh.write("Notes.\n")
        size = os.path.getsize(apath)
        r = self.cli("cat", "change", "my-change")
        self.assertEqual(r.returncode, 0, r.stderr)
        rel = os.path.join(
            ".shipd", "planned", "my-change", "artefacts", "sub", "notes.md")
        self.assertIn("%s (%d bytes)" % (rel, size), r.stdout)

    def test_cat_change_artefacts_skips_unreadable_entry(self):
        """A dangling symlink under artefacts/ is skipped, not raised: the
        mediated read is a listing aid and must never fail on a change that
        lints clean (spec-io mediated-read-verb)."""
        cdir = self.make_change(
            "my-change", status="draft",
            tasks="# Tasks\n\n- [ ] 1.1 [req: *] Do the thing.\n")
        self.make_valid_delta("my-change")
        adir = os.path.join(cdir, "artefacts")
        os.makedirs(adir)
        with open(os.path.join(adir, "policy.md"), "w",
                  encoding="utf-8") as fh:
            fh.write("Policy text.\n")
        os.symlink("/nonexistent/target", os.path.join(adir, "dangling.md"))
        r = self.cli("cat", "change", "my-change")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("--- artefacts", r.stdout)
        self.assertIn("policy.md (", r.stdout)
        self.assertNotIn("dangling.md", r.stdout)

    def test_cat_change_without_artefacts_has_no_header(self):
        """A change with no `artefacts/` directory prints no such header."""
        self.make_change(
            "my-change", status="draft",
            tasks="# Tasks\n\n- [ ] 1.1 [req: *] Do the thing.\n")
        self.make_valid_delta("my-change")
        r = self.cli("cat", "change", "my-change")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("--- artefacts", r.stdout)

    def test_cat_verified(self):
        vdir = os.path.join(self.root, ".shipd", "verified", "auth")
        os.makedirs(vdir)
        with open(os.path.join(vdir, "spec.md"), "w", encoding="utf-8") as fh:
            fh.write("# auth\n\n### Requirement: Login\nid: login\n\n"
                     "The system SHALL log in.\n")
        r = self.cli("cat", "verified", "auth")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(
            "--- " + os.path.join(".shipd", "verified", "auth", "spec.md"),
            r.stdout)
        self.assertIn("Requirement: Login", r.stdout)

    def test_cat_epic(self):
        edir = os.path.join(self.root, ".shipd", "epics", "reporting-overhaul")
        os.makedirs(edir)
        with open(os.path.join(edir, "epic.md"), "w", encoding="utf-8") as fh:
            fh.write("# reporting-overhaul\nStatus: draft\n\n## Introduction\n")
        r = self.cli("cat", "epic", "reporting-overhaul")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Introduction", r.stdout)

    def test_cat_initiative(self):
        self.declare_workspace()
        bdir = os.path.join(self.root, ".shipd", "initiatives", "my-goal")
        os.makedirs(bdir)
        with open(os.path.join(bdir, "brief.md"), "w", encoding="utf-8") as fh:
            fh.write("# my-goal\nStatus: open\n\n## Requirements\n\n- [ ] Do\n")
        r = self.cli("cat", "initiative", "my-goal")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("## Requirements", r.stdout)

    def make_prd_at(self, root, slug, body):
        """Write `<root>/.shipd/prds/<slug>/prd.md`, creating parents."""
        pdir = os.path.join(root, ".shipd", "prds", slug)
        os.makedirs(pdir, exist_ok=True)
        path = os.path.join(pdir, "prd.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(body)
        return path

    def test_cat_prd(self):
        """A PRD hosted by the nearest workspace-chain member prints with its
        `--- <path>` separator (spec-io mediated-read-verb)."""
        self.declare_workspace()
        self.make_prd_at(
            self.root, "mobile-push",
            "# mobile-push\nStatus: draft\nTemplate: basic\n\n"
            "## Problem\n\nUsers miss updates.\n")
        r = self.cli("cat", "prd", "mobile-push")
        self.assertEqual(r.returncode, 0, r.stderr)
        sep = "--- " + os.path.join(
            ".shipd", "prds", "mobile-push", "prd.md")
        self.assertIn(sep, r.stdout)
        # Exactly one separator line precedes the single PRD file.
        self.assertEqual(
            len([ln for ln in r.stdout.splitlines()
                 if ln.startswith("--- ")]), 1)
        self.assertIn("Users miss updates.", r.stdout)

    def test_cat_prd_reads_the_nearest_chain_member(self):
        """With the same slug in an outer and an inner workspace, the nearest
        chain member wins (shipd-workspace workspace-chain-facilities)."""
        self.declare_workspace()
        self.make_prd_at(self.root, "mobile-push",
                         "# mobile-push\nStatus: draft\n\nOuter copy.\n")
        inner = os.path.join(self.root, "nested")
        os.makedirs(inner, exist_ok=True)
        with open(os.path.join(inner, ".shipd-config.json"), "w",
                  encoding="utf-8") as fh:
            json.dump({"workspace": {}}, fh)
        self.make_prd_at(inner, "mobile-push",
                         "# mobile-push\nStatus: draft\n\nInner copy.\n")
        repo = os.path.join(inner, "repo")
        os.makedirs(repo, exist_ok=True)

        env = dict(os.environ)
        env["HOME"] = self.home
        r = subprocess.run(
            ["python3", SCRIPT, "--root", repo, "cat", "prd", "mobile-push"],
            capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Inner copy.", r.stdout)
        self.assertNotIn("Outer copy.", r.stdout)

    def test_cat_unknown_prd_errors_naming_the_expected_path(self):
        self.declare_workspace()
        r = self.cli("cat", "prd", "no-such-prd")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no-such-prd", r.stderr)
        self.assertIn(
            os.path.join(self.root, ".shipd", "prds", "no-such-prd", "prd.md"),
            r.stderr)

    def test_cat_research(self):
        rdir = os.path.join(self.root, ".shipd", "research", "payment-apis")
        os.makedirs(rdir)
        with open(os.path.join(rdir, "report.md"), "w",
                  encoding="utf-8") as fh:
            fh.write("# Payment API landscape\n\nStripe leads [1].\n\n"
                     "## Sources\n\n1. Stripe — https://stripe.com\n")
        r = self.cli("cat", "research", "payment-apis")
        self.assertEqual(r.returncode, 0, r.stderr)
        sep = "--- " + os.path.join(
            ".shipd", "research", "payment-apis", "report.md")
        self.assertIn(sep, r.stdout)
        # Exactly one separator line precedes the single report file.
        self.assertEqual(
            len([ln for ln in r.stdout.splitlines()
                 if ln.startswith("--- ")]), 1)
        self.assertIn("Payment API landscape", r.stdout)

    def test_cat_unknown_research_errors(self):
        r = self.cli("cat", "research", "no-such-report")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no-such-report", r.stderr)

    def test_cat_video(self):
        vdir = os.path.join(self.root, ".shipd", "video", "board-walkthrough")
        os.makedirs(vdir)
        with open(os.path.join(vdir, "brief.md"), "w",
                  encoding="utf-8") as fh:
            fh.write(
                "# Board walkthrough\nVideo: board-walkthrough.mp4\n\n"
                "## Speakers\n\n- Ada — product lead\n\n"
                "## Intents\n\n### Explain the signal\n\nClear [1].\n\n"
                "## Sources\n\n1. [00:14:22.4] Ada: clear.\n")
        r = self.cli("cat", "video", "board-walkthrough")
        self.assertEqual(r.returncode, 0, r.stderr)
        sep = "--- " + os.path.join(
            ".shipd", "video", "board-walkthrough", "brief.md")
        self.assertIn(sep, r.stdout)
        # Exactly one separator line precedes the single brief file.
        self.assertEqual(
            len([ln for ln in r.stdout.splitlines()
                 if ln.startswith("--- ")]), 1)
        self.assertIn("Board walkthrough", r.stdout)

    def test_cat_unknown_video_errors(self):
        r = self.cli("cat", "video", "no-such-brief")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no-such-brief", r.stderr)

    def test_cat_docs(self):
        ddir = os.path.join(self.root, ".shipd", "docs", "payments-strategy")
        os.makedirs(ddir)
        with open(os.path.join(ddir, "doc.md"), "w", encoding="utf-8") as fh:
            fh.write("# Payments strategy\n\n## Context\n\n"
                     "One processor next quarter.\n")
        r = self.cli("cat", "docs", "payments-strategy")
        self.assertEqual(r.returncode, 0, r.stderr)
        sep = "--- " + os.path.join(
            ".shipd", "docs", "payments-strategy", "doc.md")
        self.assertIn(sep, r.stdout)
        # Exactly one separator line precedes the single document file.
        self.assertEqual(
            len([ln for ln in r.stdout.splitlines()
                 if ln.startswith("--- ")]), 1)
        self.assertIn("Payments strategy", r.stdout)

    def test_cat_unknown_docs_errors_naming_the_probed_roots(self):
        r = self.cli("cat", "docs", "no-such-doc")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no-such-doc", r.stderr)
        self.assertIn(self.root, r.stderr)

    def test_cat_unknown_change_errors(self):
        r = self.cli("cat", "change", "ghost")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("ghost", r.stderr)

    def test_cat_unknown_epic_errors(self):
        r = self.cli("cat", "epic", "no-such-epic")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no-such-epic", r.stderr)


class CatCrossUniverseTest(CatTest):
    """`cat` resolves `change|verified|epic|research|video` across the shared
    universe-discovery seam — the invocation root first, then each
    `.worktrees/<name>` in sorted name order (spec-io mediated-read-verb).

    Written test-first; expected to FAIL until the probe walk lands in
    ``spec_status.py`` (tasks 1.2–1.3)."""

    def worktree(self, name):
        wt = os.path.join(self.root, ".worktrees", name)
        os.makedirs(wt, exist_ok=True)
        return wt

    def write_artifact(self, root, relparts, text):
        path = os.path.join(root, ".shipd", *relparts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def test_cat_epic_reads_a_worktree_hosted_epic(self):
        self.write_artifact(
            self.worktree("epic-wt"), ("epics", "shipd-port", "epic.md"),
            "# shipd-port\nStatus: active\n\n## Introduction\n\nPorting.\n")
        r = self.cli("cat", "epic", "shipd-port")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(
            "--- " + os.path.join(
                ".worktrees", "epic-wt", ".shipd", "epics", "shipd-port",
                "epic.md"),
            r.stdout)
        self.assertIn("Porting.", r.stdout)

    def test_cat_epic_invocation_root_shadows_a_worktree_copy(self):
        self.write_artifact(
            self.root, ("epics", "shipd-port", "epic.md"),
            "# shipd-port\nStatus: active\n\n## Introduction\n\nRoot copy.\n")
        self.write_artifact(
            self.worktree("epic-wt"), ("epics", "shipd-port", "epic.md"),
            "# shipd-port\nStatus: draft\n\n## Introduction\n\nWorktree copy.\n")
        r = self.cli("cat", "epic", "shipd-port")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Root copy.", r.stdout)
        self.assertNotIn("Worktree copy.", r.stdout)
        self.assertEqual(
            len([ln for ln in r.stdout.splitlines()
                 if ln.startswith("--- ")]), 1)

    def test_cat_change_reads_a_worktree_hosted_change(self):
        wt = self.worktree("my-change")
        self.write_artifact(
            wt, ("planned", "my-change", "plan.md"),
            "# my-change\nStatus: active\n\n## Idea\n\nWorktree idea.\n")
        self.write_artifact(
            wt, ("planned", "my-change", "tasks.md"),
            "# Tasks\n\n- [ ] 1.1 [req: *] Do the worktree thing.\n")
        r = self.cli("cat", "change", "my-change")
        self.assertEqual(r.returncode, 0, r.stderr)
        base = os.path.join(
            ".worktrees", "my-change", ".shipd", "planned", "my-change")
        self.assertIn("--- " + os.path.join(base, "plan.md"), r.stdout)
        self.assertIn("--- " + os.path.join(base, "tasks.md"), r.stdout)
        self.assertIn("Worktree idea.", r.stdout)
        self.assertIn("Do the worktree thing.", r.stdout)

    def test_cat_research_reads_a_worktree_hosted_report(self):
        self.write_artifact(
            self.worktree("research-wt"),
            ("research", "payment-apis", "report.md"),
            "# Payment API landscape\n\nStripe leads [1].\n")
        r = self.cli("cat", "research", "payment-apis")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(
            "--- " + os.path.join(
                ".worktrees", "research-wt", ".shipd", "research",
                "payment-apis", "report.md"),
            r.stdout)
        self.assertIn("Payment API landscape", r.stdout)

    def test_cat_docs_reads_a_worktree_hosted_document(self):
        self.write_artifact(
            self.worktree("docs-wt"),
            ("docs", "payments-strategy", "doc.md"),
            "# Payments strategy\n\nOne processor next quarter.\n")
        r = self.cli("cat", "docs", "payments-strategy")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(
            "--- " + os.path.join(
                ".worktrees", "docs-wt", ".shipd", "docs",
                "payments-strategy", "doc.md"),
            r.stdout)
        self.assertIn("Payments strategy", r.stdout)

    def test_cat_unknown_epic_names_the_probed_roots(self):
        wt = self.worktree("epic-wt")
        r = self.cli("cat", "epic", "no-such")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no-such", r.stderr)
        self.assertIn(self.root, r.stderr)
        self.assertIn(wt, r.stderr)


class WikiVerbTest(SpecStatusTestBase):
    """The wiki status verbs (spec-status wiki-status-verbs): ``wiki-init``,
    ``wiki-show``, and ``cat wiki``.

    ``self.root`` doubles as the workspace root (its ``.shipd-config.json``
    declares ``workspace`` so ``find_workspace_root`` resolves there); the store
    lives at ``<root>/.shipd/wiki/``. The no-workspace case omits the
    declaration."""

    def wiki(self):
        return os.path.join(self.root, ".shipd", "wiki")

    def write_page(self, slug, text):
        pages = os.path.join(self.wiki(), "wiki")
        os.makedirs(pages, exist_ok=True)
        with open(os.path.join(pages, slug + ".md"), "w",
                  encoding="utf-8") as fh:
            fh.write(text)

    def write_wiki_file(self, name, text):
        with open(os.path.join(self.wiki(), name), "w",
                  encoding="utf-8") as fh:
            fh.write(text)

    # -- wiki-init ---------------------------------------------------------

    def test_wiki_init_scaffolds_the_layout(self):
        self.declare_workspace()
        r = self.cli("wiki-init")
        self.assertEqual(r.returncode, 0, r.stderr)
        w = self.wiki()
        for name in ("schema.md", "index.md", "log.md", "queue.md"):
            self.assertTrue(os.path.isfile(os.path.join(w, name)), name)
        self.assertTrue(os.path.isdir(os.path.join(w, "sources")))
        self.assertTrue(os.path.isdir(os.path.join(w, "wiki")))
        with open(os.path.join(w, "log.md"), encoding="utf-8") as fh:
            log = fh.read()
        self.assertRegex(log, r"##\s+\[\d{4}-\d{2}-\d{2}\]\s+.+\|")

    def test_wiki_init_seeds_a_lint_clean_store(self):
        # The freshly seeded store passes `--wiki` lint (empty catalog, no
        # pages, a valid dated log entry, an empty queue).
        self.declare_workspace()
        self.assertEqual(self.cli("wiki-init").returncode, 0)
        lint = os.path.normpath(
            os.path.join(HERE, "..", "scripts", "spec_lint.py"))
        r = subprocess.run(
            ["python3", lint, "--wiki", "--root", self.root],
            capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_wiki_init_refuses_second_run(self):
        self.declare_workspace()
        self.assertEqual(self.cli("wiki-init").returncode, 0)
        r = self.cli("wiki-init")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("exist", r.stderr.lower())

    def test_wiki_init_requires_workspace(self):
        r = self.cli("wiki-init")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no workspace", r.stderr.lower())

    # -- wiki-show ---------------------------------------------------------

    def test_wiki_show_reports_store_health(self):
        self.declare_workspace()
        self.cli("wiki-init")
        self.write_page("welcome", "# Welcome\n\nHello.\n")
        self.write_wiki_file(
            "index.md", "# Index\n\n- [[welcome]] — The welcome page.\n")
        self.write_wiki_file(
            "queue.md",
            "# Queue\n\n## q-stale-cache\n"
            "- Asked: 2026-07-30 teach-session\n"
            "- Question: Is it stale?\n"
            "- Options: yes | no\n"
            "- Recommendation: yes\n"
            "- Answer: pending\n")
        r = self.cli("wiki-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout
        self.assertIn(self.wiki(), out)          # store root
        self.assertIn("1", out)                  # page count
        self.assertIn("pending", out.lower())    # pending-question count
        self.assertRegex(out, r"##\s+\[\d{4}-\d{2}-\d{2}\]")  # last log entry

    def test_wiki_show_requires_workspace(self):
        r = self.cli("wiki-show")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no workspace", r.stderr.lower())

    # -- wiki-show --json --------------------------------------------------

    WELCOME_BODY = "# Welcome\n\nHello.\n"
    DRAFT_BODY = "# Draft\n\nNot yet catalogued.\n"

    def populate_store(self):
        """Scaffold the workspace store and fill it with one indexed page, one
        unindexed page, one pending queue block carrying all five fields, and a
        single dated log entry — the fixture the ``--json`` document and the
        flagless text report are both read from."""
        self.declare_workspace()
        self.assertEqual(self.cli("wiki-init").returncode, 0)
        self.write_page("welcome", self.WELCOME_BODY)
        self.write_page("draft", self.DRAFT_BODY)
        self.write_wiki_file(
            "index.md", "# Index\n\n- [[welcome]] — The welcome page.\n")
        self.write_wiki_file(
            "queue.md",
            "# Queue\n\n## q-stale-cache\n"
            "- Asked: 2026-07-30 teach-session\n"
            "- Question: Is it stale?\n"
            "- Options: yes | no\n"
            "- Recommendation: yes\n"
            "- Answer: pending\n")
        self.write_wiki_file(
            "log.md", "# Log\n\n## [2026-07-30] seed | Scaffolded the store.\n")

    def test_wiki_show_json_fingerprint_tracks_the_queue(self):
        self.populate_store()
        first = json.loads(self.cli("wiki-show", "--json").stdout)
        self.assertRegex(first["fingerprint"], r"^[0-9a-f]{12}$")
        self.write_wiki_file("queue.md", "# Queue\n")
        second = json.loads(self.cli("wiki-show", "--json").stdout)
        self.assertNotEqual(first["fingerprint"], second["fingerprint"])

    def test_wiki_show_json_describes_the_whole_store(self):
        self.populate_store()
        r = self.cli("wiki-show", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        doc = json.loads(r.stdout)
        self.assertEqual(doc["store"], self.wiki())
        self.assertTrue(doc["present"])
        self.assertFalse(doc["fallback"])
        self.assertFalse(doc["personal"])
        self.assertEqual(doc["chain"], [])
        self.assertIsNone(doc["base"])
        self.assertEqual(
            doc["pages"],
            [{"slug": "draft", "summary": None, "body": self.DRAFT_BODY},
             {"slug": "welcome", "summary": "The welcome page.",
              "body": self.WELCOME_BODY}])
        self.assertEqual(
            doc["coverage"], {"unindexed": ["draft"], "orphaned": []})
        self.assertEqual(
            doc["queue"],
            [{"id": "q-stale-cache",
              "fields": {"Asked": "2026-07-30 teach-session",
                         "Question": "Is it stale?",
                         "Options": "yes | no",
                         "Recommendation": "yes",
                         "Answer": "pending"}}])
        self.assertEqual(
            doc["log"],
            [{"date": "2026-07-30", "op": "seed",
              "subject": "Scaffolded the store."}])

    def expected_health_report(self):
        """The exact flagless ``wiki-show`` rendering of ``populate_store``'s
        fixture — the pre-flag byte sequence every text-mode assertion pins."""
        return ("wiki: %s\n"
                "chain: none\n"
                "base: none\n"
                "pages: 2\n"
                "coverage: 1 unindexed page(s), 0 orphaned entry(ies)\n"
                "pending questions: 1\n"
                "last log: ## [2026-07-30] seed | Scaffolded the store.\n"
                % self.wiki())

    def write_page_bytes(self, slug, raw):
        """Write a page file's raw bytes, bypassing the UTF-8 text helper — the
        fixture for a store holding a page the engine cannot decode."""
        pages = os.path.join(self.wiki(), "wiki")
        os.makedirs(pages, exist_ok=True)
        with open(os.path.join(pages, slug + ".md"), "wb") as fh:
            fh.write(raw)

    def test_wiki_show_flagless_output_is_byte_identical(self):
        # The refactor behind `--json` must not drift the text rendering by a
        # single byte (spec-status json-output), so pin the whole sequence.
        self.populate_store()
        r = self.cli("wiki-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, self.expected_health_report())

    def test_wiki_show_tolerates_an_undecodable_page(self):
        # A page holding non-UTF-8 bytes is the store's own unhealth — exactly
        # what the health report exists to survive, so the flagless rendering
        # must not open page files at all, and the JSON body decodes with
        # U+FFFD replacement rather than failing the whole read.
        self.populate_store()
        self.write_page_bytes("draft", "# Draft\n\nCafé.\n".encode("latin-1"))

        plain = self.cli("wiki-show")
        self.assertEqual(plain.returncode, 0, plain.stderr)
        self.assertEqual(plain.stdout, self.expected_health_report())

        r = self.cli("wiki-show", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        doc = json.loads(r.stdout)
        body = next(p["body"] for p in doc["pages"] if p["slug"] == "draft")
        self.assertIn("�", body)
        self.assertEqual(body, "# Draft\n\nCaf�.\n")

    @unittest.skipIf(getattr(os, "geteuid", lambda: 1)() == 0,
                     "root reads a chmod-000 file regardless of its mode")
    def test_wiki_show_unreadable_page_errors_only_under_json(self):
        self.populate_store()
        page = os.path.join(self.wiki(), "wiki", "draft.md")
        os.chmod(page, 0o000)
        try:
            plain = self.cli("wiki-show")
            self.assertEqual(plain.returncode, 0, plain.stderr)
            self.assertEqual(plain.stdout, self.expected_health_report())

            r = self.cli("wiki-show", "--json")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("Error:", r.stderr)
            self.assertIn(page, r.stderr)
            self.assertEqual(r.stdout, "")
        finally:
            # Restored here rather than via addCleanup, which would run after
            # tearDown has already removed the temp tree.
            os.chmod(page, 0o644)

    def test_wiki_show_json_composes_with_personal(self):
        # The personal memory store participates in no chain or base layering,
        # so the document mirrors the text form's `chain: none` / `base: none`.
        self.assertEqual(
            self.cli("wiki-init", "--personal").returncode, 0)
        r = self.cli("wiki-show", "--personal", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        doc = json.loads(r.stdout)
        self.assertTrue(doc["personal"])
        self.assertFalse(doc["fallback"])
        self.assertTrue(doc["present"])
        self.assertEqual(doc["chain"], [])
        self.assertIsNone(doc["base"])

    def test_wiki_show_json_errors_match_the_flagless_form(self):
        plain = self.cli("wiki-show")
        as_json = self.cli("wiki-show", "--json")
        self.assertNotEqual(as_json.returncode, 0)
        self.assertEqual(as_json.returncode, plain.returncode)
        self.assertEqual(as_json.stderr, plain.stderr)
        self.assertIn("Error:", as_json.stderr)
        self.assertEqual(as_json.stdout, "")

    # -- wiki-show base: line ---------------------------------------------

    def declare_with_base(self, wiki_base):
        """Declare a workspace whose config also carries ``wiki_base``."""
        with open(os.path.join(self.root, ".shipd-config.json"), "w",
                  encoding="utf-8") as fh:
            json.dump({"workspace": {}, "wiki_base": wiki_base}, fh)

    def test_wiki_show_reports_present_base(self):
        base = os.path.join(self.root, "base-store")
        os.makedirs(base)
        self.declare_with_base(base)
        self.cli("wiki-init")
        r = self.cli("wiki-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("base: %s (present)" % base, r.stdout)

    def test_wiki_show_reports_absent_base(self):
        base = os.path.join(self.root, "missing-base")
        self.declare_with_base(base)
        self.cli("wiki-init")
        r = self.cli("wiki-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("base: %s (absent)" % base, r.stdout)

    def test_wiki_show_reports_none_when_undeclared(self):
        self.declare_workspace()
        self.cli("wiki-init")
        r = self.cli("wiki-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("base: none", r.stdout)

    def test_wiki_show_self_referential_base_is_none(self):
        self.declare_with_base(self.wiki())
        self.cli("wiki-init")
        r = self.cli("wiki-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("base: none", r.stdout)

    def test_wiki_show_malformed_base_errors(self):
        self.declare_with_base("relative/base")
        self.cli("wiki-init")
        r = self.cli("wiki-show")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("wiki_base", r.stderr)

    # -- cat wiki ----------------------------------------------------------

    def test_cat_wiki_reads_page(self):
        self.declare_workspace()
        self.cli("wiki-init")
        self.write_page("welcome", "# Welcome\n\nHello there.\n")
        r = self.cli("cat", "wiki", "welcome")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Hello there.", r.stdout)
        self.assertIn("welcome.md", r.stdout)  # `--- <relpath>` separator

    def test_cat_wiki_reserved_slug_reads_top_level_file(self):
        self.declare_workspace()
        self.cli("wiki-init")
        for slug, name in (("index", "index.md"), ("log", "log.md"),
                           ("queue", "queue.md"), ("schema", "schema.md")):
            r = self.cli("cat", "wiki", slug)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn(name, r.stdout)

    def test_cat_wiki_unknown_slug_errors(self):
        self.declare_workspace()
        self.cli("wiki-init")
        r = self.cli("cat", "wiki", "nonexistent")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("nonexistent", r.stderr)


class WikiChainTest(SpecStatusTestBase):
    """Chain-aware ``cat wiki`` (spec-status wiki-status-verbs, shipd-wiki
    wiki-store-layout): reads resolve across the workspace chain, nearest
    first. ``self.root`` is the outer workspace; ``self.inner`` nests beneath
    it and ``self.repo`` (under ``self.inner``) is where the verb runs from."""

    def setUp(self):
        super().setUp()
        self.declare_workspace()  # outer workspace at self.root
        self.assertEqual(self.cli("wiki-init").returncode, 0)
        self.inner = os.path.join(self.root, "nested")
        os.makedirs(self.inner, exist_ok=True)
        self.declare_workspace(root=self.inner)  # nested workspace
        self.repo = os.path.join(self.inner, "repo")
        os.makedirs(self.repo, exist_ok=True)

    def cli_at(self, cwd, *args):
        return subprocess.run(
            ["python3", SCRIPT, "--root", cwd, *args],
            capture_output=True, text=True)

    def wiki_of(self, ws_root):
        return os.path.join(ws_root, ".shipd", "wiki")

    def write_page(self, ws_root, slug, text):
        pages = os.path.join(self.wiki_of(ws_root), "wiki")
        os.makedirs(pages, exist_ok=True)
        with open(os.path.join(pages, slug + ".md"), "w",
                  encoding="utf-8") as fh:
            fh.write(text)

    def write_wiki_file(self, ws_root, name, text):
        with open(os.path.join(self.wiki_of(ws_root), name), "w",
                  encoding="utf-8") as fh:
            fh.write(text)

    def init_inner_store(self):
        r = self.cli_at(self.inner, "wiki-init")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_page_held_only_by_outer_store_prints_from_there(self):
        self.write_page(self.root, "conventions", "# Conventions\n\nOuter.\n")
        r = self.cli_at(self.repo, "cat", "wiki", "conventions")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Outer.", r.stdout)
        sep = os.path.relpath(
            os.path.join(self.wiki_of(self.root), "wiki", "conventions.md"),
            self.repo)
        self.assertIn("--- %s" % sep, r.stdout)

    def test_page_held_by_both_prints_the_inner_one(self):
        self.init_inner_store()
        self.write_page(self.root, "conventions", "# Conventions\n\nOuter.\n")
        self.write_page(self.inner, "conventions", "# Conventions\n\nInner.\n")
        r = self.cli_at(self.repo, "cat", "wiki", "conventions")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Inner.", r.stdout)
        self.assertNotIn("Outer.", r.stdout)
        sep = os.path.relpath(
            os.path.join(self.wiki_of(self.inner), "wiki", "conventions.md"),
            self.repo)
        self.assertIn("--- %s" % sep, r.stdout)

    def test_cat_wiki_index_aggregates_every_chain_store_nearest_first(self):
        self.init_inner_store()
        self.write_wiki_file(
            self.root, "index.md", "# Index\n\n- [[a]] — Outer page.\n")
        self.write_wiki_file(
            self.inner, "index.md", "# Index\n\n- [[b]] — Inner page.\n")
        r = self.cli_at(self.repo, "cat", "wiki", "index")
        self.assertEqual(r.returncode, 0, r.stderr)
        inner_sep = os.path.relpath(
            os.path.join(self.wiki_of(self.inner), "index.md"), self.repo)
        outer_sep = os.path.relpath(
            os.path.join(self.wiki_of(self.root), "index.md"), self.repo)
        inner_pos = r.stdout.find("--- %s" % inner_sep)
        outer_pos = r.stdout.find("--- %s" % outer_sep)
        self.assertNotEqual(inner_pos, -1)
        self.assertNotEqual(outer_pos, -1)
        self.assertLess(inner_pos, outer_pos)
        self.assertIn("Outer page.", r.stdout)
        self.assertIn("Inner page.", r.stdout)

    def test_cat_wiki_queue_aggregates_every_chain_store_nearest_first(self):
        self.init_inner_store()
        self.write_wiki_file(self.root, "queue.md", "# Queue\n\nOuter queue.\n")
        self.write_wiki_file(self.inner, "queue.md", "# Queue\n\nInner queue.\n")
        r = self.cli_at(self.repo, "cat", "wiki", "queue")
        self.assertEqual(r.returncode, 0, r.stderr)
        inner_sep = os.path.relpath(
            os.path.join(self.wiki_of(self.inner), "queue.md"), self.repo)
        outer_sep = os.path.relpath(
            os.path.join(self.wiki_of(self.root), "queue.md"), self.repo)
        inner_pos = r.stdout.find("--- %s" % inner_sep)
        outer_pos = r.stdout.find("--- %s" % outer_sep)
        self.assertNotEqual(inner_pos, -1)
        self.assertNotEqual(outer_pos, -1)
        self.assertLess(inner_pos, outer_pos)
        self.assertIn("Outer queue.", r.stdout)
        self.assertIn("Inner queue.", r.stdout)

    def test_page_held_only_by_outer_store_annotates_inherited_provenance(self):
        self.write_page(self.root, "conventions", "# Conventions\n\nOuter.\n")
        r = self.cli_at(self.repo, "cat", "wiki", "conventions")
        self.assertEqual(r.returncode, 0, r.stderr)
        sep = os.path.relpath(
            os.path.join(self.wiki_of(self.root), "wiki", "conventions.md"),
            self.repo)
        self.assertIn(
            "--- %s  (inherited %s)" % (sep, self.root), r.stdout)

    def test_page_held_by_nearest_store_has_no_annotation(self):
        self.init_inner_store()
        self.write_page(self.inner, "conventions", "# Conventions\n\nInner.\n")
        r = self.cli_at(self.repo, "cat", "wiki", "conventions")
        self.assertEqual(r.returncode, 0, r.stderr)
        sep = os.path.relpath(
            os.path.join(self.wiki_of(self.inner), "wiki", "conventions.md"),
            self.repo)
        self.assertIn("--- %s\n" % sep, r.stdout)
        self.assertNotIn("inherited", r.stdout)

    def test_cat_wiki_index_annotates_only_inherited_store(self):
        self.init_inner_store()
        self.write_wiki_file(
            self.root, "index.md", "# Index\n\n- [[a]] — Outer page.\n")
        self.write_wiki_file(
            self.inner, "index.md", "# Index\n\n- [[b]] — Inner page.\n")
        r = self.cli_at(self.repo, "cat", "wiki", "index")
        self.assertEqual(r.returncode, 0, r.stderr)
        inner_sep = os.path.relpath(
            os.path.join(self.wiki_of(self.inner), "index.md"), self.repo)
        outer_sep = os.path.relpath(
            os.path.join(self.wiki_of(self.root), "index.md"), self.repo)
        self.assertIn("--- %s\n" % inner_sep, r.stdout)
        self.assertIn(
            "--- %s  (inherited %s)" % (outer_sep, self.root), r.stdout)

    def test_cat_wiki_log_reads_nearest_store_only(self):
        self.init_inner_store()
        self.write_wiki_file(self.root, "log.md", "# Log\n\nOuter log.\n")
        self.write_wiki_file(self.inner, "log.md", "# Log\n\nInner log.\n")
        r = self.cli_at(self.repo, "cat", "wiki", "log")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Inner log.", r.stdout)
        self.assertNotIn("Outer log.", r.stdout)

    def test_cat_wiki_schema_reads_nearest_store_only(self):
        self.init_inner_store()
        self.write_wiki_file(self.root, "schema.md", "# Schema\n\nOuter.\n")
        self.write_wiki_file(self.inner, "schema.md", "# Schema\n\nInner.\n")
        r = self.cli_at(self.repo, "cat", "wiki", "schema")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Inner.", r.stdout)
        self.assertNotIn("Outer.", r.stdout)

    def test_cat_wiki_log_held_only_by_outer_store_annotates_inherited(self):
        # self.inner's own store is never initialized, so `log` resolves to
        # the outer store — an inherited read, which must carry the
        # provenance annotation like the page and index/queue branches do.
        self.write_wiki_file(self.root, "log.md", "# Log\n\nOuter log.\n")
        r = self.cli_at(self.repo, "cat", "wiki", "log")
        self.assertEqual(r.returncode, 0, r.stderr)
        sep = os.path.relpath(
            os.path.join(self.wiki_of(self.root), "log.md"), self.repo)
        self.assertIn(
            "--- %s  (inherited %s)" % (sep, self.root), r.stdout)

    def test_cat_wiki_log_held_by_nearest_store_has_no_annotation(self):
        self.init_inner_store()
        self.write_wiki_file(self.inner, "log.md", "# Log\n\nInner log.\n")
        r = self.cli_at(self.repo, "cat", "wiki", "log")
        self.assertEqual(r.returncode, 0, r.stderr)
        sep = os.path.relpath(
            os.path.join(self.wiki_of(self.inner), "log.md"), self.repo)
        self.assertIn("--- %s\n" % sep, r.stdout)
        self.assertNotIn("inherited", r.stdout)

    def test_cat_wiki_missing_page_reports_nearest_store_not_outer(self):
        # self.inner's own store is never initialized, so the nearest
        # workspace's store (self.inner) is where a missing page should be
        # reported — not the outer store that happens to exist on disk.
        r = self.cli_at(self.repo, "cat", "wiki", "nope")
        self.assertNotEqual(r.returncode, 0)
        expected = os.path.join(self.wiki_of(self.inner), "wiki", "nope.md")
        self.assertIn(expected, r.stderr)
        outer = os.path.join(self.wiki_of(self.root), "wiki", "nope.md")
        self.assertNotIn(outer, r.stderr)


class WikiShowChainTest(SpecStatusTestBase):
    """``wiki-show``'s ``chain:`` line and absent-nearest-store handling
    (spec-status wiki-status-verbs, shipd-config wiki-base-key). ``self.root``
    is the outer workspace; ``self.inner`` nests beneath it and ``self.repo``
    (under ``self.inner``) is where the verb runs from. Unlike
    ``WikiChainTest``, no store is scaffolded in ``setUp`` — each test seeds
    exactly what it needs."""

    def setUp(self):
        super().setUp()
        self.declare_workspace()  # outer workspace at self.root
        self.inner = os.path.join(self.root, "nested")
        os.makedirs(self.inner, exist_ok=True)
        self.declare_workspace(root=self.inner)  # nested workspace
        self.repo = os.path.join(self.inner, "repo")
        os.makedirs(self.repo, exist_ok=True)

    def cli_at(self, cwd, *args):
        return subprocess.run(
            ["python3", SCRIPT, "--root", cwd, *args],
            capture_output=True, text=True)

    def wiki_of(self, ws_root):
        return os.path.join(ws_root, ".shipd", "wiki")

    def test_chain_line_names_inherited_store_when_one_exists(self):
        self.assertEqual(self.cli_at(self.root, "wiki-init").returncode, 0)
        self.assertEqual(self.cli_at(self.inner, "wiki-init").returncode, 0)
        r = self.cli_at(self.repo, "wiki-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("chain: %s" % self.wiki_of(self.root), r.stdout)

    def test_chain_line_is_none_with_no_inherited_member(self):
        # A single-member chain: only the nearest (inner) workspace has a
        # store; there is no enclosing store to inherit.
        self.assertEqual(self.cli_at(self.inner, "wiki-init").returncode, 0)
        r = self.cli_at(self.repo, "wiki-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("chain: none", r.stdout)

    def test_chain_line_is_none_under_personal(self):
        r = self.cli_at(self.repo, "wiki-init", "--personal")
        self.assertEqual(r.returncode, 0, r.stderr)
        r = self.cli_at(self.repo, "wiki-show", "--personal")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("chain: none", r.stdout)

    def test_base_none_when_wiki_base_points_at_a_chain_store(self):
        self.assertEqual(self.cli_at(self.root, "wiki-init").returncode, 0)
        with open(os.path.join(self.inner, ".shipd-config.json"), "w",
                  encoding="utf-8") as fh:
            json.dump(
                {"workspace": {}, "wiki_base": self.wiki_of(self.root)}, fh)
        self.assertEqual(self.cli_at(self.inner, "wiki-init").returncode, 0)
        r = self.cli_at(self.repo, "wiki-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("base: none", r.stdout)

    def test_absent_nearest_store_reports_absent_and_still_exits_zero(self):
        # Only the outer workspace holds a store; the inner (nearest) does
        # not.
        self.assertEqual(self.cli_at(self.root, "wiki-init").returncode, 0)
        r = self.cli_at(self.repo, "wiki-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("absent", r.stdout.lower())
        self.assertIn(self.wiki_of(self.inner), r.stdout)
        self.assertIn("chain: %s" % self.wiki_of(self.root), r.stdout)

    def test_exits_non_zero_only_when_no_chain_member_holds_a_store(self):
        r = self.cli_at(self.repo, "wiki-show")
        self.assertNotEqual(r.returncode, 0)


class WikiFallbackStoreTest(SpecStatusTestBase):
    """The repo-local fallback store (spec-status wiki-status-verbs, shipd-wiki
    wiki-store-layout): where no ancestor declares a ``workspace`` but the
    repo's resolved content directory exists, every workspace-store wiki verb
    resolves ``<root>/<content-dir>/wiki`` and operates on it with otherwise
    unchanged semantics. ``self.root`` holds ``.shipd/`` and declares no
    workspace."""

    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.root, ".shipd"), exist_ok=True)

    def wiki(self):
        return os.path.join(self.root, ".shipd", "wiki")

    def queue_text(self):
        with open(os.path.join(self.wiki(), "queue.md"), encoding="utf-8") as fh:
            return fh.read()

    def cli_at(self, cwd, *args):
        return subprocess.run(
            ["python3", SCRIPT, "--root", cwd, *args],
            capture_output=True, text=True)

    def add_block(self, slug):
        r = self.cli("wiki-queue-add", slug,
                     "--question", "Q?", "--options", "a | b",
                     "--recommendation", "a")
        self.assertEqual(r.returncode, 0, r.stderr)

    # -- wiki-init / cat wiki ----------------------------------------------

    def test_wiki_init_scaffolds_the_repo_local_store(self):
        r = self.cli("wiki-init")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), self.wiki())
        for name in ("schema.md", "index.md", "log.md", "queue.md"):
            self.assertTrue(
                os.path.isfile(os.path.join(self.wiki(), name)), name)
        self.assertTrue(os.path.isdir(os.path.join(self.wiki(), "wiki")))
        self.assertTrue(os.path.isdir(os.path.join(self.wiki(), "sources")))

    def test_cat_wiki_reads_the_fallback_store_without_provenance(self):
        self.assertEqual(self.cli("wiki-init").returncode, 0)
        with open(os.path.join(self.wiki(), "wiki", "welcome.md"), "w",
                  encoding="utf-8") as fh:
            fh.write("# Welcome\n\nHello there.\n")
        r = self.cli("cat", "wiki", "welcome")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Hello there.", r.stdout)
        self.assertIn("--- .shipd/wiki/wiki/welcome.md", r.stdout)
        # A single-store resolution is never inherited, so no annotation.
        self.assertNotIn("(inherited", r.stdout)

    def test_cat_wiki_reads_the_fallback_queue(self):
        self.add_block("stale-cache")
        r = self.cli("cat", "wiki", "queue")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("## q-stale-cache", r.stdout)
        self.assertNotIn("(inherited", r.stdout)

    # -- wiki-show ----------------------------------------------------------

    def test_wiki_show_marks_the_fallback_store(self):
        self.assertEqual(self.cli("wiki-init").returncode, 0)
        r = self.cli("wiki-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertIn("wiki: %s (repo-local fallback)" % self.wiki(), lines)
        self.assertIn("chain: none", lines)

    def test_wiki_show_base_from_the_roots_own_config(self):
        base = os.path.join(self.root, "base-store")
        os.makedirs(base)
        with open(os.path.join(self.root, ".shipd-config.json"), "w",
                  encoding="utf-8") as fh:
            json.dump({"wiki_base": base}, fh)
        self.assertEqual(self.cli("wiki-init").returncode, 0)
        r = self.cli("wiki-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("base: %s (present)" % base, r.stdout)

    def test_wiki_show_self_referential_base_is_none(self):
        with open(os.path.join(self.root, ".shipd-config.json"), "w",
                  encoding="utf-8") as fh:
            json.dump({"wiki_base": self.wiki()}, fh)
        self.assertEqual(self.cli("wiki-init").returncode, 0)
        r = self.cli("wiki-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("base: none", r.stdout)

    # -- queue verbs --------------------------------------------------------

    def test_wiki_queue_add_scaffolds_the_store_on_demand(self):
        # No `wiki-init` first: the write scaffolds the fallback store itself.
        self.add_block("stale-cache")
        self.assertIn("## q-stale-cache", self.queue_text())
        self.assertIn("Answer: pending", self.queue_text())

    def test_wiki_queue_answer_writes_into_the_fallback_store(self):
        self.add_block("retention")
        r = self.cli("wiki-queue-answer", "retention",
                     "--answer", "prune after one release")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("- Answer: prune after one release", self.queue_text())

    def test_wiki_queue_discard_removes_from_the_fallback_store(self):
        self.add_block("retention")
        r = self.cli("wiki-queue-discard", "retention", "--reason", "obsolete")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("## q-retention", self.queue_text())

    # -- content-dir override ------------------------------------------------

    def test_fallback_respects_the_content_dir_override(self):
        with open(os.path.join(self.root, ".shipd-config.json"), "w",
                  encoding="utf-8") as fh:
            json.dump({"dir": "specs"}, fh)
        os.makedirs(os.path.join(self.root, "specs"), exist_ok=True)
        r = self.cli("wiki-init")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            r.stdout.strip(), os.path.join(self.root, "specs", "wiki"))

    # -- auto-commit carve-out (shipd-wiki wiki-autocommit) -------------------

    def _init_git(self, target):
        subprocess.run(["git", "init", "-q", target],
                       capture_output=True, text=True, check=True)
        for pair in (("user.email", "test@example.com"), ("user.name", "Test")):
            subprocess.run(["git", "-C", target, "config", *pair],
                           capture_output=True, text=True, check=True)
        subprocess.run(["git", "-C", target, "add", "-A"],
                       capture_output=True, text=True, check=True)
        subprocess.run(
            ["git", "-C", target, "commit", "-q", "-m", "baseline",
             "--allow-empty"],
            capture_output=True, text=True, check=True)

    def _commit_count(self, target):
        r = subprocess.run(
            ["git", "-C", target, "rev-list", "--count", "HEAD"],
            capture_output=True, text=True, check=True)
        return int(r.stdout.strip())

    def _head_subject(self, target):
        r = subprocess.run(
            ["git", "-C", target, "log", "-1", "--format=%s"],
            capture_output=True, text=True, check=True)
        return r.stdout.strip()

    def test_in_repo_fallback_queue_writes_make_no_commit(self):
        # Committing in-repo artifacts stays the skill/PR workflow's job, so an
        # engine write into the repo's own store never commits.
        self.assertEqual(self.cli("wiki-init").returncode, 0)
        self._init_git(self.root)
        before = self._commit_count(self.root)
        self.add_block("stale-cache")
        r = self.cli("wiki-queue-answer", "stale-cache", "--answer", "yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.add_block("retention")
        r = self.cli("wiki-queue-discard", "retention", "--reason", "obsolete")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self._commit_count(self.root), before)

    def _redirect_store(self):
        """Point the repo's content directory at a separate git-initialized
        store repo and return that store's per-repo content directory."""
        store = tempfile.mkdtemp(prefix="spec-status-store-")
        self.addCleanup(shutil.rmtree, store, True)
        with open(os.path.join(self.root, ".shipd-config.json"), "w",
                  encoding="utf-8") as fh:
            json.dump({"store_root": store}, fh)
        content = os.path.join(store, os.path.basename(self.root))
        os.makedirs(content, exist_ok=True)
        self._init_git(store)
        return store, content

    def test_externally_redirected_store_still_commits(self):
        store, content = self._redirect_store()
        before = self._commit_count(store)
        self.add_block("stale-cache")
        self.assertTrue(
            os.path.isfile(os.path.join(content, "wiki", "queue.md")))
        self.assertEqual(self._commit_count(store), before + 1)
        self.assertEqual(
            self._head_subject(store), "☕ shipd-wiki: queue-add q-stale-cache")

    def test_externally_redirected_store_commits_answer_and_discard(self):
        store, _content = self._redirect_store()
        self.add_block("retention")
        r = self.cli("wiki-queue-answer", "retention", "--answer", "one release")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            self._head_subject(store), "☕ shipd-wiki: queue-answer q-retention")
        self.add_block("cache-ttl")
        r = self.cli("wiki-queue-discard", "cache-ttl", "--reason", "obsolete")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            self._head_subject(store), "☕ shipd-wiki: queue-discard q-cache-ttl")

    # -- ineligible root ------------------------------------------------------

    def assert_names_both_prerequisites(self, *args):
        # A directory with neither a workspace ancestor nor a content directory
        # of its own: resolution anchors on the invocation root, so the content
        # dir under `self.root` never shadows this subtree.
        bare = os.path.join(self.root, "bare", "deeper")
        os.makedirs(bare, exist_ok=True)
        r = self.cli_at(bare, *args)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        err = r.stderr.lower()
        self.assertIn("no workspace", err)
        self.assertIn(os.path.join(bare, ".shipd"), r.stderr)

    def test_every_verb_names_both_prerequisites_on_an_uninitialized_root(self):
        self.assert_names_both_prerequisites("wiki-init")
        self.assert_names_both_prerequisites("wiki-show")
        self.assert_names_both_prerequisites("cat", "wiki", "index")
        self.assert_names_both_prerequisites(
            "wiki-queue-add", "stale-cache", "--question", "Q?",
            "--options", "a | b", "--recommendation", "a")
        self.assert_names_both_prerequisites(
            "wiki-queue-answer", "stale-cache", "--answer", "x")
        self.assert_names_both_prerequisites(
            "wiki-queue-discard", "stale-cache", "--reason", "x")
        self.assert_names_both_prerequisites("wiki-remove", "welcome")


class WikiQueueAddTest(SpecStatusTestBase):
    """The ``wiki-queue-add <q-slug>`` verb (spec-status wiki-status-verbs,
    shipd-wiki wiki-question-queue). ``self.root`` doubles as the workspace root;
    the store lives at ``<root>/.shipd/wiki/``."""

    def queue_text(self):
        with open(os.path.join(self.root, ".shipd", "wiki", "queue.md"),
                  encoding="utf-8") as fh:
            return fh.read()

    def test_wiki_queue_add_appends_block(self):
        self.declare_workspace()
        self.cli("wiki-init")
        r = self.cli("wiki-queue-add", "stale-cache",
                     "--question", "Is the cache stale?",
                     "--options", "yes | no",
                     "--recommendation", "yes",
                     "--origin", "teach-session")
        self.assertEqual(r.returncode, 0, r.stderr)
        queue = self.queue_text()
        self.assertIn("## q-stale-cache", queue)
        self.assertIn("Is the cache stale?", queue)
        self.assertIn("yes | no", queue)
        self.assertIn("Recommendation: yes", queue)
        self.assertIn("teach-session", queue)
        self.assertIn("Answer: pending", queue)
        self.assertIn("Asked: %s" % datetime.date.today().isoformat(), queue)

    def test_wiki_queue_add_without_origin_still_dates_asked(self):
        self.declare_workspace()
        self.cli("wiki-init")
        r = self.cli("wiki-queue-add", "cache-ttl",
                     "--question", "What TTL?",
                     "--options", "5m | 1h",
                     "--recommendation", "5m")
        self.assertEqual(r.returncode, 0, r.stderr)
        queue = self.queue_text()
        self.assertIn("## q-cache-ttl", queue)
        self.assertIn("Asked: %s" % datetime.date.today().isoformat(), queue)
        self.assertIn("Answer: pending", queue)

    def test_wiki_queue_add_duplicate_slug_refused(self):
        self.declare_workspace()
        self.cli("wiki-init")
        args = ("wiki-queue-add", "stale-cache",
                "--question", "Q?", "--options", "a | b",
                "--recommendation", "a")
        self.assertEqual(self.cli(*args).returncode, 0)
        before = self.queue_text()
        r = self.cli(*args)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.queue_text(), before)  # byte-identical

    def test_wiki_queue_add_requires_workspace(self):
        r = self.cli("wiki-queue-add", "stale-cache",
                     "--question", "Q?", "--options", "a | b",
                     "--recommendation", "a")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no workspace", r.stderr.lower())

    # -- Auto-commit (shipd-wiki wiki-autocommit) --

    def _git(self, *args):
        subprocess.run(["git", "-C", self.root, *args],
                       capture_output=True, text=True, check=True)

    def _init_git(self):
        subprocess.run(["git", "init", "-q", self.root],
                       capture_output=True, text=True, check=True)
        self._git("config", "user.email", "test@example.com")
        self._git("config", "user.name", "Test")
        self._git("add", "-A")
        self._git("commit", "-q", "-m", "baseline")

    def _commit_count(self):
        r = subprocess.run(
            ["git", "-C", self.root, "rev-list", "--count", "HEAD"],
            capture_output=True, text=True, check=True)
        return int(r.stdout.strip())

    def _head_subject(self):
        r = subprocess.run(
            ["git", "-C", self.root, "log", "-1", "--format=%s"],
            capture_output=True, text=True, check=True)
        return r.stdout.strip()

    def _head_files(self):
        r = subprocess.run(
            ["git", "-C", self.root, "show", "--name-only", "--format=", "HEAD"],
            capture_output=True, text=True, check=True)
        return sorted(p for p in r.stdout.split("\n") if p.strip())

    def test_wiki_queue_add_commits_only_queue_md(self):
        self.declare_workspace()
        self.cli("wiki-init")
        self._init_git()
        before = self._commit_count()
        r = self.cli("wiki-queue-add", "stale-cache",
                     "--question", "Is the cache stale?",
                     "--options", "yes | no",
                     "--recommendation", "yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self._commit_count(), before + 1)
        self.assertEqual(self._head_subject(), "☕ shipd-wiki: queue-add q-stale-cache")
        self.assertEqual(self._head_files(), [".shipd/wiki/queue.md"])

    def test_wiki_queue_add_duplicate_makes_no_commit(self):
        self.declare_workspace()
        self.cli("wiki-init")
        self._init_git()
        args = ("wiki-queue-add", "stale-cache",
                "--question", "Q?", "--options", "a | b",
                "--recommendation", "a")
        self.assertEqual(self.cli(*args).returncode, 0)
        after_first = self._commit_count()
        r = self.cli(*args)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self._commit_count(), after_first)

    def test_wiki_queue_add_non_git_appends_without_git(self):
        self.declare_workspace()
        self.cli("wiki-init")
        r = self.cli("wiki-queue-add", "stale-cache",
                     "--question", "Q?", "--options", "a | b",
                     "--recommendation", "a")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("## q-stale-cache", self.queue_text())
        self.assertFalse(os.path.exists(os.path.join(self.root, ".git")))


class WikiQueueAddChainTest(SpecStatusTestBase):
    """``wiki-queue-add`` scaffolds the nearest workspace's store rather than
    erroring, even when only an enclosing chain member holds one (shipd-wiki
    wiki-store-layout). ``self.root`` is the outer workspace (holding a wiki
    store); ``self.inner`` nests beneath it with no store of its own."""

    def setUp(self):
        super().setUp()
        self.declare_workspace()  # outer workspace at self.root
        self.assertEqual(self.cli("wiki-init").returncode, 0)
        self.inner = os.path.join(self.root, "nested")
        os.makedirs(self.inner, exist_ok=True)
        self.declare_workspace(root=self.inner)  # nested workspace, no store

    def cli_at(self, cwd, *args):
        return subprocess.run(
            ["python3", SCRIPT, "--root", cwd, *args],
            capture_output=True, text=True)

    def wiki_of(self, ws_root):
        return os.path.join(ws_root, ".shipd", "wiki")

    def test_scaffolds_the_nearest_store_and_leaves_the_outer_untouched(self):
        outer_queue = os.path.join(self.wiki_of(self.root), "queue.md")
        with open(outer_queue, encoding="utf-8") as fh:
            outer_before = fh.read()
        self.assertFalse(os.path.isdir(self.wiki_of(self.inner)))

        r = self.cli_at(self.inner, "wiki-queue-add", "stale-cache",
                         "--question", "Is the cache stale?",
                         "--options", "yes | no",
                         "--recommendation", "yes")
        self.assertEqual(r.returncode, 0, r.stderr)

        inner_queue = os.path.join(self.wiki_of(self.inner), "queue.md")
        self.assertTrue(os.path.isfile(inner_queue))
        with open(inner_queue, encoding="utf-8") as fh:
            inner_after = fh.read()
        self.assertIn("## q-stale-cache", inner_after)
        self.assertIn("Is the cache stale?", inner_after)

        with open(outer_queue, encoding="utf-8") as fh:
            outer_after = fh.read()
        self.assertEqual(outer_after, outer_before)  # byte-identical


class WikiQueueAnswerTest(SpecStatusTestBase):
    """The ``wiki-queue-answer <slug> --answer "<text>"`` verb (shipd-wiki
    wiki-queue-answer-verb, wiki-autocommit): it writes a user's answer into a
    still-pending queue block. ``self.root`` doubles as the workspace root; the
    store lives at ``<root>/.shipd/wiki/``."""

    def queue_text(self):
        with open(os.path.join(self.root, ".shipd", "wiki", "queue.md"),
                  encoding="utf-8") as fh:
            return fh.read()

    def make_store(self):
        self.declare_workspace()
        self.cli("wiki-init")

    def add_block(self, slug):
        r = self.cli("wiki-queue-add", slug,
                     "--question", "Q?", "--options", "a | b",
                     "--recommendation", "a")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_pending_block_is_answered(self):
        self.make_store()
        self.add_block("retention")
        r = self.cli("wiki-queue-answer", "retention",
                     "--answer", "prune after one release")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "q-retention")
        queue = self.queue_text()
        self.assertIn("- Answer: prune after one release", queue)
        self.assertNotIn("Answer: pending", queue)

    def test_answer_leaves_other_blocks_pending(self):
        self.make_store()
        self.add_block("retention")
        self.add_block("cache-ttl")
        r = self.cli("wiki-queue-answer", "retention", "--answer", "one release")
        self.assertEqual(r.returncode, 0, r.stderr)
        queue = self.queue_text()
        self.assertIn("- Answer: one release", queue)
        self.assertEqual(queue.count("- Answer: pending"), 1)

    def test_advisory_flag_prefixes_the_stored_answer(self):
        self.make_store()
        self.add_block("pr-unlock")
        r = self.cli("wiki-queue-answer", "pr-unlock", "--advisory",
                     "--answer", "always run the unlock")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "q-pr-unlock")
        queue = self.queue_text()
        self.assertIn("- Answer: advisory: always run the unlock", queue)
        self.assertNotIn("Answer: pending", queue)

    def test_without_advisory_the_answer_is_stored_unprefixed(self):
        self.make_store()
        self.add_block("retention")
        r = self.cli("wiki-queue-answer", "retention",
                     "--answer", "prune after one release")
        self.assertEqual(r.returncode, 0, r.stderr)
        queue = self.queue_text()
        self.assertIn("- Answer: prune after one release", queue)
        self.assertNotIn("advisory:", queue)

    def test_missing_block_errors(self):
        self.make_store()
        self.add_block("retention")
        before = self.queue_text()
        r = self.cli("wiki-queue-answer", "no-such-entry", "--answer", "x")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("q-no-such-entry", r.stderr)
        self.assertEqual(self.queue_text(), before)  # byte-identical

    def test_already_answered_block_refused(self):
        self.make_store()
        self.add_block("retention")
        self.assertEqual(
            self.cli("wiki-queue-answer", "retention",
                     "--answer", "one release").returncode, 0)
        before = self.queue_text()
        r = self.cli("wiki-queue-answer", "retention", "--answer", "two releases")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("q-retention", r.stderr)
        self.assertIn("answered", r.stderr.lower())
        self.assertEqual(self.queue_text(), before)  # byte-identical

    def test_requires_workspace(self):
        r = self.cli("wiki-queue-answer", "retention", "--answer", "x")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no workspace", r.stderr.lower())

    # -- Auto-commit (shipd-wiki wiki-autocommit) --

    def _git(self, *args):
        subprocess.run(["git", "-C", self.root, *args],
                       capture_output=True, text=True, check=True)

    def _init_git(self):
        subprocess.run(["git", "init", "-q", self.root],
                       capture_output=True, text=True, check=True)
        self._git("config", "user.email", "test@example.com")
        self._git("config", "user.name", "Test")
        self._git("add", "-A")
        self._git("commit", "-q", "-m", "baseline")

    def _commit_count(self):
        r = subprocess.run(
            ["git", "-C", self.root, "rev-list", "--count", "HEAD"],
            capture_output=True, text=True, check=True)
        return int(r.stdout.strip())

    def _head_files(self):
        r = subprocess.run(
            ["git", "-C", self.root, "show", "--name-only", "--format=", "HEAD"],
            capture_output=True, text=True, check=True)
        return sorted(p for p in r.stdout.split("\n") if p.strip())

    def test_answer_commits_only_queue_md(self):
        self.make_store()
        self.add_block("retention")
        self._init_git()
        before = self._commit_count()
        r = self.cli("wiki-queue-answer", "retention", "--answer", "one release")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self._commit_count(), before + 1)
        self.assertEqual(self._head_files(), [".shipd/wiki/queue.md"])

    def test_refused_answer_makes_no_commit(self):
        self.make_store()
        self.add_block("retention")
        self._init_git()
        before = self._commit_count()
        r = self.cli("wiki-queue-answer", "no-such-entry", "--answer", "x")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self._commit_count(), before)

    def test_non_git_store_answers_without_git(self):
        self.make_store()
        self.add_block("retention")
        r = self.cli("wiki-queue-answer", "retention", "--answer", "one release")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("- Answer: one release", self.queue_text())
        self.assertFalse(os.path.exists(os.path.join(self.root, ".git")))


class WikiQueueDiscardTest(SpecStatusTestBase):
    """The ``wiki-queue-discard <slug> --reason "<text>"`` verb (shipd-wiki
    wiki-queue-discard-verb, wiki-autocommit): it removes a still-pending queue
    block whose answer the capture rubric classified as not worth keeping.
    ``self.root`` doubles as the workspace root; the store lives at
    ``<root>/.shipd/wiki/``."""

    def queue_text(self):
        with open(os.path.join(self.root, ".shipd", "wiki", "queue.md"),
                  encoding="utf-8") as fh:
            return fh.read()

    def make_store(self):
        self.declare_workspace()
        self.cli("wiki-init")

    def add_block(self, slug):
        r = self.cli("wiki-queue-add", slug,
                     "--question", "Q?", "--options", "a | b",
                     "--recommendation", "a")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_pending_block_is_discarded(self):
        self.make_store()
        self.add_block("framework-pick")
        r = self.cli("wiki-queue-discard", "framework-pick",
                     "--reason", "self-evidencing")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "q-framework-pick")
        self.assertNotIn("## q-framework-pick", self.queue_text())

    def test_other_blocks_are_preserved_verbatim(self):
        self.make_store()
        self.add_block("retention")
        keeper = self.queue_text()
        self.add_block("framework-pick")
        r = self.cli("wiki-queue-discard", "framework-pick",
                     "--reason", "one-off")
        self.assertEqual(r.returncode, 0, r.stderr)
        after = self.queue_text()
        self.assertNotIn("## q-framework-pick", after)
        self.assertEqual([q for q, _f in sc.parse_queue_blocks(after)],
                         ["q-retention"])
        # The surviving block's own lines are untouched.
        for line in keeper.splitlines():
            if line.strip():
                self.assertIn(line, after)

    def test_answered_block_is_refused(self):
        self.make_store()
        self.add_block("retention")
        self.assertEqual(
            self.cli("wiki-queue-answer", "retention",
                     "--answer", "one release").returncode, 0)
        before = self.queue_text()
        r = self.cli("wiki-queue-discard", "retention", "--reason", "x")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("q-retention", r.stderr)
        self.assertIn("answered", r.stderr.lower())
        self.assertEqual(self.queue_text(), before)  # byte-identical

    def test_missing_block_errors(self):
        self.make_store()
        self.add_block("retention")
        before = self.queue_text()
        r = self.cli("wiki-queue-discard", "no-such-entry", "--reason", "x")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("q-no-such-entry", r.stderr)
        self.assertEqual(self.queue_text(), before)  # byte-identical

    def test_empty_reason_errors(self):
        self.make_store()
        self.add_block("retention")
        before = self.queue_text()
        r = self.cli("wiki-queue-discard", "retention", "--reason", "   ")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.queue_text(), before)  # byte-identical

    def test_missing_reason_errors(self):
        self.make_store()
        self.add_block("retention")
        before = self.queue_text()
        r = self.cli("wiki-queue-discard", "retention")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.queue_text(), before)  # byte-identical

    def test_requires_workspace(self):
        r = self.cli("wiki-queue-discard", "retention", "--reason", "x")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no workspace", r.stderr.lower())

    # -- Auto-commit (shipd-wiki wiki-autocommit) --

    def _git(self, *args):
        subprocess.run(["git", "-C", self.root, *args],
                       capture_output=True, text=True, check=True)

    def _init_git(self):
        subprocess.run(["git", "init", "-q", self.root],
                       capture_output=True, text=True, check=True)
        self._git("config", "user.email", "test@example.com")
        self._git("config", "user.name", "Test")
        self._git("add", "-A")
        self._git("commit", "-q", "-m", "baseline")

    def _commit_count(self):
        r = subprocess.run(
            ["git", "-C", self.root, "rev-list", "--count", "HEAD"],
            capture_output=True, text=True, check=True)
        return int(r.stdout.strip())

    def _head_subject(self):
        r = subprocess.run(
            ["git", "-C", self.root, "log", "-1", "--format=%s"],
            capture_output=True, text=True, check=True)
        return r.stdout.strip()

    def _head_files(self):
        r = subprocess.run(
            ["git", "-C", self.root, "show", "--name-only", "--format=", "HEAD"],
            capture_output=True, text=True, check=True)
        return sorted(p for p in r.stdout.split("\n") if p.strip())

    def test_discard_commits_only_queue_md(self):
        self.make_store()
        self.add_block("retention")
        self._init_git()
        before = self._commit_count()
        r = self.cli("wiki-queue-discard", "retention", "--reason", "one-off")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self._commit_count(), before + 1)
        self.assertEqual(self._head_subject(),
                         "☕ shipd-wiki: queue-discard q-retention")
        self.assertEqual(self._head_files(), [".shipd/wiki/queue.md"])

    def test_refused_discard_makes_no_commit(self):
        self.make_store()
        self.add_block("retention")
        self._init_git()
        before = self._commit_count()
        r = self.cli("wiki-queue-discard", "no-such-entry", "--reason", "x")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self._commit_count(), before)

    def test_non_git_store_discards_without_git(self):
        self.make_store()
        self.add_block("retention")
        r = self.cli("wiki-queue-discard", "retention", "--reason", "one-off")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("## q-retention", self.queue_text())
        self.assertFalse(os.path.exists(os.path.join(self.root, ".git")))


class LocateTest(SpecStatusTestBase):
    """`locate <change>` probes the invocation root's planned/ then each
    .worktrees/<name> directory, printing one keyed block per match."""

    def make_worktree_change(self, worktree, change, status):
        """Create .worktrees/<worktree>/.shipd/planned/<change>/plan.md with the
        given status — a change installed under a sibling worktree root."""
        cdir = os.path.join(
            self.root, ".worktrees", worktree, ".shipd", "planned", change)
        os.makedirs(cdir)
        with open(os.path.join(cdir, "plan.md"), "w", encoding="utf-8") as fh:
            fh.write("# %s\nStatus: %s\n\n## Idea\nA summary.\n\n"
                     "### Motivation\nBecause.\n\n### Details\nThe changes.\n\n"
                     "### Non-goals\nNot that.\n\n## Implementation\nCarefully.\n"
                     % (change, status))
        return os.path.join(self.root, ".worktrees", worktree)

    def blocks(self, stdout):
        """Split the verb's stdout into a list of {key: value} dicts, one per
        blank-line-separated keyed block."""
        result = []
        for chunk in stdout.strip().split("\n\n"):
            block = {}
            for line in chunk.splitlines():
                if ":" in line:
                    key, _, value = line.partition(":")
                    block[key.strip()] = value.strip()
            if block:
                result.append(block)
        return result

    def test_local_change_is_located(self):
        self.make_change("dark-mode", status="rejected")
        r = self.cli("locate", "dark-mode")
        self.assertEqual(r.returncode, 0, r.stderr)
        blocks = self.blocks(r.stdout)
        self.assertEqual(len(blocks), 1)
        block = blocks[0]
        self.assertEqual(block["change"], "dark-mode")
        self.assertEqual(block["root"], os.path.abspath(self.root))
        self.assertEqual(block["dir"], os.path.join(
            ".shipd", "planned", "dark-mode"))
        self.assertEqual(block["status"], "rejected")

    def test_worktree_change_is_located(self):
        wt = self.make_worktree_change("member-a", "member-a", "rejected")
        r = self.cli("locate", "member-a")
        self.assertEqual(r.returncode, 0, r.stderr)
        blocks = self.blocks(r.stdout)
        self.assertEqual(len(blocks), 1)
        block = blocks[0]
        self.assertEqual(block["change"], "member-a")
        self.assertEqual(block["root"], os.path.abspath(wt))
        self.assertEqual(block["dir"], os.path.join(
            ".shipd", "planned", "member-a"))
        self.assertEqual(block["status"], "rejected")

    def test_local_match_precedes_worktree_matches(self):
        self.make_change("both", status="active")
        wt = self.make_worktree_change("member-a", "both", "rejected")
        r = self.cli("locate", "both")
        self.assertEqual(r.returncode, 0, r.stderr)
        blocks = self.blocks(r.stdout)
        self.assertEqual(len(blocks), 2)
        # The invocation root's own block prints first.
        self.assertEqual(blocks[0]["root"], os.path.abspath(self.root))
        self.assertEqual(blocks[0]["status"], "active")
        self.assertEqual(blocks[1]["root"], os.path.abspath(wt))
        self.assertEqual(blocks[1]["status"], "rejected")

    def test_unknown_change_exits_non_zero(self):
        r = self.cli("locate", "no-such-change")
        self.assertNotEqual(r.returncode, 0)
        # The error names what was probed.
        self.assertIn("no-such-change", r.stderr)
        self.assertIn(os.path.abspath(self.root), r.stderr)

    def test_omitted_argument_falls_back_to_selection(self):
        self.make_change("dark-mode", status="active")
        self.cli("use", "dark-mode")
        r = self.cli("locate")
        self.assertEqual(r.returncode, 0, r.stderr)
        blocks = self.blocks(r.stdout)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["change"], "dark-mode")
        self.assertEqual(blocks[0]["status"], "active")

    def test_no_argument_no_selection_errors(self):
        r = self.cli("locate")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no change given and no spec selected", r.stderr)


class RelatedTest(SpecStatusTestBase):
    """`related <term> [<term>...]` ranks the spec library's artifacts by
    case-insensitive term-hit count (spec-status related-verb), printing one
    keyed block per match — ``kind``/``slug``/``score``/``path`` — in
    descending score order, capped at ten blocks with a remainder line, or one
    JSON array with ``--json``.

    ``self.root`` doubles as the workspace root in the wiki cases; the
    no-workspace cases simply omit the declaration, so the wiki surface must
    degrade silently."""

    # -- fixture helpers ---------------------------------------------------

    def make_verified(self, slug, text):
        vdir = os.path.join(self.root, ".shipd", "verified", slug)
        os.makedirs(vdir, exist_ok=True)
        with open(os.path.join(vdir, "spec.md"), "w", encoding="utf-8") as fh:
            fh.write(text)
        return os.path.join(".shipd", "verified", slug, "spec.md")

    def make_planned(self, slug, plan="", tasks=None, delta=None):
        cdir = os.path.join(self.root, ".shipd", "planned", slug)
        os.makedirs(cdir, exist_ok=True)
        with open(os.path.join(cdir, "plan.md"), "w", encoding="utf-8") as fh:
            fh.write(plan)
        if tasks is not None:
            with open(os.path.join(cdir, "tasks.md"), "w",
                      encoding="utf-8") as fh:
                fh.write(tasks)
        if delta is not None:
            sdir = os.path.join(cdir, "specs", "example")
            os.makedirs(sdir, exist_ok=True)
            with open(os.path.join(sdir, "spec.md"), "w",
                      encoding="utf-8") as fh:
                fh.write(delta)
        return os.path.join(".shipd", "planned", slug)

    def make_completed(self, slug, date, plan="", tasks=None, delta=None):
        name = "%s-%s" % (date, slug)
        cdir = os.path.join(self.root, ".shipd", "completed", name)
        os.makedirs(cdir, exist_ok=True)
        with open(os.path.join(cdir, "plan.md"), "w", encoding="utf-8") as fh:
            fh.write(plan)
        if tasks is not None:
            with open(os.path.join(cdir, "tasks.md"), "w",
                      encoding="utf-8") as fh:
                fh.write(tasks)
        if delta is not None:
            sdir = os.path.join(cdir, "specs", "example")
            os.makedirs(sdir, exist_ok=True)
            with open(os.path.join(sdir, "spec.md"), "w",
                      encoding="utf-8") as fh:
                fh.write(delta)
        return os.path.join(".shipd", "completed", name)

    def make_research(self, slug, text):
        rdir = os.path.join(self.root, ".shipd", "research", slug)
        os.makedirs(rdir, exist_ok=True)
        with open(os.path.join(rdir, "report.md"), "w",
                  encoding="utf-8") as fh:
            fh.write(text)
        return os.path.join(".shipd", "research", slug, "report.md")

    def make_docs(self, slug, text):
        ddir = os.path.join(self.root, ".shipd", "docs", slug)
        os.makedirs(ddir, exist_ok=True)
        with open(os.path.join(ddir, "doc.md"), "w", encoding="utf-8") as fh:
            fh.write(text)
        return os.path.join(".shipd", "docs", slug, "doc.md")

    def make_epic(self, slug, text):
        edir = os.path.join(self.root, ".shipd", "epics", slug)
        os.makedirs(edir, exist_ok=True)
        with open(os.path.join(edir, "epic.md"), "w", encoding="utf-8") as fh:
            fh.write(text)
        return os.path.join(".shipd", "epics", slug, "epic.md")

    def make_wiki_page(self, slug, text):
        pages = os.path.join(self.root, ".shipd", "wiki", "wiki")
        os.makedirs(pages, exist_ok=True)
        with open(os.path.join(pages, slug + ".md"), "w",
                  encoding="utf-8") as fh:
            fh.write(text)
        return os.path.join(".shipd", "wiki", "wiki", slug + ".md")

    # -- output parsing ----------------------------------------------------

    def blocks(self, stdout):
        """Split the verb's stdout into a list of {key: value} dicts, one per
        blank-line-separated keyed block (the trailing remainder line, which
        carries no ``key: value`` pairs, is skipped)."""
        result = []
        for chunk in stdout.strip().split("\n\n"):
            block = {}
            for line in chunk.splitlines():
                if ":" in line:
                    key, _, value = line.partition(":")
                    block[key.strip()] = value.strip()
            if block:
                result.append(block)
        return result

    def remainder(self, stdout):
        """The trailing line naming the un-printed matches, or None."""
        lines = [ln for ln in stdout.strip().splitlines() if ln.strip()]
        if lines and ":" not in lines[-1]:
            return lines[-1]
        return None

    # -- ranking -----------------------------------------------------------

    def test_matches_print_ranked_keyed_blocks(self):
        vpath = self.make_verified(
            "reporting",
            "# reporting\n\nThe system SHALL export. Export again.\n"
            "A third export here.\n")
        cpath = self.make_completed(
            "old-work", "2026-08-14",
            plan="# old-work\nStatus: verified\n\n## Idea\nOne export.\n")
        r = self.cli("related", "export")
        self.assertEqual(r.returncode, 0, r.stderr)
        blocks = self.blocks(r.stdout)
        self.assertEqual(len(blocks), 2)
        self.assertEqual(blocks[0]["kind"], "verified")
        self.assertEqual(blocks[0]["slug"], "reporting")
        self.assertEqual(blocks[0]["score"], "3")
        self.assertEqual(blocks[0]["path"], vpath)
        # The completed slug prints with its YYYY-MM-DD- prefix stripped, so it
        # feeds `cat change <slug>` directly.
        self.assertEqual(blocks[1]["kind"], "completed")
        self.assertEqual(blocks[1]["slug"], "old-work")
        self.assertEqual(blocks[1]["score"], "1")
        self.assertEqual(blocks[1]["path"], cpath)

    def test_matching_is_case_insensitive_and_sums_over_terms(self):
        self.make_verified("reporting", "# reporting\n\nEXPORT the Ledger.\n")
        r = self.cli("related", "export", "ledger")
        self.assertEqual(r.returncode, 0, r.stderr)
        blocks = self.blocks(r.stdout)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["score"], "2")

    def test_score_sums_over_a_changes_files(self):
        """A planned change's plan, tasks, and delta specs all count toward the
        one artifact's score."""
        ppath = self.make_planned(
            "dark-mode",
            plan="# dark-mode\n\nAn export.\n",
            tasks="- [ ] 1.1 Wire the export.\n",
            delta="### Requirement: Export\nid: export\n")
        r = self.cli("related", "export")
        self.assertEqual(r.returncode, 0, r.stderr)
        blocks = self.blocks(r.stdout)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["kind"], "planned")
        self.assertEqual(blocks[0]["slug"], "dark-mode")
        self.assertEqual(blocks[0]["score"], "4")
        self.assertEqual(blocks[0]["path"], ppath)

    def test_research_and_epic_surfaces_are_searched(self):
        rpath = self.make_research(
            "payment-apis", "# Payment APIs\n\nExport support is broad [1].\n")
        epath = self.make_epic(
            "reporting-overhaul",
            "# reporting-overhaul\nStatus: draft\n\n## Introduction\n"
            "Export, then export again.\n")
        r = self.cli("related", "export")
        self.assertEqual(r.returncode, 0, r.stderr)
        by_kind = {b["kind"]: b for b in self.blocks(r.stdout)}
        self.assertEqual(sorted(by_kind), ["epic", "research"])
        self.assertEqual(by_kind["epic"]["slug"], "reporting-overhaul")
        self.assertEqual(by_kind["epic"]["score"], "2")
        self.assertEqual(by_kind["epic"]["path"], epath)
        self.assertEqual(by_kind["research"]["slug"], "payment-apis")
        self.assertEqual(by_kind["research"]["score"], "1")
        self.assertEqual(by_kind["research"]["path"], rpath)

    def test_docs_surface_is_searched(self):
        # An installed document is a first-class search surface (spec-status
        # related-verb), printed with kind `docs` and its slug.
        dpath = self.make_docs(
            "payments-strategy",
            "# Payments strategy\n\nWe consolidate payments this quarter.\n")
        r = self.cli("related", "payments")
        self.assertEqual(r.returncode, 0, r.stderr)
        by_kind = {b["kind"]: b for b in self.blocks(r.stdout)}
        self.assertIn("docs", by_kind)
        self.assertEqual(by_kind["docs"]["slug"], "payments-strategy")
        self.assertEqual(by_kind["docs"]["path"], dpath)

    def test_non_matching_artifacts_are_dropped(self):
        self.make_verified("reporting", "# reporting\n\nAn export.\n")
        self.make_verified("auth", "# auth\n\nA login.\n")
        r = self.cli("related", "export")
        self.assertEqual(r.returncode, 0, r.stderr)
        blocks = self.blocks(r.stdout)
        self.assertEqual([b["slug"] for b in blocks], ["reporting"])

    def test_ties_break_by_kind_then_slug(self):
        self.make_verified("zeta", "export\n")
        self.make_verified("alpha", "export\n")
        self.make_epic("omega", "export\n")
        r = self.cli("related", "export")
        self.assertEqual(r.returncode, 0, r.stderr)
        blocks = self.blocks(r.stdout)
        self.assertEqual([(b["kind"], b["slug"]) for b in blocks],
                         [("epic", "omega"), ("verified", "alpha"),
                          ("verified", "zeta")])

    # -- cap ---------------------------------------------------------------

    def test_output_caps_at_ten_with_a_remainder_line(self):
        for n in range(1, 13):
            self.make_verified("cap-%02d" % n, "export\n")
        r = self.cli("related", "export")
        self.assertEqual(r.returncode, 0, r.stderr)
        blocks = self.blocks(r.stdout)
        self.assertEqual(len(blocks), 10)
        self.assertEqual([b["slug"] for b in blocks],
                         ["cap-%02d" % n for n in range(1, 11)])
        line = self.remainder(r.stdout)
        self.assertIsNotNone(line, r.stdout)
        self.assertIn("2", line)
        self.assertIn("more", line)

    def test_no_remainder_line_at_ten_or_fewer(self):
        for n in range(1, 11):
            self.make_verified("cap-%02d" % n, "export\n")
        r = self.cli("related", "export")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.blocks(r.stdout)), 10)
        self.assertIsNone(self.remainder(r.stdout))

    # -- JSON --------------------------------------------------------------

    def test_json_is_one_array_of_objects(self):
        vpath = self.make_verified("reporting", "export export\n")
        cpath = self.make_completed(
            "old-work", "2026-08-14", plan="One export.\n")
        r = self.cli("related", "export", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            json.loads(r.stdout),
            [{"kind": "verified", "slug": "reporting", "score": 2,
              "path": vpath},
             {"kind": "completed", "slug": "old-work", "score": 1,
              "path": cpath}])

    def test_json_caps_at_ten_too(self):
        for n in range(1, 13):
            self.make_verified("cap-%02d" % n, "export\n")
        r = self.cli("related", "export", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = json.loads(r.stdout)
        self.assertEqual([row["slug"] for row in rows],
                         ["cap-%02d" % n for n in range(1, 11)])

    # -- errors and degradation --------------------------------------------

    def test_no_match_is_a_single_error_line(self):
        self.make_verified("reporting", "An export.\n")
        r = self.cli("related", "zzz-no-such-term")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "")
        lines = [ln for ln in r.stderr.strip().splitlines() if ln.strip()]
        self.assertEqual(len(lines), 1, r.stderr)
        self.assertTrue(lines[0].startswith("Error:"), lines[0])
        self.assertIn("zzz-no-such-term", lines[0])

    def test_no_match_in_json_mode_still_errors(self):
        r = self.cli("related", "zzz-no-such-term", "--json")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "")
        self.assertIn("Error:", r.stderr)

    def test_at_least_one_term_is_required(self):
        r = self.cli("related")
        self.assertEqual(r.returncode, 2)

    def test_absent_workspace_skips_the_wiki_silently(self):
        """No workspace is discoverable from the temp root, so the wiki surface
        is skipped without an error and every other surface still prints."""
        self.make_verified("reporting", "An export.\n")
        r = self.cli("related", "export")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stderr, "")
        self.assertNotIn("workspace", r.stdout.lower())
        self.assertEqual([b["slug"] for b in self.blocks(r.stdout)],
                         ["reporting"])

    def test_wiki_pages_match_when_a_workspace_resolves(self):
        self.declare_workspace()
        wpath = self.make_wiki_page(
            "export-conventions", "# Export conventions\n\nExport nightly.\n")
        r = self.cli("related", "export")
        self.assertEqual(r.returncode, 0, r.stderr)
        blocks = self.blocks(r.stdout)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["kind"], "wiki")
        self.assertEqual(blocks[0]["slug"], "export-conventions")
        self.assertEqual(blocks[0]["score"], "2")
        self.assertEqual(blocks[0]["path"], wpath)

    def test_missing_corpus_directories_are_skipped(self):
        """An empty content directory — no verified/, planned/, completed/,
        research/, or epics/ — is a clean no-match, not a crash."""
        os.makedirs(os.path.join(self.root, ".shipd"), exist_ok=True)
        r = self.cli("related", "export")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Error:", r.stderr)


class RelatedWorktreeCorpusTest(RelatedTest):
    """``related``'s corpus spans the invocation root's own universe — the root
    first, then each ``.worktrees/<name>`` in sorted name order — deduped by
    ``(kind, slug)`` with the root winning (spec-status related-verb).

    Written test-first; expected to FAIL until the candidate walk lands in
    ``_related_corpus`` (task 2.2)."""

    def make_worktree_epic(self, worktree, slug, text):
        edir = os.path.join(
            self.root, ".worktrees", worktree, ".shipd", "epics", slug)
        os.makedirs(edir, exist_ok=True)
        with open(os.path.join(edir, "epic.md"), "w", encoding="utf-8") as fh:
            fh.write(text)
        return os.path.join(
            ".worktrees", worktree, ".shipd", "epics", slug, "epic.md")

    def test_worktree_hosted_epic_is_searched(self):
        epath = self.make_worktree_epic(
            "epic-wt", "reporting-overhaul",
            "# reporting-overhaul\nStatus: active\n\n## Introduction\n\n"
            "One export here.\n")
        r = self.cli("related", "export")
        self.assertEqual(r.returncode, 0, r.stderr)
        blocks = self.blocks(r.stdout)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["kind"], "epic")
        self.assertEqual(blocks[0]["slug"], "reporting-overhaul")
        self.assertEqual(blocks[0]["path"], epath)

    def test_contested_slug_dedupes_root_first(self):
        epath = self.make_epic(
            "reporting-overhaul",
            "# reporting-overhaul\nStatus: active\n\n## Introduction\n\n"
            "Root export, export again.\n")
        self.make_worktree_epic(
            "epic-wt", "reporting-overhaul",
            "# reporting-overhaul\nStatus: draft\n\n## Introduction\n\n"
            "One export.\n")
        r = self.cli("related", "export")
        self.assertEqual(r.returncode, 0, r.stderr)
        blocks = self.blocks(r.stdout)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["path"], epath)
        # The invocation root's copy is the one scored: two hits, not one.
        self.assertEqual(blocks[0]["score"], "2")


class SearchTest(SpecStatusTestBase):
    """``search <term> [<term>...]`` ranks a superset of ``related``'s corpus
    (spec-status search-verb): every surface ``related`` searches, plus the
    workspace's initiative briefs (kind ``initiative``) and the invocation
    root's git-tracked files (kind ``code``).

    The output contract is ``related``'s own — keyed blocks in descending
    score order, a ten-block cap with a remainder line, ``--json``, and a
    single ``Error:`` line on no match — so the block parsers and the
    verified-spec fixture are borrowed from :class:`RelatedTest` rather than
    restated, keeping the two verbs' expectations literally the same code."""

    make_verified = RelatedTest.make_verified
    blocks = RelatedTest.blocks
    remainder = RelatedTest.remainder

    # -- fixture helpers ---------------------------------------------------

    def write_text(self, relpath, text):
        """Write a text file at ``relpath`` under the root, creating parents."""
        path = os.path.join(self.root, relpath)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return relpath

    def write_bytes(self, relpath, data):
        """Write raw bytes at ``relpath`` under the root — the binary-sniff
        fixture, whose NUL byte must keep the file out of the code surface."""
        path = os.path.join(self.root, relpath)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data)
        return relpath

    def make_initiative(self, slug, text):
        return self.write_text(
            os.path.join(".shipd", "initiatives", slug, "brief.md"), text)

    def make_prd(self, slug, text):
        return self.write_text(
            os.path.join(".shipd", "prds", slug, "prd.md"), text)

    def git(self, *args):
        subprocess.run(["git", "-C", self.root, *args],
                       capture_output=True, text=True, check=True)

    def track_all(self):
        """Turn the temp root into a git repo whose files are all tracked, so
        ``git ls-files`` enumerates exactly the fixtures written so far."""
        subprocess.run(["git", "init", "-q", self.root],
                       capture_output=True, text=True, check=True)
        self.git("config", "user.email", "test@example.com")
        self.git("config", "user.name", "Test")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "baseline")

    # -- the code surface --------------------------------------------------

    def test_tracked_code_files_are_searched(self):
        rel = self.write_text(os.path.join("src", "report.py"),
                              "def export():\n    return 'export'\n")
        self.track_all()
        r = self.cli("search", "export")
        self.assertEqual(r.returncode, 0, r.stderr)
        blocks = self.blocks(r.stdout)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["kind"], "code")
        self.assertEqual(blocks[0]["slug"], rel)
        self.assertEqual(blocks[0]["score"], "2")
        self.assertEqual(blocks[0]["path"], rel)

    def test_content_directory_files_are_not_code_records(self):
        """A tracked file under the resolved content directory is already an
        artifact record, so it never doubles as a ``code`` one."""
        vpath = self.make_verified("reporting", "# reporting\n\nAn export.\n")
        self.track_all()
        r = self.cli("search", "export")
        self.assertEqual(r.returncode, 0, r.stderr)
        blocks = self.blocks(r.stdout)
        self.assertEqual([b["kind"] for b in blocks], ["verified"])
        self.assertEqual(blocks[0]["path"], vpath)

    def test_binary_files_are_skipped(self):
        self.write_bytes(os.path.join("assets", "blob.bin"),
                         b"export\x00export")
        self.track_all()
        r = self.cli("search", "export")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "")
        self.assertIn("Error:", r.stderr)

    # -- the initiative surface --------------------------------------------

    def test_initiative_briefs_are_searched(self):
        self.declare_workspace()
        ipath = self.make_initiative(
            "faster-onboarding",
            "# faster-onboarding\nStatus: active\n\nOnboarding is slow.\n")
        r = self.cli("search", "onboarding")
        self.assertEqual(r.returncode, 0, r.stderr)
        blocks = self.blocks(r.stdout)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["kind"], "initiative")
        self.assertEqual(blocks[0]["slug"], "faster-onboarding")
        self.assertEqual(blocks[0]["score"], "2")
        self.assertEqual(blocks[0]["path"], ipath)

    # -- the PRD surface ---------------------------------------------------

    def test_prds_are_searched(self):
        self.declare_workspace()
        ppath = self.make_prd(
            "mobile-push",
            "# mobile-push\nStatus: draft\nTemplate: basic\n\n"
            "## Problem\n\nNo push yet.\n")
        r = self.cli("search", "push")
        self.assertEqual(r.returncode, 0, r.stderr)
        blocks = self.blocks(r.stdout)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["kind"], "prd")
        self.assertEqual(blocks[0]["slug"], "mobile-push")
        self.assertEqual(blocks[0]["score"], "2")
        self.assertEqual(blocks[0]["path"], ppath)

    def test_absent_prd_surface_degrades_silently(self):
        """A root the PRD surface cannot resolve — no workspace declared and
        no ``prds/`` directory — still searches every other surface, with no
        error of its own."""
        vpath = self.make_verified("reporting", "# reporting\n\nA push.\n")
        r = self.cli("search", "push")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stderr, "")
        blocks = self.blocks(r.stdout)
        self.assertEqual([b["kind"] for b in blocks], ["verified"])
        self.assertEqual(blocks[0]["path"], vpath)

    # -- ranking across surfaces -------------------------------------------

    def test_spec_and_code_matches_rank_together(self):
        vpath = self.make_verified("reporting", "# reporting\n\nAn export.\n")
        rel = self.write_text(os.path.join("src", "report.py"),
                              "export\nexport\nexport\n")
        self.track_all()
        r = self.cli("search", "export")
        self.assertEqual(r.returncode, 0, r.stderr)
        blocks = self.blocks(r.stdout)
        self.assertEqual([(b["kind"], b["score"]) for b in blocks],
                         [("code", "3"), ("verified", "1")])
        self.assertEqual(blocks[0]["path"], rel)
        self.assertEqual(blocks[1]["path"], vpath)

    def test_non_git_root_degrades_to_the_other_surfaces(self):
        vpath = self.make_verified("reporting", "# reporting\n\nAn export.\n")
        r = self.cli("search", "export")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stderr, "")
        blocks = self.blocks(r.stdout)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["kind"], "verified")
        self.assertEqual(blocks[0]["path"], vpath)

    # -- output contract ---------------------------------------------------

    def test_json_is_one_array_of_objects(self):
        rel = self.write_text(os.path.join("src", "report.py"), "export\n")
        self.track_all()
        r = self.cli("search", "export", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            json.loads(r.stdout),
            [{"kind": "code", "slug": rel, "score": 1, "path": rel}])

    def test_output_caps_at_ten_with_a_remainder_line(self):
        for n in range(1, 13):
            self.make_verified("cap-%02d" % n, "export\n")
        r = self.cli("search", "export")
        self.assertEqual(r.returncode, 0, r.stderr)
        blocks = self.blocks(r.stdout)
        self.assertEqual(len(blocks), 10)
        self.assertEqual([b["slug"] for b in blocks],
                         ["cap-%02d" % n for n in range(1, 11)])
        line = self.remainder(r.stdout)
        self.assertIsNotNone(line, r.stdout)
        self.assertIn("2", line)
        self.assertIn("more", line)

    def test_no_match_is_a_single_error_line(self):
        self.make_verified("reporting", "An export.\n")
        self.write_text(os.path.join("src", "report.py"), "export\n")
        self.track_all()
        r = self.cli("search", "zzz-no-such-term")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "")
        lines = [ln for ln in r.stderr.strip().splitlines() if ln.strip()]
        self.assertEqual(len(lines), 1, r.stderr)
        self.assertTrue(lines[0].startswith("Error:"), lines[0])
        self.assertIn("zzz-no-such-term", lines[0])


class PrdShowTest(SpecStatusTestBase):
    """``prd-show [slug]`` — the PRD inspection verb (shipd-prd
    prd-show-verb). With a slug it prints the PRD's report (status, template
    tier, optional initiative, resolved path, citing epics); bare it lists the
    workspace chain's PRD roster. Both accept ``--json``.

    Driven as a black box through the CLI against temp workspaces, exactly as
    :class:`CatTest` drives the mediated reads."""

    # -- fixture helpers ---------------------------------------------------

    def make_prd_at(self, root, slug, status="draft", template="standard",
                    initiative=None, body="\n## Problem\n\nUsers wait.\n"):
        """Write ``<root>/.shipd/prds/<slug>/prd.md`` with a PRD header."""
        pdir = os.path.join(root, ".shipd", "prds", slug)
        os.makedirs(pdir, exist_ok=True)
        header = "# %s\nStatus: %s\nTemplate: %s\n" % (slug, status, template)
        if initiative is not None:
            header += "Initiative: %s\n" % initiative
        path = os.path.join(pdir, "prd.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(header + body)
        return path

    def make_epic_at(self, root, slug, status="active", prd=None):
        """Write ``<root>/.shipd/epics/<slug>/epic.md``, optionally citing a
        PRD through the header's ``PRD:`` metadata line."""
        edir = os.path.join(root, ".shipd", "epics", slug)
        os.makedirs(edir, exist_ok=True)
        header = "# %s\nStatus: %s\n" % (slug, status)
        if prd is not None:
            header += "PRD: %s\n" % prd
        path = os.path.join(edir, "epic.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(header + "\n## Introduction\n\nWhy.\n\n## Changes\n")
        return path

    def worktree(self, name):
        """Create ``<root>/.worktrees/<name>`` and return it — a second
        candidate root of the invocation root's own universe."""
        wt = os.path.join(self.root, ".worktrees", name)
        os.makedirs(wt, exist_ok=True)
        return wt

    def field(self, stdout, key):
        """The value of the first ``<key>: <value>`` report line."""
        for line in stdout.splitlines():
            if line.startswith(key + ": "):
                return line[len(key) + 2:]
        return None

    def cited(self, stdout):
        """Every ``cited-by:`` line's value, in report order."""
        return [line[len("cited-by: "):] for line in stdout.splitlines()
                if line.startswith("cited-by: ")]

    # -- the slugged report -------------------------------------------------

    def test_report_prints_status_template_and_path(self):
        self.declare_workspace()
        self.make_prd_at(self.root, "mobile-push", status="approved",
                         template="comprehensive")
        r = self.cli("prd-show", "mobile-push")
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(lines[0], "mobile-push: approved")
        self.assertEqual(self.field(r.stdout, "Template"), "comprehensive")
        self.assertEqual(
            self.field(r.stdout, "path"),
            os.path.join(".shipd", "prds", "mobile-push", "prd.md"))

    def test_report_carries_the_initiative_line_only_when_present(self):
        self.declare_workspace()
        self.make_prd_at(self.root, "mobile-push", initiative="q3-growth")
        self.make_prd_at(self.root, "web-push")
        with_init = self.cli("prd-show", "mobile-push")
        self.assertEqual(with_init.returncode, 0, with_init.stderr)
        self.assertEqual(self.field(with_init.stdout, "Initiative"),
                         "q3-growth")
        without = self.cli("prd-show", "web-push")
        self.assertEqual(without.returncode, 0, without.stderr)
        self.assertIsNone(self.field(without.stdout, "Initiative"))

    def test_report_names_a_worktree_hosted_citing_epic(self):
        """The reverse lookup spans the invocation root's universe — the root
        and its worktrees — so an epic authored in a worktree still cites."""
        self.declare_workspace()
        self.make_prd_at(self.root, "mobile-push")
        wt = self.worktree("reporting")
        self.make_epic_at(wt, "reporting-overhaul", status="active",
                          prd="mobile-push")
        r = self.cli("prd-show", "mobile-push")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.cited(r.stdout),
                         ["reporting-overhaul (active)"])

    def test_report_lists_citing_epics_sorted_and_deduped_root_first(self):
        self.declare_workspace()
        self.make_prd_at(self.root, "mobile-push")
        self.make_epic_at(self.root, "zeta-epic", status="draft",
                          prd="mobile-push")
        self.make_epic_at(self.root, "alpha-epic", status="complete",
                          prd="mobile-push")
        # The same slug in a worktree is the root copy's shadow, not a
        # second row, and an epic citing another PRD never appears.
        wt = self.worktree("dup")
        self.make_epic_at(wt, "alpha-epic", status="ready", prd="mobile-push")
        self.make_epic_at(wt, "other-epic", status="active", prd="web-push")
        r = self.cli("prd-show", "mobile-push")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.cited(r.stdout),
                         ["alpha-epic (complete)", "zeta-epic (draft)"])

    def test_uncited_prd_reports_none(self):
        self.declare_workspace()
        self.make_prd_at(self.root, "mobile-push")
        self.make_epic_at(self.root, "reporting-overhaul", status="active")
        r = self.cli("prd-show", "mobile-push")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.cited(r.stdout), ["none"])

    def test_unknown_slug_errors_naming_the_expected_path(self):
        self.declare_workspace()
        r = self.cli("prd-show", "no-such-prd")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no-such-prd", r.stderr)
        self.assertIn(
            os.path.join(self.root, ".shipd", "prds", "no-such-prd", "prd.md"),
            r.stderr)

    def test_no_workspace_is_an_error(self):
        # No `.shipd-config.json` declaring `workspace` anywhere above the
        # temp root, so the PRD store cannot resolve at all.
        r = self.cli("prd-show", "mobile-push")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no workspace found", r.stderr)

    def test_bare_no_workspace_is_an_error(self):
        r = self.cli("prd-show")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no workspace found", r.stderr)

    # -- the bare roster ----------------------------------------------------

    def test_bare_roster_lists_every_prd_sorted(self):
        self.declare_workspace()
        self.make_prd_at(self.root, "web-push", status="approved",
                         template="basic")
        self.make_prd_at(self.root, "mobile-push", status="draft",
                         template="standard")
        r = self.cli("prd-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            [ln for ln in r.stdout.splitlines() if ln.strip()],
            ["mobile-push: draft (standard)", "web-push: approved (basic)"])

    def test_bare_roster_inner_chain_member_shadows_the_outer_copy(self):
        """Two chain members holding the same slug print one row — the
        nearest member's, matching ``resolve_prd``'s shadowing."""
        self.declare_workspace()
        self.make_prd_at(self.root, "mobile-push", status="draft",
                         template="basic")
        self.make_prd_at(self.root, "outer-only", status="approved",
                         template="basic")
        inner = os.path.join(self.root, "nested")
        os.makedirs(inner, exist_ok=True)
        self.declare_workspace(root=inner)
        self.make_prd_at(inner, "mobile-push", status="approved",
                         template="comprehensive")
        repo = os.path.join(inner, "repo")
        os.makedirs(repo, exist_ok=True)
        r = subprocess.run(
            ["python3", SCRIPT, "--root", repo, "prd-show"],
            capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            [ln for ln in r.stdout.splitlines() if ln.strip()],
            ["mobile-push: approved (comprehensive)",
             "outer-only: approved (basic)"])

    def test_empty_store_reports_no_prds_and_exits_zero(self):
        self.declare_workspace()
        r = self.cli("prd-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("no PRDs", r.stdout)
        self.assertIn(os.path.join(self.root, ".shipd", "prds"), r.stdout)

    def test_unparseable_header_renders_as_question_marks(self):
        self.declare_workspace()
        pdir = os.path.join(self.root, ".shipd", "prds", "broken")
        os.makedirs(pdir)
        with open(os.path.join(pdir, "prd.md"), "w", encoding="utf-8") as fh:
            fh.write("nothing resembling a header\n")
        r = self.cli("prd-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("broken: ? (?)", r.stdout)

    # -- JSON ---------------------------------------------------------------

    def test_json_report_shape(self):
        self.declare_workspace()
        self.make_prd_at(self.root, "mobile-push", status="approved",
                         template="basic", initiative="q3-growth")
        self.make_epic_at(self.root, "reporting-overhaul", status="active",
                          prd="mobile-push")
        r = self.cli("prd-show", "mobile-push", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            json.loads(r.stdout),
            {"slug": "mobile-push", "status": "approved", "template": "basic",
             "initiative": "q3-growth",
             "path": os.path.join(".shipd", "prds", "mobile-push", "prd.md"),
             "cited_by": [{"slug": "reporting-overhaul",
                           "status": "active"}]})

    def test_json_report_carries_null_initiative_and_empty_citations(self):
        self.declare_workspace()
        self.make_prd_at(self.root, "mobile-push")
        r = self.cli("prd-show", "mobile-push", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertIsNone(data["initiative"])
        self.assertEqual(data["cited_by"], [])

    def test_json_roster_shape(self):
        self.declare_workspace()
        self.make_prd_at(self.root, "web-push", status="approved",
                         template="basic")
        self.make_prd_at(self.root, "mobile-push", status="draft",
                         template="standard")
        r = self.cli("prd-show", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            json.loads(r.stdout),
            [{"slug": "mobile-push", "status": "draft",
              "template": "standard"},
             {"slug": "web-push", "status": "approved", "template": "basic"}])


class ListRowsTest(SpecStatusTestBase):
    """``spec_status.list_rows`` — the shared discovery seam ``shipd list``
    renders (shipd-cli cli-list). Called in-process: the rows, not their
    rendering, are what this covers.

    Written test-first; expected to FAIL until the seam lands in
    ``spec_status.py`` (task 3.2)."""

    def make_epic_at(self, root, slug, status="ready"):
        edir = os.path.join(root, ".shipd", "epics", slug)
        os.makedirs(edir, exist_ok=True)
        with open(os.path.join(edir, "epic.md"), "w", encoding="utf-8") as fh:
            fh.write("# %s\nStatus: %s\n\n## Changes\n" % (slug, status))

    def make_verified(self, root, slug):
        vdir = os.path.join(root, ".shipd", "verified", slug)
        os.makedirs(vdir, exist_ok=True)
        with open(os.path.join(vdir, "spec.md"), "w", encoding="utf-8") as fh:
            fh.write("# %s\n" % slug)

    def worktree(self, name):
        wt = os.path.join(self.root, ".worktrees", name)
        os.makedirs(wt, exist_ok=True)
        return wt

    # -- epics -------------------------------------------------------------

    def test_epic_rows_carry_location_status_and_project(self):
        self.make_epic_at(self.root, "alpha", status="active")
        self.assertEqual(
            ss.list_rows(self.root, "epics", False),
            [{"name": "alpha", "location": "root", "project": None,
              "status": "active"}])

    def test_worktree_hosted_epic_is_a_row(self):
        self.make_epic_at(self.worktree("wt"), "alpha", status="draft")
        self.assertEqual(
            ss.list_rows(self.root, "epics", False),
            [{"name": "alpha", "location": "worktree:wt", "project": None,
              "status": "draft"}])

    def test_contested_epic_slug_appears_once_root_winning(self):
        self.make_epic_at(self.root, "alpha", status="active")
        self.make_epic_at(self.worktree("wt"), "alpha", status="draft")
        rows = ss.list_rows(self.root, "epics", False)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["location"], "root")
        self.assertEqual(rows[0]["status"], "active")

    def test_epic_without_a_valid_status_has_no_status_value(self):
        self.make_epic_at(self.root, "alpha", status="nonsense")
        self.assertIsNone(ss.list_rows(self.root, "epics", False)[0]["status"])

    # -- verified ----------------------------------------------------------

    def test_verified_rows_have_no_status(self):
        self.make_verified(self.root, "spec-io")
        self.make_verified(self.root, "shipd-cli")
        self.assertEqual(
            ss.list_rows(self.root, "verified", False),
            [{"name": "shipd-cli", "location": "root", "project": None,
              "status": None},
             {"name": "spec-io", "location": "root", "project": None,
              "status": None}])

    def test_verified_spans_the_worktrees_root_first(self):
        self.make_verified(self.root, "spec-io")
        self.make_verified(self.worktree("wt"), "spec-io")
        self.make_verified(self.worktree("wt"), "shipd-cli")
        self.assertEqual(
            [(row["name"], row["location"])
             for row in ss.list_rows(self.root, "verified", False)],
            [("spec-io", "root"), ("shipd-cli", "worktree:wt")])

    def test_unreadable_candidate_config_is_skipped(self):
        self.make_verified(self.root, "spec-io")
        broken = self.worktree("broken")
        with open(os.path.join(broken, ".shipd-config.json"), "w",
                  encoding="utf-8") as fh:
            fh.write("{not valid json")
        self.assertEqual(
            [row["name"] for row in ss.list_rows(self.root, "verified", False)],
            ["spec-io"])

    # -- docs ---------------------------------------------------------------

    def make_docs(self, root, slug):
        ddir = os.path.join(root, ".shipd", "docs", slug)
        os.makedirs(ddir, exist_ok=True)
        with open(os.path.join(ddir, "doc.md"), "w", encoding="utf-8") as fh:
            fh.write("# %s\n" % slug)

    def test_docs_rows_have_no_status(self):
        self.make_docs(self.root, "payments-strategy")
        self.make_docs(self.root, "board-minutes")
        self.assertEqual(
            ss.list_rows(self.root, "docs", False),
            [{"name": "board-minutes", "location": "root", "project": None,
              "status": None},
             {"name": "payments-strategy", "location": "root",
              "project": None, "status": None}])

    def test_docs_span_the_worktrees_root_first(self):
        self.make_docs(self.root, "payments-strategy")
        self.make_docs(self.worktree("wt"), "payments-strategy")
        self.make_docs(self.worktree("wt"), "board-minutes")
        self.assertEqual(
            [(row["name"], row["location"])
             for row in ss.list_rows(self.root, "docs", False)],
            [("payments-strategy", "root"), ("board-minutes", "worktree:wt")])

    # -- changes and guards ------------------------------------------------

    def test_changes_dedupe_worktree_winning(self):
        self.make_change("foo", status="active")
        wt = self.worktree("foo")
        cdir = os.path.join(wt, ".shipd", "planned", "foo")
        os.makedirs(cdir)
        with open(os.path.join(cdir, "plan.md"), "w", encoding="utf-8") as fh:
            fh.write("# foo\nStatus: ready\n")
        rows = ss.list_rows(self.root, "changes", False)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["location"], "worktree:foo")
        self.assertEqual(rows[0]["status"], "ready")

    def test_archived_rows_only_under_include_archived(self):
        adir = os.path.join(
            self.root, ".shipd", "completed", "2026-08-14-old")
        os.makedirs(adir)
        with open(os.path.join(adir, "plan.md"), "w", encoding="utf-8") as fh:
            fh.write("# old\nStatus: verified\n")
        self.assertEqual(ss.list_rows(self.root, "changes", False), [])
        self.assertEqual(
            ss.list_rows(self.root, "changes", False, include_archived=True),
            [{"name": "old", "location": "root", "project": None,
              "status": "archived"}])

    def test_unknown_kind_raises(self):
        with self.assertRaises(ss.StatusError):
            ss.list_rows(self.root, "nonsense", False)

    # -- workspace spanning ------------------------------------------------

    def test_spanning_adds_a_declared_project_universe(self):
        """At a workspace-level invocation the listing additionally spans each
        declared project repo, its rows carrying that project's slug; without
        spanning, only the invocation root's own universe is listed."""
        self.declare_workspace({"projects": {
            "beta": {"repos": [{"path": "beta"}]}}})
        repo = os.path.join(self.root, "beta")
        os.makedirs(os.path.join(repo, ".shipd"))
        self.make_epic_at(self.root, "alpha", status="active")
        self.make_epic_at(repo, "gamma", status="ready")
        self.assertEqual(
            [(row["name"], row["location"], row["project"])
             for row in ss.list_rows(self.root, "epics", True)],
            [("alpha", "root", None), ("gamma", "root", "beta")])
        self.assertEqual(
            [row["name"] for row in ss.list_rows(self.root, "epics", False)],
            ["alpha"])


class WorkspaceSyncTest(SpecStatusTestBase):
    """The ``workspace-sync`` verb (spec-status workspace-sync-verb): keyed
    member blocks plus a gitignore section, ``--json`` records, opt-in
    ``--write-gitignore``, and registry/clone_sources gating. ``self.root``
    doubles as the workspace root; member git repos and candidate sources live
    under it in tempdirs — never a real remote, never the network."""

    MEMBERS_BEGIN = "# >>> shipd-workspace members"
    MEMBERS_END = "# <<< shipd-workspace members"

    def _write_ws(self, registry, extra=None):
        data = dict(extra or {})
        data["workspace"] = registry
        with open(os.path.join(self.root, ".shipd-config.json"), "w",
                  encoding="utf-8") as fh:
            json.dump(data, fh)

    def _git_repo(self, path, url):
        os.makedirs(path, exist_ok=True)
        subprocess.run(["git", "init", "-q", path],
                       capture_output=True, text=True, check=True)
        subprocess.run(["git", "-C", path, "remote", "add", "origin", url],
                       capture_output=True, text=True, check=True)

    def test_plan_prints_blocks_and_exits_zero_with_drift_and_unmaterializable(self):
        # One present git member whose origin drifts, one path-only absent
        # member that is unmaterializable — both are informational, exit 0.
        self._git_repo(os.path.join(self.root, "backend"),
                       "https://example.invalid/OTHER.git")
        self._write_ws({"projects": {"alpha": {"repos": [
            {"path": "backend", "url": "https://example.invalid/backend.git"},
            "docs"]}}})
        r = self.cli("workspace-sync")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout
        self.assertIn("member: alpha", out)
        self.assertIn("path: backend", out)
        self.assertIn("path: docs", out)
        self.assertIn("drift:", out)
        self.assertIn("unmaterializable", out)
        self.assertIn("gitignore:", out)

    def test_json_lines_parse_as_objects_with_kind(self):
        self._git_repo(os.path.join(self.root, "backend"),
                       "https://example.invalid/backend.git")
        self._write_ws({"projects": {"alpha": {"repos": [
            {"path": "backend", "url": "https://example.invalid/backend.git"},
            {"path": "web", "url": "https://example.invalid/web.git"}]}}})
        r = self.cli("workspace-sync", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = [ln for ln in r.stdout.splitlines() if ln.strip()]
        self.assertTrue(lines)
        kinds = []
        for ln in lines:
            obj = json.loads(ln)
            self.assertIn("kind", obj)
            kinds.append(obj["kind"])
        self.assertIn("member", kinds)
        self.assertIn("gitignore", kinds)

    def test_write_gitignore_is_opt_in_and_scoped(self):
        self._write_ws({"projects": {"alpha": {"repos": [
            {"path": "backend", "url": "https://example.invalid/backend.git"}]}}})
        gi_path = os.path.join(self.root, ".gitignore")
        original = ("# my own ignores\nnode_modules/\n\n%s\n%s\n"
                    % (self.MEMBERS_BEGIN, self.MEMBERS_END))
        with open(gi_path, "w", encoding="utf-8") as fh:
            fh.write(original)

        # Flagless run writes nothing.
        r = self.cli("workspace-sync")
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(gi_path, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), original)

        # --write-gitignore rewrites only the marked block.
        r = self.cli("workspace-sync", "--write-gitignore")
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(gi_path, encoding="utf-8") as fh:
            updated = fh.read()
        self.assertIn("backend", updated)
        # Content outside the markers is byte-identical.
        head = updated.split(self.MEMBERS_BEGIN)[0]
        self.assertEqual(head, original.split(self.MEMBERS_BEGIN)[0])
        tail = updated.split(self.MEMBERS_END)[1]
        self.assertEqual(tail, original.split(self.MEMBERS_END)[1])

    def test_malformed_registry_gates_the_verb(self):
        self._write_ws({"projects": {"alpha": {"repos": "not-a-list"}}})
        r = self.cli("workspace-sync")
        self.assertNotEqual(r.returncode, 0)
        combined = r.stdout + r.stderr
        self.assertIn("alpha", combined)       # the validation finding

    def test_malformed_clone_sources_errors_naming_key(self):
        self._write_ws(
            {"projects": {"alpha": {"repos": [
                {"path": "backend", "url": "https://example.invalid/x.git"}]}}},
            extra={"clone_sources": "/not/a/list"})
        r = self.cli("workspace-sync")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("clone_sources", r.stdout + r.stderr)

    def test_no_workspace_errors(self):
        r = self.cli("workspace-sync")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no workspace", r.stderr.lower())


class WorkspaceMapTest(SpecStatusTestBase):
    """The ``workspace-map`` verb — list/set/remove (shipd-workspace
    workspace-map-verbs): the engine-owned writer for the machine-local member
    map, so the file is never hand-authored. ``self.root`` doubles as the
    workspace root; mapped checkouts live in ``self.outside`` so they genuinely
    lie outside it."""

    MEMBERS_BEGIN = "# >>> shipd-workspace members"
    MEMBERS_END = "# <<< shipd-workspace members"
    MAP_FILENAME = ".shipd-workspace.local.json"

    def setUp(self):
        super().setUp()
        self.outside = tempfile.mkdtemp(prefix="spec-status-outside-")
        self.addCleanup(shutil.rmtree, self.outside, True)

    def declare_members(self, *paths):
        """Declare one project whose repos are ``paths``."""
        self.declare_workspace(
            {"projects": {"alpha": {"repos": list(paths)}}})

    def checkout(self, name, create=True):
        path = os.path.join(self.outside, name)
        if create:
            os.makedirs(path, exist_ok=True)
        return path

    def map_path(self):
        return os.path.join(self.root, self.MAP_FILENAME)

    def read_map_file(self):
        with open(self.map_path(), encoding="utf-8") as fh:
            return json.load(fh)

    def write_raw_map(self, payload):
        with open(self.map_path(), "w", encoding="utf-8") as fh:
            fh.write(payload)

    def gitignore(self):
        path = os.path.join(self.root, ".gitignore")
        if not os.path.isfile(path):
            return None
        with open(path, encoding="utf-8") as fh:
            return fh.read()

    # -- list --------------------------------------------------------------

    def test_bare_form_lists_stored_value_and_resolved_destination(self):
        target = self.checkout("shipd")
        self.declare_members("shipd")
        self.write_raw_map(json.dumps({"repos": {"shipd": target}}))
        r = self.cli("workspace-map")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("shipd -> %s (%s)" % (target, target), r.stdout)

    def test_bare_form_resolves_a_relative_value(self):
        self.declare_members("shipd")
        self.write_raw_map(json.dumps({"repos": {"shipd": "../checkout"}}))
        r = self.cli("workspace-map")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("shipd -> ../checkout (", r.stdout)
        self.assertIn(
            os.path.normpath(os.path.join(self.root, "..", "checkout")),
            r.stdout)

    def test_bare_form_notes_an_unknown_map_key(self):
        self.declare_members("shipd")
        self.write_raw_map(json.dumps(
            {"repos": {"gone-member": self.checkout("gone-member")}}))
        r = self.cli("workspace-map")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("note", r.stdout)
        self.assertIn("gone-member", r.stdout)

    def test_bare_form_on_an_empty_map_exits_zero(self):
        self.declare_members("shipd")
        r = self.cli("workspace-map")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_bare_form_fails_on_a_malformed_map_naming_the_file(self):
        self.declare_members("shipd")
        self.write_raw_map(json.dumps({"repos": []}))
        r = self.cli("workspace-map")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(self.MAP_FILENAME, r.stderr)

    # -- set ---------------------------------------------------------------

    def test_set_writes_the_value_verbatim_and_ignores_the_map_file(self):
        self.declare_members("shipd")
        r = self.cli("workspace-map", "set", "shipd", "~/projects/shipd")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.read_map_file()["repos"],
                         {"shipd": "~/projects/shipd"})
        body = self.gitignore()
        self.assertIsNotNone(body)
        self.assertIn(self.MAP_FILENAME, body)

    def test_set_ignore_line_lands_outside_the_marked_member_block(self):
        self.declare_members("shipd")
        gi_path = os.path.join(self.root, ".gitignore")
        with open(gi_path, "w", encoding="utf-8") as fh:
            fh.write("node_modules/\n\n%s\nshipd\n%s\n"
                     % (self.MEMBERS_BEGIN, self.MEMBERS_END))
        r = self.cli("workspace-map", "set", "shipd",
                     self.checkout("shipd"))
        self.assertEqual(r.returncode, 0, r.stderr)
        body = self.gitignore()
        block = body.split(self.MEMBERS_BEGIN)[1].split(self.MEMBERS_END)[0]
        self.assertNotIn(self.MAP_FILENAME, block)
        self.assertIn(self.MAP_FILENAME, body)

    def test_set_is_idempotent_about_the_ignore_line(self):
        self.declare_members("shipd", "web")
        self.cli("workspace-map", "set", "shipd", self.checkout("shipd"))
        first = self.gitignore()
        r = self.cli("workspace-map", "set", "web", self.checkout("web"))
        self.assertEqual(r.returncode, 0, r.stderr)
        second = self.gitignore()
        self.assertEqual(second, first)
        self.assertEqual(second.count(self.MAP_FILENAME), 1)

    def test_set_preserves_foreign_top_level_keys(self):
        self.declare_members("shipd")
        self.write_raw_map(json.dumps({"workspace_root": "/elsewhere/ws"}))
        r = self.cli("workspace-map", "set", "shipd", self.checkout("shipd"))
        self.assertEqual(r.returncode, 0, r.stderr)
        data = self.read_map_file()
        self.assertEqual(data["workspace_root"], "/elsewhere/ws")
        self.assertIn("shipd", data["repos"])

    def test_set_replaces_only_the_named_entry(self):
        self.declare_members("shipd", "web")
        self.cli("workspace-map", "set", "shipd", "/old/shipd")
        self.cli("workspace-map", "set", "web", "/checkout/web")
        r = self.cli("workspace-map", "set", "shipd", "/new/shipd")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.read_map_file()["repos"],
                         {"shipd": "/new/shipd", "web": "/checkout/web"})

    def test_set_refuses_an_undeclared_member_path_and_writes_nothing(self):
        self.declare_members("shipd")
        r = self.cli("workspace-map", "set", "web", "../web")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("shipd", r.stderr)       # names the declared paths
        self.assertFalse(os.path.exists(self.map_path()))
        self.assertIsNone(self.gitignore())

    def test_set_warns_on_a_missing_target_but_still_writes(self):
        self.declare_members("shipd")
        target = self.checkout("gone", create=False)
        r = self.cli("workspace-map", "set", "shipd", target)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("warning", r.stderr.lower())
        self.assertIn(target, r.stderr)
        self.assertEqual(self.read_map_file()["repos"], {"shipd": target})

    def test_set_warns_when_the_target_is_not_a_git_work_tree(self):
        self.declare_members("shipd")
        target = self.checkout("plain")
        r = self.cli("workspace-map", "set", "shipd", target)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("git", r.stderr.lower())
        self.assertEqual(self.read_map_file()["repos"], {"shipd": target})

    def test_set_fails_on_a_malformed_map_naming_the_file(self):
        self.declare_members("shipd")
        self.write_raw_map("{ not json")
        r = self.cli("workspace-map", "set", "shipd", self.checkout("shipd"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(self.MAP_FILENAME, r.stderr)
        with open(self.map_path(), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "{ not json")

    # -- remove ------------------------------------------------------------

    def test_remove_deletes_exactly_its_entry(self):
        self.declare_members("shipd", "web")
        self.cli("workspace-map", "set", "shipd", self.checkout("shipd"))
        self.cli("workspace-map", "set", "web", self.checkout("web"))
        r = self.cli("workspace-map", "remove", "shipd")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(list(self.read_map_file()["repos"]), ["web"])

    def test_second_identical_remove_exits_non_zero(self):
        self.declare_members("shipd")
        self.cli("workspace-map", "set", "shipd", self.checkout("shipd"))
        self.assertEqual(
            self.cli("workspace-map", "remove", "shipd").returncode, 0)
        r = self.cli("workspace-map", "remove", "shipd")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("shipd", r.stderr)

    def test_remove_leaves_the_ignore_line_in_place(self):
        self.declare_members("shipd")
        self.cli("workspace-map", "set", "shipd", self.checkout("shipd"))
        r = self.cli("workspace-map", "remove", "shipd")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(self.MAP_FILENAME, self.gitignore())

    def test_remove_preserves_foreign_top_level_keys(self):
        self.declare_members("shipd")
        self.cli("workspace-map", "set", "shipd", self.checkout("shipd"))
        data = self.read_map_file()
        data["workspace_root"] = "/elsewhere/ws"
        self.write_raw_map(json.dumps(data))
        r = self.cli("workspace-map", "remove", "shipd")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            self.read_map_file()["workspace_root"], "/elsewhere/ws")

    # -- no workspace ------------------------------------------------------

    def test_every_form_requires_a_workspace(self):
        for argv in (["workspace-map"],
                     ["workspace-map", "set", "shipd", "../shipd"],
                     ["workspace-map", "remove", "shipd"]):
            r = self.cli(*argv)
            self.assertNotEqual(r.returncode, 0, argv)
            self.assertIn("no workspace", r.stderr.lower(), argv)


class WorkspaceSourcesTest(SpecStatusTestBase):
    """The ``workspace-sources`` verb — list/add/remove (shipd-workspace
    workspace-sources-verbs): the engine-owned writer for the map file's
    ``clone_sources`` directory list, so the key is never hand-authored. It
    mirrors ``workspace-map`` and shares its file, hence the same fixtures."""

    MEMBERS_BEGIN = "# >>> shipd-workspace members"
    MEMBERS_END = "# <<< shipd-workspace members"
    MAP_FILENAME = ".shipd-workspace.local.json"

    def setUp(self):
        super().setUp()
        self.outside = tempfile.mkdtemp(prefix="spec-status-sources-")
        self.addCleanup(shutil.rmtree, self.outside, True)
        self.declare_workspace(
            {"projects": {"alpha": {"repos": ["shipd"]}}})

    def source_dir(self, name, create=True):
        path = os.path.join(self.outside, name)
        if create:
            os.makedirs(path, exist_ok=True)
        return path

    def map_path(self):
        return os.path.join(self.root, self.MAP_FILENAME)

    def read_map_file(self):
        with open(self.map_path(), encoding="utf-8") as fh:
            return json.load(fh)

    def write_raw_map(self, payload):
        with open(self.map_path(), "w", encoding="utf-8") as fh:
            fh.write(payload)

    def gitignore(self):
        path = os.path.join(self.root, ".gitignore")
        if not os.path.isfile(path):
            return None
        with open(path, encoding="utf-8") as fh:
            return fh.read()

    # -- add ---------------------------------------------------------------

    def test_add_creates_the_key_and_ignores_the_map_file(self):
        target = self.source_dir("projects")
        r = self.cli("workspace-sources", "add", target)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.read_map_file()["clone_sources"], [target])
        body = self.gitignore()
        self.assertIsNotNone(body)
        self.assertIn(self.MAP_FILENAME, body)

    def test_add_ignore_line_lands_outside_the_marked_member_block(self):
        gi_path = os.path.join(self.root, ".gitignore")
        with open(gi_path, "w", encoding="utf-8") as fh:
            fh.write("node_modules/\n\n%s\nshipd\n%s\n"
                     % (self.MEMBERS_BEGIN, self.MEMBERS_END))
        r = self.cli("workspace-sources", "add", self.source_dir("projects"))
        self.assertEqual(r.returncode, 0, r.stderr)
        body = self.gitignore()
        block = body.split(self.MEMBERS_BEGIN)[1].split(self.MEMBERS_END)[0]
        self.assertNotIn(self.MAP_FILENAME, block)
        self.assertIn(self.MAP_FILENAME, body)

    def test_add_stores_the_value_verbatim(self):
        r = self.cli("workspace-sources", "add", "~/projects")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.read_map_file()["clone_sources"], ["~/projects"])

    def test_add_preserves_the_member_map(self):
        self.write_raw_map(json.dumps({"repos": {"shipd": "/checkout/shipd"}}))
        r = self.cli("workspace-sources", "add", self.source_dir("projects"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.read_map_file()["repos"],
                         {"shipd": "/checkout/shipd"})

    def test_add_preserves_foreign_top_level_keys(self):
        self.write_raw_map(json.dumps({"workspace_root": "/elsewhere/ws"}))
        r = self.cli("workspace-sources", "add", self.source_dir("projects"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.read_map_file()["workspace_root"],
                         "/elsewhere/ws")

    def test_duplicate_add_is_a_zero_exit_no_op(self):
        target = self.source_dir("projects")
        self.assertEqual(
            self.cli("workspace-sources", "add", target).returncode, 0)
        r = self.cli("workspace-sources", "add", target)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.read_map_file()["clone_sources"], [target])

    def test_add_appends_a_second_distinct_directory(self):
        first = self.source_dir("projects")
        second = self.source_dir("work")
        self.cli("workspace-sources", "add", first)
        r = self.cli("workspace-sources", "add", second)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.read_map_file()["clone_sources"],
                         [first, second])

    def test_add_of_a_missing_directory_warns_and_still_writes(self):
        target = self.source_dir("gone", create=False)
        r = self.cli("workspace-sources", "add", target)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("warning", r.stderr.lower())
        self.assertIn(target, r.stderr)
        self.assertEqual(self.read_map_file()["clone_sources"], [target])

    def test_add_fails_on_a_malformed_map_naming_the_file(self):
        self.write_raw_map("{ not json")
        r = self.cli("workspace-sources", "add", self.source_dir("projects"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(self.MAP_FILENAME, r.stderr)
        with open(self.map_path(), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "{ not json")

    # -- remove ------------------------------------------------------------

    def test_remove_deletes_exactly_its_entry(self):
        first = self.source_dir("projects")
        second = self.source_dir("work")
        self.cli("workspace-sources", "add", first)
        self.cli("workspace-sources", "add", second)
        r = self.cli("workspace-sources", "remove", first)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.read_map_file()["clone_sources"], [second])

    def test_remove_without_a_matching_entry_errors_and_writes_nothing(self):
        target = self.source_dir("projects")
        self.cli("workspace-sources", "add", target)
        before = self.read_map_file()
        r = self.cli("workspace-sources", "remove", self.source_dir("other"))
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.read_map_file(), before)

    def test_remove_on_an_empty_key_errors(self):
        r = self.cli("workspace-sources", "remove", "/tmp/x")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("/tmp/x", r.stderr)

    def test_remove_preserves_foreign_top_level_keys(self):
        target = self.source_dir("projects")
        self.cli("workspace-sources", "add", target)
        data = self.read_map_file()
        data["workspace_root"] = "/elsewhere/ws"
        self.write_raw_map(json.dumps(data))
        r = self.cli("workspace-sources", "remove", target)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.read_map_file()["workspace_root"],
                         "/elsewhere/ws")

    def test_remove_fails_on_a_malformed_map_naming_the_file(self):
        self.write_raw_map(json.dumps({"clone_sources": "~/projects"}))
        r = self.cli("workspace-sources", "remove", "~/projects")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(self.MAP_FILENAME, r.stderr)

    # -- list --------------------------------------------------------------

    def test_bare_form_lists_the_stored_value_and_its_resolution(self):
        target = self.source_dir("projects")
        self.cli("workspace-sources", "add", target)
        r = self.cli("workspace-sources")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(target, r.stdout)

    def test_bare_form_resolves_a_tilde_value(self):
        self.cli("workspace-sources", "add", "~/projects")
        r = self.cli("workspace-sources")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("~/projects", r.stdout)
        self.assertIn(os.path.join(os.environ["HOME"], "projects"), r.stdout)

    def test_bare_form_resolves_a_relative_value(self):
        self.cli("workspace-sources", "add", "../checkouts")
        r = self.cli("workspace-sources")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("../checkouts", r.stdout)
        self.assertIn(
            os.path.normpath(os.path.join(self.root, "..", "checkouts")),
            r.stdout)

    def test_bare_form_on_an_empty_key_exits_zero(self):
        r = self.cli("workspace-sources")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_bare_form_fails_on_a_malformed_map_naming_the_file(self):
        self.write_raw_map(json.dumps({"clone_sources": "~/projects"}))
        r = self.cli("workspace-sources")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(self.MAP_FILENAME, r.stderr)

    # -- no workspace ------------------------------------------------------

    def test_every_form_requires_a_workspace(self):
        os.remove(os.path.join(self.root, ".shipd-config.json"))
        for argv in (["workspace-sources"],
                     ["workspace-sources", "add", "~/projects"],
                     ["workspace-sources", "remove", "~/projects"]):
            r = self.cli(*argv)
            self.assertNotEqual(r.returncode, 0, argv)
            self.assertIn("no workspace", r.stderr.lower(), argv)

    def test_a_bad_subcommand_reports_the_usage(self):
        r = self.cli("workspace-sources", "bogus", "x")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("usage", r.stderr.lower())


class CheckBaseTest(SpecStatusTestBase):
    """`check-base [change]` compares a planned change's delta specs against the
    current master library (spec-status check-base-verb): read-only, one
    ``<capability>/<id>: <kind>`` finding line per mismatch, exit 0 clean / 4 on
    findings."""

    def make_master(self, capability, body):
        """Write a master spec ``.shipd/verified/<capability>/spec.md`` from a raw
        body (the requirement blocks after the ``# <capability>`` title)."""
        vdir = os.path.join(self.root, ".shipd", "verified", capability)
        os.makedirs(vdir, exist_ok=True)
        with open(os.path.join(vdir, "spec.md"), "w", encoding="utf-8") as fh:
            fh.write("# %s\n\n%s" % (capability, body))

    def make_delta(self, change, capability, body):
        """Write a change delta ``.shipd/planned/<change>/specs/<capability>/
        spec.md`` from a raw body."""
        sdir = os.path.join(
            self.root, ".shipd", "planned", change, "specs", capability)
        os.makedirs(sdir, exist_ok=True)
        with open(os.path.join(sdir, "spec.md"), "w", encoding="utf-8") as fh:
            fh.write(body)

    def master_hash(self, capability, req_id):
        """Return the current content hash of ``req_id`` in the master spec —
        the value a matching delta ``base:`` must carry."""
        path = os.path.join(
            self.root, ".shipd", "verified", capability, "spec.md")
        with open(path, encoding="utf-8") as fh:
            spec = sc.parse_spec(fh.read())
        for req in spec.requirements:
            if req.id == req_id:
                return sc.content_hash(req)
        raise AssertionError("no requirement %r in master %r" % (req_id, capability))

    def snapshot_content(self):
        """Return a {path: bytes} snapshot of every file under the content
        directory so a test can assert the verb wrote nothing."""
        snap = {}
        content = os.path.join(self.root, ".shipd")
        for dirpath, _dirs, files in os.walk(content):
            for name in files:
                p = os.path.join(dirpath, name)
                with open(p, "rb") as fh:
                    snap[p] = fh.read()
        return snap

    def test_clean_change_exits_zero(self):
        self.make_master(
            "auth",
            "### Requirement: Login\nid: login\n\nThe system SHALL log in.\n")
        base = self.master_hash("auth", "login")
        self.make_change("feat", status="active")
        self.make_delta(
            "feat", "auth",
            "## MODIFIED Requirements\n\n"
            "### Requirement: Login\nid: login\nbase: %s\n\n"
            "The system SHALL log in.\n\n"
            "#### Scenario: It works\n"
            "- **WHEN** a user signs in\n"
            "- **THEN** access is granted\n\n"
            "## ADDED Requirements\n\n"
            "### Requirement: Logout\nid: logout\n\n"
            "The system SHALL log out.\n\n"
            "#### Scenario: It works\n"
            "- **WHEN** a user signs out\n"
            "- **THEN** the session ends\n" % base)
        r = self.cli("check-base", "feat")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("clean", r.stdout)
        # No finding lines print.
        self.assertNotIn("stale-base", r.stdout)
        self.assertNotIn("id-collision", r.stdout)
        self.assertNotIn("missing-master", r.stdout)

    def test_stale_base_is_reported(self):
        self.make_master(
            "auth",
            "### Requirement: Login\nid: login\n\nThe system SHALL log in.\n")
        actual = self.master_hash("auth", "login")
        self.make_change("feat", status="active")
        self.make_delta(
            "feat", "auth",
            "## MODIFIED Requirements\n\n"
            "### Requirement: Login\nid: login\nbase: deadbeef\n\n"
            "The system SHALL log in with MFA.\n\n"
            "#### Scenario: It works\n"
            "- **WHEN** a user signs in\n"
            "- **THEN** access is granted\n")
        r = self.cli("check-base", "feat")
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        # A stale-base line names the capability, id, and both hashes.
        self.assertIn("auth/login", r.stdout)
        self.assertIn("stale-base", r.stdout)
        self.assertIn("deadbeef", r.stdout)   # expected (the delta's base:)
        self.assertIn(actual, r.stdout)        # actual (the master's hash)

    def test_added_id_collision_is_reported(self):
        self.make_master(
            "auth",
            "### Requirement: Login\nid: login\n\nThe system SHALL log in.\n")
        self.make_change("feat", status="active")
        self.make_delta(
            "feat", "auth",
            "## ADDED Requirements\n\n"
            "### Requirement: Login\nid: login\n\n"
            "The system SHALL log in differently.\n\n"
            "#### Scenario: It works\n"
            "- **WHEN** a user signs in\n"
            "- **THEN** access is granted\n")
        r = self.cli("check-base", "feat")
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("auth/login", r.stdout)
        self.assertIn("id-collision", r.stdout)

    def test_missing_master_is_reported(self):
        self.make_master(
            "auth",
            "### Requirement: Login\nid: login\n\nThe system SHALL log in.\n")
        self.make_change("feat", status="active")
        self.make_delta(
            "feat", "auth",
            "## MODIFIED Requirements\n\n"
            "### Requirement: Ghost\nid: ghost\nbase: deadbeef\n\n"
            "The system SHALL do a ghostly thing.\n\n"
            "#### Scenario: It works\n"
            "- **WHEN** something happens\n"
            "- **THEN** it is handled\n")
        r = self.cli("check-base", "feat")
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("auth/ghost", r.stdout)
        self.assertIn("missing-master", r.stdout)

    def test_verb_never_writes(self):
        self.make_master(
            "auth",
            "### Requirement: Login\nid: login\n\nThe system SHALL log in.\n")
        self.make_change("feat", status="active")
        self.make_delta(
            "feat", "auth",
            "## MODIFIED Requirements\n\n"
            "### Requirement: Login\nid: login\nbase: deadbeef\n\n"
            "The system SHALL log in with MFA.\n\n"
            "#### Scenario: It works\n"
            "- **WHEN** a user signs in\n"
            "- **THEN** access is granted\n\n"
            "## ADDED Requirements\n\n"
            "### Requirement: Login\nid: login\n\n"
            "Colliding add.\n\n"
            "#### Scenario: It works\n"
            "- **WHEN** a user signs in\n"
            "- **THEN** access is granted\n")
        before = self.snapshot_content()
        r = self.cli("check-base", "feat")
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        after = self.snapshot_content()
        self.assertEqual(before, after)


class DriftTest(SpecStatusTestBase):
    """`drift [change] [--epic <slug>] [--base <ref>] [--json]` measures, from
    local git alone, whether a planned change still matches the code it was
    gated against (spec-status drift-verb, drift-epic-mode): read-only,
    ``file-drift``/``symbol-gone``/``stale-base`` finding lines, exit 0 clean /
    4 on findings / 1 when the plan cannot be measured."""

    # Borrow the master/delta fixture helpers check-base's tests use.
    make_master = CheckBaseTest.make_master
    make_delta = CheckBaseTest.make_delta
    master_hash = CheckBaseTest.master_hash
    snapshot_content = CheckBaseTest.snapshot_content

    ENGINE = ("def old_helper():\n    return 1\n\n\n"
              "def kept():\n    return 2\n")

    def setUp(self):
        super().setUp()
        self._write("src/engine.py", self.ENGINE)
        self._init_git()

    # -- git fixture helpers -------------------------------------------------

    def _write(self, rel, text, root=None):
        path = os.path.join(root or self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def _git(self, *args, root=None):
        r = subprocess.run(["git", "-C", root or self.root, *args],
                           capture_output=True, text=True, check=True)
        return r.stdout

    def _init_git(self):
        self._git("init", "-q", "-b", "main")
        for pair in (("user.email", "test@example.com"), ("user.name", "Test")):
            self._git("config", *pair)
        self._write(".gitignore", ".worktrees/\n.shipd/state.json\n")
        self._git("add", "-A")
        self._git("commit", "-q", "-m", "baseline")

    def _commit_all(self, msg, *paths):
        """Commit ``paths`` (everything when none are given) and return the
        new HEAD sha."""
        self._git("add", *(paths or ("-A",)))
        self._git("commit", "-q", "-m", msg)
        return self._head()

    def _head(self, root=None):
        return self._git("rev-parse", "HEAD", root=root).strip()

    def make_stamped_change(self, change, planned_at, citations, root=None):
        """Write a ``Status: ready`` plan whose header carries ``Planned-at:
        <planned_at>`` (omitted when ``None``) and whose ``## Implementation``
        cites each of ``citations`` in backticks."""
        header = "# %s\nStatus: ready\n" % change
        if planned_at is not None:
            header += "Planned-at: %s\n" % planned_at
        body = ("\n## Idea\nA summary.\n\n### Motivation\nBecause.\n\n"
                "### Details\nThe changes.\n\n### Non-goals\nNot that.\n\n"
                "## Implementation\n"
                + "".join("- `%s`\n" % c for c in citations))
        self._write(os.path.join(".shipd", "planned", change, "plan.md"),
                    header + body, root=root)

    def _drift_fixture(self):
        """A plan stamped at HEAD citing the engine file, a removed symbol, a
        kept one, and a symbol the plan introduces — then a commit removing
        ``old_helper``. Returns ``(stamp, removal_sha)``."""
        stamp = self._head()
        self.make_stamped_change(
            "feat", stamp,
            ["src/engine.py", "old_helper", "kept", "new_verb",
             "src/engine.py:3-4"])
        self._write("src/engine.py", "def kept():\n    return 2\n")
        removal = self._commit_all("drop old_helper", "src")
        return stamp, removal

    # -- single-change form --------------------------------------------------

    def test_drifted_change_reports_file_and_symbol_findings(self):
        stamp, removal = self._drift_fixture()
        r = self.cli("drift", "feat")
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("change: feat", r.stdout)
        self.assertIn("planned-at: %s (stamp)" % stamp, r.stdout)
        self.assertIn("base: main %s" % removal, r.stdout)
        self.assertIn("file-drift src/engine.py 1 (%s)" % removal[:7], r.stdout)
        self.assertIn("symbol-gone old_helper", r.stdout)
        self.assertNotIn("kept", r.stdout)
        self.assertNotIn("new_verb", r.stdout)
        # The line-suffixed citation folds into the same path: one file-drift.
        self.assertEqual(r.stdout.count("file-drift"), 1)
        self.assertIn("drift: 2 finding(s).", r.stdout)

    def _external_store_change(self, citations, stamped=True):
        """Declare an external ``store_root`` in a separate git repo, commit
        the config here, and write a ``ready`` plan for ``feat`` citing
        ``citations`` into the store's per-repo folder (which holds
        ``planned/`` directly). The plan is stamped at the config commit
        unless ``stamped`` is false. Returns that commit."""
        store_repo = tempfile.mkdtemp(prefix="spec-status-store-")
        self.addCleanup(shutil.rmtree, store_repo, ignore_errors=True)
        store_root = os.path.join(store_repo, "specs")
        self._write(".shipd-config.json",
                    json.dumps({"store_root": store_root}))
        stamp = self._commit_all("store config")
        header = "# feat\nStatus: ready\n"
        if stamped:
            header += "Planned-at: %s\n" % stamp
        self._write(
            os.path.join(store_root, os.path.basename(self.root), "planned",
                         "feat", "plan.md"),
            header + "\n## Idea\nA summary.\n\n## Implementation\n"
            + "".join("- `%s`\n" % c for c in citations))
        self._git("init", "-q", "-b", "main", root=store_repo)
        for pair in (("user.email", "test@example.com"),
                     ("user.name", "Test")):
            self._git("config", *pair, root=store_repo)
        self._git("add", "-A", root=store_repo)
        self._git("commit", "-q", "-m", "store baseline", root=store_repo)
        return stamp

    def test_external_store_change_measures_clean(self):
        """A change in an external ``store_root`` (its own git repo, outside
        this one) is measured without an out-of-repo ``:(exclude)`` pathspec,
        which git would refuse with "git grep failed"."""
        stamp = self._external_store_change(
            ["src/engine.py", "kept", "new_verb"])
        r = self.cli("drift", "feat")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("git grep failed", r.stdout + r.stderr)
        self.assertIn("planned-at: %s (stamp)" % stamp, r.stdout)
        self.assertIn("drift: clean (no findings).", r.stdout)

    def test_external_store_change_still_reports_drift(self):
        """Dropping the exclude for an out-of-repo change keeps real drift:
        a cited symbol removed after the stamp is still reported."""
        self._external_store_change(["src/engine.py", "old_helper", "kept"])
        self._write("src/engine.py", "def kept():\n    return 2\n")
        removal = self._commit_all("drop old_helper", "src")
        r = self.cli("drift", "feat")
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertNotIn("git grep failed", r.stdout + r.stderr)
        self.assertIn("symbol-gone old_helper", r.stdout)
        self.assertIn("file-drift src/engine.py 1 (%s)" % removal[:7],
                      r.stdout)

    def test_external_store_unstamped_change_names_the_store(self):
        """An unstamped plan in an external store has no commit in this repo:
        drift says so instead of claiming the plan has no commit."""
        self._external_store_change(["src/engine.py"], stamped=False)
        r = self.cli("drift", "feat")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("external store", r.stdout + r.stderr)
        self.assertIn("gate it with spec_gate.py feat", r.stdout + r.stderr)

    def test_no_commit_since_stamp_is_clean(self):
        self.make_stamped_change(
            "feat", self._head(), ["src/engine.py", "old_helper"])
        r = self.cli("drift", "feat")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("drift: clean (no findings).", r.stdout)
        self.assertNotIn("file-drift", r.stdout)

    def test_version_bump_file_is_exempt(self):
        manifest = "plugins/s/.claude-plugin/plugin.json"
        self._write(manifest, '{"version": "0.0.1"}\n')
        stamp = self._commit_all("manifest", manifest)
        # Both spellings are exempt: the bare path and the `./`-prefixed one.
        self.make_stamped_change("feat", stamp, [manifest, "./" + manifest])
        self._write(manifest, '{"version": "0.0.2"}\n')
        self._commit_all("bump", manifest)
        r = self.cli("drift", "feat")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("file-drift", r.stdout)

    def test_path_outside_root_is_skipped(self):
        stamp = self._head()
        self.make_stamped_change(
            "feat", stamp,
            ["src/engine.py", "../../docs/context-measurement-method/doc.md",
             "../scripts", "src/../../outside/x.py"])
        self._write("src/engine.py", "def kept():\n    return 2\n")
        self._commit_all("edit engine", "src")
        r = self.cli("drift", "feat")
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertNotIn("Error:", r.stderr)
        self.assertIn("file-drift src/engine.py", r.stdout)
        self.assertNotIn("../", r.stdout)

    def test_only_outside_root_paths_is_clean(self):
        self.make_stamped_change(
            "feat", self._head(), ["../scripts", "../../docs/a/doc.md"])
        r = self.cli("drift", "feat")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("drift: clean (no findings).", r.stdout)

    def test_absolute_path_outside_repo_is_skipped(self):
        outside = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, outside, True)
        self.make_stamped_change(
            "feat", self._head(),
            [os.path.join(outside, "outside", "doc.md"), "src/engine.py"])
        r = self.cli("drift", "feat")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("Error:", r.stderr)

    def test_drift_cited_drops_paths_escaping_the_root(self):
        self.make_stamped_change(
            "feat", self._head(),
            ["../a/b", "/abs/c/d", "x/../../y", "x/../y/z", "src/engine.py"])
        change_dir = os.path.join(self.root, ".shipd", "planned", "feat")
        paths, _ = ss._drift_cited(change_dir)
        self.assertEqual(paths, ["x/../y/z", "src/engine.py"])

    def test_stale_base_rides_along(self):
        self.make_master(
            "auth",
            "### Requirement: Login\nid: login\n\nThe system SHALL log in.\n")
        actual = self.master_hash("auth", "login")
        self.make_stamped_change("feat", self._head(), [])
        self.make_delta(
            "feat", "auth",
            "## MODIFIED Requirements\n\n"
            "### Requirement: Login\nid: login\nbase: deadbeef\n\n"
            "The system SHALL log in with MFA.\n\n"
            "#### Scenario: It works\n"
            "- **WHEN** a user signs in\n"
            "- **THEN** access is granted\n")
        r = self.cli("drift", "feat")
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn(
            "stale-base auth/login (expected deadbeef, actual %s)" % actual,
            r.stdout)

    def test_unstamped_committed_plan_falls_back_to_plan_commit(self):
        self.make_stamped_change("feat", None, ["src/engine.py"])
        plan_sha = self._commit_all("plan", ".shipd")
        r = self.cli("drift", "feat")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("planned-at: %s (plan-commit)" % plan_sha, r.stdout)

    def test_plan_commit_stamp_never_reads_introduced_symbols_as_gone(self):
        # The plan text at its own commit names every symbol it cites; the
        # change's directory is left out of the search, so a symbol only the
        # plan mentions is absent at both refs rather than "gone".
        self._git("checkout", "-q", "-b", "change/feat")
        self.make_stamped_change("feat", None, ["new_verb", "kept"])
        plan_sha = self._commit_all("plan", ".shipd")
        r = self.cli("drift", "feat")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("planned-at: %s (plan-commit)" % plan_sha, r.stdout)
        self.assertNotIn("symbol-gone", r.stdout)

    def test_unstamped_uncommitted_plan_is_an_error(self):
        self.make_stamped_change("feat", None, ["src/engine.py"])
        r = self.cli("drift", "feat")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("Error:", r.stderr)
        self.assertIn("Planned-at", r.stderr)
        self.assertIn("spec_gate.py feat", r.stderr)

    def test_unknown_stamp_is_an_error(self):
        self.make_stamped_change("feat", "0" * 40, ["src/engine.py"])
        r = self.cli("drift", "feat")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("Error:", r.stderr)

    def test_missing_plan_is_an_error(self):
        r = self.cli("drift", "nosuch")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("Error:", r.stderr)

    def test_unresolvable_base_is_an_error(self):
        self.make_stamped_change("feat", self._head(), ["src/engine.py"])
        r = self.cli("drift", "feat", "--base", "nosuch")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("Error:", r.stderr)
        self.assertIn("nosuch", r.stderr)

    def test_json_is_one_object(self):
        stamp, removal = self._drift_fixture()
        r = self.cli("drift", "feat", "--json")
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        doc = json.loads(r.stdout)
        self.assertEqual(doc["change"], "feat")
        self.assertIn("root", doc)
        self.assertEqual(doc["planned_at"], stamp)
        self.assertEqual(doc["stamp_source"], "stamp")
        self.assertEqual(doc["base"], {"ref": "main", "sha": removal})
        file_drift = [f for f in doc["findings"] if f["kind"] == "file-drift"]
        self.assertEqual(file_drift, [{"kind": "file-drift",
                                       "path": "src/engine.py",
                                       "commits": [removal[:7]]}])
        self.assertIn({"kind": "symbol-gone", "symbol": "old_helper"},
                      doc["findings"])

    def test_verb_never_writes(self):
        self._drift_fixture()
        before = self.snapshot_content()
        self.cli("drift", "feat")
        self.cli("drift", "feat", "--json")
        self.assertEqual(before, self.snapshot_content())

    # -- epic form (spec-status drift-epic-mode) -----------------------------

    def make_drift_epic(self, slug, members):
        """Write ``epics/<slug>/epic.md`` whose ``## Changes`` table lists
        ``members`` in order, with an ``After`` column."""
        table = ["| Change | Description | Code | Integration | Unknowns | "
                 "Risk | After |",
                 "| --- | --- | --- | --- | --- | --- | --- |"]
        for m in members:
            table.append("| %s | Member %s | low | low | low | low | - |"
                         % (m, m))
        self._write(
            os.path.join(".shipd", "epics", slug, "epic.md"),
            "# %s\nStatus: ready\n\n## Introduction\n\nWhy.\n\n"
            "### Non-goals\n\n- Not that.\n\n## Decisions\n\nWhy.\n\n"
            "## Design\n\nHow.\n\n## Changes\n\n%s\n"
            % (slug, "\n".join(table)))

    def _epic_fixture(self):
        """Member ``a`` drifted under the root, ``b`` clean under a real
        ``.worktrees/wt`` checkout, ``c`` unplanned."""
        self.make_stamped_change("a", self._head(), ["src/engine.py"])
        self._write("src/engine.py", "def kept():\n    return 2\n")
        self._commit_all("drop old_helper", "src")
        wt = os.path.join(self.root, ".worktrees", "wt")
        self._git("worktree", "add", "-q", wt, "-b", "change/b")
        self.make_stamped_change("b", self._head(), ["src/engine.py", "kept"],
                                 root=wt)
        self.make_drift_epic("e", ["a", "b", "c"])
        return wt

    def test_epic_measures_members_from_hosting_roots(self):
        wt = self._epic_fixture()
        r = self.cli("drift", "--epic", "e")
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("change: a\nroot: %s\n" % self.root, r.stdout)
        self.assertIn("\n\nchange: b\nroot: %s\n" % wt, r.stdout)
        self.assertIn("file-drift src/engine.py 1", r.stdout)
        self.assertIn("skipped: c (unplanned)", r.stdout)
        self.assertIn("drift: 1 finding(s).", r.stdout)
        self.assertNotIn("change: c", r.stdout)

    def test_epic_unmeasurable_member_is_skipped_not_a_finding(self):
        self.make_stamped_change("m", None, ["src/engine.py"])
        self.make_drift_epic("e", ["m"])
        r = self.cli("drift", "--epic", "e")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("skipped: m (no-stamp)", r.stdout)
        self.assertIn("drift: clean (no findings).", r.stdout)

    def test_epic_json_carries_members_and_skipped(self):
        wt = self._epic_fixture()
        r = self.cli("drift", "--epic", "e", "--json")
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        doc = json.loads(r.stdout)
        self.assertEqual(doc["epic"], "e")
        self.assertEqual(doc["base"]["ref"], "main")
        self.assertEqual([m["change"] for m in doc["members"]], ["a", "b"])
        self.assertEqual(doc["members"][1]["root"], wt)
        self.assertEqual(doc["skipped"],
                         [{"member": "c", "reason": "unplanned"}])

    def test_change_and_epic_together_is_a_usage_error(self):
        r = self.cli("drift", "a", "--epic", "e")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("usage", r.stderr)

    def test_unknown_epic_is_an_error(self):
        r = self.cli("drift", "--epic", "nosuch")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("Error:", r.stderr)


class BaseHashTest(SpecStatusTestBase):
    """`base-hash <capability> <requirement-id>` prints a master requirement's
    content hash (spec-status base-hash-verb): read-only, resolving the master
    through `spec_merge.master_path` and hashing through
    `spec_common.content_hash` — the same two primitives `check-base` uses."""

    def make_master(self, capability, body):
        """Write a master spec ``.shipd/verified/<capability>/spec.md`` from a raw
        body (the requirement blocks after the ``# <capability>`` title)."""
        vdir = os.path.join(self.root, ".shipd", "verified", capability)
        os.makedirs(vdir, exist_ok=True)
        with open(os.path.join(vdir, "spec.md"), "w", encoding="utf-8") as fh:
            fh.write("# %s\n\n%s" % (capability, body))

    def master_hash(self, capability, req_id):
        """Return the current content hash of ``req_id`` in the master spec —
        the value the verb is expected to print."""
        path = os.path.join(
            self.root, ".shipd", "verified", capability, "spec.md")
        with open(path, encoding="utf-8") as fh:
            spec = sc.parse_spec(fh.read())
        for req in spec.requirements:
            if req.id == req_id:
                return sc.content_hash(req)
        raise AssertionError("no requirement %r in master %r" % (req_id, capability))

    def snapshot_content(self):
        """Return a {path: bytes} snapshot of every file under the content
        directory so a test can assert the verb wrote nothing."""
        snap = {}
        content = os.path.join(self.root, ".shipd")
        for dirpath, _dirs, files in os.walk(content):
            for name in files:
                p = os.path.join(dirpath, name)
                with open(p, "rb") as fh:
                    snap[p] = fh.read()
        return snap

    def test_known_requirement_prints_its_hash(self):
        self.make_master(
            "auth",
            "### Requirement: Login\nid: login\n\nThe system SHALL log in.\n")
        expected = self.master_hash("auth", "login")
        r = self.cli("base-hash", "auth", "login")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), expected)

    def test_hash_matches_content_hash_directly(self):
        self.make_master(
            "auth",
            "### Requirement: Login\nid: login\n\nThe system SHALL log in.\n")
        r = self.cli("base-hash", "auth", "login")
        self.assertEqual(r.returncode, 0, r.stderr)
        path = os.path.join(self.root, ".shipd", "verified", "auth", "spec.md")
        with open(path, encoding="utf-8") as fh:
            spec = sc.parse_spec(fh.read())
        req = next(r2 for r2 in spec.requirements if r2.id == "login")
        self.assertEqual(r.stdout.strip(), sc.content_hash(req))

    def test_unknown_capability_fails_loudly(self):
        r = self.cli("base-hash", "no-such-capability", "some-id")
        self.assertNotEqual(r.returncode, 0)
        lines = r.stderr.strip("\n").splitlines()
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("Error: "), lines[0])

    def test_unknown_requirement_id_fails_loudly(self):
        self.make_master(
            "auth",
            "### Requirement: Login\nid: login\n\nThe system SHALL log in.\n")
        r = self.cli("base-hash", "auth", "no-such-id")
        self.assertNotEqual(r.returncode, 0)
        lines = r.stderr.strip("\n").splitlines()
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("Error: "), lines[0])
        self.assertIn("no-such-id", lines[0])

    def test_missing_requirement_id_is_a_usage_error(self):
        r = self.cli("base-hash", "auth")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("usage", r.stderr.lower())

    def test_verb_never_writes(self):
        self.make_master(
            "auth",
            "### Requirement: Login\nid: login\n\nThe system SHALL log in.\n")
        before = self.snapshot_content()
        r = self.cli("base-hash", "auth", "login")
        self.assertEqual(r.returncode, 0, r.stderr)
        after = self.snapshot_content()
        self.assertEqual(before, after)


class EpicAmendCheckTest(SpecStatusTestBase):
    """`epic-amend-check <slug> [--base <ref>]` compares the working tree's
    epic against its content at the merge-base of ``HEAD`` and the base ref
    (spec-status epic-amend-check-verb): read-only, one
    ``protected-section <name>`` finding line per changed protected region
    plus a summary, exit 0 clean / 4 on findings, and a non-zero *error* —
    never 4 — when the comparison cannot be made at all."""

    SLUG = "e1"

    # -- git fixtures ------------------------------------------------------

    def _git(self, *args):
        """Run a local git command against the temp repo, asserting success.
        Never touches the network — init/config/commit/branch only."""
        subprocess.run(["git", *args], capture_output=True, text=True,
                       check=True)

    def _init_repo(self, root):
        """git init at ``root`` on ``main`` with an in-repo identity so commits
        succeed under the suite's isolated $HOME (mirrors ``_init_repo`` in
        test_spec_common.py)."""
        self._git("init", "-q", root)
        self._git("-C", root, "symbolic-ref", "HEAD", "refs/heads/main")
        self._git("-C", root, "config", "user.email", "test@example.com")
        self._git("-C", root, "config", "user.name", "Test")
        self._git("-C", root, "config", "commit.gpgsign", "false")

    def _commit_all(self, subject):
        self._git("-C", self.root, "add", "-A")
        self._git("-C", self.root, "commit", "-q", "-m", subject)

    # -- epic fixtures -----------------------------------------------------

    def epic_text(self, status="active", intro="Why it matters.",
                  decisions="- Ship the exporter behind the report seam.",
                  design="A CSV writer behind the report seam.",
                  references="- [Note](../../docs/note.md)",
                  row="| csv-export | Export as CSV | low | low | low | low |",
                  drop_design=False):
        """A lint-shaped epic body whose every region is independently
        overridable, so one test can vary exactly one region."""
        parts = [
            "# %s" % self.SLUG,
            "Status: %s" % status,
            "Theme: exports",
            "",
            "## Introduction",
            "",
            intro,
            "",
            "### Non-goals",
            "",
            "- Not that.",
            "",
            "## Decisions",
            "",
            decisions,
            "",
        ]
        if not drop_design:
            parts += ["## Design", "", design, ""]
        parts += [
            "## Changes",
            "",
            "| Change | Description | Code | Integration | Unknowns | Risk |",
            "| --- | --- | --- | --- | --- | --- |",
            row,
            "",
            "## References",
            "",
            references,
            "",
        ]
        return "\n".join(parts)

    def write_epic(self, text):
        edir = os.path.join(self.root, ".shipd", "epics", self.SLUG)
        os.makedirs(edir, exist_ok=True)
        with open(os.path.join(edir, "epic.md"), "w", encoding="utf-8") as fh:
            fh.write(text)

    def write_docs(self):
        """A docs file so the epic's `## References` links resolve."""
        ddir = os.path.join(self.root, ".shipd", "docs")
        os.makedirs(ddir, exist_ok=True)
        with open(os.path.join(ddir, "note.md"), "w", encoding="utf-8") as fh:
            fh.write("# Note\n\nA consulted document.\n")

    def seed_base(self, commit_epic=True, decisions=None):
        """Commit the baseline epic (and its docs file) on ``main``, then cut
        the amendment branch. With ``commit_epic=False`` only the docs file is
        committed, so the epic exists on the branch alone; ``decisions``
        overrides the baseline's Decisions body so a test can start from more
        than one bullet."""
        self._init_repo(self.root)
        self.write_docs()
        if commit_epic:
            self.write_epic(self.epic_text() if decisions is None
                            else self.epic_text(decisions=decisions))
        self._commit_all("baseline")
        self._git("-C", self.root, "checkout", "-q", "-b", "amend")

    # -- store fixtures ----------------------------------------------------

    def write_store_epic(self, text):
        """Overwrite the store-resident epic seeded by
        :meth:`seed_store_base` — the working-tree side of the comparison."""
        with open(os.path.join(self.store_epic_dir, "epic.md"), "w",
                  encoding="utf-8") as fh:
            fh.write(text)

    def seed_store_base(self, git_store=True):
        """Lay out the store-backed case: ``self.root`` is the consuming git
        repo, and a **separate** repo holds the content directory an absolute
        ``store_root`` points into, so the epic lives at
        ``<store>/specs/<consumer basename>/epics/<slug>/epic.md``. The epic is
        committed in the store alone, never in the consumer, so a base read
        from the consuming repo cannot succeed. With ``git_store=False`` the
        store stays a plain directory outside any git work tree. Returns the
        store's root directory."""
        self._init_repo(self.root)
        store = tempfile.mkdtemp(prefix="spec-status-store-")
        self.addCleanup(shutil.rmtree, store, ignore_errors=True)
        store_root = os.path.join(store, "specs")
        with open(os.path.join(self.root, ".shipd-config.json"), "w",
                  encoding="utf-8") as fh:
            json.dump({"store_root": store_root}, fh)
        self._commit_all("consumer baseline")
        # `repo_store_folder` names the per-repo folder after the consuming
        # checkout's own directory, so the store mirrors that basename.
        self.store_epic_dir = os.path.join(
            store_root, os.path.basename(self.root), "epics", self.SLUG)
        os.makedirs(self.store_epic_dir)
        self.write_store_epic(self.epic_text())
        if git_store:
            self._init_repo(store)
            self._git("-C", store, "add", "-A")
            self._git("-C", store, "commit", "-q", "-m", "store baseline")
        return store

    def snapshot_tree(self):
        """A {path: bytes} snapshot of every tracked-tree file (``.git``
        excluded) so a test can assert the verb wrote nothing."""
        snap = {}
        for dirpath, dirs, files in os.walk(self.root):
            dirs[:] = [d for d in dirs if d != ".git"]
            for name in files:
                p = os.path.join(dirpath, name)
                with open(p, "rb") as fh:
                    snap[p] = fh.read()
        return snap

    def findings(self, out):
        return [ln for ln in out.splitlines()
                if ln.startswith("protected-section ")]

    # -- amendable regions -------------------------------------------------

    def test_amendable_edit_passes(self):
        """An added Decisions bullet plus a References entry is clean."""
        self.seed_base()
        self.write_epic(self.epic_text(
            decisions=("- Ship the exporter behind the report seam.\n"
                       "- Stream rows rather than buffering; the ceiling is "
                       "256 MiB."),
            references=("- [Note](../../docs/note.md)\n"
                        "- [Second](../../docs/second.md)")))
        r = self.cli("epic-amend-check", self.SLUG)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.findings(r.stdout), [])
        self.assertIn("clean", r.stdout)

    def test_rewritten_and_deleted_decisions_pass(self):
        """An amendable body may be rewritten freely: one baseline bullet
        restated in place and another deleted outright, with no marker of any
        kind, is clean — the premise the facts-only amendment rule rests on."""
        self.seed_base(decisions=(
            "- Ship the exporter behind the report seam.\n"
            "- Stream rows rather than buffering; the ceiling is 256 MiB."))
        self.write_epic(self.epic_text(
            decisions=("- Ship the exporter behind the metrics seam, never "
                       "the report seam.")))
        r = self.cli("epic-amend-check", self.SLUG)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.findings(r.stdout), [])
        self.assertIn("clean", r.stdout)

    # -- protected regions -------------------------------------------------

    def test_introduction_and_changes_edits_are_findings(self):
        self.seed_base()
        self.write_epic(self.epic_text(
            intro="Why it matters, restated.",
            row="| csv-export | Export as TSV | low | low | low | high |"))
        r = self.cli("epic-amend-check", self.SLUG)
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("protected-section ## Introduction", r.stdout)
        self.assertIn("protected-section ## Changes", r.stdout)

    def test_changes_row_edit_is_a_finding(self):
        self.seed_base()
        self.write_epic(self.epic_text(
            row="| csv-export | Export as CSV | high | low | low | low |"))
        r = self.cli("epic-amend-check", self.SLUG)
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertEqual(self.findings(r.stdout),
                         ["protected-section ## Changes"])

    def test_header_metadata_edit_is_a_finding(self):
        """The pre-section header block reports as ``header``."""
        self.seed_base()
        self.write_epic(self.epic_text(status="complete"))
        r = self.cli("epic-amend-check", self.SLUG)
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertEqual(self.findings(r.stdout),
                         ["protected-section header"])

    def test_removed_protected_section_is_a_finding(self):
        self.seed_base()
        self.write_epic(self.epic_text(drop_design=True))
        r = self.cli("epic-amend-check", self.SLUG)
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertEqual(self.findings(r.stdout),
                         ["protected-section ## Design"])

    # -- errors, distinct from findings ------------------------------------

    def test_epic_absent_at_the_base_errors(self):
        self.seed_base(commit_epic=False)
        self.write_epic(self.epic_text())
        r = self.cli("epic-amend-check", self.SLUG)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertNotEqual(r.returncode, 4, r.stdout)
        self.assertIn("Error:", r.stderr)

    def test_unresolvable_base_ref_errors(self):
        self.seed_base()
        r = self.cli("epic-amend-check", self.SLUG, "--base", "no-such-ref")
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertNotEqual(r.returncode, 4, r.stdout)
        self.assertIn("Error:", r.stderr)

    def test_missing_epic_errors(self):
        self.seed_base(commit_epic=False)
        r = self.cli("epic-amend-check", self.SLUG)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertNotEqual(r.returncode, 4, r.stdout)
        self.assertIn("Error:", r.stderr)

    # -- store-resident epics ----------------------------------------------

    def test_store_resident_amendable_edit_passes(self):
        """Under a declared ``store_root`` the base version is read from the
        store's own repository, so an uncommitted amendable edit there is
        clean even though the consuming repo never tracked the epic."""
        self.seed_store_base()
        self.write_store_epic(self.epic_text(
            decisions=("- Ship the exporter behind the report seam.\n"
                       "- Stream rows rather than buffering; the ceiling is "
                       "256 MiB.")))
        r = self.cli("epic-amend-check", self.SLUG)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.findings(r.stdout), [])
        self.assertIn("clean", r.stdout)

    def test_store_resident_protected_edit_is_a_finding(self):
        """The store-side comparison still reports protected regions."""
        self.seed_store_base()
        self.write_store_epic(self.epic_text(
            design="A streaming writer behind the report seam."))
        r = self.cli("epic-amend-check", self.SLUG)
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertEqual(self.findings(r.stdout),
                         ["protected-section ## Design"])

    def test_non_git_store_errors_naming_the_epic_directory(self):
        """A store outside any git work tree is an error — never a finding —
        and names the epic's directory rather than the invocation root."""
        self.seed_store_base(git_store=False)
        r = self.cli("epic-amend-check", self.SLUG)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertNotEqual(r.returncode, 4, r.stdout)
        self.assertIn("Error:", r.stderr)
        self.assertIn(self.store_epic_dir, r.stderr)
        self.assertNotIn(self.root, r.stderr)

    # -- read-only ---------------------------------------------------------

    def test_verb_never_writes(self):
        self.seed_base()
        self.write_epic(self.epic_text(
            status="complete", intro="Restated.", drop_design=True,
            decisions="- Stream rows rather than buffering."))
        before = self.snapshot_tree()
        r = self.cli("epic-amend-check", self.SLUG)
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertEqual(self.snapshot_tree(), before)


class FlowHookTest(SpecStatusTestBase):
    """A status write appends a best-effort full-band flow snapshot
    (delivery-metrics flow-timeseries)."""

    def _seed_bands(self):
        # An epic holding members in unplanned, draft, and archived bands.
        epic = (
            "# e1\nStatus: active\n\n## Changes\n\n"
            "| Change | Description | Risk |\n| --- | --- | --- |\n"
            "| m_unplanned | not started | low |\n"
            "| m_draft | staged | low |\n"
            "| m_archived | shipped | low |\n")
        os.makedirs(os.path.join(self.root, ".shipd", "epics", "e1"))
        with open(os.path.join(self.root, ".shipd", "epics", "e1", "epic.md"),
                  "w", encoding="utf-8") as fh:
            fh.write(epic)
        self.make_change("m_draft", status="draft")
        os.makedirs(os.path.join(
            self.root, ".shipd", "completed", "2026-07-01-m_archived"))

    def test_set_status_appends_full_band_snapshot(self):
        self._seed_bands()
        r = self.cli("set-status", "draft", "m_draft")
        self.assertEqual(r.returncode, 0, r.stderr)
        records = self.flow_records()
        self.assertTrue(records)
        rec = records[-1]
        self.assertEqual(rec["root"], os.path.abspath(self.root))
        states = rec["states"]
        self.assertEqual(states.get("unplanned"), ["m_unplanned"])
        self.assertEqual(states.get("draft"), ["m_draft"])
        self.assertEqual(states.get("archived"), ["m_archived"])

    def test_unwritable_flow_dest_does_not_fail_the_write(self):
        self.make_change("feat", status="ready")
        # Point the flow dir under a regular file so os.makedirs raises.
        blocker = os.path.join(self.root, "blocker")
        with open(blocker, "w", encoding="utf-8") as fh:
            fh.write("x")
        os.environ["AM_FLOW_LOG_DIR"] = os.path.join(blocker, "nope")
        r = self.cli("set-status", "draft", "feat")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Status: draft", self.read_plan("feat"))


class JsonOutputTest(WorkspaceReportTest):
    """The ``--json`` machine-output flag on ``status``, ``show``, and
    ``epic-show`` (spec-status json-output): one JSON document on stdout,
    derived from the same data the text renderer prints, with the flagless
    text output unchanged.

    Written test-first; expected to FAIL until the flag lands in
    ``spec_status.py`` (task 1.2)."""

    def json_out(self, *args):
        """Run the CLI, assert a clean exit, and parse stdout as one JSON
        document (the whole of stdout — nothing else may be printed)."""
        r = self.cli(*args)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    # -- status ------------------------------------------------------------

    def test_status_json_reports_a_change(self):
        self.make_change("feat", status="active")
        self.assertEqual(
            self.json_out("status", "feat", "--json"),
            {"name": "feat", "kind": "change", "status": "active"})

    def test_status_json_reports_the_epic_fallback(self):
        self.make_epic("reporting", status="active",
                       rows=[("m1", "A", ("low",) * 4)])
        self.assertEqual(
            self.json_out("status", "reporting", "--json"),
            {"name": "reporting", "kind": "epic", "status": "active"})

    def test_status_json_carries_question_mark_for_a_missing_header(self):
        self.write_plan("feat", "no header here at all\n")
        self.assertEqual(
            self.json_out("status", "feat", "--json"),
            {"name": "feat", "kind": "change", "status": "?"})

    def test_status_text_is_unchanged_without_the_flag(self):
        self.make_change("feat", status="active")
        r = self.cli("status", "feat")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "active\n")

    # -- show, on a change --------------------------------------------------

    def test_show_json_on_a_change_carries_task_counts(self):
        self.make_change(
            "feat", status="active",
            tasks="## 1\n- [x] 1.1 done\n- [ ] 1.2 todo\n- [~] 1.3 wip\n")
        self.assertEqual(
            self.json_out("show", "feat", "--json"),
            {"name": "feat", "kind": "change", "status": "active",
             "tasks": {"done": 1, "in_progress": 1, "total": 3},
             "metadata": {}})

    def test_show_json_tasks_are_null_without_a_checklist(self):
        self.make_change("feat", status="ready")
        self.assertEqual(
            self.json_out("show", "feat", "--json"),
            {"name": "feat", "kind": "change", "status": "ready",
             "tasks": None, "metadata": {}})

    def test_show_json_carries_the_plan_metadata(self):
        self.write_plan(
            "feat",
            "# feat\nStatus: ready\nEpic: reporting\nTheme: reliability\n\n"
            "## Idea\nA summary.\n")
        data = self.json_out("show", "feat", "--json")
        self.assertEqual(data["metadata"],
                         {"Epic": "reporting", "Theme": "reliability"})

    # -- repeated metadata keys (`Fixes:` is repeatable) ---------------------

    def test_repeated_metadata_key_keeps_every_text_line(self):
        # `Fixes:` is explicitly repeatable (shipd-spec-format
        # plan-header-metadata), so the flagless report must print one line per
        # occurrence — collapsing the pairs into a dict would drop all but the
        # last.
        self.write_plan(
            "feat",
            "# feat\nStatus: ready\nFixes: board-theme\nFixes: board-search\n\n"
            "## Idea\nA summary.\n")
        r = self.cli("show", "feat")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            r.stdout,
            "feat: ready\nFixes: board-theme\nFixes: board-search\n")

    def test_repeated_metadata_key_becomes_an_array_in_json(self):
        self.write_plan(
            "feat",
            "# feat\nStatus: ready\nFixes: board-theme\nFixes: board-search\n"
            "Theme: reliability\n\n## Idea\nA summary.\n")
        data = self.json_out("show", "feat", "--json")
        # A repeated key groups into its values in file order; a key appearing
        # once stays a plain string.
        self.assertEqual(data["metadata"],
                         {"Fixes": ["board-theme", "board-search"],
                          "Theme": "reliability"})

    def test_interleaved_repeated_keys_keep_their_file_order_in_text(self):
        # The pairs are ordered, not grouped, in the data layer — so a repeated
        # key split by another key still renders in file order.
        self.write_plan(
            "feat",
            "# feat\nStatus: ready\nFixes: board-theme\nTheme: reliability\n"
            "Fixes: board-search\n\n## Idea\nA summary.\n")
        r = self.cli("show", "feat")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            r.stdout,
            "feat: ready\nFixes: board-theme\nTheme: reliability\n"
            "Fixes: board-search\n")
        data = self.json_out("show", "feat", "--json")
        self.assertEqual(data["metadata"]["Fixes"],
                         ["board-theme", "board-search"])

    def test_epic_report_keeps_every_metadata_line(self):
        # The epic header reuses the plan header grammar, so its metadata is
        # carried as ordered pairs too — one text line per pair, in file order.
        self.make_epic("e", status="ready",
                       metadata=["Theme: reliability",
                                 "Initiative: mvp-readiness"])
        r = self.cli("epic-show", "e")
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(lines[1], "Theme: reliability")
        self.assertEqual(lines[2], "Initiative: mvp-readiness")
        data = self.json_out("epic-show", "e", "--json")
        self.assertEqual(data["metadata"],
                         {"Theme": "reliability",
                          "Initiative": "mvp-readiness"})

    def test_epic_report_keeps_a_repeated_metadata_key(self):
        # A key occurring twice in an epic header renders one text line per
        # occurrence (collapsing the pairs would drop the first) and groups
        # into its values in file order on the JSON path.
        self.make_epic("e", status="ready",
                       metadata=["Theme: reliability", "Theme: velocity",
                                 "Initiative: mvp-readiness"])
        r = self.cli("epic-show", "e")
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(lines[1:4],
                         ["Theme: reliability", "Theme: velocity",
                          "Initiative: mvp-readiness"])
        data = self.json_out("epic-show", "e", "--json")
        self.assertEqual(data["metadata"],
                         {"Theme": ["reliability", "velocity"],
                          "Initiative": "mvp-readiness"})

    def test_show_text_on_a_change_is_unchanged_without_the_flag(self):
        self.make_change(
            "feat", status="active",
            tasks="## 1\n- [x] 1.1 done\n- [ ] 1.2 todo\n- [~] 1.3 wip\n")
        r = self.cli("show", "feat")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "feat: active (1/3 tasks)\n")

    # -- show, the epic fallback -------------------------------------------

    def test_show_json_epic_fallback_matches_epic_show_json(self):
        self.make_epic("reporting", status="active",
                       metadata=["Theme: reliability"],
                       rows=[("m1", "A", ("low",) * 4)])
        self.assertEqual(self.json_out("show", "reporting", "--json"),
                         self.json_out("epic-show", "reporting", "--json"))

    # -- show, the workspace report ----------------------------------------

    def test_bare_show_json_is_the_workspace_report(self):
        self.make_epic("e1", status="ready",
                       metadata=["Initiative: mvp-readiness"],
                       rows=[("m1", "A", ("low",) * 4),
                             ("m2", "B", ("low",) * 4)])
        self.make_epic("e2", status="ready",
                       metadata=["Initiative: mvp-readiness"],
                       rows=[("m3", "C", ("low",) * 4)])
        self.make_change("solo", status="active")
        data = self.json_out("show", "--json")
        self.assertEqual(data["kind"], "workspace")
        self.assertEqual(data["totals"],
                         {"specs": 3, "epics": 2, "initiatives": 1})
        self.assertEqual(data["shipped"], {"done": 0, "total": 4})
        self.assertEqual(sorted(data["lanes"]),
                         ["building", "ready", "shipped", "unplanned"])
        self.assertEqual(
            data["lanes"]["building"],
            [{"epic": "standalone", "slug": "solo", "state": "active",
              "risk": "?", "worktree": False, "project": None}])
        self.assertEqual([row["slug"] for row in data["lanes"]["unplanned"]],
                         ["m1", "m2", "m3"])
        self.assertEqual([row["epic"] for row in data["lanes"]["unplanned"]],
                         ["e1", "e1", "e2"])

    def test_bare_show_json_totals_match_the_text_report(self):
        self.make_epic("e1", status="ready", rows=[("m1", "A", ("low",) * 4)])
        self.make_change("solo", status="active")
        data = self.json_out("show", "--json")
        self.assertEqual(self.report().splitlines()[0],
                         "%d specs · %d epics · %d initiatives"
                         % (data["totals"]["specs"], data["totals"]["epics"],
                            data["totals"]["initiatives"]))

    def test_bare_show_json_shipped_lane_carries_member_rows(self):
        self.make_epic("e1", status="active",
                       rows=[("m1", "A", ("low",) * 4)])
        self.make_completed("m1")
        data = self.json_out("show", "--json")
        self.assertEqual(data["shipped"], {"done": 1, "total": 1})
        self.assertEqual(
            data["lanes"]["shipped"],
            [{"epic": "e1", "slug": "m1", "state": "archived",
              "risk": "low", "worktree": False, "project": None}])

    def test_bare_show_json_marks_a_worktree_hosted_row(self):
        self.make_epic("e1", status="ready", rows=[("m1", "A", ("low",) * 4)])
        self.make_worktree_change("m1", "m1", "ready")
        data = self.json_out("show", "--json")
        self.assertEqual(
            data["lanes"]["ready"],
            [{"epic": "e1", "slug": "m1", "state": "ready",
              "risk": "low", "worktree": True, "project": None}])

    def test_bare_show_text_is_unchanged_without_the_flag(self):
        self.make_epic("e1", status="ready", rows=[("m1", "A", ("low",) * 4)])
        out = self.report()
        lines = out.splitlines()
        self.assertEqual(lines[0], "1 specs · 1 epics · 0 initiatives")
        self.assertEqual(lines[1], "shipped 0/1")
        self.assertEqual(lines[2], "")
        self.assertEqual(
            self.lane_headers(out),
            ["UNPLANNED (1)", "READY (0)", "BUILDING (0)", "SHIPPED (0)"])
        self.assertEqual(lines[4], "  %-20s %-22s %-12s risk %s"
                         % ("e1", "m1", "unplanned", "low"))

    # -- epic-show ----------------------------------------------------------

    def test_epic_show_json_carries_status_metadata_and_lanes(self):
        self.make_epic(
            "reporting", status="active",
            metadata=["Theme: reliability", "Initiative: mvp-readiness"],
            rows=[("csv-export", "CSV", ("low",) * 4),
                  ("pdf-export", "PDF", ("high",) * 4),
                  ("new-thing", "TBD", ("low", "low", "low", "medium"))])
        self.make_completed("csv-export")
        self.make_change("pdf-export", status="active")
        data = self.json_out("epic-show", "reporting", "--json")
        self.assertEqual(data["name"], "reporting")
        self.assertEqual(data["kind"], "epic")
        self.assertEqual(data["status"], "active")
        self.assertEqual(data["metadata"],
                         {"Theme": "reliability",
                          "Initiative": "mvp-readiness"})
        self.assertIsNone(data["worktree"])
        self.assertEqual(data["shipped"], {"done": 1, "total": 3})
        self.assertEqual(sorted(data["lanes"]),
                         ["building", "ready", "shipped", "unplanned"])
        self.assertEqual(
            data["lanes"]["shipped"],
            [{"slug": "csv-export", "state": "archived", "risk": "low",
              "worktree": False}])
        self.assertEqual(
            data["lanes"]["building"],
            [{"slug": "pdf-export", "state": "active", "risk": "high",
              "worktree": False}])
        self.assertEqual(
            data["lanes"]["unplanned"],
            [{"slug": "new-thing", "state": "unplanned", "risk": "medium",
              "worktree": False}])
        self.assertEqual(data["lanes"]["ready"], [])

    def test_epic_show_json_member_without_ratings_reports_question_mark(self):
        self.make_epic("e", status="ready", rows=[("member-a", "A", ())])
        data = self.json_out("epic-show", "e", "--json")
        self.assertEqual(data["lanes"]["unplanned"][0]["risk"], "?")

    def test_epic_show_json_names_the_hosting_worktree(self):
        self.make_worktree_epic(
            "epic-shipd-port", "shipd-port", status="active",
            rows=[("member-a", "A", ("low",) * 4)])
        data = self.json_out("epic-show", "shipd-port", "--json")
        self.assertEqual(data["worktree"], "epic-shipd-port")

    def test_epic_show_json_marks_a_worktree_derived_member(self):
        self.make_epic("e", status="ready",
                       rows=[("member-a", "A", ("low",) * 4)])
        self.make_worktree_change("member-a", "member-a", "ready")
        data = self.json_out("epic-show", "e", "--json")
        self.assertEqual(
            data["lanes"]["ready"],
            [{"slug": "member-a", "state": "ready", "risk": "low",
              "worktree": True}])

    def test_epic_show_text_is_unchanged_without_the_flag(self):
        self.make_epic("e", status="active",
                       metadata=["Theme: reliability"],
                       rows=[("member-a", "A", ("low", "low", "low", "high"))])
        r = self.cli("epic-show", "e")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            r.stdout,
            "e: active\nTheme: reliability\nshipped 0/1\n\n"
            "UNPLANNED (1)\n"
            "  %-22s %-12s risk %s\n"
            "READY (0)\nBUILDING (0)\nSHIPPED (0)\n"
            % ("member-a", "unplanned", "high"))

    # -- errors are unaffected by the flag ----------------------------------

    def test_status_json_on_an_unknown_name_matches_the_flagless_form(self):
        plain = self.cli("status", "no-such-thing")
        flagged = self.cli("status", "no-such-thing", "--json")
        self.assertEqual(plain.returncode, flagged.returncode)
        # A name matching nothing is a change with no plan: `?` either way.
        self.assertEqual(plain.stdout.strip(), "?")
        self.assertEqual(json.loads(flagged.stdout)["status"], "?")

    def test_a_fatal_error_still_prints_to_stderr_with_the_flag(self):
        r = self.cli("epic-show", "no-such-epic", "--json")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout, "")
        self.assertIn("Error:", r.stderr)
        # Byte-identical to the flagless refusal.
        plain = self.cli("epic-show", "no-such-epic")
        self.assertEqual(r.stderr, plain.stderr)


class LocateJsonTest(SpecStatusTestBase):
    """``locate --json`` emits the located blocks as a JSON array (spec-status
    json-output).

    Written test-first; expected to FAIL until the flag lands in
    ``spec_status.py`` (task 1.2)."""

    def make_worktree_change(self, worktree, change, status):
        cdir = os.path.join(
            self.root, ".worktrees", worktree, ".shipd", "planned", change)
        os.makedirs(cdir)
        with open(os.path.join(cdir, "plan.md"), "w", encoding="utf-8") as fh:
            fh.write("# %s\nStatus: %s\n\n## Idea\nA summary.\n"
                     % (change, status))
        return os.path.join(self.root, ".worktrees", worktree)

    def test_locate_json_is_an_array_of_rows(self):
        self.make_change("dark-mode", status="rejected")
        r = self.cli("locate", "dark-mode", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            json.loads(r.stdout),
            [{"change": "dark-mode", "root": os.path.abspath(self.root),
              "dir": os.path.join(".shipd", "planned", "dark-mode"),
              "status": "rejected", "project": None}])

    def test_locate_json_lists_root_before_worktree_matches(self):
        self.make_change("both", status="active")
        wt = self.make_worktree_change("member-a", "both", "ready")
        r = self.cli("locate", "both", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = json.loads(r.stdout)
        self.assertEqual([row["root"] for row in rows],
                         [os.path.abspath(self.root), os.path.abspath(wt)])
        self.assertEqual([row["status"] for row in rows], ["active", "ready"])
        # A match from the invocation root's own universe carries a null
        # project, worktree matches included.
        self.assertEqual([row["project"] for row in rows], [None, None])

    def test_locate_text_is_unchanged_without_the_flag(self):
        self.make_change("dark-mode", status="rejected")
        r = self.cli("locate", "dark-mode")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            r.stdout,
            "change: dark-mode\nroot: %s\ndir: %s\nstatus: rejected\n"
            % (os.path.abspath(self.root),
               os.path.join(".shipd", "planned", "dark-mode")))

    def test_locate_json_unknown_change_still_errors(self):
        r = self.cli("locate", "no-such-change", "--json")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout, "")
        self.assertIn("Error:", r.stderr)


class WorkspaceShowJsonTest(SpecStatusTestBase):
    """``workspace-show --json`` emits one object mirroring the text report's
    fields (spec-status json-output).

    Written test-first; expected to FAIL until the flag lands in
    ``spec_status.py`` (task 1.2)."""

    def write_brief(self, slug, status="open", project=None):
        bdir = os.path.join(self.root, ".shipd", "initiatives", slug)
        os.makedirs(bdir, exist_ok=True)
        header = ["# %s" % slug, "Status: %s" % status]
        if project is not None:
            header.append("Project: %s" % project)
        with open(os.path.join(bdir, "brief.md"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(header)
                     + "\n\nGoal prose.\n\n## Requirements\n\n- [ ] Do it\n")

    def _standard_workspace(self):
        os.makedirs(os.path.join(self.root, "present-repo"), exist_ok=True)
        self.declare_workspace({"focus": "alpha", "projects": {
            "alpha": {"repos": [
                {"path": "present-repo", "url": "git@example.com:p.git"},
                "absent-repo"]}}})
        self.write_brief("mvp-readiness", status="open", project="alpha")

    def test_workspace_show_json_mirrors_the_text_fields(self):
        self._standard_workspace()
        r = self.cli("workspace-show", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertEqual(data["workspace"], self.root)
        self.assertEqual(data["focus"], "alpha")
        self.assertEqual(data["projects"], [
            {"slug": "alpha",
             "repos": [{"path": "present-repo", "present": True,
                        "url": "git@example.com:p.git"},
                       {"path": "absent-repo", "present": False,
                        "url": None}],
             "context": False}])
        self.assertEqual(data["initiatives"], [
            {"slug": "mvp-readiness", "status": "open", "project": "alpha"}])
        self.assertTrue(data["implicit_default_project"])

    def test_workspace_show_json_focus_is_null_when_undeclared(self):
        self.declare_workspace({"projects": {}})
        r = self.cli("workspace-show", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertIsNone(data["focus"])
        self.assertEqual(data["projects"], [])
        self.assertEqual(data["initiatives"], [])

    def test_workspace_show_text_is_unchanged_without_the_flag(self):
        self._standard_workspace()
        r = self.cli("workspace-show")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            r.stdout,
            "workspace: %s\nfocus: alpha\nproject alpha:\n"
            "  repo: present-repo [url]\n  repo: absent-repo (absent)\n"
            "  context: no\ninitiatives:\n"
            "  mvp-readiness: open (Project: alpha)\n"
            "(this repository falls under the implicit default project)\n"
            % self.root)

    def test_workspace_show_json_without_a_workspace_still_errors(self):
        r = self.cli("workspace-show", "--json")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout, "")
        self.assertIn("no workspace", r.stderr.lower())


if __name__ == "__main__":
    unittest.main()
