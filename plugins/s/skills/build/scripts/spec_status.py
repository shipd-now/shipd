#!/usr/bin/env python3
"""spec_status.py — spec lifecycle status and current-spec selection for the
shipd spec engine (stdlib only, no network, no third-party imports).

Every change's ``plan.md`` begins with a ``# <change-name>`` title and a
``Status: <status>`` line (one of
draft/ready/active/complete/verified/rejected). This
CLI reads and writes that header, records the currently-selected spec in a
repo-local ``.shipd/state.json`` (git-ignored), and derives the status from
``tasks.md`` checkbox progress.

Verbs (see the spec-status + statusline capabilities for the contract):

  init               create the content directory's verified/, planned/,
                     completed/, and research/ directories (parents included),
                     printing one `created`/`exists` line per directory and the
                     summary `all shipd directories are ready`. Never modifies
                     or removes anything that already exists, so it is safe to
                     re-run; refuses without creating anything when the content
                     directory or a target exists as a non-directory. Also
                     seeds the two local-state ignore rules (the content dir's
                     state.json and autopilot/) into the root's .gitignore, one
                     `ignored`/`exists` line per rule, and untracks either path
                     git already holds — one `untracked` line per path, the
                     file left on disk
  use <change>       record the spec being worked on in .shipd/state.json (the
                     content dir), first seeding the two local-state ignore
                     rules into the root's .gitignore and untracking either
                     path git already holds — reported on stderr as
                     `untracked <path>`, the file left on disk
  current            print the selected change name (nothing if none)
  show [change]      print "<change>: <status> (<done>/<total> tasks)"; with no
                     change given and none selected, print the workspace board
                     report instead — totals, shipped progress, and the four
                     board lanes over every epic's members plus the standalone
                     changes. Run from a root inside no declared project repo,
                     that board additionally aggregates every declared
                     `workspace.projects` repo present on disk, each exactly as
                     a root is, its rows carrying a `[<project>]` marker; run
                     from inside a declared project repo (or with no registry
                     discoverable) it stays scoped to the invocation root
  status [change]    print the bare status value ("?" when missing/invalid)
  validate [change]  structurally validate the change; non-zero on errors
  set-status <status> [change] [--force]
                     write a validated status into the plan header,
                     subject to the transition guards (--force bypasses guards
                     but never the status-value check)
  sync [change]      re-derive the status from tasks.md checkbox progress
  locate [change]    find an installed change by probing the invocation root's
                     planned/ then each .worktrees/<name> directory, printing a
                     keyed block (change/root/dir/status) per match
  related <term> [<term>...]
                     rank the spec library's artifacts (verified capabilities,
                     planned changes, completed archives, research reports,
                     epics, and — where a workspace is discoverable — the
                     workspace wiki's pages) by case-insensitive term-hit
                     count, printing a keyed block (kind/slug/score/path) per
                     match, top ten first plus a remainder line; the wiki and
                     any missing corpus directory are skipped silently
  oracle-lookup <term> [<term>...]
                     run the oracle's search ladder in one read-only call:
                     personal store, workspace chain (or fallback) stores,
                     present base store, then spec surfaces; print cited
                     snippets (at most four per rung, about 6000 characters),
                     the matching pending queue blocks as not-evidence, and a
                     closing INSUFFICIENT line when nothing matched; exit 0
  check-base [change]
                     compare the change's delta specs against the current master
                     library (read-only), printing one finding line per
                     mismatched entry (stale-base/missing-master/id-collision)
                     plus a summary; exit 0 clean, 4 on findings
  drift [change] [--epic <slug>] [--base <ref>]
                     measure, from local git alone and read-only, whether a
                     gated plan still matches the code: from its Planned-at
                     stamp (else its plan.md's last commit) to the base ref
                     (default `main`), report file-drift (a cited path with
                     commits since), symbol-gone (a cited symbol present at
                     the stamp, absent at the base), and stale-base lines plus
                     a summary; --epic measures every planned member from its
                     hosting root, listing unplanned, archived, and
                     unmeasurable members as skipped; exit 0 clean, 4 on
                     findings, 1 when the plan cannot be measured
  base-hash <capability> <requirement-id>
                     print a master requirement's content hash (read-only),
                     resolved and hashed through the same primitives
                     check-base uses
  epic-show <slug>   print an epic's board-shaped report: status, metadata,
                     shipped progress, and its members grouped into the
                     board's lanes
  epic-sync <slug>   re-derive an epic's status from its members' states
  epic-set-status <status> <slug>
                     write a validated epic status (draft/ready/active/
                     complete); `ready` is refused unless the epic lints clean
  epic-amend-check <slug> [--base <ref>]
                     compare the working tree's epic against its content at the
                     merge-base of HEAD and the base ref (default `main`),
                     read-only: `## Decisions` and the shelf sections
                     (`## References`, `## Research`, `## Video`) are amendable,
                     every other region protected, printing one
                     `protected-section <name>` line per changed protected
                     region (`header` for the pre-section block) plus a summary;
                     exit 0 clean, 4 on findings
  pipeline-show [--expand PRESET] [--json]
                     print the effective autonomous pipeline: one line per
                     resolved entry (form, bindings with fallbacks, declared
                     per-stage options) plus the provenance of the
                     `autonomous-pipeline` key. With --expand, print the named
                     built-in preset's entry list as indented JSON — the value
                     to declare to fork it — resolving no config. With --json,
                     emit the machine contract instead of the text report: one
                     JSON object whose `source` is the raw provenance
                     (`default`, a config file path, or `preset:<name>
                     (<path>)`) and whose `entries` are the resolved entry
                     dicts; --expand --json prints the same entry-list array
                     flagless expand does
  initiative-show <slug>
                     print a brief's status, metadata, and requirement
                     progress (<done>/<total>) plus each requirement line
  initiative-sync <slug>
                     re-derive a brief's status from its requirement
                     checkboxes (achieved when all ticked, else open; a
                     dropped brief is left untouched)
  initiative-set-status <status> <slug>
                     write a validated initiative status (open/achieved/
                     dropped) into the brief header
  workspace-init <path> [--git] [--nested]
                     initialize a workspace at <path> (declaring `workspace`
                     in <path>/.shipd-config.json), printing the created
                     root; refuses when a workspace is already discoverable
                     from the target or the target directory is missing. With
                     --git, git-init the target when it is not already inside a
                     work tree and seed a marked member-repos .gitignore block.
                     With --nested, permit creating the workspace beneath an
                     enclosing one and additionally print the enclosing root;
                     still refuses when the target itself already declares
                     `workspace`. Unlike the other workspace verbs it does not
                     require (or resolve) an existing workspace
  workspace-show     print the workspace root, the declared focus project (when
                     set), each declared project (repos annotated present/absent
                     and [url] when a clone URL is declared, plus
                     [mapped -> <path>] when .shipd-workspace.local.json points
                     the member at a local checkout, context.md presence), each
                     initiative with its status and Project: scope, and a note
                     per member map key matching no declared member path
  project-show <slug>
                     print one declared project's repos (annotated the same
                     way), its context.md presence, and the initiatives scoped
                     to it
  workspace-sync [--json] [--write-gitignore]
                     print the per-member materialization plan (one keyed block
                     per member plus a gitignore section, or one JSON object per
                     record with --json), computed from the manifest, the
                     resolved config, and local disk with local git probes only.
                     A computed plan exits zero regardless of drift or
                     unmaterializable members; an invalid registry or a
                     malformed `clone_sources` value exits non-zero. With
                     --write-gitignore, rewrites only the marked member-repos
                     .gitignore block to match the manifest's member paths
  workspace-map [set <member-path> <local-path> | remove <member-path>]
                     the engine-owned writer for the machine-local member map
                     (.shipd-workspace.local.json), so it is never hand-authored.
                     Bare, list each entry as
                     `<member-path> -> <value> (<resolved absolute>)` plus a note
                     per key matching no declared member path. `set` refuses an
                     undeclared member path (naming the declared ones) and writes
                     nothing, otherwise stores <local-path> verbatim, preserves
                     every other top-level key of the map file, and ensures the
                     workspace root's .gitignore carries the map filename outside
                     the marked member block; a target that is missing or is not
                     a git work tree warns on stderr but still writes. `remove`
                     deletes the entry, erroring when none exists
  workspace-sources [add <dir> | remove <dir>]
                     the engine-owned writer for the same file's optional
                     `clone_sources` directory list — the machine-local half of
                     the candidate scan the sync planner unions with the config
                     key. Bare, list each entry as `<value> (<resolved
                     absolute>)`. `add` stores <dir> verbatim, exits zero
                     without duplicating a directory already stored under any
                     spelling, preserves every other top-level key of the map
                     file, and ensures the workspace root's .gitignore carries
                     the map filename outside the marked member block; a
                     directory that does not exist warns on stderr but still
                     writes. `remove` deletes the entry matching verbatim or by
                     resolved directory, erroring when none matches
  workspace-project [add <project> <path> [--url U] [--branch B] |
                     remove <project> [--repo <path>]]
                     the engine-owned writer for the workspace registry's
                     `projects` map, so it is never hand-authored. Bare, list
                     each declared project's repo entries as
                     `<project>: <path> [<url>]`, printing `(no projects)`
                     when none are declared. `add` appends a repo entry under
                     <project> (creating the project when absent), storing
                     --url/--branch verbatim when given, else a plain path
                     string. `remove` deletes the whole project, or — with
                     --repo <path> — only that repo entry, deleting the
                     project when its last entry goes. Every write validates
                     the resulting registry first, refusing (and writing
                     nothing) on an ambiguous repo path or a malformed
                     project name, and preserves every other config key. Never
                     reaches the network or materializes a directory
  workspace-team     interactively build a nested team workspace beneath the
                     discoverable base: one or more team names, each team's
                     repos declared through the project registry writer, and
                     a member map entry for any repo whose existing local
                     checkout is given — local operations only, never a clone.
                     Refuses (writing nothing) when no base workspace is
                     discoverable, naming `workspace-init` as the remedy, and
                     when standard input is not a terminal

The six read verbs — ``show``, ``status``, ``locate``, ``related``,
``epic-show``, and
``workspace-show`` — additionally accept ``--json``, emitting exactly one JSON
document on stdout in place of their text report, derived from the same data
(spec-status json-output); ``pipeline-show`` accepts it on the same terms, as
the machine contract its skill consumers read instead of the rendered labels,
and ``drift`` accepts it as one report object (spec-status drift-verb).
Exit codes and the ``Error:`` stderr paths are the same in both modes.

The initiative, workspace, and project verbs resolve the workspace from
``--root`` and exit non-zero when no workspace is discoverable.

Where ``[change]`` is omitted it defaults to the currently-selected spec; the
CLI exits non-zero with an error when none is selected — except ``show``, which
reports the workspace board instead (aggregating the declared workspace
projects when the invocation root lies inside none of them). All paths are
resolved under ``--root`` (default: the current working directory), matching
spec_lint.

Exit codes: 0 success, 1 error (unknown change/status, missing plan, no
selection), 2 usage, 3 refusal (a guard blocked a ``set-status`` transition),
4 findings (the supersession gate, the epic amendment gate, or ``drift``
tripped — distinct from a crash).
"""

import argparse
import datetime
import glob
import json
import os
import posixpath
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_report  # noqa: E402
import cli_common as cc  # noqa: E402
import config_registry  # noqa: E402
import spec_common as sc  # noqa: E402
import spec_merge  # noqa: E402
from spec_lint import lint_change, lint_epic, lint_wiki  # noqa: E402

# The six lifecycle statuses, in pipeline order (design D2). ``rejected`` is the
# context-sufficiency gate's parking state — entered by the gate, exited by a
# human transition back to draft/ready after enrichment.
STATUSES = ("draft", "ready", "active", "complete", "verified", "rejected")

# The selection state lives in a repo-local, git-ignored ``state.json`` inside
# the resolved content directory (default ``.shipd/state.json``).
STATE_FILENAME = "state.json"
CURRENT_KEY = "current_spec"

STATUS_LINE_RE = re.compile(r"^Status:\s*(.*?)\s*$")
TITLE_LINE_RE = re.compile(r"^#\s+(.*?)\s*$")
# Checkbox lines in tasks.md: "- [ ]", "- [x]", "- [~]".
CHECKBOX_RE = re.compile(r"^\s*[-*]\s+\[([ xX~])\]")


class StatusError(Exception):
    """A user-facing error: printed as ``Error: ...`` to stderr, exit 1."""


class RefusalError(Exception):
    """A guarded ``set-status`` transition was refused (design D3). The first
    stderr line is ``Refused: <reason>``; ``details`` are extra lines (the
    individual validation errors when structure was the problem). Exit 3."""

    def __init__(self, reason, details=None):
        super().__init__(reason)
        self.reason = reason
        self.details = list(details) if details else []


# ---------------------------------------------------------------------------
# Path helpers
# ---------------------------------------------------------------------------


def _changes_dir(root):
    return os.path.join(sc.specs_dir(root), "planned")


def _change_dir(root, change):
    return os.path.join(_changes_dir(root), change)


def _readable_change_dir(root, change):
    """Resolve a change directory for *reading* (spec-io mediated-read-verb):
    ``planned/<change>/`` first and, when absent, the archived
    ``completed/*-<change>/`` directory — the lexicographically last (newest
    date prefix) when several match. Returns ``None`` when the change lives in
    neither. Read-only callers use this so a reference survives the
    merge/archive; the lifecycle helpers keep resolving ``planned/`` only,
    since an archived change is not a live one."""
    planned = _change_dir(root, change)
    if os.path.isdir(planned):
        return planned
    archives = sorted(
        path for path in glob.glob(
            os.path.join(sc.specs_dir(root), "completed", "*-" + change))
        if os.path.isdir(path))
    return archives[-1] if archives else None


def _plan_path(root, change):
    return os.path.join(_change_dir(root, change), "plan.md")


def _tasks_path(root, change):
    return os.path.join(_change_dir(root, change), "tasks.md")


def _state_path(root):
    return os.path.join(sc.specs_dir(root), STATE_FILENAME)


def _epic_dir(root, slug):
    return os.path.join(sc.specs_dir(root), "epics", slug)


def _epic_path(root, slug):
    return os.path.join(_epic_dir(root, slug), "epic.md")


def _is_main_checkout(root):
    """True when ``root`` is a git main checkout — its ``.git`` is a directory.
    A linked worktree's ``.git`` is a *file* (a ``gitdir:`` pointer), and a
    root with no ``.git`` at all is not a checkout; both return False. This is
    the same stdlib distinction ``build_report.resolve_project_root`` relies
    on — no git subprocess."""
    return os.path.isdir(os.path.join(root, ".git"))


def _is_change(root, change):
    """True when ``change`` names a real change directory under .shipd/planned/.
    No archive exclusion is needed: applied changes live in the sibling
    .shipd/completed/, so .shipd/planned/ holds only live changes."""
    if not change:
        return False
    return os.path.isdir(_change_dir(root, change))


# ---------------------------------------------------------------------------
# State (current selection)
# ---------------------------------------------------------------------------


def read_current(root):
    """Return the currently-selected change name, or None. Never raises: a
    missing or corrupt state file simply means "nothing selected"."""
    path = _state_path(root)
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    if isinstance(data, dict):
        val = data.get(CURRENT_KEY)
        if isinstance(val, str) and val:
            return val
    return None


def write_current(root, change):
    """Record ``change`` as the current selection in .shipd/state.json (the content dir)."""
    path = _state_path(root)
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({CURRENT_KEY: change}, fh, indent=2)
        fh.write("\n")


def _resolve_change(root, change):
    """Return ``change`` if given, else the current selection; error if none."""
    if change:
        return change
    current = read_current(root)
    if not current:
        raise StatusError(
            "no change given and no spec selected "
            "(run `spec_status.py use <change>`)")
    return current


# ---------------------------------------------------------------------------
# Plan header (status)
# ---------------------------------------------------------------------------


def read_status(root, change):
    """Return the change's status value, or None when the plan is missing
    or carries no valid ``Status:`` line. A value outside the six statuses is
    treated as invalid (None)."""
    path = _plan_path(root, change)
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return None
    for line in text.splitlines():
        m = STATUS_LINE_RE.match(line)
        if m:
            val = m.group(1)
            return val if val in STATUSES else None
    return None


def write_status(root, change, status):
    """Write ``status`` into the change's plan header, rewriting an
    existing ``Status:`` line or inserting the ``# <change>`` + ``Status:``
    header when the plan lacks one. The plan must exist."""
    path = _plan_path(root, change)
    if not os.path.isfile(path):
        raise StatusError("plan.md not found for change '%s'" % change)
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    lines = text.splitlines()

    # Rewrite an existing Status: line in place.
    rewritten = False
    for i, line in enumerate(lines):
        if STATUS_LINE_RE.match(line):
            lines[i] = "Status: %s" % status
            _write_lines(path, lines, text)
            rewritten = True
            break

    if not rewritten:
        # No Status line: insert the header. Reuse a matching title on line 1 if
        # present, otherwise prepend the full "# <change>" + "Status:" header.
        if lines and TITLE_LINE_RE.match(lines[0]) \
                and TITLE_LINE_RE.match(lines[0]).group(1) == change:
            lines.insert(1, "Status: %s" % status)
        else:
            header = ["# %s" % change, "Status: %s" % status, ""]
            lines = header + lines
        _write_lines(path, lines, text)

    # Best-effort flow-time-series capture: a status write is one of the three
    # lifecycle mutation chokepoints (delivery-metrics flow-timeseries).
    _record_flow_snapshot(root)


def _record_flow_snapshot(root):
    """Append a best-effort delivery-metrics flow snapshot for ``root``.

    A capture failure — any exception, including an unwritable log destination —
    is swallowed so a lifecycle mutation is never blocked (heartbeat's
    write-tolerance rule). ``metrics`` is imported lazily inside the guard so the
    status engine never hard-depends on it."""
    try:
        import metrics
        metrics.record_flow(root)
    except Exception:
        pass


def _write_lines(path, lines, original):
    """Write ``lines`` back to ``path``, preserving a trailing newline if the
    original file had one (plans normally do)."""
    out = "\n".join(lines)
    if original.endswith("\n") or not original:
        out += "\n"
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(out)


# ---------------------------------------------------------------------------
# Task progress (tasks.md checkboxes)
# ---------------------------------------------------------------------------


def count_tasks(root, change):
    """Return (done, in_progress, total) checkbox counts, or None when
    tasks.md is absent. done counts ``- [x]``; in-progress counts ``- [~]``;
    total counts every checkbox line."""
    path = _tasks_path(root, change)
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return None
    done = in_progress = total = 0
    for line in text.splitlines():
        m = CHECKBOX_RE.match(line)
        if not m:
            continue
        mark = m.group(1)
        total += 1
        if mark in ("x", "X"):
            done += 1
        elif mark == "~":
            in_progress += 1
    return (done, in_progress, total)


def derive_status(counts):
    """Map task counts to a derived pipeline status within {ready, active,
    complete} per design D2. ``counts`` is (done, in_progress, total) or None
    (no tasks.md → treated as none-started)."""
    if counts is None:
        return "ready"
    done, in_progress, total = counts
    if total > 0 and done == total:
        return "complete"
    if done > 0 or in_progress > 0:
        return "active"
    return "ready"


# ---------------------------------------------------------------------------
# Verbs
# ---------------------------------------------------------------------------

# The content directory's layout: the master library, the in-flight changes,
# the applied archives, and the research reports' home. Everything else under
# the content directory is created lazily by the emit and merge engines, so
# ``init`` makes these four and nothing else.
LAYOUT_DIRS = ("verified", "planned", "completed", "research")

# The copyable config reference `init` installs into the content directory
# (spec-status layout-init-verb). Its filename is the same on both sides of the
# copy, and the source is resolved relative to this script rather than to any
# repo layout, so the same path holds in a repo checkout and in the plugin's
# cache snapshot.
CONFIG_SAMPLE_NAME = "shipd.config.example.json"


def config_sample_source():
    """Absolute path of the plugin's copyable config reference, resolved
    ``__file__``-relative as ``../references/<name>``."""
    return os.path.normpath(os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "references",
        CONFIG_SAMPLE_NAME))


def _install_config_sample(root, specs):
    """Install the config reference as ``<specs>/<name>`` and report it with one
    ``created``/``exists`` line — no trailing separator, it is a file
    (spec-status layout-init-verb).

    Never clobbers: while any filesystem object sits at the destination it is
    the user's copy, left byte-for-byte untouched and reported ``exists``. A
    missing source warns on stderr naming the probed path and installs nothing,
    leaving the caller's exit code unchanged — the layout, not the sample, is
    ``init``'s contract, so a broken snapshot must not block scaffolding."""
    dest = os.path.join(specs, CONFIG_SAMPLE_NAME)
    if os.path.exists(dest) or os.path.islink(dest):
        print("exists %s" % os.path.relpath(dest, root))
        return
    source = config_sample_source()
    if not os.path.isfile(source):
        sys.stderr.write(
            "Warning: config example not found at %s — skipping its "
            "installation\n" % source)
        return
    with open(source, "rb") as fh:
        payload = fh.read()
    with open(dest, "wb") as fh:
        fh.write(payload)
    print("created %s" % os.path.relpath(dest, root))


def cmd_init(root):
    """Create ``root``'s content-directory layout — ``verified/``,
    ``planned/``, ``completed/``, and ``research/`` — and report its readiness
    (spec-status layout-init-verb).

    The content directory resolves through the layered configuration, so a
    declared ``dir`` key is honored. Check-then-create: every target is probed
    before the first directory is made, so a non-directory anywhere on the
    layout's paths refuses the whole run rather than leaving it half-created.
    Creation is ``exist_ok``, so an existing directory — and everything already
    inside it — is left exactly as it was, and a re-run is a no-op that still
    exits ``0``.

    The plugin's copyable config reference is then installed into the content
    directory by :func:`_install_config_sample`, reported on its own line
    between the directory lines and the ready summary.

    The two local-state ignore rules — the content directory's ``state.json``
    and ``autopilot/`` — are then seeded into the root's ``.gitignore`` by
    :func:`spec_common.ensure_local_state_untracked`, one ``ignored``/``exists``
    line per rule, and either path git already tracks is untracked from the
    index (the file kept on disk), one ``untracked`` line per path. So a fresh
    repo never begins tracking the engine's local scratch, and an older one
    that already does stops on the next ``init``."""
    specs = sc.specs_dir(root)
    targets = [os.path.join(specs, name) for name in LAYOUT_DIRS]
    for path in [specs] + targets:
        if os.path.exists(path) and not os.path.isdir(path):
            raise StatusError(
                "%s exists but is not a directory — move it aside and re-run"
                % path)
    for path in targets:
        existed = os.path.isdir(path)
        os.makedirs(path, exist_ok=True)
        print("%s %s%s" % ("exists" if existed else "created",
                           os.path.relpath(path, root), os.sep))
    _install_config_sample(root, specs)
    # The engine's local scratch is never committed (statusline
    # current-spec-selection): seed the ignore rules and untrack whatever git
    # already holds, reporting every step.
    appended, untracked = sc.ensure_local_state_untracked(root)
    for rule, added in appended:
        print("%s %s" % ("ignored" if added else "exists", rule))
    for path in untracked:
        print("untracked %s" % path)
    # Declare the grammar the scaffolded layout is written under
    # (schema-versioning schema-marker-stamping). A repo already marked at a
    # different major keeps its marker — `init` is the one verb exempt from the
    # compatibility gate, so it must not rewrite what the gate refuses.
    sc.stamp_schema_marker(root)
    print("all shipd directories are ready")
    return 0


def cmd_init_status(root, unattended=False, as_json=False):
    """Report whether ``root`` is set up — ``first-run``, ``layout-missing``,
    or ``ready`` — and the action a skill takes (spec-status
    layout-status-verb). Read-only: nothing is created or changed.

    ``ready`` when every :data:`LAYOUT_DIRS` name is a directory under the
    resolved content directory; else ``first-run`` when the root holds no
    ``.shipd-config.json`` file and the content directory does not exist; else
    ``layout-missing``. Unattended when ``unattended`` is set or
    ``SHIPD_UNATTENDED`` is exactly ``1``. The action is ``none`` for
    ``ready``, ``scaffold`` for ``layout-missing``, and ``wizard`` for an
    attended ``first-run`` (``scaffold`` when unattended). Exit ``0`` for
    every verdict."""
    content = sc.specs_dir(root)
    if all(os.path.isdir(os.path.join(content, name))
           for name in LAYOUT_DIRS):
        verdict = "ready"
    elif (not os.path.isfile(os.path.join(root, ".shipd-config.json"))
          and not os.path.isdir(content)):
        verdict = "first-run"
    else:
        verdict = "layout-missing"
    unattended = bool(unattended) or os.environ.get("SHIPD_UNATTENDED") == "1"
    if verdict == "ready":
        action = "none"
    elif verdict == "first-run" and not unattended:
        action = "wizard"
    else:
        action = "scaffold"
    absolute = os.path.abspath(content)
    if as_json:
        print(json.dumps({"verdict": verdict, "content_dir": absolute,
                          "unattended": unattended, "action": action}))
        return 0
    rel = os.path.relpath(absolute, os.path.abspath(root))
    shown = absolute if rel == os.pardir or rel.startswith(os.pardir + os.sep) \
        else rel
    print("verdict: %s" % verdict)
    print("content-dir: %s" % shown)
    print("unattended: %s" % ("true" if unattended else "false"))
    print("action: %s" % action)
    return 0


def cmd_use(root, change):
    if not _is_change(root, change):
        raise StatusError("unknown change '%s' (no directory under %s)"
                          % (change, _changes_dir(root)))
    # Enforce the git-ignore the selection state has always required
    # (statusline current-spec-selection), so a repo that never added the rule
    # by hand self-heals on the next selection rather than committing — and
    # conflicting on — the one line every sibling build rewrites. Reported on
    # stderr so stdout stays the change name alone.
    _appended, untracked = sc.ensure_local_state_untracked(root)
    for path in untracked:
        sys.stderr.write("untracked %s\n" % path)
    write_current(root, change)
    print(change)
    return 0


def cmd_current(root):
    current = read_current(root)
    if current:
        print(current)
    return 0


def _plan_metadata(root, change):
    """Return the change plan's recognized header metadata as ordered
    ``(key, value)`` pairs (unrecognized keys filtered out), or ``[]`` when the
    plan is missing or carries no metadata block."""
    path = _plan_path(root, change)
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return []
    return [(k, v) for k, v in sc.parse_plan_metadata(text)
            if k in sc.METADATA_KEYS]


def _epic_fallback(root, name):
    """The root hosting the epic ``name`` falls back to, or ``None`` when
    ``name`` names a change or no candidate hosts such an epic — the ``status``
    epic fallback (spec-status status-cli). Resolution lives here at the CLI
    rather than in a skill so every caller (the ``shipd`` dispatcher included)
    gains it.

    Discovery goes through :func:`_epic_hosting_root`, so an epic authored
    inside a ``.worktrees/<name>`` worktree and not yet merged falls back
    exactly as a root-hosted one does. Scoped to the invocation root's own
    universe: ``status`` reports a bare status value carrying no project
    context, so — unlike ``show``'s board-shaped fallback, which resolves
    through :func:`_epic_hosting_universe` — it never reaches a declared
    project repo."""
    if _is_change(root, name):
        return None
    return _epic_hosting_root(root, name)


def _change_report_data(root, change):
    """The ``show`` report for a change as a JSON-ready dict (spec-status
    json-output): its name, the ``change`` kind discriminator, its status,
    its ``tasks`` counts (``None`` when the change carries no checklist), and
    its plan metadata. The single source both renderings below read, so the
    text and JSON forms cannot drift."""
    counts = count_tasks(root, change)
    tasks = None
    if counts is not None:
        done, in_progress, total = counts
        tasks = {"done": done, "in_progress": in_progress, "total": total}
    return {
        "name": change,
        "kind": "change",
        "status": read_status(root, change) or "?",
        "tasks": tasks,
        # Ordered pairs, never a dict: `Fixes:` is repeatable (shipd-spec-format
        # plan-header-metadata), and collapsing it would drop lines from the
        # text report. :func:`_json_ready` groups them for the JSON document.
        "metadata": _plan_metadata(root, change),
    }


def _change_report_lines(data):
    """The text ``show`` report for a change, rendered from
    :func:`_change_report_data`."""
    tasks = data["tasks"]
    if tasks is None:
        lines = ["%s: %s" % (data["name"], data["status"])]
    else:
        lines = ["%s: %s (%d/%d tasks)"
                 % (data["name"], data["status"], tasks["done"],
                    tasks["total"])]
    for key, value in data["metadata"]:
        lines.append("%s: %s" % (key, value))
    return lines


def _metadata_object(pairs):
    """Group ordered ``(key, value)`` header-metadata pairs into the JSON
    ``metadata`` object (spec-status json-output): a key appearing once maps to
    its string value, a key appearing more than once maps to the array of its
    values in file order.

    Metadata keys are not unique — ``Fixes:`` is explicitly repeatable
    (shipd-spec-format plan-header-metadata) — so the data layer keeps the
    ordered pair list the parsers yield and the text renderer prints one line
    per pair. Only this projection, on the JSON path, ever groups them, which
    is why a repeated key survives both renderings."""
    counts = {}
    for key, _value in pairs:
        counts[key] = counts.get(key, 0) + 1
    grouped = {}
    for key, value in pairs:
        if counts[key] == 1:
            grouped[key] = value
        else:
            grouped.setdefault(key, []).append(value)
    return grouped


def _json_ready(data):
    """Project one read verb's data onto its JSON document: the ordered
    ``metadata`` pair list the data layer carries becomes the grouped object
    (:func:`_metadata_object`). Every other key passes through untouched, and a
    verb whose data carries no metadata is returned as-is."""
    if "metadata" not in data:
        return data
    projected = dict(data)
    projected["metadata"] = _metadata_object(data["metadata"])
    return projected


def _emit(data, lines, as_json):
    """Render one read verb's result: the JSON document when ``as_json``, else
    the text ``lines``. The one place the two modes part company (spec-status
    json-output) — everything above it computes the same values for both."""
    if as_json:
        print(json.dumps(_json_ready(data)))
    else:
        for line in lines:
            print(line)
    return 0


def cmd_show(root, change, as_json=False):
    # No name and no selection: the board's own no-argument view is the whole
    # workspace, so report it rather than erroring (spec-status
    # workspace-board-report). Checked ahead of `_resolve_change`, which keeps
    # raising for `status`/`validate`/`set-status`/`sync`.
    if not change and read_current(root) is None:
        data = _workspace_report_data(root)
        return _emit(data, _workspace_report_lines(data), as_json)
    change = _resolve_change(root, change)
    # The epic fallback resolves across universes exactly as `epic-show` does,
    # so the two verbs keep printing byte-identical reports; `_is_change` is
    # the same guard :func:`_epic_fallback` applies for `status`.
    hosted = (None if _is_change(root, change)
              else _epic_hosting_universe(root, change))
    if hosted is not None:
        project, universe_root, _hosting_root = hosted
        data = _epic_report_data(universe_root, change, project=project)
        return _emit(data, _epic_report_lines(data), as_json)
    data = _change_report_data(root, change)
    return _emit(data, _change_report_lines(data), as_json)


def cmd_status(root, change, as_json=False):
    change = _resolve_change(root, change)
    hosting_root = _epic_fallback(root, change)
    if hosting_root is not None:
        # The status is read from the root that hosts the epic — a worktree's
        # when the epic was authored there and has not merged yet.
        kind = "epic"
        status = read_epic_status(hosting_root, change) or "?"
    else:
        kind = "change"
        status = read_status(root, change) or "?"
    return _emit({"name": change, "kind": kind, "status": status},
                 [status], as_json)


def cmd_validate(root, change):
    change = _resolve_change(root, change)
    errors = lint_change(root, change)
    if errors:
        for err in errors:
            print("ERROR: %s" % err, file=sys.stderr)
        print("%d error(s) in change '%s'." % (len(errors), change),
              file=sys.stderr)
        return 1
    print("OK: change '%s' is valid." % change)
    return 0


def _check_guards(root, change, status):
    """Enforce the design D2 transition guards for targeting ``status``, raising
    :class:`RefusalError` when a guard blocks the write. ``draft`` and
    ``rejected`` have no guards (a rejected plan may be structurally broken —
    that is the point); ``ready``/``active`` require the change to validate;
    ``complete``/``verified`` additionally require a finished task checklist."""
    if status in ("draft", "rejected"):
        return
    # ready/active/complete/verified all require structural validation.
    errors = [str(err) for err in lint_change(root, change)]
    if errors:
        raise RefusalError(
            "setting %s requires the change to validate" % status, errors)
    if status not in ("complete", "verified"):
        return
    # complete/verified additionally require a finished checklist.
    counts = count_tasks(root, change)
    if counts is None:
        raise RefusalError(
            "setting %s requires all tasks done (tasks.md not found)" % status)
    done, in_progress, total = counts
    if total == 0:
        raise RefusalError(
            "setting %s requires all tasks done (tasks.md has no checkboxes)"
            % status)
    pending = total - done - in_progress
    if pending > 0 or in_progress > 0:
        raise RefusalError(
            "setting %s requires all tasks done (%d/%d done, %d in progress)"
            % (status, done, total, in_progress))


def cmd_set_status(root, status, change, force):
    if status not in STATUSES:
        raise StatusError("invalid status '%s' (expected one of: %s)"
                          % (status, ", ".join(STATUSES)))
    change = _resolve_change(root, change)
    if not os.path.isfile(_plan_path(root, change)):
        raise StatusError("plan.md not found for change '%s'" % change)
    if not force:
        _check_guards(root, change, status)
    write_status(root, change, status)
    # A status write into an external store auto-commits locally, scoped to the
    # rewritten plan (shipd-config store-autocommit); a no-op for an in-repo
    # plan, and a commit failure never fails the transition.
    sc.store_autocommit(root, [_plan_path(root, change)],
                        "shipd: set-status %s %s" % (change, status))
    print(status)
    return 0


def cmd_sync(root, change):
    change = _resolve_change(root, change)
    path = _plan_path(root, change)
    if not os.path.isfile(path):
        raise StatusError("plan.md not found for change '%s'" % change)
    current = read_status(root, change)
    # Never touch draft, verified, or rejected — entering/leaving the pipeline
    # (and the gate's parking state) is an explicit act (design D2).
    if current in ("draft", "verified", "rejected"):
        print(current)
        return 0
    derived = derive_status(count_tasks(root, change))
    write_status(root, change, derived)
    print(derived)
    return 0


def cmd_locate(root, change, as_json=False):
    """Search for an installed ``change`` across the universes the engine's
    shared universe-discovery seam yields (spec-status locate-verb;
    shipd-workspace workspace-universe-discovery), in seam order — the
    invocation root's own universe first, then each declared project repo in
    slug order. Within each universe it probes that universe's resolved
    ``planned/`` first, then each ``.worktrees/<name>`` directory under it in
    sorted name order (:func:`candidate_roots`, the single-level walk
    every probe in this file shares). Where ``change`` is omitted, falls back
    to the currently selected spec via ``_resolve_change``, raising when none
    is selected. The content directory is resolved independently per candidate
    root, so a worktree may carry its own ``.shipd-config.json``. Print one
    keyed block per match — ``change:``, ``root:`` (absolute), ``dir:``
    (relative to that root), ``status:`` (``?`` when missing or invalid), and
    — for a match from a declared project universe only — ``project:`` (the
    owning project's slug) — separated by a blank line, the invocation root's
    own match first. Exit 0 on at least one match; raise (exit 1) naming the
    probed locations when none. With ``as_json``, the same rows are emitted as
    one JSON array instead, every row carrying ``project`` (slug or ``null``)
    (spec-status json-output). No git, model, or network calls."""
    change = _resolve_change(root, change)
    probed = []
    matches = []

    def _probe(project, candidate):
        probed.append(candidate)
        try:
            cdir = os.path.join(sc.specs_dir(candidate), "planned", change)
        except sc.ConfigError:
            return
        if os.path.isdir(cdir):
            matches.append((project, candidate))

    # Each universe in seam order; within one, its root first, then each of its
    # worktree directories in sorted name order.
    for project, universe_root in sc.aggregation_universes(root):
        for candidate in candidate_roots(universe_root):
            _probe(project, candidate)

    if not matches:
        raise StatusError(
            "change '%s' not found; probed: %s"
            % (change, ", ".join(probed)))

    rows = []
    for project, candidate in matches:
        cdir = os.path.join(sc.specs_dir(candidate), "planned", change)
        rows.append({
            "change": change,
            "root": os.path.abspath(candidate),
            "dir": os.path.relpath(cdir, candidate),
            "status": read_status(candidate, change) or "?",
            "project": project,
        })
    if as_json:
        print(json.dumps(rows))
        return 0
    print("\n\n".join(
        "change: %s\nroot: %s\ndir: %s\nstatus: %s%s"
        % (row["change"], row["root"], row["dir"], row["status"],
           "\nproject: %s" % row["project"] if row["project"] else "")
        for row in rows))
    return 0


# ---------------------------------------------------------------------------
# Related-artifacts search (spec-status related-verb)
# ---------------------------------------------------------------------------

# Archived change directories are ``<YYYY-MM-DD>-<slug>``; the date prefix is
# stripped from the printed slug so it feeds ``cat change <slug>`` directly
# (the same shape ``bin/shipd``'s ``ARCHIVE_DIR_RE`` matches).
ARCHIVE_DIR_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-(.+)$")

# ``related`` prints at most this many keyed blocks, then a remainder line.
RELATED_MAX_BLOCKS = 10


def _dir_names(parent):
    """The sorted names of ``parent``'s subdirectories, or an empty list when
    it does not exist — a missing corpus directory is skipped, not an error."""
    if not os.path.isdir(parent):
        return []
    return sorted(name for name in os.listdir(parent)
                  if os.path.isdir(os.path.join(parent, name)))


def _change_artifact_files(cdir):
    """The files a change directory contributes to the search corpus: its
    ``plan.md``, its ``tasks.md``, and every delta ``specs/*/spec.md``."""
    paths = []
    for name in ("plan.md", "tasks.md"):
        path = os.path.join(cdir, name)
        if os.path.isfile(path):
            paths.append(path)
    specs_root = os.path.join(cdir, "specs")
    if os.path.isdir(specs_root):
        for capability in sorted(os.listdir(specs_root)):
            spec = os.path.join(specs_root, capability, "spec.md")
            if os.path.isfile(spec):
                paths.append(spec)
    return paths


def _related_wiki_artifacts(root):
    """The workspace wiki's ``wiki/<slug>.md`` pages as corpus records. The
    store is resolved through workspace discovery, and *any* resolution failure
    — no discoverable workspace, a malformed config, an unreadable store —
    yields no pages, so the wiki surface degrades silently while every other
    surface still searches (spec-status related-verb)."""
    try:
        pages = os.path.join(_wiki_store(root, personal=False), "wiki")
        names = sorted(os.listdir(pages))
    except (StatusError, sc.ConfigError, OSError):
        return []
    artifacts = []
    for name in names:
        path = os.path.join(pages, name)
        if name.endswith(".md") and os.path.isfile(path):
            artifacts.append(("wiki", name[:-len(".md")], path, [path]))
    return artifacts


def _related_candidate_artifacts(candidate):
    """One ``(kind, slug, path, files)`` record per searchable artifact under
    a single candidate root's resolved content directory: its verified
    capabilities, planned changes, completed archives (slug date-stripped),
    research reports, installed documents (``docs/<slug>/doc.md``), and epics.
    ``path`` identifies the artifact — its single
    file for the one-file kinds, its directory for a change — while ``files``
    is everything the score sums over."""
    specs = sc.specs_dir(candidate)
    artifacts = []

    for slug in _dir_names(os.path.join(specs, "verified")):
        path = os.path.join(specs, "verified", slug, "spec.md")
        if os.path.isfile(path):
            artifacts.append(("verified", slug, path, [path]))

    for slug in _dir_names(os.path.join(specs, "planned")):
        cdir = os.path.join(specs, "planned", slug)
        files = _change_artifact_files(cdir)
        if files:
            artifacts.append(("planned", slug, cdir, files))

    completed = os.path.join(specs, "completed")
    for name in _dir_names(completed):
        cdir = os.path.join(completed, name)
        files = _change_artifact_files(cdir)
        if files:
            match = ARCHIVE_DIR_RE.match(name)
            artifacts.append(
                ("completed", match.group(1) if match else name, cdir, files))

    for slug in _dir_names(os.path.join(specs, "research")):
        path = os.path.join(specs, "research", slug, "report.md")
        if os.path.isfile(path):
            artifacts.append(("research", slug, path, [path]))

    for slug in _dir_names(os.path.join(specs, "docs")):
        path = os.path.join(specs, "docs", slug, "doc.md")
        if os.path.isfile(path):
            artifacts.append(("docs", slug, path, [path]))

    for slug in _dir_names(os.path.join(specs, "epics")):
        path = os.path.join(specs, "epics", slug, "epic.md")
        if os.path.isfile(path):
            artifacts.append(("epic", slug, path, [path]))

    return artifacts


def _related_corpus(root):
    """Every searchable artifact as a ``(kind, slug, path, files)`` record
    (spec-status related-verb).

    The corpus spans the invocation root's own universe — the root first, then
    each ``.worktrees/<name>`` under it in sorted name order
    (:func:`candidate_roots`) — so an artifact authored in a worktree is
    searchable from the main checkout, exactly as ``cat`` and ``locate``
    resolve one. Each candidate's content directory resolves independently and
    a candidate whose configuration is unreadable is skipped silently. A
    ``(kind, slug)`` pair hosted by more than one candidate is collected once,
    the first candidate in that order — the invocation root — winning.

    The corpus deliberately stops at that universe: it never spans declared
    project repos, because the verb searches the repository it runs in, and
    workspace-level knowledge is the wiki surface appended last (unchanged,
    resolved from the invocation root's workspace chain)."""
    artifacts = []
    seen = set()
    for candidate in candidate_roots(root):
        try:
            found = _related_candidate_artifacts(candidate)
        except sc.ConfigError:
            continue
        for record in found:
            key = (record[0], record[1])
            if key not in seen:
                seen.add(key)
                artifacts.append(record)

    artifacts.extend(_related_wiki_artifacts(root))
    return artifacts


def _related_score(files, terms):
    """The artifact's hit count: for every term, its case-insensitive substring
    occurrences, summed over every one of the artifact's files. An unreadable
    file contributes nothing rather than raising."""
    total = 0
    for path in files:
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                text = fh.read().lower()
        except OSError:
            continue
        for term in terms:
            total += text.count(term)
    return total


def _related_path(root, path):
    """An artifact's reported path: relative to ``root`` when it lives inside
    it, absolute otherwise (a wiki store hosted outside the repo)."""
    rel = os.path.relpath(path, root)
    if rel == os.pardir or rel.startswith(os.pardir + os.sep):
        return os.path.abspath(path)
    return rel


def _render_ranked_matches(root, artifacts, terms, as_json=False):
    """Score ``artifacts`` against ``terms`` and print the ranked matches — the
    output contract every ranked-retrieval verb shares (spec-status
    related-verb, search-verb), so ``related`` and ``search`` differ only in
    the corpus they hand in.

    Artifacts with no hits are dropped; the rest sort by score descending, then
    kind, then slug, so the ordering is fully deterministic. At most
    :data:`RELATED_MAX_BLOCKS` keyed blocks print (``kind:``, ``slug:``,
    ``score:``, ``path:``), followed by a single line naming the remaining
    matches when more matched. With ``as_json``, the same capped rows are
    emitted as one JSON array instead. No match raises (exit 1)."""
    lowered = [term.lower() for term in terms]
    rows = []
    for kind, slug, path, files in artifacts:
        score = _related_score(files, lowered)
        if score:
            rows.append({"kind": kind, "slug": slug, "score": score,
                         "path": _related_path(root, path)})
    if not rows:
        raise StatusError(
            "no artifacts match %s"
            % ", ".join("'%s'" % term for term in terms))
    rows.sort(key=lambda row: (-row["score"], row["kind"], row["slug"]))
    shown = rows[:RELATED_MAX_BLOCKS]
    remaining = len(rows) - len(shown)
    if as_json:
        print(json.dumps(shown))
        return 0
    print("\n\n".join(
        "kind: %s\nslug: %s\nscore: %d\npath: %s"
        % (row["kind"], row["slug"], row["score"], row["path"])
        for row in shown))
    if remaining:
        print("… and %d more" % remaining)
    return 0


def cmd_related(root, terms, as_json=False):
    """Rank the spec library's artifacts by case-insensitive term-hit count
    (spec-status related-verb) — the retrieval step ``/s:fix`` runs before it
    reads any code. The searched surfaces are the verified capabilities,
    planned changes, completed archives, research reports, installed documents
    (kind ``docs``), epics, and — where discoverable — the workspace wiki's
    pages; the ranking and printing are
    :func:`_render_ranked_matches`. Read-only: no git, model, or network
    calls."""
    return _render_ranked_matches(root, _related_corpus(root), terms, as_json)


# ---------------------------------------------------------------------------
# Superset search (spec-status search-verb)
# ---------------------------------------------------------------------------

# A tracked file above this size never enters the code corpus: the guard keeps
# an interactive search's runtime bounded on a repo carrying large generated
# or vendored files.
SEARCH_MAX_CODE_BYTES = 1024 * 1024

# A NUL byte among a tracked file's first bytes marks it binary, so it is not
# read as text — the sniff git itself uses, and cheaper than any extension
# allowlist is accurate.
SEARCH_BINARY_SNIFF_BYTES = 8192


def _search_initiative_artifacts(root):
    """The workspace's ``initiatives/<slug>/brief.md`` briefs as corpus records
    (spec-status search-verb).

    The anchor resolves through :func:`spec_common.resolve_wiki_root` — the
    same single seam the wiki surface uses, so the two workspace-level surfaces
    can never disagree about which workspace they read. Any resolution failure
    — nothing discoverable, a malformed config, an unreadable directory —
    yields no records, so the surface degrades silently while every other
    surface still searches."""
    artifacts = []
    try:
        resolved = sc.resolve_wiki_root(root)
        if resolved is None:
            return []
        anchor = resolved[0]
        for slug in sorted(os.listdir(sc.initiatives_dir(anchor))):
            path = sc.initiative_brief_path(anchor, slug)
            if os.path.isfile(path):
                artifacts.append(("initiative", slug, path, [path]))
    except (sc.ConfigError, OSError):
        return []
    return artifacts


def _search_prd_artifacts(root):
    """The workspace's ``prds/<slug>/prd.md`` documents as corpus records
    (spec-status search-verb, shipd-prd prd-store-format).

    The anchor resolves through the same :func:`spec_common.resolve_wiki_root`
    seam the wiki and initiative surfaces use, so the workspace-level surfaces
    can never disagree about which workspace they read. Any resolution failure
    — nothing discoverable, a malformed config, no ``prds/`` directory —
    yields no records, so the surface degrades silently while every other
    surface still searches."""
    artifacts = []
    try:
        resolved = sc.resolve_wiki_root(root)
        if resolved is None:
            return []
        anchor = resolved[0]
        for slug in sorted(os.listdir(sc.prds_dir(anchor))):
            path = sc.prd_path(anchor, slug)
            if os.path.isfile(path):
                artifacts.append(("prd", slug, path, [path]))
    except (sc.ConfigError, OSError):
        return []
    return artifacts


def _search_is_readable_text(path):
    """True when a tracked file is small enough and textual enough to search:
    at most :data:`SEARCH_MAX_CODE_BYTES`, no NUL byte in its first
    :data:`SEARCH_BINARY_SNIFF_BYTES`, and readable at all. Anything else —
    a huge asset, a binary, a broken symlink, a submodule directory — is
    skipped rather than raising."""
    try:
        if os.path.getsize(path) > SEARCH_MAX_CODE_BYTES:
            return False
        with open(path, "rb") as fh:
            head = fh.read(SEARCH_BINARY_SNIFF_BYTES)
    except OSError:
        return False
    return b"\0" not in head


def _search_code_artifacts(root):
    """The invocation root's git-tracked files as corpus records (spec-status
    search-verb), each slugged by its root-relative path so a block reads as
    the file it names.

    ``git ls-files`` defines the surface, so the repo's own ignore rules apply
    for free and no directory walk is needed. Where git is unavailable or exits
    non-zero — the root is not a work tree — the surface yields nothing and
    every other surface still searches. Files under the resolved content
    directory are skipped: they already rank as artifact records, and counting
    them twice would let the spec library outvote the code."""
    try:
        proc = subprocess.run(["git", "ls-files", "-z"], cwd=root,
                              capture_output=True)
        if proc.returncode != 0:
            return []
        specs = os.path.abspath(sc.specs_dir(root))
    except (sc.ConfigError, OSError):
        return []
    artifacts = []
    for rel in proc.stdout.decode("utf-8", "replace").split("\0"):
        if not rel:
            continue
        path = os.path.join(root, rel)
        if os.path.abspath(path).startswith(specs + os.sep):
            continue
        if _search_is_readable_text(path):
            artifacts.append(("code", rel, path, [path]))
    return artifacts


def cmd_search(root, terms, as_json=False):
    """Rank a superset of ``related``'s corpus by case-insensitive term-hit
    count (spec-status search-verb) — the retrieval step a discovery flow runs
    before it interrogates anyone.

    The corpus is ``related``'s exactly (:func:`_related_corpus`: the root and
    its worktrees, deduped root-first, plus the workspace wiki), extended with
    the workspace's initiative briefs, the workspace's PRDs, and the invocation
    root's git-tracked files. The three new surfaces append after it, and the
    shared
    rank-and-render tail (:func:`_render_ranked_matches`) sorts the whole,
    so ordering, the ten-block cap, ``--json``, and the no-match error are
    ``related``'s own — this verb only widens what is searched, and leaves
    ``related`` itself untouched. Read-only: the one subprocess is
    ``git ls-files``; no model or network calls."""
    corpus = (_related_corpus(root)
              + _search_initiative_artifacts(root)
              + _search_prd_artifacts(root)
              + _search_code_artifacts(root))
    return _render_ranked_matches(root, corpus, terms, as_json)


# ---------------------------------------------------------------------------
# Oracle lookup (spec-status oracle-lookup-verb)
# ---------------------------------------------------------------------------

# Per-rung snippet cap, total output cap, snippet length cap.
ORACLE_RUNG_MAX = 4
ORACLE_OUTPUT_MAX = 6000
ORACLE_SNIPPET_MAX = 400
ORACLE_PENDING_MAX = 4

_ORACLE_ADVISORY_PAGE_RE = re.compile(
    r"^\W*Authority:\s*advisory\b", re.IGNORECASE | re.MULTILINE)
_ORACLE_ID_RE = re.compile(r"^id:\s*(\S+)\s*$")


def _oracle_paragraphs(text):
    """Split ``text`` into blank-line-separated paragraphs (lists of lines)."""
    paragraphs, current = [], []
    for line in text.splitlines():
        if line.strip():
            current.append(line)
        elif current:
            paragraphs.append(current)
            current = []
    if current:
        paragraphs.append(current)
    return paragraphs


def _oracle_terms(terms):
    """Lowercased, de-duplicated, non-empty terms in first-seen order."""
    seen, out = set(), []
    for term in terms:
        low = term.strip().lower()
        if low and low not in seen:
            seen.add(low)
            out.append(low)
    return out


def _oracle_score(text, terms):
    """``(distinct terms hit, total hits)`` of ``text`` for ``terms``."""
    low = text.lower()
    counts = [low.count(term) for term in terms]
    return sum(1 for c in counts if c), sum(counts)


def _oracle_snippet(text, terms):
    """``text`` with whitespace runs collapsed, clipped to at most
    :data:`ORACLE_SNIPPET_MAX` characters around the first term hit."""
    flat = " ".join(text.split())
    if len(flat) <= ORACLE_SNIPPET_MAX:
        return flat
    low = flat.lower()
    hits = [low.find(t) for t in terms if low.find(t) >= 0]
    first = min(hits) if hits else 0
    start = max(0, first - ORACLE_SNIPPET_MAX // 4)
    start = min(start, len(flat) - ORACLE_SNIPPET_MAX)
    return flat[start:start + ORACLE_SNIPPET_MAX]


def _oracle_read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return None


def _oracle_match(text, terms, need, snippet_text=None):
    """A match record for ``text`` (``score``, ``snippet``) or ``None`` when
    fewer than ``need`` distinct terms hit."""
    distinct, total = _oracle_score(text, terms)
    if distinct < need:
        return None
    return {"score": (distinct, total),
            "snippet": _oracle_snippet(snippet_text or text, terms)}


def _oracle_ranked(matches):
    """Rank ``matches`` by distinct terms then total hits, stably."""
    return sorted(matches, key=lambda m: (-m["score"][0], -m["score"][1]))


def _oracle_store_matches(store, suffix, terms, need):
    """The page matches then the answered-queue-block matches of one wiki
    ``store``, each ranked, citations carrying ``suffix``."""
    pages, blocks = [], []
    pages_dir = os.path.join(store, "wiki")
    if os.path.isdir(pages_dir):
        for fname in sorted(os.listdir(pages_dir)):
            path = os.path.join(pages_dir, fname)
            if not fname.endswith(".md") or not os.path.isfile(path):
                continue
            text = _oracle_read(path)
            if text is None:
                continue
            advisory = bool(_ORACLE_ADVISORY_PAGE_RE.search(text))
            for para in _oracle_paragraphs(text):
                m = _oracle_match("\n".join(para), terms, need)
                if m:
                    m["cite"] = "[[%s]]%s" % (fname[:-3], suffix)
                    m["advisory"] = advisory
                    pages.append(m)
    queue_text = _oracle_read(os.path.join(store, "queue.md"))
    if queue_text is not None:
        for qid, fields in sc.parse_queue_blocks(queue_text):
            answer = fields.get("Answer", "").strip()
            if answer == "pending":
                continue
            full = " ".join(fields.get(k, "") for k in
                            ("Question", "Options", "Recommendation",
                             "Answer"))
            shown = "Question: %s Answer: %s" % (
                fields.get("Question", ""), answer)
            m = _oracle_match(full, terms, need, shown)
            if m:
                m["cite"] = "queue %s%s" % (qid, suffix)
                m["advisory"] = answer.startswith("advisory: ")
                blocks.append(m)
    return _oracle_ranked(pages) + _oracle_ranked(blocks)


def _oracle_pending(store, terms, need):
    """``(id, question)`` of every pending queue block in ``store`` that
    matches ``terms``."""
    text = _oracle_read(os.path.join(store, "queue.md"))
    out = []
    if text is None:
        return out
    for qid, fields in sc.parse_queue_blocks(text):
        if fields.get("Answer", "").strip() != "pending":
            continue
        full = " ".join(fields.get(k, "") for k in
                        ("Question", "Options", "Recommendation"))
        if _oracle_score(full, terms)[0] >= need:
            out.append((qid, " ".join(fields.get("Question", "").split())))
    return out


def _oracle_spec_roots(root):
    """The roots whose spec surfaces are searched: the focus project's present
    repos first, then the invocation root, deduped."""
    roots = []
    try:
        data = _workspace_show_data(root)
        focus = data.get("focus")
        ws_root = data.get("registry") or data["workspace"]
        for project in data["projects"]:
            if project["slug"] != focus:
                continue
            for repo in project["repos"]:
                if repo.get("present"):
                    roots.append(sc.member_dest(ws_root, repo["path"]))
    except (StatusError, sc.ConfigError, OSError):
        roots = []
    roots.append(os.path.abspath(root))
    seen, out = set(), []
    for r in roots:
        real = os.path.realpath(r)
        if real not in seen and os.path.isdir(r):
            seen.add(real)
            out.append(r)
    return out


def _oracle_spec_matches(spec_root, terms, need):
    """Spec-surface matches of one repo root, ranked per surface kind."""
    try:
        base = sc.specs_dir(spec_root)
    except sc.ConfigError:
        return []
    verified, epics, research = [], [], []
    vdir = os.path.join(base, "verified")
    for cap in _dir_names(vdir):
        text = _oracle_read(os.path.join(vdir, cap, "spec.md"))
        if text is None:
            continue
        req_id = None
        for para in _oracle_paragraphs(text):
            for line in para:
                im = _ORACLE_ID_RE.match(line.strip())
                if im:
                    req_id = im.group(1)
                    break
            m = _oracle_match("\n".join(para), terms, need)
            if m:
                m["cite"] = ("verified/%s (%s)" % (cap, req_id) if req_id
                             else "verified/%s" % cap)
                m["advisory"] = False
                verified.append(m)
    edir = os.path.join(base, "epics")
    for slug in _dir_names(edir):
        text = _oracle_read(os.path.join(edir, slug, "epic.md"))
        if text is None:
            continue
        in_section = False
        section = []
        for line in text.splitlines():
            if line.startswith("## "):
                in_section = line[3:].strip() in ("Decisions", "Design")
            if in_section:
                section.append(line)
        for para in _oracle_paragraphs("\n".join(section)):
            m = _oracle_match("\n".join(para), terms, need)
            if m:
                m["cite"] = "epic/%s" % slug
                m["advisory"] = False
                epics.append(m)
    rdir = os.path.join(base, "research")
    for slug in _dir_names(rdir):
        text = _oracle_read(os.path.join(rdir, slug, "report.md"))
        if text is None:
            continue
        for para in _oracle_paragraphs(text):
            m = _oracle_match("\n".join(para), terms, need)
            if m:
                m["cite"] = "research/%s" % slug
                m["advisory"] = False
                research.append(m)
    return _oracle_ranked(verified + epics + research)


def cmd_oracle_lookup(root, terms):
    """Run the oracle's whole search ladder in one read-only call (spec-status
    oracle-lookup-verb): personal store, workspace chain (or fallback) stores,
    present base store, then spec surfaces; print compact cited snippets (at
    most four per rung, about 6000 characters in all), the pending queue
    blocks that match as not-evidence, and a closing ``INSUFFICIENT`` line when
    nothing matched. Always exits 0; writes nothing."""
    terms = _oracle_terms(terms)
    need = max(1, min(2, len(terms)))

    personal_store = None
    personal = []
    try:
        pstore = sc.memory_store_dir(root)
        if os.path.isdir(pstore):
            personal_store = pstore
            personal = _oracle_store_matches(pstore, " (personal)", terms, need)
    except sc.ConfigError:
        pass

    stores, workspace, pending = [], [], []
    try:
        anchor, is_fallback = _resolve_wiki_anchor(root)
    except StatusError:
        anchor, is_fallback = None, False
    base_state = "none"
    base_path = None
    base_matches = []
    if anchor is not None:
        roots = [anchor] if is_fallback else sc.workspace_chain(root)
        if anchor not in roots:
            roots.insert(0, anchor)
        for ws in roots:
            store = sc.wiki_dir(ws)
            if not os.path.isdir(store):
                continue
            stores.append(store)
            suffix = "" if ws == anchor else " (inherited %s)" % ws
            workspace.extend(_oracle_store_matches(store, suffix, terms, need))
            if ws == anchor:
                pending = _oracle_pending(store, terms, need)
        try:
            base_path = sc.wiki_base_dir(anchor)
        except sc.ConfigError:
            base_path = None
        if base_path is not None:
            if os.path.isdir(base_path):
                base_state = base_path
                base_matches = _oracle_store_matches(
                    base_path, " (base)", terms, need)
            else:
                base_state = "absent"

    spec_roots = _oracle_spec_roots(root)
    specs = []
    for spec_root in spec_roots:
        specs.extend(_oracle_spec_matches(spec_root, terms, need))

    out = ["oracle-lookup: terms=%s | personal: %s | workspace: %s | "
           "base: %s | specs: %s" % (
               ", ".join(terms),
               personal_store or "skipped",
               ", ".join(stores) if stores else "skipped",
               base_state,
               ", ".join(spec_roots) if spec_roots else "none")]
    used = len(out[0]) + 1
    printed = 0
    total = 0
    full = False
    pending_lines = ["== pending queue (duplicate check — not evidence)"]
    if pending:
        pending_lines.extend("%s — %s" % (qid, question[:160])
                             for qid, question in pending[:ORACLE_PENDING_MAX])
    else:
        pending_lines.append("(none)")
    # 80 covers the closing line.
    budget = (ORACLE_OUTPUT_MAX
              - sum(len(ln) + 1 for ln in pending_lines) - 80)
    for heading, matches in (("personal", personal), ("workspace", workspace),
                             ("base", base_matches), ("specs", specs)):
        out.append("== %s" % heading)
        used += len(out[-1]) + 1
        total += len(matches)
        shown = 0
        for m in matches[:ORACLE_RUNG_MAX]:
            tag = " [advisory]" if m["advisory"] else ""
            line = '%s%s — "%s"' % (m["cite"], tag, m["snippet"])
            if full or used + len(line) + 1 > budget:
                full = True
                break
            out.append(line)
            used += len(line) + 1
            shown += 1
        printed += shown
        if not shown:
            mark = "(omitted — output cap reached)" if matches else "(none)"
            out.append(mark)
            used += len(mark) + 1

    out.extend(pending_lines)
    if total == 0:
        out.append("no evidence found — verdict INSUFFICIENT")
    elif total > printed:
        out.append("… %d more matches omitted" % (total - printed))
    print("\n".join(out))
    return 0


# ---------------------------------------------------------------------------
# Supersession gate (spec-status check-base-verb)
# ---------------------------------------------------------------------------


def cmd_check_base(root, change):
    """Compare a planned change's delta specs against the current master
    library (spec-status check-base-verb), strictly read-only. For each delta
    spec under the change's ``specs/<capability>/`` this reuses the merge
    engine's own primitives — ``spec_merge.master_path`` for master resolution
    and ``sc.content_hash`` for the base comparison, the exact functions
    ``spec_merge._check_base`` uses, so the pre-build gate and the merge-time
    check can never disagree — and reports one finding line per mismatch:

    - ``stale-base`` — a MODIFIED/REMOVED entry whose ``base:`` hash no longer
      matches the master requirement's current content hash (the line reports
      the expected and actual hashes);
    - ``missing-master`` — a MODIFIED/REMOVED entry whose id, or whose whole
      capability master file, is absent;
    - ``id-collision`` — an ADDED entry whose id already exists in the master.

    RENAMED entries are deliberately out of scope — the three kinds above match
    the spec-status contract, and a rename racing another rename still surfaces
    at merge time via ``spec_merge``'s take-newer warnings.

    Prints ``<capability>/<id>: <kind>`` per finding (hash detail on
    ``stale-base``) then a summary line; exits 0 with a clean summary when
    nothing is found and 4 when at least one finding exists — distinct from the
    CLI's general errors (1) and guard refusals (3). No git, model, or network."""
    change = _resolve_change(root, change)
    deltas_dir = os.path.join(_change_dir(root, change), "specs")
    if not os.path.isdir(deltas_dir):
        raise StatusError(
            "change '%s' has no delta specs (%s)" % (change, deltas_dir))

    findings = check_base_findings(root, change)
    for capability, req_id, kind, detail in findings:
        line = "%s/%s: %s" % (capability, req_id, kind)
        if detail:
            line += " (%s)" % detail
        print(line)
    if findings:
        print("check-base: %d finding(s)." % len(findings))
        return 4
    print("check-base: clean (no findings).")
    return 0


def check_base_findings(root, change):
    """Return the check-base findings for the resolved ``change`` under
    ``root`` (spec-status check-base-verb) as a list of ``(capability, id,
    kind, detail-or-None)`` tuples — the computation :func:`cmd_check_base`
    prints and the drift verb (spec-status drift-verb) filters to
    ``stale-base``. A change with no ``specs/`` directory yields no findings.
    Strictly read-only."""
    deltas_dir = os.path.join(_change_dir(root, change), "specs")
    if not os.path.isdir(deltas_dir):
        return []
    findings = []  # list of (capability, id, kind, detail-or-None)
    for capability in sorted(os.listdir(deltas_dir)):
        delta_path = os.path.join(deltas_dir, capability, "spec.md")
        if not os.path.isfile(delta_path):
            continue
        with open(delta_path, encoding="utf-8") as fh:
            delta = sc.parse_delta(fh.read())
        mpath = spec_merge.master_path(root, capability)
        master_reqs = {}
        if os.path.isfile(mpath):
            with open(mpath, encoding="utf-8") as fh:
                master = sc.parse_spec(fh.read())
            master_reqs = {r.id: r for r in master.requirements if r.id}

        # MODIFIED/REMOVED: the entry must still name a live master requirement,
        # and its base: must match that requirement's current content hash.
        for entry in list(delta.modified) + list(delta.removed):
            master_req = master_reqs.get(entry.id)
            if master_req is None:
                findings.append((capability, entry.id, "missing-master", None))
                continue
            actual = sc.content_hash(master_req)
            if entry.base is not None and entry.base != actual:
                findings.append((
                    capability, entry.id, "stale-base",
                    "expected %s, actual %s" % (entry.base, actual)))

        # ADDED: the strongest supersession signal — the plan adds an id the
        # master already carries.
        for entry in delta.added:
            if entry.id in master_reqs:
                findings.append((capability, entry.id, "id-collision", None))
    return findings


def cmd_base_hash(root, capability, requirement_id):
    """Print a master requirement's content hash (spec-status base-hash-verb),
    strictly read-only. Resolves the capability's master through
    ``spec_merge.master_path`` and hashes the requirement through
    ``sc.content_hash`` — the exact two primitives ``cmd_check_base`` uses —
    so a hash this prints can never disagree with what the merge later
    compares a delta's ``base:`` line against.

    Reports a missing master file or a requirement id absent from it as a
    single ``StatusError`` (rendered ``Error: <reason>`` on stderr, exit 1)."""
    mpath = spec_merge.master_path(root, capability)
    if not os.path.isfile(mpath):
        raise StatusError(
            "capability '%s' has no master spec (%s)" % (capability, mpath))
    with open(mpath, encoding="utf-8") as fh:
        master = sc.parse_spec(fh.read())
    for req in master.requirements:
        if req.id == requirement_id:
            print(sc.content_hash(req))
            return 0
    raise StatusError(
        "requirement '%s' not found in capability '%s' (%s)"
        % (requirement_id, capability, mpath))


# ---------------------------------------------------------------------------
# Drift (spec-status drift-verb)
# ---------------------------------------------------------------------------


class _DriftUnmeasurable(StatusError):
    """A plan drift cannot measure (spec-status drift-verb): no ``Planned-at``
    stamp and no commit touching ``plan.md`` (``no-stamp``), or a stamp sha
    absent from the repository (``unknown-stamp``). The single-change form
    reports it as an ordinary error (exit 1); the ``--epic`` form lists the
    member as skipped with :attr:`reason` (spec-status drift-epic-mode)."""

    def __init__(self, reason, message):
        super().__init__(message)
        self.reason = reason


_STALE_DETAIL_RE = re.compile(r"^expected (\S+), actual (\S+)$")


def _git_run(root, *args):
    """Run a local ``git`` command under ``root`` and return ``(returncode,
    stdout)`` without raising on a non-zero exit — for the probes whose
    failure exit is an answer (``rev-parse --verify --quiet``, ``grep``).
    A missing git is a :class:`StatusError`. Local git only."""
    try:
        result = subprocess.run(
            ["git", "-C", root, *args], capture_output=True, text=True)
    except OSError as exc:
        raise StatusError("git is not available (%s)" % exc)
    return result.returncode, result.stdout


def _drift_resolve_commit(root, ref):
    """Return the full commit sha ``ref`` resolves to under ``root``, or
    ``None`` when it does not resolve to a commit."""
    rc, out = _git_run(root, "rev-parse", "--verify", "--quiet",
                       "%s^{commit}" % ref)
    sha = out.strip()
    return sha if rc == 0 and sha else None


def _drift_stamp(hosting_root, change):
    """Return ``(sha, source)`` — the commit drift measures ``change`` from
    (spec-status drift-verb): the plan's ``Planned-at`` stamp (``stamp``),
    else the last commit touching its ``plan.md`` (``plan-commit``). Raises
    :class:`_DriftUnmeasurable` when neither exists (``no-stamp``) or the
    stamp is not a commit of the hosting repository (``unknown-stamp``)."""
    plan_path = _plan_path(hosting_root, change)
    with open(plan_path, encoding="utf-8") as fh:
        planned_at, _gated = sc.read_plan_stamp(fh.read())
    if planned_at:
        sha = _drift_resolve_commit(hosting_root, planned_at)
        if sha is None:
            raise _DriftUnmeasurable(
                "unknown-stamp",
                "change '%s' has a Planned-at stamp '%s' that is not a commit "
                "in %s; re-gate it with spec_gate.py %s"
                % (change, planned_at, hosting_root, change))
        return sha, "stamp"
    relpath = os.path.relpath(plan_path, hosting_root)
    if relpath == os.pardir or relpath.startswith(os.pardir + os.sep):
        # An external store_root keeps the plan outside the repo, so the
        # repo's history holds no commit for it: only a stamp can measure it.
        raise _DriftUnmeasurable(
            "no-stamp",
            "change '%s' has no Planned-at stamp and its plan.md is in an "
            "external store outside %s; gate it with spec_gate.py %s"
            % (change, hosting_root, change))
    rc, out = _git_run(hosting_root, "log", "-1", "--format=%H", "--", relpath)
    sha = out.strip() if rc == 0 else ""
    if not sha:
        raise _DriftUnmeasurable(
            "no-stamp",
            "change '%s' has no Planned-at stamp and its plan.md has no "
            "commit; gate it with spec_gate.py %s" % (change, change))
    return sha, "plan-commit"


def _drift_cited(change_dir):
    """Return ``(paths, symbols)`` cited by a change (spec-status drift-verb):
    the backticked tokens of its ``plan.md``, ``tasks.md``, and every
    ``specs/*/spec.md``, through ``sc.cited_paths`` (line suffixes stripped)
    and ``sc.cited_symbols``. A leading ``./`` is stripped from each path
    before ``artefacts/`` references and ``sc.VERSION_BUMP_EXEMPT_PATHS`` are
    dropped, so the exemption holds however the path is spelled. A path that
    is absolute, or whose normalized form is ``..`` or starts with ``../``,
    lies outside the hosting root and is dropped silently: ``git log`` would
    exit fatally on it."""
    sources = [os.path.join(change_dir, "plan.md"),
               os.path.join(change_dir, "tasks.md")]
    sources += sorted(glob.glob(os.path.join(change_dir, "specs", "*",
                                             "spec.md")))
    texts = []
    for path in sources:
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                texts.append(fh.read())
    text = "\n".join(texts)
    paths = []
    for p in sc.cited_paths(text, True):
        p = p[2:] if p.startswith("./") else p  # `./x/y` and `x/y` are one path
        if (p in paths or p.startswith("artefacts/")
                or p in sc.VERSION_BUMP_EXEMPT_PATHS):
            continue
        norm = posixpath.normpath(p)
        if os.path.isabs(p) or norm == ".." or norm.startswith("../"):
            continue
        paths.append(p)
    return paths, sc.cited_symbols(text)


def _drift_file_findings(hosting_root, stamp, base_sha, paths):
    """One ``file-drift`` finding per cited path with at least one commit in
    ``<stamp>..<base>`` (spec-status drift-verb). A path that never existed
    has no commits, so it needs no existence check."""
    findings = []
    for path in paths:
        out = _git_capture(hosting_root, "log", "--format=%h",
                           "%s..%s" % (stamp, base_sha), "--", path)
        commits = [line.strip() for line in out.splitlines() if line.strip()]
        if commits:
            findings.append(
                {"kind": "file-drift", "path": path, "commits": commits})
    return findings


def _drift_present(hosting_root, ref, symbols, exclude):
    """The subset of ``symbols`` ``git grep`` finds as whole words in the tree
    at ``ref`` — one call, matched literals read in-process. ``exclude`` (a
    path relative to ``hosting_root``) is left out of the search: the change's
    own directory, whose plan text names every symbol it cites and would
    otherwise make a symbol the plan introduces read as present at a stamp
    that contains the plan. ``exclude`` is ``None`` when the change lives in
    an external store outside the repo: git rejects an out-of-repo pathspec,
    and the store's files are never in the searched tree anyway."""
    if not symbols:
        return set()
    args = ["grep", "-o", "-h", "-w", "-F"]
    for symbol in symbols:
        args += ["-e", symbol]
    args += [ref, "--", "."]
    if exclude is not None:
        args.append(":(exclude)%s" % exclude)
    rc, out = _git_run(hosting_root, *args)
    if rc == 1:
        return set()
    if rc != 0:
        raise StatusError("git grep failed at %s in %s" % (ref, hosting_root))
    return {line.strip() for line in out.splitlines() if line.strip()}


def _drift_symbol_findings(hosting_root, stamp, base_sha, symbols, exclude):
    """One ``symbol-gone`` finding per cited symbol present at the stamp and
    absent at the base (spec-status drift-verb): the base is grepped for every
    symbol first, then the stamp for the missing ones only — two calls. A
    symbol the plan introduces is absent at both refs, so it is never gone;
    the change's own directory (``exclude``) is never searched."""
    at_base = _drift_present(hosting_root, base_sha, symbols, exclude)
    missing = [s for s in symbols if s not in at_base]
    at_stamp = _drift_present(hosting_root, stamp, missing, exclude)
    return [{"kind": "symbol-gone", "symbol": s}
            for s in missing if s in at_stamp]


def _drift_stale_findings(hosting_root, change):
    """The ``stale-base`` findings of :func:`check_base_findings`, in the
    drift report's shape (spec-status drift-verb)."""
    findings = []
    for capability, req_id, kind, detail in check_base_findings(
            hosting_root, change):
        if kind != "stale-base":
            continue
        m = _STALE_DETAIL_RE.match(detail or "")
        expected, actual = (m.group(1), m.group(2)) if m else (None, None)
        findings.append({"kind": "stale-base", "capability": capability,
                         "id": req_id, "expected": expected,
                         "actual": actual})
    return findings


def _drift_measure(hosting_root, change, base_ref, base_sha):
    """Measure one planned change hosted under ``hosting_root`` against the
    resolved base (spec-status drift-verb) and return the single-change
    result dict — ``change``, ``root``, ``planned_at``, ``stamp_source``,
    ``base`` (``ref``, ``sha``), ``findings``. Raises
    :class:`_DriftUnmeasurable` for a plan with no measuring point."""
    stamp, source = _drift_stamp(hosting_root, change)
    change_dir = _change_dir(hosting_root, change)
    paths, symbols = _drift_cited(change_dir)
    own_dir = os.path.relpath(change_dir, hosting_root)
    if own_dir == os.pardir or own_dir.startswith(os.pardir + os.sep):
        # An external store_root keeps the change outside the repo; there is
        # nothing in the repo tree to exclude.
        own_dir = None
    findings = (_drift_file_findings(hosting_root, stamp, base_sha, paths)
                + _drift_symbol_findings(hosting_root, stamp, base_sha,
                                         symbols, own_dir)
                + _drift_stale_findings(hosting_root, change))
    return {"change": change, "root": hosting_root, "planned_at": stamp,
            "stamp_source": source,
            "base": {"ref": base_ref, "sha": base_sha},
            "findings": findings}


def _drift_render(result):
    """Return the text lines of one single-change drift block: the keyed
    header, then one line per finding (spec-status drift-verb)."""
    lines = [
        "change: %s" % result["change"],
        "root: %s" % result["root"],
        "planned-at: %s (%s)" % (result["planned_at"], result["stamp_source"]),
        "base: %s %s" % (result["base"]["ref"], result["base"]["sha"]),
    ]
    for f in result["findings"]:
        if f["kind"] == "file-drift":
            lines.append("file-drift %s %d (%s)"
                         % (f["path"], len(f["commits"]),
                            ", ".join(f["commits"])))
        elif f["kind"] == "symbol-gone":
            lines.append("symbol-gone %s" % f["symbol"])
        else:
            lines.append("stale-base %s/%s (expected %s, actual %s)"
                         % (f["capability"], f["id"], f["expected"],
                            f["actual"]))
    return lines


def _drift_summary(count):
    if count:
        return "drift: %d finding(s)." % count
    return "drift: clean (no findings)."


def _drift_hosting_root(root, change):
    """The first candidate root (:func:`candidate_roots`) holding
    ``planned/<change>/plan.md``, or ``None``."""
    for candidate in candidate_roots(root):
        try:
            if os.path.isfile(_plan_path(candidate, change)):
                return candidate
        except sc.ConfigError:
            continue
    return None


def cmd_drift(root, change, epic, base, as_json=False):
    """Report whether a gated plan still matches the code it was gated
    against (spec-status drift-verb), from local git alone and strictly
    read-only. The plan's ``Planned-at`` stamp — else its ``plan.md``'s last
    commit — is measured against ``base`` (resolved once): ``file-drift``
    for each cited path with commits in ``<stamp>..<base>``, ``symbol-gone``
    for each cited symbol present at the stamp and absent at the base, and
    ``stale-base`` from :func:`check_base_findings`. With ``epic``, every stub
    member with a plan is measured from its hosting root (spec-status
    drift-epic-mode). Exit 0 clean, 4 on findings; an unresolvable base, a
    missing plan, or an unmeasurable plan is a :class:`StatusError` (exit 1).
    No ``Gated-hash`` comparison, no file timestamps, no model or network."""
    base_sha = _drift_resolve_commit(root, base)
    if base_sha is None:
        raise StatusError(
            "base ref '%s' does not resolve to a commit in %s; pass an "
            "existing ref with --base" % (base, root))
    if epic:
        return _cmd_drift_epic(root, epic, base, base_sha, as_json)

    change = _resolve_change(root, change)
    hosting_root = _drift_hosting_root(root, change)
    if hosting_root is None:
        raise StatusError(
            "change '%s' has no plan (no planned/%s/plan.md under %s or its "
            "worktrees)" % (change, change, root))
    result = _drift_measure(hosting_root, change, base, base_sha)
    if as_json:
        print(json.dumps(result))
    else:
        for line in _drift_render(result):
            print(line)
        print(_drift_summary(len(result["findings"])))
    return 4 if result["findings"] else 0


def _cmd_drift_epic(root, slug, base, base_sha, as_json):
    """The ``drift --epic <slug>`` form (spec-status drift-epic-mode): resolve
    the epic through :func:`_epic_hosting_root`, walk its ``## Changes`` stub
    members in table order, and measure each member with a plan from the root
    :func:`_member_state_with_root` finds hosting it. An ``unplanned`` or
    ``archived`` member, or one whose plan cannot be measured (``no-stamp``,
    ``unknown-stamp``), is listed as skipped and counts as no finding."""
    epic_root = _epic_hosting_root(root, slug)
    if epic_root is None:
        raise StatusError(
            "epic '%s' not found under %s or its worktrees" % (slug, root))
    members, skipped = [], []
    for mslug, _desc, _ratings in _epic_rows(epic_root, slug):
        state, hosting_root = _member_state_with_root(root, mslug)
        if state in ("unplanned", "archived"):
            skipped.append({"member": mslug, "reason": state})
            continue
        if not os.path.isfile(_plan_path(hosting_root, mslug)):
            skipped.append({"member": mslug, "reason": "unplanned"})
            continue
        try:
            members.append(_drift_measure(hosting_root, mslug, base, base_sha))
        except _DriftUnmeasurable as exc:
            skipped.append({"member": mslug, "reason": exc.reason})
    total = sum(len(m["findings"]) for m in members)
    if as_json:
        print(json.dumps({"epic": slug, "base": {"ref": base, "sha": base_sha},
                          "members": members, "skipped": skipped}))
    else:
        for i, result in enumerate(members):
            if i:
                print()
            for line in _drift_render(result):
                print(line)
        for entry in skipped:
            print("skipped: %s (%s)" % (entry["member"], entry["reason"]))
        print(_drift_summary(total))
    return 4 if total else 0


# ---------------------------------------------------------------------------
# Epic status verbs (spec-status epic-status-verbs)
# ---------------------------------------------------------------------------


def read_epic_status(root, slug):
    """Return the epic's status value, or None when the epic is missing or
    carries no valid ``Status:`` line. A value outside the four epic statuses
    is treated as invalid (None)."""
    try:
        with open(_epic_path(root, slug), encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return None
    for line in text.splitlines():
        m = STATUS_LINE_RE.match(line)
        if m:
            val = m.group(1)
            return val if val in sc.EPIC_STATUSES else None
    return None


def write_epic_status(root, slug, status):
    """Rewrite the epic's ``Status:`` line in place. The epic must exist and
    already carry a ``Status:`` line (the linter guarantees one)."""
    path = _epic_path(root, slug)
    if not os.path.isfile(path):
        raise StatusError("epic '%s' not found (%s)" % (slug, path))
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if STATUS_LINE_RE.match(line):
            lines[i] = "Status: %s" % status
            _write_lines(path, lines, text)
            _warn_main_checkout_write(root, path)
            return
    raise StatusError("epic '%s' has no `Status:` line to rewrite" % slug)


def _warn_main_checkout_write(root, path):
    """Warn (one line, stderr) when an epic file was just rewritten in a main
    checkout, where a protected-main workflow cannot ship the uncommitted
    change without a worktree PR. Silent in a linked worktree or outside a
    checkout; never changes the exit code (spec-status
    main-checkout-epic-write-warning)."""
    if _is_main_checkout(root):
        rel = os.path.relpath(path, root)
        print("Warning: wrote %s in the main checkout; a protected-main "
              "workflow must ship this via a worktree PR." % rel,
              file=sys.stderr)


def _epic_metadata(text):
    """Return the epic header's recognized metadata as ordered ``(key, value)``
    pairs (unrecognized keys filtered out)."""
    return [(k, v) for k, v in sc.parse_plan_metadata(text)
            if k in sc.EPIC_METADATA_KEYS]


def board_lane(state):
    """Map a lifecycle ``state`` onto its board lane (spec-status
    epic-status-verbs): ``archived``→``shipped``, ``ready``→``ready``,
    ``unplanned``→``unplanned``, every other state (``draft``/``active``/
    ``complete``/``verified``/``rejected``/``?``)→``building``.

    The single shared projection: the epic report groups its members with it
    and ``dashboard.flow_lane`` delegates to it, so the board and the report
    cannot drift. Pure — no I/O."""
    if state == "archived":
        return "shipped"
    if state == "ready":
        return "ready"
    if state == "unplanned":
        return "unplanned"
    return "building"


def _member_state_with_root(root, slug):
    """Derive one stub member's state, and the candidate root that produced it
    (spec-status epic-status-verbs; design: epic status derivation).

    Probes candidate roots in order — ``root`` first, then each
    ``.worktrees/<name>`` directory under it in sorted name order, mirroring
    ``cmd_locate`` at the same file — resolving each candidate's content
    directory independently (``sc.specs_dir(candidate)``) and skipping any
    candidate whose configuration is unreadable (``sc.ConfigError``). Each
    candidate is evaluated whole and in order: ``archived`` when that
    candidate has a matching ``completed/*-<slug>/`` directory; else that
    candidate's plan status when it has ``planned/<slug>/``; else move on to
    the next candidate. The first candidate to yield a state wins, and
    ``hosting_root`` is that candidate. Only when every candidate misses does
    the result stay ``("unplanned", root)`` — ``root`` itself, since nothing
    hosts the member."""
    candidates = [root]
    worktrees_dir = os.path.join(root, ".worktrees")
    if os.path.isdir(worktrees_dir):
        for name in sorted(os.listdir(worktrees_dir)):
            wt = os.path.join(worktrees_dir, name)
            if os.path.isdir(wt):
                candidates.append(wt)

    for candidate in candidates:
        try:
            specs_dir = sc.specs_dir(candidate)
        except sc.ConfigError:
            continue
        for path in glob.glob(os.path.join(specs_dir, "completed", "*-" + slug)):
            if os.path.isdir(path):
                return "archived", candidate
        if os.path.isdir(os.path.join(specs_dir, "planned", slug)):
            return read_status(candidate, slug) or "?", candidate
    return "unplanned", root


def _member_state(root, slug):
    """Return just the state from :func:`_member_state_with_root` — the
    original ``_member_state`` contract, unchanged for every existing caller."""
    state, _hosting_root = _member_state_with_root(root, slug)
    return state


def candidate_roots(root):
    """The candidate roots a read-side probe walks within one universe, in
    order: ``root`` itself, then each ``.worktrees/<name>`` directory under it
    in sorted name order — the same single-level walk
    :func:`_member_state_with_root`, :func:`cmd_locate`, :func:`cmd_cat` and
    :func:`_related_corpus` use, so every probe in this file agrees on where a
    change, an epic, or any other spec artifact may live."""
    candidates = [root]
    worktrees_dir = os.path.join(root, ".worktrees")
    if os.path.isdir(worktrees_dir):
        for name in sorted(os.listdir(worktrees_dir)):
            wt = os.path.join(worktrees_dir, name)
            if os.path.isdir(wt):
                candidates.append(wt)
    return candidates


def _probe_universes(root, probe):
    """Walk every candidate root a read verb may resolve an artifact from and
    return ``(hit, probed)`` (spec-io mediated-read-verb).

    The walk is the engine's shared universe-discovery seam
    (``sc.aggregation_universes``, shipd-workspace
    workspace-universe-discovery) crossed with :func:`candidate_roots`: the
    invocation root's own universe first, then each declared project universe
    in slug order, and within each universe its root first, then that root's
    worktrees in sorted name order. ``probe`` is called with one candidate root
    and returns the artifact's path there, or ``None``. A candidate whose
    configuration is unreadable (``sc.ConfigError``) is skipped rather than
    raised, so a foreign directory under ``.worktrees/`` never fails a read.

    ``hit`` is the first ``(candidate_root, path)`` a probe returned — the
    invocation root therefore always shadows a worktree's copy of the same slug
    — or ``None`` when no candidate held the artifact. ``probed`` is every
    candidate root visited, in order, so a caller's not-found error can name
    them the way :func:`cmd_locate` does."""
    probed = []
    for _project, universe_root in sc.aggregation_universes(root):
        for candidate in candidate_roots(universe_root):
            probed.append(candidate)
            try:
                path = probe(candidate)
            except sc.ConfigError:
                continue
            if path is not None:
                return (candidate, path), probed
    return None, probed


def _epic_hosting_root(root, slug):
    """The first candidate root whose content directory holds
    ``epics/<slug>/epic.md``, or ``None`` when no candidate does (spec-status
    epic-status-verbs; delivery-dashboard board-aggregation).

    Probes :func:`candidate_roots` in order — the invocation root first,
    then each worktree in sorted name order — resolving each candidate's
    content directory independently (``sc.specs_dir(candidate)``) and skipping
    any candidate whose configuration is unreadable (``sc.ConfigError``). The
    invocation root therefore always shadows a worktree's copy of the same
    slug, mirroring ``_member_state_with_root``'s root-first precedence.

    The shared read-side seam: the status CLI's epic surfaces and the
    dashboard's board aggregation both resolve epics through it, so the two
    can never disagree about where an epic lives."""
    for candidate in candidate_roots(root):
        try:
            specs_dir = sc.specs_dir(candidate)
        except sc.ConfigError:
            continue
        if os.path.isfile(os.path.join(specs_dir, "epics", slug, "epic.md")):
            return candidate
    return None


def _epic_hosting_universe(root, slug):
    """The universe hosting the epic ``slug``, as
    ``(project, universe_root, hosting_root)``, or ``None`` when no universe
    hosts it (spec-status epic-status-verbs; shipd-workspace
    workspace-universe-discovery).

    Probes the universes the engine's shared universe-discovery seam
    (``sc.aggregation_universes``) yields, in seam order — the invocation
    root's own universe first, then each declared project repo in slug order —
    resolving each with the existing :func:`_epic_hosting_root`, so every
    universe keeps its own root-then-worktrees precedence and the invocation
    root's universe wins a slug hosted in more than one. ``project`` is the
    owning declared project's slug (``None`` for the invocation root's own
    universe), ``universe_root`` the repo the report derives against, and
    ``hosting_root`` the candidate whose content directory holds the epic file.

    Read-only resolution: the mutating epic verbs (``epic-sync``,
    ``epic-set-status``) deliberately keep resolving the invocation root alone,
    so no verb ever writes into another project's repo."""
    for project, universe_root in sc.aggregation_universes(root):
        hosting_root = _epic_hosting_root(universe_root, slug)
        if hosting_root is not None:
            return project, universe_root, hosting_root
    return None


def all_epic_slugs_with_roots(root):
    """Every discoverable epic as ``(slug, hosting_root)`` pairs (spec-status
    epic-status-verbs; delivery-dashboard board-aggregation).

    The invocation root's own epics come first in slug order, then the epics
    hosted only under a worktree in slug order, each paired with the first
    worktree hosting it in sorted name order. A slug hosted in more than one
    candidate appears exactly once, the invocation root winning. Candidates
    whose configuration is unreadable are skipped, never raised."""
    def _slugs(candidate):
        try:
            pattern = os.path.join(
                sc.specs_dir(candidate), "epics", "*", "epic.md")
        except sc.ConfigError:
            return []
        return sorted(os.path.basename(os.path.dirname(path))
                      for path in glob.glob(pattern))

    candidates = candidate_roots(root)
    pairs = [(slug, root) for slug in _slugs(root)]
    seen = {slug for slug, _r in pairs}
    worktree_pairs = {}
    for candidate in candidates[1:]:
        for slug in _slugs(candidate):
            if slug not in seen and slug not in worktree_pairs:
                worktree_pairs[slug] = candidate
    pairs.extend((slug, worktree_pairs[slug]) for slug in sorted(worktree_pairs))
    return pairs


# ---------------------------------------------------------------------------
# Spec-library listing seam (shipd-cli cli-list)
# ---------------------------------------------------------------------------

# The kinds ``shipd list`` enumerates, ``changes`` first: it is the verb's
# default and the only kind carrying lifecycle status and archives.
LIST_KINDS = ("changes", "epics", "verified", "research", "video", "docs")

# The content-directory subdirectory each status-less kind lists slug
# directories from.
_LIST_KIND_DIRS = {
    "verified": "verified",
    "research": "research",
    "video": "video",
    "docs": "docs",
}


def _list_location(universe_root, candidate):
    """A row's location label: ``root`` for the universe's own root,
    ``worktree:<name>`` for one of its ``.worktrees/<name>`` candidates."""
    if os.path.abspath(candidate) == os.path.abspath(universe_root):
        return "root"
    return "worktree:" + os.path.basename(os.path.abspath(candidate))


def _list_change_rows(universe_root, project, include_archived):
    """One universe's ``changes`` rows: every candidate root's planned changes
    deduped by change name with the worktree occurrence winning, in name order,
    followed — only under ``include_archived`` — by that universe's archived
    changes whose name is not still in flight."""
    def _names(candidate, subdir):
        """``subdir``'s slug directories under ``candidate``'s content
        directory; a candidate whose configuration is unreadable — a foreign
        directory under ``.worktrees/`` — contributes none rather than
        failing the listing."""
        try:
            specs = sc.specs_dir(candidate)
        except sc.ConfigError:
            return []
        return _dir_names(os.path.join(specs, subdir))

    in_flight = {}
    for candidate in candidate_roots(universe_root):
        location = _list_location(universe_root, candidate)
        for name in _names(candidate, "planned"):
            # Root-first probe order with later occurrences overwriting, so a
            # worktree's copy of a contested change name wins — for an
            # in-flight change the worktree copy is the live one.
            in_flight[name] = {
                "name": name, "location": location, "project": project,
                "status": read_status(candidate, name) or "?"}
    rows = [in_flight[name] for name in sorted(in_flight)]
    if not include_archived:
        return rows

    archived = {}
    for candidate in candidate_roots(universe_root):
        location = _list_location(universe_root, candidate)
        for dirname in _names(candidate, "completed"):
            match = ARCHIVE_DIR_RE.match(dirname)
            name = match.group(1) if match else dirname
            archived[name] = {
                "name": name, "location": location, "project": project,
                "status": "archived"}
    rows.extend(archived[name] for name in sorted(archived)
                if name not in in_flight)
    return rows


def _list_epic_rows(universe_root, project):
    """One universe's ``epics`` rows, in :func:`all_epic_slugs_with_roots`
    order — the universe root's own epics in slug order, then the epics only a
    worktree hosts — each status read from its hosting root."""
    return [{"name": slug,
             "location": _list_location(universe_root, hosting_root),
             "project": project,
             "status": read_epic_status(hosting_root, slug)}
            for slug, hosting_root in all_epic_slugs_with_roots(universe_root)]


def _list_directory_rows(universe_root, project, subdir):
    """One universe's rows for a status-less directory kind: every candidate
    root's slug directories under ``subdir``, root-first, a slug hosted by more
    than one candidate appearing once with the earlier candidate winning."""
    rows = []
    seen = set()
    for candidate in candidate_roots(universe_root):
        try:
            specs = sc.specs_dir(candidate)
        except sc.ConfigError:
            continue
        location = _list_location(universe_root, candidate)
        for slug in _dir_names(os.path.join(specs, subdir)):
            if slug in seen:
                continue
            seen.add(slug)
            rows.append({"name": slug, "location": location,
                         "project": project, "status": None})
    return rows


def list_rows(root, kind, span_workspace, include_archived=False):
    """Every row ``shipd list [kind]`` renders, as ordered
    ``{name, location, project, status}`` dicts (shipd-cli cli-list).

    The engine's shared discovery seam for the listing surface: the binary
    renders these rows rather than re-walking the tree privately, so ``list``
    can never disagree with ``cat``, ``locate``, or the board about which
    artifacts exist.

    ``kind`` is one of :data:`LIST_KINDS`. ``changes`` reproduces the
    planned-directory walk with worktree-wins dedup, and appends the archived
    changes — status ``archived`` — only under ``include_archived`` and only
    for a name not still in flight. ``epics`` walks
    :func:`all_epic_slugs_with_roots`, reading each status with
    :func:`read_epic_status` on the hosting root (``None`` when the epic
    carries no valid ``Status:`` line). ``verified``, ``research``, ``video``
    and ``docs`` list slug directories per candidate root, root-first, with no
    status value.

    With ``span_workspace``, the listing spans every universe
    ``sc.aggregation_universes`` yields — the invocation root's own first, then
    each declared project in slug order — a foreign universe's rows carrying
    that project's slug as ``project`` (``None`` for the own universe). Rows
    are never deduplicated *across* universes: separate repos are separate spec
    universes, told apart by their ``project``, exactly as the workspace board
    aggregates them. Without it, only ``root``'s own universe is listed, which
    is also what spanning collapses to inside a member repo — so the historical
    single-universe output is unchanged either way.

    Read-only: no git, model, or network calls."""
    if kind not in LIST_KINDS:
        raise StatusError("unknown list kind '%s' (expected: %s)"
                          % (kind, ", ".join(LIST_KINDS)))
    universes = (sc.aggregation_universes(root) if span_workspace
                 else [(None, root)])
    rows = []
    for project, universe_root in universes:
        if kind == "changes":
            rows.extend(_list_change_rows(
                universe_root, project, include_archived))
        elif kind == "epics":
            rows.extend(_list_epic_rows(universe_root, project))
        else:
            rows.extend(_list_directory_rows(
                universe_root, project, _LIST_KIND_DIRS[kind]))
    return rows


def _standalone_plan_path(content_dir, slug):
    """The plan.md for ``slug`` under ``content_dir`` — the in-flight
    ``planned/<slug>/plan.md``, else the newest ``completed/<date>-<slug>/
    plan.md`` archive, else ``None``. Mirrors ``dashboard.change_artifacts``'
    planned-then-completed resolution."""
    planned = os.path.join(content_dir, "planned", slug, "plan.md")
    if os.path.isfile(planned):
        return planned
    archives = sorted(
        glob.glob(os.path.join(content_dir, "completed", "*-" + slug)))
    if archives:
        candidate = os.path.join(archives[-1], "plan.md")
        if os.path.isfile(candidate):
            return candidate
    return None


def standalone_changes(root, epic_member_slugs):
    """Discover **standalone changes** — those planned outside any epic — for
    the board (delivery-dashboard board-standalone-changes spec) and for the
    status CLI's workspace report (spec-status workspace-board-report).

    Scans every change directory under ``root``'s content ``planned/`` and the
    change named by each ``<root>/.worktrees/<name>/`` dir; a change qualifies
    when its plan carries no ``Epic:`` header line and its slug is in neither
    ``epic_member_slugs`` nor an already-collected entry. Returns member-shaped
    dicts ``{"slug", "description": "", "risk": None, "state", "location"}`` in
    root-then-worktree, slug-sorted order — ``state`` from the hosting root via
    :func:`_member_state` (a completed archive reads ``archived``),
    ``location`` the hosting directory's absolute path. Root entries win a slug
    contested with a worktree, mirroring ``dashboard.member_board_state``'s
    root-first precedence. Unreadable or malformed directories are skipped,
    never raised, so a torn plan mid-worktree-creation cannot fail the board.

    The single implementation both consumers share: ``dashboard`` delegates to
    it (:func:`dashboard.standalone_changes`), so the board's standalone group
    and the workspace report cannot drift."""
    excluded = set(epic_member_slugs or ())
    results = []
    seen = set()

    def _consider(hosting_root, slug):
        if not slug or slug in excluded or slug in seen:
            return
        try:
            content_dir = sc.specs_dir(hosting_root)
            plan_path = _standalone_plan_path(content_dir, slug)
            if plan_path is None:
                return
            with open(plan_path, encoding="utf-8") as fh:
                text = fh.read()
            if any(key == "Epic" for key, _ in sc.parse_plan_metadata(text)):
                return
            state = _member_state(hosting_root, slug)
        except (OSError, ValueError, sc.ConfigError):
            return
        if state == "unplanned":
            return
        seen.add(slug)
        results.append({
            "slug": slug,
            "description": "",
            "risk": None,
            "state": state,
            "location": os.path.abspath(hosting_root),
        })

    # The root's own planned/ changes.
    try:
        planned_dir = os.path.join(sc.specs_dir(root), "planned")
        root_slugs = sorted(os.listdir(planned_dir))
    except (OSError, sc.ConfigError):
        planned_dir, root_slugs = None, []
    for slug in root_slugs:
        if os.path.isdir(os.path.join(planned_dir, slug)):
            _consider(root, slug)

    # Each worktree hosts the change named by its directory.
    worktrees_dir = os.path.join(root, ".worktrees")
    try:
        wt_names = sorted(os.listdir(worktrees_dir))
    except OSError:
        wt_names = []
    for name in wt_names:
        wt = os.path.join(worktrees_dir, name)
        if os.path.isdir(wt):
            _consider(wt, name)

    return results


def _derive_epic_status(states):
    """Derive an epic's status from its members' states: all archived →
    ``complete``; any member archived or with plan status ``active``,
    ``complete``, or ``verified`` → ``active``; otherwise ``ready``."""
    if states and all(s == "archived" for s in states):
        return "complete"
    started = ("archived", "active", "complete", "verified")
    if any(s in started for s in states):
        return "active"
    return "ready"


def _epic_rows(root, slug):
    with open(_epic_path(root, slug), encoding="utf-8") as fh:
        _header, rows = sc.parse_epic_changes(fh.read())
    return rows


# The board lanes in board order — the order the delivery board's columns
# read left to right, and the order the epic report prints them in.
_BOARD_LANES = ("unplanned", "ready", "building", "shipped")


def _epic_report_data(root, slug, project=None):
    """The board-shaped epic report as a JSON-ready dict (spec-status
    epic-status-verbs, json-output) — the single computation ``epic-show`` and
    ``show``'s epic fallback both consume, in text and in JSON, so no two of
    those outputs can drift.

    Carries the epic's ``name``, the ``epic`` kind discriminator, its
    ``status`` and header ``metadata``, the hosting ``worktree`` name (``None``
    when ``root`` itself hosts it), the owning declared ``project``'s slug
    (``None`` for the invocation root's own universe), ``shipped`` counts over
    every stub member, and the four board ``lanes``, each a list of
    ``{"slug", "state", "risk", "worktree"}`` members in stub-table order. A
    member's lane comes from :func:`board_lane` — the projection the dashboard
    shares — its risk from the last rating cell of its stub-table row (``?``
    when the row carries none), and its ``worktree`` flag is set when its state
    was derived from a worktree rather than ``root``.

    ``root`` is the **owning universe's** root, which the read verbs resolve
    through :func:`_epic_hosting_universe`: the invocation root's own for a
    root-hosted epic, a declared project repo's for a project-hosted one. The
    epic's file and status are read from the root :func:`_epic_hosting_root`
    resolves within that universe — a worktree's when the epic was authored
    there and has not merged yet — while member states derive from the
    universe root itself, whose own worktree probe reaches every checkout, so
    a worktree-hosted epic reports the same board the merged one will."""
    epic_root = _epic_hosting_root(root, slug) or root
    path = _epic_path(epic_root, slug)
    with open(path, encoding="utf-8") as fh:
        text = fh.read()

    _header, rows = sc.parse_epic_changes(text)
    lanes = {lane: [] for lane in _BOARD_LANES}
    total = 0
    for mslug, _desc, ratings in rows:
        state, member_root = _member_state_with_root(root, mslug)
        lanes[board_lane(state)].append({
            "slug": mslug,
            "state": state,
            "risk": (ratings[-1].strip()
                     if ratings and ratings[-1].strip() else "?"),
            "worktree": member_root != root,
        })
        total += 1
    return {
        "name": slug,
        "kind": "epic",
        "status": read_epic_status(epic_root, slug) or "?",
        # Ordered pairs for the same reason as the change path — the epic header
        # reuses the plan header grammar, so no key here may be collapsed.
        "metadata": _epic_metadata(text),
        "worktree": (os.path.basename(epic_root)
                     if epic_root != root else None),
        "project": project,
        "shipped": {"done": len(lanes["shipped"]), "total": total},
        "lanes": lanes,
    }


def _epic_report_lines(data):
    """The board-shaped epic report as a list of lines, rendered from
    :func:`_epic_report_data` (spec-status epic-status-verbs).

    In order: the ``<slug>: <status>`` line and the epic's header metadata
    lines (unchanged from before this report existed — the autopilot skill
    reads that status line); a ``worktree: <name>`` line when the epic resolved
    from a worktree of its owning universe; a ``project: <slug>`` line — after
    any ``worktree:`` line — when the epic resolved from a declared project
    universe; a ``shipped <n>/<m>`` line counting the members whose
    derived state is ``archived`` against every stub member; a blank line; then
    the four board lanes in board order, each as a ``<LANE> (<count>)`` header
    even when empty, followed by one indented row per member in it, carrying a
    ``[worktree]`` marker when its state came from a worktree."""
    lines = ["%s: %s" % (data["name"], data["status"])]
    for key, value in data["metadata"]:
        lines.append("%s: %s" % (key, value))
    if data["worktree"] is not None:
        lines.append("worktree: %s" % data["worktree"])
    if data.get("project") is not None:
        lines.append("project: %s" % data["project"])
    lines.append("shipped %d/%d"
                 % (data["shipped"]["done"], data["shipped"]["total"]))
    lines.append("")
    for lane in _BOARD_LANES:
        in_lane = data["lanes"][lane]
        lines.append("%s (%d)" % (lane.upper(), len(in_lane)))
        for member in in_lane:
            lines.append(
                "  %-22s %-12s risk %s%s"
                % (member["slug"], member["state"], member["risk"],
                   " [worktree]" if member["worktree"] else ""))
    return lines


def _workspace_epic_slugs(root):
    """Every discoverable epic as ``(slug, hosting_root)`` pairs — the epics the
    workspace report enumerates, in :func:`all_epic_slugs_with_roots` order
    (the invocation root's own first, then the worktree-only ones), so an epic
    authored inside a worktree counts exactly as the board counts it. An
    unreadable candidate configuration yields none of its epics rather than
    raising."""
    return all_epic_slugs_with_roots(root)


def _workspace_report_data(root):
    """The workspace board report as a JSON-ready dict (spec-status
    workspace-board-report, json-output) — what ``show`` reports with no name
    given and no spec selected, derived from the spec tree alone (no heartbeat
    reads).

    Carries the ``workspace`` kind discriminator; ``totals`` mirroring the
    board's filter-strip totals (``dashboard._board_totals_text``) — members
    summed across every epic (standalone changes excluded, as on the board),
    the epic count, and the distinct ``Initiative:`` slugs; ``shipped`` counts
    over every rendered row (epic members plus standalone changes); and the
    four board ``lanes``, each a list of ``{"epic", "slug", "state", "risk",
    "worktree", "project"}`` rows. A row's ``epic`` is its epic's slug, or
    ``standalone`` for a change planned outside any epic; its risk is the
    stub-table row's last rating cell (``?`` when absent — always ``?`` for a
    standalone change, which has no stub row); its ``worktree`` flag is set
    when the state came from a worktree of its own universe; and its
    ``project`` is the declared project owning that universe (``None`` for the
    invocation root's own).

    The report aggregates one **universe** per repo: the invocation root's own
    always, plus — for a workspace-level invocation — each declared project
    repo the engine's shared universe-discovery seam
    (:func:`spec_common.aggregation_universes`, shipd-workspace
    workspace-universe-discovery) yields, aggregated exactly as a root is (its
    epics, its worktrees, its member states, its standalone changes, all
    relative to that repo). Member-slug exclusion sets are per universe, so
    one project's epic never suppresses another's standalone change, and epic
    slugs are never deduplicated across universes — separate repos are separate
    spec universes, told apart by their ``project``. Totals sum across
    universes; ``initiatives`` counts distinct slugs across them.

    Rows are collected epic by epic in epic order and the standalone changes
    last — all universes' epic rows first (the invocation root's, then each
    project's in slug order), then all universes' standalone rows in the same
    order — a grouping the text renderer's ``SHIPPED`` rollups rely on. Lanes
    come from :func:`board_lane`, the shared projection the epic report and the
    dashboard use, and standalone changes from :func:`standalone_changes`, the
    discovery the board consumes. The epics themselves come from
    :func:`_workspace_epic_slugs`, the worktree-aware seam the board's
    aggregation shares, each read from its hosting root, so a worktree-authored
    epic counts here exactly as it does on the board. An unreadable epic file is
    skipped, never raised."""
    universes = sc.aggregation_universes(root)
    epic_count = 0
    initiatives = set()
    specs = 0
    epic_rows = []
    standalone_rows = []
    for project, universe_root in universes:
        member_slugs = set()
        for eslug, epic_root in _workspace_epic_slugs(universe_root):
            try:
                with open(_epic_path(epic_root, eslug), encoding="utf-8") as fh:
                    text = fh.read()
            except (OSError, sc.ConfigError):
                continue
            meta = dict(_epic_metadata(text))
            if meta.get("Initiative"):
                initiatives.add(meta["Initiative"])
            _header, stub_rows = sc.parse_epic_changes(text)
            for mslug, _desc, ratings in stub_rows:
                member_slugs.add(mslug)
                state, hosting_root = _member_state_with_root(
                    universe_root, mslug)
                epic_rows.append({
                    "epic": eslug,
                    "slug": mslug,
                    "state": state,
                    "risk": (ratings[-1].strip()
                             if ratings and ratings[-1].strip() else "?"),
                    "worktree": hosting_root != universe_root,
                    "project": project,
                })
                specs += 1
            epic_count += 1

        # Changes planned outside any epic fold in under the epic column
        # `standalone`; their hosting location, not a stub table, marks a
        # worktree — of their own universe, not of the invocation root.
        universe_abs = os.path.abspath(universe_root)
        for entry in standalone_changes(universe_root, member_slugs):
            standalone_rows.append({
                "epic": "standalone",
                "slug": entry["slug"],
                "state": entry["state"],
                "risk": entry.get("risk") or "?",
                "worktree": entry.get("location") != universe_abs,
                "project": project,
            })

    all_rows = epic_rows + standalone_rows
    lanes = {lane: [] for lane in _BOARD_LANES}
    for row in all_rows:
        lanes[board_lane(row["state"])].append(row)
    return {
        "kind": "workspace",
        "totals": {"specs": specs, "epics": epic_count,
                   "initiatives": len(initiatives)},
        "shipped": {"done": len(lanes["shipped"]), "total": len(all_rows)},
        "lanes": lanes,
    }


def _project_marker(project):
    """The `` [<project>]`` display marker for a workspace-report row's owning
    project — the empty string for the invocation root's own rows (``None``),
    so a single-universe board renders exactly as it always has."""
    return " [%s]" % project if project else ""


def _workspace_report_lines(data):
    """The workspace board report as a list of lines, rendered from
    :func:`_workspace_report_data` (spec-status workspace-board-report).

    In order: a ``N specs · N epics · N initiatives`` totals line; a
    ``shipped <n>/<m>`` line; a blank line; then the four board lanes in board
    order, each as a ``<LANE> (<count>)`` header even when empty.

    A non-shipped lane prints one indented row per entry carrying its epic
    column, the member slug, its derived state, its risk, a ``[worktree]``
    marker when the state came from a worktree, and — for a row aggregated from
    a declared project's repo — a ``[<project>]`` marker after it. ``SHIPPED``
    instead prints rollup rows counted per epic *per owning project* —
    ``<epic-slug> (<n>)`` for the invocation root's own rows,
    ``<epic-slug> [<project>] (<n>)`` for a project's — in row order, plus
    ``standalone (<n>)`` last within each universe's grouping when any
    standalone change is archived, mirroring the board's collapsed per-epic
    shipped groups. The rollups read straight off the shipped rows, whose
    epic-then-standalone grouping the data preserves.

    With no project universes every row carries ``project`` ``None``, no marker
    prints, and the rendering is byte-identical to the single-universe board."""
    totals = data["totals"]
    lines = ["%d specs · %d epics · %d initiatives"
             % (totals["specs"], totals["epics"], totals["initiatives"]),
             "shipped %d/%d"
             % (data["shipped"]["done"], data["shipped"]["total"]),
             ""]
    for lane in _BOARD_LANES:
        in_lane = data["lanes"][lane]
        lines.append("%s (%d)" % (lane.upper(), len(in_lane)))
        if lane == "shipped":
            # (epic column, owning project) -> shipped row count, in order: a
            # slug hosted by two projects rolls up once per project.
            counts = {}
            for row in in_lane:
                key = (row["epic"], row.get("project"))
                counts[key] = counts.get(key, 0) + 1
            for (ecol, project), count in counts.items():
                lines.append("  %s%s (%d)"
                             % (ecol, _project_marker(project), count))
            continue
        for row in in_lane:
            lines.append(
                "  %-20s %-22s %-12s risk %s%s%s"
                % (row["epic"], row["slug"], row["state"], row["risk"],
                   " [worktree]" if row["worktree"] else "",
                   _project_marker(row.get("project"))))
    return lines


def cmd_epic_show(root, slug, as_json=False):
    # Read-only, so it resolves across every universe the shared seam yields —
    # the invocation root and its worktrees, then each declared project repo;
    # the mutating verbs below deliberately stay invocation-root-only.
    hosted = _epic_hosting_universe(root, slug)
    if hosted is None:
        raise StatusError(
            "epic '%s' not found (%s)" % (slug, _epic_path(root, slug)))
    project, universe_root, _hosting_root = hosted
    data = _epic_report_data(universe_root, slug, project=project)
    return _emit(data, _epic_report_lines(data), as_json)


# --- the epic's per-tool token breakdown (spec-status epic-token-breakdown) --
#
# Each built change persists a trailing ``## Token usage breakdown`` section in
# its ``tasks.md`` before the merge archives it; ``epic-sync`` sums its members'
# archived tables into the same section at the bottom of ``epic.md``. The
# grammar is exactly what ``build_report.render_tool_table`` writes, so the
# rendering (and its number formatting) is reused rather than re-invented.

_TOKEN_ROW_RE = re.compile(
    r"^\|\s*(?P<tool>.+?)\s*\|\s*(?P<calls>\d[\d,]*)\s*\|"
    r"\s*(?P<output>[\d,]+(?:\.\d+)?\s*[kMB]?)\s*\|\s*$")

_TOKEN_SUFFIXES = {"k": 1_000, "M": 1_000_000, "B": 1_000_000_000}


def _parse_token_count(text):
    """Invert ``build_report.human``: ``'962'`` -> 962, ``'5.6k'`` -> 5600.

    Returns ``None`` when the cell is not a number the writer could have
    produced, so an unparseable row disqualifies its whole table."""
    cell = text.strip().replace(",", "")
    if not cell:
        return None
    multiplier = 1
    if cell[-1] in _TOKEN_SUFFIXES:
        multiplier = _TOKEN_SUFFIXES[cell[-1]]
        cell = cell[:-1]
    try:
        value = float(cell)
    except ValueError:
        return None
    return int(round(value * multiplier))


def _trailing_tool_table_start(text):
    """The offset at which ``text``'s **trailing** ``## Token usage breakdown``
    section begins, or ``None`` when it has none.

    Deliberately conservative: a heading match counts only when everything from
    it to EOF is the breakdown block itself — blank lines and table lines
    (starting with ``|``) and nothing else. A document that merely *mentions*
    the heading mid-prose, with real sections after it, therefore reports no
    trailing section, so the rewrite below can never swallow content it did not
    write. Only the last occurrence is tested: an earlier one's tail would
    contain the later heading, which is not a table line."""
    heading = build_report.TOOL_TABLE_HEADING
    if text.startswith(heading):
        index = 0
    else:
        found = text.rfind("\n" + heading)
        if found < 0:
            return None
        index = found + 1
    # The heading must be a whole line of its own, not a prefix of a longer one.
    line_end = text.find("\n", index)
    first = text[index:] if line_end < 0 else text[index:line_end]
    if first.strip() != heading:
        return None
    tail = "" if line_end < 0 else text[line_end + 1:]
    for line in tail.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("|"):
            return None
    return index


def _parse_tool_table(text):
    """Parse the trailing ``## Token usage breakdown`` table out of a change's
    ``tasks.md`` body into ``{tool: {"calls": int, "output": int}}``.

    Returns ``{}`` when the section is absent, and ``None`` when it is present
    but unparseable — a hand-edited table contributes nothing rather than
    failing the sync. The bold ``**Total**`` row is a rendered aggregate, not an
    input, so it is skipped."""
    start = _trailing_tool_table_start(text)
    if start is None:
        return {}
    section = text[start:]
    by_tool = {}
    seen_header = False
    # The locator guarantees every remaining line is blank or a table line.
    for line in section.splitlines()[1:]:
        line = line.strip()
        if not line:
            continue
        if not seen_header:
            # The column header and its separator, in that order.
            if line.startswith("| Tool "):
                seen_header = True
                continue
            return None
        if set(line) <= set("| -:"):
            continue                    # the header separator row
        match = _TOKEN_ROW_RE.match(line)
        if match is None:
            return None
        tool = match.group("tool")
        if tool.startswith("**"):
            continue                    # the rendered **Total** row
        output = _parse_token_count(match.group("output"))
        if output is None:
            return None
        row = by_tool.setdefault(tool, {"calls": 0, "output": 0})
        row["calls"] += int(match.group("calls").replace(",", ""))
        row["output"] += output
    if not seen_header:
        return None
    return by_tool


def _member_tool_table(root, slug):
    """The per-tool breakdown a member contributes: its archived change's
    ``tasks.md`` table, or ``{}`` when the member is not archived, carries no
    table, or its table cannot be parsed.

    The member is resolved exactly the way :func:`_member_state_with_root`
    resolves its state, so the archive read follows the same root-first,
    then-each-worktree precedence the status derivation uses."""
    state, hosting_root = _member_state_with_root(root, slug)
    if state != "archived":
        return {}
    try:
        specs_dir = sc.specs_dir(hosting_root)
    except sc.ConfigError:
        return {}
    for path in sorted(glob.glob(
            os.path.join(specs_dir, "completed", "*-" + slug))):
        tasks = os.path.join(path, "tasks.md")
        try:
            with open(tasks, encoding="utf-8") as fh:
                text = fh.read()
        except OSError:
            continue
        return _parse_tool_table(text) or {}
    return {}


def _epic_tool_table(root, slug):
    """Sum every member's archived per-tool table into one
    ``{tool: {"calls": int, "output": int}}`` map for the epic."""
    totals = {}
    for mslug, _desc, _ratings in _epic_rows(root, slug):
        for tool, row in _member_tool_table(root, mslug).items():
            entry = totals.setdefault(tool, {"calls": 0, "output": 0})
            entry["calls"] += row["calls"]
            entry["output"] += row["output"]
    return totals


def _apply_tool_table(text, by_tool):
    """Return ``text`` with its trailing ``## Token usage breakdown`` section
    replaced by the one rendered from ``by_tool`` — or removed entirely when
    ``by_tool`` is empty. Every other byte of the epic file is preserved, so a
    re-run over unchanged members is byte-identical.

    The section to replace comes from :func:`_trailing_tool_table_start`, which
    only ever matches a verified trailing table block — so a heading that merely
    appears inside the epic's prose is left alone and the generated section is
    appended after it, never eating the sections that follow."""
    start = _trailing_tool_table_start(text)
    section = build_report.render_tool_table(by_tool)
    if start is None and not section:
        return text  # nothing to add or remove: a pure no-op stays a no-op
    body = (text if start is None else text[:start]).rstrip("\n")
    if not section:
        return body + "\n"
    return body + "\n\n" + section + "\n"


def _sync_epic_tool_table(root, slug):
    """Rewrite the epic file's trailing breakdown section from its members'
    archived tables. Best-effort: any failure leaves the file untouched, so a
    hand-edited member table never fails the status derivation."""
    path = _epic_path(root, slug)
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        updated = _apply_tool_table(text, _epic_tool_table(root, slug))
    except (OSError, sc.ConfigError):
        return
    if updated == text:
        return
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(updated)


def cmd_epic_sync(root, slug):
    path = _epic_path(root, slug)
    if not os.path.isfile(path):
        raise StatusError("epic '%s' not found (%s)" % (slug, path))
    current = read_epic_status(root, slug)
    # Never touch a draft epic — authoring is still in progress.
    if current == "draft":
        print(current)
        return 0
    states = [_member_state(root, mslug)
              for mslug, _desc, _ratings in _epic_rows(root, slug)]
    derived = _derive_epic_status(states)
    # Write only when the status actually changes: a no-op sync leaves the
    # file untouched (and stays silent about a main-checkout write).
    if derived != current:
        write_epic_status(root, slug, derived)
    # Then the members' persisted per-tool token tables, summed into the epic's
    # own trailing section (epic-token-breakdown). Idempotent, and skipped
    # entirely for a draft epic by the guard above.
    _sync_epic_tool_table(root, slug)
    print(derived)
    return 0


def cmd_epic_set_status(root, status, slug):
    if status not in sc.EPIC_STATUSES:
        raise StatusError("invalid epic status '%s' (expected one of: %s)"
                          % (status, ", ".join(sc.EPIC_STATUSES)))
    path = _epic_path(root, slug)
    if not os.path.isfile(path):
        raise StatusError("epic '%s' not found (%s)" % (slug, path))
    # Only `ready` is guarded: promoting an epic out of draft requires it to
    # lint clean, mirroring the plan `ready` guard.
    if status == "ready":
        errors = [str(err) for err in _lint_epic_errors(root, slug)]
        if errors:
            raise RefusalError(
                "setting ready requires the epic to validate", errors)
    write_epic_status(root, slug, status)
    print(status)
    return 0


def cmd_epic_set_initiative(root, slug, initiative):
    """Write ``Initiative: <initiative>`` into the epic's header metadata block,
    replacing any existing ``Initiative:`` line and preserving all other header
    and body content (spec-status epic-set-initiative-verb). The value must be a
    kebab-case slug; an unknown epic is an error. Status derivation is
    untouched."""
    if not sc.KEBAB_RE.match(initiative):
        raise StatusError(
            "initiative '%s' is not a kebab-case slug" % initiative)
    path = _epic_path(root, slug)
    if not os.path.isfile(path):
        raise StatusError("epic '%s' not found (%s)" % (slug, path))
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    lines = text.splitlines()
    # Locate the `Status:` line; the metadata block is the contiguous run of
    # `Key: value` lines immediately after it (ended by a blank line or heading).
    status_idx = None
    for i, line in enumerate(lines):
        if STATUS_LINE_RE.match(line):
            status_idx = i
            break
    if status_idx is None:
        raise StatusError("epic '%s' has no `Status:` line" % slug)
    meta_end = status_idx + 1
    init_idx = None
    while meta_end < len(lines):
        ln = lines[meta_end]
        if ln.strip() == "" or ln.lstrip().startswith("#"):
            break
        m = sc.METADATA_LINE_RE.match(ln)
        if not m:
            break
        if m.group(1) == "Initiative":
            init_idx = meta_end
        meta_end += 1
    new_line = "Initiative: %s" % initiative
    if init_idx is not None:
        lines[init_idx] = new_line
    else:
        lines.insert(meta_end, new_line)
    _write_lines(path, lines, text)
    _warn_main_checkout_write(root, path)
    print(initiative)
    return 0


# ---------------------------------------------------------------------------
# The epic amendment gate (spec-status epic-amend-check-verb)
# ---------------------------------------------------------------------------
#
# A live epic changes: its Decisions and the shelf of consulted material may be
# rewritten to state the current facts — a bullet restated in place or deleted
# outright, with the epic's git history carrying the provenance — while the
# epic's *settled* substance — what it is for, how it is built, and which
# members deliver it — may not drift under an in-flight change. This verb draws
# exactly that line, comparing the working tree's epic against its content at
# the merge-base of ``HEAD`` and the base ref, so unrelated motion on the base
# branch after the amendment worktree was cut never yields a false finding.

# The shelf family an amendment may rewrite freely.
AMENDABLE_SECTIONS = (
    "## Decisions", "## References", "## Research", "## Video")

# The reported name of the pre-section block (title plus metadata lines).
HEADER_REGION = "header"

# The base ref an amendment is measured against when none is given.
DEFAULT_AMEND_BASE = "main"


def _git_capture(root, *args):
    """Run a local ``git`` command under ``root`` and return its stdout.

    Raises :class:`StatusError` carrying git's own first error line when git is
    absent or the command fails, so an unresolvable ref or a non-repository
    root surfaces as the CLI's ordinary error exit rather than a traceback.
    Local git only — never the network."""
    try:
        result = subprocess.run(
            ["git", "-C", root, *args], capture_output=True, text=True)
    except OSError as exc:
        raise StatusError("git is not available (%s)" % exc)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        raise StatusError(
            "git %s failed: %s"
            % (" ".join(args), detail[0] if detail else "no output"))
    return result.stdout


def _split_epic_regions(text):
    """Split an epic body into ``{region: body}``: the pre-section header block
    under :data:`HEADER_REGION`, plus one entry per level-2 section keyed by its
    full ``## <name>`` heading.

    Splitting uses ``spec_common.SECTION_HEADER_RE``, which matches level-2
    headings only, so a ``### Non-goals`` subsection travels inside its parent
    ``## Introduction`` rather than becoming a region of its own. A repeated
    heading's bodies are concatenated, so a duplicated section can never hide a
    change in one of its copies. Bodies are stripped of leading and trailing
    blank lines, so re-spacing around a heading is not itself a change."""
    regions = {HEADER_REGION: []}
    current = HEADER_REGION
    for line in text.splitlines():
        m = sc.SECTION_HEADER_RE.match(line)
        if m:
            current = "## %s" % m.group(1).strip()
            regions.setdefault(current, [])
            continue
        regions[current].append(line)
    return {name: "\n".join(body).strip("\n")
            for name, body in regions.items()}


def _epic_amend_findings(base_text, work_text):
    """The names of the protected regions differing between the two epic
    versions — in the base version's own order, then any protected region the
    working tree adds.

    Everything outside :data:`AMENDABLE_SECTIONS` is protected, including a
    section unknown to the epic layout: an unrecognized heading is compared
    like any other, so it can be neither introduced nor dropped silently. A
    protected section present in one version and absent from the other differs
    from ``None`` and is therefore reported."""
    base = _split_epic_regions(base_text)
    work = _split_epic_regions(work_text)
    names = list(base) + [n for n in work if n not in base]
    return [name for name in names
            if name not in AMENDABLE_SECTIONS
            and base.get(name) != work.get(name)]


def cmd_epic_amend_check(root, slug, base=DEFAULT_AMEND_BASE):
    """Compare the working tree's ``epics/<slug>/epic.md`` against its content
    at the merge-base of ``HEAD`` and ``base`` (spec-status
    epic-amend-check-verb), strictly read-only.

    The base version is read through git alone — ``merge-base HEAD <base>``,
    then ``show <sha>:<relpath>`` with the path taken relative to
    ``rev-parse --show-toplevel``. Every one of those calls is anchored on the
    directory holding the epic file, never on the invocation root, so the base
    always comes from the repository that actually tracks the epic: the
    consuming repo in the default in-repo case (where the anchor sits inside
    that repo, main checkout and linked amendment worktree alike), and the
    external store's own repository where ``store_root`` relocates the content
    directory out of the consuming repo.

    Prints one ``protected-section <name>`` line per changed protected region
    (``header`` for the pre-section block) then a summary; exits 0 with a clean
    summary when only the amendable shelf changed and 4 when at least one
    finding exists. A comparison that cannot be made at all — no epic in the
    work tree, no epic at the merge-base, an unresolvable base ref, an epic
    directory outside any git work tree — is the CLI's ordinary error (1),
    deliberately distinct from the findings exit. Never writes."""
    path = _epic_path(root, slug)
    if not os.path.isfile(path):
        raise StatusError("epic '%s' not found (%s)" % (slug, path))
    with open(path, encoding="utf-8") as fh:
        work_text = fh.read()

    anchor = os.path.dirname(path)
    try:
        toplevel = _git_capture(anchor, "rev-parse", "--show-toplevel").strip()
    except StatusError as exc:
        raise StatusError(
            "the epic's directory '%s' is not inside a git work tree (%s)"
            % (anchor, exc))
    if not toplevel:
        raise StatusError(
            "the epic's directory '%s' is not inside a git work tree" % anchor)
    merge_base = _git_capture(anchor, "merge-base", "HEAD", base).strip()
    # git reports the top level with every symlink resolved (on macOS, /var vs
    # /private/var), so both sides are realpath'd before the relative path
    # git's object lookup needs is derived.
    relpath = os.path.relpath(
        os.path.realpath(path), os.path.realpath(toplevel))
    try:
        base_text = _git_capture(
            anchor, "show", "%s:%s" % (merge_base, relpath))
    except StatusError:
        raise StatusError(
            "epic '%s' does not exist at the base (%s in %s) — an amendment "
            "is measured against a live epic" % (slug, relpath, merge_base))

    findings = _epic_amend_findings(base_text, work_text)
    for name in findings:
        print("protected-section %s" % name)
    if findings:
        print("epic-amend-check: %d finding(s)." % len(findings))
        return 4
    print("epic-amend-check: clean (no findings).")
    return 0


def cmd_config_show(root):
    """Print the resolved layered configuration: each effective top-level key
    with the path of the layer that supplied it (or ``default``), the resolved
    content directory, and the workspace root when discoverable (else a
    none-note). When the resolved configuration declares ``store_root``,
    additionally prints a ``store:`` line carrying the resolved absolute
    external content directory, so a mis-declared store is inspectable at a
    glance (shipd-config store-root-key). When the resolved workspace chain
    carries more than one member, additionally prints a ``chain:`` line listing
    the whole chain, nearest first (shipd-workspace
    workspace-chain-facilities). Always prints a ``wiki:`` line naming the
    resolved wiki store: the nearest workspace's store, the repo-local
    fallback path marked ``(repo-local fallback)`` where the chain is empty and
    the content directory exists, or ``none`` naming both missing prerequisites
    (shipd-wiki wiki-store-layout). Always prints ``worktree-sweep:``,
    ``worktree-idle-minutes:``, and ``worktree-stale-days:`` lines carrying the
    resolved worktree housekeeping settings, whether a layer declared them or
    they fell back to their built-in defaults, so the bash worktree helper can
    read them through this seam (shipd-config worktree-sweep-keys). Also prints
    ``store-autocommit:`` and ``store-sync:`` lines carrying the effective
    values, each marked ``(environment SHIPD_STORE_…)`` when the environment
    override decided it. Does not
    require a workspace; exits zero on a default-only resolution (spec-status
    config-show-verb)."""
    try:
        config, provenance = sc.resolve_config(root)
        content_dir = sc.specs_dirname(config)
        # `specs_dir` is the resolution funnel, so the printed path is the very
        # one every verb writes to — never a re-derivation that could drift.
        store_content = (sc.specs_dir(root)
                         if sc.store_root_dir(root) is not None else None)
        # The wiki store the working directory resolves, through the engine's
        # one resolution seam (shipd-wiki wiki-store-layout).
        wiki_resolution = sc.resolve_wiki_root(root)
    except sc.ConfigError as exc:
        raise StatusError(str(exc))
    print("config (resolved from %s):" % os.path.abspath(root))
    for key in sorted(config):
        src = provenance.get(key, "default")
        print("  %s = %s  [%s]" % (key, json.dumps(config[key]), src))
    print("content-dir: %s" % content_dir)
    if store_content is not None:
        print("store: %s" % store_content)
    chain = sc.workspace_chain(root)
    if not chain:
        print("workspace: none discoverable")
    else:
        print("workspace: %s" % chain[0])
        if len(chain) > 1:
            print("chain: %s" % ", ".join(chain))
    if wiki_resolution is None:
        print("wiki: none (no workspace discoverable and no content directory "
              "at %s)" % sc.specs_dir(root))
    else:
        anchor, is_fallback = wiki_resolution
        print("wiki: %s%s" % (sc.wiki_dir(anchor),
                              " (repo-local fallback)" if is_fallback else ""))
    for label, enabled, env_name in (
            ("store-autocommit", sc.store_autocommit_enabled,
             sc.STORE_AUTOCOMMIT_ENV),
            ("store-sync", sc.store_sync_enabled, sc.STORE_SYNC_ENV)):
        forced = sc.store_env_override(env_name)
        print("%s: %s%s" % (
            label, "true" if enabled(config) else "false",
            "" if forced is None else " (environment %s)" % env_name))
    print("worktree-sweep: %s"
          % ("true" if sc.worktree_sweep(config) else "false"))
    print("worktree-idle-minutes: %s"
          % sc.worktree_idle_minutes(config, os.environ))
    print("worktree-stale-days: %s"
          % sc.worktree_stale_days(config, os.environ))
    return 0


def _print_refusal(exc):
    """Print a refused config write's findings to stderr, one ``error:``
    line each followed by its ``hint:`` line where it has one."""
    for line in config_registry.refusal_lines(exc):
        print(line, file=sys.stderr)


def _print_warnings(findings):
    for finding in findings:
        print("warning: %s" % finding.message, file=sys.stderr)


def _parse_config_value(raw):
    """A ``config-set`` value: JSON when it parses, else the plain string."""
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def cmd_config_set(root, key, raw_value, layer=None):
    """Set one config key through the registry's validating writer
    (spec-status config-write-verbs). Prints ``set <key> = <json> in <path>``;
    a refused write prints ``error:``/``hint:`` lines to stderr, writes
    nothing, and exits 1."""
    value = _parse_config_value(raw_value)
    try:
        path, warnings = config_registry.set_key(root, key, value, layer)
    except config_registry.ConfigWriteError as exc:
        _print_refusal(exc)
        return 1
    except sc.ConfigError as exc:
        raise StatusError(str(exc))
    print("set %s = %s in %s" % (key, json.dumps(value), path))
    _print_warnings(warnings)
    return 0


def cmd_config_unset(root, key, layer=None):
    """Remove one config key from its layer's file through the registry's
    validating writer (spec-status config-write-verbs)."""
    try:
        path, removed, warnings = config_registry.unset_key(root, key, layer)
    except config_registry.ConfigWriteError as exc:
        _print_refusal(exc)
        return 1
    except sc.ConfigError as exc:
        raise StatusError(str(exc))
    if not removed:
        print("%s is not set in %s" % (key, path))
        return 0
    print("unset %s in %s" % (key, path))
    _print_warnings(warnings)
    return 0


def cmd_config_check(root):
    """Validate every declared key of every layer ``root`` resolves
    (spec-status config-check-verb); exit 1 when any value is invalid."""
    errors, warnings = config_registry.check(root)
    for finding in errors + warnings:
        label = "%s: " % finding.path if finding.path else ""
        print("%s: %s%s" % (finding.level, label, finding.message))
        if finding.hint:
            print("hint: %s" % finding.hint)
    print("config check: %d error(s), %d warning(s)"
          % (len(errors), len(warnings)))
    return 1 if errors else 0


# The declared per-stage option fields rendered after a pipeline entry's form
# label, in this order (spec-status pipeline-show-verb). `autopilot` is an
# object and renders as `autopilot.<key>=<value>` per declared sub-key.
_PIPELINE_OPTION_KEYS = ("model", "subagent_model", "validator", "telemetry",
                         "teach", "parallelism", "disposition")


def _render_option(value):
    """Render one option value: booleans as JSON-style ``true``/``false``, so
    the printed pair reads back as the config value it came from."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _pipeline_options_suffix(entry):
    """Render an entry's declared per-stage options as ``key=value`` pairs
    joined with ``", "``, empty when the entry declares none — so an entry
    without options renders exactly as it did before options existed."""
    pairs = []
    for key in _PIPELINE_OPTION_KEYS:
        if key in entry:
            pairs.append("%s=%s" % (key, _render_option(entry[key])))
    for key, value in (entry.get("autopilot") or {}).items():
        pairs.append("autopilot.%s=%s" % (key, _render_option(value)))
    return ", ".join(pairs)


def _format_pipeline_entry(entry):
    """Render one resolved pipeline entry as a single human-readable line
    stating its form, any bindings with their fallbacks, and any declared
    per-stage options (spec-status pipeline-show-verb)."""
    if "custom" in entry:
        label = "custom '%s'  command: %s" % (
            entry.get("custom"), entry.get("command"))
    else:
        stage = entry.get("stage")
        if entry.get("skip") is True:
            label = "%s  (skipped)" % stage
        elif "tools" in entry:
            bindings = ", ".join(
                "%s (fallback=%s)" % (t.get("name"), t.get("fallback"))
                for t in entry["tools"])
            label = "%s  tools: %s" % (stage, bindings)
        elif "replace" in entry:
            rep = entry["replace"]
            kind = "command" if rep.get("command") else "tool"
            label = "%s  replaced by %s '%s' (fallback=%s)" % (
                stage, kind, rep.get(kind), rep.get("fallback"))
        else:
            label = stage
    options = _pipeline_options_suffix(entry)
    return "%s  %s" % (label, options) if options else label


def _expand_pipeline_preset(name):
    """Return the named preset's entry list — the exact value a config may
    declare as its own `autonomous-pipeline` list (spec-status
    pipeline-show-verb).

    An unknown name is a :class:`StatusError` listing the known presets, raised
    before any import; ``default`` expands from the stdlib stage registry, so it
    needs no third-party package. Every other known name expands through
    ``pipeline_schema``, imported lazily here — the module is stdlib-only, so
    expanding it never depends on a third-party package either."""
    if name not in sc.PIPELINE_PRESETS:
        raise StatusError(
            "unknown pipeline preset '%s'; known presets: %s"
            % (name, ", ".join(sorted(sc.PIPELINE_PRESETS))))
    if name == "default":
        return [{"stage": stage} for stage in sc.PIPELINE_STAGES]
    import pipeline_schema
    try:
        return pipeline_schema.expand_preset(name)
    except ValueError as exc:
        raise StatusError(str(exc))


def cmd_pipeline_show(root, expand=None, as_json=False):
    """Print the effective autonomous pipeline: one line per resolved entry
    (form + bindings with fallbacks + declared per-stage options) plus the
    provenance of the ``autonomous-pipeline`` key — the supplying config file
    path, ``preset:<name>`` with that path for a preset-resolved pipeline, or
    ``[default]`` when no layer declares it (spec-status pipeline-show-verb).
    Requires no workspace and no selected change; a defaults-only resolution
    exits zero. A pipeline that fails validation raises, printing every
    validation error and exiting non-zero.

    With ``expand`` naming a preset, no config is resolved at all: the preset's
    entry list prints as indented JSON — the value to paste as the key to fork
    it into a custom list — and the verb exits zero.

    With ``as_json`` the resolution prints as the machine contract instead of
    the text report: one JSON object holding the raw provenance under ``source``
    (``default`` undecorated) and the resolved entries — the validated dicts,
    carrying exactly the keys each entry declared — under ``entries``. Combined
    with ``expand`` it changes nothing: expand's output already is the one JSON
    document the flag would ask for. Errors raise identically either way."""
    if expand is not None:
        print(json.dumps(_expand_pipeline_preset(expand), indent=2))
        return 0
    try:
        entries, provenance = sc.resolve_pipeline(root)
    except sc.ConfigError as exc:
        raise StatusError(str(exc))
    if as_json:
        print(json.dumps({"source": provenance, "entries": entries}, indent=2))
        return 0
    source = "[default]" if provenance == "default" else provenance
    print("pipeline (source: %s):" % source)
    for i, entry in enumerate(entries, 1):
        print("  %d. %s" % (i, _format_pipeline_entry(entry)))
    return 0


def _cat_files(root, paths, provenance=None, absolute_outside=False):
    """Print each path in ``paths`` preceded by a ``--- <relpath>`` separator
    line (relpath relative to ``root``), resolving nothing itself — callers pass
    the engine-resolved locations (spec-io mediated-read-verb).

    With ``absolute_outside``, a path that does not live under ``root`` is
    named absolutely instead (:func:`_related_path`) — the cross-universe
    ``cat`` kinds pass it, so an artifact resolved from a declared project
    universe names a usable path rather than a ``../..`` climb. The wiki and
    initiative kinds leave it off: a chain store's file keeps the root-relative
    separator its ``(inherited <ws-root>)`` annotation is defined against
    (spec-status wiki-status-verbs).

    ``provenance``, when given, maps a path to the workspace root of the
    inherited chain store that supplied it; that path's separator line carries
    a trailing ``(inherited <ws-root>)`` annotation naming it, so a reader
    never has to derive provenance by comparing a root-relative separator
    against an absolute store path (shipd-wiki wiki-status-verbs). A path
    absent from ``provenance``, or ``provenance`` left ``None``, gets an
    unannotated separator — this is how the nearest store's own files, and
    every non-wiki ``cat`` kind, are printed."""
    for path in paths:
        rel = (_related_path(root, path) if absolute_outside
               else os.path.relpath(path, root))
        ws_root = provenance.get(path) if provenance else None
        if ws_root:
            print("--- %s  (inherited %s)" % (rel, ws_root))
        else:
            print("--- %s" % rel)
        with open(path, encoding="utf-8") as fh:
            sys.stdout.write(fh.read())


def _cat_artefacts_listing(root, cdir):
    """Print a change's ``artefacts/`` tree as a listing, never its content
    (spec-io mediated-read-verb): a ``--- artefacts`` header followed by one
    sorted line per file giving its path relative to ``root`` and its size in
    bytes. A change carrying no such directory, or one holding no files,
    prints nothing. An entry whose size cannot be read (a dangling symlink,
    an unreadable file) is skipped rather than raised: a mediated read is a
    listing aid and must never fail on a change that lints clean."""
    adir = os.path.join(cdir, "artefacts")
    if not os.path.isdir(adir):
        return
    entries = []
    for dirpath, _dirnames, filenames in os.walk(adir):
        for name in filenames:
            entries.append(os.path.join(dirpath, name))
    if not entries:
        return
    lines = []
    for path in sorted(entries):
        try:
            size = os.path.getsize(path)
        except OSError:
            continue
        lines.append("%s (%d bytes)" % (os.path.relpath(path, root), size))
    if not lines:
        return
    print("--- artefacts")
    for line in lines:
        print(line)


def _existing_file(path):
    """``path`` when it is a readable regular file, else ``None`` — the shape
    :data:`_CAT_PROBES`' single-file probes return."""
    return path if os.path.isfile(path) else None


# The per-candidate probes the cross-universe ``cat`` kinds resolve through
# (spec-io mediated-read-verb): the noun a not-found error names, and the
# artifact a single candidate root either holds or does not. ``change`` probes
# the read-side planned-then-archived resolution, so a candidate's archive is
# found before the next candidate is tried. ``docs`` probes the single
# document a candidate's ``docs/<slug>/doc.md`` either holds or does not.
# ``initiative`` and ``wiki`` are
# absent deliberately — they resolve through the workspace chain instead.
_CAT_PROBES = {
    "change": ("change", _readable_change_dir),
    "verified": ("capability", lambda candidate, slug: _existing_file(
        os.path.join(sc.specs_dir(candidate), "verified", slug, "spec.md"))),
    "epic": ("epic", lambda candidate, slug: _existing_file(
        _epic_path(candidate, slug))),
    "research": ("research", lambda candidate, slug: _existing_file(
        os.path.join(sc.specs_dir(candidate), "research", slug, "report.md"))),
    "video": ("video", lambda candidate, slug: _existing_file(
        os.path.join(sc.specs_dir(candidate), "video", slug, "brief.md"))),
    "docs": ("docs", lambda candidate, slug: _existing_file(
        os.path.join(sc.specs_dir(candidate), "docs", slug, "doc.md"))),
}


def _cat_resolve(root, kind, slug):
    """Resolve ``kind``/``slug`` across the universes and candidate roots
    :func:`_probe_universes` walks, returning the artifact's path — its
    directory for a change, its file for every other kind (spec-io
    mediated-read-verb). Raises :class:`StatusError` naming the slug and every
    probed candidate root when no candidate holds it, the way ``locate``
    reports a miss."""
    noun, probe = _CAT_PROBES[kind]
    hit, probed = _probe_universes(root, lambda c: probe(c, slug))
    if hit is None:
        raise StatusError("%s '%s' not found; probed: %s"
                          % (noun, slug, ", ".join(probed)))
    return hit[1]


def cmd_cat(root, kind, slug, personal=False):
    """Print a named artifact's content through the engine's resolved locations
    (spec-io mediated-read-verb). The kinds ``change``, ``verified``, ``epic``,
    ``research``, ``video`` and ``docs`` resolve across the universes and
    candidate roots :func:`_cat_resolve` walks — the invocation root first, so
    it shadows a worktree's copy of the same slug — while ``initiative``,
    ``prd`` and ``wiki`` resolve through the workspace chain. For a change: its
    ``plan.md``, every
    delta spec, and ``tasks.md``, resolved from the hosting candidate's
    ``planned/<slug>/`` and falling back to that candidate's newest archived
    ``completed/*-<slug>/`` so a reference survives the merge/archive. For a
    ``wiki`` page, ``personal`` selects the personal memory store instead of
    the workspace store. An unknown name exits non-zero. Read-only: the
    mutating verbs keep resolving the invocation root alone."""
    if kind == "change":
        cdir = _cat_resolve(root, kind, slug)
        paths = []
        plan = os.path.join(cdir, "plan.md")
        if os.path.isfile(plan):
            paths.append(plan)
        specs_root = os.path.join(cdir, "specs")
        if os.path.isdir(specs_root):
            for capability in sorted(os.listdir(specs_root)):
                spec = os.path.join(specs_root, capability, "spec.md")
                if os.path.isfile(spec):
                    paths.append(spec)
        tasks = os.path.join(cdir, "tasks.md")
        if os.path.isfile(tasks):
            paths.append(tasks)
        if not paths:
            raise StatusError("change '%s' has no artifacts (%s)" % (slug, cdir))
        _cat_files(root, paths, absolute_outside=True)
        _cat_artefacts_listing(root, cdir)
        return 0
    if kind in ("verified", "epic", "research", "video", "docs"):
        _cat_files(root, [_cat_resolve(root, kind, slug)],
                   absolute_outside=True)
        return 0
    if kind == "initiative":
        ws_root = _resolve_workspace(root)
        # Resolves to the nearest workspace-chain member holding the brief
        # (shipd-workspace workspace-chain-facilities), not the nearest
        # workspace root alone.
        path = sc.resolve_initiative_brief(root, slug)
        if path is None:
            expected = sc.initiative_brief_path(ws_root, slug)
            raise StatusError(
                "initiative '%s' not found (%s)" % (slug, expected))
        _cat_files(root, [path])
        return 0
    if kind == "prd":
        ws_root = _resolve_workspace(root)
        # Same chain resolution as `initiative`: the nearest workspace-chain
        # member holding `prds/<slug>/prd.md` wins (shipd-prd
        # prd-store-format), not the nearest workspace root alone.
        path = sc.resolve_prd(root, slug)
        if path is None:
            expected = sc.prd_path(ws_root, slug)
            raise StatusError("prd '%s' not found (%s)" % (slug, expected))
        _cat_files(root, [path])
        return 0
    if kind == "wiki":
        # Personal is a fixed single store, bypassing the chain entirely, and
        # so is the repo-local fallback store: a single-store resolution with
        # no inherited member, hence never a provenance annotation. The
        # workspace store resolves across the chain (shipd-wiki
        # wiki-store-layout): `index`/`queue` aggregate every chain store's
        # file nearest first; `log`/`schema` and a page slug resolve to the
        # nearest chain store that holds one, a member holding no store
        # skipped silently. `stores` is never empty for the workspace case —
        # `_resolve_wiki_anchor` already raises when nothing resolves at all.
        if personal:
            stores = [_wiki_store(root, personal)]
            store_roots = [None]
            nearest_root = None
        else:
            ws_root, is_fallback = _resolve_wiki_anchor(root)
            chain_roots = [] if is_fallback else sc.workspace_chain(root)
            nearest_root = chain_roots[0] if chain_roots else ws_root
            existing = [(r, sc.wiki_dir(r)) for r in chain_roots
                        if os.path.isdir(sc.wiki_dir(r))]
            if existing:
                store_roots, stores = (list(t) for t in zip(*existing))
            else:
                stores = [sc.wiki_dir(ws_root)]
                store_roots = [ws_root]
        # "Nearest" is the chain's own nearest member, not merely the nearest
        # store that happens to exist on disk — a file resolved from any
        # other chain member is inherited and gets its root as an annotation,
        # so a reader copies it verbatim rather than deriving it (shipd-wiki
        # wiki-status-verbs).
        provenance = {}
        if slug in ("index", "queue"):
            paths = []
            for s, r in zip(stores, store_roots):
                p = os.path.join(s, slug + ".md")
                if os.path.isfile(p):
                    paths.append(p)
                    if r != nearest_root:
                        provenance[p] = r
        elif slug in ("log", "schema"):
            path = os.path.join(stores[0], slug + ".md")
            paths = [path] if os.path.isfile(path) else []
            if paths and store_roots[0] != nearest_root:
                provenance[path] = store_roots[0]
        else:
            paths = []
            for s, r in zip(stores, store_roots):
                path = os.path.join(s, "wiki", slug + ".md")
                if os.path.isfile(path):
                    paths = [path]
                    if r != nearest_root:
                        provenance[path] = r
                    break
        if not paths:
            near = sc.wiki_dir(nearest_root) if nearest_root else stores[0]
            if slug in ("index", "log", "queue", "schema"):
                rep = os.path.join(near, slug + ".md")
            else:
                rep = os.path.join(near, "wiki", slug + ".md")
            raise StatusError("wiki page '%s' not found (%s)" % (slug, rep))
        _cat_files(root, paths, provenance)
        return 0
    raise StatusError(
        "unknown cat kind '%s' (expected "
        "change|verified|epic|initiative|prd|research|video|docs|wiki)" % kind)


def _lint_epic_errors(root, slug):
    errors = []
    lint_epic(root, slug, errors)
    return errors


# ---------------------------------------------------------------------------
# Initiative status verbs (spec-status initiative-status-verbs)
# ---------------------------------------------------------------------------


def _resolve_workspace(root):
    """Return the workspace root discoverable from ``root``, or raise a
    :class:`StatusError` when none is found. Initiative briefs live in the
    workspace (discovered by the nearest ancestor whose ``.shipd-config.json``
    declares ``workspace``), so every initiative verb needs one."""
    ws_root = sc.find_workspace_root(root)
    if ws_root is None:
        raise StatusError(
            "no workspace found from %s (an initiative brief lives in the "
            "workspace, discovered by the nearest ancestor whose "
            ".shipd-config.json declares `workspace`)" % root)
    return ws_root


def _resolve_wiki_anchor(root):
    """Return ``(anchor_root, is_fallback)`` naming the root whose store a
    workspace-store wiki verb operates on, or raise a :class:`StatusError`
    naming both missing prerequisites (spec-status wiki-status-verbs,
    shipd-wiki wiki-store-layout).

    Thin adapter over :func:`spec_common.resolve_wiki_root` — the one
    resolution seam — so every wiki verb agrees on the store: the workspace
    chain's nearest member when one exists, else the repo-local fallback store
    at ``<root>/<content-dir>/wiki`` when the resolved content directory exists
    on disk. When neither holds, the error names the missing workspace *and*
    the missing content directory, since either one would make the verb
    work."""
    try:
        resolved = sc.resolve_wiki_root(root)
    except sc.ConfigError as exc:
        raise StatusError(str(exc))
    if resolved is None:
        raise StatusError(
            "no workspace found from %s and no content directory at %s "
            "(a wiki store resolves through the nearest ancestor whose "
            ".shipd-config.json declares `workspace`, else this repo's own "
            "content directory — run `workspace-init` or `shipd init`)"
            % (os.path.abspath(root), sc.specs_dir(root)))
    return resolved


def _wiki_store(root, personal):
    """Resolve the wiki store directory a verb operates on (spec-status
    wiki-status-verbs). When ``personal`` is set, resolve the personal memory
    store at ``<memory_dir>/wiki`` by fixed path (bypassing workspace
    discovery); otherwise resolve the workspace store through
    :func:`_resolve_wiki_anchor` — the nearest workspace's store, or the
    repo-local fallback store where no workspace is discoverable. This single
    branch point selects the store — the rest of each verb is
    store-agnostic."""
    if personal:
        return sc.memory_store_dir(root)
    return sc.wiki_dir(_resolve_wiki_anchor(root)[0])


def _wiki_write_autocommit(anchor, is_fallback, wiki, paths, subject,
                           config_anchor=None, schedule_push=True):
    """Auto-commit a successful wiki write, returning True only when a commit
    was made (shipd-wiki wiki-autocommit).

    A workspace store (and the personal store, which passes ``is_fallback``
    false) commits through :func:`spec_common.wiki_autocommit`.
    ``config_anchor`` is the directory the gating ``store_autocommit`` key
    resolves from: callers pass the invoking repo's root for a workspace
    store, so a repo layer governs writes into the shared store exactly as it
    governs an externally redirected one. Left ``None`` — as the personal
    store leaves it — the key resolves from the store directory itself, so a
    repo can never silence a user's own memory commits. A repo-local fallback
    store routes through
    :func:`spec_common.store_autocommit` instead: a no-op while the content
    directory resolves in-repo — committing in-repo artifacts stays the
    skill/PR workflow's job, never the engine's — and a commit exactly as a
    workspace store's when ``store_root`` redirects the content directory into
    an external store.

    ``schedule_push`` is passed through to
    :func:`spec_common.wiki_autocommit`; a ``--personal`` caller sets it
    False, so the personal memory store never gets a debounced push
    (shipd-wiki store-push-debounce)."""
    if is_fallback:
        return sc.store_autocommit(anchor, paths, subject)
    return sc.wiki_autocommit(wiki, paths, subject,
                              config_anchor=config_anchor,
                              schedule_push=schedule_push)


def read_initiative_status(path):
    """Return a brief's status value, or None when the file is missing or
    carries no valid ``Status:`` line. A value outside the three initiative
    statuses is treated as invalid (None)."""
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return None
    for line in text.splitlines():
        m = STATUS_LINE_RE.match(line)
        if m:
            val = m.group(1)
            return val if val in sc.INITIATIVE_STATUSES else None
    return None


def write_initiative_status(path, status):
    """Rewrite a brief's ``Status:`` line in place (the linter guarantees one)."""
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if STATUS_LINE_RE.match(line):
            lines[i] = "Status: %s" % status
            _write_lines(path, lines, text)
            return
    raise StatusError("brief has no `Status:` line to rewrite (%s)" % path)


def count_brief_requirements(text):
    """Return ``(done, total)`` requirement-checkbox counts, reusing the
    tasks.md checkbox conventions: ``- [x]`` is done; ``- [ ]`` and ``- [~]``
    count as unticked."""
    done = total = 0
    for line in text.splitlines():
        m = CHECKBOX_RE.match(line)
        if not m:
            continue
        total += 1
        if m.group(1) in ("x", "X"):
            done += 1
    return done, total


def _brief_path(root, slug):
    ws_root = _resolve_workspace(root)
    path = sc.initiative_brief_path(ws_root, slug)
    if not os.path.isfile(path):
        raise StatusError("initiative '%s' has no brief (%s)" % (slug, path))
    return path


def cmd_initiative_show(root, slug):
    path = _brief_path(root, slug)
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    print("%s: %s" % (slug, read_initiative_status(path) or "?"))
    for key, value in sc.parse_plan_metadata(text):
        if key in sc.BRIEF_METADATA_KEYS:
            print("%s: %s" % (key, value))
    done, total = count_brief_requirements(text)
    print("Requirements: %d/%d" % (done, total))
    for line in text.splitlines():
        if CHECKBOX_RE.match(line):
            print(line.rstrip())
    return 0


def _initiative_autocommit(root, slug, path, status):
    """Commit a brief's status rewrite in the workspace repo, scoped to the
    brief alone and gated by ``store_autocommit`` resolved from the invoking
    repo; a no-op when no bytes changed or outside git, and a commit failure
    never fails the verb (shipd-workspace workspace-artifact-autocommit)."""
    sc.wiki_autocommit(
        _resolve_workspace(root), [path],
        "shipd: initiative %s status %s" % (slug, status),
        config_anchor=root)


def cmd_initiative_sync(root, slug):
    path = _brief_path(root, slug)
    current = read_initiative_status(path)
    # Never re-derive a dropped brief — abandonment is a manual, sticky act.
    if current == "dropped":
        print(current)
        return 0
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    done, total = count_brief_requirements(text)
    derived = "achieved" if total > 0 and done == total else "open"
    write_initiative_status(path, derived)
    _initiative_autocommit(root, slug, path, derived)
    print(derived)
    return 0


def cmd_initiative_set_status(root, status, slug):
    if status not in sc.INITIATIVE_STATUSES:
        raise StatusError(
            "invalid initiative status '%s' (expected one of: %s)"
            % (status, ", ".join(sc.INITIATIVE_STATUSES)))
    path = _brief_path(root, slug)
    write_initiative_status(path, status)
    _initiative_autocommit(root, slug, path, status)
    print(status)
    return 0


# ---------------------------------------------------------------------------
# PRD status verb (shipd-prd prd-show-verb)
# ---------------------------------------------------------------------------

# The PRD header's mandatory tier line, matched exactly as the linter matches
# it (``spec_lint.PRD_TEMPLATE_LINE_RE``), with the trailing-space trimming
# this module's own :data:`STATUS_LINE_RE` applies.
PRD_TEMPLATE_LINE_RE = re.compile(r"^Template:\s*(.*?)\s*$")


def _read_text_or_empty(path):
    """A store file's text, or the empty string when it cannot be read — a
    malformed or unreadable PRD is a lint problem, never a listing crash."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def _prd_header_fields(text):
    """Return ``(status, template, initiative)`` from a PRD's header, each
    ``None`` when the header does not carry it.

    ``Status:`` and ``Template:`` are read from the first five non-blank lines
    — the same window :func:`spec_lint.lint_prd` validates over, so the report
    and the linter can never disagree about which lines are the header's —
    and ``Initiative:`` from the header metadata block
    (:func:`spec_common.parse_plan_metadata`). Nothing here validates: an
    unknown status or tier is reported verbatim and an absent one as ``None``,
    which the report renders ``?``."""
    status = template = None
    for line in [ln for ln in text.splitlines() if ln.strip()][:5]:
        m = STATUS_LINE_RE.match(line.strip())
        if m and status is None:
            status = m.group(1)
            continue
        m = PRD_TEMPLATE_LINE_RE.match(line.strip())
        if m and template is None:
            template = m.group(1)
    initiative = None
    for key, value in sc.parse_plan_metadata(text):
        if key == "Initiative":
            initiative = value
            break
    return (status or None, template or None, initiative or None)


def _prd_citing_epics(root, slug):
    """The epics citing this PRD as ``{"slug", "status"}`` rows sorted by slug
    (shipd-prd prd-show-verb) — the reverse of the epic header's ``PRD:`` link,
    which points only one way.

    The universe walked is :func:`candidate_roots` — the invocation root, then
    each ``.worktrees/<name>`` under it — with epics enumerated exactly where
    :func:`_related_candidate_artifacts` finds them, so an epic authored in a
    worktree cites from the main checkout too. An epic slug hosted by more than
    one candidate is counted once, the invocation root winning, matching every
    other read-side probe; a candidate whose configuration is unreadable is
    skipped silently. The lookup stops at that universe: like ``related``'s
    corpus it never spans declared project repos."""
    rows = []
    seen = set()
    for candidate in candidate_roots(root):
        try:
            epics_dir = os.path.join(sc.specs_dir(candidate), "epics")
        except sc.ConfigError:
            continue
        for eslug in _dir_names(epics_dir):
            path = os.path.join(epics_dir, eslug, "epic.md")
            if eslug in seen or not os.path.isfile(path):
                continue
            seen.add(eslug)
            cites = any(key == "PRD" and value == slug for key, value
                        in sc.parse_plan_metadata(_read_text_or_empty(path)))
            if cites:
                rows.append({
                    "slug": eslug,
                    "status": read_epic_status(candidate, eslug) or "?"})
    rows.sort(key=lambda row: row["slug"])
    return rows


def _prd_report_data(root, slug, path):
    """One PRD's report as a JSON-ready dict (shipd-prd prd-show-verb): its
    ``slug`` and ``status``, the ``template`` tier, the ``initiative`` it links
    (``None`` when it links none), the resolved ``path`` under the
    :func:`_related_path` convention, and the ``cited_by`` rows."""
    status, template, initiative = _prd_header_fields(
        _read_text_or_empty(path))
    return {
        "slug": slug,
        "status": status or "?",
        "template": template or "?",
        "initiative": initiative,
        "path": _related_path(root, path),
        "cited_by": _prd_citing_epics(root, slug),
    }


def _prd_report_lines(data):
    """One PRD's report as a list of lines, rendered from
    :func:`_prd_report_data`: the ``<slug>: <status>`` line, the ``Template:``
    tier, an ``Initiative:`` line only when the header carries one, the
    resolved ``path:``, and one ``cited-by: <epic> (<status>)`` line per citing
    epic — an explicit ``cited-by: none`` when no epic cites it, so an uncited
    PRD reads as a fact rather than as a missing line."""
    lines = ["%s: %s" % (data["slug"], data["status"]),
             "Template: %s" % data["template"]]
    if data["initiative"] is not None:
        lines.append("Initiative: %s" % data["initiative"])
    lines.append("path: %s" % data["path"])
    if not data["cited_by"]:
        lines.append("cited-by: none")
    for row in data["cited_by"]:
        lines.append("cited-by: %s (%s)" % (row["slug"], row["status"]))
    return lines


def _prd_roster_rows(root):
    """Every PRD across the workspace chain as ``{"slug", "status",
    "template"}`` rows sorted by slug.

    The chain is walked nearest member first and a slug is taken from the first
    member holding it, so the roster shadows exactly as
    :func:`spec_common.resolve_prd` resolves one slug. A chain member whose
    configuration is unreadable contributes nothing rather than raising."""
    rows = {}
    for ws_root in sc.workspace_chain(root):
        try:
            pdir = sc.prds_dir(ws_root)
        except sc.ConfigError:
            continue
        for slug in _dir_names(pdir):
            path = os.path.join(pdir, slug, "prd.md")
            if slug in rows or not os.path.isfile(path):
                continue
            status, template, _initiative = _prd_header_fields(
                _read_text_or_empty(path))
            rows[slug] = {"slug": slug, "status": status or "?",
                          "template": template or "?"}
    return [rows[slug] for slug in sorted(rows)]


def cmd_prd_show(root, slug=None, as_json=False):
    """Print a PRD's report, or — with no slug — the workspace chain's PRD
    roster (shipd-prd prd-show-verb). Read-only.

    Both forms need a discoverable workspace, resolved exactly as ``cat prd``
    resolves one, so no workspace is the same error there and here. A slug that
    resolves to no chain member is an error naming the expected ``prd.md`` path
    under the nearest workspace, while a chain holding no PRD at all is a
    report, not an error — an empty store is a legitimate state."""
    ws_root = _resolve_workspace(root)
    if slug is None:
        rows = _prd_roster_rows(root)
        lines = ["%s: %s (%s)" % (row["slug"], row["status"], row["template"])
                 for row in rows]
        if not rows:
            lines = ["no PRDs (%s)" % sc.prds_dir(ws_root)]
        return _emit(rows, lines, as_json)
    path = sc.resolve_prd(root, slug)
    if path is None:
        raise StatusError(
            "prd '%s' not found (%s)" % (slug, sc.prd_path(ws_root, slug)))
    data = _prd_report_data(root, slug, path)
    return _emit(data, _prd_report_lines(data), as_json)


# ---------------------------------------------------------------------------
# Workspace / project status verbs (spec-status workspace-status-verbs)
# ---------------------------------------------------------------------------


def _load_projects(ws_root):
    """Return the workspace registry's ``projects`` map (a dict), or ``{}`` when
    the registry is absent, unloadable, or declares no object ``projects`` map.
    Display must never crash on an invalid registry — validation lives in the
    linter (``--workspace``)."""
    try:
        registry = sc.load_workspace(ws_root)
    except sc.ConfigError:
        return {}
    projects = registry.get("projects")
    return projects if isinstance(projects, dict) else {}


def _repo_entry_data(ws_root, repo):
    """One repo registry entry as a JSON-ready dict — its ``path``, whether it
    is ``present`` (a directory on this machine; absence is never an error),
    its declared clone ``url`` (``None`` when it declares none), and — only
    where the machine-local member map relocates it (shipd-workspace
    workspace-member-map) — the resolved ``mapped`` destination — or ``None``
    when the entry declares no path at all. Presence is probed at the
    destination :func:`spec_common.member_dest` resolves, so a mapped member
    reports on the checkout it really lives in. Paths are read uniformly from
    string and object entry shapes via ``repo_entry_path``. A malformed member
    map raises :class:`spec_common.ConfigError` naming the file, failing the
    consuming verb."""
    path = sc.repo_entry_path(repo)
    if path is None:
        return None
    url = repo.get("url") if isinstance(repo, dict) else None
    dest = sc.member_dest(ws_root, path)
    record = {
        "path": path,
        "present": os.path.isdir(dest),
        "url": url if url else None,
    }
    if path in sc.load_repo_map(ws_root):
        record["mapped"] = dest
    return record


def _repo_display(entry):
    """Annotate a :func:`_repo_entry_data` record for display: ``(absent)``
    when its destination is not a directory on this machine, ``[url]`` when the
    entry carries a clone URL, and ``[mapped -> <path>]`` when the member map
    relocates it (all display-only)."""
    text = entry["path"] if entry["present"] \
        else "%s (absent)" % entry["path"]
    if entry["url"]:
        text = "%s [url]" % text
    if entry.get("mapped"):
        text = "%s [mapped -> %s]" % (text, entry["mapped"])
    return text


def _project_repo_entries(ws_root, entry):
    """Yield the :func:`_repo_entry_data` records of one project registry
    entry, skipping malformed entries defensively."""
    repos = entry.get("repos") if isinstance(entry, dict) else None
    if not isinstance(repos, list):
        return
    for repo in repos:
        record = _repo_entry_data(ws_root, repo)
        if record is not None:
            yield record


def _project_repo_lines(ws_root, entry):
    """Yield the annotated repo display lines of one project registry entry."""
    for record in _project_repo_entries(ws_root, entry):
        yield _repo_display(record)


def _context_path(ws_root, slug):
    return sc.project_context_path(ws_root, slug)


def _iter_initiatives(ws_root):
    """Yield ``(slug, status, project)`` for each brief under
    ``<ws_root>/<content-dir>/initiatives/<slug>/brief.md``, in sorted slug
    order. ``project`` is the brief's ``Project:`` scope (or ``None`` when
    unscoped)."""
    idir = sc.initiatives_dir(ws_root)
    if not os.path.isdir(idir):
        return
    for slug in sorted(os.listdir(idir)):
        path = sc.initiative_brief_path(ws_root, slug)
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        status = read_initiative_status(path) or "?"
        project = None
        for key, value in sc.parse_plan_metadata(text):
            if key == "Project":
                project = value
                break
        yield slug, status, project


def _unknown_map_keys(ws_root, project_rows):
    """The machine-local member map's keys matching no declared member path, in
    map order (shipd-workspace workspace-member-map), read off the report's
    already-built ``project_rows``. A stale entry is a note, never an error — it
    must not brick the workspace verbs."""
    declared = {repo["path"] for row in project_rows for repo in row["repos"]}
    return [key for key in sc.load_repo_map(ws_root) if key not in declared]


def _workspace_show_data(root):
    """The ``workspace-show`` report as a JSON-ready dict (spec-status
    workspace-status-verbs, json-output): the resolved ``workspace`` root, the
    declared ``focus`` project (``None`` when undeclared), each declared
    ``project`` in slug order with its repo records and ``context`` presence,
    each ``initiative`` in slug order with its status and ``Project:`` scope,
    the member-map keys matching no declared member path
    (``unknown_map_keys``), and whether this repository falls under the implicit
    default project. The
    registry (projects, focus, repos, context) resolves from the workspace
    chain's ``registry_root`` — the nearest chain member declaring ``projects``,
    falling back to the workspace root when none does (shipd-workspace
    workspace-chain-facilities) — and ``registry`` names that root's own path
    when it differs from the workspace root, so the provenance is inspectable.
    An unloadable registry displays as an empty one — validation lives in the
    linter (``--workspace``)."""
    ws_root = _resolve_workspace(root)
    reg_root = sc.registry_root(root) or ws_root
    try:
        registry = sc.load_workspace(reg_root)
    except sc.ConfigError:
        registry = {}
    focus = registry.get("focus")
    projects = _load_projects(reg_root)
    project_rows = [
        {"slug": slug,
         "repos": list(_project_repo_entries(reg_root, projects[slug])),
         "context": os.path.isfile(_context_path(reg_root, slug))}
        for slug in sorted(projects)]
    return {
        "workspace": ws_root,
        "registry": reg_root if reg_root != ws_root else None,
        "focus": focus if isinstance(focus, str) and focus else None,
        "projects": project_rows,
        "initiatives": [
            {"slug": slug, "status": status, "project": project}
            for slug, status, project in _iter_initiatives(ws_root)],
        "unknown_map_keys": _unknown_map_keys(reg_root, project_rows),
        "implicit_default_project": sc.project_of(reg_root, root) is None,
    }


def _workspace_show_lines(data):
    """The ``workspace-show`` text report, rendered from
    :func:`_workspace_show_data`."""
    lines = ["workspace: %s" % data["workspace"]]
    if data["registry"]:
        lines.append("registry: %s" % data["registry"])
    if data["focus"]:
        lines.append("focus: %s" % data["focus"])
    for project in data["projects"]:
        lines.append("project %s:" % project["slug"])
        for repo in project["repos"]:
            lines.append("  repo: %s" % _repo_display(repo))
        lines.append("  context: %s" % ("yes" if project["context"] else "no"))
    if data["initiatives"]:
        lines.append("initiatives:")
        for initiative in data["initiatives"]:
            scope = ("Project: %s" % initiative["project"]
                     if initiative["project"] else "unscoped")
            lines.append("  %s: %s (%s)"
                         % (initiative["slug"], initiative["status"], scope))
    for key in data.get("unknown_map_keys", ()):
        lines.append(
            "note: member map key '%s' matches no declared member path (%s)"
            % (key, sc.REPO_MAP_FILENAME))
    if data["implicit_default_project"]:
        lines.append(
            "(this repository falls under the implicit default project)")
    return lines


def cmd_workspace_show(root, as_json=False):
    data = _workspace_show_data(root)
    return _emit(data, _workspace_show_lines(data), as_json)


def cmd_workspace_init(path, git=False, nested=False):
    """Initialize a workspace at ``path`` through the engine and print the
    created root (spec-status workspace-init-verb). Unlike the other workspace
    verbs, this does NOT resolve a workspace from ``--root`` — it runs precisely
    when none is discoverable. When ``git`` is set, requests the engine's git
    option (git-init when the target is not already inside a work tree, plus the
    seeded member-repos ``.gitignore`` block). When ``nested`` is set, requests
    the engine's nested option, permitting creation beneath an enclosing
    workspace and additionally printing the enclosing root it nests under. A
    refusal or error (an existing workspace already discoverable from the
    target without ``nested``, a target that itself already declares
    ``workspace``, or a missing target directory) surfaces as a
    :class:`StatusError`, exiting non-zero.

    Where the layered configuration declares ``workspaces_root`` (shipd-config
    workspaces-root-key), the engine's mandated-root behavior is inherited
    unchanged: a bare name resolves into the declared root and that resolved
    path is what gets printed, while a refused target — an explicit path
    outside the declared root, or a bare name whose declared root is missing —
    surfaces as the engine's error naming ``workspaces_root``."""
    try:
        result = sc.init_workspace(path, git=git, nested=nested)
    except config_registry.ConfigWriteError:
        raise
    except sc.ConfigError as exc:
        raise StatusError(str(exc))
    if nested:
        created, enclosing = result
        print(created)
        if enclosing is not None:
            print(enclosing)
    else:
        print(result)
    return 0


def cmd_workspace_team(root):
    """Run the interactive ``workspace-team`` wizard against the
    discoverable base workspace (shipd-workspace workspace-team-wizard) —
    the engine's front door for ``workspace_tui.run``, building the nested
    team layout beneath an existing base.

    Unlike ``cmd_workspace_init``, this verb never creates the base itself:
    when no workspace is discoverable from ``root``, it raises
    :class:`StatusError` naming ``workspace-init`` (``shipd workspace init``)
    as the remedy, writing nothing. ``workspace_tui`` is imported lazily —
    it imports this module for the engine-owned writers its executors call,
    so importing it at module scope here would be a cycle."""
    ws_root = sc.find_workspace_root(root)
    if ws_root is None:
        raise StatusError(
            "no workspace found from %s; run `workspace-init` (or `shipd "
            "workspace init`) to create one before building a nested team "
            "layout beneath it" % root)
    import workspace_tui
    return workspace_tui.run(ws_root)


def cmd_project_show(root, slug):
    """Print one declared project's repos, context presence, and scoped
    initiatives (spec-status workspace-status-verbs). The registry resolves
    from the workspace chain's ``registry_root`` (shipd-workspace
    workspace-chain-facilities) exactly as ``workspace-show`` does, so a
    project declared only in an enclosing workspace still resolves here."""
    ws_root = _resolve_workspace(root)
    reg_root = sc.registry_root(root) or ws_root
    projects = _load_projects(reg_root)
    if slug not in projects:
        declared = ", ".join(sorted(projects)) or "(none)"
        raise StatusError(
            "unknown project '%s' (declared slugs: %s)" % (slug, declared))
    print("project %s:" % slug)
    for line in _project_repo_lines(reg_root, projects[slug]):
        print("  repo: %s" % line)
    ctx_path = _context_path(reg_root, slug)
    if os.path.isfile(ctx_path):
        with open(ctx_path, encoding="utf-8") as fh:
            first = fh.readline().strip()
        print("  context: yes (%s)" % first if first else "  context: yes")
    else:
        print("  context: no")
    scoped = [(s, st) for s, st, project in _iter_initiatives(ws_root)
              if project == slug]
    if scoped:
        print("initiatives:")
        for s, st in scoped:
            print("  %s: %s" % (s, st))
    return 0


def _render_member_block(record):
    """Print one member record as an indented keyed block (spec-status
    workspace-sync-verb)."""
    print("member: %s" % record["member"])
    print("  path: %s" % record["path"])
    print("  state: %s" % record["state"])
    print("  action: %s" % record["action"])
    for key in ("mapped", "source", "url", "branch", "command", "drift",
                "reason"):
        if key in record:
            print("  %s: %s" % (key, record[key]))


def cmd_workspace_sync(root, as_json=False, write_gitignore=False):
    """Print the workspace's materialization plan and, with
    ``--write-gitignore``, reconcile the marked member-repos block (spec-status
    workspace-sync-verb).

    Resolves the workspace from ``root`` (erroring when none is discoverable),
    loads and validates its registry (exiting non-zero and printing the findings
    when it fails ``validate_workspace``), then computes the engine's plan from
    the resolved layered configuration. A computed plan exits zero regardless of
    drift or unmaterializable members. Renders one keyed block per member
    followed by a ``gitignore:`` section, or — with ``--json`` — one JSON object
    per record carrying a ``kind`` field. Without ``--write-gitignore`` it writes
    nothing; with it, it additionally rewrites only the marked member-repos block
    to match the manifest's member paths. A malformed ``clone_sources`` value
    surfaces as a :class:`StatusError` naming the key."""
    ws_root = _resolve_workspace(root)
    try:
        registry = sc.load_workspace(ws_root)
    except sc.ConfigError as exc:
        raise StatusError(str(exc))
    errors = sc.validate_workspace(registry)
    if errors:
        raise StatusError(
            "workspace registry is invalid:\n" + "\n".join(errors))
    config, _prov = sc.resolve_config(ws_root)
    try:
        records = sc.plan_workspace_sync(ws_root, config)
    except sc.ConfigError as exc:
        raise StatusError(str(exc))

    if as_json:
        for record in records:
            print(json.dumps(record))
    else:
        gitignore = None
        for record in records:
            if record.get("kind") == "gitignore":
                gitignore = record
                continue
            _render_member_block(record)
        print("gitignore:")
        missing = gitignore["missing"] if gitignore else []
        stale = gitignore["stale"] if gitignore else []
        print("  missing: %s" % (", ".join(missing) if missing else "(none)"))
        print("  stale: %s" % (", ".join(stale) if stale else "(none)"))

    if write_gitignore:
        member_paths = [r["path"] for r in records if r.get("kind") == "member"]
        sc.write_members_gitignore_block(ws_root, member_paths)
    return 0


def _declared_member_paths(ws_root):
    """The manifest's declared member paths in registry order (deduplicated),
    read from the workspace root's own registry — exactly the members
    :func:`spec_common.plan_workspace_sync` plans for, so the map verb and the
    sync plan can never disagree about what is declared."""
    try:
        registry = sc.load_workspace(ws_root)
    except sc.ConfigError as exc:
        raise StatusError(str(exc))
    paths = []
    projects = registry.get("projects")
    if isinstance(projects, dict):
        for entry in projects.values():
            repos = entry.get("repos") if isinstance(entry, dict) else None
            if not isinstance(repos, list):
                continue
            for repo in repos:
                path = sc.repo_entry_path(repo)
                if path is not None and path not in paths:
                    paths.append(path)
    return paths


def _map_entry_line(ws_root, path, value):
    """One ``workspace-map`` listing line: the stored value verbatim plus the
    absolute destination :func:`spec_common.member_dest` resolves it to."""
    return "%s -> %s (%s)" % (path, value, sc.member_dest(ws_root, path))


def cmd_workspace_map(root, member=None, local=None, remove=False):
    """List, set, or remove entries of the machine-local member map
    (shipd-workspace workspace-map-verbs) — the engine-owned writer, so the map
    file is never hand-authored.

    Resolves the workspace from ``root`` (the standard no-workspace error
    otherwise) and reads/writes ``<ws_root>/.shipd-workspace.local.json``. The
    bare form lists each entry as ``<member-path> -> <value> (<resolved>)``
    followed by the unknown-key note ``workspace-show`` already prints for a
    key matching no declared member path. ``set`` requires ``member`` to be a
    declared manifest member path — erroring and writing nothing otherwise,
    naming the declared paths — stores ``local`` verbatim (``~`` and relative
    forms resolve at read time, so what the user typed is what the file says),
    and ensures the workspace root's ``.gitignore`` carries the map filename
    outside the marked member block. A target that does not exist or is not a
    git work tree is a stderr warning, never a refusal: pre-declaring a
    checkout you are about to move into place is legitimate. ``remove`` deletes
    the entry, erroring when none exists, and leaves the gitignore line alone.
    A malformed map file fails every form with the load's own error, never
    repaired."""
    ws_root = _resolve_workspace(root)
    try:
        repos = sc.load_repo_map(ws_root)
    except sc.ConfigError as exc:
        raise StatusError(str(exc))

    if member is None:
        declared = _declared_member_paths(ws_root)
        if not repos:
            print("(no entries)")
        for path, value in repos.items():
            print(_map_entry_line(ws_root, path, value))
        for path in repos:
            if path not in declared:
                print("note: member map key '%s' matches no declared member "
                      "path (%s)" % (path, sc.REPO_MAP_FILENAME))
        return 0

    if remove:
        if member not in repos:
            held = ", ".join(repos) or "(none)"
            raise StatusError(
                "no member map entry for '%s' (mapped member paths: %s)"
                % (member, held))
        del repos[member]
        sc.save_repo_map(ws_root, repos)
        print("removed %s" % member)
        return 0

    declared = _declared_member_paths(ws_root)
    if member not in declared:
        raise StatusError(
            "'%s' is not a declared member path (declared: %s)"
            % (member, ", ".join(declared) or "(none)"))
    repos[member] = local
    sc.save_repo_map(ws_root, repos)
    sc.ensure_gitignore_line(ws_root, sc.REPO_MAP_FILENAME)
    dest = sc.member_dest(ws_root, member)
    if not os.path.isdir(dest):
        sys.stderr.write(
            "warning: target does not exist: %s\n" % dest)
    elif not sc.inside_git_work_tree(dest):
        sys.stderr.write(
            "warning: target is not a git work tree: %s\n" % dest)
    print(_map_entry_line(ws_root, member, local))
    return 0


def _source_entry_line(ws_root, value):
    """One ``workspace-sources`` listing line: the stored value verbatim plus
    the absolute directory :func:`spec_common.local_clone_source_dirs` resolves
    it to."""
    resolved = os.path.normpath(
        os.path.join(ws_root, os.path.expanduser(value)))
    return "%s (%s)" % (value, resolved)


def cmd_workspace_sources(root, directory=None, remove=False):
    """List, add, or remove entries of the map file's ``clone_sources`` array
    (shipd-workspace workspace-sources-verbs) — the engine-owned writer beside
    ``workspace-map``, so the key is never hand-authored.

    Resolves the workspace from ``root`` (the standard no-workspace error
    otherwise) and reads/writes ``<ws_root>/.shipd-workspace.local.json``. The
    bare form lists each entry as ``<value> (<resolved absolute>)``. ``add``
    stores ``directory`` verbatim (``~`` and relative forms resolve at read
    time, so what the user typed is what the file says), exits zero without
    duplicating when the directory is already stored under any spelling, and
    ensures the workspace root's ``.gitignore`` carries the map filename
    outside the marked member block. A directory that does not exist is a
    stderr warning, never a refusal: naming a checkout folder you are about to
    populate is legitimate. ``remove`` deletes the one entry matching verbatim
    or by resolved directory, erroring when none matches. A malformed map file
    fails every form with the load's own error, never repaired."""
    ws_root = _resolve_workspace(root)
    try:
        sources = sc.load_local_clone_sources(ws_root)
    except sc.ConfigError as exc:
        raise StatusError(str(exc))

    if directory is None:
        if not sources:
            print("(no entries)")
        for value in sources:
            print(_source_entry_line(ws_root, value))
        return 0

    def resolve(value):
        return os.path.normpath(
            os.path.join(ws_root, os.path.expanduser(value)))

    target = resolve(directory)

    if remove:
        matches = [i for i, value in enumerate(sources)
                   if value == directory or resolve(value) == target]
        if not matches:
            held = ", ".join(sources) or "(none)"
            raise StatusError(
                "no clone source entry for '%s' (stored sources: %s)"
                % (directory, held))
        del sources[matches[0]]
        sc.save_local_clone_sources(ws_root, sources)
        print("removed %s" % directory)
        return 0

    if any(value == directory or resolve(value) == target
           for value in sources):
        print(_source_entry_line(ws_root, directory))
        return 0
    sources.append(directory)
    sc.save_local_clone_sources(ws_root, sources)
    sc.ensure_gitignore_line(ws_root, sc.REPO_MAP_FILENAME)
    if not os.path.isdir(target):
        sys.stderr.write("warning: directory does not exist: %s\n" % target)
    print(_source_entry_line(ws_root, directory))
    return 0


def _load_workspace_config(ws_root):
    """Load the raw top-level JSON object of ``<ws_root>/.shipd-config.json``,
    verifying it declares a ``workspace`` object (spec-status
    workspace-project-verbs). Returns ``(data, path)``. Unlike
    :func:`spec_common.load_workspace`, this returns the *whole* file so a
    writer can preserve every key beside ``workspace`` — including keys
    inside ``workspace`` itself, such as ``focus``."""
    path = os.path.join(ws_root, sc.CONFIG_FILENAME)
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        raise StatusError("%s is not valid JSON: %s" % (path, exc))
    if not isinstance(data, dict) or not isinstance(
            data.get("workspace"), dict):
        raise StatusError("%s must declare a `workspace` object" % path)
    return data, path


def _project_listing_line(slug, path, url):
    """One ``workspace-project`` listing line: ``<project>: <path>``, with
    the declared clone url appended when present (spec-status
    workspace-project-verbs)."""
    line = "%s: %s" % (slug, path)
    return "%s %s" % (line, url) if url else line


def cmd_workspace_project(root, action=None, project=None, path=None,
                           url=None, branch=None, remove_repo=None):
    """List, add to, or remove from the workspace registry's ``projects`` map
    at the resolved workspace root's ``.shipd-config.json`` (shipd-workspace
    workspace-project-verbs) — the engine-owned writer, so the registry is
    never hand-authored.

    With no ``action`` (or ``action="list"``), lists each declared project
    followed by its repo entries as ``<project>: <path> [<url>]``, printing
    ``(no projects)`` when the registry declares none. ``add`` appends a repo
    entry under ``project`` (creating the project when absent): a plain path
    string when neither ``url`` nor ``branch`` is given, else an object
    carrying ``path`` plus whichever of ``url``/``branch`` was given, stored
    verbatim. ``remove`` deletes the whole ``project``, or — with
    ``remove_repo`` — only the repo entry at that path, deleting the project
    when its last entry goes.

    Every write validates the resulting registry with
    :func:`spec_common.validate_workspace` first; when it reports errors, the
    verb raises :class:`StatusError` with its findings and writes nothing.
    Every write preserves every other top-level config key and every other
    ``workspace`` key. The verb never reaches the network and never creates
    or materializes a directory."""
    ws_root = _resolve_workspace(root)
    data, cfg_path = _load_workspace_config(ws_root)
    registry = data["workspace"]
    projects = registry.get("projects")
    if not isinstance(projects, dict):
        projects = {}

    if action is None or action == "list":
        if not projects:
            print("(no projects)")
        for slug in sorted(projects):
            entry = projects[slug]
            repos = entry.get("repos") if isinstance(entry, dict) else None
            if not isinstance(repos, list):
                continue
            for repo in repos:
                repo_path = sc.repo_entry_path(repo)
                if repo_path is None:
                    continue
                repo_url = repo.get("url") if isinstance(repo, dict) else None
                print(_project_listing_line(slug, repo_path, repo_url))
        return 0

    def _write(new_projects):
        registry["projects"] = new_projects
        errors = sc.validate_workspace(registry)
        if errors:
            raise StatusError(
                "workspace registry is invalid:\n" + "\n".join(errors))
        try:
            config_registry.write_layer(cfg_path, data, ws_root)
        except config_registry.ConfigWriteError:
            raise
        except sc.ConfigError as exc:
            raise StatusError(str(exc))

    if action == "add":
        entry = projects.get(project)
        if not isinstance(entry, dict):
            entry = {}
        repos = entry.get("repos")
        if not isinstance(repos, list):
            repos = []
        if url or branch:
            repo_entry = {"path": path}
            if url:
                repo_entry["url"] = url
            if branch:
                repo_entry["branch"] = branch
        else:
            repo_entry = path
        repos.append(repo_entry)
        entry["repos"] = repos
        projects[project] = entry
        _write(projects)
        print(_project_listing_line(project, path, url))
        return 0

    if action == "remove":
        if project not in projects:
            declared = ", ".join(sorted(projects)) or "(none)"
            raise StatusError(
                "unknown project '%s' (declared projects: %s)"
                % (project, declared))
        entry = projects[project]
        if remove_repo is not None:
            repos = entry.get("repos") if isinstance(entry, dict) else None
            repos = repos if isinstance(repos, list) else []
            match_idx = None
            for i, repo in enumerate(repos):
                if sc.repo_entry_path(repo) == remove_repo:
                    match_idx = i
                    break
            if match_idx is None:
                declared_paths = ", ".join(
                    p for p in (sc.repo_entry_path(r) for r in repos)
                    if p) or "(none)"
                raise StatusError(
                    "no repo '%s' under project '%s' (declared paths: %s)"
                    % (remove_repo, project, declared_paths))
            del repos[match_idx]
            if repos:
                entry["repos"] = repos
                projects[project] = entry
            else:
                del projects[project]
        else:
            del projects[project]
        _write(projects)
        if remove_repo is not None:
            print("removed %s from %s" % (remove_repo, project))
        else:
            print("removed %s" % project)
        return 0

    raise StatusError("unknown workspace-project action '%s'" % action)


# ---------------------------------------------------------------------------
# Wiki status verbs (spec-status wiki-status-verbs)
# ---------------------------------------------------------------------------

WIKI_SCHEMA_SEED = """# Wiki schema

The workspace knowledge store. Conventions (enforced by `spec_lint.py --wiki`):

- **Pages** live at `wiki/<slug>.md` with kebab-case slugs. The slugs `index`,
  `log`, `queue`, `schema`, and `sources` are reserved.
- **Wikilinks** `[[slug]]` in a page or in `index.md` (outside fenced code
  blocks) must resolve to an existing page.
- **Index** — `index.md` catalogs every page as `- [[slug]] — <summary>`; the
  entry set and the page set must match exactly.
- **Log** — `log.md` records append-only entries as level-2 headers
  `## [YYYY-MM-DD] <op> | <subject>`.
- **Queue** — `queue.md` holds pending questions as `## q-<slug>` blocks, each
  with non-empty `- Asked:`, `- Question:`, `- Options:`, `- Recommendation:`,
  and `- Answer:` lines (`Answer: pending` until answered).
- **Sources** under `sources/` are immutable: add-only, never overwritten.
"""


def _write_text(path, text):
    """Write ``text`` to ``path``, creating parent directories as needed."""
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def _scaffold_wiki_store(wiki):
    """Seed the wiki store layout at ``wiki`` (spec-status wiki-status-verbs):
    ``schema.md`` with the grammar conventions, an empty ``index.md`` and
    ``queue.md``, a first dated ``log.md`` entry, and empty ``sources/`` and
    ``wiki/`` directories. Shared by ``wiki-init`` and every write verb that
    scaffolds the nearest workspace's store on demand (``wiki-queue-add``,
    ``wiki-queue-answer``, ``wiki-queue-discard``) rather than erroring when it
    does not yet exist."""
    os.makedirs(os.path.join(wiki, "wiki"))
    os.makedirs(os.path.join(wiki, "sources"))
    today = datetime.date.today().isoformat()
    _write_text(os.path.join(wiki, "schema.md"), WIKI_SCHEMA_SEED)
    _write_text(os.path.join(wiki, "index.md"), "# Index\n")
    _write_text(os.path.join(wiki, "queue.md"), "# Queue\n")
    _write_text(
        os.path.join(wiki, "log.md"),
        "# Log\n\n## [%s] wiki-init | initialized the wiki store\n\n"
        "Seeded the empty store layout.\n" % today)


def cmd_wiki_init(root, personal=False):
    """Scaffold the wiki store layout (spec-status wiki-status-verbs). Resolves
    the workspace store by default, or the personal memory store under
    ``personal``; refuses when the wiki directory already exists (mirroring
    ``init_workspace``'s refuse-to-nest guard). Seeds ``schema.md`` with the
    grammar conventions, an empty ``index.md`` and ``queue.md``, a first dated
    ``log.md`` entry, and empty ``sources/`` and ``wiki/`` directories, then
    prints the created store root."""
    wiki = _wiki_store(root, personal)
    if os.path.exists(wiki):
        raise StatusError(
            "wiki store already exists at %s; refusing to overwrite" % wiki)
    _scaffold_wiki_store(wiki)
    print(wiki)
    return 0


def _wiki_show_data(root, personal=False, bodies=False):
    """The resolved wiki store's full state as a JSON-ready dict (spec-status
    wiki-status-verbs, json-output), plus the raw last ``log.md`` header line
    the text report echoes verbatim. Returns ``(doc, last_log)``.

    ``bodies`` requests the page-body read, which is JSON-only: with it unset
    each ``pages`` entry carries ``slug`` and ``summary`` alone and no page
    file is opened at all. Only the JSON mode sets it, and only that mode
    serializes the document, so an emitted document always carries ``body``.

    ``doc`` carries ``store`` (the store path), ``present``/``fallback``/
    ``personal`` naming the resolution, ``chain`` (the inherited chain stores,
    nearest first — empty for a personal or single-member resolution),
    ``base`` (``None``, else the resolved ``wiki_base`` store's ``path`` and
    ``present``), ``pages`` (sorted by slug, each with its ``index.md``
    ``summary`` or ``None`` and, under ``bodies``, its raw markdown ``body``
    decoded as UTF-8 with U+FFFD replacement), ``coverage`` (the
    sorted ``unindexed`` and ``orphaned`` slugs), ``queue`` (the ``queue.md``
    blocks in document order, each with its ``id`` and present ``fields``),
    and ``log`` (the ``log.md`` entries in document order, each with ``date``,
    ``op``, and ``subject``). Counts the text report prints — pages, pending
    questions — are derivable from it and are not duplicated.

    Resolution and its errors live here, ahead of either rendering, so both
    modes inherit them unchanged: the personal store resolves by fixed path
    and errors when absent; the workspace store may be absent while an
    enclosing chain member's is not (reported ``present`` false rather than
    erroring), and errors only when no chain member holds a store at all;
    where no workspace is discoverable and the repo's content directory
    exists, the store is the repo-local fallback (shipd-wiki
    wiki-store-layout). A malformed ``wiki_base`` surfaces as a ConfigError →
    the verb's error exit."""
    if personal:
        wiki = _wiki_store(root, personal)
        anchor, is_fallback = None, False
    else:
        anchor, is_fallback = _resolve_wiki_anchor(root)
        wiki = sc.wiki_dir(anchor)
    chain_stores = [] if personal else sc.resolve_wiki_stores(root)
    present = os.path.isdir(wiki)
    if not present and (personal or not chain_stores):
        raise StatusError("no wiki store at %s (run `wiki-init`)" % wiki)

    # The chain's remaining (inherited) stores, nearest first — every chain
    # store that is not this store itself (shipd-wiki wiki-store-layout). A
    # personal store participates in no chain, so its chain is always empty.
    inherited = [s for s in chain_stores
                 if os.path.realpath(s) != os.path.realpath(wiki)]

    # The layered `wiki_base` store, if declared (shipd-config wiki-base-key).
    # `wiki_base_dir` itself treats a base resolving to any workspace-chain
    # member's store directory — or, under a fallback resolution, the fallback
    # store's own directory — as undeclared, so running inside the base
    # workspace itself (or an enclosing one) never double-layers. The personal
    # store participates in no base layering, so its base is always None.
    base = None if personal else sc.wiki_base_dir(anchor)
    base_doc = (None if base is None
                else {"path": base, "present": os.path.isdir(base)})

    pages_dir = os.path.join(wiki, "wiki")
    page_slugs = set()
    if os.path.isdir(pages_dir):
        for fname in os.listdir(pages_dir):
            if fname.endswith(".md") and os.path.isfile(
                    os.path.join(pages_dir, fname)):
                page_slugs.add(fname[:-3])

    index_path = os.path.join(wiki, "index.md")
    summaries = {}
    if os.path.isfile(index_path):
        with open(index_path, encoding="utf-8") as fh:
            for slug, summary in sc.parse_index_entries(fh.read()):
                summaries[slug] = summary
    entry_slugs = set(summaries)

    # Page bodies are a JSON-only read. The pre-flag text report never opened
    # a page file, and it must not start: a store's own unhealth — a page
    # holding non-UTF-8 bytes, or one the process cannot read — would turn the
    # health report that exists to surface such trouble into a crash. So the
    # text pass collects slugs alone, and only the JSON pass reads bodies,
    # decoding with U+FFFD replacement so one undecodable page cannot fail the
    # whole store read.
    pages = []
    for slug in sorted(page_slugs):
        page = {"slug": slug, "summary": summaries.get(slug)}
        if bodies:
            page_path = os.path.join(pages_dir, slug + ".md")
            try:
                with open(page_path, encoding="utf-8", errors="replace") as fh:
                    page["body"] = fh.read()
            except OSError as exc:
                raise StatusError(
                    "cannot read wiki page %s: %s"
                    % (page_path, exc.strerror or exc))
        pages.append(page)

    queue_path = os.path.join(wiki, "queue.md")
    queue = []
    if os.path.isfile(queue_path):
        with open(queue_path, encoding="utf-8") as fh:
            for qid, fields in sc.parse_queue_blocks(fh.read()):
                queue.append({"id": qid, "fields": dict(fields)})

    log_path = os.path.join(wiki, "log.md")
    log, last_log = [], None
    if os.path.isfile(log_path):
        with open(log_path, encoding="utf-8") as fh:
            for line in fh.read().splitlines():
                m = sc.WIKI_LOG_HEADER_RE.match(line)
                if m:
                    log.append({"date": m.group(1), "op": m.group(2),
                                "subject": m.group(3)})
                    last_log = line.strip()

    doc = {
        "store": wiki,
        "present": present,
        "fallback": is_fallback,
        "fingerprint": sc.wiki_fingerprint(wiki),
        "personal": personal,
        "chain": inherited,
        "base": base_doc,
        "pages": pages,
        "coverage": {"unindexed": sorted(page_slugs - entry_slugs),
                     "orphaned": sorted(entry_slugs - page_slugs)},
        "queue": queue,
        "log": log,
    }
    return doc, last_log


def _wiki_show_lines(doc, last_log):
    """The ``wiki-show`` text report's lines, rendered from the same document
    the ``--json`` mode prints (spec-status json-output): the store root with
    its ``(absent)`` and ``(repo-local fallback)`` markers, the ``chain:`` and
    ``base:`` lines, the page count, index-coverage health, the
    pending-question count, and the last log entry echoed verbatim."""
    marker = " (repo-local fallback)" if doc["fallback"] else ""
    absent = "" if doc["present"] else " (absent)"
    lines = ["wiki: %s%s%s" % (doc["store"], absent, marker)]
    lines.append("chain: %s"
                 % (", ".join(doc["chain"]) if doc["chain"] else "none"))
    base = doc["base"]
    if base is None:
        lines.append("base: none")
    else:
        lines.append("base: %s (%s)"
                     % (base["path"], "present" if base["present"]
                        else "absent"))
    lines.append("pages: %d" % len(doc["pages"]))
    coverage = doc["coverage"]
    if not coverage["unindexed"] and not coverage["orphaned"]:
        lines.append("coverage: ok")
    else:
        lines.append("coverage: %d unindexed page(s), %d orphaned entry(ies)"
                     % (len(coverage["unindexed"]),
                        len(coverage["orphaned"])))
    pending = sum(1 for block in doc["queue"]
                  if block["fields"].get("Answer", "").strip() == "pending")
    lines.append("pending questions: %d" % pending)
    lines.append("last log: %s" % (last_log if last_log else "(none)"))
    return lines


def cmd_wiki_show(root, personal=False, as_json=False):
    """Report the wiki store's state (spec-status wiki-status-verbs): the text
    health report by default — the store root, a ``chain:`` line naming the
    inherited chain stores that exist (nearest first, or ``chain: none``), a
    ``base:`` line reporting the resolved ``wiki_base`` store, the page count,
    index-coverage health, the pending-question count, and the last log entry
    — or, under ``as_json``, one JSON document describing the store's full
    content (page bodies, index summaries, queue fields, log entries) so a
    consumer never parses the store's markdown itself. Both modes read the
    store once, through :func:`_wiki_show_data`, so they can never disagree
    and the resolution errors are shared rather than duplicated. Page bodies
    are the one read the modes do not share: only the JSON document carries
    them, so the health report stays readable for a store holding a page this
    process cannot read or decode."""
    doc, last_log = _wiki_show_data(root, personal, bodies=as_json)
    return _emit(doc, _wiki_show_lines(doc, last_log), as_json)


def _validate_queue_text(text):
    """Return a list of error strings for a ``queue.md`` body, using the
    spec_common queue parser: every ``## q-<slug>`` block must be unique and
    carry all five non-empty fields. Empty when the queue is valid."""
    errors = []
    seen = set()
    for qid, fields in sc.parse_queue_blocks(text):
        if qid in seen:
            errors.append("duplicate block '%s'" % qid)
        seen.add(qid)
        for field in sc.WIKI_QUEUE_FIELDS:
            if field not in fields:
                errors.append("block '%s' is missing the `- %s:` field"
                              % (qid, field))
            elif fields[field].strip() == "":
                errors.append("block '%s' has an empty `- %s:` field"
                              % (qid, field))
    return errors


def cmd_wiki_queue_add(root, slug, question, options, recommendation, origin):
    """Append a pending-question block to the wiki queue (spec-status
    wiki-status-verbs, shipd-wiki wiki-question-queue, wiki-store-layout).
    Builds a ``## q-<slug>`` block carrying the given
    ``--question``/``--options``/``--recommendation``, an
    ``Asked: <today> [origin]`` line, and ``Answer: pending``; appends it to
    ``queue.md`` and re-validates the resulting queue with the spec_common
    parser. A duplicate slug or an invalid result restores the prior
    ``queue.md`` and exits non-zero. Every write targets the *nearest*
    workspace's store alone — never an inherited chain member's — scaffolding
    that store's layout on demand when it does not yet exist, rather than
    erroring."""
    if not sc.KEBAB_RE.match(slug):
        raise StatusError("queue slug '%s' is not a kebab-case slug" % slug)
    ws_root, is_fallback = _resolve_wiki_anchor(root)
    wiki = sc.wiki_dir(ws_root)
    queue_path = os.path.join(wiki, "queue.md")
    if not os.path.isfile(queue_path):
        _scaffold_wiki_store(wiki)
    with open(queue_path, encoding="utf-8") as fh:
        before = fh.read()

    qid = "q-%s" % slug
    existing = {q for q, _f in sc.parse_queue_blocks(before)}
    if qid in existing:
        # Duplicate: never write, so queue.md stays byte-identical.
        raise StatusError("queue already has a block '%s'" % qid)

    asked = datetime.date.today().isoformat()
    if origin:
        asked = "%s %s" % (asked, origin)
    block = (
        "## %s\n"
        "- Asked: %s\n"
        "- Question: %s\n"
        "- Options: %s\n"
        "- Recommendation: %s\n"
        "- Answer: pending\n"
        % (qid, asked, question, options, recommendation))
    new_text = before.rstrip("\n") + "\n\n" + block
    _write_text(queue_path, new_text)

    errors = _validate_queue_text(new_text)
    if errors:
        _write_text(queue_path, before)  # restore prior content
        raise StatusError(
            "queue would become invalid; nothing appended (%s)"
            % "; ".join(errors))
    # A successful append auto-commits queue.md when the store sits inside a git
    # work tree (shipd-wiki wiki-autocommit); a no-op outside git and for an
    # in-repo fallback store, and a commit failure never fails the write.
    _wiki_write_autocommit(ws_root, is_fallback, wiki, [queue_path],
                           "shipd-wiki: queue-add %s" % qid,
                           config_anchor=root)
    print(qid)
    return 0


def cmd_wiki_queue_answer(root, slug, answer, advisory=False):
    """Write a user's answer into a still-pending queue block (shipd-wiki
    wiki-queue-answer-verb, wiki-store-layout). Resolves the workspace store
    exactly as ``wiki-queue-add`` does — scaffolding the nearest workspace's
    store on demand when it does not yet exist, rather than erroring — accepts
    the bare slug (prefixing ``q-`` itself), and replaces the ``## q-<slug>``
    block's ``- Answer: pending`` line with ``- Answer: <answer>``, printing
    the block id. Under ``advisory`` the answer is stored with an
    ``advisory: `` prefix — ``- Answer: advisory: <answer>`` — marking the
    captured knowledge as a recommendation the oracle relays rather than a
    binding position; without the flag it is stored unprefixed. A missing
    block, or a block whose answer is no longer ``pending``, writes nothing and
    exits non-zero — an answered block belongs to the `/s:teach` drain and is
    never overwritten."""
    if not sc.KEBAB_RE.match(slug):
        raise StatusError("queue slug '%s' is not a kebab-case slug" % slug)
    answer = answer.strip()
    if not answer:
        raise StatusError("--answer must not be empty")
    if advisory:
        answer = "advisory: %s" % answer
    ws_root, is_fallback = _resolve_wiki_anchor(root)
    wiki = sc.wiki_dir(ws_root)
    queue_path = os.path.join(wiki, "queue.md")
    if not os.path.isfile(queue_path):
        _scaffold_wiki_store(wiki)
    with open(queue_path, encoding="utf-8") as fh:
        before = fh.read()

    qid = "q-%s" % slug
    fields = dict(sc.parse_queue_blocks(before)).get(qid)
    if fields is None:
        raise StatusError("queue has no block '%s'" % qid)
    if fields.get("Answer", "").strip() != "pending":
        raise StatusError(
            "block '%s' is already answered ('%s'); correcting an answer is "
            "`/s:teach`'s job" % (qid, fields.get("Answer", "")))

    # Rewrite only the target block's Answer line; every other line — including
    # other blocks' `- Answer: pending` — is preserved verbatim.
    lines = before.splitlines(keepends=True)
    in_block = False
    written = False
    for i, line in enumerate(lines):
        header = sc.WIKI_QUEUE_HEADER_RE.match(line.rstrip("\n"))
        if header:
            in_block = header.group(1) == qid
            continue
        if line.startswith("## "):
            in_block = False
            continue
        if not in_block:
            continue
        fm = sc.WIKI_QUEUE_FIELD_RE.match(line.rstrip("\n"))
        if fm and fm.group(1) == "Answer":
            newline = "\n" if line.endswith("\n") else ""
            lines[i] = "- Answer: %s%s" % (answer, newline)
            written = True
            break
    if not written:  # defensive: the parser found the field, so this is a bug
        raise StatusError("block '%s' has no `- Answer:` line" % qid)
    new_text = "".join(lines)

    _write_text(queue_path, new_text)
    errors = _validate_queue_text(new_text)
    if errors:
        _write_text(queue_path, before)  # restore prior content
        raise StatusError(
            "queue would become invalid; nothing written (%s)"
            % "; ".join(errors))
    # A successful write auto-commits queue.md when the store sits inside a git
    # work tree (shipd-wiki wiki-autocommit); a no-op outside git and for an
    # in-repo fallback store, and a commit failure never fails the write.
    _wiki_write_autocommit(ws_root, is_fallback, wiki, [queue_path],
                           "shipd-wiki: queue-answer %s" % qid,
                           config_anchor=root)
    print(qid)
    return 0


def cmd_wiki_queue_discard(root, slug, reason):
    """Remove a still-pending queue block (shipd-wiki wiki-queue-discard-verb,
    wiki-store-layout). Resolves the workspace store exactly as
    ``wiki-queue-add`` does — scaffolding the nearest workspace's store on
    demand when it does not yet exist, rather than erroring — accepts the bare
    slug (prefixing ``q-`` itself), and deletes the whole ``## q-<slug>``
    block, printing the block id. The ``--reason`` text is required and
    non-empty; it is echoed to the caller on stderr, never stored. A missing
    block, or a block whose answer is no longer ``pending``, writes nothing and
    exits non-zero — an answered block belongs to the `/s:teach` drain and is
    never discarded. Every other queue block is preserved verbatim."""
    if not sc.KEBAB_RE.match(slug):
        raise StatusError("queue slug '%s' is not a kebab-case slug" % slug)
    reason = (reason or "").strip()
    if not reason:
        raise StatusError("--reason must not be empty")
    ws_root, is_fallback = _resolve_wiki_anchor(root)
    wiki = sc.wiki_dir(ws_root)
    queue_path = os.path.join(wiki, "queue.md")
    if not os.path.isfile(queue_path):
        _scaffold_wiki_store(wiki)
    with open(queue_path, encoding="utf-8") as fh:
        before = fh.read()

    qid = "q-%s" % slug
    fields = dict(sc.parse_queue_blocks(before)).get(qid)
    if fields is None:
        raise StatusError("queue has no block '%s'" % qid)
    if fields.get("Answer", "").strip() != "pending":
        raise StatusError(
            "block '%s' is already answered ('%s'); discarding an answered "
            "block is never right — it belongs to the `/s:teach` drain"
            % (qid, fields.get("Answer", "")))

    # Cut the block's own lines out; every other line is preserved verbatim.
    # The block runs from its header to the next `## ` header (or EOF), so its
    # trailing blank separator travels with it — except for a trailing block,
    # whose *preceding* blank separator is consumed instead, leaving the file
    # exactly as it read before that block was appended.
    lines = before.splitlines(keepends=True)
    start = None
    end = len(lines)
    for i, line in enumerate(lines):
        header = sc.WIKI_QUEUE_HEADER_RE.match(line.rstrip("\n"))
        if start is None:
            if header and header.group(1) == qid:
                start = i
            continue
        if line.startswith("## "):
            end = i
            break
    if start is None:  # defensive: the parser found the block, so this is a bug
        raise StatusError("queue has no block '%s'" % qid)
    if end == len(lines):
        while start > 0 and lines[start - 1].strip() == "":
            start -= 1
    new_text = "".join(lines[:start] + lines[end:])

    _write_text(queue_path, new_text)
    errors = _validate_queue_text(new_text)
    if errors:
        _write_text(queue_path, before)  # restore prior content
        raise StatusError(
            "queue would become invalid; nothing discarded (%s)"
            % "; ".join(errors))
    # A successful discard auto-commits queue.md when the store sits inside a
    # git work tree (shipd-wiki wiki-autocommit); a no-op outside git and for an
    # in-repo fallback store, and a commit failure never fails the write.
    _wiki_write_autocommit(ws_root, is_fallback, wiki, [queue_path],
                           "shipd-wiki: queue-discard %s" % qid,
                           config_anchor=root)
    print("discarded %s: %s" % (qid, reason), file=sys.stderr)
    print(qid)
    return 0


def _remove_index_entry(index_text, slug):
    """Return ``index_text`` with any ``- [[slug]] — …`` catalog entry for
    ``slug`` dropped (shipd-wiki wiki-index-and-log). Non-entry lines and entries
    for other slugs are preserved verbatim, including their line endings."""
    kept = []
    for line in index_text.splitlines(keepends=True):
        m = sc.WIKI_INDEX_ENTRY_RE.match(line.rstrip("\n"))
        if m and m.group(1) == slug:
            continue
        kept.append(line)
    return "".join(kept)


def cmd_wiki_remove(root, slug, personal=False):
    """Remove a wiki page from the store (spec-status wiki-remove-verb).

    Resolves the store exactly as the other wiki verbs do: the nearest
    workspace's store, the repo-local fallback store where no workspace is
    discoverable but the content directory exists, or the personal memory store
    under ``personal``. Refuses a reserved slug (``index``/``log``/``queue``/
    ``schema``/``sources``) and a missing ``wiki/<slug>.md`` up front, writing
    nothing. Otherwise backs up ``wiki/<slug>.md``, ``index.md``, and
    ``log.md``; deletes the page; drops the page's ``index.md`` catalog entry;
    and appends a ``## [YYYY-MM-DD] remove | <slug>`` entry to ``log.md``. The
    resulting store is validated with the whole-store wiki lint; on any finding
    the backed-up files are restored byte-for-byte and the verb exits non-zero
    naming the reason. On a clean removal the touched files auto-commit inside a
    git work tree — except for an in-repo fallback store, where no commit is
    attempted at all (shipd-wiki wiki-autocommit)."""
    if personal:
        wiki = _wiki_store(root, personal)
        anchor, is_fallback = None, False
    else:
        anchor, is_fallback = _resolve_wiki_anchor(root)
        wiki = sc.wiki_dir(anchor)
    if not os.path.isdir(wiki):
        raise StatusError("no wiki store at %s (run `wiki-init`)" % wiki)
    if slug in sc.WIKI_RESERVED_SLUGS:
        raise StatusError(
            "'%s' is a reserved slug and cannot be removed (reserved: %s)"
            % (slug, ", ".join(sc.WIKI_RESERVED_SLUGS)))
    page_path = os.path.join(wiki, "wiki", slug + ".md")
    if not os.path.isfile(page_path):
        raise StatusError("wiki page '%s' not found (%s)" % (slug, page_path))
    index_path = os.path.join(wiki, "index.md")
    log_path = os.path.join(wiki, "log.md")

    # Back up every file we may touch (bytes, or None when absent) so the store
    # can be restored byte-for-byte if the lint rejects the result.
    backup = {}
    for p in (page_path, index_path, log_path):
        if os.path.isfile(p):
            with open(p, "rb") as fh:
                backup[p] = fh.read()
        else:
            backup[p] = None

    # Delete the page, drop its index entry, and log the removal.
    os.remove(page_path)
    if backup[index_path] is not None:
        _write_text(
            index_path,
            _remove_index_entry(backup[index_path].decode("utf-8"), slug))
    log_text = (backup[log_path].decode("utf-8")
                if backup[log_path] is not None else "# Log\n")
    today = datetime.date.today().isoformat()
    _write_text(
        log_path,
        log_text.rstrip("\n") + "\n\n## [%s] remove | %s\n" % (today, slug))

    # Validate the whole resulting store with the wiki lint (the same entry
    # point emit_wiki uses). On any finding — e.g. the removal would strand an
    # inbound [[slug]] wikilink in another page — restore the backed-up files
    # byte-for-byte and exit non-zero naming the reason (the finding's location
    # names the linking page for a stranded wikilink).
    errors = []
    lint_wiki(None, errors, wiki=wiki)
    if errors:
        for p, original in backup.items():
            if original is None:
                if os.path.exists(p):
                    os.remove(p)
            else:
                with open(p, "wb") as fh:
                    fh.write(original)
        raise StatusError(
            "removing '%s' would leave the store invalid; nothing removed (%s)"
            % (slug, "; ".join(str(e) for e in errors)))

    # A clean removal auto-commits exactly the touched files when the store sits
    # inside a git work tree (shipd-wiki wiki-autocommit); a no-op outside git
    # and for an in-repo fallback store, and a commit failure never fails the
    # removal.
    _wiki_write_autocommit(
        anchor, is_fallback, wiki, [page_path, index_path, log_path],
        "shipd-wiki: remove %s" % slug,
        config_anchor=None if personal else root,
        schedule_push=not personal)
    print(slug)
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _add_json_flag(subparser, help_text=None):
    """Give one read verb's subparser the ``--json`` machine-output flag
    (spec-status json-output). The read verbs — ``wiki-show`` included — and
    ``pipeline-show`` get it — the mutating and guarded verbs stay text-only.
    ``help_text`` overrides the
    generic help for a verb whose JSON document warrants describing."""
    subparser.add_argument(
        "--json", action="store_true", dest="json",
        help=help_text or
        "emit one JSON document on stdout instead of the text report")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Read/write spec lifecycle status and the current-spec "
                    "selection for the shipd spec engine.")
    parser.add_argument("--root", default=os.getcwd(),
                        help="repo root containing the .shipd/ content directory (default: cwd)")
    sub = parser.add_subparsers(dest="verb")

    p_init = sub.add_parser(
        "init",
        help="create the content directory layout (safe to re-run)")
    # Repeated on the subparser so `init --root DIR` — the form the `shipd
    # init` delegation produces — resolves the same way `--root DIR init`
    # does. SUPPRESS keeps the shared top-level default: without the flag here
    # the namespace value the top-level option already resolved stands.
    p_init.add_argument(
        "--root", default=argparse.SUPPRESS,
        help="repo root to initialize (default: the shared --root)")

    p_init_status = sub.add_parser(
        "init-status",
        help="report whether the root is set up (read-only verdict)")
    p_init_status.add_argument(
        "--root", default=argparse.SUPPRESS,
        help="repo root to inspect (default: the shared --root)")
    p_init_status.add_argument(
        "--unattended", action="store_true",
        help="treat the run as unattended, as SHIPD_UNATTENDED=1 does")
    _add_json_flag(p_init_status)

    p_use = sub.add_parser("use", help="record the spec being worked on")
    p_use.add_argument("change")

    sub.add_parser("current", help="print the selected change name")

    p_show = sub.add_parser(
        "show",
        help="print a change's status and progress (the workspace board "
             "report with no change given and none selected — aggregating the "
             "declared workspace projects when the invocation root lies "
             "inside none of them)")
    p_show.add_argument("change", nargs="?", default=None)
    _add_json_flag(p_show)

    p_status = sub.add_parser("status", help="print the bare status value")
    p_status.add_argument("change", nargs="?", default=None)
    _add_json_flag(p_status)

    p_validate = sub.add_parser(
        "validate", help="structurally validate the change")
    p_validate.add_argument("change", nargs="?", default=None)

    p_set = sub.add_parser(
        "set-status", help="write a validated status value (guarded)")
    p_set.add_argument("status")
    p_set.add_argument("change", nargs="?", default=None)
    p_set.add_argument("--force", action="store_true",
                       help="bypass the transition guards (not value checks)")

    p_sync = sub.add_parser("sync", help="re-derive status from tasks.md")
    p_sync.add_argument("change", nargs="?", default=None)

    p_locate = sub.add_parser(
        "locate",
        help="find an installed change across the root and its worktrees")
    p_locate.add_argument("change", nargs="?", default=None)
    _add_json_flag(p_locate)

    p_related = sub.add_parser(
        "related",
        help="rank the spec library's artifacts by term-hit count (keyed "
             "blocks, top ten plus a remainder line)")
    p_related.add_argument("terms", nargs="+", metavar="term")
    _add_json_flag(p_related)

    p_search = sub.add_parser(
        "search",
        help="rank a superset corpus by term-hit count — every `related` "
             "surface plus the workspace's initiative briefs and the root's "
             "git-tracked files (same keyed blocks, top ten)")
    p_search.add_argument("terms", nargs="+", metavar="term")
    _add_json_flag(p_search)

    p_oracle = sub.add_parser(
        "oracle-lookup",
        help="run the oracle's search ladder in one read-only call and print "
             "cited snippets (personal, workspace, base, spec surfaces)")
    p_oracle.add_argument("terms", nargs="+", metavar="term")

    p_check_base = sub.add_parser(
        "check-base",
        help="compare a change's deltas against the master library (read-only)")
    p_check_base.add_argument("change", nargs="?", default=None)

    p_drift = sub.add_parser(
        "drift",
        help="report a gated plan's drift from the code since its stamp: "
             "file-drift, symbol-gone, stale-base (read-only)")
    p_drift.add_argument("change", nargs="?", default=None)
    p_drift.add_argument(
        "--epic", default=None, metavar="SLUG",
        help="measure every planned member of the epic from its hosting root")
    p_drift.add_argument(
        "--base", default=DEFAULT_AMEND_BASE, metavar="REF",
        help="the ref drift is measured against (default: %s)"
             % DEFAULT_AMEND_BASE)
    _add_json_flag(p_drift)

    p_base_hash = sub.add_parser(
        "base-hash",
        help="print a master requirement's content hash (read-only)")
    p_base_hash.add_argument("capability")
    p_base_hash.add_argument("requirement_id", metavar="requirement-id")

    p_epic_show = sub.add_parser(
        "epic-show",
        help="print an epic's board-shaped report (status, metadata, shipped "
             "progress, members grouped into the board's lanes)")
    p_epic_show.add_argument("slug")
    _add_json_flag(p_epic_show)

    p_prd_show = sub.add_parser(
        "prd-show",
        help="print a PRD's report (status, template tier, initiative, "
             "resolved path, citing epics); with no slug, the workspace "
             "chain's PRD roster")
    p_prd_show.add_argument("slug", nargs="?", default=None)
    _add_json_flag(p_prd_show)

    p_epic_sync = sub.add_parser(
        "epic-sync", help="re-derive an epic's status from member states")
    p_epic_sync.add_argument("slug")

    p_epic_amend = sub.add_parser(
        "epic-amend-check",
        help="compare an epic against its merge-base version, reporting the "
             "protected sections an amendment changed (read-only)")
    p_epic_amend.add_argument("slug")
    p_epic_amend.add_argument(
        "--base", default=DEFAULT_AMEND_BASE, metavar="REF",
        help="the base ref to measure the amendment against (default: %s)"
             % DEFAULT_AMEND_BASE)

    p_epic_set = sub.add_parser(
        "epic-set-status",
        help="write a validated epic status (ready guarded by lint)")
    p_epic_set.add_argument("status")
    p_epic_set.add_argument("slug")

    p_epic_set_init = sub.add_parser(
        "epic-set-initiative",
        help="tag an epic with one initiative (Initiative: header line)")
    p_epic_set_init.add_argument("slug")
    p_epic_set_init.add_argument("initiative")

    sub.add_parser(
        "config-show",
        help="print the resolved layered configuration and its provenance")

    p_config_set = sub.add_parser(
        "config-set",
        help="set a config key in its layer's file (validated; writes "
             "nothing when the result would be invalid)")
    p_config_set.add_argument("key")
    p_config_set.add_argument(
        "value", help="parsed as JSON when it parses, else a plain string")
    p_config_set.add_argument(
        "--layer", choices=config_registry.LAYERS, default=None,
        help="the layer to write (default: the layer whose declaration "
             "wins, else the key's default layer)")

    p_config_unset = sub.add_parser(
        "config-unset",
        help="remove a config key from its layer's file")
    p_config_unset.add_argument("key")
    p_config_unset.add_argument(
        "--layer", choices=config_registry.LAYERS, default=None,
        help="the layer to edit (default: the layer whose declaration wins)")

    sub.add_parser(
        "config-check",
        help="validate every declared key of every config layer")

    p_pipeline_show = sub.add_parser(
        "pipeline-show",
        help="print the effective autonomous pipeline and its provenance")
    p_pipeline_show.add_argument(
        "--expand", metavar="PRESET",
        help="print the named built-in preset's entry list as JSON (the value "
             "to declare to fork it into a custom list) instead of resolving "
             "this repo's pipeline; with --json the same entry-list array "
             "prints")
    _add_json_flag(
        p_pipeline_show,
        help_text="emit the machine contract instead of the text report: one "
                  "JSON object with `source` (the raw provenance) and "
                  "`entries` (the resolved entry dicts)")

    p_cat = sub.add_parser(
        "cat",
        help="print an artifact's content with `--- <relpath>` separators")
    p_cat.add_argument("kind",
                       choices=("change", "verified", "epic", "initiative",
                                "prd", "research", "video", "docs", "wiki"))
    p_cat.add_argument("slug")
    p_cat.add_argument(
        "--personal", action="store_true",
        help="for a `wiki` page, read from the personal memory store "
             "(<memory_dir>/wiki) instead of the workspace store")

    p_init_show = sub.add_parser(
        "initiative-show",
        help="print a brief's status, metadata, and requirement progress")
    p_init_show.add_argument("slug")

    p_init_sync = sub.add_parser(
        "initiative-sync",
        help="re-derive an initiative's status from its requirement checkboxes")
    p_init_sync.add_argument("slug")

    p_init_set = sub.add_parser(
        "initiative-set-status",
        help="write a validated initiative status (open/achieved/dropped)")
    p_init_set.add_argument("status")
    p_init_set.add_argument("slug")

    p_ws_init = sub.add_parser(
        "workspace-init",
        help="initialize a workspace at the given directory")
    p_ws_init.add_argument(
        "path",
        help="the target directory; where the layered config declares "
             "`workspaces_root`, a bare name resolves into that declared root "
             "(the leaf is created) and a target outside it is refused")
    p_ws_init.add_argument(
        "--git", action="store_true",
        help="git-init the target when needed and seed a marked member-repos "
             ".gitignore block")
    p_ws_init.add_argument(
        "--nested", action="store_true",
        help="permit creating the workspace beneath an enclosing one")

    p_ws_show = sub.add_parser(
        "workspace-show",
        help="print the workspace root, its projects, and its initiatives")
    _add_json_flag(p_ws_show)

    p_proj_show = sub.add_parser(
        "project-show",
        help="print one project's repos, context, and scoped initiatives")
    p_proj_show.add_argument("slug")

    p_ws_sync = sub.add_parser(
        "workspace-sync",
        help="print the per-member materialization plan (keyed blocks or "
             "--json); --write-gitignore reconciles the marked member block")
    p_ws_sync.add_argument(
        "--json", action="store_true", dest="json",
        help="emit one JSON object per record (kind: member/gitignore)")
    p_ws_sync.add_argument(
        "--write-gitignore", action="store_true", dest="write_gitignore",
        help="rewrite only the marked member-repos .gitignore block to match "
             "the manifest's member paths")

    p_ws_map = sub.add_parser(
        "workspace-map",
        help="list the machine-local member map, or `set <member-path> "
             "<local-path>` / `remove <member-path>` an entry")
    p_ws_map.add_argument(
        "args", nargs="*",
        help="no arguments lists the map; `set <member-path> <local-path>` "
             "writes one entry; `remove <member-path>` deletes one")

    p_ws_sources = sub.add_parser(
        "workspace-sources",
        help="list the machine-local clone-source directories, or "
             "`add <dir>` / `remove <dir>` one")
    p_ws_sources.add_argument(
        "args", nargs="*",
        help="no arguments lists the stored directories; `add <dir>` stores "
             "one verbatim; `remove <dir>` deletes one")

    p_ws_project = sub.add_parser(
        "workspace-project",
        help="list the workspace registry's `projects` map, or "
             "`add <project> <path> [--url U] [--branch B]` / "
             "`remove <project> [--repo <path>]` one")
    p_ws_project.add_argument(
        "args", nargs="*",
        help="no arguments lists every project's repo entries; "
             "`add <project> <path>` declares one; `remove <project>` drops "
             "one")
    p_ws_project.add_argument(
        "--url", default=None,
        help="with `add`, the repo's clone URL, stored verbatim")
    p_ws_project.add_argument(
        "--branch", default=None,
        help="with `add`, the repo's branch, stored verbatim")
    p_ws_project.add_argument(
        "--repo", default=None,
        help="with `remove`, drop only the repo entry at this path instead "
             "of the whole project")

    sub.add_parser(
        "workspace-team",
        help="interactively build a nested team workspace beneath the "
             "discoverable base (a terminal is required; refuses headless)")

    p_wiki_init = sub.add_parser(
        "wiki-init",
        help="scaffold the workspace wiki store layout")
    p_wiki_init.add_argument(
        "--personal", action="store_true",
        help="scaffold the personal memory store (<memory_dir>/wiki) by fixed "
             "path instead of the workspace store")

    p_wiki_show = sub.add_parser(
        "wiki-show",
        help="print the wiki store's root, page count, coverage, and last log")
    p_wiki_show.add_argument(
        "--personal", action="store_true",
        help="report the personal memory store (<memory_dir>/wiki) instead of "
             "the workspace store")
    _add_json_flag(
        p_wiki_show,
        "emit one JSON document describing the store's full state — pages "
        "with their index summaries and raw bodies, coverage, queue blocks, "
        "and log entries — instead of the text health report")

    p_wiki_remove = sub.add_parser(
        "wiki-remove",
        help="remove a wiki page, its index entry, and log the removal")
    p_wiki_remove.add_argument("slug")
    p_wiki_remove.add_argument(
        "--personal", action="store_true",
        help="remove from the personal memory store (<memory_dir>/wiki) "
             "instead of the workspace store")

    p_wiki_qadd = sub.add_parser(
        "wiki-queue-add",
        help="append a pending-question block to the wiki queue")
    p_wiki_qadd.add_argument("slug")
    p_wiki_qadd.add_argument("--question", required=True)
    p_wiki_qadd.add_argument("--options", required=True)
    p_wiki_qadd.add_argument("--recommendation", required=True)
    p_wiki_qadd.add_argument("--origin", default=None)

    p_wiki_qanswer = sub.add_parser(
        "wiki-queue-answer",
        help="write an answer into a still-pending wiki queue block")
    p_wiki_qanswer.add_argument("slug")
    p_wiki_qanswer.add_argument("--answer", required=True)
    p_wiki_qanswer.add_argument(
        "--advisory", action="store_true",
        help="store the answer as advisory (`advisory: <text>`) rather than "
             "binding knowledge")

    p_wiki_qdiscard = sub.add_parser(
        "wiki-queue-discard",
        help="remove a still-pending wiki queue block")
    p_wiki_qdiscard.add_argument("slug")
    p_wiki_qdiscard.add_argument(
        "--reason", required=True,
        help="why the answer is not worth capturing; echoed, not stored")

    args = parser.parse_args(argv)
    root = os.path.abspath(args.root)

    if args.verb is None:
        parser.print_help(sys.stderr)
        return 2

    try:
        # The schema compatibility gate, at dispatch rather than inside
        # `specs_dir()` (schema-versioning schema-compat-gate): a repo whose
        # artifacts declare a different grammar major is refused before any
        # verb reads or writes one. `init` is exempt — it scaffolds a repo and
        # stamps the marker rather than reading artifacts. The config verbs
        # are exempt too: they read and write no artifact, `config-check` must
        # report a malformed config file as a finding rather than die
        # resolving it here, and `config-set` / `config-unset` must be able to
        # repair the invalid `dir` value this gate would otherwise die on.
        if args.verb not in ("init", "init-status", "config-check",
                             "config-set", "config-unset"):
            sc.check_schema_compat(root)
        if args.verb == "init":
            return cmd_init(root)
        if args.verb == "init-status":
            return cmd_init_status(root, args.unattended, args.json)
        if args.verb == "use":
            return cmd_use(root, args.change)
        if args.verb == "current":
            return cmd_current(root)
        if args.verb == "show":
            return cmd_show(root, args.change, as_json=args.json)
        if args.verb == "status":
            return cmd_status(root, args.change, as_json=args.json)
        if args.verb == "validate":
            return cmd_validate(root, args.change)
        if args.verb == "set-status":
            return cmd_set_status(root, args.status, args.change, args.force)
        if args.verb == "sync":
            return cmd_sync(root, args.change)
        if args.verb == "locate":
            return cmd_locate(root, args.change, as_json=args.json)
        if args.verb == "related":
            return cmd_related(root, args.terms, as_json=args.json)
        if args.verb == "search":
            return cmd_search(root, args.terms, as_json=args.json)
        if args.verb == "oracle-lookup":
            return cmd_oracle_lookup(root, args.terms)
        if args.verb == "check-base":
            return cmd_check_base(root, args.change)
        if args.verb == "drift":
            if args.change and args.epic:
                parser.error("drift takes a change or --epic, not both")
            return cmd_drift(root, args.change, args.epic, args.base,
                             as_json=args.json)
        if args.verb == "base-hash":
            return cmd_base_hash(root, args.capability, args.requirement_id)
        if args.verb == "epic-show":
            return cmd_epic_show(root, args.slug, as_json=args.json)
        if args.verb == "prd-show":
            return cmd_prd_show(root, args.slug, as_json=args.json)
        if args.verb == "epic-sync":
            return cmd_epic_sync(root, args.slug)
        if args.verb == "epic-amend-check":
            return cmd_epic_amend_check(root, args.slug, args.base)
        if args.verb == "epic-set-status":
            return cmd_epic_set_status(root, args.status, args.slug)
        if args.verb == "epic-set-initiative":
            return cmd_epic_set_initiative(root, args.slug, args.initiative)
        if args.verb == "config-show":
            return cmd_config_show(root)
        if args.verb == "config-set":
            return cmd_config_set(root, args.key, args.value, args.layer)
        if args.verb == "config-unset":
            return cmd_config_unset(root, args.key, args.layer)
        if args.verb == "config-check":
            return cmd_config_check(root)
        if args.verb == "pipeline-show":
            return cmd_pipeline_show(root, expand=args.expand,
                                     as_json=args.json)
        if args.verb == "cat":
            return cmd_cat(root, args.kind, args.slug, args.personal)
        if args.verb == "initiative-show":
            return cmd_initiative_show(root, args.slug)
        if args.verb == "initiative-sync":
            return cmd_initiative_sync(root, args.slug)
        if args.verb == "initiative-set-status":
            return cmd_initiative_set_status(root, args.status, args.slug)
        if args.verb == "workspace-init":
            return cmd_workspace_init(args.path, args.git, args.nested)
        if args.verb == "workspace-show":
            return cmd_workspace_show(root, as_json=args.json)
        if args.verb == "project-show":
            return cmd_project_show(root, args.slug)
        if args.verb == "workspace-sync":
            return cmd_workspace_sync(
                root, as_json=args.json,
                write_gitignore=args.write_gitignore)
        if args.verb == "workspace-map":
            rest = list(args.args)
            if not rest:
                return cmd_workspace_map(root)
            action, operands = rest[0], rest[1:]
            if action == "set" and len(operands) == 2:
                return cmd_workspace_map(
                    root, member=operands[0], local=operands[1])
            if action == "remove" and len(operands) == 1:
                return cmd_workspace_map(
                    root, member=operands[0], remove=True)
            raise StatusError(
                "usage: workspace-map [set <member-path> <local-path> | "
                "remove <member-path>]")
        if args.verb == "workspace-sources":
            rest = list(args.args)
            if not rest:
                return cmd_workspace_sources(root)
            action, operands = rest[0], rest[1:]
            if action == "add" and len(operands) == 1:
                return cmd_workspace_sources(root, directory=operands[0])
            if action == "remove" and len(operands) == 1:
                return cmd_workspace_sources(
                    root, directory=operands[0], remove=True)
            raise StatusError(
                "usage: workspace-sources [add <dir> | remove <dir>]")
        if args.verb == "workspace-project":
            rest = list(args.args)
            if not rest:
                return cmd_workspace_project(root)
            action, operands = rest[0], rest[1:]
            if action == "add" and len(operands) == 2:
                return cmd_workspace_project(
                    root, action="add", project=operands[0],
                    path=operands[1], url=args.url, branch=args.branch)
            if action == "remove" and len(operands) == 1:
                return cmd_workspace_project(
                    root, action="remove", project=operands[0],
                    remove_repo=args.repo)
            raise StatusError(
                "usage: workspace-project [add <project> <path> [--url U] "
                "[--branch B] | remove <project> [--repo <path>]]")
        if args.verb == "workspace-team":
            return cmd_workspace_team(root)
        if args.verb == "wiki-init":
            return cmd_wiki_init(root, args.personal)
        if args.verb == "wiki-show":
            return cmd_wiki_show(root, args.personal, as_json=args.json)
        if args.verb == "wiki-remove":
            return cmd_wiki_remove(root, args.slug, args.personal)
        if args.verb == "wiki-queue-add":
            return cmd_wiki_queue_add(
                root, args.slug, args.question, args.options,
                args.recommendation, args.origin)
        if args.verb == "wiki-queue-answer":
            return cmd_wiki_queue_answer(root, args.slug, args.answer,
                                         args.advisory)
        if args.verb == "wiki-queue-discard":
            return cmd_wiki_queue_discard(root, args.slug, args.reason)
    except RefusalError as exc:
        print("Refused: %s" % exc.reason, file=sys.stderr)
        for detail in exc.details:
            print(detail, file=sys.stderr)
        return 3
    except StatusError as exc:
        cc.err(str(exc))
        return 1
    except config_registry.ConfigWriteError as exc:
        # A migrated writer's refusal: the writer's own error:/hint: lines.
        _print_refusal(exc)
        return 1
    except sc.ConfigError as exc:
        cc.err(str(exc))
        return 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
