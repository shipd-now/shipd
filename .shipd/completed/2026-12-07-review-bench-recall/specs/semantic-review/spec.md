## ADDED Requirements

### Requirement: Compact paged semdiff output
id: semdiff-compact-paged

Every `semdiff` subcommand SHALL emit compact JSON with no indentation.
`semdiff diff` SHALL accept `--max-bytes N`, default 60000. Where the output
would exceed it, the system SHALL emit the endpoint meta, the `files` list and
the `summary` in full. It SHALL then fill hunks file by file in cohort order
until the budget runs out, and SHALL mark each remaining file
`"truncated": true` with its `hunks_total`, `lines_added` and `lines_deleted`.
`--file <path>` SHALL emit that one file's entry, and `--from-hunk N` SHALL
start it at hunk N, under the same budget.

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
tools, and SHALL return one JSON array of findings and nothing else. Where the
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
either their line ranges overlap or lie within 5 lines with the same
`category`, or their normalised `what` token sets have a Jaccard similarity
of 0.6 or more. A merged finding SHALL keep the higher severity, the longer
`why`, and the union of both location sets, primary first. Findings in
different files SHALL never merge.

#### Scenario: Near duplicates merge with the higher severity
- **WHEN** two `bug` findings sit at `a.py:10` (low) and `a.py:13` (medium)
- **THEN** one finding remains, rated medium, naming both locations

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

## MODIFIED Requirements

### Requirement: Structural diff subcommand
id: structural-diff
base: 3ac3923735d8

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
changed lines.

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

### Requirement: Semantic review skill
id: review-skill
base: 0432db60caa7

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

### Requirement: Skill reference loading
id: review-skill-references
base: d01334930663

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

### Requirement: Review-start difftastic auto-fix
id: review-difft-autofix
base: ca4bf3a0bda6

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
