#!/usr/bin/env python3
"""Tests for the harness-adapter registry — ``harness_registry.py``'s feature
vocabulary and per-harness entries, plus the read-only ``shipd harness`` verbs
over them.

The registry is declared data, not detected capability, so the structural
invariants below *are* its validation: nothing else checks that an entry's
``features`` stay inside the vocabulary or that a generated-file pattern
carries its ``{command}`` placeholder. The researched paths of the entries a
later generation step depends on most are pinned individually, so a silent
edit to one shows up here rather than in generated output.

The verb tests drive the real binary by path through a subprocess, from a
throwaway cwd with an isolated ``HOME`` — the ``test_shipd_cli.py`` style — so
the shebang and exec bit are exercised, and so the "writes nothing" claim is
checked against a directory the suite owns.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "scripts"))
PLUGIN_ROOT = os.path.normpath(os.path.join(HERE, "..", "..", ".."))
BIN = os.path.join(PLUGIN_ROOT, "bin", "shipd")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import harness_registry as hr  # noqa: E402

KEBAB_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

# The dialects an entry may declare; only ``yaml`` emits frontmatter fields.
DIALECTS = ("yaml", "markdown-headers", "conventions-file")

ENTRY_KEYS = {"id", "name", "invoke", "repo_pattern", "user_dir", "dialect",
              "frontmatter", "features", "agent"}

AGENT_KEYS = {"repo_pattern", "user_dir", "dialect", "frontmatter", "extra"}


class FeatureVocabularyTest(unittest.TestCase):
    def test_features_are_the_fixed_first_cut_vocabulary(self):
        self.assertEqual(
            hr.FEATURES,
            ("subagents", "question-dialogs", "file-references",
             "background-tasks"))


class PluginProvidedTest(unittest.TestCase):
    def test_claude_code_is_provided_by_the_shipd_plugin(self):
        self.assertEqual(hr.PLUGIN_PROVIDED, {"claude-code": "s@shipd"})
        for harness_id in hr.PLUGIN_PROVIDED:
            self.assertIn(harness_id, hr.ids())


class EntryShapeTest(unittest.TestCase):
    def test_ids_are_unique_kebab_case(self):
        ids = [entry["id"] for entry in hr.HARNESSES]
        self.assertEqual(len(ids), len(set(ids)), "duplicate harness id")
        for harness_id in ids:
            self.assertRegex(harness_id, KEBAB_RE)

    def test_ids_accessor_matches_the_entry_order(self):
        self.assertEqual(hr.ids(),
                         tuple(entry["id"] for entry in hr.HARNESSES))

    def test_every_entry_carries_exactly_the_registry_keys(self):
        for entry in hr.HARNESSES:
            with self.subTest(harness=entry.get("id")):
                self.assertEqual(set(entry), ENTRY_KEYS)
                self.assertIn(entry["dialect"], DIALECTS)
                self.assertTrue(entry["name"])

    def test_invoke_patterns(self):
        special = {"opencode": "/shipd-{command}",
                   "claude-code": "/shipd:{command}",
                   "codex": "/prompts:shipd-{command}",
                   "cline": "/shipd-{command}.md",
                   "aider": "shipd-{command}"}
        for entry in hr.HARNESSES:
            with self.subTest(harness=entry["id"]):
                self.assertIn("{command}", entry["invoke"])
                self.assertEqual(
                    entry["invoke"],
                    special.get(entry["id"], "/shipd-{command}"))

    def test_features_are_a_subset_of_the_vocabulary(self):
        for entry in hr.HARNESSES:
            with self.subTest(harness=entry["id"]):
                self.assertTrue(
                    set(entry["features"]) <= set(hr.FEATURES),
                    "%s declares features outside FEATURES: %r"
                    % (entry["id"], entry["features"]))

    def test_repo_patterns_carry_the_command_placeholder(self):
        # Every dialect but `conventions-file` writes one file per command, so
        # its pattern must vary with the command; a `conventions-file` pattern
        # is a literal single-file path and must *not* carry the placeholder.
        for entry in hr.HARNESSES:
            if entry["repo_pattern"] is None:
                continue
            with self.subTest(harness=entry["id"]):
                if entry["dialect"] == "conventions-file":
                    self.assertNotIn("{command}", entry["repo_pattern"])
                else:
                    self.assertIn("{command}", entry["repo_pattern"])

    def test_non_yaml_dialects_declare_no_frontmatter(self):
        for entry in hr.HARNESSES:
            if entry["dialect"] == "yaml":
                continue
            with self.subTest(harness=entry["id"]):
                self.assertEqual(entry["frontmatter"], ())


class ResearchedPathsTest(unittest.TestCase):
    def test_cursor_pattern(self):
        self.assertEqual(hr.get("cursor")["repo_pattern"],
                         ".cursor/commands/shipd-{command}.md")

    def test_github_copilot_pattern_is_a_prompt_file(self):
        self.assertTrue(
            hr.get("github-copilot")["repo_pattern"].endswith(".prompt.md"),
            hr.get("github-copilot")["repo_pattern"])

    def test_codex_is_user_global_only(self):
        entry = hr.get("codex")
        self.assertIsNone(entry["repo_pattern"])
        self.assertIn("~/.codex/prompts", entry["user_dir"])

    def test_claude_code_declares_the_full_vocabulary(self):
        self.assertEqual(set(hr.get("claude-code")["features"]),
                         set(hr.FEATURES))

    def test_agy_paths_and_features(self):
        entry = hr.get("agy")
        self.assertEqual(entry["name"], "Antigravity CLI")
        self.assertEqual(entry["repo_pattern"],
                         ".agents/skills/shipd-{command}/SKILL.md")
        self.assertEqual(entry["user_dir"],
                         "~/.gemini/config/skills/shipd-{command}/")
        self.assertEqual(entry["dialect"], "yaml")
        self.assertEqual(entry["frontmatter"], ("name", "description"))
        self.assertEqual(
            entry["features"],
            ("subagents", "file-references", "background-tasks"))
        self.assertEqual(
            hr.LEGACY_USER_PATTERNS["agy"],
            ("~/.gemini/antigravity-cli/skills/shipd-{command}.md",))

    def test_agy_and_antigravity_are_separate(self):
        self.assertIn("antigravity", hr.ids())
        self.assertIn("agy", hr.ids())
        self.assertNotEqual(hr.get("antigravity")["repo_pattern"],
                            hr.get("agy")["repo_pattern"])

    def test_opencode_paths(self):
        entry = hr.get("opencode")
        self.assertEqual(entry["repo_pattern"],
                         ".opencode/commands/shipd-{command}.md")
        self.assertEqual(entry["user_dir"], "~/.config/opencode/commands/")
        self.assertEqual(entry["dialect"], "yaml")
        self.assertEqual(entry["frontmatter"], ("description",))
        self.assertEqual(entry["features"],
                         ("subagents", "file-references"))

    def test_pi_paths(self):
        entry = hr.get("pi")
        self.assertEqual(entry["repo_pattern"],
                         ".pi/prompts/shipd-{command}.md")
        self.assertEqual(entry["user_dir"], "~/.pi/agent/prompts/")
        self.assertEqual(entry["dialect"], "yaml")
        self.assertEqual(entry["frontmatter"],
                         ("description", "argument-hint"))
        self.assertEqual(entry["features"], ("file-references",))

    def test_pi_and_oh_my_pi_are_separate(self):
        self.assertIn("oh-my-pi", hr.ids())
        self.assertIn("pi", hr.ids())
        self.assertNotEqual(hr.get("oh-my-pi")["repo_pattern"],
                            hr.get("pi")["repo_pattern"])

    def test_aider_is_a_single_conventions_file(self):
        entry = hr.get("aider")
        self.assertEqual(entry["repo_pattern"], "shipd-conventions.md")
        self.assertEqual(entry["dialect"], "conventions-file")
        self.assertIsNone(entry["user_dir"])
        self.assertEqual(entry["features"], ())


class GetTest(unittest.TestCase):
    def test_unknown_id_is_none(self):
        self.assertIsNone(hr.get("no-such-harness"))
        self.assertNotIn("no-such-harness", hr.ids())

    def test_known_id_round_trips(self):
        for harness_id in hr.ids():
            with self.subTest(harness=harness_id):
                self.assertEqual(hr.get(harness_id)["id"], harness_id)


class AgentSurfaceTest(unittest.TestCase):
    """The registry's agent-file surface — ``agent`` members and the accessor."""

    def test_agent_is_present_exactly_when_subagents_is_declared(self):
        for entry in hr.HARNESSES:
            with self.subTest(harness=entry["id"]):
                self.assertEqual(entry["agent"] is not None,
                                 "subagents" in entry["features"])

    def test_every_agent_member_carries_exactly_the_agent_keys(self):
        for entry in hr.HARNESSES:
            agent = entry["agent"]
            if agent is None:
                continue
            with self.subTest(harness=entry["id"]):
                self.assertEqual(set(agent), AGENT_KEYS)
                self.assertIn(agent["dialect"], hr.AGENT_DIALECTS)

    def test_agent_repo_patterns_carry_the_agent_placeholder(self):
        for entry in hr.HARNESSES:
            agent = entry["agent"]
            if agent is None or agent["repo_pattern"] is None:
                continue
            with self.subTest(harness=entry["id"]):
                self.assertIn("{agent}", agent["repo_pattern"])

    def test_agent_frontmatter_is_an_ordered_duplicate_free_subset(self):
        for entry in hr.HARNESSES:
            agent = entry["agent"]
            if agent is None:
                continue
            with self.subTest(harness=entry["id"]):
                fields = agent["frontmatter"]
                self.assertEqual(len(fields), len(set(fields)))
                self.assertTrue(set(fields) <= {"name", "description"})

    def test_agent_extra_is_a_tuple_of_string_pairs(self):
        for entry in hr.HARNESSES:
            agent = entry["agent"]
            if agent is None:
                continue
            with self.subTest(harness=entry["id"]):
                self.assertIsInstance(agent["extra"], tuple)
                for pair in agent["extra"]:
                    self.assertIsInstance(pair, tuple)
                    self.assertEqual(len(pair), 2)
                    self.assertTrue(all(isinstance(v, str) for v in pair))

    def test_agent_surface_accessor(self):
        self.assertIsNone(hr.agent_surface("no-such-harness"))
        self.assertIsNone(hr.agent_surface("cursor"))
        self.assertEqual(hr.agent_surface("opencode")["repo_pattern"],
                         ".opencode/agents/shipd-{agent}.md")

    def test_claude_code_agent_target(self):
        agent = hr.agent_surface("claude-code")
        self.assertEqual(agent["repo_pattern"],
                         ".claude/agents/shipd-{agent}.md")
        self.assertEqual(agent["user_dir"], "~/.claude/agents/")
        self.assertEqual(agent["dialect"], "yaml")
        self.assertEqual(agent["frontmatter"], ("name", "description"))
        self.assertEqual(agent["extra"], ())

    def test_opencode_agent_target(self):
        agent = hr.agent_surface("opencode")
        self.assertEqual(agent["repo_pattern"],
                         ".opencode/agents/shipd-{agent}.md")
        self.assertEqual(agent["user_dir"], "~/.config/opencode/agents/")
        self.assertEqual(agent["dialect"], "yaml")
        self.assertEqual(agent["frontmatter"], ("description",))
        self.assertEqual(agent["extra"], (("mode", "subagent"),))

    def test_agy_agent_target(self):
        agent = hr.agent_surface("agy")
        self.assertEqual(agent["repo_pattern"],
                         ".agents/agents/shipd-{agent}.md")
        self.assertEqual(agent["user_dir"], "~/.gemini/config/agents/")
        self.assertEqual(agent["dialect"], "yaml")
        self.assertEqual(agent["frontmatter"], ("name", "description"))
        self.assertEqual(agent["extra"], (("subagent", "true"),))

    def test_oh_my_pi_agent_target(self):
        agent = hr.agent_surface("oh-my-pi")
        self.assertEqual(agent["repo_pattern"],
                         ".omp/agents/shipd-{agent}.md")
        self.assertEqual(agent["user_dir"], "~/.omp/agent/agents/")
        self.assertEqual(agent["dialect"], "yaml")
        self.assertEqual(agent["frontmatter"], ("name", "description"))
        self.assertEqual(agent["extra"], ())


class AgentSourceTest(unittest.TestCase):
    """The neutral agent source under ``plugins/s/harness/agents/``."""

    def source(self, role):
        return os.path.join(PLUGIN_ROOT, "harness", "agents", "%s.md" % role)

    def plugin_agent(self, role):
        return os.path.join(PLUGIN_ROOT, "agents", "%s.md" % role)

    def body_after_frontmatter(self, text):
        return text.split("---\n", 2)[2].strip()

    def test_agent_roles_exclude_the_retired_oracle(self):
        self.assertEqual(hr.AGENT_ROLES,
                         ("sub-agent", "validator", "teacher"))

    def test_one_source_file_per_role_with_a_description_marker(self):
        directory = os.path.join(PLUGIN_ROOT, "harness", "agents")
        names = sorted(n for n in os.listdir(directory) if n.endswith(".md"))
        self.assertEqual(names, sorted("%s.md" % r for r in hr.AGENT_ROLES))
        for role in hr.AGENT_ROLES:
            with self.subTest(role=role):
                first = open(self.source(role), encoding="utf-8").read().splitlines()[0]
                match = re.match(r"^<!-- description: (?P<text>.+) -->$", first)
                self.assertIsNotNone(match, first)
                self.assertTrue(match.group("text").strip())

    def test_source_body_matches_the_plugin_agent(self):
        for role in hr.AGENT_ROLES:
            with self.subTest(role=role):
                source = open(self.source(role), encoding="utf-8").read()
                source_body = source.split("-->", 1)[1].strip()
                plugin = open(self.plugin_agent(role), encoding="utf-8").read()
                self.assertEqual(source_body, self.body_after_frontmatter(plugin))


class HarnessVerbTest(unittest.TestCase):
    """``shipd harness`` — an in-binary read verb over the registry."""

    def setUp(self):
        self.cwd = tempfile.mkdtemp(prefix="shipd-harness-cwd-")
        self.home = tempfile.mkdtemp(prefix="shipd-harness-home-")

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)
        shutil.rmtree(self.cwd, ignore_errors=True)

    def cli(self, *args):
        env = dict(os.environ)
        env["HOME"] = self.home
        return subprocess.run([BIN, *args], capture_output=True, text=True,
                              cwd=self.cwd, env=env)

    def test_list_names_every_harness(self):
        for args in ((), ("list",)):
            with self.subTest(args=args):
                r = self.cli("harness", *args)
                self.assertEqual(r.returncode, 0, r.stderr)
                for harness_id in hr.ids():
                    self.assertIn(harness_id, r.stdout)

    def test_show_prints_one_entry(self):
        r = self.cli("harness", "show", "cursor")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(".cursor/commands/shipd-{command}.md", r.stdout)
        self.assertIn("yaml", r.stdout)

    def test_show_prints_agy_skill_paths(self):
        r = self.cli("harness", "show", "agy")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(".agents/skills/shipd-{command}/SKILL.md", r.stdout)
        self.assertIn("~/.gemini/config/skills/shipd-{command}/", r.stdout)

    def test_json_list_is_machine_readable(self):
        r = self.cli("harness", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        entries = json.loads(r.stdout)
        self.assertEqual(len(entries), len(hr.HARNESSES))
        self.assertEqual(tuple(entry["id"] for entry in entries), hr.ids())

    def test_json_show_is_one_entry(self):
        r = self.cli("harness", "show", "cursor", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        entry = json.loads(r.stdout)
        self.assertEqual(entry["id"], "cursor")
        self.assertEqual(entry["repo_pattern"],
                         ".cursor/commands/shipd-{command}.md")

    def test_unknown_id_is_a_single_error_line(self):
        r = self.cli("harness", "show", "no-such-harness")
        self.assertNotEqual(r.returncode, 0)
        lines = [line for line in r.stderr.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, r.stderr)
        self.assertTrue(lines[0].startswith("Error: "), lines[0])
        self.assertIn("no-such-harness", lines[0])

    def test_show_prints_the_agent_member(self):
        r = self.cli("harness", "show", "claude-code")
        self.assertEqual(r.returncode, 0, r.stderr)
        agent = [line for line in r.stdout.splitlines()
                 if line.startswith("agent")]
        self.assertEqual(len(agent), 1, r.stdout)
        self.assertIn(".claude/agents/shipd-{agent}.md", agent[0])
        cursor = self.cli("harness", "show", "cursor")
        self.assertEqual(cursor.returncode, 0, cursor.stderr)
        agent = [line for line in cursor.stdout.splitlines()
                 if line.startswith("agent")]
        self.assertEqual(len(agent), 1, cursor.stdout)
        self.assertTrue(agent[0].rstrip().endswith("none"), agent[0])

    def test_the_verb_writes_nothing(self):
        before = sorted(os.listdir(self.cwd))
        self.assertEqual(self.cli("harness").returncode, 0)
        self.assertEqual(self.cli("harness", "show", "cursor").returncode, 0)
        self.assertEqual(sorted(os.listdir(self.cwd)), before)
        self.assertEqual(before, [])


if __name__ == "__main__":
    unittest.main()
