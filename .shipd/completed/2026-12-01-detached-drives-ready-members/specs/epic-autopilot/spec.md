## ADDED Requirements

### Requirement: Detached run entry stage
id: detached-entry-stage

When the detached epic run drives a member, the autopilot SHALL hand that
member's drive the resolved pipeline sliced to start at the first entry whose
stage matches the member's state: `plan` for an `unplanned` member, `build`
for a `ready` member. Where no entry matches, it SHALL hand over the whole
pipeline. The dry run SHALL print each driven member on its own line as
`<slug> (risk <risk>, from <stage>)`.

#### Scenario: A ready member enters at build
- **GIVEN** an epic with one `ready` member and the default pipeline
- **WHEN** a detached epic run executes
- **THEN** the member driver receives a pipeline whose first entry is the
  `build` stage, holding no `plan` or `gate` entry

#### Scenario: An unplanned member enters at plan
- **GIVEN** an epic with one `unplanned` member and the default pipeline
- **WHEN** a detached epic run executes
- **THEN** the member driver receives a pipeline whose first entry is the
  `plan` stage, still holding the `gate` and `build` entries

#### Scenario: The dry run names each entry stage
- **GIVEN** an `unplanned` member `a` and a `ready` member `b`, both rated low
- **WHEN** the dry run prints the member order
- **THEN** it prints `a (risk low, from plan)` and `b (risk low, from build)`

## MODIFIED Requirements

### Requirement: Member selection and order
id: member-selection-and-order
base: e7367c69c757

Given an epic at `ready` or `active`, the autopilot SHALL drive the stub
members whose derived state is `unplanned` or `ready`, ordered in dependency
layers over the stub table's `After` column: an edge runs from each driven
member to every `After` slug that is itself driven (a dependency in any
other state adds no edge); members with no unsatisfied edge form the next
layer, ordered by the Risk rating ascending (`low`, `medium`, `high`), ties
broken by table order, and the layers are concatenated. Where the table has
no `After` column or every cell is empty, that order SHALL be the
risk-ascending order over both states. If the `After` column holds a
dependency cycle, then the autopilot SHALL refuse to run, naming the cycle's
slugs in order and the linter's single-epic mode as the remedy, and SHALL
drive nothing. The dry run SHALL print the order under the label
`Member order (After, then risk ascending):`. Members in any other state
SHALL be reported under that state and left untouched — a `rejected` member
SHALL never be re-driven.

#### Scenario: Risk-ascending order
- **GIVEN** unplanned members rated high, low, and medium in table order and
  no `After` column
- **WHEN** a run starts
- **THEN** the driving order is the low, then medium, then high member

#### Scenario: Declared dependencies order the detached drive
- **GIVEN** unplanned members `a` rated high and `b` rated low, with `b`'s
  `After` cell naming `a`
- **WHEN** a run starts
- **THEN** the driving order is `a` then `b`

#### Scenario: A cycle refuses the run
- **GIVEN** `x` after `y` and `y` after `x` in the stub table
- **WHEN** a run or dry run starts
- **THEN** the autopilot exits non-zero with an error naming `x -> y -> x`
  and drives nothing

#### Scenario: In-flight members are skipped
- **GIVEN** a member whose plan sits at `rejected`
- **WHEN** a run executes
- **THEN** that member is reported as rejected and not driven

#### Scenario: A ready member is driven
- **GIVEN** an epic whose members are all `ready`
- **WHEN** a run starts
- **THEN** every member is driven and the report's `skipped` list is empty

#### Scenario: Both states share one order
- **GIVEN** a `ready` member rated high and an `unplanned` member rated low,
  with no `After` column
- **WHEN** a run starts
- **THEN** the driving order is the low member, then the high member

#### Scenario: A ready dependency orders before its dependent
- **GIVEN** a `ready` member `a` rated high and an `unplanned` member `b`
  rated low, with `b`'s `After` cell naming `a`
- **WHEN** a run starts
- **THEN** the driving order is `a` then `b`

#### Scenario: Other states are reported and left alone
- **GIVEN** members in the `draft`, `rejected`, `active`, and `archived`
  states beside one `ready` member
- **WHEN** a run starts
- **THEN** only the `ready` member is driven and the report's `skipped` list
  holds the other four under their states

### Requirement: Targeted single-member drive
id: targeted-member-drive
base: 9d376d33a756

The autopilot SHALL support driving a single epic member selected by slug —
independent of the epic-level auto-selection — entering the resolved
`autonomous-pipeline` at the stage matching that member's current lifecycle
state: an `unplanned` member from `plan`, a `ready` (planned, lint-clean) member
from `build`, skipping the stages already satisfied. The targeted drive SHALL
reuse the same worktree, graded stage loop, heartbeat, and park/ship semantics as
an epic run, drive exactly the one named member, and back the board's per-card
`run` action. It SHALL leave the epic-level `member-selection-and-order`
auto-selection unchanged.

#### Scenario: A ready member enters at build
- **GIVEN** an epic member whose plan sits at `ready`, lint-clean
- **WHEN** a targeted single-member drive runs for that member
- **THEN** the pipeline starts at `build` — `plan` and `gate` are skipped — and
  the member is driven through to its terminal outcome

#### Scenario: An unplanned member enters at plan
- **GIVEN** an epic member whose derived state is `unplanned`
- **WHEN** a targeted single-member drive runs for that member
- **THEN** the pipeline starts at `plan`, and no other member is driven

#### Scenario: Auto-selection is untouched
- **WHEN** a normal epic run (no targeted member) is driven
- **THEN** members are still selected and ordered over the `unplanned` and
  `ready` set exactly as `member-selection-and-order` states

### Requirement: Autopilot user documentation
id: autopilot-user-docs
base: 08bc34c23e64

The repository SHALL provide `docs/autopilot.md`, the main page for
`/s:autopilot`, titled "Autopilot". The page SHALL conform to the shipd
documentation standard with `<!-- doc-type: how-to -->` as its first line,
and SHALL open by saying what autopilot is, then hold exactly three level-2
sections in this order: `## When to use it`, `## How to run it`, and
`## Reference`. No nested reference page
accompanies it.

The page SHALL state:

- that autopilot drives an approved epic's members to shipped pull requests
  with no human present, one worktree and one branch per member, and that
  the epic approval is the last human gate;
- the two modes: the in-session drive, which is the default and drives
  members in waves, and the detached run, requested as
  `/s:autopilot <epic> detached`, which drives members one at a time;
- that both modes drive `unplanned` members from the plan stage and `ready`
  members from the build stage;
- the run as numbered steps: the launch preflight, the launch brief, the
  drive, and the run summary;
- that the preflight prints `ok`, `warn`, and `fail` lines, and that one
  `fail` line stops the run before it drives anything;
- that the run asks no question, and that a failure parks the member while
  the drive continues with every member that does not depend on it;
- that a `ready` member whose `After` dependency has not merged is blocked,
  and that the drive waits for that merge within the timeout;
- the four groups of the run summary: shipped, parked, blocked, skipped;
- that re-running `/s:autopilot <epic>` resumes from the state on disk, with
  no run-state file;
- that `shipd board --epic <epic>` shows the run live from another terminal.

The `## Reference` section SHALL hold a controls table with `--max-members`
(default unlimited), `--timeout` (default 1800 seconds), `--max-resumes`
(default 4), and `--parallel` (default 3, ignored by the detached run). It
SHALL also list the park reasons `grade-failed <stage>`, `gate-rejected`,
`command-failed`, `sync-conflict`, `drift-error`, `drift-conflict`, and
`replan-failed`, and SHALL name `/s:plan <member>` as the recovery for a
`gate-rejected` or `replan-failed` member.

The page SHALL carry exactly one mermaid fence, showing one member's path
through plan, gate, build, and pull request with the parked and blocked
branches. The page SHALL link `epics.md`, `epic-grill.md`, `drift.md`, and
`customise.md` as the owner of the pipeline's stage configuration. Every
command on the page SHALL be a `/s:` skill, a `shipd` verb, or the
`claude --resume <session-id>` command the detached report prints.

#### Scenario: Page covers both modes
- **WHEN** `docs/autopilot.md` is inspected
- **THEN** it names the in-session drive as the default, the `detached`
  invocation, and that both modes drive `unplanned` and `ready` members

#### Scenario: Page covers park and resume
- **WHEN** `docs/autopilot.md` is inspected
- **THEN** it states that a failure parks the member and the drive
  continues, lists the seven park reasons, and names the re-run as the
  resume path

#### Scenario: Controls table carries the defaults
- **WHEN** the `## Reference` section is read
- **THEN** its table holds the four controls with the defaults unlimited,
  1800, 4, and 3

#### Scenario: Diagram shows the branches
- **WHEN** the mermaid fence in `docs/autopilot.md` is inspected
- **THEN** it is the only fence of its kind on the page and holds the plan,
  gate, build, and pull request stages plus a parked and a blocked branch

#### Scenario: Page passes the lint and its links resolve
- **WHEN** `docs_lint.py` runs over `docs/autopilot.md`
- **THEN** it exits 0 with the file marked `how-to`, the file names no
  `autopilot.py`, `dashboard.py`, or `spec_status.py` path, and every
  relative link resolves to an existing file
