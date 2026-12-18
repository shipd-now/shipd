# semantic-review

### Requirement: Structural diff subcommand
id: structural-diff

The system SHALL provide `semdiff diff <base> [<head>]` emitting a single
JSON object: resolved endpoint metadata (`base`, `head`, `mode` —
working-tree when head is omitted, merge-base three-dot by default with a
head, two-dot under `--linear`), a per-file list with `path`, `language`,
`kind` (added/deleted/modified), `hunks`, and a `summary` with
file/hunk/kind counts, languages, and a best-effort `signature_changes`
estimate. When reviewing the working tree, untracked files SHALL be
included; whole-file adds/deletes with no hunks SHALL carry a `lines`
count; whitespace-only content edits SHALL be filtered out. Kind
classification SHALL distinguish a file that is present at an endpoint
with empty content from a file absent at that endpoint: emptying an
existing file classifies `modified`, never `deleted`, and adding content
to an existing empty file classifies `modified`, never `added`.

Each hunk SHALL be an object `{"before": [start, count], "after": [start,
count], "lines": [...]}` grouping consecutive changed lines, with 1-based
starts and counts that include context. Each entry of `lines` SHALL be one
whole source line, byte-identical to that line at its endpoint, prefixed `-`,
`+` or a space, with up to three context lines on each side. Both the
difftastic engine and the text engine SHALL emit this shape and numbering, so
one file position carries one number whatever engine ran. Where the
difftastic engine reports a 0-based line, the system SHALL normalize it
before emission, and the signature-change estimate SHALL read the whole
changed lines. Hunk boundaries and lines SHALL come from `git diff -U3`
under both engines; the difftastic engine SHALL only drop a hunk in which it
marks no changed line.

Where a file's `kind` is `added` and it carries no hunks, the entry SHALL
additionally carry `content` — the file's body, one line per line, each
prefixed with its 1-based line number — and a `content_truncated` boolean.
The system SHALL cap that body at 600 lines and 60 000 bytes, setting
`content_truncated` true when either cap elides part of the body. Both
engines SHALL attach it.

#### Scenario: Working-tree review against a base
- **WHEN** `semdiff diff main` runs in a repo with one modified tracked
  file and one untracked file
- **THEN** the JSON reports `mode: working-tree` and both paths, with kinds
  `modified` and `added`

#### Scenario: PR-style head comparison
- **WHEN** `semdiff diff main feature` runs
- **THEN** the JSON reports `mode: merge-base` with the resolved
  `merge_base`, and the after-side content comes from the `feature` ref,
  not the checkout

#### Scenario: Empty is not absent
- **WHEN** `semdiff diff HEAD` runs after emptying one committed non-empty
  file and writing content into another committed empty file
- **THEN** both files report kind `modified` — neither `deleted` nor
  `added`

#### Scenario: Both engines agree with git on a line number
- **WHEN** `semdiff diff HEAD` runs over a file whose tenth line is the
  only edited line, once with difftastic available and once without
- **THEN** in both runs the hunk's single `+` line is the file's tenth line,
  counted from its `after` start

#### Scenario: An added file carries its numbered body
- **WHEN** `semdiff diff HEAD` runs over a newly added three-line file
- **THEN** the entry carries `content` whose lines are prefixed `1`, `2`
  and `3`, and `content_truncated` is false

#### Scenario: An oversized added file is truncated, not dropped
- **WHEN** `semdiff diff HEAD` runs over a newly added file of more than
  600 lines
- **THEN** the entry carries `content` of 600 lines and
  `content_truncated` true

#### Scenario: Hunk lines keep their whitespace
- **WHEN** `semdiff diff HEAD` runs over a Go file whose edited line reads
  `	if limit > maxAuditLogLimit {`
- **THEN** the hunk's `+` entry is that line exactly, preceded and followed by
  up to three context lines prefixed with a space

#### Scenario: Diff output is smaller than the raw diff
- **WHEN** `semdiff diff` and `git diff -U3` run over the same three-dot range
  of this repository
- **THEN** the `semdiff diff` output is no larger, in bytes, than the raw diff

### Requirement: Required difftastic with per-file parse retry
id: text-fallback

If the `difft` binary is unavailable, then `semdiff diff` SHALL exit
non-zero with a message naming the install remedy and SHALL emit no diff
JSON, rather than degrading to the text engine. A review whose engine
varies silently produces a verdict nobody can reproduce or audit, and the
gate never reads the `engine` field that would have disclosed it. If
difftastic output fails to parse for a single file, then only that file
SHALL fall back to the text engine, stamping `engine: "text"` on that file
entry and on the summary, so a single unparseable file still degrades
rather than failing the run.

#### Scenario: Missing difft fails the diff
- **WHEN** `semdiff diff main` runs on a machine without `difft`
- **THEN** it exits non-zero, emits no diff JSON, and its message names how
  to install difftastic

#### Scenario: A single unparseable file still falls back
- **GIVEN** difftastic is installed but produces output that cannot be
  parsed for one file of several
- **WHEN** `semdiff diff main` runs
- **THEN** it exits zero, that file's entry carries `engine: "text"`, and
  the remaining files stay syntax-aware

### Requirement: Cohort grouping subcommand
id: cohort-grouping

The system SHALL provide `semdiff files <base> [<head>]` grouping changed
paths into architectural cohorts using segment-aware rules (contracts,
database, api, frontend, tests; plus shipd-aware groups for content-dir
spec artifacts and plugin skills), falling back to the path's top-level
directory, and emitting JSON with the cohort map and file/cohort counts. A
packaging or dependency manifest SHALL group into `contracts` wherever in the
tree it sits, since it declares what the package ships, exports and depends
on. Manifests do not share one naming convention, so the match SHALL cover
all three shapes they take: an exact basename (`package.json` and its
lockfiles, `go.mod`/`go.sum`/`go.work`, `Cargo.toml`, `pyproject.toml`,
`requirements.txt`, `uv.lock`, `Gemfile`, `Podfile`, `composer.json`,
`pom.xml`, `build.gradle`, `build.sbt`, `Directory.Packages.props`,
`packages.lock.json`, `Package.swift`, `Package.resolved`, `mix.exs`,
`pubspec.yaml` and their lock equivalents); a project-specific suffix, where
the file is named after its project or package (`.csproj`, `.fsproj`,
`.vbproj`, `.gemspec`, `.nuspec`, `.cabal`); and the `requirements*.txt`
family, whose split files declare as much as the plain one. An exact-name set
alone SHALL NOT be relied on, since it silently omits every ecosystem naming
its manifest after the project.

#### Scenario: Segment-aware grouping
- **WHEN** `semdiff files main` runs over changes touching
  `plugins/s/skills/review/SKILL.md` and `.shipd/planned/x/plan.md`
- **THEN** the two paths land in the skills and specs cohorts, not in a
  generic top-level bucket

#### Scenario: A manifest groups as a contract wherever it sits
- **WHEN** `semdiff files main` runs over changes touching `package.json`,
  `server/package.json`, `go.mod` and `tests/fixtures/package.json`
- **THEN** all four land in the contracts cohort, the fixture one included

#### Scenario: A manifest named after its project still groups as a contract
- **WHEN** `semdiff files main` runs over changes touching a C# project
  file, a gemspec, and a `requirements-dev.txt`
- **THEN** each lands in the contracts cohort, which an exact-basename match
  alone would have missed

#### Scenario: The manifest match does not over-capture
- **WHEN** the same run also touches an api route module, a frontend
  component, a test module and an unrelated top-level file
- **THEN** none of them lands in the contracts cohort

### Requirement: Reference context subcommand
id: reference-context

The system SHALL provide `semdiff context <symbol> [--path] [--lang]`
returning candidate references as JSON via ripgrep when available, else
`git grep`, and the output SHALL carry an explicit note that matches are
best-effort candidates, never a complete call graph.

#### Scenario: Fallback lookup without ripgrep
- **WHEN** `semdiff context parse_spec` runs where `rg` is absent
- **THEN** matches come from `git grep` with file, line, and text, and the
  best-effort note is present

### Requirement: Planned-change review bridge
id: change-bridge

The system SHALL provide `semdiff change <name>` aggregating a shipd change's
review context as one JSON object: the change status, per-delta entries
(operation, capability, requirement id and text, scenario texts), task
checkbox states with progress counts, the change's lint findings, and
best-effort impact files extracted from `plan.md`. It SHALL resolve the
content directory through the engine's layered configuration and reuse the
engine's parser in-process.

The verb SHALL resolve the change directory as `planned/<name>/` when that
directory exists and otherwise as the newest `completed/<date>-<name>/`
archive, the same order the status CLI's `cat change` uses, and SHALL report
the pick in two top-level JSON keys: `location` (`planned` or `completed`)
and `dir` (the change directory relative to the repo root). While the change
resolves to an archive, the verb SHALL NOT run the change linter and SHALL
report `lint.findings` as an empty list beside a `lint.skipped` sentence
stating why. If the change exists under neither directory, then the verb
SHALL exit non-zero with a message naming the change and both directories.

#### Scenario: Aggregated change context
- **WHEN** `semdiff change my-change` runs against a lint-clean planned
  change with two delta requirements and three tasks, one checked
- **THEN** the JSON lists both requirements with their scenarios, reports
  task progress 1 of 3 with no lint findings, and carries `location`
  `planned` with no `lint.skipped` key

#### Scenario: Archived change resolves
- **WHEN** `semdiff change my-change` runs and `planned/my-change/` is absent
  while `completed/2026-01-01-my-change/` holds the archived change
- **THEN** it exits zero, carries `location` `completed` and a `dir` ending
  in `completed/2026-01-01-my-change`, lists the archive's delta scenarios
  and task counts, and reports empty lint findings with a `lint.skipped`
  sentence

#### Scenario: Newest archive wins
- **WHEN** `semdiff change my-change` runs and both
  `completed/2026-01-01-my-change/` and `completed/2026-02-01-my-change/`
  exist with no planned copy
- **THEN** the JSON `dir` names `completed/2026-02-01-my-change`

#### Scenario: Unknown change fails clearly
- **WHEN** `semdiff change nope` runs and neither `planned/nope/` nor any
  `completed/*-nope/` exists
- **THEN** it exits non-zero naming the missing change and both `planned/`
  and `completed/`

### Requirement: Dependency doctor with tiered installer
id: doctor-provisioning

The system SHALL provide `semdiff doctor` reporting tool availability —
git and difft required; rg and gh optional — with actionable hints,
exiting non-zero only when a required tool is missing. Where `--fix` is
given, the system SHALL install difftastic by trying Homebrew, then cargo,
then a prebuilt release binary into the plugin's `bin/` (else
`~/.local/bin`); network access SHALL occur only under `--fix`. The
release-binary path SHALL request a pinned release version rather than the
unversioned `releases/latest/download/` asset name, which difftastic
stopped publishing after 0.65.0 and which therefore 404s. The
release-binary path SHALL extract only an archive member that is a regular
file: a member named `difft` that is a symlink or any other non-regular
type SHALL be refused with a clear error and nothing extracted.

#### Scenario: Doctor reports without installing
- **WHEN** `semdiff doctor` runs without `--fix` on a machine missing difft
- **THEN** difft is reported as required-missing with an install hint, no
  network access occurs, and the exit code is non-zero

#### Scenario: A non-regular archive member is refused
- **WHEN** the release-binary installer encounters an archive whose only
  `difft` member is a symlink
- **THEN** nothing is extracted and the failure names the non-regular
  member, while an archive with a regular-file `difft` member extracts it

#### Scenario: The installer requests a pinned version
- **WHEN** the release-binary installer's download URL is inspected
- **THEN** it names a pinned release version rather than
  `releases/latest/download/`

### Requirement: Semantic review skill
id: review-skill

The plugin SHALL provide an `/s:review` skill that reviews local changes
against a base ref (default `main`, or a named base/head pair) by mapping
cohorts foundational-first, reasoning over the semdiff structural diff first and then
reading the bounded context the change touches, chasing changed signatures through `semdiff
context`, and reporting findings by cohort, each with one or more locations,
what, why, a concrete fix, and a severity of high, medium, or low. The
rendered report SHALL carry an effort score (1–5), a findings header reading
`## Findings: ✅ Ship it` when no finding is high or medium and
`## Findings: ❌ Fix required` otherwise, a summary table rating findings
with 🔴/🟠/🟡 severity dots, a collapsible walkthrough, and an explicit
list of what could not be verified.

A finding's primary location SHALL name the line its own fix would change —
never a symptom site in place of it. A further location SHALL name a site at
which the defect is visible: a line wrong in the same way, a line that shows
the mismatch on its own terms, or, where the defect is the conjunction of two
lines neither wrong alone, the line at which it surfaces at run time even
though that line is correct in isolation. This is the general
permission the packaging and description-drift cases rely on, so no other
requirement SHALL grant it separately. Where the same defect recurs at
more than one site in one file, the skill SHALL report one finding whose
locations name every recurring site in that file. Where it recurs in another
file, the skill SHALL report one finding per file, each with its own fix,
sharing one `group` id. No finding's locations SHALL name more than one path.

A `low`-severity finding SHALL be a real but minor defect — a swallowed or
silently-dropped error, a resource or file leak on a rare or cleanup path,
dead or duplicated code, a field or variable declared but never read, an
unstable or incorrect identity such as a list/row key derived from array
index instead of a stable id, or a blocking/synchronous call where the
surrounding context is async or event-driven. Pure preference SHALL NOT be reported as a finding at
any severity. A naming, style or formatting point SHALL be a `low`
`maintainability` finding only when it breaks a convention visible in the
same file or module, and the finding SHALL name that convention and one place
that follows it. A doc comment, README or changelog line that contradicts the
code SHALL be a `documentation` finding, rated `low`, or `medium` where it
misleads an API consumer. Those kinds SHALL NOT set the severity: the skill SHALL rate every
finding by what the defect does, so data loss, data corruption, a security
exposure, or a broken guarantee is `medium` or `high` even when it arrives as
one of the minor kinds — a swallowed error that loses a file is not `low`.
Because those four are categories rather than situations, every surface stating
the floor SHALL also name concrete instances a reviewer can recognise: a
success response that hides a failure, a cleanup path that drops the record and
leaves the data or the reverse, and an error path that loses the only copy.
Every surface that states the low rubric SHALL state that floor, and those
instances, beside it.
The skill SHALL run a breadth sweep, after judging new code and
applying the risk lenses, that revisits each changed file once more, end to
end, for a remaining low-severity defect of those kinds that the targeted
structural and signature-chasing passes above would not otherwise surface.

Where a pull request's title and description are available, the skill SHALL
check them against the diff in **both** directions and report a mismatch from
either as its own finding in the `description-drift` category, severity by the
normal rubric and its impact floor, judged on what the mismatch implies for
correctness or completeness — never a finding for a description that is merely
terse or informal. The first direction takes each concrete claim and asks
whether the diff supports, contradicts, or falls short of it. The second takes
the diff's substantial content — a new feature path, dependency, migration, or
public surface, or a behavioral change to an existing one — and asks what the
description never mentions; it SHALL be a distinct pass, because unmentioned
scope carries no claim for the first direction to iterate over. Every surface
stating this check SHALL name both directions, so a reviewer that opens no
reference file runs neither pass believing the other sufficed.

A `description-drift` finding whose drift is a property of the description
rather than of any one line SHALL carry its primary anchor alone. A further
location follows the general further-location permission stated above; this
requirement grants no separate rule for it.

Where a check applies to every diff that carries the thing it inspects and
its detail lives in a conditionally-loaded reference file, the check's name
SHALL be stated inline in `SKILL.md` — so that skipping the reference's read
degrades only the depth of guidance available, never the existence of the
check itself. This SHALL hold for the five new-code checks (a wrong quantity
measured, an escape hatch lapsing the guarantee, non-termination on hostile
input, a boundary disagreement, and a doc comment versus the actual code),
for the five downstream-impact checks (untouched callers, every match a
candidate, `--lang` missing extensionless scripts, changed constants as
contract changes, and uneven sibling sites), for the two call-site-value
checks (an unreachable guard and a comment the real call sites contradict),
and for the risk lenses, which already carry it.

Emoji SHALL appear at four sanctioned sites and nowhere else: the ✅/❌ verdict
marker, the 🔴/🟠/🟡 severity dots of the summary table, the ☕ of the posted
summary comment's `**☕ shipd** semantic review` brand line, and the 🔴/🟠/🟡
dot that prefixes a severity wherever a posted finding names its own severity —
the leading marker of an anchored inline comment, and each bullet of the summary
comment's folded-findings section. Both posting surfaces — `review_gate.py` and
the vendored review-gate workflow at
`plugins/s/integrations/copilot/copilot-review-gate.yml` — SHALL render that
dot, so one finding reads the same whichever surface posted it. The `--json`
payload SHALL stay free of emoji: the dot is added when a finding is rendered,
never carried in the machine object. Branding is shipd-only, and the skill SHALL
NOT modify the repo.

The skill SHALL additionally carry five judgement passes. It SHALL treat a
changed limit, bound, timeout, retry count, buffer size or threshold as a
contract change and chase its consumers through `semdiff context`, and it
SHALL compare two or more parallel implementations the diff touches against
each other, naming any hardening applied to one and not the other. It SHALL
judge every function, class, guard or helper the diff introduces against its
own stated purpose — whether it measures the quantity its limit governs,
whether an escape hatch lapses its guarantee, whether it terminates cheaply
on hostile input, and whether its boundaries and its doc comment agree. It
SHALL run the breadth sweep described above. It SHALL check the PR description against the diff as described above. It SHALL ask of each
finding it writes, at every severity, whether an existing test would fail if
that defect regressed, and SHALL report the gaps **rolled up per test file** —
one `test-coverage` finding per test file that should hold the missing tests,
naming each defect it would guard, anchored in that file at the nearest
related test's line and never at line 1. It SHALL NOT raise one such finding per finding: that count
scales with the findings themselves, so it buries the defects the check
exists to surface. A test file whose findings are all covered SHALL raise none.
The `--json` finding shape SHALL accept the `test-coverage` category.

The `--json` finding shape's taxonomy field SHALL be named `category`. The
name `cohort` SHALL denote only the architectural grouping `semdiff files`
emits, and the name `kind` SHALL denote only a file's added, deleted or
modified state in `semdiff diff`; no surface SHALL use either word for the
finding taxonomy.

The skill SHALL review an added file's inlined `content` with the rigour it
applies to a hunk, and SHALL NOT pass such a file on its path and line count
alone. Where `content_truncated` is true, it SHALL read the remainder.

The skill SHALL bind its rendered report and its posted summary comment to
the shipd documentation standard, referencing that standard by path rather
than restating any rule, and SHALL name one finding a "finding" throughout.
The harness command body for the review SHALL carry the same five
judgement passes as the skill, so the two surfaces do not drift.

#### Scenario: Blocking verdict matches severities
- **WHEN** a review yields one medium and one low finding
- **THEN** the header reads `## Findings: ❌ Fix required` and the summary
  table rates them 🟠 and 🟡

#### Scenario: A posted finding names its severity with its dot
- **WHEN** `review_gate.py post` renders an anchored inline comment for a high
  finding
- **THEN** the comment's leading severity marker carries 🔴 directly before the
  word `high`

#### Scenario: A folded finding carries the dot too
- **WHEN** the summary comment's folded-findings section renders a medium
  finding
- **THEN** that bullet's severity is prefixed with 🟠

#### Scenario: Both posting surfaces render the dot
- **WHEN** `plugins/s/skills/review/scripts/review_gate.py` and
  `plugins/s/integrations/copilot/copilot-review-gate.yml` are inspected
- **THEN** each renders an inline finding comment whose severity carries the
  matching 🔴/🟠/🟡 dot

#### Scenario: Machine mode for the gate
- **WHEN** the skill is invoked with `--json`
- **THEN** it emits only a JSON object — verdict `changes-requested` iff
  any finding is high or medium, else `pass`, with findings, optional
  spec_coverage, and could_not_verify arrays — and no emoji or prose; the
  final message's first character is `{` and its last is `}`

#### Scenario: The taxonomy field is named category
- **WHEN** a `--json` review emits a finding
- **THEN** the finding's taxonomy is carried on a `category` key, and no
  finding carries a `cohort` or `kind` key

#### Scenario: The architectural cohort keeps its name
- **WHEN** `semdiff files` output and the skill's reporting instructions are
  inspected
- **THEN** both still name the architectural grouping `cohort`, unchanged by
  the finding-taxonomy rename

#### Scenario: The skill binds the standard by reference
- **WHEN** `plugins/s/skills/review/SKILL.md` is inspected
- **THEN** it names `skills/document/references/standard.md` by path and
  restates none of that file's numbered core rules

#### Scenario: The harness body carries the same passes
- **WHEN** `plugins/s/harness/bodies/review.md` is inspected
- **THEN** it instructs the reviewer to chase changed constants, to compare
  parallel sites against each other, to judge newly added code on its own
  terms, to sweep each changed file once more for remaining low-severity
  defects, to check the PR description against the diff, and to roll test
  coverage up per test file

#### Scenario: A finding anchors at its fix site
- **WHEN** a defect's symptom is observable at a caller but the fix changes a
  different line
- **THEN** the finding's location names the line the fix would change, not
  the caller

#### Scenario: A recurring defect is one finding with every site
- **WHEN** the same defect recurs at more than one call site in one file
- **THEN** the review reports one finding whose locations name every
  recurring site in that file, not one finding per site

#### Scenario: A defect recurring across files is one finding per file
- **WHEN** the same defect recurs in two files
- **THEN** the review reports two findings, one per file, each with its own
  fix and both carrying the same `group` id

#### Scenario: A real minor defect is rated low, not waved through
- **WHEN** the diff carries a swallowed error, a dead or duplicated block, an
  unread field, or an index-derived list key
- **THEN** the review reports it as a low-severity finding rather than
  omitting it as style

#### Scenario: Pure style stays out of the findings
- **WHEN** a diff carries only a naming preference, a formatting choice, or
  other pure style difference with no functional effect and no convention in
  the same file or module that it breaks
- **THEN** the review reports no finding for it, at any severity

#### Scenario: A broken local convention is a low finding
- **WHEN** a new identifier uses snake_case in a module whose other
  identifiers all use camelCase
- **THEN** the review reports a `low` `maintainability` finding naming the
  convention and one identifier that follows it

#### Scenario: A changelog claim the code does not deliver is a finding
- **WHEN** a diff's CHANGELOG entry claims a fix the code does not make
- **THEN** the review reports a `documentation` finding at the changelog line

#### Scenario: The breadth sweep runs after the targeted passes
- **WHEN** a changed file carries a low-severity defect that sits beside a
  hunk rather than inside it — so the structural diff and signature-chasing
  passes would not surface it on their own
- **THEN** the breadth sweep still reports it, after the new-code judgement
  and risk-lens passes have run

#### Scenario: The five new-code check names survive a skipped reference read
- **WHEN** `plugins/s/skills/review/SKILL.md` is inspected outside its
  References table
- **THEN** all five new-code check names appear inline, so a reviewer that
  never opens `references/new-code-checks.md` still knows every check exists

#### Scenario: The extracted call-site check names survive the same way
- **WHEN** `plugins/s/skills/review/SKILL.md` is inspected outside its
  References table
- **THEN** the five downstream-impact check names and the two
  call-site-value check names appear inline too, so a reviewer that never
  opens `references/call-site-tracing.md` still knows every check exists

#### Scenario: The breadth sweep names its target categories
- **WHEN** `plugins/s/skills/review/SKILL.md`'s breadth-sweep step is inspected
- **THEN** it points at the severity rubric's low-severity categories as what to look for, not only at the structural passes it runs after

#### Scenario: A description claim the diff contradicts is a finding
- **WHEN** a pull request's description claims behavior the diff does not
  implement, falls short of, or exceeds
- **THEN** the review reports it as a `description-drift` finding, severity
  by the normal rubric

#### Scenario: Description-drift is scoped to reviews that saw a description
- **WHEN** no pull request title or description was available to the review
- **THEN** no `description-drift` finding is reported

#### Scenario: Impact overrides the kind that surfaced a defect
- **WHEN** a defect arrives as one of the low rubric's minor kinds — a
  swallowed error — but loses a file when the error fires
- **THEN** the review rates it `medium` or `high`, not `low`, so it blocks
  the merge

#### Scenario: The floor names recognisable instances
- **WHEN** any surface stating the impact floor is inspected
- **THEN** it names the success response that hides a failure, the cleanup path
  that drops the record and leaves the data or the reverse, and the error path
  that loses the only copy

#### Scenario: Both rubric surfaces state the impact floor
- **WHEN** `plugins/s/skills/review/SKILL.md` and
  `plugins/s/harness/bodies/review.md` are inspected
- **THEN** each states that the low list names kinds of defect rather than
  severities, and that impact floors a finding at `medium` or `high`

#### Scenario: Unmentioned scope is found by the second direction
- **WHEN** a pull request's description is accurate about what it claims but
  the diff also adds a feature path the description never mentions
- **THEN** the review reports a `description-drift` finding for the
  unmentioned scope, which checking each claim against the diff cannot reach

#### Scenario: Every description surface names both directions
- **WHEN** `plugins/s/skills/review/SKILL.md`,
  `plugins/s/harness/bodies/review.md`, and
  `plugins/s/skills/review/references/pr-description.md` are inspected
- **THEN** each names both directions of the check

#### Scenario: A description-level finding does not fan out to code sites
- **WHEN** a drift is a property of the description rather than of any
  particular line
- **THEN** the finding carries its primary anchor alone, with any further
  location governed by the general further-location permission rather than
  a separate description-drift rule

#### Scenario: Test-coverage findings roll up rather than multiplying
- **WHEN** a review writes four uncovered findings whose tests belong in two
  test files
- **THEN** it raises two `test-coverage` findings, one per test file naming
  the defects it would guard, each anchored at a related test's line, not four

#### Scenario: A fully covered cohort raises no test-coverage finding
- **WHEN** every finding in a cohort would already fail an existing test
- **THEN** no `test-coverage` finding is raised for that cohort's tests

#### Scenario: A run-time failure site qualifies as a further location
- **WHEN** a defect is the conjunction of two lines, neither wrong alone — a
  manifest omitting a file and the import that names it
- **THEN** the finding anchors at the fix site and names the importing line as
  a further location, because that is where the defect surfaces at run time

### Requirement: Spec-aware verification
id: spec-aware-review

Where a change is in scope, the skill SHALL verify the diff against
`semdiff change` output: classify every delta scenario as Met (citing the
satisfying hunk), Unmet, or Can't-tell; report each unmet scenario as a
high-severity spec-coverage finding; flag checked tasks with no supporting
change in the diff; and surface behavioral changes no requirement or task
describes as observations, not blockers.

A change is in scope when the user names one, when exactly one change exists
under `planned/`, or when the diff adds or edits a change directory under
`planned/` or `completed/`; in the last case the skill SHALL read the slug
from the directory name in the `files` output, stripping any leading
`YYYY-MM-DD-` date prefix. The spec-aware reference, the `SKILL.md`
references table, and the gate body under `plugins/s/harness/bodies/` SHALL
each state that three-part trigger.

#### Scenario: Unmet scenario tops the findings
- **WHEN** a delta scenario's behavior is absent from the structural diff
- **THEN** the review reports it as a high-severity spec-coverage finding
  and the verdict is Fix required

#### Scenario: An archived change in the diff is in scope
- **WHEN** a pull request's diff adds `.shipd/completed/2026-09-25-my-change/`
  and nothing sits under `planned/`
- **THEN** the review runs `semdiff change my-change` and reports a Spec
  coverage section for its scenarios

#### Scenario: Every trigger surface agrees
- **WHEN** `plugins/s/skills/review/references/spec-aware.md`,
  `plugins/s/skills/review/SKILL.md`, and
  `plugins/s/harness/bodies/review.md` are inspected
- **THEN** each names a change directory carried by the diff under
  `planned/` or `completed/` as a trigger, beside the named-change and
  single-planned-change triggers

### Requirement: Engine test coverage in ci
id: review-test-coverage

The semdiff script SHALL be covered by a unittest suite under
`plugins/s/skills/review/tests/` that builds fixture git repositories in
temporary directories, performs no network access, and is discovered by the
`ci` workflow. The `ci` workflow SHALL install difftastic before running
that suite, so the difft-gated assertions execute in the gating pipeline
rather than being skipped there. The suite SHALL cover the text engine
through the per-file parse-failure retry, which stays reachable, so the
fallback path ships tested even though no review may run wholly on it.

#### Scenario: ci installs difftastic and runs every assertion
- **WHEN** the ci workflow runs the review suite
- **THEN** difftastic is installed first and no test is skipped for its
  absence

#### Scenario: The text engine keeps its coverage
- **WHEN** the review suite runs
- **THEN** at least one test exercises the per-file parse-failure retry and
  asserts the `engine: "text"` stamp it produces

### Requirement: PR posting of a review verdict
id: gate-poster

`review_gate.py post <pr> --from <json|->` SHALL publish a `/s:review --json`
object to the named pull request via `gh`: upserting a single summary comment
identified by the hidden marker `<!-- shipd-semantic-review -->` (editing the
existing marker comment in place on re-runs, and recognizing the legacy marker
`<!-- am-semantic-review -->` on lookup while writing only the current one),
posting exactly one inline comment for every `high`- or `medium`-severity
finding any of whose `locations` anchors to a RIGHT-side commentable line of
the pull request diff, anchored at the first such location in `locations`
order, folding into the summary every
`low` finding and any finding none of whose locations anchor, retrying once with no inline comments if the review POST is rejected,
submitting that review with the event the `gate-review-event` requirement selects, and setting a commit status
with context `semantic-review` on the pull request's head SHA.

A finding declaring more than one location SHALL post no second inline
comment, and its one inline comment SHALL name every other location of the
finding on an `Also recurs at:` line, so a reader reaches the full recurrence
from the one posted comment and the room holds one task per finding. That
comment SHALL carry the identity the per-location scheme gives its anchored
site — the location's path and `what`, plus the location's index when the
finding declares more than one location — so a finding declaring exactly one
location, or anchored at `locations[0]`, keeps the identity it carried before.
Where `--room-agent` is passed, the comment's room task data SHALL carry the
finding's full `locations` list beside the anchored `path` and `line`.

Where a multi-location finding is folded into the summary's "Additional
findings" or "Already there, reached by this change" section, its bullet SHALL
name `locations[0]` and then every other location on an `Also recurs at:`
line, so every location appears somewhere in the posted text. The summary
table row MAY keep the compact `(+N more)` form.

An anchored inline comment's leading severity marker SHALL carry the severity's
🔴/🟠/🟡 dot directly before the severity word, and each bullet of the summary
comment's folded-findings section SHALL carry that same dot before its severity.
The marker's literal format SHALL live in exactly one place, shared by the body
renderer and by `parse_severity`, so the pair cannot drift. `parse_severity`
SHALL read a severity whether or not the marker carries the dot, so a finding
comment posted before this change is still classified rather than reported as
unparseable.

A `low` finding SHALL NOT be posted as an inline comment, whatever its
locations: an inline comment opens a review thread that a repository requiring
conversation resolution would let block a merge the rubric says a `low` never
blocks, so the poster folds it into the summary as the CI gate workflow does.

Where a `high`- or `medium`-severity finding declares its fix confident and supplies a replacement covering
one or more contiguous whole lines that anchor `locations[0]` to a RIGHT-side
commentable line, that location's inline comment SHALL carry the replacement
as a committable `suggestion` block so the fix can be applied without
retyping. A suggestion SHALL NOT attach to any location other than
`locations[0]` — a suggestion is a single-range edit that cannot replay
identically across sites whose surrounding code differs. A finding whose
replacement is absent, covers part of a line, spans a discontiguous range, or
whose one inline comment anchors at a location other than `locations[0]`
SHALL render as prose instead. Emitting a
suggestion SHALL NOT change the comment's leading severity marker, and the
`--json` mode SHALL stay free of emoji and prose.

#### Scenario: The marker round-trips with its dot
- **WHEN** an inline body is rendered for each of `high`, `medium` and `low` and
  read back with `parse_severity`
- **THEN** each body's marker carries the matching dot and each parse returns
  the severity it was rendered from

#### Scenario: A dotless marker still parses
- **WHEN** `parse_severity` reads an inline comment body whose marker carries no
  dot, as posted before this change
- **THEN** it returns that body's severity rather than nothing

#### Scenario: A confident whole-line fix becomes committable
- **WHEN** a `medium` finding declares its fix confident with a replacement covering
  contiguous whole lines that anchor `locations[0]` to the diff
- **THEN** its inline comment contains a `suggestion` fenced block carrying
  that replacement

#### Scenario: A multi-line replacement is supported
- **WHEN** a confident finding's replacement covers more than one contiguous
  whole line
- **THEN** the suggestion block carries every one of those lines

#### Scenario: An unanchorable fix stays prose
- **WHEN** a finding declares its fix confident but none of its locations
  anchor to a RIGHT-side commentable line
- **THEN** it is folded into the summary and carries no suggestion block

#### Scenario: A partial-line fix stays prose
- **WHEN** a confident finding's replacement covers part of a line rather than
  whole lines
- **THEN** its comment carries no suggestion block

#### Scenario: The severity marker is unchanged by a suggestion
- **WHEN** an inline comment carries a suggestion block
- **THEN** its body still opens with the shared severity marker that
  `parse_severity` reads

#### Scenario: Pass verdict posts green
- **WHEN** `post` publishes a `pass` verdict to a pull request that carries no
  marker comment yet
- **THEN** a summary comment carrying the marker is created and the head SHA's
  `semantic-review` status state is `success`

#### Scenario: Red verdict anchors findings inline
- **WHEN** `post` publishes a `changes-requested` verdict whose `high` and
  `medium` findings each name one location that anchors to the diff
- **THEN** one inline comment is posted per finding at its anchored location

#### Scenario: Re-post updates instead of stacking
- **WHEN** `post` runs twice for the same pull request
- **THEN** the second run edits the existing marker summary comment rather
  than creating a second one

#### Scenario: Legacy-marker summary is updated, not duplicated
- **WHEN** a pull request already carries a summary comment with the legacy
  marker
- **THEN** `post` edits that comment in place and writes only the current
  marker

#### Scenario: High-only greens over mediums
- **WHEN** `post` runs with `--disposition high-only` over a review carrying
  only medium and low findings
- **THEN** the commit status is `success`

#### Scenario: High-only stays red on a high
- **WHEN** `post` runs with `--disposition high-only` over a review carrying
  one high finding
- **THEN** the commit status is `failure`

#### Scenario: None is always green and stays honest
- **WHEN** `post` runs with `--disposition none` over a review carrying a
  `changes-requested` verdict
- **THEN** the commit status is `success` and the findings still render in
  full

#### Scenario: A multi-location finding posts one comment
- **WHEN** a `medium` finding's `locations` array names
  `public/js/ui/progress.js:90` and `public/js/ui/progress.js:92`, both on
  RIGHT-side commentable lines
- **THEN** the poster submits one inline comment for the finding, anchored at
  line 90, whose body carries `Also recurs at: public/js/ui/progress.js:92`
  and the identity marker a single-location finding at that path and `what`
  would carry

#### Scenario: An off-diff first location anchors at the next site
- **WHEN** a confident finding's `locations[0]` does not anchor and its
  `locations[1]` does
- **THEN** one inline comment is posted at `locations[1]`, its
  `Also recurs at:` line names `locations[0]`, and it carries no suggestion
  block

#### Scenario: One room task per finding
- **WHEN** `post --room-agent <name>` publishes a finding with two anchorable
  locations
- **THEN** exactly one inline comment carries a room Message, and its data
  part's `locations` lists both sites

#### Scenario: A partly-anchorable multi-location finding keeps its anchorable site
- **WHEN** a finding's `locations` array names one site that anchors and one
  that does not
- **THEN** the poster posts an inline comment for the anchorable site alone,
  and the finding is not folded into the summary's "Additional findings"
  section

#### Scenario: A fully off-diff multi-location finding is folded whole
- **WHEN** none of a finding's `locations` anchor to a RIGHT-side commentable
  line
- **THEN** the finding is folded into the summary's "Additional findings"
  section and no inline comment is posted for it

#### Scenario: A folded finding names every location
- **WHEN** a finding with locations `z.py:99`, `y.py:88` and `x.py:77` is
  folded into "Additional findings"
- **THEN** its bullet names `z.py:99` and carries
  `Also recurs at: y.py:88, x.py:77`

#### Scenario: A low finding on a diff line folds into the summary
- **WHEN** `post` publishes a `low` finding whose location anchors to a
  RIGHT-side commentable line
- **THEN** no inline comment is posted for it and it appears in the summary's
  "Additional findings" section with its 🟡 dot

### Requirement: Required-check protection verb
id: required-check-protect

`review_gate.py protect` SHALL read the default branch's protection,
union `semantic-review` into the required status checks, set
`required_conversation_resolution` to true, and write back preserving
`strict` and every other protection field; `protect --remove` SHALL
remove the check and clear the conversation-resolution requirement the
same way.

The write SHALL express the required status checks as `checks`, carrying one
entry per context with an explicit `app_id` of null, rather than as the legacy
`contexts` field. A null `app_id` states that any source may report the check,
which is what lets a status posted by a person — a review produced by hand when
the configured reviewer could not run — satisfy the requirement. Writing
`contexts` leaves that to GitHub's own translation, so the same outcome held
only by accident and said nothing about the intent; a branch whose check is
pinned to one app silently ignores every status from any other source.

If the protection read reports the branch as not protected (the
404 an unprotected branch returns), then `protect` SHALL create the
protection instead of failing: a write whose required status checks are
`strict` false and one `semantic-review` check with a null `app_id`, with
conversation resolution required and every other protection field null or
absent. Any other protection-read failure SHALL still fail the verb. Both
directions SHALL be idempotent — already in the desired
state means no write and exit zero — and the verb SHALL print the
resulting contexts and conversation-resolution state.

#### Scenario: The write names any app as the reporting source
- **WHEN** `protect` builds its protection write
- **THEN** the body carries a `checks` list whose `semantic-review` entry has
  an `app_id` of null, and carries no legacy `contexts` field

#### Scenario: Protect adds the check and the resolution requirement
- **GIVEN** required contexts `["ci"]` and conversation resolution off
- **WHEN** `protect` runs
- **THEN** the required checks become `ci` and `semantic-review`, conversation
  resolution is required, and `strict` is preserved

#### Scenario: Remove restores the prior gate
- **WHEN** `protect --remove` runs on a protected branch
- **THEN** `semantic-review` leaves the required checks and conversation
  resolution is no longer required

#### Scenario: Unprotected branch gains minimal protection
- **GIVEN** a default branch whose protection read returns the
  not-protected 404
- **WHEN** `protect` runs
- **THEN** protection is created requiring `semantic-review` with `strict`
  false and a null `app_id`, conversation resolution required, and the verb
  prints the resulting state

#### Scenario: Other read failures still fail
- **WHEN** the protection read fails for any reason other than the
  not-protected 404
- **THEN** the verb fails naming the read error, and no write is performed

### Requirement: Skill post-to-PR flow
id: skill-post-flow

Where the review's target is a named pull request — a pull request URL, a
`#<number>` or a bare number, or a branch the invoker points at a pull request —
the `/s:review` skill SHALL review that pull request's head against its base
with merge-base semantics, emit the machine verdict, and publish it via the
poster without being asked to. Where the invocation names no pull request, the
skill SHALL review locally and SHALL post nothing.

The skill SHALL pass the disposition scope and the model tier through to the
poster only where the invoker supplied them. A default posted review therefore
carries no `--disposition` flag, so the poster's own default scope `all` maps the
`semantic-review` commit status severity-honestly.

Where the invoker asks for the posted findings to be dispositioned — a driving
session declaring a disposition scope, or the user asking for the findings to be
implemented or answered — the skill SHALL run the disposition loop by scope and
SHALL finish by running the gate's resolve verb. Under `all`, the loop SHALL
cover every posted finding regardless of severity: implement the suggestion when
it is correct, by editing, committing and pushing, or by the finding's
committable suggestion having been applied on the pull request, which counts as
the same implement branch and needs no separate reply; otherwise reply on the
finding's thread with the concrete reason via the gate's reply verb, never
leaving a finding with neither. Under `high-only`, the loop SHALL implement or
answer only the high-severity findings, re-reviewing and re-posting after any
push, and SHALL then run the gate's autoreply verb over the remaining threads.
Under `none`, the loop SHALL perform no per-finding judgment and SHALL run the
autoreply verb over every gate thread.

Where no such ask was made, the skill SHALL implement no finding, author no
reply, run neither the autoreply verb nor the resolve verb, and SHALL leave every
posted thread open for the pull request's owner to action and resolve.

Every posted review SHALL report the posted status state, the summary comment
URL, and the acting disposition scope when it is not `all`; where the
disposition loop ran, it SHALL additionally report the unresolved count, which
SHALL be zero on a completed disposition.

The two surfaces that cannot read a file under `skills/review/references/` —
`plugins/s/harness/bodies/review.md` and `plugins/s/harness/references/review.md`
— SHALL state the same posting default and the same opt-in disposition rule in
their own bodies.

#### Scenario: A named pull request is posted to without being asked
- **WHEN** the skill is invoked naming a pull request by URL and the user asks
  for nothing beyond the review
- **THEN** the verdict is published to that pull request through the poster, with
  no `--disposition` flag, and the `semantic-review` status is `success` iff the
  verdict is `pass`

#### Scenario: A local review still posts nothing
- **WHEN** the skill is invoked naming no pull request
- **THEN** the review ends at the rendered report, and no `gh` write is performed

#### Scenario: A default posted review leaves the threads open
- **WHEN** a posted review runs with no disposition asked for
- **THEN** no finding is implemented, no reply is authored, neither the autoreply
  verb nor the resolve verb runs, and every posted thread is left unresolved

#### Scenario: An unimplemented finding still needs a reason
- **GIVEN** the invoker asked for the findings to be dispositioned under scope
  `all`
- **WHEN** a posted finding is neither implemented nor carries an applied
  suggestion
- **THEN** the flow replies on its thread with the concrete reason before
  resolving

#### Scenario: Sensible suggestion is implemented before merge
- **GIVEN** the invoker asked for the findings to be dispositioned under scope
  `all`
- **WHEN** a posted finding's fix is correct
- **THEN** the fix is edited, committed and pushed, and the review is re-run and
  re-posted against the new head

#### Scenario: An applied suggestion needs no reply
- **WHEN** a posted finding's committable suggestion has been applied on the pull
  request and the disposition loop runs under scope `all`
- **THEN** that finding is treated as implemented, no reply is required on its
  thread, and the completed disposition still reports an unresolved count of zero

#### Scenario: High-only spends judgment only on highs
- **GIVEN** a posted review carrying one high finding and two medium findings,
  and a driving session declaring scope `high-only`
- **WHEN** the disposition loop runs
- **THEN** the high finding is implemented or answered individually, the autoreply
  verb covers the medium threads, and the resolve verb reports an unresolved
  count of zero

#### Scenario: None costs no disposition judgment
- **GIVEN** a driving session declaring scope `none`
- **WHEN** the disposition loop runs
- **THEN** no finding receives an individually authored disposition, the autoreply
  verb covers every gate thread, and the resolve verb reports an unresolved count
  of zero

#### Scenario: The reference-free surfaces carry the default
- **WHEN** `plugins/s/harness/bodies/review.md` and
  `plugins/s/harness/references/review.md` are inspected
- **THEN** neither instructs the reviewer to post only on an explicit request,
  and each states that a named pull request is posted to by default while
  dispositioning and resolving are opt-in

### Requirement: Poster test coverage in ci
id: gate-test-coverage

The `review_gate.py` script SHALL be covered by a unittest suite under
`plugins/s/skills/review/tests/` that injects a fake `gh` command seam,
performs no network access, and covers marker upsert versus create, inline
anchor computation from patch text, status state mapping including the
per-disposition-scope mapping and provenance lines, the no-inline
fallback, protect add/remove idempotency, and the autoreply verb's
severity selection, idempotent re-run, and round-trip between the inline
body renderer and the severity parser; the suite SHALL be discovered by
the existing `ci` review-tests step.

#### Scenario: ci discovers the poster suite
- **WHEN** the ci workflow's review test step runs
- **THEN** the poster tests run via unittest discovery with no network
  access and pass

### Requirement: Finding-thread reply verb
id: thread-reply-verb

`review_gate.py reply <pr> <comment-id> --body <text>` SHALL post a reply
onto the finding thread rooted at the given review comment, through the
same injectable `gh` seam as the poster, and SHALL print the created
reply's URL. An unknown PR or comment id SHALL exit non-zero.

#### Scenario: Push-back lands on the thread
- **WHEN** `reply 54 12345 --body "Deferred: pagination cap is documented"`
  runs
- **THEN** the thread rooted at comment 12345 gains that reply and its URL
  prints

### Requirement: Evidence-gated thread resolution
id: thread-resolution-verb

`review_gate.py resolve <pr>` SHALL resolve only review threads whose root
comment the gate authored, and only those carrying disposition evidence —
a reply exists on the thread, or the PR gained a commit after the thread
was created. Threads without evidence SHALL be listed as undispositioned
and the verb SHALL exit non-zero, resolving nothing else silently.
`resolve <pr> --check` SHALL mutate nothing, print `unresolved=<n>`
counting unresolved gate-authored threads, and exit zero only when the
count is zero. Human-authored threads SHALL never be touched.

#### Scenario: Replied thread resolves
- **GIVEN** a gate-authored thread carrying a push-back reply
- **WHEN** `resolve` runs
- **THEN** that thread is resolved

#### Scenario: Undispositioned thread refuses
- **GIVEN** a gate-authored thread with one comment and no later commit
- **WHEN** `resolve` runs
- **THEN** the thread is listed as undispositioned, left unresolved, and
  the exit code is non-zero

#### Scenario: Check counts without mutating
- **GIVEN** two unresolved gate-authored threads
- **WHEN** `resolve --check` runs
- **THEN** `unresolved=2` prints, nothing is resolved, and the exit code
  is non-zero

#### Scenario: Human threads are untouched
- **WHEN** `resolve` runs on a PR carrying an unresolved human-authored
  thread
- **THEN** that thread is neither resolved nor counted

### Requirement: Auto-disposition reply verb
id: auto-disposition-verb

`review_gate.py autoreply <pr> --disposition <scope>` SHALL, through the
same injectable `gh` seam as the poster, post a canonical policy reply
onto gate-authored, unresolved finding threads that carry no reply yet,
where `<scope>` is `high-only` or `none`: under `high-only` it SHALL
reply only to threads whose root comment's severity — parsed from the
gate's own inline-body format, whose leading severity marker SHALL be
shared as one constant with the body renderer — is `medium` or `low`,
leaving `high` and unparseable roots untouched and reporting them; under
`none` it SHALL reply to every such thread without consulting severity.
The default reply body SHALL name the acting disposition scope and MAY be
overridden with `--body <text>`. The verb SHALL print `replied=<n>`,
SHALL skip threads already carrying a reply so re-runs are idempotent,
SHALL never touch human-authored threads, and SHALL exit zero on a
successful pass.

#### Scenario: High-only replies below the threshold
- **GIVEN** unreplied gate-authored threads rooted at one high, one
  medium, and one low finding comment
- **WHEN** `autoreply <pr> --disposition high-only` runs
- **THEN** the medium and low threads each gain a reply naming the
  policy, the high thread is untouched, and `replied=2` prints

#### Scenario: None replies to everything
- **WHEN** `autoreply <pr> --disposition none` runs over three unreplied
  gate-authored threads of mixed severity
- **THEN** all three threads gain the policy reply and `replied=3` prints

#### Scenario: Re-run is idempotent
- **GIVEN** a thread already carrying an autoreply
- **WHEN** `autoreply <pr> --disposition none` runs again
- **THEN** that thread gains no second reply and `replied=0` prints

#### Scenario: Unparseable root is left for judgment
- **GIVEN** a gate-authored thread whose root body does not start with
  the gate's severity marker
- **WHEN** `autoreply <pr> --disposition high-only` runs
- **THEN** the thread is untouched and reported as unparsed

### Requirement: Summary comment brand mark
id: summary-brand-mark

When `review_gate.py post` renders the marker-tagged summary comment, the system SHALL open the comment's visible body with the brand line `**☕ shipd** semantic review` — after the hidden `<!-- shipd-semantic-review -->` marker and before the `## Findings:` verdict header — on fresh posts and in-place re-post edits alike, leaving the marker line itself byte-identical. When the `SHIPD_REVIEW_BYLINE` environment variable holds a one-line value, the system SHALL render that value verbatim as its own paragraph between the brand line and the verdict header, and once under the submitted review's speaker heading; an unset, blank or multi-line value SHALL render nothing.

#### Scenario: Summary opens with the brand line
- **WHEN** the summary body is rendered for any review JSON with `SHIPD_REVIEW_BYLINE` unset
- **THEN** the first non-blank line after the hidden marker is `**☕ shipd** semantic review`, and the `## Findings:` verdict header follows it

#### Scenario: Machine surfaces stay unbranded
- **WHEN** `post` sets the commit status for a review
- **THEN** the status context is exactly `semantic-review`, with no brand mark in the context or the hidden marker

### Requirement: Review-start difftastic auto-fix
id: review-difft-autofix

When the `/s:review` skill begins a review and `semdiff doctor` reports `difft`
missing, the skill SHALL run the tiered installer (`semdiff doctor --fix`) once before
any analysis and re-run `semdiff doctor` afterwards — reaching the network
solely through `--fix`, preserving the installer's network invariant. If
`difft` is still missing after that attempt, then the skill SHALL stop
without reviewing, reporting prominently that difftastic is required, how
to install it manually, and that no verdict was produced. It SHALL NOT
complete the review on the text engine: a review the engine could not
judge syntax-aware is one nobody can reproduce, and reporting it as a
review is worse than reporting nothing. The installer is attempted at most
once per review.

#### Scenario: Successful auto-install restores the syntax-aware engine
- **WHEN** a review starts with `difft` absent and the tiered installer
  succeeds
- **THEN** the review proceeds on the syntax-aware engine with no
  degradation notice

#### Scenario: Failed auto-install stops the review
- **WHEN** a review starts with `difft` absent and the tiered installer
  leaves it missing
- **THEN** the skill stops without analysing, reports that difftastic is
  required with a manual install hint, and produces no verdict

#### Scenario: Present difft skips the installer
- **WHEN** a review starts with `difft` already on PATH
- **THEN** the installer is not invoked and the review proceeds directly

### Requirement: Skill reference loading
id: review-skill-references

The `/s:review` skill SHALL carry its condition-gated guidance in reference
files under `plugins/s/skills/review/references/` rather than inline in its
`SKILL.md`, and `SKILL.md` SHALL name every file in that directory by its
`${CLAUDE_PLUGIN_ROOT}` path beside the condition under which the skill reads
it. The spec-aware verification guidance, the `--json` machine output guidance,
and the PR posting guidance SHALL each occupy one such file, read only when a
planned change is in scope, when `--json` is requested, and when a pull request
is in scope for the review, respectively. The posting reference SHALL carry the
resolution of a named pull request into a base and a head, so `SKILL.md` names
that flow rather than restating it.

Guidance that runs on every review SHALL stay inline in `SKILL.md`: the
workflow steps, the severity rubric, the presentation shape, the review-start
difftastic probe and its degradation ladder, the base-freshness block, and the
guardrails, the orchestration flow, and the one-command rule. `SKILL.md` SHALL stay under 400 lines; this requirement owns that
ceiling, and no other requirement SHALL restate the figure.

Each reference file SHALL open with a level-1 title and state its own load
condition, so a file read on its own explains why it was read. Moving guidance
into a reference SHALL NOT change that guidance's substance.

#### Scenario: Every reference is reachable from the skill
- **WHEN** `plugins/s/skills/review/SKILL.md` is inspected
- **THEN** it names every file under `plugins/s/skills/review/references/` by
  path, and every reference path it names resolves to an existing file

#### Scenario: The posting reference is loaded on a pull request
- **WHEN** the References table row for `posting.md` is compared with that
  file's own condition sentence
- **THEN** both state that the file is read when a pull request is in scope for
  the review, rather than when posting was explicitly requested

#### Scenario: Conditional guidance left the skill body
- **WHEN** `plugins/s/skills/review/SKILL.md` is inspected
- **THEN** it carries no `## Machine output mode`, `## Posting to a PR`, or
  `## Spec-aware review` section, and the three reference files carry that
  guidance instead

#### Scenario: Hot-path guidance stayed inline
- **WHEN** `plugins/s/skills/review/SKILL.md` is inspected
- **THEN** the workflow steps, the high/medium/low severity rubric, the
  `semdiff doctor` difft probe, and the base-freshness block are present in the file
  itself, behind no reference

#### Scenario: The skill body fits the ceiling
- **WHEN** `plugins/s/skills/review/SKILL.md` is measured
- **THEN** it is under 400 lines

#### Scenario: A reference states its own trigger
- **WHEN** a file under `plugins/s/skills/review/references/` is read on its own
- **THEN** its opening lines give a level-1 title and the condition under which
  the skill loads it

#### Scenario: The other rubric surfaces are untouched
- **WHEN** `plugins/s/integrations/copilot/SKILL.md` and
  `plugins/s/harness/bodies/review.md` are inspected
- **THEN** neither references a file under `plugins/s/skills/review/references/`,
  since neither runs where `${CLAUDE_PLUGIN_ROOT}` resolves

### Requirement: Risk lenses
id: review-risk-lenses

The `/s:review` skill SHALL carry five risk lenses alongside its existing
judgement passes — security, performance, stability, data integrity, and
packaging — expressed as six triggers: secret or credential exposure,
authorization boundary, unbounded work, resource release, migration
reversibility, and packaging and dependency manifests. The
triggers SHALL be stated inline in `SKILL.md`, read on every review, and SHALL
NOT be gated on a cohort, a file type, or any other condition. The detailed
guidance and worked examples for the lenses SHALL live in
`plugins/s/skills/review/references/risk-lenses.md`, read when a trigger fires.

That reference file SHALL state those same two counts in its own header and
SHALL carry one section per trigger, so a reviewer opening it is never told to
expect a different number from the one it documents. Its header stated "Five
triggers, four lenses" — both figures wrong, and transposed — while
documenting six sections, and it stayed that way through every version of this
skill because nothing compared the header to the sections.

A finding of secret or credential exposure, or of an authorization boundary
reached without the caller's scope check, SHALL carry severity `high`
regardless of the reviewer's confidence. Findings from the remaining triggers
SHALL rate on the existing high, medium and low rubric with no floor.

A packaging finding that a file the diff adds is omitted from what the manifest
publishes SHALL anchor at the manifest — the line a fix would change — and
SHALL name the importing line as a further location under the general
further-location permission the review skill states, because the import is the
line at which the omission surfaces at run time — the import itself is correct,
and that is why it qualifies under the run-time shape rather than by being
wrong on its own terms.

The `--json` finding taxonomy SHALL accept the values `security`,
`performance`, `stability`, and `data-integrity` in addition to those it
already accepts.

Both surfaces that cannot read a reference file — the harness command body at
`plugins/s/harness/bodies/review.md` and the vendored template at
`plugins/s/integrations/copilot/SKILL.md` — SHALL carry the lens guidance and
the exposure severity floor inline.

#### Scenario: Every trigger is inline and ungated
- **WHEN** `plugins/s/skills/review/SKILL.md` is inspected
- **THEN** all six triggers appear in the workflow itself, and no trigger is
  stated only in the References table or only in a reference file

#### Scenario: A leaked credential is high
- **WHEN** a review finds a new literal, log line, or error message carrying a
  key, token, or personal data
- **THEN** the finding's severity is `high` and the verdict is Fix required

#### Scenario: An unguarded authorization boundary is high
- **WHEN** a review finds a new route, handler, or query reaching data without
  the caller's scope check
- **THEN** the finding's severity is `high`

#### Scenario: The remaining lenses carry no floor
- **WHEN** a review finds an unbounded loop whose cost the reviewer judges
  minor
- **THEN** the finding may rate `low` or `medium`, since only the two exposure
  triggers carry a floor

#### Scenario: The taxonomy accepts the lens values
- **WHEN** a `--json` review emits a finding from the data-integrity trigger
- **THEN** `data-integrity` is a value the finding shape accepts

#### Scenario: The reference-free surfaces carry the lenses inline
- **WHEN** `plugins/s/harness/bodies/review.md` and
  `plugins/s/integrations/copilot/SKILL.md` are inspected
- **THEN** each names all six triggers and the exposure severity floor in its
  own body, referencing no file under `skills/review/references/`

#### Scenario: The new reference is pinned like the others
- **WHEN** the review skill's test suite runs
- **THEN** `risk-lenses.md` is named in the References table, its path
  resolves, and its `Load when` cell and its condition sentence share at least
  the required content words

#### Scenario: The skill body still fits the ceiling
- **WHEN** `plugins/s/skills/review/SKILL.md` is measured
- **THEN** it is within the line ceiling `review-skill-references` owns

#### Scenario: A new file the manifest never publishes is a finding
- **WHEN** the diff adds a module and requires it, while the manifest's
  published-paths allowlist still omits it
- **THEN** the review reports it, since the published artifact lacks the
  module even though the repository's own tests pass

#### Scenario: A dependency only the lockfile declares is a finding
- **WHEN** code requires a package that the lockfile carries transitively but
  the manifest never declares
- **THEN** the review reports it against the manifest's omission

#### Scenario: Lockfile churn alone is not a finding
- **WHEN** a lockfile changes hashes or ordering with no dependency added,
  removed, or re-ranged
- **THEN** the review reports nothing for it

#### Scenario: A file-not-shipped finding names the import too
- **WHEN** the diff adds a module, requires it from an entry point, and the
  manifest's published-files allowlist omits it
- **THEN** the finding's primary location is the manifest and its locations
  also name the importing line

#### Scenario: The reference file's header matches what it documents
- **WHEN** `plugins/s/skills/review/references/risk-lenses.md` is inspected
- **THEN** its header states six triggers and five lenses, and the file carries
  one `##` section per trigger `SKILL.md` names

### Requirement: Taxonomy parity across payload surfaces
id: review-taxonomy-parity

The `--json` finding payload is documented on two surfaces: the plugin skill's
reference at `plugins/s/skills/review/references/json-output.md`, and the
harness command reference at `plugins/s/harness/references/review.md`, which
ships to every harness declaring the `file-references` feature. Both SHALL
state the same taxonomy field name and the same set of accepted values, and a
test SHALL assert that equality so a value added to one cannot silently skip
the other.

#### Scenario: Both payload surfaces accept the same values
- **WHEN** the taxonomy enums of the plugin reference and the harness
  reference are compared
- **THEN** the two value sets are equal, and both name the field `category`

#### Scenario: A value added to one surface alone fails the pin
- **WHEN** a taxonomy value is added to the plugin reference and not to the
  harness reference
- **THEN** the parity test fails, naming the values present on one surface and
  absent from the other

#### Scenario: The harness reference carries the values it had drifted behind
- **WHEN** `plugins/s/harness/references/review.md` is inspected
- **THEN** its taxonomy accepts `test-coverage`, `security`, `performance`,
  `stability` and `data-integrity` alongside the values it already carried

### Requirement: Static analysis subcommand
id: review-lint-subcommand

The system SHALL provide `semdiff lint <base> [<head>]`, resolving its
endpoints exactly as `diff` and `files` do, and emitting a single JSON object
carrying the resolved `base`, `head` and `mode`, a `linters` list, and a
`summary`.

The subcommand SHALL detect a linter when its conventional marker file is
present **and** its binary resolves, checking `node_modules/.bin/<tool>` from
the repository root before `PATH`. It SHALL detect `ruff` (`ruff.toml`,
`.ruff.toml`, or a `[tool.ruff]` section in `pyproject.toml`), `flake8`
(`.flake8`, or a `[flake8]` section in `setup.cfg` or `tox.ini`), `pylint`
(`.pylintrc`, or a `[tool.pylint]` section in `pyproject.toml`) and `eslint`
(any `eslint.config.*` or `.eslintrc*`). A marker present with no resolvable
binary SHALL be reported with state `unavailable` rather than omitted.

The subcommand SHALL execute only an argv it constructs itself, requesting each
linter's machine-readable format, and SHALL run each linter over **only** the
changed paths whose extension that linter owns — `.py` for the three Python
linters, and the JavaScript and TypeScript extensions for `eslint`. A detected
linter owning no changed path SHALL be reported with state `skipped` and SHALL
NOT run. No linter SHALL receive a fix or write flag.

The subcommand SHALL NOT execute a repository-defined script by default. A
`lint` script declared in `package.json` SHALL be reported with state
`not-run`, and SHALL be executed only where the resolved configuration's `lint`
key declares `run_scripts` true.

Each `linters` entry SHALL carry the linter's `name`, its `state` (one of
`ran`, `unavailable`, `skipped`, `not-run`, `failed`), the `argv` executed when
one was, and its `findings`, each with `path`, `line`, `rule`, `message` and
`severity`. Each linter SHALL run under a per-linter timeout. A timeout, a
crash, or output that does not parse SHALL set state `failed` with a captured
stderr excerpt, and the subcommand SHALL still exit `0` — a failing linter
never blocks a review.

#### Scenario: A detected linter runs over changed paths only
- **WHEN** `semdiff lint` runs in a repository carrying a `ruff.toml`, with
  `ruff` resolvable and two changed Python files among several unchanged ones
- **THEN** the entry for `ruff` has state `ran`, its `argv` names only the two
  changed paths, and its findings carry `path`, `line`, `rule`, `message` and
  `severity`

#### Scenario: A marker without a binary is reported, not dropped
- **WHEN** a repository carries a `.flake8` file and `flake8` resolves on
  neither `node_modules/.bin` nor `PATH`
- **THEN** the `flake8` entry is present with state `unavailable`, and the exit
  code is `0`

#### Scenario: A detected linter owning no changed path is skipped
- **WHEN** `eslint` is detected and the diff changes only Python files
- **THEN** the `eslint` entry has state `skipped` and no `argv` is executed

#### Scenario: A repo script is not run without the opt-in
- **WHEN** `package.json` declares a `lint` script and the resolved
  configuration does not declare `lint.run_scripts` true
- **THEN** the entry has state `not-run` and no script is executed

#### Scenario: The opt-in permits the script
- **WHEN** the resolved configuration declares `lint.run_scripts` true and
  `package.json` declares a `lint` script
- **THEN** the script is executed and its entry reports the state of that run

#### Scenario: A failing linter degrades rather than blocks
- **WHEN** a detected linter exceeds its timeout or emits output that does not
  parse
- **THEN** its entry has state `failed` carrying a stderr excerpt, and
  `semdiff lint` exits `0`

#### Scenario: The project's own install wins
- **WHEN** both `node_modules/.bin/eslint` and a `PATH` `eslint` resolve
- **THEN** the executed `argv` names the `node_modules/.bin` binary

### Requirement: Linter output in the review
id: review-lint-step

The `/s:review` skill SHALL carry an inline workflow step directing the
reviewer to run `semdiff lint` over the same endpoints as the diff and to read
its output, with the detailed guidance in
`plugins/s/skills/review/references/linters.md` named by its
`${CLAUDE_PLUGIN_ROOT}` path beside its load condition. The inline step SHALL
state that a linter finding is corroboration the reviewer weighs, reported only
where it bears on the change, and never promoted to a review finding
automatically.

#### Scenario: The step is inline and the detail is referenced
- **WHEN** `plugins/s/skills/review/SKILL.md` is inspected
- **THEN** it carries the `semdiff lint` step in the workflow itself and names
  `linters.md` in the References table with its load condition

#### Scenario: A linter hit is not automatically a finding
- **WHEN** the skill's linter step is read
- **THEN** it states that a linter finding is weighed as corroboration and
  reported only where it bears on the change

#### Scenario: The skill body still fits the ceiling
- **WHEN** `plugins/s/skills/review/SKILL.md` is measured
- **THEN** it is within the line ceiling `review-skill-references` owns

### Requirement: Incremental gate review
id: review-incremental

Each inline finding comment the poster renders SHALL carry a hidden identity
marker of the form `<!-- shipd-finding <hash> -->`, where `<hash>` is the first
twelve hexadecimal characters of the SHA-256 of the finding's `location` path,
a newline, and its `what` text lowercased with whitespace runs collapsed to a
single space. The marker SHALL be the body's last element, never its first, so
the severity marker stays the opening token `parse_severity` reads. The hash
SHALL NOT incorporate a line number, so a finding whose line moved still
matches. A finding declaring more than one location SHALL additionally add
the location's index to the hashed text for every location after
`locations[0]`, and the finding's identities SHALL be the hashes of all its
locations so computed, which includes the hash of every per-location thread
posted before one comment per finding.

The system SHALL provide `review_gate.py prior <pr>`, emitting one JSON entry
per gate-authored review thread carrying the thread's `hash` (or null where the
body has no marker), `path`, `severity`, `what`, `thread_id`, `resolved`, and a
`disposition` of `replied`, `autoreplied`, `commit-only`, or `none`. A thread
whose non-root comments are all exactly one of the canonical `autoreply` bodies
SHALL classify `autoreplied`; a thread carrying any other reply SHALL classify
`replied`; a thread with no reply but a commit landed after its creation SHALL
classify `commit-only`; a thread with neither SHALL classify `none`. Given
`--from <review-json|->`, each entry SHALL also carry `finding`: the `id` of
the first payload finding one of whose identities equals the entry's `hash`,
or null. The verb SHALL decide nothing about suppression and SHALL mutate
nothing.

The `/s:review` skill, **when and only when posting to a pull request**, SHALL
read `prior --from` back before reporting and omit a finding that some
`replied` entry names in `finding`, whichever of the finding's locations that
thread was posted at. It SHALL NOT omit a finding matching any other
classification, and SHALL state in its report how many findings it omitted and
which pull request answered them. A review that is not posting SHALL read
nothing back and omit nothing.

`SKILL.md` SHALL state this trigger in the `Load when` cell of its existing
`posting.md` References row, adding no line.

#### Scenario: A reworded finding is reported again
- **WHEN** a prior thread was answered with a reasoned reply and the new review
  produces a finding at the same path whose `what` text differs
- **THEN** the hashes differ and the new finding is reported

#### Scenario: A dismissed finding is omitted on the next head
- **WHEN** a prior thread carries a reasoned reply and the new review produces
  a finding whose path and `what` match it
- **THEN** the finding is omitted and the report states one finding was omitted
  and names the pull request

#### Scenario: An implemented finding that recurs is reported
- **WHEN** a prior thread's only disposition evidence is a commit landed after
  its creation, and the same finding recurs
- **THEN** the thread classifies `commit-only` and the finding is reported,
  because a recurrence after a fix is a regression

#### Scenario: An auto-dispositioned finding is reported
- **WHEN** a prior thread's only replies are the canonical `autoreply` body
- **THEN** the thread classifies `autoreplied` and the finding is reported

#### Scenario: An old per-location thread maps to its finding
- **WHEN** a pull request carries two gate threads posted per location for
  one finding with locations `a.py:5` and `b.py:9`, and `prior --from` reads a
  payload holding that finding with id `f1`
- **THEN** both entries carry `finding` `f1`

#### Scenario: A reply on a later site suppresses the finding
- **WHEN** only the old thread at the finding's second location carries a
  reasoned reply
- **THEN** that entry classifies `replied` with `finding` naming the finding,
  so the finding is omitted rather than posted again

#### Scenario: Old sibling threads resolve unchanged
- **WHEN** `resolve` runs on a pull request whose old per-location threads for
  one finding each carry a later commit
- **THEN** each of those threads is resolved and none is reported
  undispositioned

#### Scenario: A moved line still matches
- **WHEN** a dismissed finding recurs at the same path with identical `what`
  text but a different line number
- **THEN** the hashes match and the finding is omitted

#### Scenario: The severity marker survives the identity marker
- **WHEN** a body rendered with an identity marker is passed to
  `parse_severity`
- **THEN** it returns the finding's severity, unchanged by the marker

#### Scenario: A pre-push review reads nothing back
- **WHEN** a review runs without a posting request
- **THEN** no `prior` call is made and no finding is omitted

#### Scenario: The trigger costs no line
- **WHEN** `plugins/s/skills/review/SKILL.md` is measured and its References
  table inspected
- **THEN** the file is within the line ceiling
  `review-skill-references` owns and the `posting.md` row's `Load when`
  cell states the read-back trigger

### Requirement: Documentation states difftastic as required
id: difft-required-docs

The repository's documentation SHALL describe difftastic as required for a
semantic review, and SHALL carry no claim that a review degrades, falls back
to the text engine, or completes without it. `docs/semantic-review.md`'s
missing-tool section SHALL say the review stops without `difft`, and
`docs/copilot-review-reference.md` SHALL NOT list `difft` among optional
tools. Each page SHALL stay within its own doc-type line cap and SHALL read
as a statement of current behaviour, naming no change, no previous
behaviour, and no migration.

#### Scenario: The concept guide says the review stops
- **WHEN** `docs/semantic-review.md`'s missing-tool section is read
- **THEN** it states that a review without `difft` stops, and makes no claim
  that it degrades or falls back

#### Scenario: The reference no longer calls difftastic optional
- **WHEN** `docs/copilot-review-reference.md` is read
- **THEN** `difft` is not described as optional and no text-engine fallback
  is offered for its absence

#### Scenario: The pages stay within their caps
- **WHEN** the documentation lint runs over `docs/semantic-review.md` and
  `docs/copilot-review-reference.md`
- **THEN** it reports no finding

### Requirement: Summary comment clean-verdict wording
id: summary-clean-wording

When a review carries no findings, `review_gate.py post` SHALL render `No problems found.` in place of the findings table, and the review skill's report rules SHALL instruct the same sentence, so a clean review reads identically from either surface. The sentence SHALL be defined once, as the `NO_PROBLEMS` constant in `review_gate.py`, and the retired `No findings.` sentence SHALL appear on neither surface.

#### Scenario: Clean review says no problems found
- **WHEN** the summary body is rendered for a review JSON whose `findings` list is empty
- **THEN** the body carries `No problems found.` below the effort line, carries no `| # |` table header, and carries no `No findings` text

#### Scenario: The skill body quotes the constant
- **WHEN** `plugins/s/skills/review/SKILL.md` is read
- **THEN** it contains `No problems found.` and does not contain `No findings.`

### Requirement: Summary comment review footer
id: summary-review-footer

`review_gate.py post` SHALL close the summary comment it upserts with one stat line, `Reviewed N files, +A -D lines.`, where N is the number of entries in the pull request's file list and A and D are the sums of those entries' integer `additions` and `deletions`. The footer SHALL be the body's last line on every verdict, after any "Additional findings" section, on the first upsert and on the folded re-post alike. When no entry carries an integer count the line SHALL read `Reviewed N files.`; when N is 1 the noun SHALL be singular; when the file list is empty or absent no footer SHALL be rendered. A boolean SHALL NOT count as a line count.

#### Scenario: Footer closes a clean summary
- **GIVEN** a pull request whose file list holds two entries with 12/3 and 100/0 additions/deletions
- **WHEN** `post` publishes a review with no findings
- **THEN** the summary body's last non-blank line is `Reviewed 2 files, +112 -3 lines.` and `No problems found.` precedes it

#### Scenario: Footer follows the folded findings
- **GIVEN** a review with one unanchored medium finding and the same file list
- **WHEN** the summary body is rendered
- **THEN** the "Additional findings" section appears before the footer and the footer is the last non-blank line

#### Scenario: Footer survives the folded re-post
- **GIVEN** the inline review POST is rejected once
- **WHEN** `post` folds the findings and re-upserts the summary
- **THEN** the re-posted body still ends with the footer

#### Scenario: Singular file and missing counts
- **WHEN** the file list holds one entry carrying no `additions` or `deletions`
- **THEN** the footer reads `Reviewed 1 file.`

#### Scenario: No file list, no footer
- **WHEN** `render_summary` is called with `files` omitted, empty, or holding no dict entries
- **THEN** the body carries no `Reviewed` line

### Requirement: Base resolution to the remote-tracking counterpart
id: base-resolution

Where a `<base>` given to `semdiff diff`, `files`, or `lint` names a short local
branch carrying a remote-tracking counterpart — the branch's configured
upstream, else `refs/remotes/origin/<base>` — the system SHALL resolve the base
to that counterpart's commit, so a local branch behind its remote is never read
as a review's base. Where the base is a fully-qualified ref, a commit id, a tag,
or an already-remote ref, the system SHALL take it as given and SHALL NOT
resolve it further, which is the invoker's unambiguous opt-out.

While reviewing the working tree — no `<head>` given — the system SHALL anchor
the before side on the merge base of the resolved base and `HEAD`, never on the
resolved base's tip, so the base's own advance is never rendered as reversions.

The system SHALL perform no fetch, no checkout, and no write of any kind while
resolving: it reads already-fetched refs and reads every base-side blob from the
object database, so no worktree is materialized.

#### Scenario: A stale local base no longer sweeps in the base's own commits
- **GIVEN** local `main` is three commits behind `origin/main` and `feature`
  branches from `origin/main`
- **WHEN** `semdiff diff main feature` runs
- **THEN** only the files `feature` changed are reported, and the emitted base
  names the remote-tracking counterpart rather than the local branch

#### Scenario: Working-tree mode anchors on the fork point
- **GIVEN** the checkout sits on a local `main` three commits behind
  `origin/main`, with one edited file
- **WHEN** `semdiff diff main` runs
- **THEN** only the edited file is reported, and none of the files those three
  commits changed

#### Scenario: An explicitly qualified base is taken as given
- **GIVEN** local `main` is behind `origin/main`
- **WHEN** `semdiff diff refs/heads/main feature` runs
- **THEN** the base resolves to the local branch's own commit

#### Scenario: A base with no counterpart resolves unchanged
- **WHEN** `semdiff diff <commit-id> feature` runs in a repository with no
  remote
- **THEN** the base resolves to that commit and the run reports it unchanged

### Requirement: Endpoint disclosure on every review
id: endpoint-disclosure

The endpoint metadata `semdiff diff`, `files`, and `lint` emit SHALL additionally
carry `base_given` (the ref as invoked), `head_given` (the head ref as invoked,
null where the after side is the working tree), `base_sha`, and `head_sha`, and
SHALL carry `merge_base` in working-tree mode — where it is the fork point — as
well as in merge-base mode. Under `--linear` no `merge_base` SHALL be emitted.
Where the after side is the working tree, `head_sha` SHALL be null.

The rendered report SHALL state the resolved endpoints as commit ids before the
findings, and where the head as given differs from its commit id SHALL name the
head as given beside that commit id. The `--json` payload SHALL carry an
`endpoints` object holding the same `base_given`, `base`, `base_sha`,
`head_given`, `head`, `head_sha`, `merge_base`, and `mode` values, where
`head_given` is the head ref the invoker named before the skill froze it to a
commit id, so a reader and the poster alike can see which base and head
produced the findings. The `endpoints` object SHALL be specified identically by
every surface defining the machine payload:
`plugins/s/skills/review/references/json-output.md` and
`plugins/s/harness/references/review.md`.

#### Scenario: The endpoints are emitted as commit ids
- **WHEN** `semdiff diff main feature` runs
- **THEN** the emitted metadata carries `base_given`, `base_sha`, `head_sha`,
  and `merge_base`, each a commit id rather than a ref name

#### Scenario: The head is disclosed as given
- **WHEN** `semdiff diff main feature` runs
- **THEN** the emitted metadata carries `head_given` equal to `feature`

#### Scenario: Working-tree mode discloses a null head
- **WHEN** `semdiff diff main` runs
- **THEN** `head_sha` and `head_given` are null, and `merge_base` carries the
  fork point of the resolved base and `HEAD`

#### Scenario: Both payload surfaces specify one object
- **WHEN** `references/json-output.md` and `harness/references/review.md` are
  compared
- **THEN** both specify the same `endpoints` object with the same field names,
  `head_given` included

### Requirement: Review-start base fetch
id: review-base-fetch

The `/s:review` skill SHALL carry an inline base-freshness block instructing a
fetch of the base's remote before the first `semdiff` call, in every mode —
working-tree, two-ref, and pull-request alike — rather than only where two refs
are named. The block SHALL state that the fetch updates remote-tracking refs
only and modifies neither the working tree, the index, nor any local branch, so
the skill's no-modification guarantee is unchanged, and that the skill never
pulls, rebases, or checks anything out on the invoker's behalf.

Where a `<head>` ref is given, the block SHALL instruct resolving it to its
commit id before the fetch and passing that commit id as the head to every
`semdiff` call, so a ref the fetch rewrites (such as `FETCH_HEAD`) still names
the head the invoker meant. The block SHALL NOT freeze the base before the
fetch, so the base still resolves to its freshly fetched remote-tracking
commit.

If the fetch fails, then the review SHALL continue and SHALL record a
could-not-verify entry naming that the base went unchecked against its remote —
in the rendered report's could-not-verify list and in `--json`'s
`could_not_verify` array alike — rather than ending the review.

Where the endpoints given to `semdiff lint` name two refs, the review SHALL
record a could-not-verify entry naming that the linters read the checkout rather
than the reviewed head, since `lint` passes changed paths to linter binaries that
read them from disk.

`plugins/s/harness/bodies/review.md`, which cannot read a file under
`skills/review/references/`, SHALL state the same fetch rule in its own body.

#### Scenario: The fetch rule covers the default mode
- **WHEN** `plugins/s/skills/review/SKILL.md` is inspected
- **THEN** the base-freshness block instructs a fetch before the first `semdiff`
  call in every mode, and states that the fetch writes remote-tracking refs only

#### Scenario: A named head is frozen before the fetch
- **WHEN** `plugins/s/skills/review/SKILL.md` is inspected
- **THEN** the base-freshness block instructs resolving a given head ref to its
  commit id before the fetch and passing that commit id to `semdiff`, and does
  not freeze the base

#### Scenario: A failed fetch is disclosed, not fatal
- **WHEN** the review-start fetch fails
- **THEN** the review proceeds and its could-not-verify list names the base as
  unchecked against its remote

#### Scenario: Two-ref lint discloses that it read the checkout
- **WHEN** a review runs `semdiff lint <base> <head>` with two refs
- **THEN** its could-not-verify list names that the linters read the checkout
  rather than the reviewed head

#### Scenario: The harness body carries the rule
- **WHEN** `plugins/s/harness/bodies/review.md` is inspected
- **THEN** it states the same fetch-before-every-mode rule in its own body

### Requirement: Doctor base-freshness probe
id: doctor-base-probe

`semdiff doctor` SHALL additionally report a base-freshness line comparing the
repository's default base branch — `main`, else `master` — against its
remote-tracking counterpart, naming the behind and ahead counts when the two
differ and naming the remedy. Without `--fix` the probe SHALL compare
already-fetched refs and SHALL reach the network not at all; where `--fix` is
given, the probe SHALL fetch that remote before comparing.

The probe SHALL be report-only: a diverged or unresolvable base SHALL NOT change
`doctor`'s exit code, which stays non-zero only when a required tool is missing.

#### Scenario: A diverged base is reported without failing the doctor
- **GIVEN** local `main` is behind `origin/main` and every required tool is
  present
- **WHEN** `semdiff doctor` runs
- **THEN** the base line names the behind count and the remedy, no fetch occurs,
  and the exit code is zero

#### Scenario: A repository with no counterpart reports cleanly
- **WHEN** `semdiff doctor` runs in a repository whose default branch has no
  remote-tracking counterpart
- **THEN** the base line says there is nothing to compare and the exit code is
  unchanged

### Requirement: Pull-request base guard
id: post-base-guard

Before its first GitHub write, `review_gate.py post` SHALL resolve the pull
request's `baseRefOid` and `headRefOid` through the `gh` seam, compute their
merge base through an injectable `git` runner, and compare it with the review
payload's `endpoints.merge_base`. If the two differ, or if the payload carries no
`endpoints.merge_base`, then `post` SHALL abort before upserting the summary
comment, posting any inline comment, or setting the `semantic-review` status,
SHALL name both merge bases — or the missing field — and SHALL exit non-zero.

Where the review's target is a named pull request, the `/s:review` skill SHALL
resolve that pull request's base through GitHub rather than through a local
branch name, fetching the pull request's head ref and its base branch so both
commits are present, reviewing as the two resolved commit ids, and stating the
base commit it used.

#### Scenario: A mismatched base aborts the post
- **GIVEN** a review payload whose `endpoints.merge_base` differs from the merge
  base of the pull request's own base and head
- **WHEN** `review_gate.py post` runs
- **THEN** no summary comment, inline comment, or commit status is written, the
  failure names both merge bases, and the exit code is non-zero

#### Scenario: A payload with no endpoints aborts the post
- **GIVEN** a review payload carrying no `endpoints.merge_base`
- **WHEN** `review_gate.py post` runs
- **THEN** no GitHub write occurs and the failure names the missing field

#### Scenario: A matching base posts as before
- **GIVEN** a review payload whose `endpoints.merge_base` equals the pull
  request's own merge base
- **WHEN** `review_gate.py post` runs
- **THEN** the summary comment, the inline comments, and the `semantic-review`
  status are written exactly as they were before the guard existed

#### Scenario: The skill resolves the pull request's base through GitHub
- **WHEN** `references/posting.md` is inspected
- **THEN** it resolves the base through the pull request's own base commit id
  rather than its base ref name, and names the fetch that makes both commits
  present

### Requirement: Fast-pass eligibility and poster arming
id: fast-pass-eligibility

Where a change is in scope, the `/s:review --json` object SHALL carry a
`change` member holding the resolved `slug`, the `location` (`planned` or
`completed`), and the `dir` reported by `semdiff change`, and SHALL omit that
member entirely where no change is in scope — the same presence rule
`spec_coverage` follows. Both documented payload surfaces —
`plugins/s/skills/review/references/json-output.md` and
`plugins/s/harness/references/review.md` — SHALL state that member, and a test
SHALL assert the two surfaces agree so one cannot drift behind the other.

`review_gate.py` SHALL expose a pure eligibility predicate deciding whether a
review object fast-passes. A review is eligible only where **all** of these
hold: the repository variable `SHIPD_FAST_PASS` reads exactly `true`; the
review's `change.location` is `completed`; the review's `verdict` is `pass`;
and `spec_coverage` is non-empty with every entry's `state` equal to `met`. The
predicate SHALL read `verdict` and never the disposition-mapped status state,
because `status_state` returns `success` unconditionally under the `none`
disposition scope and ignores medium findings under `high-only`, so a status
posted under either scope says nothing about whether findings remain open.

While a review is eligible, `review_gate.py post` SHALL arm auto-merge on the
pull request with `gh pr merge --auto --squash --delete-branch` through its
existing injectable `gh` runner, after the commit status is set, and SHALL
record in the summary comment that the fast-pass was armed. If a review is not
eligible, then `post` SHALL arm nothing and SHALL record which condition was
unmet, so a pull request that waits for a human says why. The variable SHALL be
read as `gh variable get SHIPD_FAST_PASS` through the same runner, and a
non-zero exit SHALL be treated as the fast-pass being off. If the arming call
fails, then `post` SHALL report the failure and SHALL still exit on the status
it already posted — a refused merge arming never costs the verdict.

#### Scenario: A verified completed change arms the merge
- **GIVEN** `SHIPD_FAST_PASS` reads `true`
- **WHEN** `post` consumes a review whose `change.location` is `completed`,
  whose verdict is `pass`, and whose every `spec_coverage` state is `met`
- **THEN** `gh pr merge --auto --squash --delete-branch` is run on that pull
  request and the summary comment records the fast-pass

#### Scenario: A can't-tell scenario arms nothing
- **WHEN** `post` consumes an otherwise eligible review carrying one
  `spec_coverage` entry whose state is `cant-tell`
- **THEN** no merge arming is run and the summary comment names the unmet
  condition

#### Scenario: The none disposition cannot fast-pass a failing verdict
- **GIVEN** `SHIPD_FAST_PASS` reads `true` and the acting disposition is `none`
- **WHEN** `post` consumes a review whose verdict is `changes-requested`
- **THEN** the commit status is `success` under that scope and no merge arming
  is run

#### Scenario: A planned-only change arms nothing
- **WHEN** `post` consumes an otherwise eligible review whose
  `change.location` is `planned`
- **THEN** no merge arming is run

#### Scenario: An absent variable is off
- **WHEN** `gh variable get SHIPD_FAST_PASS` exits non-zero
- **THEN** the predicate reports the review ineligible and no merge arming is
  run

#### Scenario: A review with no change in scope omits the member
- **WHEN** a `--json` review runs with no change in scope
- **THEN** the object carries no `change` member and no merge arming is run

#### Scenario: Both payload surfaces carry the change member
- **WHEN** `plugins/s/skills/review/references/json-output.md` and
  `plugins/s/harness/references/review.md` are compared
- **THEN** both document the `change` member with the same keys

#### Scenario: A refused arming keeps the verdict
- **WHEN** the merge arming call exits non-zero after the status was posted
- **THEN** `post` reports the arming failure and the posted status stands

### Requirement: Summary comment carries the gate's room card
id: gate-room-summary

When `review_gate.py post` renders the summary comment, the system SHALL
insert, directly above the review footer (or as the body's last line when
no footer renders), one `<!-- shipd-room-card <json> -->` line produced by
`room_schema.render_marker` from `plugins/s/skills/room/scripts/room_schema.py`,
and SHALL leave the hidden `<!-- shipd-semantic-review -->` marker as line 1,
the brand line as the first non-blank line after it, and the footer as the
last line. The card SHALL carry `name` `semantic-review`, `skills`
`["semantic-review"]`, `description` `shipd semantic-review gate`, and
`version` read from the plugin manifest (empty when unreadable). The summary
SHALL carry no `<!-- shipd-room <json> -->` Message line, so `room.py list`
and `room.py watch` show no task for the summary while its card stays in
the cards block. `render_summary` SHALL emit the card line only when given a
`room` argument, and `post` SHALL pass one on every upsert — the first post,
the folded re-post, and the fast-pass re-upsert alike — so a body rendered
without `room` stays byte-identical to today's.

#### Scenario: Markers sit between the body and the footer
- **WHEN** `render_summary` runs with `files` and a `room` argument
- **THEN** line 1 is `<!-- shipd-semantic-review -->`, the brand line follows
  it, the last line is the `Reviewed …` footer, and the line directly above
  the footer's blank separator is the card marker

#### Scenario: Card parses back and no Message renders
- **WHEN** the summary rendered with a `room` argument is passed to
  `room_schema.parse_comments`
- **THEN** it yields exactly one object, an `AgentCard` named
  `semantic-review` with skill `semantic-review`, and the body contains no
  `<!-- shipd-room ` text

#### Scenario: Rendering without a room is unchanged
- **WHEN** `render_summary` runs without a `room` argument
- **THEN** the body contains no `shipd-room` text

#### Scenario: Every upsert carries the markers
- **WHEN** `post` runs with an inline review that is rejected once, so the
  summary is upserted three times
- **THEN** the final summary body carries exactly one card marker and no
  Message marker

#### Scenario: The room lists the gate's card and no summary task
- **WHEN** `room.py`'s room read (`_parse_room`) reads the summary and the
  one anchored inline comment a `post` published
- **THEN** its cards include `semantic-review` and its tasks hold only the
  finding's task

### Requirement: Anchored findings open room tasks
id: gate-finding-room-task

When `review_gate.py post` renders an anchored inline finding comment, the
system SHALL insert one `<!-- shipd-room <json> -->` line directly above the
blank line that precedes the closing `<!-- shipd-finding <hash> -->` marker,
leaving the severity marker as the body's first line and the finding marker
as its last. The Message SHALL carry `role` `agent`, `agent` `semantic-review`,
`contextId` `<owner>/<repo>#<number>`, no `taskId` (so `room_schema.build_tasks`
takes the inline comment's own id as the task id), two parts — a text part
holding `what` and a part `{"kind": "data", "data": {"severity", "path",
"line", "hash", "why", "fix"}}` for that location — and `metadata`
`{"round": 1, "skill": "review-finding", "state": "input-required"}` with no
`to`. A finding folded into the summary SHALL open no task. `_inline_body`
SHALL emit the line only when given a `room` argument; `parse_severity`,
`_parse_what`, and `_extract_finding_hash` SHALL read a room-marked body
exactly as an unmarked one.

#### Scenario: Inline body keeps its frame around the room line
- **WHEN** `_inline_body` renders a high finding with a `room` argument
- **THEN** `parse_severity` returns `high`, the last line is the finding
  marker, the line before it is blank, the line before that parses to an
  agent Message at `input-required` with skill `review-finding`, no `to`,
  text equal to `what`, and a data part whose `hash` equals
  `_extract_finding_hash` of the body

#### Scenario: Task id is the inline comment id
- **WHEN** two rendered inline Messages are fed to `build_tasks` as
  `(101, m1)`, `(102, m2)`
- **THEN** it returns tasks with ids `101` and `102`, opener `semantic-review`,
  state `input-required`, skill `review-finding`

#### Scenario: Posted review carries one task per anchored site
- **WHEN** `post` publishes two anchored findings and one unanchorable one
- **THEN** each of the two review comments carries one `<!-- shipd-room `
  Message line, the summary carries one card line and no Message line, and
  no other room marker is posted

#### Scenario: Inline body without a room is unchanged
- **WHEN** `_inline_body` renders a finding without a `room` argument
- **THEN** the body contains no `shipd-room` text

### Requirement: Gate room-marker tests and version
id: gate-room-tests

The room markers SHALL be covered in
`plugins/s/skills/review/tests/test_review_gate.py` through the existing
`FakeGh` seam with no network access, discovered by the `ci` workflow's
existing `Run review test suite` step; `review_gate.py` SHALL import
`room_schema` from `plugins/s/skills/room/scripts/` and nothing beyond the
standard library otherwise; and the change SHALL advance the plugin version
in `plugins/s/.claude-plugin/plugin.json` by one patch above the value `main`
carries.

#### Scenario: Review suite passes offline
- **WHEN** `python3 -m unittest discover -s plugins/s/skills/review/tests -v`
  runs with no network
- **THEN** it reports `OK`, including the room-marker tests

#### Scenario: Version guard passes
- **WHEN** `version_guard.py --base main --head HEAD` runs on the change
- **THEN** it exits `0`

### Requirement: Branded review submission body
id: gate-review-submission-body

`review_gate.py post` SHALL submit its pull request review with a body that
opens with the speaker heading `### ☕ shipd · semantic-review · reviewer (for
@<login>)`, where `<login>` is read once per post from `gh api user`. The next
line SHALL be the verdict line: the verdict in bold, `**❌ Fix required**` or
`**✅ Ship it**`, taken from the words the summary comment's findings header
uses; then ` — ` and the finding counts the commit status description carries
after its verdict word, such as `1 high, 1 low` or `no findings`; then
` · commit ` and the first seven characters of the reviewed head in
backticks. The line after it SHALL be one plain sentence pointing at the
summary comment. The body SHALL no longer read `Semantic review — see the
summary comment for the full report.`. If the login read fails, the heading
SHALL drop the `(for @<login>)` segment and the post SHALL proceed. Where
`--room-agent` is passed, the body SHALL stay the heading and the full
summary, which already states the verdict. The review event follows the
`gate-review-event` requirement; inline comments, summary comment, and commit
status SHALL be unchanged.

#### Scenario: Submission body carries the heading
- **WHEN** the poster submits a review with inline comments and `gh api user`
  returns login `mikkel`
- **THEN** the submitted body's first line is
  `### ☕ shipd · semantic-review · reviewer (for @mikkel)` and the old
  sentence is absent

#### Scenario: A failed login read still submits
- **WHEN** `gh api user` fails during `post`
- **THEN** the review is still submitted, its heading is
  `### ☕ shipd · semantic-review · reviewer`, and the event is `COMMENT` because the acting login is unknown

#### Scenario: A failing review states its verdict
- **WHEN** `post` publishes a `changes-requested` verdict with one high and
  one low finding on head `064b2ee1c0ffee`
- **THEN** the submitted body's second line is
  ``**❌ Fix required** — 1 high, 1 low · commit `064b2ee` `` and its third
  line is the pointer sentence

#### Scenario: A passing review states its verdict
- **WHEN** `post` publishes a `pass` verdict with no findings on head
  `dbc5a97a171186`
- **THEN** the submitted body's second line is
  ``**✅ Ship it** — no findings · commit `dbc5a97` ``

#### Scenario: A room reviewer keeps the full summary
- **WHEN** `post --room-agent reviewer-b` submits a review
- **THEN** the body is the heading and the full summary, it contains
  `## Findings:`, and it carries no separate verdict line

### Requirement: A re-posted summary keeps its earlier reviews
id: summary-earlier-reviews

When `review_gate.py post` runs on a pull request that already holds a
summary comment, the system SHALL render the new summary with a collapsed
block `<details><summary>Earlier reviews</summary>` … `</details>` placed
after the fast-pass line and before the head and card lines, listing one
`- <verdict> — `<sha7>` — <YYYY-MM-DD HH:MM> UTC` line per earlier review,
newest first: first the previous summary (its `## Findings:` verdict text,
the first 7 characters of its recorded head, and its comment `updated_at`,
else `created_at`), then every entry of the previous summary's own
Earlier-reviews block in order. Every summary `post` renders SHALL record
its head commit in a hidden `<!-- shipd-semantic-review-head <sha> -->`
line. If the previous summary records no head, then its entry SHALL name
`unknown` for the sha; if it has no verdict header, `verdict unknown`; if
it has no timestamp, the time segment SHALL be omitted. The first post on a
pull request SHALL carry no Earlier-reviews block. The list SHALL be
computed once per `post`, before its first upsert, so the run's own fold
and fast-pass re-upserts never add an entry.

#### Scenario: First post has no earlier list
- **WHEN** `post` runs on a pull request with no summary comment
- **THEN** the summary contains no `Earlier reviews` text and carries one
  head line naming the PR head

#### Scenario: A pass after a fix-required keeps the old verdict
- **WHEN** `post` publishes a `changes-requested` review on head `aaaaaaa…`
  and then a `pass` review on head `bbbbbbb…`
- **THEN** the summary's header is `## Findings: ✅ Ship it` and its
  Earlier-reviews block holds exactly one line, starting
  `- ❌ Fix required — `aaaaaaa``

#### Scenario: Entries carry forward newest first
- **WHEN** three reviews post in turn on heads `aaaaaaa…`, `bbbbbbb…`, and
  `ccccccc…`
- **THEN** the Earlier-reviews block lists the `bbbbbbb` entry, then the
  `aaaaaaa` entry, and the summary still carries one Earlier-reviews block

#### Scenario: The time comes from the comment stamp
- **WHEN** `earlier_reviews` reads a previous summary whose `updated_at` is
  `2026-10-17T12:34:56Z`
- **THEN** its entry ends `— 2026-10-17 12:34 UTC`

#### Scenario: A legacy summary without a head record
- **WHEN** `earlier_reviews` reads a previous summary carrying no head line
- **THEN** its entry names `` `unknown` `` for the sha

### Requirement: Room-reviewer posting options
id: gate-poster-room-mode

`review_gate.py post` SHALL accept three optional flags: `--status {set,off,auto}` (default `set`), `--room-agent <name>`, and `--room-to <name>`. A post with `--status set` and neither room flag SHALL make the same GitHub writes and print the same lines as today's, except that the result object it prints SHALL gain a `status_set` boolean, true when the post set the `semantic-review` status.

Where `--status off` is passed, `post` SHALL set no `semantic-review` commit status, SHALL make no `SHIPD_FAST_PASS` read and no merge call, SHALL render no `**Fast-pass:**` line in the summary, and SHALL print `semantic-review status: not set (<reason>)` in place of the status line, the reason being `--status off`, `gate workflow present`, or `gate workflow unreadable`. It SHALL still upsert the summary comment, post the anchored inline comments, and submit the review with the event the `gate-review-event` requirement maps from the status state the disposition scope selects.

Where `--status auto` is passed, `post` SHALL read `gh api repos/<repo>/contents/.github/workflows/copilot-review-gate.yml?ref=<baseRefOid>` once, before its first write. If that read exits `0`, the gate workflow is present on the pull request's base and `post` SHALL behave as `--status off`. If it fails with `HTTP 404`, the gate is absent and `post` SHALL behave as `--status set`, setting the status and running fast-pass as today. If it fails any other way, `post` SHALL behave as `--status off` and print one warning line naming the failed read, so an unreadable repository never has its gate's status overwritten.

Where `--room-agent <name>` is passed, each anchored finding's room Message (the `gate-finding-room-task` line) SHALL carry `agent` `<name>` instead of `semantic-review`. The submitted review's body SHALL be the heading `### ☕ shipd · <name> · reviewer (for @<login>)`, one blank line, then the full summary as `render_summary` renders it for this post: brand line, verdict header, effort and provenance lines, findings table or `No problems found.`, any Additional findings section, and the `Reviewed …` footer. That review body SHALL carry no hidden marker line (no `<!-- shipd-semantic-review -->`, head, or card line), no Earlier-reviews block, and no fast-pass line. When the inline review is rejected and retried without inline comments, the retry's body SHALL carry the folded summary. The summary comment SHALL still be the one shared, marker-keyed comment, edited in place on every post. Its card line SHALL still name `semantic-review`, so the posting agent's own room card is never replaced. Where `--room-to <name>` is also passed, each finding Message's `metadata` SHALL carry `"to": "<name>"`. If `--room-to` is passed without `--room-agent`, then `post` SHALL exit `2` with a usage error and make no `gh` call.

The `/s:review` posting reference (`references/posting.md`) SHALL name three more review stage options passed straight through to the poster: `status=<set|off|auto>` as `--status`, `room-agent=<name>` as `--room-agent`, and `room-to=<name>` as `--room-to`.

#### Scenario: Auto with the gate present sets no status
- **WHEN** `post --status auto` runs and the contents read of `.github/workflows/copilot-review-gate.yml` at the base commit exits `0`, on an eligible `pass` payload with `SHIPD_FAST_PASS` enabled
- **THEN** no `statuses` call and no `pr merge` call is made, the summary carries no `**Fast-pass:**` line, the output says `not set (gate workflow present)`, and the submitted event is `APPROVE`

#### Scenario: Auto with the gate absent sets the status
- **WHEN** `post --status auto` runs, the contents read fails with `HTTP 404`, and the payload is `changes-requested` with one anchored high finding
- **THEN** the head's `semantic-review` status is set to `failure` and the review event is `REQUEST_CHANGES`

#### Scenario: An unreadable workflow path sets no status
- **WHEN** `post --status auto` runs and the contents read fails with `HTTP 403`
- **THEN** no status call is made and one warning line names the failed read

#### Scenario: Off never reads the workflow path
- **WHEN** `post --status off` publishes a `changes-requested` review
- **THEN** no contents read and no status call is made, and the event is `REQUEST_CHANGES`

#### Scenario: Room flags address the finding task
- **WHEN** `post --room-agent reviewer-b --room-to author-a` publishes one anchored finding
- **THEN** the inline comment's room Message parses with `agent` `reviewer-b`, `to` `author-a`, skill `review-finding`, state `input-required`, and the summary's card is named `semantic-review`

#### Scenario: The room review body carries the full summary
- **WHEN** `post --room-agent reviewer-b` publishes a `changes-requested` review with one anchored and one unanchorable finding and a readable file list
- **THEN** the submitted review body's first line is `### ☕ shipd · reviewer-b · reviewer (for @<login>)`, it contains the brand line, `## Findings: ❌ Fix required`, the findings table row, the Additional findings section, and the `Reviewed …` footer, and it contains no `<!-- shipd-semantic-review` text

#### Scenario: A re-review after a head move keeps one summary and adds a full review
- **WHEN** `post --room-agent reviewer-b` runs on head `aaaaaaa…` with a `changes-requested` review and then on head `bbbbbbb…` with a `pass` review
- **THEN** one summary comment exists, edited in place, holding an Earlier-reviews entry for `aaaaaaa`, and two reviews were submitted, the second carrying `## Findings: ✅ Ship it` and no Earlier-reviews block

#### Scenario: The author's watch surfaces the finding and the reviewer's does not
- **WHEN** `room.actionable_tasks` reads the task built from that inline comment for agent `author-a` and for agent `reviewer-b`, each with skill `review-finding`
- **THEN** it returns the task for `author-a` and nothing for `reviewer-b`

#### Scenario: --room-to alone is refused
- **WHEN** `review_gate.py post 7 --from x.json --room-to author-a` runs
- **THEN** it exits `2` and no `gh` call is made

#### Scenario: Without the flags the post is unchanged
- **WHEN** the existing `PostTest`, `FastPassPostTest`, and `RoomPostTest` suites run
- **THEN** they pass unedited

#### Scenario: The posting reference names the options
- **WHEN** the skill reference test reads `references/posting.md`
- **THEN** it finds `status=`, `--status`, `auto`, `room-agent=`, `--room-agent`, `room-to=`, and `--room-to`

### Requirement: Review branding tests, docs, and version
id: review-branding-ships

The change SHALL cover its behaviour in `test_review_gate.py`, `test_copilot_verb.py`, `test_room_run.py`, `test_room_skill.py`, and `test_skill_references.py`. `docs/semantic-review-reference.md` SHALL document the three room-reviewer flags, including the `--status auto` detection rule. `docs/copilot-review-reference.md` SHALL say the posted gate body opens with the brand line. Both SHALL pass `docs_lint.py`. `plugins/s/.claude-plugin/plugin.json` SHALL carry version `0.6.343`.

#### Scenario: Suites pass offline
- **WHEN** the review, room, and copilot verb suites run
- **THEN** each reports `OK`

#### Scenario: Docs lint clean
- **WHEN** `docs_lint.py` runs on `docs/semantic-review-reference.md`, `docs/copilot-review-reference.md`, and `docs/room-run.md`
- **THEN** each exits `0`

### Requirement: The room poster checks its claim before posting
id: gate-poster-room-claim-fence

When `review_gate.py post` runs with `--room-agent` and the environment
carries `SHIPD_ROOM_CLAIM`, it SHALL check the claim immediately before its
first GitHub write and again immediately before submitting the review. The
check SHALL pass only when the claim's head is the pull request's current
head, no newer generation exists for the claimed head, no `done` ref exists
for it, the claim ref's tip names this claim's holder in state `claimed` or
`beat`, and that tip is under 300 seconds old by GitHub's clock. If the first
check fails, then `post` SHALL make no GitHub write. If the second check
fails, then `post` SHALL submit no review. Either failure SHALL print one
line starting `room claim lost` that says what was already posted, and SHALL
exit non-zero. Once the summary is posted for the claimed head and the second
check has passed, `post` SHALL create the claim's `done` ref and set
`room-review/<agent>` to `success`, whether or not a review object was
submitted. When `post` runs with `--room-agent`, `SHIPD_ROOM_CLAIM_REQUIRED=1`
and no `SHIPD_ROOM_CLAIM`, it SHALL make no GitHub write, SHALL print one
line starting `room claim lost`, and SHALL exit non-zero. Without either
variable, `post` SHALL behave as before this requirement.

#### Scenario: A turn without a claim cannot post
- **WHEN** `post --room-agent rev-b` runs with `SHIPD_ROOM_CLAIM_REQUIRED=1`
  and no `SHIPD_ROOM_CLAIM`
- **THEN** it writes nothing, prints a `room claim lost` line, and exits
  non-zero

#### Scenario: A moved head stops the post
- **WHEN** the claim names head `abc` and the pull request's head is now
  `def`
- **THEN** `post` writes nothing and prints a `room claim lost` line

#### Scenario: A comment-only post still finishes the claim
- **WHEN** the acting login authored the pull request and no finding anchors,
  so no review object is submitted
- **THEN** `post` still creates the `done` ref and sets `room-review/<agent>`
  to `success`

#### Scenario: A newer generation stops the post
- **WHEN** the claim names generation `1` and generation `2` exists for the
  head
- **THEN** `post` writes no summary, no review and no status, prints a
  `room claim lost` line, and exits non-zero

#### Scenario: An old heartbeat stops the post
- **WHEN** the claim tip is 301 seconds older than GitHub's current time
- **THEN** `post` writes nothing and prints a `room claim lost` line

#### Scenario: A fresh claim posts and is marked done
- **WHEN** the claim is the newest and its tip is 20 seconds old
- **THEN** `post` submits the review, creates the `done` ref, and sets
  `room-review/<agent>` to `success`

#### Scenario: No claim keeps today's behaviour
- **WHEN** `post --room-agent rev-b` runs without `SHIPD_ROOM_CLAIM`
- **THEN** it makes no claim call and posts exactly as before

### Requirement: Refusal of a head that adds nothing
id: empty-head-refusal

If a `<head>` is given to `semdiff diff`, `files`, or `lint` and it resolves to
the merge base of the resolved base and the head (merge-base mode), or to the
resolved base's own commit (under `--linear`), then the system SHALL exit 1,
SHALL write to stderr a message naming the head as given, the base as given,
and that the head adds nothing over the base, and SHALL write nothing to
stdout. While reviewing the working tree — no `<head>` given — the system SHALL
NOT apply this refusal.

When `semdiff` refuses a head this way, the `/s:review` skill SHALL report
"Nothing to review" with the resolved endpoints, SHALL emit no findings
verdict, and SHALL post nothing to a pull request.

#### Scenario: A head already contained in the base is refused
- **GIVEN** `feature` is an ancestor of `main`
- **WHEN** `semdiff diff main feature` runs
- **THEN** the exit code is 1, stdout is empty, and stderr names `feature`,
  `main`, and that the head adds nothing over the base

#### Scenario: Files and lint refuse the same head
- **GIVEN** `feature` is an ancestor of `main`
- **WHEN** `semdiff files main feature` and `semdiff lint main feature` run
- **THEN** each exits 1 with the same refusal message

#### Scenario: Linear mode refuses a head equal to the base
- **WHEN** `semdiff diff main main --linear` runs
- **THEN** the exit code is 1 and stderr names that the head adds nothing over
  the base

#### Scenario: Working-tree mode with no edits is not refused
- **GIVEN** a clean checkout on `main`
- **WHEN** `semdiff diff main` runs
- **THEN** the exit code is 0 and `summary.files` is 0

#### Scenario: The skill reports nothing to review
- **WHEN** `plugins/s/skills/review/SKILL.md` is inspected
- **THEN** it instructs that a `semdiff` refusal for a head adding nothing is
  reported as "Nothing to review" with no findings verdict and no post

### Requirement: The poster derives the verdict from counted findings
id: gate-verdict-from-severity

`review_gate.py post` SHALL derive the review's effective verdict from the
payload and the pull request's diff rather than trusting the payload's
`verdict` field. A finding SHALL be *already there* when it carries a
`category` other than `untouched-caller`, `spec-coverage`, `contract` or `test-coverage`, every one of its
`locations` parses to a path and a line, and no location is touched; a
location SHALL be touched when its path is in the pull request's file list
and either that file carries no readable patch or the line is a RIGHT-side
line inside one of the file's diff hunks (an added or context line). Every other finding SHALL be *counted*. The effective verdict SHALL be
`changes-requested` when any counted finding's severity is `high` or
`medium`, or is present and not one of `high`, `medium`, `low`, or when any
`spec_coverage` entry's state is `unmet`, and `pass` otherwise; a finding
with no severity SHALL count as `low`. The blocking severities SHALL be
declared in exactly one place in the poster. The commit status (under every
disposition scope), the review event, the summary's `## Findings` header,
the status description, and fast-pass eligibility SHALL all read the
effective verdict and the counted findings only. When the effective verdict
differs from the payload's `verdict`, the poster SHALL print one line naming
both.

The summary SHALL list already-there findings under a `### Already there,
reached by this change` section, each with its severity dot, location, what,
why and fix, SHALL NOT repeat them under "Additional findings", SHALL suffix
each one's summary-table row with `(already there)`, and the status
description SHALL count them separately as `N already there`.

#### Scenario: Low-only findings approve
- **WHEN** `post` publishes a `changes-requested` payload whose only findings
  are `low`, under the default scope, to a pull request authored by another
  login
- **THEN** the status is `success`, the review event is `APPROVE`, the header
  reads `✅ Ship it`, and a reconciliation line is printed

#### Scenario: A medium finding still requests changes
- **WHEN** `post` publishes a `pass` payload carrying one `medium` finding on
  a changed line
- **THEN** the status is `failure` and the review event is `REQUEST_CHANGES`

#### Scenario: A high finding in an untouched file never requests changes
- **WHEN** `post` publishes a `changes-requested` payload whose only finding
  is a `high` `security` finding located in a file the pull request does not
  change
- **THEN** the status is `success`, the event is `APPROVE`, and the summary
  lists the finding under `Already there, reached by this change`

#### Scenario: A finding outside the hunks of a changed file is already there
- **WHEN** a `medium` `bug` finding's only location is a line of a changed
  file that lies outside every hunk of that file's patch
- **THEN** it is already there and the status is `success`

#### Scenario: A finding on a context line still counts
- **WHEN** a `medium` finding's location is an unchanged context line inside
  a hunk
- **THEN** it is counted and the status is `failure`

#### Scenario: A broken untouched caller still blocks
- **WHEN** a `high` finding of category `untouched-caller` sits in a file the
  pull request does not change
- **THEN** it is counted and the status is `failure`

#### Scenario: A contract finding in an unchanged file still blocks
- **WHEN** a `high` finding of category `contract` sits in a file the pull
  request does not change
- **THEN** it is counted and the status is `failure`

#### Scenario: A test-coverage finding in an unchanged file still blocks
- **WHEN** a `high` finding of category `test-coverage` sits in a file the pull
  request does not change
- **THEN** it is counted and the status is `failure`

#### Scenario: A finding without a parsable line still counts
- **WHEN** a `high` finding's only location names a path with no line
- **THEN** it is counted and the status is `failure`

#### Scenario: An unmet scenario blocks without a finding
- **WHEN** `post` publishes a `pass` payload with no findings and one
  `spec_coverage` entry whose state is `unmet`
- **THEN** the status is `failure`

#### Scenario: An unknown severity blocks
- **WHEN** `post` publishes a payload whose only counted finding has severity
  `critical`
- **THEN** the status is `failure`

#### Scenario: A consistent payload prints no reconciliation
- **WHEN** `post` publishes a `pass` payload whose only findings are `low`
- **THEN** the status is `success` and no reconciliation line is printed

### Requirement: Folded findings carry no per-finding disposition
id: folded-findings-disposition

Under every disposition scope the skill's disposition loop SHALL act only on
findings the poster posted as review threads. A `low` finding and an
already-there finding SHALL carry no thread, so the loop SHALL author no reply
for them, the resolve verb's unresolved count SHALL never include them, and
under `all` the loop MAY implement a folded finding but SHALL NOT be required
to. A thread posted for a `low` finding before this change SHALL keep being
handled by the reply, autoreply, resolve and prior verbs as before.

#### Scenario: A low-only review needs no disposition
- **GIVEN** the invoker asked for the findings to be dispositioned under scope
  `all`
- **WHEN** the posted review carries only `low` findings
- **THEN** no reply is authored and the resolve verb reports an unresolved
  count of zero

#### Scenario: A legacy low thread is still resolvable
- **WHEN** a pull request carries a `low` finding thread posted before this
  change and the autoreply verb runs under `high-only`
- **THEN** that thread receives the canonical reply as before

### Requirement: Low-findings change ships docs, tests, and a version bump
id: low-findings-docs-version

The change SHALL replace the tests pinning a low-only `changes-requested`
payload to `failure` and a `low` finding to an inline comment with tests of
this change's scenarios, update `review/references/posting.md`,
`review/references/json-output.md`, `review/SKILL.md`,
`docs/semantic-review-reference.md`, and `docs/copilot-review-reference.md`
to describe the counted-findings verdict, folded lows, and the already-there
section, and advance the plugin version in
`plugins/s/.claude-plugin/plugin.json` by one patch above the value `main`
carries.

#### Scenario: Docs name the derived verdict
- **WHEN** `review/references/posting.md` is read
- **THEN** it states that the status ignores `low` and already-there findings
  and that `low` findings are folded into the summary rather than threaded

#### Scenario: The version advances
- **WHEN** the change's pull request is compared with `main`
- **THEN** `plugins/s/.claude-plugin/plugin.json` carries a version one patch
  above `main`'s

### Requirement: External consumers are read at a named ref
id: external-consumer-refs

Where the review checks a consumer of a changed contract in a repository
other than the reviewed one, the `/s:review` skill SHALL read that consumer
only with an explicit ref. Where a pull request is in scope, it SHALL first
list the linked pull requests with `review_gate.py linked`, and SHALL read the
consumer at each listed head before the default branch.

If a listed head migrates the consumer, then the skill SHALL raise no
un-updated-consumer finding and SHALL name that pull request in the
walkthrough. If no ref migrates it, then the finding SHALL keep its rubric
severity and its `why` SHALL name every ref read. If a lookup fails, then the
skill SHALL record a could-not-verify entry naming the consumer, and SHALL NOT
raise a `high` or `medium` finding from a default-branch read alone.

The check's name, "Consumers in another repository", SHALL be stated inline in
`SKILL.md` among the downstream-impact checks. Its procedure SHALL live in
`references/call-site-tracing.md` under a `## Consumers in another repository`
heading. The posting reference's named-pull-request flow SHALL name
`review_gate.py linked`. `plugins/s/harness/bodies/review.md` SHALL state, in
its call-site step, that a consumer in another repository is read with an
explicit `?ref=` at each head the cross-reference timeline call returns, and
that a failed read never blocks. `SKILL.md` SHALL stay under its 340-line
ceiling.

#### Scenario: The check is named inline
- **WHEN** `SKILL.md` is read outside its References table
- **THEN** it names "Consumers in another repository" among the
  downstream-impact checks, and holds fewer than 340 lines

#### Scenario: The reference carries the procedure
- **WHEN** `references/call-site-tracing.md` is read
- **THEN** it holds a `## Consumers in another repository` section naming
  `review_gate.py linked`, the `?ref=` read, the no-finding outcome for a
  migrating head, and the could-not-verify outcome for a failed lookup

#### Scenario: The posting flow names the verb
- **WHEN** `references/posting.md` is read
- **THEN** its fetch step names `review_gate.py linked`

#### Scenario: The harness body carries the rule
- **WHEN** `plugins/s/harness/bodies/review.md` is read
- **THEN** its call-site step names a consumer in another repository, the
  `?ref=` read, and the issue timeline call

### Requirement: Linked pull requests verb
id: linked-prs-verb

`review_gate.py` SHALL provide a read-only verb
`linked <pr> [--repo <owner>/<repo>] [--search <terms>]` that prints one JSON
array to stdout and exits 0. Each entry SHALL carry `repo`, `number`, `url`,
`state`, `head_sha` and `source`. The verb SHALL mutate nothing on GitHub.

The verb SHALL take the reviewed pull request's repository from the URL that
resolving `<pr>` returns, never from the current checkout. It SHALL read the
timeline of that repository.

The verb SHALL gather entries from three sources in this order: pull requests
GitHub cross-references on the reviewed pull request's timeline (`source`
`cross-reference`); pull requests the reviewed pull request's body names, by
URL or by `<owner>/<repo>#<number>` shorthand (`source` `body`); and, where
`--repo` is given, that repository's open pull requests, narrowed to those
matching `--search` where it is given (`source` `search`). Where one pull
request arrives from two sources, the verb SHALL list it once under the
earlier source. The verb SHALL NOT list the reviewed pull request itself.
Where `--repo` is given, the verb SHALL list only pull requests in that
repository. Where `--search` is given without `--repo`, the verb SHALL exit
non-zero.

The search source SHALL request up to 200 open pull requests. If the listing
returns 200, then the verb SHALL write one warning line to stderr naming the
limit and the repository, and SHALL still print the array and exit 0.

For a cross-referenced or body-named pull request, the verb SHALL read its
head commit and state from GitHub; `state` SHALL be `merged` for a merged pull
request, else `open` or `closed`. If that read fails, then the entry SHALL
carry a null `head_sha`, a `state` of `unknown`, and an `error` field. If the
timeline read fails, then the verb SHALL exit 1, write an error line to
stderr, and print nothing to stdout.

#### Scenario: A cross-referenced migration is listed with its head
- **WHEN** an open pull request `acme/consumer#406` cross-references the
  reviewed pull request and `linked <pr> --repo acme/consumer` runs
- **THEN** the output holds an entry with `repo` `acme/consumer`, `number`
  406, `state` `open`, `source` `cross-reference`, and that pull request's
  head commit as `head_sha`

#### Scenario: A body link is listed
- **WHEN** the reviewed pull request's body holds the URL of a pull request
  that no timeline event names
- **THEN** the output lists that pull request with `source` `body`

#### Scenario: A body shorthand reference is listed
- **WHEN** the reviewed pull request's body holds `acme/consumer#407` and no
  timeline event names that pull request
- **THEN** the output lists `acme/consumer` number 407 with `source` `body`

#### Scenario: A duplicate is listed once
- **WHEN** one pull request arrives from the timeline and from the body
- **THEN** the output lists it once, with `source` `cross-reference`

#### Scenario: The repository filter drops other repositories
- **WHEN** cross-references arrive from two repositories and `--repo` names
  one of them
- **THEN** the output lists only the pull requests in the named repository

#### Scenario: An open pull request found by search is listed
- **WHEN** `linked <pr> --repo acme/consumer --search expectedRevision` runs
  and the repository holds an open pull request matching the terms that
  nothing links
- **THEN** the output lists it with `source` `search` and its head commit,
  and the listing call carries `--search expectedRevision` and `--limit 200`

#### Scenario: A repository with no search terms lists its open pull requests
- **WHEN** `linked <pr> --repo acme/consumer` runs with no `--search`
- **THEN** the listing call carries `--limit 200` and no `--search`, and each
  open pull request it returns is listed with `source` `search`

#### Scenario: A full listing warns
- **WHEN** the listing call returns 200 pull requests
- **THEN** stderr holds one warning line naming 200 and `acme/consumer`, the
  array prints, and the verb exits 0

#### Scenario: A short listing stays silent
- **WHEN** the listing call returns fewer than 200 pull requests
- **THEN** stderr is empty

#### Scenario: A URL in another repository reads that repository
- **WHEN** `<pr>` resolves to `https://github.com/other/repo/pull/7` and the
  current checkout is a different repository
- **THEN** the verb reads the timeline at `repos/other/repo/issues/7/timeline`
  and makes no `gh repo view` call

#### Scenario: A timeline spanning two pages is read whole
- **WHEN** the timeline read prints two JSON arrays back to back, each
  holding one cross-reference
- **THEN** the output lists both pull requests

#### Scenario: A merged pull request reads as merged
- **WHEN** a cross-referenced pull request's read returns `merged` true
- **THEN** its entry carries `state` `merged`

#### Scenario: An unreadable linked pull request stays visible
- **WHEN** the read of a cross-referenced pull request fails
- **THEN** its entry carries a null `head_sha`, `state` `unknown`, and an
  `error` field, and the verb exits 0

#### Scenario: A failed timeline read fails the verb
- **WHEN** the timeline read returns a non-zero exit
- **THEN** the verb exits 1 with an error line on stderr and an empty stdout

#### Scenario: Nothing linked prints an empty array
- **WHEN** the timeline holds no cross-reference, the body names no pull
  request, and no `--repo` is given
- **THEN** the verb prints `[]` and exits 0

#### Scenario: Search without a repository is refused
- **WHEN** `linked <pr> --search foo` runs with no `--repo`
- **THEN** the verb exits non-zero and calls `gh` zero times

### Requirement: External-consumer change ships tests, docs, and a version bump
id: external-consumer-ships

The `linked` verb SHALL be covered by tests in
`plugins/s/skills/review/tests/test_review_gate.py` that inject the fake `gh`
seam and perform no network access. The review text rule SHALL be pinned by
tests in `plugins/s/skills/review/tests/test_skill_references.py`.
`docs/semantic-review-reference.md` SHALL carry a `## The linked verb` section
listing the verb's flags and entry fields, and SHALL stay at 250 lines or
fewer. `docs/semantic-review.md` SHALL state, under
`## Severity and the blocking rule`, that a consumer in another repository is
read at a named ref before it can block, and SHALL stay at 100 lines or fewer.
The plugin version in `plugins/s/.claude-plugin/plugin.json` SHALL be bumped.

#### Scenario: The suites pass
- **WHEN** `python3 -m unittest discover -s plugins/s/skills/review/tests` and
  `python3 -m unittest discover -s plugins/s/skills/build/tests` run
- **THEN** both report `OK`, and the first includes the `linked` verb tests

#### Scenario: The reference documents the verb
- **WHEN** `docs/semantic-review-reference.md` is read
- **THEN** it holds a `## The linked verb` section naming `--repo`,
  `--search`, and the six entry fields, and `docs_lint.py` passes on it

#### Scenario: The main page states the rule
- **WHEN** `docs/semantic-review.md` is read
- **THEN** its `## Severity and the blocking rule` section states the
  named-ref rule for a consumer in another repository, in 100 lines or fewer
  for the page

#### Scenario: The version moves
- **WHEN** the change's diff against `main` is read
- **THEN** `plugins/s/.claude-plugin/plugin.json` carries a higher `version`

### Requirement: Linked verb hardening ships tests, docs, and a version bump
id: linked-hardening-ships

Each scenario of `linked-prs-verb` SHALL be covered by a test in
`plugins/s/skills/review/tests/test_review_gate.py` that injects the fake `gh`
seam and performs no network access. The `## The linked verb` section of
`docs/semantic-review-reference.md` SHALL state that `--repo` alone lists
every open pull request in that repository, that `--search` narrows the
listing, that the listing stops at 200 with a warning, and that the body
source reads URLs and `<owner>/<repo>#<number>` shorthand; the page SHALL stay
at 250 lines or fewer. The posting reference's `linked` call SHALL carry
`--search <symbol>`. `references/call-site-tracing.md` SHALL tell the reviewer
what to do when the verb warns of a full listing. The plugin version SHALL be
bumped.

#### Scenario: The suites pass
- **WHEN** `python3 -m unittest discover -s plugins/s/skills/review/tests` and
  `python3 -m unittest discover -s plugins/s/skills/build/tests` run
- **THEN** both report `OK`

#### Scenario: The reference page describes the search source truthfully
- **WHEN** the `## The linked verb` section is read
- **THEN** it names the 200 limit and its warning, the unfiltered listing
  under `--repo` alone, and the shorthand form, and `docs_lint.py` exits 0 on
  the page

#### Scenario: The posting call narrows the search
- **WHEN** `references/posting.md` is read
- **THEN** its `review_gate.py linked` call carries `--search <symbol>`

#### Scenario: The reviewer is told how to treat the warning
- **WHEN** `references/call-site-tracing.md` is read
- **THEN** its `## Consumers in another repository` section names the full
  listing warning and directs a narrower `--search`

#### Scenario: The version moves
- **WHEN** the change's diff against `main` is read
- **THEN** `plugins/s/.claude-plugin/plugin.json` carries a higher `version`

### Requirement: Compact paged semdiff output
id: semdiff-compact-paged

Every `semdiff` subcommand SHALL emit compact JSON with no indentation.
`semdiff diff` SHALL accept `--max-bytes N`, default 60000. Where the output
would exceed it, the system SHALL emit the endpoint meta, the `files` list and
the `summary` in full. It SHALL then fill hunks file by file in cohort order
until the budget runs out, and SHALL mark each remaining file
`"truncated": true` with its `hunks_total`, `lines_added` and `lines_deleted`.
`--file <path>` SHALL emit that one file's entry, and `--from-hunk N` SHALL
start it at hunk N, under the same budget. A page SHALL carry at least one hunk even when that
hunk alone exceeds the budget, and `--max-bytes 0` SHALL disable the budget.

#### Scenario: Output is compact
- **WHEN** `semdiff files HEAD~1 HEAD` runs
- **THEN** its output carries no newline-and-indent sequence

#### Scenario: A large diff stays within budget
- **WHEN** `semdiff diff --max-bytes 2000` runs over a diff whose full output
  exceeds 2000 bytes
- **THEN** the output is at most 2000 bytes plus the full meta, files list and
  summary, and at least one file carries `"truncated": true` with
  `hunks_total`

#### Scenario: Paging reaches a truncated file
- **WHEN** `semdiff diff --file <path> --from-hunk 1` runs for a file
  truncated in the full output
- **THEN** the output carries only that file, starting at its second hunk

### Requirement: Permission-safe review commands
id: review-permission-safe-commands

The plugin SHALL ship `semdiff` and `review-gate` executables in its `bin/`
directory. Each SHALL resolve its script from its own real path and run it
with the current Python interpreter. Every command that `SKILL.md`, its
references and the `review-finder` agent instruct SHALL be one call with no
`;`, `&&`, `cd` or shell variable, and SHALL pass `-C <repo>` to git. The
skill SHALL state that rule as a guardrail.

#### Scenario: The launchers run from any directory
- **WHEN** `plugins/s/bin/semdiff doctor` and `plugins/s/bin/review-gate --help`
  run from a directory outside the repo
- **THEN** both exit 0

#### Scenario: No instructed command chains or expands variables
- **WHEN** every fenced command in `plugins/s/skills/review/SKILL.md`, its
  `references/` and `plugins/s/agents/review-finder.md` is scanned
- **THEN** none contains `;`, `&&`, a leading `cd`, or a `$` expansion

### Requirement: Strict machine output file
id: review-json-out

Where `--json-out <path>` is given, the skill SHALL write the `--json` object
to that path and SHALL run `review-gate validate-json <path>`, correcting the
file at most once when validation fails. `review-gate validate-json` SHALL
print `OK` and exit 0 for a valid payload. Otherwise it SHALL print one line
per error and exit 1. It SHALL check the required keys, the verdict against
the counted findings, the severity and category enums, a non-empty
single-path `locations` array of `path:LINE` or `path:START-END` entries, an
optional string `group`, and an optional `refuted` array.

#### Scenario: A valid payload passes
- **WHEN** `review-gate validate-json` reads a payload matching
  `references/json-output.md`
- **THEN** it prints `OK` and exits 0

#### Scenario: A fenced payload fails
- **WHEN** the file holds the object wrapped in a markdown code fence
- **THEN** it exits 1 naming a parse error

#### Scenario: A two-path finding fails
- **WHEN** a finding's locations name `a.py:3` and `b.py:9`
- **THEN** it exits 1 naming that finding's id

### Requirement: Finding ranges, groups and stable identity
id: review-finding-groups

The poster SHALL accept a `path:START-END` location, anchoring an inline
comment on END with START as its `start_line`. It SHALL reject, before
writing anything to the pull request, a payload with a finding whose
locations name more than one path. It SHALL hash a finding's identity on its
path and normalised `what` alone. It SHALL match a prior thread against that
hash and against the earlier per-location hashes for indexes 1 to 15, so a
finding split by file never posts a duplicate inline comment. The summary
table SHALL number the findings that share a `group` with one number and
consecutive letters (`3a`, `3b`).

#### Scenario: A range anchors a multi-line comment
- **WHEN** a finding located `a.py:10-14` is posted on lines the diff carries
- **THEN** its inline comment carries `start_line` 10 and `line` 14

#### Scenario: A split finding is not new on re-review
- **GIVEN** a pull request whose earlier review posted one finding located at
  `a.py:3` and `b.py:9`
- **WHEN** a re-review posts two findings with the same `what`, one per file,
  sharing a `group`
- **THEN** `prior` maps both existing threads to the new findings, and no
  duplicate inline comment is created

#### Scenario: A group shares one row number
- **WHEN** findings 3 and 4 of a payload carry `group: "g1"`
- **THEN** the summary table numbers them `3a` and `3b` on consecutive rows

#### Scenario: A multi-path finding is refused
- **WHEN** `review_gate.py post` reads a finding whose locations name two
  paths
- **THEN** it exits non-zero naming the finding, and nothing is posted

### Requirement: Lens fan-out with lean finders
id: review-fan-out

Where the Agent tool is available, the skill SHALL run as an orchestrator
that resolves endpoints, runs `semdiff files`, scores effort, dispatches
`review-finder` sub-agents in one message, merges their output, then presents
or posts. It SHALL never read a diff or source file itself. The fan-out SHALL
scale with effort:
- at effort 1–2, `correctness-<cohort>` (at most four) and `breadth`;
- at effort 3, those plus `risk` and `tests`;
- at effort 4–5, those plus `contracts-and-packaging`.

The `review-finder` agent SHALL declare only the Read, Grep, Glob and Bash
tools, and SHALL return one JSON object carrying its `findings`, its `could_not_verify` entries and, where a change is in scope, its `spec_coverage`, and nothing else. Where the
Agent tool is unavailable, the skill SHALL run its `## Workflow` in one
context. `semdiff files` SHALL report `insertions` and `deletions` totals in
its summary.

#### Scenario: A small change runs two finders
- **WHEN** the orchestrator scores a review at effort 2
- **THEN** `references/fan-out.md` directs it to dispatch only the
  correctness and breadth finders

#### Scenario: The finder agent is lean
- **WHEN** `plugins/s/agents/review-finder.md` is inspected
- **THEN** its frontmatter declares `tools: Read, Grep, Glob, Bash`, and no
  MCP server and no model

#### Scenario: The files summary carries line totals
- **WHEN** `semdiff files HEAD~1 HEAD` runs over a commit adding 5 lines and
  deleting 2
- **THEN** its summary reports `insertions` 5 and `deletions` 2

### Requirement: Recording verifier
id: review-recording-verifier

After the finders return, the skill SHALL run one `review-finder` with the
`verify` lens over every candidate. It returns, for each finding, `confirmed`
or `refuted` with a reason. The skill SHALL keep every finding and SHALL
record each refuted id and reason in the payload's `refuted` array and in the
human report. The verifier SHALL NOT remove a finding.

#### Scenario: A refuted finding is kept and recorded
- **WHEN** the verifier refutes finding `f2`
- **THEN** `f2` stays in `findings`, and `refuted` carries `f2` with the
  verifier's reason

### Requirement: Deterministic finding merge
id: review-finding-merge

`review-gate merge <path>` SHALL read a JSON array of findings and print the
deduplicated array. Two findings SHALL merge when they share a path and
either their line ranges overlap or lie within 5 lines and their normalised
`what` token sets have a Jaccard similarity of 0.3 or more, or those token
sets have a Jaccard similarity of 0.6 or more anywhere in the file.
`category` SHALL NOT decide a merge on its own. A merged finding SHALL keep the higher severity, the longer
`why`, and the union of both location sets, primary first. Findings in
different files SHALL never merge.

#### Scenario: Near duplicates merge with the higher severity
- **WHEN** two `bug` findings with near-identical `what` text sit at
  `a.py:10` (low) and `a.py:13` (medium)
- **THEN** one finding remains, rated medium, naming both locations

#### Scenario: Distinct defects near each other stay apart
- **WHEN** a `bug` at `x.py:10` and a different `bug` at `x.py:14` have
  dissimilar `what` texts
- **THEN** both remain

#### Scenario: Different files never merge
- **WHEN** two findings carry identical `what` text at `a.py:10` and
  `b.py:10`
- **THEN** both remain

### Requirement: Bounded context reading
id: review-context-reading

Each finder SHALL read the code the change touches, after the structural
diff. That means each changed symbol's definition at head, up to ten callers
that `semdiff context` finds, and the sibling implementation where one
exists. It also means the manifest that should declare a new import or
fixture, the writer of any state the change reads, and the real function
behind any mock the PR adds. It SHALL read ranges rather than whole large
files, SHALL stay within about 40 KB of reads, and SHALL record each skipped
read in `could_not_verify`.

#### Scenario: A mock's shape is checked against the real function
- **WHEN** a finder's diff adds a test mocking a function that returns a
  string, with a mock that returns a tuple
- **THEN** `SKILL.md` step 2b and the `review-finder` agent direct the finder
  to read the real function and report the mismatch
