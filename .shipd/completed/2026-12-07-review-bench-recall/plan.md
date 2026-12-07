# review-bench-recall
Status: verified
Theme: developer-experience
Planned-at: 3c0e57bcbfa28d66932ee702f4b7610a6e9f2db8
Gated-hash: 0e1a909870e9

## Idea

Rebuild `/s:review` so it finds more real defects than `/code-review` on
ReviewBench at half its own current cost.

### Motivation

On a 25-PR ReviewBench run (7 Dec 2026), `/s:review` found 99 golden findings
against `/code-review`'s 117, at $0.95 a PR against $0.50. Reviewers and
graders that anchor by file cannot see most of what shipd finds, and users pay
for context the review never uses.

### Details

The change implements parts A–G of the supplied benchmark plan:

- **A. Readable semdiff hunks.** Full source lines, context lines,
  before/after ranges, compact JSON, and a byte budget with paging.
- **H. Commands that pass restricted permissions.** `semdiff` and
  `review-gate` launchers on the plugin's `bin/`, and a one-command-per-call
  rule.
- **G. Strict machine output.** `--json-out <path>` plus
  `review-gate validate-json`.
- **E. One path per finding.** A cross-file defect becomes one finding per
  file, linked by `group`. `path:START-END` ranges are allowed, and finding
  identity is stable across the split.
- **B + D. Lean fan-out.** A thin orchestrator dispatches `review-finder`
  sub-agents by lens. A verifier pass rates each candidate, and
  `review-gate merge` dedupes the results.
- **C. Bounded context reading.** Each finder reads definitions, callers,
  siblings, manifests, state writers, and the real functions behind mocks,
  within 40 KB.
- **F. Minor-finding rubric.** Adds the `documentation` and `maintainability`
  categories, gated on a named convention.

Affected capability: `semantic-review` (modified).

Impact:
- Every file under `plugins/s/skills/review/`.
- `plugins/s/agents/review-finder.md`, which is new.
- `plugins/s/bin/semdiff` and `plugins/s/bin/review-gate`, which are new.
- `plugins/s/harness/bodies/review.md` and
  `plugins/s/harness/references/review.md`.
- The version bump.

### Non-goals

- The verifier never drops a finding. It records would-be kills in a
  `refuted` array until a per-finding measurement shows its kills spare valid
  golden findings (Q3).
- Finders run on the session model, not Sonnet.
- ReviewBench runs do not gate this build. They follow merge as a manual
  checkpoint (Q2).
- The review-mitti-pr-bot repo's prompt is not edited. Its owner switches it
  to `--json-out` separately.
- No message phrasing aimed at the judge, and no reading of upstream PR review
  comments.

## Implementation

**Hunk shape (A).** Each hunk is
`{"before":[start,count],"after":[start,count],"lines":[...]}` with 1-based
starts. The counts include context. Each entry in `lines` is a full source
line prefixed `-`, `+` or a space, with up to 3 context lines on each side.

- The difftastic engine maps changed line numbers back onto the before and
  after texts it already holds, then merges changes at most 6 unchanged lines apart into
  one hunk.
- The text engine's `_parse_unified_hunks` emits the same shape from
  `git diff -U3`.
- Token spans are dropped. Rejected: keeping a `changed` column list, because
  no consumer reads it.
- Every `json.dump` uses `separators=(",", ":")`.

**Budget and paging (A).**
- `--max-bytes` defaults to 60000. The meta, the `files` list and the
  `summary` are always emitted in full.
- Hunks then fill file by file in cohort order: contracts, database, api,
  frontend, then every other cohort alphabetically, with tests last.
- A file that does not fit carries `"truncated":true`, plus `hunks_total`,
  `lines_added` and `lines_deleted`.
- `--file <path>` emits that one entry, and `--from-hunk N` pages within it
  under the same budget.
- An added file's inlined `content` counts against the budget too.

**Launchers (H).**
- `plugins/s/bin/semdiff` and `plugins/s/bin/review-gate` are Python files
  shaped like `bin/shipd`. Each resolves its script from
  `os.path.realpath(__file__)` and calls `os.execv` on `sys.executable`.
- Separate names were chosen over a `shipd review` verb because
  `/opt/homebrew/bin/shipd` comes first on PATH and shadows the plugin's
  `bin/shipd`.
- Every command in SKILL.md, its references and the finder agent is one bare
  call: no `;`, no `&&`, no `cd`, no `$VAR`. Git calls use `git -C <repo>`.
- The difft probe becomes `semdiff doctor`, which already prints `+ difft` or
  `- difft`.

**Strict output (G).**
- In `--json` mode the final message is the object alone, so its first
  character is `{` and its last is `}`.
- `--json-out <path>` has the skill write the object with the Write tool, run
  `review-gate validate-json <path>`, and fix the file once if validation
  fails.
- The validator lives in `review_gate.py` beside the poster's own payload
  checks. Rejected: a `semdiff` subcommand, because it would split one schema
  between two scripts. It checks:
  - required keys;
  - the verdict recomputed with `effective_verdict`;
  - the severity and category enums;
  - non-empty `locations` naming one path, each `path:LINE` or
    `path:START-END`;
  - an optional string `group`;
  - an optional `refuted` array.
- It prints `OK` and exits 0, or prints one error per line and exits 1.

**Finding identity (E).**
- `_finding_hash(path, what)` drops its index argument.
- `finding_identities(f)` returns the unindexed hash for the finding's path,
  plus the legacy hashes `_finding_hash(path, what, i)` for i in 1–15.
- A thread posted under the old per-location scheme therefore still maps to
  the split finding.
- Locations in one file now share one marker, which is the intended unit of
  disposition.
- The poster rejects a finding whose locations name two paths, and writes
  nothing.
- `_parse_location` returns `(path, end)` and keeps the start for a range. An
  inline comment on a range posts `start_line` and `line`.
- The summary table numbers a group's rows `3a`, `3b` and keeps them
  consecutive. A group blocks when any member blocks.

**Fan-out (B, D).**
- The SKILL.md `## Orchestration` section names the flow, and
  `references/fan-out.md` holds the detail.
- The orchestrator keeps endpoints, `semdiff files`, questions, merging and
  posting in the main session. It never reads diffs or source.
- `semdiff files` gains `insertions` and `deletions` totals so the effort
  score needs no diff.
- The orchestrator spawns `s:review-finder` agents in one message, by effort:

  | Effort | Finders |
  |---|---|
  | 1–2 | `correctness-<cohort>` (at most 4, small cohorts merged) and `breadth` |
  | 3 | adds `risk` and `tests` |
  | 4–5 | adds `contracts-and-packaging` |

- `breadth` also runs the lint, PR-description and spec-aware passes.
- Each finder returns one compact JSON array of findings.
- One more `s:review-finder` with lens `verify` returns a
  `{id, state, reason}` record for each candidate, where `state` is
  `confirmed` or `refuted`.
- The orchestrator writes the candidates to a file and runs
  `review-gate merge <file>`. It then applies the severity rubric and records
  refuted ids in the payload's `refuted` array, keeping every finding.
- Where the Agent tool is unavailable, the skill runs `## Workflow` in one
  context, as today.
- `## Workflow` stays a complete single-pass procedure, because
  shipd-factory's loader reads it by heading.
- Rejected: `context: fork`, because a forked skill cannot ask the user or
  run the named-PR posting flow.

**Merge (D).** Two findings are duplicates when they share a path, and either:
- their ranges overlap or fall within 5 lines and their `category` matches; or
- their normalised `what` token Jaccard is 0.6 or more.

The merged finding keeps the higher severity and the longer `why`, and takes
the union of locations, primary first. Findings in different files never merge.

**Agent.** `plugins/s/agents/review-finder.md` declares
`tools: Read, Grep, Glob, Bash`. It lists no MCP servers and sets no model.

**Context reading (C).** Each finder's step 2b reads, within ~40 KB, using
ranged reads:
- each changed symbol's definition at head;
- up to 10 callers from `semdiff context`;
- the sibling implementation;
- the manifest that should declare a new import;
- the writer of any state the change reads;
- the real function behind any mock the PR adds.

Skipped reads go in `could_not_verify`. This supersedes the wiki page
[[review-related-file-context]]'s engine-only rule for this skill (Q3). After
merge, `/s:teach` should update that page.

**Rubric (F).** Low findings never block. The poster already folds them into
the summary. `references/minor-findings.md` carries three worked examples, and
only `breadth` reads it.

**SKILL.md ceiling.** The ceiling rises from 340 to 400 lines. The fan-out
section and the one-command rule add hot-path text that cannot move to a
reference.

**Risks.**
- Re-review duplicates. The legacy-identity set and a migration test guard
  against them.
- Cost growth from fan-out. Effort scaling and lean contexts contain it.
- Over-reporting of minor findings. The named-convention requirement and the
  verifier's recorded disputes guard against it, and the post-merge benchmark
  measures it.

## Questions and answers

### Q1: Plan the seven-part review plan as one change or an epic?
- **Question:** Should A, H, G, E, B, C, D and F ship as one change, as an
  epic with A+H+G first, or only A now? Recommendation: an epic with A+H+G
  first.
- **Verdict:** INSUFFICIENT
- **Answered by:** USER
- **Answer:** One change carrying everything.
- **Queued:** q-review-benchmark-plan-scope

### Q2: What gates acceptance when the benchmark harness is absent?
- **Question:** Do repo-local checks gate the build with ReviewBench as a
  manual post-merge checkpoint, or does the build run the benchmark?
  Recommendation: repo-local checks.
- **Verdict:** INSUFFICIENT
- **Answered by:** USER
- **Answer:** Repo-local tests and size checks gate the build. A ReviewBench
  run follows merge as a manual checkpoint.
- **Queued:** q-review-benchmark-acceptance

### Q3: How do context reading and the verifier return, given past losses?
- **Question:** Adopt C and D as written, keep them judged per finding with
  kills held back, or drop kills and limit context to engine-chosen files?
  Recommendation: keep them, judged per finding.
- **Verdict:** INSUFFICIENT
- **Answered by:** USER
- **Answer:** Keep both. The verifier rates and records would-be kills but
  drops nothing until a per-finding measurement shows its kills spare valid
  golden findings.
- **Queued:** q-review-verifier-and-context-reentry

## Readiness attestation

### Problem and motivation

`/s:review` found 99 golden findings against `/code-review`'s 117, at nearly
twice the cost. The causes trace to its own format, its semdiff output, its
context rule, and its main-session overhead.

Evidence:

- The supplied ReviewBench plan, section 1 (25 PRs, 7 Dec 2026).
- `plugins/s/skills/review/SKILL.md:18` ("Never read whole files") and step 6
  ("one finding whose `locations` array names every site").
- `plugins/s/skills/review/scripts/semdiff.py:430`: `summarize_chunks` joins
  tokens with no separator.

### Scope and non-goals

The change is parts A–G inside the review skill, its scripts, a new agent,
and the harness review surfaces. A killing verifier, Sonnet finders and
external repos are out.

Evidence:

- In scope: `plugins/s/skills/review/`, `plugins/s/harness/bodies/review.md`,
  `plugins/s/harness/references/review.md`, `plugins/s/agents/`,
  `plugins/s/bin/`.
- Out of scope: review-mitti-pr-bot `prompts/review-prompt.md`, and the
  Copilot integration `plugins/s/integrations/copilot/`.

### Affected capabilities and files

One capability, `semantic-review`, changes four requirements and adds eight.
About twelve files change.

Evidence:

- Requirements:
  - `structural-diff` (base 3ac3923735d8)
  - `review-skill` (base 0432db60caa7)
  - `review-skill-references` (base d01334930663)
  - `review-difft-autofix` (base ca4bf3a0bda6)
- Files:
  - `semdiff.py:430-556` and the `json.dump` calls at lines 674, 798, 1118,
    1217 and 1363.
  - `review_gate.py:235` (`_parse_location`), `:538` (the summary table),
    `:654` (`_finding_hash`) and `:736` (`finding_identities`).
- Runnable premise: `echo $PATH` lists
  `~/.claude/plugins/cache/shipd/s/0.6.394/bin`, and `which shipd` printed
  `/opt/homebrew/bin/shipd`, which shadows it.
- Runnable premise: `semdiff.py doctor` exited 0 and printed `+ difft`.
- Runnable premise: on `HEAD~3 HEAD`, `semdiff.py diff` output was 202443
  bytes against `git diff HEAD~3...HEAD` at 123219 (1.64×). Its hunks print as
  `{"side","line","snippet"}`.
- Loader: `plugins/s/external-loaders.json` pins SKILL.md's `## Workflow`
  heading and the five references, which all stay.

### No open task-shaping decision

Scope, acceptance and verifier behaviour were settled by the user. The design
choices were settled from the code.

Evidence:

- Scope: the user, Q1. Acceptance: the user, Q2. Verifier and context: the
  user, Q3.
- Orchestrator over `context: fork`: posting and question briefs need the main
  session (`references/posting.md`).
- Separate launchers over a `shipd` verb: PATH order, observed above.
- The validator and merge live in `review_gate.py`, which already owns payload
  checks (`_split_findings`, `effective_verdict`).
- The SKILL.md ceiling of 400 is owned by `review-skill-references`.
