## 1. Selection

- [x] 1.1 [req: member-selection-and-order] In
      `plugins/s/skills/build/tests/test_autopilot.py`, add tests to
      `SelectionTest` for `select_and_order`: an all-`ready` list is fully
      selected with an empty `skipped`; a high `ready` and a low `unplanned`
      member order low then high; a `ready` member `a` (high) orders before an
      `unplanned` member `b` (low) whose `after` names `a`; `draft`,
      `rejected`, `active`, and `archived` members land in `skipped`; and
      `states=("unplanned",)` leaves a `ready` member in `skipped`. Run them
      and observe them fail.
- [x] 1.2 [req: member-selection-and-order] In
      `plugins/s/skills/build/scripts/autopilot.py`, add
      `DRIVE_STATES = ("unplanned", "ready")` beside `RISK_RANK`, give
      `select_and_order` the signature `(members, states=DRIVE_STATES)`, and
      filter both lists on `m.state in states`. Change the `compute_waves`
      call to `select_and_order(members, states=("unplanned",))`. Update the
      `select_and_order` and `_plan_layers` docstrings. Confirm the 1.1 tests
      and the existing waves tests pass.

## 2. Entry stage

- [x] 2.1 [req: detached-entry-stage] In `test_autopilot.py`, add tests to
      `RunTest` using an injected `member_driver` that records each pipeline
      it receives: a `ready` member (planted with `_plant_planned`) receives a
      pipeline whose first entry is `build` with no `plan` or `gate` entry; an
      `unplanned` member receives one whose first entry is `plan`; an
      all-`ready` epic reports an empty `skipped`; and a dry run prints
      `a (risk low, from plan)` and `b (risk low, from build)`. Run them and
      observe them fail.
- [x] 2.2 [req: detached-entry-stage] In `autopilot.py`'s `run`, pass
      `_pipeline_from_stage(pipeline, entry_stage(member.state))` to
      `member_driver` in the member loop, and print each dry-run member as
      `  <slug> (risk <risk>, from <stage>)`. Update the module docstring, the
      `run` docstring, and the argparse description so none says the run
      drives only `unplanned` members. Confirm the 2.1 tests pass.

## 3. Skill and docs

- [x] 3.1 [req: member-selection-and-order, targeted-member-drive] In
      `plugins/s/skills/autopilot/SKILL.md`, rewrite the roster step's mode
      paragraph to say both modes drive `unplanned` members from `plan` and
      `ready` members from `build`, and the detached-run paragraph to say a
      `ready` member enters at `build`. Keep the file's line count unchanged.
- [x] 3.2 [req: autopilot-user-docs] Edit the mode list in `docs/autopilot.md`
      per the `autopilot-user-docs` delta, following
      `plugins/s/skills/document/references/standard.md`. Run
      `python3 plugins/s/skills/document/scripts/docs_lint.py docs/autopilot.md`
      until it exits 0.

## 4. Ship readiness

- [x] 4.1 [req: *] Bump `version` in `plugins/s/.claude-plugin/plugin.json`
      from `0.6.393` to `0.6.394`.
- [x] 4.2 [req: *] Run
      `python3 -B -m unittest discover -s plugins/s/skills/build/tests` and fix
      any failure this change caused, including a test that pins the old
      `unplanned`-only wording. Grep the output for `OK` or `FAILED`; the
      verdict is not in the tail.

## Token usage breakdown

| Tool | Calls | Output tokens |
| --- | --- | --- |
| Bash | 60 | 35.3k |
| SubagentHandback | 2 | 3.3k |
| Read | 12 | 2.8k |
| Write | 1 | 2.6k |
| Agent | 3 | 1.8k |
| Edit | 2 | 1.3k |
| (no tool) | 0 | 722 |
| Monitor | 1 | 216 |
| ToolSearch | 1 | 185 |
| **Total** | 82 | 48.3k |
