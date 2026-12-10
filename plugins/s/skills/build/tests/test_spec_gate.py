#!/usr/bin/env python3
"""Tests for spec_gate.py — the context-sufficiency gate (context-gate
capability: context-gate-verb, context-sufficiency-checks,
ephemeral-insufficiency-report).

The gate is driven as a black box via subprocess against a throwaway temp repo
root laid out as ``.shipd/planned/<change>/{plan.md,specs/<cap>/spec.md,tasks.md}``
(and ``.shipd/verified/<cap>/spec.md`` masters), passed via ``--root`` — never
against the real repo change dirs. Mirrors the subprocess-against-temp-roots
style of ``test_spec_status.py``.

Written test-first; expected to FAIL until ``spec_gate.py`` lands (task 2.2)."""

import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.normpath(os.path.join(HERE, "..", "scripts", "spec_gate.py"))

CLEAN_DELTA = (
    "## ADDED Requirements\n\n"
    "### Requirement: Widget\n"
    "id: widget\n\n"
    "The system SHALL widget.\n\n"
    "#### Scenario: It works\n"
    "- **WHEN** something happens\n"
    "- **THEN** it is handled\n")

CLEAN_PLAN = (
    "# %s\n"
    "Status: %s\n\n"
    "## Idea\n\n"
    "A one-sentence summary.\n\n"
    "### Motivation\n\n"
    "Because reasons.\n\n"
    "### Details\n\n"
    "The concrete changes.\n\n"
    "### Non-goals\n\n"
    "Not that.\n\n"
    "## Implementation\n\n"
    "Carefully.\n")

CLEAN_TASKS = "# Tasks\n\n- [ ] 1.1 [req: widget] Do the widget.\n"


class SpecGateTestBase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="spec-gate-test-")
        # Isolate $HOME so config resolution never reads the real home.
        self._base_home = tempfile.mkdtemp(prefix="spec-gate-basehome-")
        self._old_home = os.environ.get("HOME")
        os.environ["HOME"] = self._base_home
        # Redirect flow-time-series capture (the gate's promote/reject goes
        # through write_status) to a throwaway dir so no test writes to the real
        # ~/.shipd/builds/flow.jsonl. Subprocesses inherit this env var.
        self.flow_dir = tempfile.mkdtemp(prefix="spec-gate-flow-")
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

    # -- fixture helpers ---------------------------------------------------

    def _change_dir(self, change):
        return os.path.join(self.root, ".shipd", "planned", change)

    def write_plan(self, change, text):
        cdir = self._change_dir(change)
        os.makedirs(cdir, exist_ok=True)
        with open(os.path.join(cdir, "plan.md"), "w", encoding="utf-8") as fh:
            fh.write(text)

    def write_tasks(self, change, text):
        cdir = self._change_dir(change)
        os.makedirs(cdir, exist_ok=True)
        with open(os.path.join(cdir, "tasks.md"), "w", encoding="utf-8") as fh:
            fh.write(text)

    def write_delta(self, change, capability, text):
        ddir = os.path.join(self._change_dir(change), "specs", capability)
        os.makedirs(ddir, exist_ok=True)
        with open(os.path.join(ddir, "spec.md"), "w", encoding="utf-8") as fh:
            fh.write(text)

    def write_master(self, capability, text):
        vdir = os.path.join(self.root, ".shipd", "verified", capability)
        os.makedirs(vdir, exist_ok=True)
        with open(os.path.join(vdir, "spec.md"), "w", encoding="utf-8") as fh:
            fh.write(text)

    def make_clean_change(self, change, status="draft"):
        """A fully lint-clean, context-clean ADDED-only change: the gate passes
        it. Individual tests then perturb exactly one facet."""
        self.write_plan(change, CLEAN_PLAN % (change, status))
        self.write_delta(change, "widget", CLEAN_DELTA)
        self.write_tasks(change, CLEAN_TASKS)

    def read_plan(self, change):
        with open(os.path.join(self._change_dir(change), "plan.md"),
                  encoding="utf-8") as fh:
            return fh.read()

    def _git(self, *args):
        return subprocess.run(["git", "-C", self.root, *args],
                              capture_output=True, text=True, check=True)

    def _init_git(self):
        """Make the temp root a git work tree on branch ``main`` with the
        current fixture committed, so ``main`` exists and equals ``HEAD``."""
        subprocess.run(["git", "init", "-q", "-b", "main", self.root],
                       capture_output=True, text=True, check=True)
        self._git("config", "user.email", "test@example.com")
        self._git("config", "user.name", "Test")
        self._git("config", "commit.gpgsign", "false")
        self._git("add", "-A")
        self._git("commit", "-q", "-m", "baseline")

    def _rev(self, ref):
        return self._git("rev-parse", ref).stdout.strip()

    def cli(self, *args):
        return subprocess.run(
            ["python3", SCRIPT, "--root", self.root, *args],
            capture_output=True, text=True)

    def out(self, r):
        return r.stdout + r.stderr


class PassPathTest(SpecGateTestBase):
    def test_passing_gate_promotes_draft_to_ready(self):
        self.make_clean_change("feat", status="draft")
        r = self.cli("feat")
        self.assertEqual(r.returncode, 0, self.out(r))
        self.assertIn("Status: ready", self.read_plan("feat"))
        self.assertNotIn("Status: draft", self.read_plan("feat"))

    def test_passing_gate_leaves_ready(self):
        self.make_clean_change("feat", status="ready")
        r = self.cli("feat")
        self.assertEqual(r.returncode, 0, self.out(r))
        self.assertIn("Status: ready", self.read_plan("feat"))

    def test_passing_gate_removes_stale_section(self):
        # A clean change carrying a stale gate section from an earlier run.
        self.make_clean_change("feat", status="draft")
        self.write_plan(
            "feat",
            "# feat\nStatus: draft\n\n"
            "## Context insufficient\n\n"
            "Some earlier stale summary.\n\n- Old finding.\n\n"
            "## Idea\n\nA one-sentence summary.\n\n"
            "### Motivation\n\nBecause reasons.\n\n"
            "### Details\n\nThe concrete changes.\n\n"
            "### Non-goals\n\nNot that.\n\n"
            "## Implementation\n\nCarefully.\n")
        r = self.cli("feat")
        self.assertEqual(r.returncode, 0, self.out(r))
        text = self.read_plan("feat")
        self.assertNotIn("## Context insufficient", text)
        self.assertNotIn("Old finding", text)
        self.assertIn("Status: ready", text)

    def test_new_file_in_existing_directory_passes(self):
        # A backticked task path whose parent directory exists is the new-file
        # case: no file-reference finding, gate passes.
        os.makedirs(os.path.join(self.root, "plugins", "s"))
        self.make_clean_change("feat", status="draft")
        self.write_tasks(
            "feat",
            "# Tasks\n\n"
            "- [ ] 1.1 [req: widget] Create `plugins/s/brandnew.py`.\n")
        r = self.cli("feat")
        self.assertEqual(r.returncode, 0, self.out(r))
        self.assertIn("Status: ready", self.read_plan("feat"))

    def test_word_bounded_marker_negative_passes(self):
        # `subtodo` embeds `todo` but is not a word-bounded marker, so it is not
        # a placeholder finding: the gate passes.
        self.make_clean_change("feat", status="draft")
        self.write_tasks(
            "feat",
            "# Tasks\n\n- [ ] 1.1 [req: widget] Refactor the subtodo helper.\n")
        r = self.cli("feat")
        self.assertEqual(r.returncode, 0, self.out(r))


class ProvisionalEntryCheckTest(SpecGateTestBase):
    @staticmethod
    def _entry(n, by):
        return (
            "### Q%d: Decision %d\n"
            "- **Question:** Which option?\n"
            "- **Verdict:** INSUFFICIENT\n"
            "- **Answered by:** %s\n"
            "- **Answer:** The first option.\n"
            "- **Queued:** q-decision-%d\n\n" % (n, n, by, n))

    def _plan_with(self, change, *entries):
        self.make_clean_change(change, status="draft")
        self.write_plan(
            change,
            CLEAN_PLAN % (change, "draft")
            + "\n## Questions and answers\n\n" + "".join(entries))

    def test_planner_entry_rejects_naming_only_that_entry(self):
        self._plan_with("feat", self._entry(1, "USER"), self._entry(2, "PLANNER"))
        r = self.cli("feat")
        self.assertEqual(r.returncode, 2, self.out(r))
        plan = self.read_plan("feat")
        self.assertIn("ledger entry Q2 is provisional", plan)
        self.assertNotIn("ledger entry Q1 is provisional", plan)
        self.assertIn("Status: rejected", plan)

    def test_unbulleted_backticked_planner_entry_rejects(self):
        variant = self._entry(1, "PLANNER").replace(
            "- **Answered by:** PLANNER", "**Answered by:** `PLANNER`")
        self._plan_with("feat", variant)
        r = self.cli("feat")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("ledger entry Q1 is provisional", self.read_plan("feat"))

    def test_settled_entries_pass(self):
        self._plan_with("feat", self._entry(1, "ORACLE"), self._entry(2, "USER"))
        r = self.cli("feat")
        self.assertEqual(r.returncode, 0, self.out(r))
        self.assertIn("Status: ready", self.read_plan("feat"))


class AssumptionEntryCheckTest(SpecGateTestBase):
    @staticmethod
    def _entry(n, verdict="- **Verdict:** INSUFFICIENT\n",
               answer="The first option.", question="Which option?"):
        return (
            "### Q%d: Decision %d\n"
            "- **Question:** %s\n"
            "%s"
            "- **Answered by:** ASSUMPTION\n"
            "- **Answer:** %s\n"
            "- **Queued:** q-decision-%d\n\n"
            % (n, n, question, verdict, answer, n))

    def _plan_with(self, *entries):
        self.make_clean_change("feat", status="draft")
        self.write_plan(
            "feat",
            CLEAN_PLAN % ("feat", "draft")
            + "\n## Questions and answers\n\n" + "".join(entries))

    def test_well_formed_assumption_passes(self):
        self._plan_with(self._entry(1))
        r = self.cli("feat")
        self.assertEqual(r.returncode, 0, self.out(r))
        self.assertIn("Status: ready", self.read_plan("feat"))

    def test_assumption_without_verdict_rejects_naming_the_entry(self):
        self._plan_with(self._entry(1), self._entry(2, verdict=""))
        r = self.cli("feat")
        self.assertEqual(r.returncode, 2, self.out(r))
        plan = self.read_plan("feat")
        self.assertIn("ledger entry Q2 is an ASSUMPTION with no **Verdict:**",
                      plan)
        self.assertNotIn("ledger entry Q1 is an ASSUMPTION", plan)

    def test_assumption_with_empty_answer_rejects(self):
        self._plan_with(self._entry(1, answer=""))
        r = self.cli("feat")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("ledger entry Q1 is an ASSUMPTION with an empty "
                      "**Answer:**", self.read_plan("feat"))

    def test_answer_empty_after_recommendation_prefix_rejects(self):
        self._plan_with(
            self._entry(1, answer="Proceeding on the recommendation:"))
        r = self.cli("feat")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("empty **Answer:**", self.read_plan("feat"))

    def test_answer_with_text_after_recommendation_prefix_passes(self):
        self._plan_with(self._entry(
            1, answer="Proceeding on the recommendation: the first option."))
        r = self.cli("feat")
        self.assertEqual(r.returncode, 0, self.out(r))

    def test_wrapped_answer_counts_as_non_empty(self):
        self._plan_with(self._entry(1, answer="\n  The first option."))
        r = self.cli("feat")
        self.assertEqual(r.returncode, 0, self.out(r))

    def test_star_bullets_are_read(self):
        entry = self._entry(1, verdict="").replace("- **", "* **")
        self._plan_with(entry)
        r = self.cli("feat")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("ledger entry Q1 is an ASSUMPTION with no **Verdict:**",
                      self.read_plan("feat"))

    def test_numbered_bullets_and_star_planner_are_read(self):
        entry = self._entry(1).replace("- **Answered by:** ASSUMPTION",
                                       "1. **Answered by:** PLANNER")
        self._plan_with(entry)
        r = self.cli("feat")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("ledger entry Q1 is provisional", self.read_plan("feat"))

    def test_lowercase_assumption_is_checked(self):
        entry = self._entry(1, answer="").replace("ASSUMPTION", "assumption")
        self._plan_with(entry)
        r = self.cli("feat")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("empty **Answer:**", self.read_plan("feat"))

    def test_assumption_with_answer_verdict_rejects(self):
        self._plan_with(self._entry(
            1, verdict="- **Verdict:** ANSWER\n"))
        r = self.cli("feat")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("ledger entry Q1 is an ASSUMPTION whose **Verdict:** "
                      "is not INSUFFICIENT", self.read_plan("feat"))

    def test_planner_entry_is_still_rejected(self):
        self._plan_with(self._entry(1).replace("ASSUMPTION", "PLANNER"))
        r = self.cli("feat")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("ledger entry Q1 is provisional", self.read_plan("feat"))


class QuestionFieldPlaceholderTest(SpecGateTestBase):
    _entry = staticmethod(AssumptionEntryCheckTest._entry)
    _plan_with = AssumptionEntryCheckTest._plan_with

    def test_marker_in_a_question_field_passes(self):
        self._plan_with(self._entry(1, question="Keep the TODO marker?"))
        r = self.cli("feat")
        self.assertEqual(r.returncode, 0, self.out(r))

    def test_marker_on_a_wrapped_question_line_passes(self):
        self._plan_with(self._entry(1, question="Which option?\n  Or TBD?"))
        r = self.cli("feat")
        self.assertEqual(r.returncode, 0, self.out(r))

    def test_answer_on_the_question_line_is_still_scanned(self):
        self._plan_with(self._entry(
            1, question="Which option? **Answer:** TBD"))
        r = self.cli("feat")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("placeholder marker 'TBD'", self.read_plan("feat"))

    def test_answer_on_a_wrapped_question_line_is_still_scanned(self):
        self._plan_with(self._entry(
            1, question="Which option?\n  more text **Answer:** TBD"))
        r = self.cli("feat")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("placeholder marker 'TBD'", self.read_plan("feat"))

    def test_unindented_prose_after_a_question_is_still_scanned(self):
        self._plan_with(self._entry(
            1, question="Which option?\nTODO: decide this later."))
        r = self.cli("feat")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("placeholder marker 'TODO'", self.read_plan("feat"))

    def test_marker_in_an_answer_field_still_rejects(self):
        self._plan_with(self._entry(1, answer="TODO later"))
        r = self.cli("feat")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("placeholder marker 'TODO'", self.read_plan("feat"))

    def test_marker_outside_the_ledger_still_rejects(self):
        self._plan_with(self._entry(1, question="Keep the TODO marker?"))
        plan = self.read_plan("feat").replace("Carefully.", "Carefully, TBD.")
        self.write_plan("feat", plan)
        r = self.cli("feat")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("placeholder marker 'TBD'", self.read_plan("feat"))


class UnknownChangeTest(SpecGateTestBase):
    def test_unknown_change_is_general_error(self):
        r = self.cli("no-such-change")
        self.assertEqual(r.returncode, 1)
        # Nothing was created for the phantom change.
        self.assertFalse(os.path.isdir(self._change_dir("no-such-change")))


class PlaceholderCheckTest(SpecGateTestBase):
    MARKERS = ["TBD", "TODO", "FIXME", "XXX", "???", "OPEN QUESTION"]

    def test_each_marker_rejects(self):
        for i, marker in enumerate(self.MARKERS):
            change = "marker-%d" % i
            self.make_clean_change(change, status="draft")
            self.write_tasks(
                change,
                "# Tasks\n\n- [ ] 1.1 [req: widget] Handle %s here.\n" % marker)
            with self.subTest(marker=marker):
                r = self.cli(change)
                self.assertEqual(r.returncode, 2, self.out(r))
                self.assertIn(marker, self.out(r))
                self.assertIn("tasks.md", self.out(r))
                self.assertIn("Status: rejected", self.read_plan(change))

    def test_marker_is_case_insensitive(self):
        self.make_clean_change("feat", status="draft")
        self.write_tasks(
            "feat",
            "# Tasks\n\n- [ ] 1.1 [req: widget] please handle todo items.\n")
        r = self.cli("feat")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("TODO", self.out(r))

    def test_marker_in_plan_names_plan(self):
        self.make_clean_change("feat", status="draft")
        self.write_plan(
            "feat",
            "# feat\nStatus: draft\n\n## Idea\n\nBecause TODO reasons.\n\n"
            "### Non-goals\n\nNot that.\n\n## Implementation\n\nCarefully.\n")
        r = self.cli("feat")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("plan.md", self.out(r))


class TaskFileReferenceCheckTest(SpecGateTestBase):
    def test_unresolvable_task_path_is_a_finding(self):
        self.make_clean_change("feat", status="draft")
        self.write_tasks(
            "feat",
            "# Tasks\n\n"
            "- [ ] 1.1 [req: widget] Edit `src/engine/missing.py`.\n")
        r = self.cli("feat")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("src/engine/missing.py", self.out(r))
        self.assertIn("Status: rejected", self.read_plan("feat"))

    def test_new_file_one_new_directory_deep_passes(self):
        # A new file one new directory deep: the parent directory is missing
        # but the grandparent exists (the new-skill / new-test-tree shape).
        # One new directory level is tolerated: no finding, gate passes.
        os.makedirs(os.path.join(self.root, "plugins", "s", "skills"))
        self.make_clean_change("feat", status="draft")
        self.write_tasks(
            "feat",
            "# Tasks\n\n"
            "- [ ] 1.1 [req: widget] Create "
            "`plugins/s/skills/research/SKILL.md`.\n")
        r = self.cli("feat")
        self.assertEqual(r.returncode, 0, self.out(r))
        self.assertIn("Status: ready", self.read_plan("feat"))

    def test_deep_dangling_path_is_still_a_finding(self):
        # Parent and grandparent both missing: still a finding, and its
        # message names the token and both missing levels.
        self.make_clean_change("feat", status="draft")
        self.write_tasks(
            "feat",
            "# Tasks\n\n"
            "- [ ] 1.1 [req: widget] Edit `src/ghost/nested/missing.py`.\n")
        r = self.cli("feat")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("src/ghost/nested/missing.py", self.out(r))
        self.assertIn("parent nor grandparent", self.out(r))
        self.assertIn("full path from the repository root", self.out(r))
        self.assertIn("declare a new file by writing Create directly before it",
                      self.out(r))
        self.assertIn("Status: rejected", self.read_plan("feat"))

    def _gate(self, tasks_body):
        self.make_clean_change("feat", status="draft")
        self.write_tasks("feat", "# Tasks\n\n" + tasks_body)
        return self.cli("feat")

    def test_tokens_that_are_not_repository_paths_are_skipped(self):
        r = self._gate(
            "- [ ] 1.1 [req: widget] Rebase on `origin/main`, send "
            "`application/octet-stream`, import `firebase/app`, read "
            "`orgs/x`.\n")
        self.assertEqual(r.returncode, 0, self.out(r))

    def test_extensionless_path_under_existing_directory_is_checked(self):
        os.makedirs(os.path.join(self.root, "src"))
        r = self._gate(
            "- [ ] 1.1 [req: widget] Edit `src/ghost/nested/missing`.\n")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("src/ghost/nested/missing", self.out(r))

    def test_extensionless_artefact_reference_is_checked(self):
        r = self._gate("- [ ] 1.1 [req: widget] Read `artefacts/ghost`.\n")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("artefacts/ghost", self.out(r))

    def test_dot_relative_token_keeps_its_resolution(self):
        r = self._gate("- [ ] 1.1 [req: widget] Edit `./src/index.ts`.\n")
        self.assertEqual(r.returncode, 0, self.out(r))

    def test_declared_path_implies_dirs_for_dot_relative_citation(self):
        r = self._gate(
            "- [ ] 1.1 [req: widget] Create `new/a/b/c.py`.\n"
            "- [ ] 1.2 [req: widget] Edit `./new/a/b/d.py`.\n")
        self.assertEqual(r.returncode, 0, self.out(r))

    def test_root_is_not_an_accepted_grandparent(self):
        r = self._gate("- [ ] 1.1 [req: widget] Edit `dist/index.js`.\n")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("dist/index.js", self.out(r))


class DeclaredNewPathTest(SpecGateTestBase):
    def _gate(self, tasks_body):
        self.make_clean_change("feat", status="draft")
        self.write_tasks("feat", "# Tasks\n\n" + tasks_body)
        return self.cli("feat")

    def test_greenfield_tree_passes(self):
        r = self._gate(
            "- [ ] 1.1 [req: widget] Write `packages/rules/firestore.rules`.\n"
            "- [ ] 1.2 [req: widget] Create `packages/rules/package.json`.\n")
        self.assertEqual(r.returncode, 0, self.out(r))

    def test_root_level_and_dot_directories_can_be_declared(self):
        r = self._gate(
            "- [ ] 1.1 [req: widget] Create `functions/package.json`.\n"
            "- [ ] 1.2 [req: widget] Add `.github/workflows/ci.yml`.\n")
        self.assertEqual(r.returncode, 0, self.out(r))

    def test_line_wrap_keeps_the_declaration(self):
        r = self._gate(
            "- [ ] 1.1 [req: widget] Then create\n"
            "  `new/a/b/c.py` with the code.\n")
        self.assertEqual(r.returncode, 0, self.out(r))

    def test_words_between_verb_and_path_declare_nothing(self):
        r = self._gate(
            "- [ ] 1.1 [req: widget] Add a test to `src/ghost/nested/missing.py`.\n")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("src/ghost/nested/missing.py", self.out(r))

    def test_mistyped_sibling_of_declared_tree_is_a_finding(self):
        r = self._gate(
            "- [ ] 1.1 [req: widget] Create `new/a/b/c.py`.\n"
            "- [ ] 1.2 [req: widget] Edit `nwe/a/b/d.py`.\n")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("nwe/a/b/d.py", self.out(r))
        self.assertNotIn("new/a/b/c.py", self.out(r))

    def test_verb_without_word_boundary_declares_nothing(self):
        r = self._gate(
            "- [ ] 1.1 [req: widget] Edit xcreate `src/ghost/nested/missing.py`.\n")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("src/ghost/nested/missing.py", self.out(r))

    def test_declaration_survives_a_long_gap(self):
        r = self._gate(
            "- [ ] 1.1 [req: widget] Create" + " " * 45
            + "`new/a/b/c.py`.\n")
        self.assertEqual(r.returncode, 0, self.out(r))

    def test_dot_relative_declaration_implies_directories(self):
        r = self._gate(
            "- [ ] 1.1 [req: widget] Create `./new/a/b/c.py`.\n"
            "- [ ] 1.2 [req: widget] Edit `new/a/b/d.py`.\n")
        self.assertEqual(r.returncode, 0, self.out(r))

    def test_dot_relative_citation_of_declared_path_passes(self):
        # Behavioural guard only: the ./ strip in the declared lookup is
        # equivalent, since the implied-directory test passes the same token.
        r = self._gate(
            "- [ ] 1.1 [req: widget] Create `new/a/b/c.py`.\n"
            "- [ ] 1.2 [req: widget] Edit `./new/a/b/c.py`.\n")
        self.assertEqual(r.returncode, 0, self.out(r))

    def test_extensionless_path_under_implied_directory_is_checked(self):
        r = self._gate(
            "- [ ] 1.1 [req: widget] Create `new/a.py`.\n"
            "- [ ] 1.2 [req: widget] Read `new/b/c/d`.\n")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("new/b/c/d", self.out(r))

    def test_absolute_token_declares_nothing(self):
        r = self._gate(
            "- [ ] 1.1 [req: widget] Create `/zq7x/a/b/c.py`.\n"
            "- [ ] 1.2 [req: widget] Edit `zq7x/a/b/d.py`.\n")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("zq7x/a/b/d.py", self.out(r))

    def test_path_outside_repository_declares_nothing(self):
        r = self._gate(
            "- [ ] 1.1 [req: widget] Create `../ghostdir-zq7x/a/b.py`.\n")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("../ghostdir-zq7x/a/b.py", self.out(r))


class ArtefactReferenceResolutionTest(SpecGateTestBase):
    def write_artefact(self, change, relpath, text="content\n"):
        full = os.path.join(self._change_dir(change), "artefacts", relpath)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as fh:
            fh.write(text)

    def test_change_relative_artefact_reference_resolves(self):
        # The change directory holds artefacts/policy.md; a task naming it
        # change-relatively in backticks produces no file-reference finding.
        self.make_clean_change("feat", status="draft")
        self.write_artefact("feat", "policy.md")
        self.write_tasks(
            "feat",
            "# Tasks\n\n"
            "- [ ] 1.1 [req: widget] Apply `artefacts/policy.md`.\n")
        r = self.cli("feat")
        self.assertEqual(r.returncode, 0, self.out(r))
        self.assertIn("Status: ready", self.read_plan("feat"))

    def test_missing_artefact_reference_is_still_a_finding(self):
        # The change directory holds no artefacts/ghost.md: the token is still
        # a finding.
        self.make_clean_change("feat", status="draft")
        self.write_tasks(
            "feat",
            "# Tasks\n\n"
            "- [ ] 1.1 [req: widget] Apply `artefacts/ghost.md`.\n")
        r = self.cli("feat")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("artefacts/ghost.md", self.out(r))
        self.assertIn("Status: rejected", self.read_plan("feat"))

    def test_mistyped_repository_path_outside_artefacts_prefix_is_unaffected(self):
        # A task names a repository path outside the artefacts/ prefix whose
        # parent and grandparent are both missing: still a finding, unaffected
        # by the change-relative artefact resolution.
        self.make_clean_change("feat", status="draft")
        self.write_tasks(
            "feat",
            "# Tasks\n\n"
            "- [ ] 1.1 [req: widget] Edit `src/ghost/nested/missing.py`.\n")
        r = self.cli("feat")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("src/ghost/nested/missing.py", self.out(r))
        self.assertIn("Status: rejected", self.read_plan("feat"))


class StaleBaseCheckTest(SpecGateTestBase):
    def test_stale_base_hash_is_a_finding(self):
        # A master exists; the MODIFIED delta's base hash does not match it.
        self.write_master(
            "auth",
            "# auth\n\n### Requirement: Login\nid: login\n\n"
            "The system SHALL log in.\n\n"
            "#### Scenario: Works\n- **WHEN** creds\n- **THEN** in\n")
        self.write_plan("feat", CLEAN_PLAN % ("feat", "draft"))
        self.write_delta(
            "feat", "auth",
            "## MODIFIED Requirements\n\n"
            "### Requirement: Login\n"
            "id: login\n"
            "base: 000000000000\n\n"
            "The system SHALL log in securely.\n\n"
            "#### Scenario: Works\n- **WHEN** creds\n- **THEN** in\n")
        self.write_tasks(
            "feat", "# Tasks\n\n- [ ] 1.1 [req: login] Harden login.\n")
        r = self.cli("feat")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("login", self.out(r))
        self.assertIn("Status: rejected", self.read_plan("feat"))


class DeltaTargetCheckTest(SpecGateTestBase):
    def test_modified_against_missing_capability_is_a_finding(self):
        # A MODIFIED delta whose capability has no master spec.
        self.write_plan("feat", CLEAN_PLAN % ("feat", "draft"))
        self.write_delta(
            "feat", "ghost",
            "## MODIFIED Requirements\n\n"
            "### Requirement: Orphan\n"
            "id: orphan-req\n"
            "base: 000000000000\n\n"
            "The system SHALL orphan.\n\n"
            "#### Scenario: Works\n- **WHEN** x\n- **THEN** y\n")
        self.write_tasks(
            "feat", "# Tasks\n\n- [ ] 1.1 [req: orphan-req] Touch orphan.\n")
        r = self.cli("feat")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("ghost", self.out(r))
        self.assertIn("Status: rejected", self.read_plan("feat"))

    def test_added_only_new_capability_passes(self):
        # An ADDED-only new capability with no master is legitimate.
        self.make_clean_change("feat", status="draft")
        r = self.cli("feat")
        self.assertEqual(r.returncode, 0, self.out(r))


class ReportShapeTest(SpecGateTestBase):
    def _section(self, text):
        """Return the lines of the `## Context insufficient` section (between
        its header and the next `## ` heading), or None when absent."""
        lines = text.splitlines()
        idx = next((i for i, ln in enumerate(lines)
                    if ln.strip() == "## Context insufficient"), None)
        if idx is None:
            return None
        out = []
        for ln in lines[idx + 1:]:
            if ln.startswith("## "):
                break
            out.append(ln)
        return out

    def test_report_lands_before_idea_with_summary_and_dotpoints(self):
        self.make_clean_change("feat", status="draft")
        self.write_tasks(
            "feat",
            "# Tasks\n\n- [ ] 1.1 [req: widget] Wire it (TODO decide key).\n")
        r = self.cli("feat")
        self.assertEqual(r.returncode, 2, self.out(r))
        text = self.read_plan("feat")
        lines = text.splitlines()
        sec_idx = next(i for i, ln in enumerate(lines)
                       if ln.strip() == "## Context insufficient")
        idea_idx = next(i for i, ln in enumerate(lines)
                        if ln.strip() == "## Idea")
        status_idx = next(i for i, ln in enumerate(lines)
                          if ln.startswith("Status:"))
        # Section sits after the header metadata and before the Idea.
        self.assertLess(status_idx, sec_idx)
        self.assertLess(sec_idx, idea_idx)
        section = self._section(text)
        # A summary paragraph (a non-empty, non-dotpoint line)...
        self.assertTrue(any(ln.strip() and not ln.lstrip().startswith("-")
                            for ln in section))
        # ...and at least one per-finding dot-point.
        self.assertTrue(any(ln.lstrip().startswith("-") for ln in section))

    def test_regate_replaces_without_accumulating(self):
        self.make_clean_change("feat", status="draft")
        self.write_tasks(
            "feat",
            "# Tasks\n\n- [ ] 1.1 [req: widget] Wire it (TODO decide key).\n")
        first = self.cli("feat")
        self.assertEqual(first.returncode, 2, self.out(first))
        # Re-gate the already-rejected, still-failing plan.
        second = self.cli("feat")
        self.assertEqual(second.returncode, 2, self.out(second))
        text = self.read_plan("feat")
        self.assertEqual(text.count("## Context insufficient"), 1)

    def test_header_title_status_epic_preserved(self):
        # Title and Epic lines survive byte-for-byte; only Status flips to
        # rejected (its own metadata-preserving write).
        self.write_plan(
            "feat",
            "# feat\nStatus: draft\nEpic: reporting-overhaul\n"
            "Theme: reliability\n\n"
            "## Idea\n\nBecause reasons.\n\n"
            "### Non-goals\n\nNot that.\n\n"
            "## Implementation\n\nCarefully.\n")
        self.write_delta("feat", "widget", CLEAN_DELTA)
        self.write_tasks(
            "feat",
            "# Tasks\n\n- [ ] 1.1 [req: widget] Wire it (TODO decide key).\n")
        r = self.cli("feat")
        self.assertEqual(r.returncode, 2, self.out(r))
        text = self.read_plan("feat")
        self.assertIn("# feat\n", text)               # title preserved
        self.assertIn("Epic: reporting-overhaul", text)  # epic preserved
        self.assertIn("Theme: reliability", text)     # metadata preserved
        self.assertIn("Status: rejected", text)
        self.assertNotIn("Status: draft", text)


# CLEAN_PLAN with a metadata line under ``Status:`` (no epic fixture needed).
STAMP_PLAN = CLEAN_PLAN.replace(
    "Status: %s\n", "Status: draft\nTheme: reliability\n")


class StampTest(SpecGateTestBase):
    """The plan stamp a passing gate writes (context-gate plan-stamp-write)."""

    def _stamped_change(self, change="feat"):
        self.write_plan(change, STAMP_PLAN % change)
        self.write_delta(change, "widget", CLEAN_DELTA)
        self.write_tasks(change, CLEAN_TASKS)

    def _stamp_lines(self, text):
        return [ln for ln in text.splitlines()
                if ln.startswith(("Planned-at:", "Gated-hash:"))]

    def test_pass_writes_both_stamp_lines_after_metadata(self):
        self._stamped_change()
        self._init_git()
        sha = self._rev("main")
        r = self.cli("feat")
        self.assertEqual(r.returncode, 0, self.out(r))
        self.assertIn("stamp: Planned-at", r.stdout)
        lines = self.read_plan("feat").splitlines()
        self.assertEqual(lines[1], "Status: ready")
        self.assertEqual(lines[2], "Theme: reliability")
        self.assertEqual(lines[3], "Planned-at: %s" % sha)
        self.assertRegex(lines[4], r"^Gated-hash: [0-9a-f]{12}$")
        self.assertEqual(lines[5], "")

    def test_regate_replaces_stamp_in_place(self):
        self._stamped_change()
        self._init_git()
        self.assertEqual(self.cli("feat").returncode, 0)
        first = self._stamp_lines(self.read_plan("feat"))
        self.write_plan("feat", self.read_plan("feat").replace(
            "A one-sentence summary.", "A different one-sentence summary."))
        r = self.cli("feat")
        self.assertEqual(r.returncode, 0, self.out(r))
        text = self.read_plan("feat")
        second = self._stamp_lines(text)
        self.assertEqual(text.count("Planned-at:"), 1)
        self.assertEqual(text.count("Gated-hash:"), 1)
        self.assertEqual(first[0], second[0])
        self.assertNotEqual(first[1], second[1])

    def test_non_git_root_omits_planned_at(self):
        self._stamped_change()
        r = self.cli("feat")
        self.assertEqual(r.returncode, 0, self.out(r))
        text = self.read_plan("feat")
        self.assertRegex(text, r"\nGated-hash: [0-9a-f]{12}\n")
        self.assertNotIn("Planned-at", text)
        self.assertIn("note:", r.stderr)
        self.assertIn("stamp: Planned-at none", r.stdout)

    def test_unresolvable_base_omits_planned_at(self):
        self._stamped_change()
        self._init_git()
        r = self.cli("feat", "--base", "other")
        self.assertEqual(r.returncode, 0, self.out(r))
        text = self.read_plan("feat")
        self.assertIn("Gated-hash:", text)
        self.assertNotIn("Planned-at", text)
        self.assertIn("note:", r.stderr)

    def test_rejecting_run_keeps_stamp_lines(self):
        self._stamped_change()
        self._init_git()
        self.assertEqual(self.cli("feat").returncode, 0)
        before = self._stamp_lines(self.read_plan("feat"))
        self.assertEqual(len(before), 2)
        self.write_tasks(
            "feat",
            "# Tasks\n\n- [ ] 1.1 [req: widget] Wire it (TODO decide key).\n")
        r = self.cli("feat")
        self.assertEqual(r.returncode, 2, self.out(r))
        text = self.read_plan("feat")
        self.assertIn("Status: rejected", text)
        self.assertEqual(self._stamp_lines(text), before)


class ExternalStoreStampTest(SpecGateTestBase):
    """Under an external ``store_root`` that is its own git repo, the stamp
    is the code repo's merge-base, never a store commit (context-gate
    plan-stamp-write)."""

    def test_planned_at_is_a_code_repo_commit(self):
        import json
        store_repo = tempfile.mkdtemp(prefix="spec-gate-store-")
        self.addCleanup(shutil.rmtree, store_repo, ignore_errors=True)
        store_root = os.path.join(store_repo, "specs")
        with open(os.path.join(self.root, ".shipd-config.json"), "w",
                  encoding="utf-8") as fh:
            json.dump({"store_root": store_root}, fh)
        self._init_git()
        code_sha = self._rev("main")
        cdir = os.path.join(store_root, os.path.basename(self.root),
                            "planned", "feat")
        os.makedirs(os.path.join(cdir, "specs", "widget"))
        for rel, text in (("plan.md", STAMP_PLAN % "feat"),
                          ("specs/widget/spec.md", CLEAN_DELTA),
                          ("tasks.md", CLEAN_TASKS)):
            with open(os.path.join(cdir, rel), "w", encoding="utf-8") as fh:
                fh.write(text)

        def sgit(*args):
            return subprocess.run(["git", "-C", store_repo, *args],
                                  capture_output=True, text=True, check=True)
        sgit("init", "-q", "-b", "main")
        sgit("config", "user.email", "test@example.com")
        sgit("config", "user.name", "Test")
        sgit("config", "commit.gpgsign", "false")
        sgit("add", "-A")
        sgit("commit", "-q", "-m", "store baseline")
        store_sha = sgit("rev-parse", "HEAD").stdout.strip()

        r = self.cli("feat")
        self.assertEqual(r.returncode, 0, self.out(r))
        with open(os.path.join(cdir, "plan.md"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("Planned-at: %s\n" % code_sha, text)
        self.assertNotIn(store_sha, text)
        # The stamp names a commit object of the code repo.
        self._git("cat-file", "-e", "%s^{commit}" % code_sha)


class CheckModeTest(SpecGateTestBase):
    """``spec_gate.py <change> --check``: every gate check plus the
    ``Gated-hash`` mismatch check, read-only (context-gate gate-check-mode)."""

    def test_clean_draft_passes_and_stays_draft(self):
        self.make_clean_change("feat", status="draft")
        before = self.read_plan("feat")
        r = self.cli("feat", "--check")
        self.assertEqual(r.returncode, 0, self.out(r))
        self.assertIn("PASS (check)", r.stdout)
        self.assertEqual(self.read_plan("feat"), before)
        self.assertIn("Status: draft", self.read_plan("feat"))

    def test_findings_print_without_being_written(self):
        self.make_clean_change("feat", status="draft")
        self.write_tasks(
            "feat",
            "# Tasks\n\n- [ ] 1.1 [req: widget] Wire it (TODO decide key).\n")
        before = self.read_plan("feat")
        r = self.cli("feat", "--check")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("REJECTED (check)", r.stdout)
        self.assertIn("TODO", r.stdout)
        text = self.read_plan("feat")
        self.assertEqual(text, before)
        self.assertNotIn("## Context insufficient", text)
        self.assertIn("Status: draft", text)

    def test_edited_after_gate_is_a_mismatch_finding(self):
        self.make_clean_change("feat", status="draft")
        self._init_git()
        self.assertEqual(self.cli("feat").returncode, 0)
        stamped = self.read_plan("feat")
        stamp_hash = stamped.split("Gated-hash: ", 1)[1].split("\n", 1)[0]
        edited = stamped.replace("Carefully.", "Carefully, and differently.")
        self.write_plan("feat", edited)
        r = self.cli("feat", "--check")
        self.assertEqual(r.returncode, 2, self.out(r))
        self.assertIn("REJECTED (check)", r.stdout)
        self.assertIn("gated-hash mismatch", r.stdout)
        self.assertIn(stamp_hash, r.stdout)
        recomputed = [ln for ln in r.stdout.splitlines()
                      if "gated-hash mismatch" in ln][0]
        self.assertRegex(recomputed, r"content [0-9a-f]{12}")
        self.assertNotIn("content %s" % stamp_hash, recomputed)
        self.assertEqual(self.read_plan("feat"), edited)

    def test_unstamped_ready_plan_checks_clean(self):
        self.make_clean_change("feat", status="ready")
        r = self.cli("feat", "--check")
        self.assertEqual(r.returncode, 0, self.out(r))
        self.assertNotIn("Gated-hash", self.read_plan("feat"))

    def test_unknown_change_is_general_error(self):
        r = self.cli("no-such-change", "--check")
        self.assertEqual(r.returncode, 1, self.out(r))

    def test_check_records_no_flow_snapshot(self):
        self.make_clean_change("feat", status="draft")
        r = self.cli("feat", "--check")
        self.assertEqual(r.returncode, 0, self.out(r))
        self.assertEqual(os.listdir(self.flow_dir), [])


class MalformedConfigTest(SpecGateTestBase):
    def test_malformed_config_is_one_error_line(self):
        # A `.shipd-config.json` that is not parseable JSON is a user-facing
        # failure: one `Error:` line on stderr, exit 1, never a traceback.
        self.make_clean_change("feat", status="draft")
        with open(os.path.join(self.root, ".shipd-config.json"), "w",
                  encoding="utf-8") as fh:
            fh.write("{ not json")
        r = self.cli("feat")
        self.assertEqual(r.returncode, 1, self.out(r))
        lines = r.stderr.splitlines()
        self.assertEqual(len(lines), 1, r.stderr)
        self.assertTrue(lines[0].startswith("Error: "), r.stderr)
        self.assertNotIn("Traceback", r.stderr)


if __name__ == "__main__":
    unittest.main()
