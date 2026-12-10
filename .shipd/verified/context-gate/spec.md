# context-gate

### Requirement: Context-sufficiency gate verb
id: context-gate-verb

A stdlib-Python `spec_gate.py <change>` SHALL evaluate a planned change and
settle its status: when every check passes it SHALL remove any
`## Context insufficient` section from the change's `plan.md`, write the plan
stamp (per the plan-stamp requirement, with the base ref taken from `--base`,
default `main`), and promote a `draft` (or leave a `ready`) plan to `ready`,
printing a pass line and a `stamp:` line and exiting 0; when any check fails
it SHALL write the findings into `plan.md` (per the ephemeral report
requirement), set the change's status to `rejected`, print the findings, and
exit 2. A general error (unknown change, unreadable tree) SHALL exit 1.
Status writes SHALL go through the engine's metadata-preserving status
machinery.

#### Scenario: Passing gate promotes and cleans
- **GIVEN** a lint-clean draft change with no context findings and a stale
  `## Context insufficient` section from an earlier run
- **WHEN** `spec_gate.py <change>` runs
- **THEN** the section is gone, the status line reads `ready`, a
  `Gated-hash` line is present, and the exit code is 0

#### Scenario: Failing gate rejects with findings
- **WHEN** the gate finds a placeholder marker in a draft plan
- **THEN** `plan.md` gains a `## Context insufficient` section naming it,
  the status line reads `rejected`, and the exit code is 2

#### Scenario: Unknown change is a general error
- **WHEN** `spec_gate.py no-such-change` runs
- **THEN** the CLI exits 1 and writes nothing

### Requirement: Deterministic context checks
id: context-sufficiency-checks

The gate SHALL run the linter's structural change checks plus exactly these
context checks, all deterministic and repository-local: (1) every `base:`
hash on a MODIFIED or REMOVED delta entry SHALL equal the current master
requirement's content hash — a mismatch is a stale-context finding; (2) the
markers `TBD`, `TODO`, `FIXME`, `XXX`, `???`, and `OPEN QUESTION`
(case-insensitive, word-bounded) SHALL be findings wherever they appear in
`plan.md`, the delta specs, or `tasks.md`; (3) every backticked token in
`tasks.md` that contains a `/` and is shaped like a repository path SHALL
resolve to an existing file or directory, or have an existing parent or
grandparent directory — tolerating one new directory level, the
new-skill/new-test-tree case — and a token whose parent and grandparent
are both missing SHALL be a finding naming the token and both missing
levels; (4) every MODIFIED, REMOVED, or RENAMED delta operation SHALL
target a capability whose master spec exists, while ADDED-only new
capabilities pass. The gate SHALL NOT invoke a model or the network.

#### Scenario: Stale base hash is a finding
- **GIVEN** a delta whose `base:` no longer matches the master requirement
- **WHEN** the gate runs
- **THEN** the findings name the requirement id as stale context

#### Scenario: Placeholder marker is a finding
- **WHEN** a task reads "wire the config (TODO: decide key name)"
- **THEN** the findings name the placeholder and its file

#### Scenario: New file in an existing directory passes
- **WHEN** a task names a new file whose parent directory exists
- **THEN** no file-reference finding is produced for it

#### Scenario: New file one new directory deep passes
- **GIVEN** `plugins/s/skills/` exists and `plugins/s/skills/research/`
  does not
- **WHEN** a task names `plugins/s/skills/research/SKILL.md`
- **THEN** no file-reference finding is produced for it

#### Scenario: Deep dangling path is still a finding
- **WHEN** a task names `src/ghost/nested/missing.py` and neither
  `src/ghost/nested/` nor `src/ghost/` exists
- **THEN** the findings name the token and that both its parent and
  grandparent directories are missing

#### Scenario: Delta against a missing capability is a finding
- **WHEN** a delta carries `## MODIFIED Requirements` for a capability
  with no master spec
- **THEN** the findings name the capability

### Requirement: Ephemeral insufficiency report in the plan
id: ephemeral-insufficiency-report

On a failing gate run the gate SHALL insert or replace a single
`## Context insufficient` section in the change's `plan.md`, placed after
the header metadata block and before `## Idea`, containing one paragraph
summarizing what is missing followed by a dot-point per finding. On a
passing run the gate SHALL remove the section entirely. The write SHALL
preserve the title, `Status:` line, and header metadata unchanged, and
repeated failing runs SHALL replace the section rather than accumulate
copies.

#### Scenario: Report lands before the Idea
- **WHEN** the gate rejects a plan
- **THEN** `## Context insufficient` appears before `## Idea` with a
  summary paragraph and one dot-point per finding

#### Scenario: Re-gate replaces, never accumulates
- **WHEN** the gate rejects a plan that already carries the section
- **THEN** exactly one `## Context insufficient` section exists afterwards,
  reflecting only the latest findings

#### Scenario: Passing run removes the report
- **WHEN** an enriched plan passes a re-gate
- **THEN** the section is absent from `plan.md`

### Requirement: Change-relative artefact references resolve
id: artefact-reference-resolution

Within the gate's task-path check, a backticked token in `tasks.md` that begins
with `artefacts/` SHALL also be resolved against the change's own directory: the
token SHALL produce no finding when it names an existing file or directory
inside `<content-dir>/planned/<change>/`, and SHALL fall through to the check's
existing repository-root resolution otherwise. This change-relative resolution
SHALL apply only to tokens carrying that prefix, so a mistyped repository path
remains a finding, and it SHALL introduce no model call and no network access.

#### Scenario: Change-relative artefact reference resolves
- **GIVEN** the change directory holds `artefacts/policy.md`
- **WHEN** a task names that path change-relatively in backticks
- **THEN** no file-reference finding is produced for it

#### Scenario: Missing artefact reference is still a finding
- **GIVEN** the change directory holds no `artefacts/ghost.md`
- **WHEN** a task names that path change-relatively in backticks
- **THEN** the findings name the token

#### Scenario: A mistyped repository path is unaffected
- **GIVEN** a task names `src/ghost/nested/missing.py` in backticks and neither
  `src/ghost/nested/` nor `src/ghost/` exists
- **WHEN** the gate runs
- **THEN** the findings still name that token

### Requirement: Provisional ledger entries block promotion
id: provisional-entry-check

Alongside its deterministic context checks, the gate SHALL treat every
`## Questions and answers` entry in `plan.md` whose `**Answered by:**` field
holds `PLANNER` as a finding naming the entry, because a provisional default
still awaits a human answer. A plan carrying such an entry SHALL be rejected
like any other finding, and the check SHALL stay deterministic and
repository-local.

#### Scenario: Provisional ledger entry is a finding
- **GIVEN** a plan whose `### Q2:` ledger entry carries
  `**Answered by:** PLANNER`
- **WHEN** the gate runs
- **THEN** the change is rejected and the findings name entry `Q2` as a
  provisional entry awaiting a human answer

#### Scenario: Settled ledger entries pass
- **GIVEN** a plan whose ledger entries carry only `**Answered by:** ORACLE`
  or `**Answered by:** USER`
- **WHEN** the gate runs
- **THEN** no provisional-entry finding is produced

### Requirement: Plan stamp on a passing gate
id: plan-stamp-write

When the gate passes a change, it SHALL write two header metadata lines into
the plan — `Planned-at: <sha>`, the full commit id of `git merge-base HEAD
<base>` resolved from the code repo root (never an external store) with
`--base` defaulting to `main`, and `Gated-hash: <hash>`, the engine's normalized content hash of the
plan text with the `Status:` line and both stamp lines excluded — replacing
existing stamp lines in place and otherwise appending them, `Planned-at`
first, as the last lines of the header metadata block. If the base cannot be
resolved (git absent, no work tree, unresolvable ref), then the gate SHALL
write no `Planned-at` line, remove a stale one, print one `note:` line on
stderr, and still pass. A rejecting run SHALL leave existing stamp lines
untouched. The stamp SHALL be written through stdlib code and local `git`
only.

#### Scenario: Pass writes both stamp lines after existing metadata
- **GIVEN** a clean draft plan whose header carries `Epic: e` under
  `Status:` in a git work tree whose `main` is an ancestor of `HEAD`
- **WHEN** `spec_gate.py <change>` runs
- **THEN** the header reads `Status: ready`, `Epic: e`, `Planned-at: <40-hex
  sha of merge-base HEAD main>`, `Gated-hash: <12-hex>` in that order, and
  `parse_plan_metadata` returns all three metadata pairs

#### Scenario: An external store stamps a code repo commit
- **GIVEN** a clean draft plan in an external `store_root` that is its own
  git repo, gated from a code repo
- **WHEN** `spec_gate.py <change>` runs from the code repo
- **THEN** `Planned-at` is the code repo's `git merge-base HEAD main` and
  names no store commit

#### Scenario: Re-gate replaces the stamp in place
- **GIVEN** a stamped `ready` plan whose `## Idea` was edited
- **WHEN** the gate passes it again
- **THEN** exactly one `Planned-at` and one `Gated-hash` line exist and the
  `Gated-hash` value differs from the earlier one

#### Scenario: Unresolvable base omits Planned-at
- **GIVEN** a clean draft plan in a root that is not a git work tree
- **WHEN** the gate runs
- **THEN** it exits 0 with `Gated-hash` written, no `Planned-at` line, and a
  `note:` line on stderr

#### Scenario: Whitespace edits keep the hash
- **WHEN** a stamped plan gains trailing spaces and an extra blank line
- **THEN** recomputing the plan hash yields the stamped value

### Requirement: Read-only check mode
id: gate-check-mode

`spec_gate.py <change> --check` SHALL run the linter and every gate check and,
when the plan carries a `Gated-hash`, SHALL add a finding when the recomputed
plan hash differs from it, naming both values and `spec_gate.py <change>` as
the remedy. It SHALL print `PASS (check): ...` and exit 0 when no finding
exists, or `REJECTED (check): ...` with one dot-point per finding and exit 2;
a general error SHALL exit 1 as the gate does. The mode SHALL write no file,
change no status, run no store autocommit, and record no flow snapshot. A
plan with no stamp SHALL produce no mismatch finding.

#### Scenario: Clean draft stays draft under check
- **GIVEN** a clean draft plan
- **WHEN** `spec_gate.py <change> --check` runs
- **THEN** it exits 0 and the plan still reads `Status: draft` byte-for-byte

#### Scenario: Findings print without being written
- **GIVEN** a draft plan whose tasks carry one of the gate's placeholder
  markers
- **WHEN** `--check` runs
- **THEN** it exits 2 naming the placeholder, and the plan gains no
  `## Context insufficient` section and keeps `Status: draft`

#### Scenario: Edited-after-gate is a check finding
- **GIVEN** a `ready` plan stamped by a passing gate whose `## Implementation`
  was then edited
- **WHEN** `--check` runs
- **THEN** it exits 2 with a `gated-hash mismatch` finding naming the stamped
  and recomputed hashes, and the plan is unchanged

#### Scenario: Unstamped ready plan checks clean
- **GIVEN** a clean `ready` plan with no stamp lines
- **WHEN** `--check` runs
- **THEN** it exits 0

### Requirement: Assumption ledger entries must be complete
id: assumption-entry-check

Alongside its other checks, the gate SHALL treat every `## Questions and
answers` entry in `plan.md` whose `**Answered by:**` field holds `ASSUMPTION`
as a finding naming the entry when it carries no `**Verdict:**` field, when
its verdict is not `INSUFFICIENT`, or when its `**Answer:**` is empty — also when it is empty once a leading
`Proceeding on the recommendation:` is removed. A wrapped answer on
continuation lines SHALL count as non-empty. The ledger fields, this check, and
the `PLANNER` check SHALL accept `-`, `*`, `+`, and numbered list bullets, and
the `ASSUMPTION` label SHALL match case-insensitively. A well-formed `ASSUMPTION` entry
SHALL NOT be provisional and SHALL pass. The existing `PLANNER` finding SHALL
stay unchanged, and the check SHALL stay deterministic and repository-local.

#### Scenario: A well-formed assumption passes
- **GIVEN** a plan whose ledger entry carries `**Verdict:** INSUFFICIENT`,
  `**Answered by:** ASSUMPTION`, and a non-empty `**Answer:**`
- **WHEN** the gate runs
- **THEN** no ledger finding is produced

#### Scenario: An assumption with no verdict is a finding
- **GIVEN** an `ASSUMPTION` entry `### Q2:` with no `**Verdict:**` field
- **WHEN** the gate runs
- **THEN** the change is rejected and the findings name entry `Q2`

#### Scenario: An assumption with an empty answer is a finding
- **GIVEN** an `ASSUMPTION` entry whose `**Answer:**` is empty, or reads only
  `Proceeding on the recommendation:`
- **WHEN** the gate runs
- **THEN** the change is rejected and the findings name that entry

#### Scenario: An assumption with an answer verdict is a finding
- **GIVEN** an `ASSUMPTION` entry carrying `**Verdict:** ANSWER`
- **WHEN** the gate runs
- **THEN** the change is rejected and the findings name that entry

#### Scenario: A planner entry is still provisional
- **GIVEN** an entry carrying `**Answered by:** PLANNER`
- **WHEN** the gate runs
- **THEN** the findings name it as provisional, as before

### Requirement: Ledger questions may quote a placeholder marker
id: ledger-question-placeholder-exemption

The placeholder check of `context-sufficiency-checks` SHALL NOT fire on a
marker that sits inside the `**Question:**` field of a `## Questions and
answers` entry, because a question may legitimately quote the word. The field
runs from its label to the next `**Name:**` field token — on the same line or
a later one — and includes its indented continuation lines, so a wrapped
question counts. An unindented prose line after the question is not part of it. The check SHALL keep firing on a marker in any other
field of a ledger entry and anywhere else in `plan.md`, the delta specs, or
`tasks.md`.

#### Scenario: A marker quoted in a ledger question passes
- **WHEN** a ledger entry's `**Question:**` line quotes a placeholder marker
  and no other marker appears
- **THEN** the gate produces no placeholder finding

#### Scenario: A marker on a wrapped question line passes
- **WHEN** a placeholder marker sits on a continuation line of a
  `**Question:**` field
- **THEN** the gate produces no placeholder finding

#### Scenario: An answer on the question line is still scanned
- **WHEN** a placeholder marker follows an `**Answer:**` token on the same line
  as the `**Question:**` label
- **THEN** the findings name the placeholder

#### Scenario: Unindented prose after a question is still scanned
- **WHEN** a placeholder marker sits on an unindented line after a question
- **THEN** the findings name the placeholder

#### Scenario: A marker in a ledger answer is still a finding
- **WHEN** a ledger entry's `**Answer:**` line carries a placeholder marker
- **THEN** the findings name the placeholder

#### Scenario: A marker outside the ledger is still a finding
- **WHEN** a placeholder marker appears in the plan's `## Implementation`
- **THEN** the findings name the placeholder

### Requirement: Declared new paths
id: declared-new-paths

Refining the gate's task-path check, the gate SHALL treat a path-shaped backticked token in `tasks.md` as declared
new when the word `Create` or `Add`, in any letter case, directly precedes it
with only whitespace, including a line break, between them. A declared path
SHALL produce no file-reference finding, and each of its parent directories
SHALL count as an existing directory for every other token in `tasks.md`,
whatever the task order, in place of the check's existing-directory test. One leading `./` SHALL be ignored. An absolute token,
or one holding a `..` segment, SHALL declare nothing.

#### Scenario: A greenfield tree passes
- **GIVEN** a repository with no `packages/` directory
- **WHEN** one task cites `packages/rules/firestore.rules` and a later task
  reads "Create `packages/rules/package.json`"
- **THEN** no file-reference finding is produced for either path

#### Scenario: Root-level and dot directories can be declared
- **GIVEN** neither `functions/` nor `.github/` exists
- **WHEN** tasks read "Create `functions/package.json`" and
  "Add `.github/workflows/ci.yml`"
- **THEN** no file-reference finding is produced for either path

#### Scenario: A line wrap keeps the declaration
- **WHEN** a task ends a line with "create" and the next indented line starts
  with `new/a/b/c.py` in backticks
- **THEN** no file-reference finding is produced for it

#### Scenario: Words between the verb and the path declare nothing
- **WHEN** a task reads "Add a test to `src/ghost/nested/missing.py`" and
  neither `src/ghost/nested/` nor `src/ghost/` exists
- **THEN** the findings name that token

#### Scenario: A mistyped sibling of a declared tree is a finding
- **WHEN** tasks read "Create `new/a/b/c.py`" and "Edit `nwe/a/b/d.py`"
- **THEN** the findings name `nwe/a/b/d.py` and not `new/a/b/c.py`

#### Scenario: A path outside the repository declares nothing
- **WHEN** a task reads "Create `../ghost/a/b.py`" and the path and its parent
  and grandparent directories do not exist
- **THEN** the findings name that token

### Requirement: Slash tokens that are not repository paths
id: non-path-token-skip

Refining the gate's task-path check, the gate SHALL skip a token that the
check would otherwise report when its final segment holds no `.`, its first
segment is neither a directory under the repository root nor implied by a
declared path, and it does not start with `artefacts/`.

#### Scenario: Tokens that are not repository paths are skipped
- **GIVEN** none of `origin/`, `application/`, `firebase/` or `orgs/` exists
- **WHEN** a task names `origin/main`, `application/octet-stream`,
  `firebase/app` and `orgs/x` in backticks
- **THEN** no file-reference finding is produced for any of them

#### Scenario: Extensionless path under an existing directory is checked
- **GIVEN** `src/` exists and `src/ghost/` does not
- **WHEN** a task names `src/ghost/nested/missing` in backticks
- **THEN** the findings name that token

#### Scenario: Extensionless artefact reference is checked
- **GIVEN** the change directory holds no `artefacts/ghost`
- **WHEN** a task names `artefacts/ghost` in backticks
- **THEN** the findings name that token

### Requirement: Task-path root exclusion and remedy
id: task-path-remedy

Within the gate's task-path check, the repository root itself SHALL NOT count
as an existing parent or grandparent directory, except that a token written
with a leading `./` keeps `.` as a directory in its own path. Each file-reference finding
SHALL name the remedy: the full path from the repository root, or a `Create`
declaration.

#### Scenario: The root is not an accepted grandparent
- **GIVEN** no `dist/` directory exists
- **WHEN** a task reads "Edit `dist/index.js`"
- **THEN** the findings name `dist/index.js`

#### Scenario: A dot-relative token keeps its resolution
- **GIVEN** no `src/` directory exists
- **WHEN** a task names `./src/index.ts` in backticks
- **THEN** no file-reference finding is produced for it

#### Scenario: A dangling edit names the remedy
- **WHEN** a task reads "Edit `src/ghost/nested/missing.py`" and neither
  `src/ghost/nested/` nor `src/ghost/` exists
- **THEN** the finding says both levels are missing, asks for the full path
  from the repository root, and names the `Create` declaration
