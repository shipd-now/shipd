# detached-drives-ready-members
Status: verified
Theme: reliability

## Idea

The detached autopilot run drives `ready` members as well as `unplanned` ones.

### Motivation

A user who plans a whole epic with `/s:epic-grill` and then starts
`/s:autopilot <epic> detached` gets a run that drives nothing. Every member is
`ready`, and the detached run selects only `unplanned` members, so it reports
each planned member as skipped. The in-session drive and the targeted
`--member` drive already build a `ready` member; only the detached epic run
cannot.

### Details

- `select_and_order` selects members in a set of states, `unplanned` and
  `ready` by default.
- The detached `run` hands each member the pipeline sliced to its entry stage:
  `plan` for `unplanned`, `build` for `ready`.
- The dry run prints each member's entry stage.
- The autopilot skill and `docs/autopilot.md` state the new selection.

Affected capability: `epic-autopilot` (modified). Impact:
`plugins/s/skills/build/scripts/autopilot.py`,
`plugins/s/skills/build/tests/test_autopilot.py`,
`plugins/s/skills/autopilot/SKILL.md`, `docs/autopilot.md`, and
`plugins/s/.claude-plugin/plugin.json`. No new dependency.

### Non-goals

- No change to the `--waves` mode, the in-session drive, or the preflight.
- No change to the targeted `--member` drive.
- No new dependency check: the existing pre-build step already parks a member
  whose `After` dependency has not merged.
- No re-drive of a `draft`, `rejected`, `active`, `complete`, `verified`, or
  `archived` member.

## Implementation

- **One state set, one owner.** Add a module constant
  `DRIVE_STATES = ("unplanned", "ready")` beside `RISK_RANK` in `autopilot.py`.
  Its members are exactly the keys of `_ENTRY_STAGE`. Rejected: deriving it
  from `_ENTRY_STAGE`, which is defined later in the module than
  `select_and_order` and would fail as a default argument.
- **Signature.** `select_and_order(members, states=DRIVE_STATES)` returns
  `(to_drive, skipped)`. `to_drive` holds the members whose state is in
  `states`, in `After` layers from `_plan_layers`. `skipped` holds every other
  member in table order. The cycle check is unchanged.
- **`_plan_layers` stays generic.** It already draws an edge only to an `After`
  slug inside the list it receives. With `ready` members in that list, a
  `ready` dependency now orders before its dependent. Only its docstring
  changes.
- **`compute_waves` keeps its behaviour.** It calls
  `select_and_order(members, states=("unplanned",))`, so its plan waves, its
  `ready` build waves, and its `skipped` list are byte-identical to today.
- **`run` slices per member.** Inside the member loop it calls the driver with
  `_pipeline_from_stage(pipeline, entry_stage(member.state))` in place of the
  whole pipeline. For an `unplanned` member under the default pipeline the
  slice starts at `plan`, the first entry `drive_member` acts on. The
  `member_driver` seam keeps its five-argument shape.
- **No new dependency logic.** `drive_member` runs `_pre_build_step` before a
  built-in `build` stage, which parks a member at stage `dependency` when an
  `After` dependency has not merged. The run loop's existing `outcomes` check
  parks a dependent of a member that did not ship in the same run.
- **Worktree reuse.** `worktree.sh` reuses an existing `.worktrees/<slug>` on
  branch `change/<slug>`, so a `ready` plan that lives only in its worktree is
  driven where it sits.
- **Dry-run line.** Each member prints as
  `  <slug> (risk <risk>, from <stage>)`, with `?` for an empty risk as today.
  The label line and the `Resolved pipeline:` block are unchanged.
- **Wording.** Update the module docstring, the `run` docstring, the
  `select_and_order` and `_plan_layers` docstrings, and the argparse
  description so none says the run drives only `unplanned` members.
- **Skill text.** In `plugins/s/skills/autopilot/SKILL.md`, rewrite the roster
  step's mode paragraph and the detached-run paragraph. Keep the file's line
  count unchanged; rewrap rather than add lines.
- **Docs.** Edit `docs/autopilot.md` against
  `plugins/s/skills/document/references/standard.md` and run
  `plugins/s/skills/document/scripts/docs_lint.py` on it until it exits 0.
- **Version.** Bump `plugins/s/.claude-plugin/plugin.json` from `0.6.393` to
  the next patch version above whatever `origin/main` holds at ship time.

Risk: a caller that relied on `select_and_order` returning `ready` members
under `skipped`. `compute_waves` is the only such caller, and it passes the
`unplanned`-only state set explicitly.

## Readiness attestation

### Problem and motivation

A detached run over a fully planned epic drives nothing, because it selects
only `unplanned` members.

Evidence:

- `plugins/s/skills/build/scripts/autopilot.py:205-208` filters on
  `m.state == "unplanned"` and sends every other member to `skipped`.
- The user asked for the detached drive to cover planned members too.

### Scope and non-goals

The change touches the detached selection and the per-member pipeline slice;
the waves mode, the preflight, and the targeted drive stay as they are.

Evidence:

- In scope: `select_and_order`, `run`, their tests, the skill text, the docs.
- Out of scope: `compute_waves` output, `compute_preflight`,
  `drive_single_member`, `_pre_build_step`.

### Affected capabilities and files

One capability and five files are affected.

Evidence:

- Capability `epic-autopilot`: `member-selection-and-order` (base
  e7367c69c757), `targeted-member-drive` (base 9d376d33a756),
  `autopilot-user-docs` (base 08bc34c23e64), hashes from
  `spec_status.py base-hash`.
- Files: the five named under Details.
- Runnable premise: `grep -n 'MODE=reuse' plugins/s/skills/build/scripts/worktree.sh`
  printed line 724, inside the branch that accepts an existing worktree on the
  expected branch.

### No open task-shaping decision

Every task-shaping decision is settled.

Evidence:

- Order across states: one `After`-layered, risk-ascending order over both
  states, settled in Implementation.
- Dependency handling: reuses `_pre_build_step`, settled in Implementation.
