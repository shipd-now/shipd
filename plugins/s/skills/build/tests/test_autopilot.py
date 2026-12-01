#!/usr/bin/env python3
"""Tests for autopilot.py — the epic autopilot driver.

Two layers, both free of live sessions: the pure member-selection / report /
dry-run logic here plus (further down) stage execution over injected
runner/gate/command seams. No test spawns a ``claude`` process — every session,
gate, and command boundary is injected.
"""

import contextlib
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "scripts"))
sys.path.insert(0, SCRIPTS)

import autopilot  # noqa: E402
import heartbeat  # noqa: E402
import session_driver  # noqa: E402
import spec_status as ss  # noqa: E402


# ---------------------------------------------------------------------------
# Fixture helpers
# ---------------------------------------------------------------------------

EPIC_HEADER = (
    "| Change | Description | Code | Integration | Unknowns | Risk |\n"
    "| --- | --- | --- | --- | --- | --- |\n")


def _create_argv(slug):
    """The argv the member-delivery step issues to create a worktree: the
    engine's ``worktree.py`` create path (worktree-hooks
    engine-worktree-create), so the repo's configured ``post-worktree-scripts``
    run before any stage executes in the new worktree. Resolved lazily, at call
    time, so it reads whatever the module under test declares."""
    return [sys.executable, autopilot.WORKTREE_PY, slug]


def _member_row(slug, risk, desc="a member"):
    return "| %s | %s | low | low | low | %s |\n" % (slug, desc, risk)


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def _make_epic(root, slug, rows, status="ready", after=None):
    """Write ``.shipd/epics/<slug>/epic.md`` with a stub table of ``rows`` —
    each a ``(member_slug, risk)`` pair. A non-None ``after`` mapping
    (``{member: [slugs]}``) adds the seventh ``After`` column."""
    header = EPIC_HEADER
    if after is not None:
        header = (
            "| Change | Description | Code | Integration | Unknowns | Risk "
            "| After |\n| --- | --- | --- | --- | --- | --- | --- |\n")
    body = ["# %s\n" % slug, "Status: %s\n" % status, "\n",
            "## Changes\n", "\n", header]
    for member, risk in rows:
        row = _member_row(member, risk)
        if after is not None:
            row = row.rstrip("\n") + " %s |\n" % ", ".join(
                after.get(member, []))
        body.append(row)
    _write(os.path.join(root, ".shipd", "epics", slug, "epic.md"), "".join(body))


def _plant_planned(root, slug, status):
    """Create a planned member change at ``status``."""
    _write(os.path.join(root, ".shipd", "planned", slug, "plan.md"),
           "# %s\nStatus: %s\n\n## Idea\n\nx\n" % (slug, status))


def _plant_archived(root, slug):
    os.makedirs(os.path.join(root, ".shipd", "completed", "001-" + slug),
                exist_ok=True)


class AutopilotTestBase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="autopilot-test-")
        self._base_home = tempfile.mkdtemp(prefix="autopilot-home-")
        self._old_home = os.environ.get("HOME")
        os.environ["HOME"] = self._base_home

    def tearDown(self):
        if self._old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = self._old_home
        shutil.rmtree(self._base_home, ignore_errors=True)
        shutil.rmtree(self.root, ignore_errors=True)


# ---------------------------------------------------------------------------
# Member selection and ordering (pure)
# ---------------------------------------------------------------------------

class SelectionTest(unittest.TestCase):
    def _m(self, slug, risk, state="unplanned", order=0):
        return autopilot.Member(slug=slug, description="", risk=risk,
                                 state=state, order=order)

    def test_orders_risk_ascending_with_table_order_ties(self):
        members = [
            self._m("hi", "high", order=0),
            self._m("lo", "low", order=1),
            self._m("mid", "medium", order=2),
            self._m("lo2", "low", order=3),
        ]
        to_drive, skipped = autopilot.select_and_order(members)
        self.assertEqual([m.slug for m in to_drive],
                         ["lo", "lo2", "mid", "hi"])
        self.assertEqual(skipped, [])

    def test_non_unplanned_members_are_skipped_under_state(self):
        members = [
            self._m("done", "low", state="archived", order=0),
            self._m("go", "low", state="unplanned", order=1),
            self._m("bounced", "high", state="rejected", order=2),
            self._m("building", "medium", state="active", order=3),
        ]
        to_drive, skipped = autopilot.select_and_order(members)
        self.assertEqual([m.slug for m in to_drive], ["go"])
        self.assertEqual({(m.slug, m.state) for m in skipped},
                         {("done", "archived"), ("bounced", "rejected"),
                          ("building", "active")})

    def test_all_ready_members_are_driven(self):
        members = [
            self._m("a", "high", state="ready", order=0),
            self._m("b", "low", state="ready", order=1),
        ]
        to_drive, skipped = autopilot.select_and_order(members)
        self.assertEqual([m.slug for m in to_drive], ["b", "a"])
        self.assertEqual(skipped, [])

    def test_ready_and_unplanned_share_one_risk_order(self):
        members = [
            self._m("hi", "high", state="ready", order=0),
            self._m("lo", "low", state="unplanned", order=1),
        ]
        to_drive, skipped = autopilot.select_and_order(members)
        self.assertEqual([m.slug for m in to_drive], ["lo", "hi"])
        self.assertEqual(skipped, [])

    def test_ready_dependency_orders_before_its_dependent(self):
        a = self._m("a", "high", state="ready", order=0)
        b = autopilot.Member(slug="b", description="", risk="low",
                             state="unplanned", order=1, after=["a"])
        to_drive, skipped = autopilot.select_and_order([a, b])
        self.assertEqual([m.slug for m in to_drive], ["a", "b"])
        self.assertEqual(skipped, [])

    def test_other_states_are_skipped_beside_a_ready_member(self):
        members = [
            self._m("d", "low", state="draft", order=0),
            self._m("r", "low", state="rejected", order=1),
            self._m("go", "low", state="ready", order=2),
            self._m("act", "low", state="active", order=3),
            self._m("arc", "low", state="archived", order=4),
        ]
        to_drive, skipped = autopilot.select_and_order(members)
        self.assertEqual([m.slug for m in to_drive], ["go"])
        self.assertEqual([(m.slug, m.state) for m in skipped],
                         [("d", "draft"), ("r", "rejected"),
                          ("act", "active"), ("arc", "archived")])

    def test_unplanned_only_states_skip_a_ready_member(self):
        members = [
            self._m("go", "low", state="unplanned", order=0),
            self._m("planned", "low", state="ready", order=1),
        ]
        to_drive, skipped = autopilot.select_and_order(
            members, states=("unplanned",))
        self.assertEqual([m.slug for m in to_drive], ["go"])
        self.assertEqual([m.slug for m in skipped], ["planned"])


class AfterOrderTest(AutopilotTestBase):
    """member-selection-and-order: the detached drive follows ``After`` layers,
    risk-ascending within a layer, and refuses a dependency cycle."""

    def test_declared_dependency_orders_the_drive(self):
        _make_epic(self.root, "ep", [("a", "high"), ("b", "low")],
                   after={"b": ["a"]})
        to_drive, _skipped = autopilot.select_and_order(
            autopilot.parse_members(self.root, "ep"))
        self.assertEqual([m.slug for m in to_drive], ["a", "b"])

    def test_no_after_column_keeps_risk_order(self):
        _make_epic(self.root, "ep",
                   [("hi", "high"), ("lo", "low"), ("mid", "medium")])
        to_drive, _skipped = autopilot.select_and_order(
            autopilot.parse_members(self.root, "ep"))
        self.assertEqual([m.slug for m in to_drive], ["lo", "mid", "hi"])

    def test_cycle_refuses_selection(self):
        _make_epic(self.root, "ep", [("x", "low"), ("y", "low")],
                   after={"x": ["y"], "y": ["x"]})
        with self.assertRaises(autopilot.AutopilotError) as ctx:
            autopilot.select_and_order(
                autopilot.parse_members(self.root, "ep"))
        self.assertIn("x -> y -> x", str(ctx.exception))

    def test_dry_run_prints_after_order_label(self):
        _make_epic(self.root, "ep", [("a", "high"), ("b", "low")],
                   after={"b": ["a"]})
        buf = io.StringIO()
        old_stdout = sys.stdout
        sys.stdout = buf
        try:
            rc = autopilot.main(["ep", "--root", self.root, "--dry-run"])
        finally:
            sys.stdout = old_stdout
        self.assertEqual(rc, 0)
        self.assertIn("Member order (After, then risk ascending):",
                      buf.getvalue())


# ---------------------------------------------------------------------------
# parse_members reads risk from the stub table
# ---------------------------------------------------------------------------

class ParseMembersTest(AutopilotTestBase):
    def test_reads_risk_and_derives_state(self):
        _make_epic(self.root, "ep",
                   [("m-un", "high"), ("m-rej", "low"), ("m-arch", "medium")])
        _plant_planned(self.root, "m-rej", "rejected")
        _plant_archived(self.root, "m-arch")
        members = autopilot.parse_members(self.root, "ep")
        by = {m.slug: m for m in members}
        self.assertEqual(by["m-un"].risk, "high")
        self.assertEqual(by["m-un"].state, "unplanned")
        self.assertEqual(by["m-rej"].state, "rejected")
        self.assertEqual(by["m-arch"].state, "archived")


# ---------------------------------------------------------------------------
# Wave computation: plan waves, capability-disjoint build waves, the CLI
# ---------------------------------------------------------------------------

class _FakeGit:
    """A ``command_fn`` standing in for git in the merged-into-base check.
    ``git rev-parse --verify --quiet <ref>`` answers rc 0 for every ref in
    ``refs``; ``git ls-tree --name-only <ref> -- .shipd/completed/`` answers
    ``listing`` (one entry per line). ``git rev-parse --show-toplevel``
    answers ``toplevel``, or the parent of ``cwd`` when it is ``None``.
    ``fail_all`` makes every call rc 1. Every call is recorded in ``calls`` as
    ``(argv, cwd)``."""

    def __init__(self, listing=(), refs=("origin/main", "main"),
                 fail_all=False, toplevel=None):
        self.listing = list(listing)
        self.refs = set(refs)
        self.fail_all = fail_all
        self.toplevel = toplevel
        self.calls = []

    def __call__(self, cmd, cwd):
        self.calls.append((list(cmd), cwd))
        if self.fail_all:
            return 1, "", "fatal"
        if cmd == ["git", "rev-parse", "--show-toplevel"]:
            top = self.toplevel if self.toplevel is not None \
                else os.path.dirname(cwd)
            return 0, top + "\n", ""
        if cmd[:4] == ["git", "rev-parse", "--verify", "--quiet"]:
            return (0, cmd[4] + "\n", "") if cmd[4] in self.refs \
                else (1, "", "")
        if cmd[:3] == ["git", "ls-tree", "--name-only"]:
            if cmd[3] not in self.refs:
                return 128, "", "fatal: not a tree"
            return 0, "".join(e + "\n" for e in self.listing), ""
        return 1, "", "unexpected command"


class MergedIntoBaseTest(AutopilotTestBase):
    """member-wave-scheduling: a dependency counts as merged exactly when the
    base branch's tree holds a ``completed/<prefix>-<slug>`` entry."""

    def test_date_prefixed_entry_is_merged(self):
        git = _FakeGit([".shipd/completed/2026-10-15-a"])
        self.assertTrue(autopilot._merged_into_base(git, self.root, "a"))
        ls = [c for c, _cwd in git.calls if c[1] == "ls-tree"]
        self.assertEqual(
            ls, [["git", "ls-tree", "--name-only", "origin/main", "--",
                  ".shipd/completed/"]])
        ls_cwd = [cwd for c, cwd in git.calls if c[1] == "ls-tree"]
        self.assertEqual(ls_cwd, [self.root])

    def test_suffix_match_is_not_merged(self):
        git = _FakeGit([".shipd/completed/2026-10-15-extra-a"])
        self.assertFalse(autopilot._merged_into_base(git, self.root, "a"))

    def test_sequence_prefixed_entry_is_merged(self):
        git = _FakeGit([".shipd/completed/001-a"])
        self.assertTrue(autopilot._merged_into_base(git, self.root, "a"))

    def test_content_directory_outside_git_raises(self):
        git = _FakeGit([".shipd/completed/001-a"], fail_all=True)
        with self.assertRaises(autopilot.AutopilotError) as ctx:
            autopilot._merged_into_base(git, self.root, "a")
        self.assertIn(autopilot.sc.specs_dir(self.root), str(ctx.exception))
        self.assertIn("'a'", str(ctx.exception))

    def test_unresolvable_base_ref_is_not_merged(self):
        git = _FakeGit([".shipd/completed/001-a"], refs=())
        self.assertFalse(autopilot._merged_into_base(git, self.root, "a"))

    def test_failing_tree_read_raises_with_the_cause(self):
        inner = _FakeGit([".shipd/completed/001-a"])

        def git(cmd, cwd):
            if cmd[:2] == ["git", "ls-tree"]:
                return 128, "", "fatal: not a tree"
            return inner(cmd, cwd)

        with self.assertRaises(autopilot.AutopilotError) as ctx:
            autopilot._merged_into_base(git, self.root, "a")
        self.assertIn("'a'", str(ctx.exception))
        self.assertIn("fatal: not a tree", str(ctx.exception))

    def test_falls_back_to_local_main(self):
        git = _FakeGit([".shipd/completed/001-a"], refs=("main",))
        self.assertTrue(autopilot._merged_into_base(git, self.root, "a"))
        ls = [c for c, _cwd in git.calls if c[1] == "ls-tree"]
        self.assertEqual(len(ls), 1)
        self.assertEqual(ls[0][3], "main")


class ExternalStoreDependencyTest(AutopilotTestBase):
    """merged-dependency-check: with ``store_root`` declared, the check reads
    the store's own repository, not the consuming repository."""

    def _git(self, cwd, *args):
        subprocess.run(["git"] + list(args), cwd=cwd, check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _layout(self, store_is_git=True):
        _write(os.path.join(self.root, ".shipd-config.json"),
               json.dumps({"store_root": "specs"}))
        code = os.path.join(self.root, "code")
        store = os.path.join(self.root, "specs")
        os.makedirs(code)
        os.makedirs(store)
        self._git(code, "init", "-b", "main")
        self._git(code, "-c", "user.name=t", "-c", "user.email=t@t",
                  "commit", "--allow-empty", "-m", "init")
        if store_is_git:
            self._git(store, "init", "-b", "main")
        entry = os.path.join(autopilot.sc.specs_dir(code), "completed",
                             "2026-01-01-change-a")
        _write(os.path.join(entry, "plan.md"), "# change-a\n")
        if store_is_git:
            self._git(store, "add", "-A")
            self._git(store, "-c", "user.name=t", "-c", "user.email=t@t",
                      "commit", "-m", "entry")
        return code

    def test_store_base_releases_a_dependency(self):
        code = self._layout()
        self.assertTrue(autopilot._merged_into_base(
            autopilot._run_command, code, "change-a"))
        self.assertFalse(autopilot._merged_into_base(
            autopilot._run_command, code, "change-z"))

    def test_store_outside_git_raises(self):
        code = self._layout(store_is_git=False)
        with self.assertRaises(autopilot.AutopilotError) as ctx:
            autopilot._merged_into_base(
                autopilot._run_command, code, "change-a")
        self.assertIn("change-a", str(ctx.exception))


class WaveTest(AutopilotTestBase):
    def plant_ready(self, slug, caps, under=None):
        """Plant a ``ready`` planned member change carrying ``caps`` as its
        delta capability directories — under the temp root's content directory,
        or, when ``under`` names a ``.worktrees`` entry, under that worktree's,
        so the hosting-root resolution is exercised for real."""
        host = self.root if under is None else os.path.join(
            self.root, ".worktrees", under)
        base = os.path.join(host, ".shipd", "planned", slug)
        _write(os.path.join(base, "plan.md"),
               "# %s\nStatus: ready\n\n## Idea\n\nx\n" % slug)
        _write(os.path.join(base, "tasks.md"),
               "## 1. Work\n\n- [ ] 1.1 do the work\n")
        for cap in caps:
            _write(os.path.join(base, "specs", cap, "spec.md"),
                   "## ADDED Requirements\n\n### Requirement: %s\nid: %s\n"
                   % (cap, cap))

    def _slugs(self, result):
        return [[m["slug"] for m in w["members"]] for w in result["waves"]]

    def test_plan_waves_chunk_risk_ascending(self):
        _make_epic(self.root, "ep", [("hi", "high"), ("lo1", "low"),
                                     ("lo2", "low"), ("mid", "medium")])
        result = autopilot.compute_waves(self.root, "ep", 2)
        self.assertEqual(self._slugs(result), [["lo1", "lo2"], ["mid", "hi"]])
        self.assertEqual([w["stage"] for w in result["waves"]],
                         ["plan", "plan"])
        self.assertEqual([w["index"] for w in result["waves"]], [1, 2])
        self.assertEqual(result["parallel"], 2)
        self.assertEqual(result["epic"], "ep")
        # An unplanned member has no capabilities to read yet.
        self.assertEqual(result["waves"][0]["members"][0]["capabilities"], [])
        self.assertEqual(result["waves"][0]["members"][0]["risk"], "low")

    def test_declared_dependencies_layer_plan_waves(self):
        _make_epic(self.root, "ep",
                   [("a", "low"), ("b", "low"), ("c", "low"), ("d", "low"),
                    ("e", "low")],
                   after={"b": ["a"], "c": ["b"], "d": ["b"], "e": ["b"]})
        result = autopilot.compute_waves(self.root, "ep", 3)
        self.assertEqual(self._slugs(result), [["a"], ["b"], ["c", "d", "e"]])
        self.assertEqual([w["stage"] for w in result["waves"]],
                         ["plan"] * 3)
        by = {m["slug"]: m for w in result["waves"] for m in w["members"]}
        self.assertEqual(by["a"]["after"], [])
        self.assertEqual(by["c"]["after"], ["b"])

    def test_satisfied_dependency_does_not_block(self):
        _make_epic(self.root, "ep", [("a", "low"), ("b", "low")],
                   after={"b": ["a"]})
        self.plant_ready("a", ["x"])
        result = autopilot.compute_waves(self.root, "ep", 3)
        self.assertEqual(self._slugs(result), [["b"], ["a"]])
        self.assertEqual([w["stage"] for w in result["waves"]],
                         ["plan", "build"])

    def test_cycle_refuses_waves(self):
        _make_epic(self.root, "ep",
                   [("x", "low"), ("y", "low"), ("z", "low")],
                   after={"x": ["y"], "y": ["x"]})
        with self.assertRaises(autopilot.AutopilotError) as ctx:
            autopilot.compute_waves(self.root, "ep", 3)
        self.assertIn("x -> y -> x", str(ctx.exception))
        out, err = io.StringIO(), io.StringIO()
        old_stdout, old_stderr = sys.stdout, sys.stderr
        sys.stdout, sys.stderr = out, err
        try:
            rc = autopilot.main(["ep", "--root", self.root, "--waves"])
        finally:
            sys.stdout, sys.stderr = old_stdout, old_stderr
        self.assertEqual(rc, 1)
        self.assertIn("x -> y -> x", err.getvalue())
        self.assertNotIn("wave", out.getvalue())

    def test_empty_after_column_chunks_by_risk(self):
        _make_epic(self.root, "ep", [("hi", "high"), ("lo1", "low"),
                                     ("lo2", "low"), ("mid", "medium")],
                   after={})
        result = autopilot.compute_waves(self.root, "ep", 2)
        self.assertEqual(self._slugs(result), [["lo1", "lo2"], ["mid", "hi"]])
        self.assertEqual(result["waves"][0]["members"][0]["after"], [])

    def test_print_waves_shows_after(self):
        _make_epic(self.root, "ep", [("a", "low"), ("b", "low")],
                   after={"b": ["a"]})
        lines = []
        autopilot._print_waves(
            autopilot.compute_waves(self.root, "ep", 3), out=lines.append)
        self.assertTrue(any("after a" in ln for ln in lines))

    def test_unmerged_dependency_blocks_a_build_wave(self):
        _make_epic(self.root, "ep", [("a", "low"), ("b", "low")],
                   after={"b": ["a"]})
        self.plant_ready("a", ["x"])
        self.plant_ready("b", ["y"])
        result = autopilot.compute_waves(self.root, "ep", 3,
                                         command_fn=_FakeGit([]))
        self.assertEqual(self._slugs(result), [["a"]])
        self.assertEqual(result["waves"][0]["stage"], "build")
        self.assertEqual(result["blocked"],
                         [{"member": "b", "waiting_on": ["a"]}])
        self.assertEqual(result["skipped"], [])

    def test_failed_dependency_check_raises(self):
        _make_epic(self.root, "ep", [("a", "low"), ("b", "low")],
                   after={"b": ["a"]})
        self.plant_ready("a", ["x"])
        self.plant_ready("b", ["y"])
        with self.assertRaises(autopilot.AutopilotError):
            autopilot.compute_waves(self.root, "ep", 3,
                                    command_fn=_FakeGit([], fail_all=True))

    def test_merged_dependency_releases_its_dependent(self):
        _make_epic(self.root, "ep", [("a", "low"), ("b", "low")],
                   after={"b": ["a"]})
        self.plant_ready("a", ["x"])
        self.plant_ready("b", ["y"])
        git = _FakeGit([".shipd/completed/2026-10-15-a"])
        result = autopilot.compute_waves(self.root, "ep", 3, command_fn=git)
        self.assertEqual(self._slugs(result), [["a", "b"]])
        self.assertEqual(result["blocked"], [])

    def test_suffix_match_does_not_release(self):
        _make_epic(self.root, "ep", [("a", "low"), ("b", "low")],
                   after={"b": ["a"]})
        self.plant_ready("a", ["x"])
        self.plant_ready("b", ["y"])
        git = _FakeGit([".shipd/completed/2026-10-15-extra-a"])
        result = autopilot.compute_waves(self.root, "ep", 3, command_fn=git)
        self.assertEqual(result["blocked"],
                         [{"member": "b", "waiting_on": ["a"]}])

    def test_merged_check_is_cached_per_dependency(self):
        _make_epic(self.root, "ep",
                   [("a", "low"), ("b", "low"), ("c", "low")],
                   after={"b": ["a"], "c": ["a"]})
        self.plant_ready("a", ["x"])
        self.plant_ready("b", ["y"])
        self.plant_ready("c", ["z"])
        git = _FakeGit([])
        result = autopilot.compute_waves(self.root, "ep", 3, command_fn=git)
        self.assertEqual([e["member"] for e in result["blocked"]], ["b", "c"])
        self.assertEqual(
            len([c for c, _cwd in git.calls if c[1] == "ls-tree"]), 1)

    def test_print_waves_shows_blocked(self):
        _make_epic(self.root, "ep", [("a", "low"), ("b", "low")],
                   after={"b": ["a"]})
        self.plant_ready("a", ["x"])
        self.plant_ready("b", ["y"])
        lines = []
        autopilot._print_waves(
            autopilot.compute_waves(self.root, "ep", 3,
                                    command_fn=_FakeGit([])),
            out=lines.append)
        self.assertTrue(any("blocked: b (waiting on a)" in ln
                            for ln in lines))

    def test_disjoint_capabilities_share_a_build_wave(self):
        _make_epic(self.root, "ep",
                   [("a", "low"), ("b", "low"), ("c", "low")])
        self.plant_ready("a", ["x"])
        self.plant_ready("b", ["y"])
        self.plant_ready("c", ["x", "z"])
        result = autopilot.compute_waves(self.root, "ep", 3)
        self.assertEqual([w["stage"] for w in result["waves"]],
                         ["build", "build"])
        self.assertEqual(self._slugs(result), [["a", "b"], ["c"]])
        by = {m["slug"]: m for w in result["waves"] for m in w["members"]}
        self.assertEqual(by["c"]["capabilities"], ["x", "z"])
        self.assertEqual(result["skipped"], [])
        self.assertEqual(result["blocked"], [])

    def test_cap_splits_a_wave(self):
        rows = [("m1", "low"), ("m2", "low"), ("m3", "low"), ("m4", "low")]
        _make_epic(self.root, "ep", rows)
        for i, (slug, _risk) in enumerate(rows, start=1):
            self.plant_ready(slug, ["cap%d" % i])
        result = autopilot.compute_waves(self.root, "ep", 3)
        self.assertEqual([len(w["members"]) for w in result["waves"]], [3, 1])
        self.assertEqual(self._slugs(result), [["m1", "m2", "m3"], ["m4"]])

    def test_capabilities_read_from_hosting_worktree(self):
        _make_epic(self.root, "ep", [("wt-mem", "low")])
        self.plant_ready("wt-mem", ["alpha", "beta"], under="wt-mem")
        result = autopilot.compute_waves(self.root, "ep", 3)
        self.assertEqual(self._slugs(result), [["wt-mem"]])
        self.assertEqual(result["waves"][0]["stage"], "build")
        self.assertEqual(result["waves"][0]["members"][0]["capabilities"],
                         ["alpha", "beta"])

    def test_parallel_one_is_serial(self):
        _make_epic(self.root, "ep", [("u-hi", "high"), ("u-lo", "low"),
                                     ("r-hi", "high"), ("r-lo", "low")])
        self.plant_ready("r-hi", ["p"])
        self.plant_ready("r-lo", ["q"])
        result = autopilot.compute_waves(self.root, "ep", 1)
        self.assertEqual(self._slugs(result),
                         [["u-lo"], ["u-hi"], ["r-lo"], ["r-hi"]])
        self.assertEqual([w["stage"] for w in result["waves"]],
                         ["plan", "plan", "build", "build"])
        self.assertEqual([w["index"] for w in result["waves"]], [1, 2, 3, 4])

    def test_waves_cli_drives_nothing(self):
        _make_epic(self.root, "ep", [("a", "low"), ("b", "high")])
        self.plant_ready("b", ["x"])
        buf = io.StringIO()
        old_stdout = sys.stdout
        sys.stdout = buf
        try:
            rc = autopilot.main(
                ["ep", "--root", self.root, "--waves", "--json"])
        finally:
            sys.stdout = old_stdout
        self.assertEqual(rc, 0)
        payload = json.loads(buf.getvalue().strip())
        self.assertEqual(payload["epic"], "ep")
        self.assertEqual(payload["parallel"], 3)
        self.assertEqual([[m["slug"] for m in w["members"]]
                          for w in payload["waves"]], [["a"], ["b"]])
        self.assertEqual(payload["skipped"], [])
        self.assertEqual(payload["blocked"], [])
        # Nothing was driven: no heartbeat directory, no worktree, no report.
        self.assertFalse(
            os.path.isdir(os.path.join(self.root, ".shipd", "autopilot")))
        self.assertFalse(os.path.isdir(os.path.join(self.root, ".worktrees")))


# ---------------------------------------------------------------------------
# run(): dry-run, max-members, and report accounting (injected member driver)
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Launch preflight (epic-autopilot launch-preflight)
# ---------------------------------------------------------------------------

def _make_preflight_epic(root, slug, rows, status="ready", after=None):
    """Write a lint-clean epic: the stub table of :func:`_make_epic` under the
    sections the epic linter requires."""
    header = EPIC_HEADER
    if after is not None:
        header = (
            "| Change | Description | Code | Integration | Unknowns | Risk "
            "| After |\n| --- | --- | --- | --- | --- | --- | --- |\n")
    body = ["# %s\n" % slug, "Status: %s\n" % status, "\n",
            "## Introduction\n", "\n", "One sentence.\n", "\n",
            "### Non-goals\n", "\n", "- Nothing more.\n", "\n",
            "## Decisions\n", "\n", "One sentence.\n", "\n",
            "## Design\n", "\n", "One sentence.\n", "\n",
            "## Changes\n", "\n", header]
    for member, risk in rows:
        row = _member_row(member, risk)
        if after is not None:
            row = row.rstrip("\n") + " %s |\n" % ", ".join(
                after.get(member, []))
        body.append(row)
    _write(os.path.join(root, ".shipd", "epics", slug, "epic.md"), "".join(body))


def _plant_stamped(root, slug, status="ready", under=None,
                   gated_hash="0123456789ab", modifies=(), cites=()):
    """Plant a planned member at ``status`` carrying a plan stamp, ``modifies``
    delta ``(capability, req_id, op)`` entries and ``cites`` backticked paths."""
    host = root if under is None else os.path.join(root, ".worktrees", under)
    base = os.path.join(host, ".shipd", "planned", slug)
    stamp = ""
    if gated_hash is not None:
        stamp = "Planned-at: %s\nGated-hash: %s\n" % ("a" * 40, gated_hash)
    _write(os.path.join(base, "plan.md"),
           "# %s\nStatus: %s\n%s\n## Idea\n\nx\n" % (slug, status, stamp))
    _write(os.path.join(base, "tasks.md"),
           "## 1. Work\n\n- [ ] 1.1 [req: x] do it %s\n"
           % " ".join("`%s`" % c for c in cites))
    for cap, req_id, op in modifies:
        if op == "RENAMED":
            body = "- FROM: %s\n- TO: %s-new\n" % (req_id, req_id)
        else:
            body = "### Requirement: %s\nid: %s\n" % (req_id, req_id)
            if op in ("MODIFIED", "REMOVED"):
                body += "base: 000000000000\n"
        _write(os.path.join(base, "specs", cap, "spec.md"),
               "## %s Requirements\n\n%s" % (op, body))


class _PreflightCommands:
    """The preflight's command seam: records ``(cmd, cwd)``, answers the
    ``--check``, ``drift`` and ``doctor`` runs from scripted results."""

    def __init__(self, check=None, drift=(0, "", ""), doctor=(0, "", "")):
        self.check = check or {}
        self.drift = drift
        self.doctor = doctor
        self.calls = []

    def __call__(self, cmd, cwd):
        self.calls.append((cmd, cwd))
        if "--check" in cmd:
            slug = cmd[cmd.index("--check") - 3]
            return self.check.get(slug, (0, "PASS (check)", ""))
        if "drift" in cmd:
            return self.drift
        if cmd[-1] == "doctor":
            return self.doctor
        return 0, "", ""


_DOCTOR_OK = (0, "ok git — found\ndoctor: ok\n", "")


class PreflightTest(AutopilotTestBase):
    def _run(self, slug="ep", commands=None):
        return autopilot.compute_preflight(
            self.root, slug, command_fn=commands or _PreflightCommands(
                doctor=_DOCTOR_OK))

    def _line(self, result, check):
        return next(c for c in result["checks"] if c["check"] == check)

    def _green(self, **kwargs):
        _make_preflight_epic(self.root, "ep", [("a", "low"), ("b", "low")],
                             **kwargs)
        _plant_stamped(self.root, "a", modifies=[("cap", "r-a", "MODIFIED")],
                       cites=["src/a.py"])
        _plant_stamped(self.root, "b", modifies=[("cap", "r-b", "MODIFIED")],
                       cites=["src/b.py"])

    def test_green_rubric(self):
        self._green()
        result = self._run()
        self.assertEqual({c["level"] for c in result["checks"]}, {"ok"})
        self.assertFalse(result["failed"])
        self.assertEqual(result["problems"], 0)
        self.assertEqual(
            [c["check"] for c in result["checks"]],
            list(autopilot.PREFLIGHT_CHECKS) + ["doctor:git"])

    def test_draft_epic_fails_status(self):
        self._green(status="draft")
        line = self._line(self._run(), "epic-status")
        self.assertEqual(line["level"], "fail")
        self.assertIn("epic-set-status", line["detail"])

    def test_lint_failure(self):
        _make_epic(self.root, "ep", [("a", "low")])
        self.assertEqual(self._line(self._run(), "epic-lint")["level"], "fail")

    def test_cycle_fails_but_rubric_prints(self):
        _make_preflight_epic(self.root, "ep", [("x", "low"), ("y", "low")],
                             after={"x": ["y"], "y": ["x"]})
        result = self._run()
        line = self._line(result, "after-cycle")
        self.assertEqual(line["level"], "fail")
        self.assertIn("x -> y -> x", line["detail"])
        self.assertIn("doctor:git", [c["check"] for c in result["checks"]])
        self.assertTrue(result["failed"])

    def test_unplanned_and_draft_members_fail(self):
        _make_preflight_epic(self.root, "ep", [("a", "low"), ("b", "low")])
        _plant_stamped(self.root, "b", status="draft")
        line = self._line(self._run(), "members")
        self.assertEqual(line["level"], "fail")
        self.assertIn("unplanned: ", line["detail"])
        self.assertIn("draft: ", line["detail"])
        self.assertIn("/s:epic-grill ep", line["detail"])

    def test_rejected_member_names_plan(self):
        _make_preflight_epic(self.root, "ep", [("a", "low")])
        _plant_stamped(self.root, "a", status="rejected")
        line = self._line(self._run(), "members")
        self.assertEqual(line["level"], "fail")
        self.assertIn("/s:plan a", line["detail"])

    def test_active_member_warns(self):
        _make_preflight_epic(self.root, "ep", [("a", "low")])
        _plant_stamped(self.root, "a", status="active")
        self.assertEqual(self._line(self._run(), "members")["level"], "warn")

    def test_missing_epic_raises(self):
        with self.assertRaises(autopilot.AutopilotError):
            self._run("nosuch")

    # -- gate, drift, doctor ------------------------------------------------

    def test_gated_hash_mismatch_feeds_gated_hash_only(self):
        self._green()
        cmds = _PreflightCommands(doctor=_DOCTOR_OK, check={"a": (
            2, "REJECTED (check): ... (1 finding(s)):\n- gated-hash mismatch: "
               "plan.md was edited after it was gated (stamp a, content b); "
               "re-gate with spec_gate.py a\n", "")})
        result = self._run(commands=cmds)
        line = self._line(result, "gated-hash")
        self.assertEqual(line["level"], "fail")
        self.assertIn("spec_gate.py a", line["detail"])
        self.assertEqual(self._line(result, "gate-check")["level"], "ok")

    def test_gate_finding_fails_gate_check(self):
        self._green()
        cmds = _PreflightCommands(doctor=_DOCTOR_OK, check={"a": (
            2, "REJECTED (check): ... (1 finding(s)):\n- tasks.md cites "
               "nope.py, which does not exist\n", "")})
        line = self._line(self._run(commands=cmds), "gate-check")
        self.assertEqual(line["level"], "fail")
        self.assertIn("a", line["detail"])
        self.assertIn("nope.py", line["detail"])

    def test_gate_exit_other_fails(self):
        self._green()
        cmds = _PreflightCommands(doctor=_DOCTOR_OK,
                                  check={"a": (1, "", "Error: boom")})
        line = self._line(self._run(commands=cmds), "gate-check")
        self.assertEqual(line["level"], "fail")
        self.assertIn("exit 1", line["detail"])

    def test_missing_gated_hash_warns(self):
        _make_preflight_epic(self.root, "ep", [("a", "low")])
        _plant_stamped(self.root, "a", gated_hash=None)
        line = self._line(self._run(), "gated-hash")
        self.assertEqual(line["level"], "warn")
        self.assertIn("a", line["detail"])

    def test_check_runs_from_hosting_root(self):
        _make_preflight_epic(self.root, "ep", [("a", "low"), ("b", "low")])
        _plant_stamped(self.root, "a")
        _plant_stamped(self.root, "b", under="wt")
        cmds = _PreflightCommands(doctor=_DOCTOR_OK)
        self._run(commands=cmds)
        wt = os.path.join(self.root, ".worktrees", "wt")
        self.assertIn(([sys.executable, autopilot.GATE_PY, "b", "--root", wt,
                        "--check"], wt), cmds.calls)
        self.assertIn(([sys.executable, autopilot.GATE_PY, "a", "--root",
                        self.root, "--check"], self.root), cmds.calls)

    def test_drift_warns(self):
        self._green()
        payload = json.dumps({
            "epic": "ep", "base": {"ref": "main", "sha": "x"},
            "members": [
                {"change": "a", "findings": [{"kind": "file-drift"},
                                             {"kind": "file-drift"},
                                             {"kind": "symbol-gone"}]},
                {"change": "b", "findings": []}], "skipped": []})
        cmds = _PreflightCommands(doctor=_DOCTOR_OK, drift=(4, payload, ""))
        line = self._line(self._run(commands=cmds), "drift")
        self.assertEqual(line["level"], "warn")
        self.assertIn("a (file-drift 2, symbol-gone 1)", line["detail"])
        self.assertIn("/s:drift ep", line["detail"])
        self.assertNotIn("b (", line["detail"])
        self.assertIn(([sys.executable, autopilot.STATUS_PY, "--root",
                        self.root, "drift", "--epic", "ep", "--json"],
                       self.root), cmds.calls)

    def test_drift_error_fails_and_clean_is_ok(self):
        self._green()
        cmds = _PreflightCommands(doctor=_DOCTOR_OK,
                                  drift=(1, "", "Error: unknown base"))
        self.assertEqual(
            self._line(self._run(commands=cmds), "drift")["level"], "fail")
        clean = json.dumps({"epic": "ep", "members": [], "skipped": []})
        cmds = _PreflightCommands(doctor=_DOCTOR_OK, drift=(0, clean, ""))
        self.assertEqual(
            self._line(self._run(commands=cmds), "drift")["level"], "ok")

    def test_doctor_lines_relayed_with_prefix(self):
        self._green()
        cmds = _PreflightCommands(doctor=(
            0, "ok git — found\nwarn protection — unprotected\n"
               "doctor: 1 problem(s)\n", ""))
        result = self._run(commands=cmds)
        self.assertIn({"level": "ok", "check": "doctor:git",
                       "detail": "found"}, result["checks"])
        self.assertIn({"level": "warn", "check": "doctor:protection",
                       "detail": "unprotected"}, result["checks"])
        for c in result["checks"]:
            self.assertNotIn("problem(s)", c["detail"])
            self.assertNotEqual(c["check"], "doctor:")
        self.assertIn(([sys.executable, autopilot.SHIPD_BIN, "doctor"],
                       self.root), cmds.calls)

    def test_doctor_fail_fails_rubric(self):
        self._green()
        cmds = _PreflightCommands(doctor=(
            1, "fail gh — not authenticated\ndoctor: 1 problem(s)\n", ""))
        result = self._run(commands=cmds)
        self.assertEqual(self._line(result, "doctor:gh")["level"], "fail")
        self.assertTrue(result["failed"])

    def test_doctor_without_lines_fails(self):
        self._green()
        cmds = _PreflightCommands(doctor=(127, "", "no such file"))
        result = self._run(commands=cmds)
        line = self._line(result, "doctor")
        self.assertEqual(line["level"], "fail")
        self.assertIn("no such file", line["detail"])

    # -- overlap and pipeline -----------------------------------------------

    def _pair(self, a_mod=(), b_mod=(), a_cites=(), b_cites=(), after=None):
        _make_preflight_epic(self.root, "ep", [("a", "low"), ("b", "low")],
                             after=after)
        _plant_stamped(self.root, "a", modifies=a_mod, cites=a_cites)
        _plant_stamped(self.root, "b", modifies=b_mod, cites=b_cites)

    def test_shared_requirement_fails(self):
        mod = [("cap", "req-one", "MODIFIED")]
        self._pair(a_mod=mod, b_mod=mod)
        line = self._line(self._run(), "overlap-requirements")
        self.assertEqual(line["level"], "fail")
        self.assertIn("a & b: cap/req-one", line["detail"])

    def test_edge_orders_pair(self):
        mod = [("cap", "req-one", "MODIFIED")]
        self._pair(a_mod=mod, b_mod=mod, after={"b": ["a"]})
        self.assertEqual(
            self._line(self._run(), "overlap-requirements")["level"], "ok")

    def test_removed_and_renamed_count(self):
        self._pair(a_mod=[("cap", "req-one", "MODIFIED")],
                   b_mod=[("cap", "req-one", "REMOVED")])
        self.assertEqual(
            self._line(self._run(), "overlap-requirements")["level"], "fail")
        self._pair(a_mod=[("cap", "req-one", "MODIFIED")],
                   b_mod=[("cap", "req-one", "RENAMED")])
        self.assertEqual(
            self._line(self._run(), "overlap-requirements")["level"], "fail")

    def test_transitive_path_orders(self):
        _make_preflight_epic(
            self.root, "ep", [("a", "low"), ("b", "low"), ("c", "low")],
            after={"b": ["a"], "c": ["b"]})
        mod = [("cap", "req-one", "MODIFIED")]
        _plant_stamped(self.root, "a", modifies=mod, cites=["src/e.py"])
        _plant_stamped(self.root, "b")
        _plant_stamped(self.root, "c", modifies=mod, cites=["src/e.py"])
        result = self._run()
        self.assertEqual(self._line(result, "overlap-requirements")["level"],
                         "ok")
        self.assertEqual(self._line(result, "overlap-files")["level"], "ok")

    def test_shared_file_warns_only(self):
        self._pair(a_cites=["src/engine.py"], b_cites=["src/engine.py"])
        result = self._run()
        line = self._line(result, "overlap-files")
        self.assertEqual(line["level"], "warn")
        self.assertIn("a & b: src/engine.py", line["detail"])
        self.assertFalse(result["failed"])
        self.assertEqual(result["problems"], 1)

    def test_exempt_and_artefact_paths_ignored(self):
        self._pair(
            a_cites=["plugins/s/.claude-plugin/plugin.json", "artefacts/x.md"],
            b_cites=["plugins/s/.claude-plugin/plugin.json", "artefacts/x.md"])
        self.assertEqual(self._line(self._run(), "overlap-files")["level"],
                         "ok")

    def test_draft_member_still_overlaps(self):
        _make_preflight_epic(self.root, "ep", [("a", "low"), ("b", "low")])
        mod = [("cap", "req-one", "MODIFIED")]
        _plant_stamped(self.root, "a", modifies=mod)
        _plant_stamped(self.root, "b", status="draft", modifies=mod)
        self.assertEqual(
            self._line(self._run(), "overlap-requirements")["level"], "fail")

    def test_pipeline_ok_and_invalid(self):
        self._green()
        line = self._line(self._run(), "pipeline")
        self.assertEqual(line["level"], "ok")
        self.assertIn("6 entries", line["detail"])
        self.assertIn("source: default", line["detail"])
        _write(os.path.join(self.root, ".shipd-config.json"), json.dumps(
            {"autonomous-pipeline": [{"stage": "build", "validater": False}]}))
        line = self._line(self._run(), "pipeline")
        self.assertEqual(line["level"], "fail")
        self.assertIn("validater", line["detail"])

    # -- CLI ----------------------------------------------------------------

    def _main(self, argv):
        fake = _PreflightCommands(doctor=_DOCTOR_OK)
        original = autopilot._run_command
        autopilot._run_command = fake
        buf = io.StringIO()
        old = sys.stdout
        sys.stdout = buf
        try:
            code = autopilot.main(["ep", "--root", self.root] + argv)
        finally:
            sys.stdout = old
            autopilot._run_command = original
        return code, buf.getvalue()

    def test_cli_green(self):
        self._green()
        code, out = self._main(["--preflight"])
        self.assertEqual(code, 0)
        self.assertTrue(out.rstrip().endswith("preflight: ok"))

    def test_cli_failure(self):
        _make_preflight_epic(self.root, "ep", [("a", "low")])
        code, out = self._main(["--preflight"])
        self.assertEqual(code, 1)
        self.assertTrue(any(ln.startswith("fail members — ")
                            for ln in out.splitlines()))
        self.assertTrue(out.rstrip().endswith("preflight: 1 problem(s)"))

    def test_cli_json(self):
        _make_preflight_epic(self.root, "ep", [("a", "low")])
        code, out = self._main(["--preflight", "--json"])
        data = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual(set(data),
                         {"epic", "checks", "problems", "failed"})
        self.assertTrue(data["failed"])

    def test_cli_exclusive_modes(self):
        self._green()
        for extra in (["--waves"], ["--dry-run"], ["--member", "a"]):
            with self.assertRaises(SystemExit) as ctx:
                with contextlib.redirect_stderr(io.StringIO()):
                    self._main(["--preflight"] + extra)
            self.assertEqual(ctx.exception.code, 2)

    def test_cli_writes_nothing(self):
        self._green()
        self._main(["--preflight"])
        self.assertFalse(os.path.exists(
            os.path.join(self.root, ".shipd", "autopilot")))
        self.assertFalse(os.path.exists(os.path.join(self.root, ".worktrees")))


class HarnessSelectionTest(AutopilotTestBase):
    """The run selects a session runner by harness id."""

    def test_the_report_names_the_default_harness(self):
        _make_epic(self.root, "ep", [("a", "low")])
        report = autopilot.run(
            self.root, "ep",
            member_driver=lambda *a, **k: autopilot.MemberResult(
                outcome="shipped"),
            sync_fn=lambda *a, **k: None, out=lambda *_: None)
        self.assertEqual(report["harness"], "claude")

    def test_the_report_names_the_selected_harness(self):
        _make_epic(self.root, "ep", [("a", "low")])
        report = autopilot.run(
            self.root, "ep", harness="opencode",
            member_driver=lambda *a, **k: autopilot.MemberResult(
                outcome="shipped"),
            sync_fn=lambda *a, **k: None, out=lambda *_: None)
        self.assertEqual(report["harness"], "opencode")

    def test_the_dry_run_names_the_harness(self):
        _make_epic(self.root, "ep", [("a", "low")])
        lines = []
        autopilot.run(self.root, "ep", dry_run=True, harness="opencode",
                      out=lines.append)
        self.assertIn("Harness: opencode", "\n".join(lines))

    def test_the_harness_reaches_the_session_runner(self):
        captured = {}

        def fake_run_turn(prompt, cwd, resume_id=None, timeout=None,
                          harness=None, binary=None, effort=None,
                          plugin_dir=None, extra_args=None, env=None):
            captured["harness"] = harness
            return True, None, "sess-1"

        real = session_driver.run_turn
        session_driver.run_turn = fake_run_turn
        try:
            session_fn = autopilot._make_session_fn(None, "opencode")
            session_fn("custom", "m", os.getcwd(), "do it", 10, 0)
        finally:
            session_driver.run_turn = real
        self.assertEqual(captured["harness"], "opencode")


class ModelEffortTest(AutopilotTestBase):
    """The run resolves each stage's effort level, and the config overrides."""

    def _shipped(self, *a, **k):
        return autopilot.MemberResult(outcome="shipped")

    def _report(self, **kwargs):
        return autopilot.run(self.root, "ep", member_driver=self._shipped,
                             sync_fn=lambda *a, **k: None,
                             out=lambda *_: None, **kwargs)

    def test_the_report_carries_the_stage_levels(self):
        _make_epic(self.root, "ep", [("a", "low")])
        report = self._report()
        self.assertEqual(report["stage_effort"],
                         dict(autopilot.sc.STAGE_EFFORT))
        self.assertEqual(report["models"], {})
        self.assertIsNone(report["model_base"])

    def test_declared_overrides_reach_the_report(self):
        _make_epic(self.root, "ep", [("a", "low")])
        with open(os.path.join(self.root, ".shipd-config.json"), "w",
                  encoding="utf-8") as fh:
            json.dump({"models": {"high": "big"}, "model": "p/m"}, fh)
        report = self._report()
        self.assertEqual(report["models"], {"high": "big"})
        self.assertEqual(report["model_base"], "p/m")

    def test_the_dry_run_prints_the_stage_levels(self):
        _make_epic(self.root, "ep", [("a", "low")])
        lines = []
        autopilot.run(self.root, "ep", dry_run=True, out=lines.append)
        text = "\n".join(lines)
        self.assertIn("Stage levels:", text)
        self.assertIn("plan: high", text)
        self.assertIn("build: medium", text)

    def test_a_stage_resolves_to_its_level(self):
        self.assertEqual(autopilot.sc.resolve_effort("plan"), "high")
        self.assertEqual(autopilot.sc.resolve_effort("gate"), "low")



class RunTest(AutopilotTestBase):
    def test_dry_run_drives_nothing(self):
        _make_epic(self.root, "ep", [("a", "low"), ("b", "high")])
        calls = []
        lines = []

        def spy_driver(root, epic, member, pipeline):
            calls.append(member.slug)
            return autopilot.MemberResult(outcome="shipped")

        autopilot.run(self.root, "ep", dry_run=True, member_driver=spy_driver,
                      out=lines.append)
        self.assertEqual(calls, [])  # nothing driven
        text = "\n".join(lines)
        # Member order (risk-ascending) and the resolved pipeline both printed.
        self.assertIn("a", text)
        self.assertIn("b", text)
        self.assertIn("plan", text)

    def _recording_run(self):
        """Run the epic with a driver that records each pipeline it receives;
        return ``(pipelines by slug, report)``."""
        received = {}

        def driver(root, epic, member, pipeline, heartbeat=None):
            received[member.slug] = [e.get("stage") for e in pipeline]
            return autopilot.MemberResult(outcome="shipped",
                                          pr_url="http://pr/" + member.slug)

        report = autopilot.run(self.root, "ep", member_driver=driver,
                               sync_fn=lambda *a, **k: None,
                               out=lambda *_: None)
        return received, report

    def test_ready_member_enters_at_build(self):
        _make_epic(self.root, "ep", [("a", "low")])
        _plant_planned(self.root, "a", "ready")
        received, _report = self._recording_run()
        stages = received["a"]
        self.assertEqual(stages[0], "build")
        self.assertNotIn("plan", stages)
        self.assertNotIn("gate", stages)

    def test_unplanned_member_enters_at_plan(self):
        _make_epic(self.root, "ep", [("a", "low")])
        received, _report = self._recording_run()
        stages = received["a"]
        self.assertEqual(stages[0], "plan")
        self.assertIn("gate", stages)
        self.assertIn("build", stages)

    def test_all_ready_epic_drives_every_member(self):
        _make_epic(self.root, "ep", [("a", "low"), ("b", "high")])
        _plant_planned(self.root, "a", "ready")
        _plant_planned(self.root, "b", "ready")
        received, report = self._recording_run()
        self.assertEqual(sorted(received), ["a", "b"])
        self.assertEqual(report["skipped"], [])

    def test_dry_run_names_each_entry_stage(self):
        _make_epic(self.root, "ep", [("a", "low"), ("b", "low")])
        _plant_planned(self.root, "b", "ready")
        lines = []
        autopilot.run(self.root, "ep", dry_run=True, out=lines.append)
        self.assertIn("  a (risk low, from plan)", lines)
        self.assertIn("  b (risk low, from build)", lines)

    def _after_run(self, a_result):
        _make_epic(self.root, "ep", [("a", "low"), ("b", "low")],
                   after={"b": ["a"]})
        calls = []

        def driver(root, epic, member, pipeline, heartbeat=None):
            calls.append(member.slug)
            if member.slug == "a":
                if heartbeat is not None:
                    heartbeat.member_started("a")
                    heartbeat.member_finished("a", a_result)
                return a_result
            return autopilot.MemberResult(outcome="shipped")

        lines = []
        report = autopilot.run(self.root, "ep", member_driver=driver,
                               sync_fn=lambda *a, **k: None, out=lines.append)
        return calls, report, lines

    def test_dependent_of_a_parked_member_is_not_driven(self):
        calls, report, _lines = self._after_run(autopilot.MemberResult(
            outcome="needs_human", stage="build", reason="grade unmet",
            session_id="sess-a"))
        self.assertEqual(calls, ["a"])
        b = next(r for r in report["needs_human"] if r["member"] == "b")
        self.assertEqual(b["stage"], "dependency")
        self.assertIn("a", b["reason"])
        self.assertIn("needs_human", b["reason"])
        self.assertIsNone(b["session_id"])
        with open(os.path.join(self.root, ".shipd", "autopilot",
                               "ep-heartbeat.json"), encoding="utf-8") as fh:
            roster = {r["slug"]: r["state"] for r in json.load(fh)["roster"]}
        self.assertEqual(roster["b"], "needs-human")

    def test_dependent_of_a_shipped_member_is_driven(self):
        calls, _report, _lines = self._after_run(
            autopilot.MemberResult(outcome="shipped"))
        self.assertEqual(calls, ["a", "b"])

    def test_dependent_of_a_drafted_member_waits(self):
        calls, report, lines = self._after_run(
            autopilot.MemberResult(outcome="drafted", pr_url="http://pr/a"))
        self.assertEqual(calls, ["a"])
        b = next(r for r in report["needs_human"] if r["member"] == "b")
        self.assertEqual(b["stage"], "dependency")
        b_line = next(l for l in lines if l.startswith("needs-human: b"))
        self.assertNotIn("claude --resume", b_line)

    def test_max_members_reaches_one_rest_unreached(self):
        _make_epic(self.root, "ep",
                   [("a", "low"), ("b", "medium"), ("c", "high")])
        calls = []

        def driver(root, epic, member, pipeline, heartbeat=None):
            calls.append(member.slug)
            return autopilot.MemberResult(outcome="shipped",
                                          pr_url="http://pr/" + member.slug)

        report = autopilot.run(self.root, "ep", max_members=1,
                               member_driver=driver, out=lambda *_: None)
        self.assertEqual(calls, ["a"])  # only the first, lowest-risk member
        self.assertEqual([r["member"] for r in report["shipped"]], ["a"])
        self.assertEqual({r["member"] for r in report["unreached"]},
                         {"b", "c"})

    def test_report_accounts_for_every_member(self):
        _make_epic(self.root, "ep",
                   [("ship", "low"), ("bad", "low"), ("hitl", "medium"),
                    ("later", "high"), ("skip", "low")])
        _plant_planned(self.root, "skip", "rejected")  # already in-flight

        outcomes = {
            "ship": autopilot.MemberResult(outcome="shipped",
                                           pr_url="http://pr/ship"),
            "bad": autopilot.MemberResult(outcome="rejected", stage="gate",
                                          reason="insufficient context"),
            "hitl": autopilot.MemberResult(outcome="needs_human", stage="build",
                                           reason="grade unmet",
                                           session_id="sess-9"),
        }

        def driver(root, epic, member, pipeline, heartbeat=None):
            return outcomes[member.slug]

        report = autopilot.run(self.root, "ep", max_members=3,
                               member_driver=driver, sync_fn=lambda *a, **k: None,
                               out=lambda *_: None)

        self.assertEqual([r["member"] for r in report["shipped"]], ["ship"])
        self.assertEqual(report["shipped"][0]["pr_url"], "http://pr/ship")
        self.assertEqual([r["member"] for r in report["rejected"]], ["bad"])
        self.assertEqual([r["member"] for r in report["needs_human"]], ["hitl"])
        self.assertEqual(report["needs_human"][0]["session_id"], "sess-9")
        self.assertEqual([r["member"] for r in report["skipped"]], ["skip"])
        self.assertEqual([r["member"] for r in report["skipped"]][0], "skip")
        self.assertEqual([r["member"] for r in report["unreached"]], ["later"])

        # Every one of the five members is accounted for exactly once.
        seen = []
        for bucket in ("shipped", "rejected", "needs_human", "skipped",
                       "unreached"):
            seen += [r["member"] for r in report[bucket]]
        self.assertEqual(sorted(seen),
                         ["bad", "hitl", "later", "ship", "skip"])

    def test_rejected_report_entry_carries_session_id(self):
        _make_epic(self.root, "ep", [("bad", "low")])

        def driver(root, epic, member, pipeline, heartbeat=None):
            return autopilot.MemberResult(
                outcome="rejected", stage="gate",
                reason="context insufficient after oracle enrichment",
                session_id="sess-enrich-7")

        report = autopilot.run(self.root, "ep", member_driver=driver,
                               sync_fn=lambda *a, **k: None, out=lambda *_: None)
        self.assertEqual(report["rejected"][0]["session_id"], "sess-enrich-7")

    def test_summary_prints_resume_pointer_for_rejected_with_session(self):
        report = {
            "epic": "ep", "shipped": [], "needs_human": [], "skipped": [],
            "unreached": [],
            "rejected": [{"member": "bad", "stage": "gate",
                          "reason": "context insufficient after oracle "
                                    "enrichment", "session_id": "sess-enrich-7"}],
        }
        lines = []
        autopilot._summarize(report, lines.append)
        text = "\n".join(lines)
        self.assertIn("claude --resume sess-enrich-7", text)

    def test_needs_human_without_session_omits_resume_pointer(self):
        report = {
            "epic": "ep", "shipped": [], "rejected": [], "skipped": [],
            "unreached": [],
            "needs_human": [{"member": "stuck", "stage": "worktree",
                             "reason": "worktree creation failed",
                             "session_id": None}],
        }
        lines = []
        autopilot._summarize(report, lines.append)
        text = "\n".join(lines)
        self.assertIn("needs-human: stuck", text)
        self.assertIn("worktree creation failed", text)
        self.assertNotIn("claude --resume", text)

    def test_needs_human_with_session_keeps_resume_pointer(self):
        report = {
            "epic": "ep", "shipped": [], "rejected": [], "skipped": [],
            "unreached": [],
            "needs_human": [{"member": "stuck", "stage": "build",
                             "reason": "three strikes",
                             "session_id": "sess-9"}],
        }
        lines = []
        autopilot._summarize(report, lines.append)
        self.assertIn("claude --resume sess-9", "\n".join(lines))

    def test_preflight_refuses_non_ready_epic(self):
        _make_epic(self.root, "ep", [("a", "low")], status="draft")
        with self.assertRaises(autopilot.AutopilotError):
            autopilot.run(self.root, "ep", member_driver=lambda *a: None,
                          out=lambda *_: None)


# ---------------------------------------------------------------------------
# Epic close-out sync (_default_sync_fn over a faked _run_command)
# ---------------------------------------------------------------------------


class _FakeRunCommand:
    """Records (argv, cwd) calls and returns scripted (rc, out, err) tuples."""

    def __init__(self, results):
        self.calls = []
        self.results = list(results)

    def __call__(self, cmd, cwd):
        self.calls.append((cmd, cwd))
        if self.results:
            return self.results.pop(0)
        return 0, "", ""


class CloseOutSyncTest(unittest.TestCase):
    def run_sync(self, results):
        fake = _FakeRunCommand(results)
        original = autopilot._run_command
        autopilot._run_command = fake
        lines = []
        try:
            autopilot._default_sync_fn("/repo", "ep", lines.append)
        finally:
            autopilot._run_command = original
        return fake, lines

    def test_close_out_worktree_is_created_fresh(self):
        # The close-out must never adopt a stale local change/epic-close-<slug>
        # branch left by an earlier run, so the helper carries --fresh.
        fake, _lines = self.run_sync(
            [(0, "", ""), (0, "active", ""), (0, "", "")])
        self.assertEqual(
            fake.calls[0][0],
            [autopilot.WORKTREE_SH, "epic-close-ep", "--fresh"])

    def test_sync_invocation_places_root_before_subcommand(self):
        fake, _lines = self.run_sync(
            [(0, "", ""), (0, "active", ""), (0, "", "")])
        argv = fake.calls[1][0]
        self.assertIn("--root", argv)
        self.assertIn("epic-sync", argv)
        self.assertLess(argv.index("--root"), argv.index("epic-sync"))

    def test_noop_sync_removes_worktree_and_branch(self):
        wt = os.path.join("/repo", ".worktrees", "epic-close-ep")
        fake, _lines = self.run_sync(
            [(0, "", ""), (0, "active", ""), (0, "", "")])
        flat = [c[0] for c in fake.calls if isinstance(c[0], list)]
        self.assertIn(["git", "worktree", "remove", wt], flat)
        self.assertIn(["git", "branch", "-D", "change/epic-close-ep"], flat)

    def test_written_sync_names_worktree_and_keeps_it(self):
        wt = os.path.join("/repo", ".worktrees", "epic-close-ep")
        fake, lines = self.run_sync(
            [(0, "", ""), (0, "complete", ""),
             (0, " M .shipd/epics/ep/epic.md\n", "")])
        self.assertTrue(any(wt in ln for ln in lines))
        flat = [c[0] for c in fake.calls if isinstance(c[0], list)]
        self.assertNotIn(["git", "worktree", "remove", wt], flat)

    def test_failed_worktree_creation_skips_sync(self):
        fake, lines = self.run_sync([(1, "", "boom")])
        self.assertEqual(len(fake.calls), 1)
        self.assertTrue(
            any("epic close-out skipped" in ln for ln in lines))

    def test_failed_sync_keeps_worktree(self):
        wt = os.path.join("/repo", ".worktrees", "epic-close-ep")
        fake, _lines = self.run_sync(
            [(0, "", ""), (2, "", "usage: spec_status.py ...")])
        self.assertEqual(len(fake.calls), 2)
        flat = [c[0] for c in fake.calls if isinstance(c[0], list)]
        self.assertNotIn(["git", "worktree", "remove", wt], flat)


# ---------------------------------------------------------------------------
# Per-member stage execution (injected runner / gate / command seams)
# ---------------------------------------------------------------------------

def _member(slug="m", risk="low"):
    return autopilot.Member(slug=slug, description="", risk=risk,
                            state="unplanned", order=0)


def _verdict_json(member, verdict, reason="r", contradicts=None,
                  revise=None):
    """A /s:drift --json object carrying one verdict for ``member`` (``holds``
    is reported under ``clean``)."""
    if verdict == "holds":
        return json.dumps({"verdicts": [], "clean": [member], "error": None})
    return json.dumps({"verdicts": [
        {"member": member, "verdict": verdict, "reason": reason,
         "contradicts": contradicts, "revise": revise}],
        "clean": [], "error": None})


class _Seams:
    """Configurable fakes for the drive_member seams."""

    def __init__(self, gate_rc=0, gate_rcs=None, session_plan=None,
                 session_build=None, session_review=None, session_enrich=None,
                 session_replan=None, drift=(0, "", ""), judge=None,
                 completed=()):
        self.commands = []          # list of (cmd, cwd)
        self.gate_calls = []        # list of (member, cwd, base)
        self.judgements = []        # list of (member, prompt)
        self.drift = drift
        self.judge = judge
        self.completed = tuple(completed)
        self._judge_n = 0
        self.sessions = []          # list of (stage, member, prompt)
        # Every session call's full argument record: one dict per call carrying
        # the stage plus the per-stage knobs the driver resolved for it.
        self.session_calls = []
        self.gate_rc = gate_rc
        # ``gate_rcs`` (when given) is a per-call sequence; the last value
        # sticks once exhausted, so the gate is deterministic across re-runs.
        self.gate_rcs = list(gate_rcs) if gate_rcs is not None else None
        # Each may be a callable(attempt)->(ok, sid, failure) or None (default ok).
        self.session_plan = session_plan
        self.session_build = session_build
        self.session_review = session_review
        self.session_enrich = session_enrich
        self.session_replan = session_replan
        self._counts = {}

    def command_fn(self, cmd, cwd):
        self.commands.append((cmd, cwd))
        # The real worktree create path creates the member's worktree
        # directory; mirror that so the vanished-worktree detection has a dir
        # to lose.
        if isinstance(cmd, list) and cmd[:2] == _create_argv("")[:2]:
            os.makedirs(os.path.join(cwd, ".worktrees", cmd[2]), exist_ok=True)
            return 0, "", ""
        # The epic close-out still creates its worktree through the bash
        # helper directly.
        if isinstance(cmd, list) and cmd and cmd[0] == autopilot.WORKTREE_SH:
            os.makedirs(os.path.join(cwd, ".worktrees", cmd[1]), exist_ok=True)
            return 0, "", ""
        # The pre-build drift verb answers the configured (rc, out, err).
        if isinstance(cmd, list) and len(cmd) > 4 and cmd[4] == "drift":
            return self.drift
        # The content directory's repository, for the dependency check.
        if isinstance(cmd, list) and cmd == ["git", "rev-parse",
                                             "--show-toplevel"]:
            return 0, os.path.dirname(cwd) + "\n", ""
        # The base tree's completed/ listing, for the dependency check.
        if isinstance(cmd, list) and cmd[:2] == ["git", "ls-tree"]:
            return 0, "".join(".shipd/completed/001-%s\n" % c
                              for c in self.completed), ""
        # The final-resolution PR probe: answer merged by default, so a
        # full pass ships unless a test overrides this fake to say otherwise.
        if isinstance(cmd, list) and cmd[:3] == ["gh", "pr", "view"]:
            return 0, "http://pr/m\tMERGED\n", ""
        return 0, "", ""

    def gate_fn(self, member, cwd, base=None):
        self.gate_calls.append((member, cwd, base))
        if self.gate_rcs:
            rc = self.gate_rcs[0]
            if len(self.gate_rcs) > 1:
                self.gate_rcs = self.gate_rcs[1:]
            return rc
        return self.gate_rc

    def session_fn(self, stage, member, cwd, prompt, timeout, max_resumes,
                   on_session=None, effort=None):
        self.sessions.append((stage, member, prompt))
        self.session_calls.append(
            {"stage": stage, "timeout": timeout, "max_resumes": max_resumes,
             "model": effort})
        n = self._counts.get(stage, 0) + 1
        self._counts[stage] = n
        behavior = (self.session_plan if stage == "plan"
                    else self.session_build if stage == "build"
                    else self.session_review if stage == "review"
                    else self.session_enrich if stage == "enrich"
                    else self.session_replan if stage == "replan" else None)
        result = behavior(n) if behavior is not None else (
            True, "sess-%s-%d" % (stage, n), None)
        # Mirror the real seam: surface the session id mid-drive.
        if on_session is not None and result[1] is not None:
            on_session(result[1])
        return result

    def judge_fn(self, member, cwd, prompt, timeout, effort=None,
                 on_session=None):
        self.judgements.append((member, prompt))
        self._judge_n += 1
        n = self._judge_n
        result = (self.judge(n) if self.judge is not None else
                  (True, "sess-drift-%d" % n, None,
                   _verdict_json(member, "holds")))
        if on_session is not None and result[1] is not None:
            on_session(result[1])
        return result

    def drive(self, pipeline, root, member=None, **kwargs):
        return autopilot.drive_member(
            root, "ep", member or _member(), pipeline,
            session_fn=self.session_fn, gate_fn=self.gate_fn,
            command_fn=self.command_fn, judge_fn=self.judge_fn,
            out=lambda *_: None, **kwargs)


class StageExecutionTest(AutopilotTestBase):
    PGB = [{"stage": "plan"}, {"stage": "gate"}, {"stage": "build"}]

    def test_full_pass_ships_via_helper_worktree(self):
        s = _Seams()
        result = s.drive(self.PGB, self.root)
        self.assertEqual(result.outcome, "shipped")
        # The worktree came from the engine's worktree create path, so the
        # repo's configured post-worktree-scripts ran before the first stage.
        first_cmd = s.commands[0][0]
        self.assertEqual(first_cmd, _create_argv("m"))
        self.assertTrue(first_cmd[1].endswith("worktree.py"), first_cmd)
        self.assertEqual([st for st, _m, _p in s.sessions], ["plan", "build"])
        self.assertEqual(len(s.gate_calls), 1)

    def test_full_pass_with_unmerged_pr_parks_needs_human_at_merge(self):
        # The pipeline completes with the worktree still present, but the PR
        # it opened has not merged: this is a stalled/timed-out ship, not a
        # success, so the member parks rather than recording `shipped`.
        s = _Seams()

        def command_fn(cmd, cwd):
            s.commands.append((cmd, cwd))
            if isinstance(cmd, list) and cmd[:2] == _create_argv("")[:2]:
                os.makedirs(os.path.join(cwd, ".worktrees", cmd[2]),
                            exist_ok=True)
                return 0, "", ""
            if isinstance(cmd, list) and cmd[:3] == ["gh", "pr", "view"]:
                return 0, "http://pr/m\tOPEN\n", ""
            return 0, "", ""

        result = autopilot.drive_member(
            self.root, "ep", _member(), self.PGB,
            session_fn=s.session_fn, gate_fn=s.gate_fn,
            command_fn=command_fn, out=lambda *_: None)
        self.assertEqual(result.outcome, "needs_human")
        self.assertNotEqual(result.outcome, "shipped")
        self.assertEqual(result.stage, "merge")
        self.assertEqual(result.pr_url, "http://pr/m")
        self.assertEqual(result.session_id, "sess-build-1")  # last session
        # This is the worktree-present path, not the vanished-worktree one.
        self.assertTrue(
            os.path.isdir(os.path.join(self.root, ".worktrees", "m")))

    def test_gate_exit_2_parks_rejected_after_one_enrichment(self):
        # A persistent context rejection parks the member — but only after the
        # single oracle-backed enrichment attempt and its re-gate.
        s = _Seams(gate_rc=2)
        result = s.drive(self.PGB, self.root)
        self.assertEqual(result.outcome, "rejected")
        self.assertEqual(result.stage, "gate")
        self.assertEqual(len(s.gate_calls), 2)  # initial rejection + re-gate
        # One enrichment session ran between them; build never did.
        self.assertEqual([st for st, _m, _p in s.sessions], ["plan", "enrich"])

    def test_skipped_gate_runs_no_gate(self):
        s = _Seams()
        pipeline = [{"stage": "plan"}, {"stage": "gate", "skip": True},
                    {"stage": "build"}]
        result = s.drive(pipeline, self.root)
        self.assertEqual(result.outcome, "shipped")
        self.assertEqual(s.gate_calls, [])

    def test_replaced_build_runs_command_not_session(self):
        s = _Seams()
        pipeline = [{"stage": "plan"}, {"stage": "gate"},
                    {"stage": "build",
                     "replace": {"command": "touch built.txt",
                                 "fallback": "skip"}}]
        result = s.drive(pipeline, self.root)
        self.assertEqual(result.outcome, "shipped")
        # The build ran as a command, not a session.
        self.assertIn("touch built.txt", [c for c, _cwd in s.commands])
        self.assertEqual([st for st, _m, _p in s.sessions], ["plan"])

    def test_custom_step_runs_in_worktree_at_position(self):
        s = _Seams()
        pipeline = [{"stage": "plan"}, {"stage": "gate"}, {"stage": "build"},
                    {"custom": "smoke", "command": "echo hi"},
                    {"stage": "review"}]
        result = s.drive(pipeline, self.root)
        self.assertEqual(result.outcome, "shipped")
        worktree = os.path.join(self.root, ".worktrees", "m")
        custom = [(c, cwd) for c, cwd in s.commands if c == "echo hi"]
        self.assertEqual(custom, [("echo hi", worktree)])

    def test_tools_binding_appears_in_prompt(self):
        s = _Seams()
        pipeline = [{"stage": "plan",
                     "tools": [{"name": "web-search", "fallback": "builtin"}]},
                    {"stage": "gate"}, {"stage": "build"}]
        s.drive(pipeline, self.root)
        plan_prompt = next(p for st, _m, p in s.sessions if st == "plan")
        self.assertIn("web-search", plan_prompt)
        self.assertIn("builtin", plan_prompt)

    def test_stage_fails_twice_then_passes(self):
        def plan_behavior(attempt):
            if attempt < 3:
                return False, "sess-p%d" % attempt, "boom %d" % attempt
            return True, "sess-p3", None

        s = _Seams(session_plan=plan_behavior)
        result = s.drive(self.PGB, self.root)
        self.assertEqual(result.outcome, "shipped")
        # Plan was retried to a third, passing attempt; build then ran.
        plan_sessions = [st for st, _m, _p in s.sessions if st == "plan"]
        self.assertEqual(len(plan_sessions), 3)
        self.assertIn("build", [st for st, _m, _p in s.sessions])

    def test_three_failures_park_needs_human_with_last_session(self):
        def build_behavior(attempt):
            return False, "sess-b%d" % attempt, "grade unmet %d" % attempt

        s = _Seams(session_build=build_behavior)
        result = s.drive(self.PGB, self.root)
        self.assertEqual(result.outcome, "needs_human")
        self.assertEqual(result.stage, "build")
        self.assertIsNotNone(result.reason)
        self.assertEqual(result.session_id, "sess-b3")  # the most recent
        # Exactly three build attempts.
        build_sessions = [st for st, _m, _p in s.sessions if st == "build"]
        self.assertEqual(len(build_sessions), 3)


# ---------------------------------------------------------------------------
# Per-stage driver knobs: an entry's `autopilot` block replaces the fixed
# three-strike budget and the run-global session budgets for that stage
# (epic-autopilot per-stage-driver-knobs, three-strike-parking,
# oracle-gate-enrichment).
# ---------------------------------------------------------------------------

class StageKnobsTest(AutopilotTestBase):
    PGB = [{"stage": "plan"}, {"stage": "gate"}, {"stage": "build"}]

    def _pipeline(self, build_entry):
        return [{"stage": "plan"}, {"stage": "gate"}, build_entry]

    def test_one_attempt_build_parks_on_first_failure(self):
        def build_behavior(attempt):
            return False, "sess-b%d" % attempt, "grade unmet %d" % attempt

        s = _Seams(session_build=build_behavior)
        result = s.drive(
            self._pipeline({"stage": "build", "autopilot": {"attempts": 1}}),
            self.root)
        self.assertEqual(result.outcome, "needs_human")
        self.assertEqual(result.stage, "build")
        self.assertEqual(result.session_id, "sess-b1")
        self.assertEqual(
            [st for st, _m, _p in s.sessions if st == "build"], ["build"])

    def test_two_attempts_let_a_second_try_succeed(self):
        def build_behavior(attempt):
            if attempt == 1:
                return False, "sess-b1", "transient"
            return True, "sess-b%d" % attempt, None

        s = _Seams(session_build=build_behavior)
        result = s.drive(
            self._pipeline({"stage": "build", "autopilot": {"attempts": 2}}),
            self.root)
        self.assertEqual(result.outcome, "shipped")
        self.assertEqual(
            len([st for st, _m, _p in s.sessions if st == "build"]), 2)

    def test_custom_step_attempts_govern_its_command_retries(self):
        s = _Seams()

        def command_fn(cmd, cwd):
            s.commands.append((cmd, cwd))
            if isinstance(cmd, list) and cmd[:2] == _create_argv("")[:2]:
                os.makedirs(os.path.join(cwd, ".worktrees", cmd[2]),
                            exist_ok=True)
                return 0, "", ""
            if cmd == "false":
                return 1, "", "nope"
            if isinstance(cmd, list) and cmd[:3] == ["gh", "pr", "view"]:
                return 0, "http://pr/m\tMERGED\n", ""
            return 0, "", ""

        pipeline = self.PGB + [
            {"custom": "smoke", "command": "false",
             "autopilot": {"attempts": 1}}]
        result = autopilot.drive_member(
            self.root, "ep", _member(), pipeline,
            session_fn=s.session_fn, gate_fn=s.gate_fn,
            command_fn=command_fn, out=lambda *_: None)
        self.assertEqual(result.outcome, "needs_human")
        self.assertEqual(result.stage, "custom:smoke")
        self.assertEqual([c for c, _cwd in s.commands].count("false"), 1)

    def test_gate_attempts_govern_the_engine_loop(self):
        # A non-rejection gate fault normally gets three strikes; one attempt
        # parks after the single call.
        s = _Seams(gate_rc=1)
        pipeline = [{"stage": "plan"},
                    {"stage": "gate", "autopilot": {"attempts": 1}},
                    {"stage": "build"}]
        result = s.drive(pipeline, self.root)
        self.assertEqual(result.outcome, "needs_human")
        self.assertEqual(result.stage, "gate")
        self.assertEqual(len(s.gate_calls), 1)

    def test_gate_attempts_govern_the_enrichment_loop(self):
        # `eco`'s single-enrichment doctrine: one gate call, at most one
        # enrichment session, then the member parks rejected.
        def enrich_behavior(attempt):
            return False, "sess-enrich-%d" % attempt, "session crashed"

        s = _Seams(gate_rcs=[2, 2], session_enrich=enrich_behavior)
        pipeline = [{"stage": "plan"},
                    {"stage": "gate", "autopilot": {"attempts": 1}},
                    {"stage": "build"}]
        result = s.drive(pipeline, self.root)
        self.assertEqual(result.outcome, "rejected")
        self.assertEqual(result.stage, "gate")
        self.assertEqual(len(s.gate_calls), 1)  # the rejection; no re-gate
        self.assertEqual(
            [st for st, _m, _p in s.sessions if st == "enrich"], ["enrich"])
        self.assertEqual(result.session_id, "sess-enrich-1")
        self.assertNotIn("build", [st for st, _m, _p in s.sessions])

    def test_per_stage_timeout_and_max_resumes_override_the_run_globals(self):
        s = _Seams()
        pipeline = [{"stage": "plan",
                     "autopilot": {"timeout": 42, "max_resumes": 0}},
                    {"stage": "gate"}, {"stage": "build"}]
        s.drive(pipeline, self.root, timeout=999, max_resumes=7)
        by_stage = {c["stage"]: c for c in s.session_calls}
        self.assertEqual(by_stage["plan"]["timeout"], 42)
        self.assertEqual(by_stage["plan"]["max_resumes"], 0)
        # A stage without an override keeps the run-global budgets.
        self.assertEqual(by_stage["build"]["timeout"], 999)
        self.assertEqual(by_stage["build"]["max_resumes"], 7)

    def test_enrichment_sessions_use_the_gate_entrys_budgets(self):
        s = _Seams(gate_rcs=[2, 0])
        pipeline = [{"stage": "plan"},
                    {"stage": "gate",
                     "autopilot": {"timeout": 60, "max_resumes": 1}},
                    {"stage": "build"}]
        s.drive(pipeline, self.root, timeout=999, max_resumes=7)
        enrich = next(c for c in s.session_calls if c["stage"] == "enrich")
        self.assertEqual(enrich["timeout"], 60)
        self.assertEqual(enrich["max_resumes"], 1)


# ---------------------------------------------------------------------------
# Model tiers on driven sessions: a declared `model` resolves through the
# stdlib tier authority and reaches the session as a concrete `--model`
# (epic-autopilot stage-model-resolution).
# ---------------------------------------------------------------------------

class SessionEffortTest(AutopilotTestBase):
    """A stage's effort reaches the driven session, and `session` inherits."""

    def _effort_for(self, pipeline, **kwargs):
        s = _Seams()
        s.drive(pipeline, self.root, **kwargs)
        return [c["model"] for c in s.session_calls]

    def test_a_stage_uses_its_default_level(self):
        levels = self._effort_for([{"stage": "plan"}, {"stage": "build"}])
        self.assertEqual(levels, ["high", "medium"])

    def test_an_entry_overrides_its_stage(self):
        levels = self._effort_for([{"stage": "build", "model": "high"}])
        self.assertEqual(levels, ["high"])

    def test_session_renders_the_anchor(self):
        levels = self._effort_for([{"stage": "build", "model": "session"}],
                                  session_model="my-model")
        self.assertEqual(levels, ["my-model"])

    def test_a_models_override_pins_the_level(self):
        s = _Seams()
        s.drive([{"stage": "plan"}], self.root, models={"high": "pinned"})
        self.assertEqual([c["model"] for c in s.session_calls],
                         ["pinned"])



class TierAnchorVisibilityTest(AutopilotTestBase):
    """The anchor and the stage levels are visible, never implicit."""

    def _shipped(self, *a, **k):
        return autopilot.MemberResult(outcome="shipped")

    def test_the_run_report_records_the_anchor(self):
        _make_epic(self.root, "ep", [("a", "low")])
        report = autopilot.run(self.root, "ep", session_model="my-model",
                               member_driver=self._shipped,
                               sync_fn=lambda *a, **k: None,
                               out=lambda *_: None)
        self.assertEqual(report["session_model"], "my-model")

    def test_the_run_report_records_no_default_anchor(self):
        _make_epic(self.root, "ep", [("a", "low")])
        report = autopilot.run(self.root, "ep", member_driver=self._shipped,
                               sync_fn=lambda *a, **k: None,
                               out=lambda *_: None)
        self.assertIsNone(report["session_model"])

    def test_the_dry_run_prints_the_default_anchor(self):
        _make_epic(self.root, "ep", [("a", "low")])
        lines = []
        autopilot.run(self.root, "ep", dry_run=True, out=lines.append)
        self.assertIn("(the harness's own default)", "\n".join(lines))



class ProductionSessionEffortTest(unittest.TestCase):
    """The production session seam hands the resolved effort to the runner."""

    def _kwargs_for(self, effort):
        captured = {}

        def fake_run_turn(prompt, cwd, resume_id=None, timeout=None,
                          harness=None, binary=None, effort=None,
                          model_base=None, plugin_dir=None, extra_args=None,
                          env=None):
            captured["effort"] = effort
            captured["model_base"] = model_base
            return True, None, "sess-1"

        real = session_driver.run_turn
        session_driver.run_turn = fake_run_turn
        try:
            session_fn = autopilot._make_session_fn(None, "claude", None)
            session_fn("custom", "m", os.getcwd(), "do it", 10, 0,
                       effort=effort)
        finally:
            session_driver.run_turn = real
        return captured

    def test_the_effort_reaches_the_runner(self):
        self.assertEqual(self._kwargs_for("high")["effort"], "high")

    def test_no_effort_reaches_the_runner_as_none(self):
        self.assertIsNone(self._kwargs_for(None)["effort"])



class UnattendedSessionEnvTest(unittest.TestCase):
    """Both production seams run their sessions with SHIPD_UNATTENDED=1
    through the session driver's ``env`` argument (epic-autopilot
    unattended-session-env), without touching the process environment."""

    EXPECTED = {"SHIPD_UNATTENDED": "1"}

    def setUp(self):
        self._saved = os.environ.pop("SHIPD_UNATTENDED", None)

    def tearDown(self):
        if self._saved is not None:
            os.environ["SHIPD_UNATTENDED"] = self._saved

    def _patched(self, name, fake, fn):
        real = getattr(session_driver, name)
        setattr(session_driver, name, fake)
        try:
            return fn()
        finally:
            setattr(session_driver, name, real)

    def _session_env(self):
        captured = {}

        def fake_run_turn(prompt, cwd, **kwargs):
            captured.update(kwargs)
            return True, None, "sess-1"

        def go():
            autopilot._make_session_fn(None, "claude", None)(
                "custom", "m", os.getcwd(), "do it", 10, 0)

        self._patched("run_turn", fake_run_turn, go)
        return captured.get("env")

    def _judge_env(self):
        captured = {}

        def fake_run_turn_result(prompt, cwd, **kwargs):
            captured.update(kwargs)
            return True, None, "s1", ""

        def go():
            autopilot._make_judge_fn(None, "claude", None)(
                "m", os.getcwd(), "judge it", 10, effort="low")

        self._patched("run_turn_result", fake_run_turn_result, go)
        self.judge_kwargs = dict(captured)
        return captured.get("env")

    def test_a_stage_session_carries_the_flag(self):
        self.assertEqual(self._session_env(), self.EXPECTED)

    def test_a_judge_turn_carries_the_flag(self):
        self.assertEqual(self._judge_env(), self.EXPECTED)

    def test_a_judge_turn_forwards_effort_by_keyword(self):
        self._judge_env()
        self.assertEqual(self.judge_kwargs.get("effort"), "low")

    def test_the_autopilot_process_stays_clean(self):
        self._session_env()
        self._judge_env()
        self.assertNotIn("SHIPD_UNATTENDED", os.environ)


class _ReclaimCommands:
    """Scripted ``command_fn`` for the reclaim path. Records every argv and
    returns per-command results, mirroring the real worktree helper's directory
    side effects: a successful create (re)makes ``.worktrees/<slug>`` and a
    successful guarded remove deletes it, so the drive can proceed afterwards."""

    def __init__(self, root, slug, create_results, remove=(0, "", ""),
                 show_ref=(0, "", ""), branch_del=(0, "", "")):
        self.root = root
        self.slug = slug
        self.create_results = list(create_results)
        self.remove = remove
        self.show_ref = show_ref
        self.branch_del = branch_del
        self.calls = []

    def __call__(self, cmd, cwd):
        self.calls.append(cmd)
        wt = os.path.join(self.root, ".worktrees", self.slug)
        if cmd == _create_argv(self.slug):
            rc, out, err = (self.create_results.pop(0)
                            if self.create_results else (0, "", ""))
            if rc == 0:
                os.makedirs(wt, exist_ok=True)
            return rc, out, err
        if cmd[:2] == ["env", "SHIPD_WORKTREE_IDLE_MINUTES=0"]:
            if self.remove[0] == 0:
                shutil.rmtree(wt, ignore_errors=True)
            return self.remove
        if cmd[:2] == ["git", "show-ref"]:
            return self.show_ref
        if cmd[:3] == ["git", "branch", "-d"]:
            return self.branch_del
        if cmd[:3] == ["gh", "pr", "view"]:
            return 0, "http://pr/m\tMERGED\n", ""
        return 0, "", ""


class StaleWorktreeReclaimTest(AutopilotTestBase):
    PGB = [{"stage": "plan"}, {"stage": "gate"}, {"stage": "build"}]
    ALREADY = "error: /repo/.worktrees/m already exists"

    def _leftover(self):
        os.makedirs(os.path.join(self.root, ".worktrees", "m"), exist_ok=True)

    def _drive(self, command_fn):
        s = _Seams()
        return autopilot.drive_member(
            self.root, "ep", _member(), self.PGB,
            session_fn=s.session_fn, gate_fn=s.gate_fn,
            command_fn=command_fn, out=lambda *_: None)

    def test_clean_leftover_reclaimed_then_drive_proceeds(self):
        self._leftover()
        cmd = _ReclaimCommands(
            self.root, "m",
            create_results=[(1, "", self.ALREADY), (0, "", "")])
        result = self._drive(cmd)
        self.assertEqual(result.outcome, "shipped")
        # The reclaim sequence ran, in order, through the command seam.
        self.assertIn(
            ["env", "SHIPD_WORKTREE_IDLE_MINUTES=0", autopilot.WORKTREE_SH,
             "remove", "m"], cmd.calls)
        self.assertIn(
            ["git", "show-ref", "--verify", "--quiet",
             "refs/heads/change/m"], cmd.calls)
        self.assertIn(["git", "branch", "-d", "change/m"], cmd.calls)
        # Create was issued twice: the failing original and the retry.
        creates = [c for c in cmd.calls if c == _create_argv("m")]
        self.assertEqual(len(creates), 2)

    def test_reclaim_remove_stays_on_the_bash_helper(self):
        """Only *creation* moved to the engine front door: the guarded
        teardown is still worktree.sh's (worktree-hooks
        engine-worktree-create)."""
        self._leftover()
        cmd = _ReclaimCommands(
            self.root, "m",
            create_results=[(1, "", self.ALREADY), (0, "", "")])
        self._drive(cmd)
        removes = [c for c in cmd.calls
                   if c[:2] == ["env", "SHIPD_WORKTREE_IDLE_MINUTES=0"]]
        self.assertEqual(
            removes,
            [["env", "SHIPD_WORKTREE_IDLE_MINUTES=0", autopilot.WORKTREE_SH,
              "remove", "m"]])
        self.assertNotIn(autopilot.WORKTREE_PY, removes[0])

    def test_guard_refusal_parks_with_refusal_reason(self):
        self._leftover()
        refusal = ("refusing to remove /repo/.worktrees/m — work in progress:\n"
                   "  - dirty: tracked changes present")
        cmd = _ReclaimCommands(
            self.root, "m",
            create_results=[(1, "", self.ALREADY)],
            remove=(2, "", refusal))
        result = self._drive(cmd)
        self.assertEqual(result.outcome, "needs_human")
        self.assertEqual(result.stage, "worktree")
        self.assertIn("dirty: tracked changes present", result.reason)
        # No branch delete and no retried create after the refusal.
        self.assertNotIn(["git", "branch", "-d", "change/m"], cmd.calls)
        creates = [c for c in cmd.calls if c == _create_argv("m")]
        self.assertEqual(len(creates), 1)

    def test_unmerged_branch_delete_parks_with_delete_reason(self):
        self._leftover()
        delete_err = "error: the branch 'change/m' is not fully merged."
        cmd = _ReclaimCommands(
            self.root, "m",
            create_results=[(1, "", self.ALREADY)],
            branch_del=(1, "", delete_err))
        result = self._drive(cmd)
        self.assertEqual(result.outcome, "needs_human")
        self.assertEqual(result.stage, "worktree")
        self.assertIn("not fully merged", result.reason)
        # The branch was left in place — no retried create.
        creates = [c for c in cmd.calls if c == _create_argv("m")]
        self.assertEqual(len(creates), 1)

    def test_other_create_failure_parks_without_reclaim(self):
        cmd = _ReclaimCommands(
            self.root, "m",
            create_results=[(1, "", "error: something else went wrong")])
        result = self._drive(cmd)
        self.assertEqual(result.outcome, "needs_human")
        self.assertEqual(result.stage, "worktree")
        self.assertIn("something else went wrong", result.reason)
        # No reclaim command was issued at all.
        self.assertNotIn(
            ["env", "SHIPD_WORKTREE_IDLE_MINUTES=0", autopilot.WORKTREE_SH,
             "remove", "m"], cmd.calls)
        self.assertFalse(any(c[:1] == ["git"] for c in cmd.calls))
        creates = [c for c in cmd.calls if c == _create_argv("m")]
        self.assertEqual(len(creates), 1)


# ---------------------------------------------------------------------------
# Targeted single-member drive: enter the pipeline at the member's stage
# ---------------------------------------------------------------------------

class TargetedDriveTest(AutopilotTestBase):
    def test_ready_member_enters_at_build(self):
        # A ready (planned, lint-clean) member enters at build: plan and gate
        # are skipped, and it is driven through to its terminal outcome.
        _make_epic(self.root, "ep", [("a", "low")])
        _plant_planned(self.root, "a", "ready")
        s = _Seams()
        result = autopilot.drive_single_member(
            self.root, "ep", "a", session_fn=s.session_fn,
            gate_fn=s.gate_fn, command_fn=s.command_fn, out=lambda *_: None)
        self.assertEqual(result.outcome, "shipped")
        self.assertEqual([st for st, _m, _p in s.sessions],
                         ["build", "review"])
        self.assertEqual(s.gate_calls, [])  # gate skipped

    def test_unplanned_member_enters_at_plan(self):
        # An unplanned member enters at plan; no other member is driven.
        _make_epic(self.root, "ep", [("a", "low"), ("b", "low")])
        s = _Seams()
        result = autopilot.drive_single_member(
            self.root, "ep", "a", session_fn=s.session_fn,
            gate_fn=s.gate_fn, command_fn=s.command_fn, out=lambda *_: None)
        self.assertEqual(result.outcome, "shipped")
        self.assertEqual([st for st, _m, _p in s.sessions],
                         ["plan", "build", "review"])
        # Only member "a" was driven — never "b".
        self.assertTrue(all(m == "a" for _st, m, _p in s.sessions))

    def test_entry_stage_maps_lifecycle_to_pipeline_stage(self):
        self.assertEqual(autopilot.entry_stage("unplanned"), "plan")
        self.assertEqual(autopilot.entry_stage("ready"), "build")

    def test_run_member_writes_heartbeat_and_report(self):
        # The board-observable wrapper seeds the epic heartbeat with just this
        # member and writes a one-member report.
        _make_epic(self.root, "ep", [("a", "low"), ("b", "low")])
        _plant_planned(self.root, "a", "ready")

        def driver():
            return autopilot.MemberResult(outcome="shipped", pr_url="http://pr/a")

        result = autopilot.run_member(self.root, "ep", "a", driver=driver,
                                      out=lambda *_: None)
        self.assertEqual(result.outcome, "shipped")
        hb_path = os.path.join(self.root, ".shipd", "autopilot",
                               "ep-heartbeat.json")
        with open(hb_path, encoding="utf-8") as fh:
            hb = json.load(fh)
        self.assertEqual(hb["state"], "finished")
        self.assertEqual([r["slug"] for r in hb["roster"]], ["a"])
        report_path = os.path.join(self.root, ".shipd", "autopilot",
                                   "ep-report.json")
        with open(report_path, encoding="utf-8") as fh:
            report = json.load(fh)
        self.assertEqual([r["member"] for r in report["shipped"]], ["a"])

    def test_run_member_rejects_an_in_flight_member(self):
        _make_epic(self.root, "ep", [("a", "low")])
        _plant_planned(self.root, "a", "rejected")  # not unplanned/ready
        with self.assertRaises(autopilot.AutopilotError):
            autopilot.run_member(self.root, "ep", "a", out=lambda *_: None)

    def test_member_cli_flag_routes_to_run_member(self):
        _make_epic(self.root, "ep", [("a", "low")])
        calls = {}
        orig = autopilot.run_member

        def fake(root, epic, slug, **kwargs):
            calls["route"] = (epic, slug)
            return autopilot.MemberResult(outcome="shipped")

        autopilot.run_member = fake
        try:
            rc = autopilot.main(["ep", "--root", self.root, "--member", "a"])
        finally:
            autopilot.run_member = orig
        self.assertEqual(rc, 0)
        self.assertEqual(calls["route"], ("ep", "a"))

    def test_no_member_cli_flag_routes_to_run(self):
        _make_epic(self.root, "ep", [("a", "low")])
        seen = {}
        orig = autopilot.run

        def fake(root, epic, **kwargs):
            seen["epic"] = epic
            return {}

        autopilot.run = fake
        try:
            rc = autopilot.main(["ep", "--root", self.root, "--dry-run"])
        finally:
            autopilot.run = orig
        self.assertEqual(rc, 0)
        self.assertEqual(seen["epic"], "ep")

    def test_auto_selection_is_untouched_by_a_normal_run(self):
        # A normal epic run (no targeted member) still selects and orders the
        # unplanned set risk-ascending, exactly as before.
        _make_epic(self.root, "ep",
                   [("hi", "high"), ("lo", "low"), ("mid", "medium")])
        order = []

        def driver(root, epic, member, pipeline, heartbeat=None):
            order.append(member.slug)
            return autopilot.MemberResult(outcome="shipped", pr_url="x")

        autopilot.run(self.root, "ep", member_driver=driver,
                      sync_fn=lambda *a, **k: None, out=lambda *_: None)
        self.assertEqual(order, ["lo", "mid", "hi"])


# ---------------------------------------------------------------------------
# Oracle-backed gate enrichment: a single enrichment session on exit 2, re-gate
# ---------------------------------------------------------------------------

class GateEnrichmentTest(AutopilotTestBase):
    PGB = [{"stage": "plan"}, {"stage": "gate"}, {"stage": "build"}]

    def test_enrichment_pass_continues_pipeline(self):
        # Gate exits 2 (rejection), then 0 after enrichment.
        s = _Seams(gate_rcs=[2, 0])
        result = s.drive(self.PGB, self.root)
        self.assertEqual(result.outcome, "shipped")
        # Exactly one enrichment session ran, its prompt naming /s:plan and
        # the oracle agent.
        enrich = [(st, p) for st, _m, p in s.sessions if st == "enrich"]
        self.assertEqual(len(enrich), 1)
        prompt = enrich[0][1]
        self.assertIn("/s:plan", prompt)
        self.assertIn("m", prompt)  # the member slug
        self.assertIn("oracle-lookup", prompt)
        self.assertNotIn("s:oracle", prompt)
        # The gate ran twice: the initial rejection and the post-enrichment pass.
        self.assertEqual(len(s.gate_calls), 2)
        # The pipeline continued into build.
        self.assertIn("build", [st for st, _m, _p in s.sessions])

    def test_second_rejection_parks_with_session_id(self):
        # Gate exits 2 both before and after the enrichment session.
        s = _Seams(gate_rcs=[2, 2])
        result = s.drive(self.PGB, self.root)
        self.assertEqual(result.outcome, "rejected")
        self.assertEqual(result.stage, "gate")
        self.assertIsNotNone(result.reason)
        self.assertIn("enrich", result.reason.lower())
        self.assertEqual(result.session_id, "sess-enrich-1")
        # Exactly one enrichment session ran, and build never did.
        enrich = [st for st, _m, _p in s.sessions if st == "enrich"]
        self.assertEqual(len(enrich), 1)
        self.assertNotIn("build", [st for st, _m, _p in s.sessions])

    def test_enrichment_session_failure_retries_then_parks(self):
        # The enrichment session errors on every attempt while the worktree
        # still exists. A transient fault must be retried (three strikes)
        # before the member is parked — never parked on the first blip.
        calls = []

        def enrich_behavior(attempt):
            calls.append(attempt)
            return False, "sess-enrich-%d" % attempt, "session crashed"

        s = _Seams(gate_rcs=[2, 2], session_enrich=enrich_behavior)
        result = s.drive(self.PGB, self.root)
        # Parked rejected — never needs-human — with the failure and the
        # exhausted-retries context in the reason.
        self.assertEqual(result.outcome, "rejected")
        self.assertEqual(result.stage, "gate")
        self.assertIn("session crashed", result.reason)
        self.assertIn("3 attempts", result.reason)
        self.assertEqual(result.session_id, "sess-enrich-3")
        # Three enrichment attempts ran; the gate never re-ran after failure.
        enrich = [st for st, _m, _p in s.sessions if st == "enrich"]
        self.assertEqual(len(enrich), 3)
        self.assertEqual(calls, [1, 2, 3])
        self.assertNotIn("build", [st for st, _m, _p in s.sessions])

    def test_enrichment_transient_failure_then_success_continues(self):
        # The fix's core guarantee: a transient CLI/API fault on the first
        # enrichment attempt must not park the member — a later attempt
        # succeeds, the re-gate passes, and the pipeline continues.
        def enrich_behavior(attempt):
            if attempt == 1:
                return False, None, "session CLI exited 1: connection closed"
            return True, "sess-enrich-%d" % attempt, None

        s = _Seams(gate_rcs=[2, 0], session_enrich=enrich_behavior)
        result = s.drive(self.PGB, self.root)
        self.assertEqual(result.outcome, "shipped")
        # Two enrichment attempts ran (one failed, one succeeded); build ran.
        enrich = [st for st, _m, _p in s.sessions if st == "enrich"]
        self.assertEqual(len(enrich), 2)
        self.assertIn("build", [st for st, _m, _p in s.sessions])
        # Gate ran twice: the initial rejection and the post-enrichment pass.
        self.assertEqual(len(s.gate_calls), 2)

    def test_vanished_worktree_during_enrichment_with_merged_pr_ships(self):
        worktree = os.path.join(self.root, ".worktrees", "m")

        def command_fn(cmd, cwd):
            if isinstance(cmd, list) and cmd[:2] == _create_argv("")[:2]:
                os.makedirs(os.path.join(cwd, ".worktrees", cmd[2]),
                            exist_ok=True)
                return 0, "", ""
            if isinstance(cmd, list) and cmd[:3] == ["gh", "pr", "view"]:
                self.assertEqual(cwd, self.root)  # probe from repo root
                return 0, "http://pr/m\tMERGED\n", ""
            return 0, "", ""

        def session_fn(stage, member, cwd, prompt, timeout, max_resumes,
                       on_session=None, effort=None):
            if stage == "enrich":
                shutil.rmtree(worktree, ignore_errors=True)
            return True, "sess-%s" % stage, None

        result = autopilot.drive_member(
            self.root, "ep", _member(), self.PGB,
            session_fn=session_fn, gate_fn=lambda *a: 2,
            command_fn=command_fn, out=lambda *_: None)
        self.assertEqual(result.outcome, "shipped")
        self.assertEqual(result.pr_url, "http://pr/m")
        self.assertTrue(result.merged)


# ---------------------------------------------------------------------------
# Review stage: driven after build, graded on the posted semantic-review status
# ---------------------------------------------------------------------------

class PreBuildHelpersTest(unittest.TestCase):
    def test_the_claude_runner_renders_an_effort(self):
        argv = session_driver.RUNNERS["claude"]["argv"](
            "claude", "p", None, "high", None, autopilot.PLUGIN_DIR, None)
        self.assertEqual(
            argv,
            ["claude", "-p", "p", "--output-format", "json", "--plugin-dir",
             autopilot.PLUGIN_DIR, "--permission-mode", "bypassPermissions",
             "--effort", "high"])

    def test_the_opencode_runner_renders_a_variant(self):
        argv = session_driver.RUNNERS["opencode"]["argv"](
            "opencode", "p", None, "medium", "base/m", None, None)
        self.assertEqual(argv, ["opencode", "run", "--format", "json",
                                "--auto", "--model", "base/m#medium", "p"])
        bare = session_driver.RUNNERS["opencode"]["argv"](
            "opencode", "p", None, "medium", None, None, None)
        self.assertEqual(bare, ["opencode", "run", "--format", "json",
                                "--auto", "p"])



class PreBuildDriftTest(AutopilotTestBase):
    PGB = [{"stage": "plan"}, {"stage": "gate"}, {"stage": "build"}]
    DRIFT_4 = (4, json.dumps({"findings": [{"kind": "file-drift"}]}), "")

    def _wt(self):
        return os.path.join(self.root, ".worktrees", "m")

    def _stages(self, s):
        return [st for st, _m, _p in s.sessions]

    def _drift_cmds(self, s):
        return [c for c, _cwd in s.commands
                if isinstance(c, list) and len(c) > 4 and c[4] == "drift"]

    def test_clean_drift_builds_without_a_judge(self):
        s = _Seams()
        result = s.drive(self.PGB, self.root)
        self.assertEqual(result.outcome, "shipped")
        self.assertEqual(self._stages(s), ["plan", "build"])
        self.assertEqual(s.judgements, [])
        cmds = [(c, cwd) for c, cwd in s.commands]
        self.assertIn((["git", "fetch", "origin", "main"], self.root), cmds)
        merge = (["git", "merge", "--no-edit", "origin/main"], self._wt())
        verb = ([sys.executable,
                 os.path.join(autopilot.SCRIPTS_DIR, "spec_status.py"),
                 "--root", self._wt(), "drift", "m", "--base", "origin/main",
                 "--json"], self._wt())
        self.assertIn(merge, cmds)
        self.assertIn(verb, cmds)
        self.assertLess(cmds.index(merge), cmds.index(verb))

    def test_holds_verdict_builds(self):
        s = _Seams(drift=self.DRIFT_4)
        result = s.drive(self.PGB, self.root)
        self.assertEqual(result.outcome, "shipped")
        self.assertEqual(len(s.judgements), 1)
        self.assertIn("/s:drift m --base origin/main --json",
                      s.judgements[0][1])
        self.assertEqual(self._stages(s), ["plan", "build"])

    def test_conflict_parks_with_judge_session(self):
        s = _Seams(drift=self.DRIFT_4, judge=lambda n: (
            True, "sess-drift-%d" % n, None,
            _verdict_json("m", "conflict", contradicts="Q2")))
        result = s.drive(self.PGB, self.root)
        self.assertEqual(result.outcome, "needs_human")
        self.assertEqual(result.stage, "drift")
        self.assertIn("Q2", result.reason)
        self.assertIn("r", result.reason)
        self.assertEqual(result.session_id, "sess-drift-1")
        self.assertNotIn("build", self._stages(s))

    def test_revise_replans_and_regates(self):
        s = _Seams(drift=self.DRIFT_4, judge=lambda n: (
            True, "sess-drift-%d" % n, None,
            _verdict_json("m", "revise", revise="tasks 2.x")))
        result = s.drive(self.PGB, self.root)
        self.assertEqual(result.outcome, "shipped")
        self.assertEqual(self._stages(s), ["plan", "replan", "build"])
        prompt = next(p for st, _m, p in s.sessions if st == "replan")
        for needle in ("r", "tasks 2.x", "oracle-lookup", "USER", "spec_gate.py",
                       "--base origin/main"):
            self.assertIn(needle, prompt)
        self.assertNotIn("s:oracle", prompt)
        self.assertEqual(len(s.gate_calls), 2)
        self.assertEqual(s.gate_calls[1][2], "origin/main")

    def test_rejected_regate_records_rejected(self):
        s = _Seams(drift=self.DRIFT_4, gate_rcs=[0, 2], judge=lambda n: (
            True, "sess-drift-%d" % n, None,
            _verdict_json("m", "revise", revise="tasks")))
        result = s.drive(self.PGB, self.root)
        self.assertEqual(result.outcome, "rejected")
        self.assertEqual(result.stage, "replan")
        self.assertEqual(result.session_id, "sess-replan-1")
        self.assertNotIn("build", self._stages(s))

    def test_transient_judge_fault_is_retried(self):
        def judge(n):
            if n == 1:
                return False, None, "connection closed", ""
            return (True, "sess-drift-%d" % n, None,
                    "```json\n%s\n```" % _verdict_json("m", "holds"))

        s = _Seams(drift=self.DRIFT_4, judge=judge)
        result = s.drive(self.PGB, self.root)
        self.assertEqual(result.outcome, "shipped")
        self.assertEqual(len(s.judgements), 2)

    def test_exhausted_judge_attempts_park(self):
        s = _Seams(drift=self.DRIFT_4, judge=lambda n: (
            True, "sess-drift-%d" % n, None, "not json"))
        result = s.drive(self.PGB, self.root)
        self.assertEqual(result.outcome, "needs_human")
        self.assertEqual(result.stage, "drift")
        self.assertIn("3 attempts", result.reason)
        self.assertNotIn("build", self._stages(s))

    def test_verb_error_parks_without_judge(self):
        s = _Seams(drift=(1, "", "Error: no Planned-at"))
        result = s.drive(self.PGB, self.root)
        self.assertEqual(result.outcome, "needs_human")
        self.assertEqual(result.stage, "drift")
        self.assertIn("exit 1", result.reason)
        self.assertIn("no Planned-at", result.reason)
        self.assertEqual(s.judgements, [])
        self.assertNotIn("build", self._stages(s))

    def test_failed_sync_aborts_and_parks(self):
        s = _Seams()
        inner = s.command_fn

        def command_fn(cmd, cwd):
            if cmd[:3] == ["git", "merge", "--no-edit"]:
                s.commands.append((cmd, cwd))
                return 1, "CONFLICT in x\nmore", ""
            return inner(cmd, cwd)

        s.command_fn = command_fn
        result = s.drive(self.PGB, self.root)
        self.assertIn((["git", "merge", "--abort"], self._wt()), s.commands)
        self.assertEqual(result.outcome, "needs_human")
        self.assertEqual(result.stage, "sync")
        self.assertIn("CONFLICT in x", result.reason)
        self.assertNotIn("build", self._stages(s))

    def test_unmerged_dependency_parks_before_the_sync(self):
        member = autopilot.Member(slug="m", description="", risk="low",
                                  state="unplanned", order=0, after=["a"])
        s = _Seams()
        result = s.drive(self.PGB, self.root, member=member)
        self.assertEqual(result.outcome, "needs_human")
        self.assertEqual(result.stage, "dependency")
        self.assertIn("a", result.reason)
        self.assertIn("origin/main", result.reason)
        self.assertIsNone(result.session_id)
        self.assertEqual(self._drift_cmds(s), [])
        self.assertFalse([c for c, _ in s.commands
                          if c[:2] == ["git", "merge"]])
        self.assertNotIn("build", self._stages(s))

        s = _Seams(completed=("a",))
        result = s.drive(self.PGB, self.root, member=member)
        self.assertEqual(result.outcome, "shipped")

    def test_failing_dependency_check_parks_with_the_cause(self):
        member = autopilot.Member(slug="m", description="", risk="low",
                                  state="unplanned", order=0, after=["a"])
        s = _Seams()
        inner = s.command_fn

        def command_fn(cmd, cwd):
            if isinstance(cmd, list) and cmd[:2] == ["git", "ls-tree"]:
                s.commands.append((cmd, cwd))
                return 128, "", "fatal: not a tree"
            return inner(cmd, cwd)

        s.command_fn = command_fn
        result = s.drive(self.PGB, self.root, member=member)
        self.assertEqual(result.outcome, "needs_human")
        self.assertEqual(result.stage, "dependency")
        self.assertIn("fatal: not a tree", result.reason)
        self.assertIsNone(result.session_id)
        self.assertFalse([c for c, _ in s.commands
                          if c[:2] == ["git", "merge"]])
        self.assertEqual(self._drift_cmds(s), [])

    def test_store_is_fetched_and_named(self):
        member = autopilot.Member(slug="m", description="", risk="low",
                                  state="unplanned", order=0, after=["a"])
        s = _Seams()
        store = os.path.join(self.root, "store")
        with mock.patch.object(autopilot.sc, "store_root_dir",
                               return_value=store), \
                mock.patch.object(autopilot.sc, "store_sync_enabled",
                                  return_value=True):
            result = s.drive(self.PGB, self.root, member=member)
        fetches = [(c, cwd) for c, cwd in s.commands
                   if c == ["git", "fetch", "origin", "main"]]
        self.assertEqual(len(fetches), 2)
        self.assertEqual(fetches[1][1], autopilot.sc.specs_dir(self.root))
        self.assertEqual(result.stage, "dependency")
        self.assertIn("in the store repository", result.reason)

    def test_replaced_and_skipped_build_run_no_step(self):
        for build in ({"stage": "build", "replace": {"command": "echo x"}},
                      {"stage": "build", "skip": True}):
            s = _Seams()
            result = s.drive([{"stage": "plan"}, build], self.root)
            self.assertEqual(self._drift_cmds(s), [])
            self.assertFalse([c for c, _ in s.commands
                              if c[:2] == ["git", "merge"]])
            self.assertEqual(s.judgements, [])
            shutil.rmtree(self._wt(), ignore_errors=True)

    def test_targeted_ready_member_gets_the_step(self):
        _make_epic(self.root, "ep", [("a", "low")])
        _plant_planned(self.root, "a", "ready")
        s = _Seams()
        result = autopilot.drive_single_member(
            self.root, "ep", "a", session_fn=s.session_fn,
            gate_fn=s.gate_fn, command_fn=s.command_fn, judge_fn=s.judge_fn,
            out=lambda *_: None)
        self.assertEqual(result.outcome, "shipped")
        self.assertEqual(len(self._drift_cmds(s)), 1)
        self.assertEqual(s.sessions[0][0], "build")


class ReviewStageTest(AutopilotTestBase):
    PGBR = [{"stage": "plan"}, {"stage": "gate"}, {"stage": "build"},
            {"stage": "review"}]

    def test_review_drives_after_build(self):
        s = _Seams()
        result = s.drive(self.PGBR, self.root)
        self.assertEqual(result.outcome, "shipped")
        # The review stage runs as a driven session, after build.
        self.assertEqual([st for st, _m, _p in s.sessions],
                         ["plan", "build", "review"])

    def test_review_prompt_names_review_and_poster(self):
        s = _Seams()
        s.drive(self.PGBR, self.root)
        review_prompt = next(p for st, _m, p in s.sessions if st == "review")
        self.assertIn("/s:review", review_prompt)
        self.assertIn("review_gate.py", review_prompt)

    def test_review_prompt_names_disposition_loop(self):
        s = _Seams()
        s.drive(self.PGBR, self.root)
        review_prompt = next(p for st, _m, p in s.sessions if st == "review")
        # The disposition loop: implement or reply, then resolve.
        low = review_prompt.lower()
        self.assertIn("implement", low)
        self.assertIn("reply", low)
        self.assertIn("resolve", low)
        self.assertIn("unresolved=0", review_prompt)

    def test_persistent_red_review_parks_needs_human(self):
        def review_behavior(attempt):
            return False, "sess-r%d" % attempt, "status not success %d" % attempt

        s = _Seams(session_review=review_behavior)
        result = s.drive(self.PGBR, self.root)
        self.assertEqual(result.outcome, "needs_human")
        self.assertEqual(result.stage, "review")
        self.assertEqual(result.session_id, "sess-r3")  # most recent
        review_sessions = [st for st, _m, _p in s.sessions if st == "review"]
        self.assertEqual(len(review_sessions), 3)  # three strikes

    def test_skipped_review_is_honored(self):
        s = _Seams()
        pipeline = [{"stage": "plan"}, {"stage": "gate"}, {"stage": "build"},
                    {"stage": "review", "skip": True}]
        result = s.drive(pipeline, self.root)
        self.assertEqual(result.outcome, "shipped")
        self.assertNotIn("review", [st for st, _m, _p in s.sessions])


class OracleAwareSessionTest(unittest.TestCase):
    """The canned resume reply and the build stage prompt route undecided
    points and sub-agent escalations through the oracle."""

    def test_goahead_reply_names_oracle_rung(self):
        reply = autopilot.GOAHEAD_REPLY
        self.assertIn("oracle-lookup", reply)
        self.assertNotIn("s:oracle", reply)
        # The contract lives in one reference the reply points at; the
        # reply restates none of its ledger labels.
        self.assertIn(autopilot.HEADLESS_CONTRACT_PATH, reply)
        self.assertTrue(os.path.isfile(autopilot.HEADLESS_CONTRACT_PATH))
        for label in ("ASSUMPTION", "USER", "PLANNER", "INSUFFICIENT"):
            self.assertNotIn(label, reply)

    def test_every_headless_prompt_names_the_reference(self):
        prompts = [
            autopilot.GOAHEAD_REPLY,
            autopilot._stage_prompt("build", "m", {}),
            autopilot._stage_prompt("enrich", "m", {}),
            autopilot._replan_prompt("m", {}),
        ]
        for prompt in prompts:
            self.assertIn(autopilot.HEADLESS_CONTRACT_PATH, prompt)

    def test_build_prompt_routes_question_escalations_through_oracle(self):
        prompt = autopilot._stage_prompt("build", "m", {})
        self.assertIn("oracle-lookup", prompt)
        self.assertNotIn("s:oracle", prompt)
        self.assertIn("QUESTION:", prompt)


# ---------------------------------------------------------------------------
# Declared stage options reach the stage prompts and the dry-run labels
# (epic-autopilot stage-options-in-prompts).
# ---------------------------------------------------------------------------

class StageOptionPromptTest(unittest.TestCase):
    BUILD_OPTS = {"stage": "build", "validator": False, "telemetry": False,
                  "teach": False, "parallelism": 2, "subagent_model": "low"}
    REVIEW_OPTS = {"stage": "review", "disposition": "high-only",
                   "model": "low"}

    def test_build_options_reach_the_build_prompt(self):
        prompt = autopilot._stage_prompt("build", "m", self.BUILD_OPTS)
        low = prompt.lower()
        self.assertIn("validator", low)
        self.assertIn("telemetry", low)
        self.assertIn("s:teacher", prompt)  # the skip-the-teacher addendum
        self.assertIn("2", prompt)          # the sub-agent cap
        self.assertIn("sub-agent", low)
        # The sub-agent model is named verbatim — a level or a concrete id.
        self.assertIn("low", prompt)

    def test_build_subagent_model_passes_through_verbatim(self):
        prompt = autopilot._stage_prompt(
            "build", "m", self.BUILD_OPTS, model_anchor="opus")
        self.assertIn("low", prompt)

    def test_review_scope_reaches_the_poster_and_the_loop(self):
        prompt = autopilot._stage_prompt("review", "m", self.REVIEW_OPTS)
        self.assertIn("--disposition high-only", prompt)
        self.assertIn("--model low", prompt)
        low = prompt.lower()
        self.assertIn("high-severity", low)
        self.assertIn("autoreply", low)
        self.assertIn("resolve", low)
        self.assertIn("unresolved=0", prompt)

    def test_review_disposition_none_autoreplies_everything(self):
        prompt = autopilot._stage_prompt(
            "review", "m", {"stage": "review", "disposition": "none"})
        self.assertIn("--disposition none", prompt)
        self.assertIn("autoreply", prompt.lower())
        self.assertIn("unresolved=0", prompt)

    def test_review_disposition_all_keeps_todays_loop(self):
        # `all` reaches the poster, but the loop paragraph is today's
        # per-finding judgement — no autoreply.
        prompt = autopilot._stage_prompt(
            "review", "m", {"stage": "review", "disposition": "all"})
        self.assertIn("--disposition all", prompt)
        self.assertIn("implement the suggestion", prompt)
        self.assertNotIn("autoreply", prompt.lower())

    def test_bare_entries_keep_todays_prompts(self):
        build = autopilot._stage_prompt("build", "m", {"stage": "build"})
        self.assertEqual(build, autopilot._stage_prompt("build", "m", {}))
        text = build
        text = text.replace(autopilot.ORACLE_LOOKUP_CMD, "")
        for token in ("validator", "telemetry", "parallelism", "sub-agent model"):
            self.assertNotIn(token, text.lower())
        review = autopilot._stage_prompt("review", "m", {"stage": "review"})
        self.assertEqual(review, autopilot._stage_prompt("review", "m", {}))
        self.assertNotIn("--disposition", review)
        self.assertNotIn("autoreply", review.lower())


class BuildOptionLinesMirrorTest(unittest.TestCase):
    """The autopilot skill's in-session build-options block mirrors every line
    `_build_option_lines` emits (compared with whitespace collapsed, and the
    concrete values swapped for the block's placeholders)."""

    SKILL = os.path.normpath(os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "..", "autopilot",
        "SKILL.md"))

    def test_every_emitted_line_appears_in_the_skill(self):
        entry = {"stage": "build", "validator": False, "telemetry": False,
                 "teach": False, "parallelism": 7,
                 "subagent_model": "model-x"}
        rendered = autopilot._build_option_lines(entry, "opus")
        lines = [ln for ln in rendered.splitlines() if ln.startswith("- ")]
        self.assertEqual(len(lines), 5)
        with open(self.SKILL, encoding="utf-8") as fh:
            skill = " ".join(fh.read().split())
        for line in lines:
            line = line.replace("at 7.", "at <parallelism>.")
            # The sub-agent-model line names the resolved model; the skill's
            # template line continues past it with the symbolic provenance.
            line = line.replace("`model-x`.", "`<resolved>`")
            self.assertIn(" ".join(line.split()), skill, line)


class EntryLabelTest(unittest.TestCase):
    def test_gate_attempts_render_in_the_label(self):
        label = autopilot._entry_label(
            {"stage": "gate", "autopilot": {"attempts": 1}})
        self.assertIn("gate", label)
        self.assertIn("attempts 1", label)

    def test_build_options_render_in_the_label(self):
        label = autopilot._entry_label(
            {"stage": "build", "validator": False, "telemetry": False,
             "teach": False, "parallelism": 2, "subagent_model": "medium"})
        self.assertIn("validator off", label)
        self.assertIn("telemetry off", label)
        self.assertIn("teach off", label)
        self.assertIn("parallelism 2", label)
        self.assertIn("subagent_model medium", label)

    def test_review_options_render_in_the_label(self):
        label = autopilot._entry_label(
            {"stage": "review", "model": "low",
             "disposition": "high-only"})
        self.assertIn("model low", label)
        self.assertIn("disposition high-only", label)

    def test_bare_and_skipped_entries_keep_their_labels(self):
        self.assertEqual(autopilot._entry_label({"stage": "plan"}), "plan")
        self.assertEqual(
            autopilot._entry_label({"stage": "gate", "skip": True}),
            "gate [skip]")


class ReviewGradeTest(AutopilotTestBase):
    """The production review grade passes iff the combined status carries a
    `semantic-review` = `success` entry **and** `resolve --check` reports
    `unresolved=0` — a green status with dangling finding threads fails."""

    def _grade(self, *, sha="deadbeef", status_state="success", pr_rc=0,
               unresolved=0):
        def command_fn(cmd, cwd):
            if cmd[:3] == ["gh", "pr", "view"]:
                return pr_rc, sha + "\n", ""
            if cmd[:2] == ["gh", "api"]:
                self.assertIn("commits/%s/status" % sha, " ".join(cmd))
                body = json.dumps({"state": status_state, "statuses": [
                    {"context": "ci", "state": "success"},
                    {"context": "semantic-review", "state": status_state}]})
                return 0, body, ""
            if "resolve" in cmd and "--check" in cmd:
                # The gate's --check exits non-zero above zero unresolved.
                return (0 if unresolved == 0 else 1,
                        "unresolved=%d\n" % unresolved, "")
            return 1, "", "unexpected: %r" % (cmd,)
        return autopilot._review_grade(self.root, "m", command_fn=command_fn)

    def test_passes_on_green_status_and_zero_unresolved(self):
        self.assertTrue(self._grade(status_state="success", unresolved=0)())

    def test_fails_on_green_status_with_unresolved_thread(self):
        self.assertFalse(self._grade(status_state="success", unresolved=1)())

    def test_fails_when_status_not_success(self):
        self.assertFalse(self._grade(status_state="failure")())

    def test_fails_without_a_pr_head(self):
        self.assertFalse(self._grade(pr_rc=1)())


# ---------------------------------------------------------------------------
# Vanished worktree: a driven session removes its own worktree at close-out
# ---------------------------------------------------------------------------

class VanishedWorktreeTest(AutopilotTestBase):
    """A driven build session legitimately merges its PR and removes its own
    worktree while shipping the member; the autopilot must resolve the outcome
    from the repo-root PR instead of crashing or mis-parking."""

    PGBR = [{"stage": "plan"}, {"stage": "gate"}, {"stage": "build"},
            {"stage": "review"}]

    def _seams(self, pr_out):
        """Build (sessions, session_fn, command_fn) whose build session removes
        the member's worktree (as a real close-out does) and whose PR probe on
        the repo root answers with ``pr_out``."""
        worktree = os.path.join(self.root, ".worktrees", "m")
        sessions = []

        def command_fn(cmd, cwd):
            if isinstance(cmd, list) and cmd[:2] == _create_argv("")[:2]:
                os.makedirs(os.path.join(cwd, ".worktrees", cmd[2]),
                            exist_ok=True)
                return 0, "", ""
            if isinstance(cmd, list) and cmd[:3] == ["gh", "pr", "view"]:
                # The probe must run from the repo root, never the dead worktree.
                self.assertEqual(cwd, self.root)
                return 0, pr_out, ""
            return 0, "", ""

        def session_fn(stage, member, cwd, prompt, timeout, max_resumes,
                       on_session=None, effort=None):
            sessions.append(stage)
            if stage == "build":
                shutil.rmtree(worktree, ignore_errors=True)
            return True, "sess-%s" % stage, None

        return sessions, session_fn, command_fn

    def test_merged_pr_records_early_ship_and_skips_rest(self):
        sessions, session_fn, command_fn = self._seams("http://pr/m\tMERGED\n")
        result = autopilot.drive_member(
            self.root, "ep", _member(), self.PGBR,
            session_fn=session_fn, gate_fn=lambda *a: 0,
            command_fn=command_fn, out=lambda *_: None)
        self.assertEqual(result.outcome, "shipped")
        self.assertEqual(result.pr_url, "http://pr/m")
        self.assertTrue(result.merged)
        # Review never ran — the vanished worktree was resolved first.
        self.assertEqual(sessions, ["plan", "build"])

    def test_unmerged_pr_parks_needs_human_with_reason_and_session(self):
        sessions, session_fn, command_fn = self._seams("http://pr/m\tOPEN\n")
        result = autopilot.drive_member(
            self.root, "ep", _member(), self.PGBR,
            session_fn=session_fn, gate_fn=lambda *a: 0,
            command_fn=command_fn, out=lambda *_: None)
        self.assertEqual(result.outcome, "needs_human")
        self.assertIn("worktree vanished", result.reason)
        self.assertEqual(result.session_id, "sess-build")  # most recent
        self.assertEqual(sessions, ["plan", "build"])


# ---------------------------------------------------------------------------
# Draft PR mode (shipd-config pr-mode-key; epic-autopilot
# pipeline-stage-execution, run-report-and-controls)
# ---------------------------------------------------------------------------

class DraftPrModeTest(AutopilotTestBase):
    """Under `pr-mode: draft` a member ending with an open unmerged PR is the
    expected terminal state, recorded `drafted` rather than parked; it reports
    in its own bucket and triggers no close-out."""

    PGB = [{"stage": "plan"}, {"stage": "gate"}, {"stage": "build"}]

    def _declare_draft(self):
        _write(os.path.join(self.root, ".shipd-config.json"),
               json.dumps({"pr-mode": "draft"}))

    def _open_pr_seams(self):
        """A `_Seams` whose PR probe answers with an open, unmerged PR."""
        s = _Seams()
        base = s.command_fn

        def command_fn(cmd, cwd):
            if isinstance(cmd, list) and cmd[:3] == ["gh", "pr", "view"]:
                s.commands.append((cmd, cwd))
                return 0, "http://pr/m\tOPEN\n", ""
            return base(cmd, cwd)

        s.command_fn = command_fn
        return s

    def test_draft_mode_records_drafted_with_the_pr_url(self):
        self._declare_draft()
        s = self._open_pr_seams()
        result = s.drive(self.PGB, self.root)
        self.assertEqual(result.outcome, "drafted")
        self.assertEqual(result.pr_url, "http://pr/m")
        self.assertFalse(result.merged)

    def test_auto_mode_still_parks_the_same_member(self):
        # No `pr-mode` declared: the unmerged PR remains a stalled ship.
        s = self._open_pr_seams()
        result = s.drive(self.PGB, self.root)
        self.assertEqual(result.outcome, "needs_human")
        self.assertEqual(result.stage, "merge")

    def test_draft_mode_without_a_pr_still_parks_at_merge(self):
        self._declare_draft()
        s = _Seams()
        base = s.command_fn

        def command_fn(cmd, cwd):
            if isinstance(cmd, list) and cmd[:3] == ["gh", "pr", "view"]:
                s.commands.append((cmd, cwd))
                return 1, "", "no pull requests found"
            return base(cmd, cwd)

        s.command_fn = command_fn
        result = s.drive(self.PGB, self.root)
        self.assertEqual(result.outcome, "needs_human")
        self.assertEqual(result.stage, "merge")

    def test_draft_mode_leaves_the_vanished_worktree_path_unchanged(self):
        # A draft-mode build leaves its worktree in place, so a vanished one
        # stays an anomaly: it parks, exactly as under `auto`.
        self._declare_draft()
        worktree = os.path.join(self.root, ".worktrees", "m")

        def command_fn(cmd, cwd):
            if isinstance(cmd, list) and cmd[:2] == _create_argv("")[:2]:
                os.makedirs(os.path.join(cwd, ".worktrees", cmd[2]),
                            exist_ok=True)
                return 0, "", ""
            if isinstance(cmd, list) and cmd[:3] == ["gh", "pr", "view"]:
                return 0, "http://pr/m\tOPEN\n", ""
            return 0, "", ""

        def session_fn(stage, member, cwd, prompt, timeout, max_resumes,
                       on_session=None, effort=None):
            if stage == "build":
                shutil.rmtree(worktree, ignore_errors=True)
            return True, "sess-%s" % stage, None

        result = autopilot.drive_member(
            self.root, "ep", _member(), self.PGB + [{"stage": "review"}],
            session_fn=session_fn, gate_fn=lambda *a: 0,
            command_fn=command_fn, out=lambda *_: None)
        self.assertEqual(result.outcome, "needs_human")
        self.assertIn("worktree vanished", result.reason)

    def test_draft_mode_build_prompt_names_a_draft_pr(self):
        self._declare_draft()
        s = self._open_pr_seams()
        s.drive(self.PGB, self.root)
        build_prompt = next(p for st, _m, p in s.sessions if st == "build")
        self.assertIn("draft PR", build_prompt)
        self.assertIn("do not enable auto-merge", build_prompt)
        self.assertIn("/s:pr --draft", build_prompt)
        self.assertNotIn("auto-merging PR", build_prompt)

    def test_auto_mode_build_prompt_is_unchanged(self):
        s = _Seams()
        s.drive(self.PGB, self.root)
        build_prompt = next(p for st, _m, p in s.sessions if st == "build")
        self.assertIn("auto-merging PR", build_prompt)
        self.assertIn("`/s:pr`", build_prompt)
        self.assertNotIn("--draft", build_prompt)

    def test_targeted_drive_resolves_the_mode(self):
        self._declare_draft()
        _make_epic(self.root, "ep", [("m", "low")])
        s = self._open_pr_seams()
        result = autopilot.drive_single_member(
            self.root, "ep", "m", session_fn=s.session_fn, gate_fn=s.gate_fn,
            command_fn=s.command_fn, out=lambda *_: None)
        self.assertEqual(result.outcome, "drafted")
        self.assertEqual(result.pr_url, "http://pr/m")

    def test_run_reports_drafted_members_and_skips_the_close_out(self):
        _make_epic(self.root, "ep", [("a", "low"), ("b", "high")])
        synced = []

        def driver(root, epic, member, pipeline, heartbeat=None):
            return autopilot.MemberResult(
                outcome="drafted", pr_url="http://pr/" + member.slug)

        lines = []
        report = autopilot.run(
            self.root, "ep", member_driver=driver,
            sync_fn=lambda *a, **k: synced.append(a), out=lines.append)

        self.assertEqual([r["member"] for r in report["drafted"]], ["a", "b"])
        self.assertEqual(report["drafted"][0]["pr_url"], "http://pr/a")
        self.assertEqual(report["shipped"], [])
        self.assertEqual(report["needs_human"], [])
        # Drafted members are not merges: no epic-sync close-out runs.
        self.assertEqual(synced, [])
        text = "\n".join(lines)
        self.assertIn("drafted:", text)
        self.assertIn("http://pr/a", text)

    def test_run_member_reports_a_drafted_member(self):
        _make_epic(self.root, "ep", [("m", "low")])
        lines = []
        autopilot.run_member(
            self.root, "ep", "m", out=lines.append,
            driver=lambda: autopilot.MemberResult(
                outcome="drafted", pr_url="http://pr/m"))
        path = os.path.join(self.root, ".shipd", "autopilot", "ep-report.json")
        with open(path, encoding="utf-8") as fh:
            report = json.load(fh)
        self.assertEqual([r["member"] for r in report["drafted"]], ["m"])
        self.assertIn("drafted:", "\n".join(lines))

    def test_summarize_renders_drafted_lines(self):
        report = {
            "epic": "ep", "shipped": [], "rejected": [], "needs_human": [],
            "skipped": [], "unreached": [],
            "drafted": [{"member": "a", "pr_url": "http://pr/a"}],
        }
        lines = []
        autopilot._summarize(report, lines.append)
        text = "\n".join(lines)
        self.assertIn("drafted:", text)
        self.assertIn("a", text)
        self.assertIn("http://pr/a", text)


# ---------------------------------------------------------------------------
# Heartbeat wiring: a seam-based run threads the live heartbeat through
# ---------------------------------------------------------------------------

class _SnapshotHeartbeat(heartbeat.RunHeartbeat):
    """A live heartbeat that also captures a deep copy of every written state,
    so a test can inspect the sequence of file contents a run produced."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.snapshots = []

    def _write(self):
        super()._write()
        self.snapshots.append(json.loads(json.dumps(self._state)))


class HeartbeatWiringTest(AutopilotTestBase):
    def _heartbeat_path(self, epic):
        return os.path.join(self.root, ".shipd", "autopilot",
                            "%s-heartbeat.json" % epic)

    def test_run_threads_heartbeat_through_the_drive(self):
        _make_epic(self.root, "ep", [("a", "low"), ("b", "high")])
        s = _Seams()

        def driver(root, epic, member, pipeline, heartbeat=None):
            return autopilot.drive_member(
                root, epic, member, pipeline, session_fn=s.session_fn,
                gate_fn=s.gate_fn, command_fn=s.command_fn,
                out=lambda *_: None, heartbeat=heartbeat)

        hb = _SnapshotHeartbeat(self.root, "ep")
        autopilot.run(self.root, "ep", member_driver=driver, heartbeat=hb,
                      sync_fn=lambda *a, **k: None, out=lambda *_: None)

        # Run start: the first written state is running with a pending roster.
        first = hb.snapshots[0]
        self.assertEqual(first["state"], "running")
        self.assertEqual({r["state"] for r in first["roster"]}, {"pending"})

        # A driving stage was visible mid-run (some snapshot shows it).
        driving = [
            r for snap in hb.snapshots for r in snap["roster"]
            if r["state"] == "driving" and "stage" in r]
        self.assertTrue(driving)
        self.assertEqual(driving[0]["attempt"], 1)

        # Run end: the on-disk file is finished with both members shipped.
        with open(self._heartbeat_path("ep"), encoding="utf-8") as fh:
            final = json.load(fh)
        self.assertEqual(final["state"], "finished")
        roster = {r["slug"]: r["state"] for r in final["roster"]}
        self.assertEqual(roster, {"a": "shipped", "b": "shipped"})

    def test_dry_run_writes_no_heartbeat(self):
        _make_epic(self.root, "ep", [("a", "low")])
        autopilot.run(self.root, "ep", dry_run=True, out=lambda *_: None)
        self.assertFalse(os.path.exists(self._heartbeat_path("ep")))


class AbortHandlingTest(AutopilotTestBase):
    """A catchably-terminated run (a raised AutopilotError, or the Python form
    of SIGINT, KeyboardInterrupt) leaves the heartbeat at a terminal `aborted`
    state instead of frozen at `running` — while a clean run still ends at
    `finished`, unaltered by the abort-guarding finally."""

    def _heartbeat_path(self, epic):
        return os.path.join(self.root, ".shipd", "autopilot",
                            "%s-heartbeat.json" % epic)

    def _read(self, epic):
        with open(self._heartbeat_path(epic), encoding="utf-8") as fh:
            return json.load(fh)

    def test_run_autopilot_error_mid_drive_leaves_heartbeat_aborted(self):
        _make_epic(self.root, "ep", [("a", "low")])

        def driver(root, epic, member, pipeline, heartbeat=None):
            raise autopilot.AutopilotError("boom")

        with self.assertRaises(autopilot.AutopilotError):
            autopilot.run(self.root, "ep", member_driver=driver,
                          out=lambda *_: None)
        self.assertEqual(self._read("ep")["state"], "aborted")

    def test_run_keyboard_interrupt_mid_drive_leaves_heartbeat_aborted(self):
        _make_epic(self.root, "ep", [("a", "low")])

        def driver(root, epic, member, pipeline, heartbeat=None):
            raise KeyboardInterrupt()

        with self.assertRaises(KeyboardInterrupt):
            autopilot.run(self.root, "ep", member_driver=driver,
                          out=lambda *_: None)
        self.assertEqual(self._read("ep")["state"], "aborted")

    def test_run_clean_finish_is_not_overwritten_by_abort_handling(self):
        _make_epic(self.root, "ep", [("a", "low")])

        def driver(root, epic, member, pipeline, heartbeat=None):
            return autopilot.MemberResult(outcome="shipped", pr_url="http://pr/a")

        autopilot.run(self.root, "ep", member_driver=driver,
                      sync_fn=lambda *a, **k: None, out=lambda *_: None)
        self.assertEqual(self._read("ep")["state"], "finished")

    def test_run_member_autopilot_error_mid_drive_leaves_heartbeat_aborted(self):
        _make_epic(self.root, "ep", [("a", "low")])

        def driver():
            raise autopilot.AutopilotError("boom")

        with self.assertRaises(autopilot.AutopilotError):
            autopilot.run_member(self.root, "ep", "a", driver=driver,
                                 out=lambda *_: None)
        self.assertEqual(self._read("ep")["state"], "aborted")

    def test_run_member_keyboard_interrupt_mid_drive_leaves_heartbeat_aborted(self):
        _make_epic(self.root, "ep", [("a", "low")])

        def driver():
            raise KeyboardInterrupt()

        with self.assertRaises(KeyboardInterrupt):
            autopilot.run_member(self.root, "ep", "a", driver=driver,
                                 out=lambda *_: None)
        self.assertEqual(self._read("ep")["state"], "aborted")

    def test_run_member_clean_finish_is_not_overwritten_by_abort_handling(self):
        _make_epic(self.root, "ep", [("a", "low")])

        def driver():
            return autopilot.MemberResult(outcome="shipped", pr_url="http://pr/a")

        autopilot.run_member(self.root, "ep", "a", driver=driver,
                             out=lambda *_: None)
        self.assertEqual(self._read("ep")["state"], "finished")

    def test_run_sigterm_handler_writes_heartbeat_aborted_once(self):
        # SIGTERM has no default Python exception, so run() installs its own
        # handler; invoking it (as a real signal delivery would) must write
        # the abort exactly once. `_terminate_process` (the handler's
        # re-raise-the-default-disposition step) is stubbed so the test
        # process itself is never sent a real SIGTERM.
        _make_epic(self.root, "ep", [("a", "low")])
        kill_calls = []

        def driver(root, epic, member, pipeline, heartbeat=None):
            sigterm_handler = signal.getsignal(signal.SIGTERM)
            orig_terminate = autopilot._terminate_process
            autopilot._terminate_process = lambda signum: kill_calls.append(signum)
            try:
                sigterm_handler(signal.SIGTERM, None)
            finally:
                autopilot._terminate_process = orig_terminate
            return autopilot.MemberResult(outcome="shipped", pr_url="http://pr/a")

        hb = _SnapshotHeartbeat(self.root, "ep")
        autopilot.run(self.root, "ep", member_driver=driver, heartbeat=hb,
                      sync_fn=lambda *a, **k: None, out=lambda *_: None)

        aborted = [s for s in hb.snapshots if s["state"] == "aborted"]
        self.assertEqual(len(aborted), 1)
        self.assertEqual(kill_calls, [signal.SIGTERM])

    def test_run_member_sigterm_handler_writes_heartbeat_aborted_once(self):
        _make_epic(self.root, "ep", [("a", "low")])
        kill_calls = []

        def driver():
            sigterm_handler = signal.getsignal(signal.SIGTERM)
            orig_terminate = autopilot._terminate_process
            autopilot._terminate_process = lambda signum: kill_calls.append(signum)
            try:
                sigterm_handler(signal.SIGTERM, None)
            finally:
                autopilot._terminate_process = orig_terminate
            return autopilot.MemberResult(outcome="shipped", pr_url="http://pr/a")

        hb = _SnapshotHeartbeat(self.root, "ep")
        autopilot.run_member(self.root, "ep", "a", driver=driver, heartbeat=hb,
                             out=lambda *_: None)

        aborted = [s for s in hb.snapshots if s["state"] == "aborted"]
        self.assertEqual(len(aborted), 1)
        self.assertEqual(kill_calls, [signal.SIGTERM])


class HeartbeatSessionIdTest(AutopilotTestBase):
    """The session id must land on the driving member's roster entry as soon as
    the first driven turn yields one — not only at the terminal outcome — so a
    parked/openable card always has a resume handle while still `driving`."""

    def test_driving_member_carries_session_id_mid_drive(self):
        _make_epic(self.root, "ep", [("a", "low")])

        def command_fn(cmd, cwd):
            if isinstance(cmd, list) and cmd[:2] == _create_argv("")[:2]:
                os.makedirs(os.path.join(cwd, ".worktrees", cmd[2]),
                            exist_ok=True)
            return 0, "", ""

        def session_fn(stage, member, cwd, prompt, timeout, max_resumes,
                       on_session=None, effort=None):
            # Turn 1 of the drive yields a session id mid-drive.
            if on_session is not None:
                on_session("sess-%s" % stage)
            return True, "sess-%s" % stage, None

        hb = _SnapshotHeartbeat(self.root, "ep")
        hb.run_started([_member("a")], [], "default")
        autopilot.drive_member(
            self.root, "ep", _member("a"),
            [{"stage": "plan"}, {"stage": "build"}],
            session_fn=session_fn, gate_fn=lambda *a: 0,
            command_fn=command_fn, out=lambda *_: None, heartbeat=hb)

        # Some snapshot shows the member still `driving` AND already carrying
        # its session id — the mid-drive record, before any terminal outcome.
        driving_with_sid = [
            r for snap in hb.snapshots for r in snap["roster"]
            if r["slug"] == "a" and r["state"] == "driving"
            and r.get("session_id")]
        self.assertTrue(driving_with_sid)


if __name__ == "__main__":
    unittest.main()
