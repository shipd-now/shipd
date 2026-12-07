## 1. Readable, compact, paged semdiff output (A)

- [x] 1.1 [req: structural-diff] In `plugins/s/skills/review/tests/test_semdiff_diff.py`, add failing tests: a Go file edit keeps `\tif limit > maxAuditLogLimit {` verbatim as a `+` line; hunks carry `before`/`after` `[start, count]` with up to 3 space-prefixed context lines; the tenth-line edit sits at after-line 10 under both engines; every `lines` entry byte-matches `git show <sha>:<path>`; the text engine emits the same shape. Update existing assertions on `side`/`line`/`snippet` to the new shape. Run them and observe them fail.
- [x] 1.2 [req: structural-diff] In `plugins/s/skills/review/scripts/semdiff.py`, rewrite `_parse_unified_hunks` to emit `{"before":[s,c],"after":[s,c],"lines":[...]}` hunks from `git diff -U3` output.
- [x] 1.3 [req: structural-diff] In `plugins/s/skills/review/scripts/semdiff.py`, replace `summarize_chunks` so the difftastic engine collects changed before/after line numbers (normalized to 1-based), merges changed lines at most 6 unchanged lines apart into one hunk, and fills `lines` with whole lines from the before/after texts plus up to 3 context lines per side, in the same shape as 1.2. Drop token spans.
- [x] 1.4 [req: structural-diff] In `plugins/s/skills/review/scripts/semdiff.py`, update `_touches_declaration_difft`, the `DECL_MARKERS` detection near line 605, and every other reader of `snippet`/`side`/`line` to read the new hunk `lines`; confirm the 1.1 tests pass.
- [x] 1.5 [req: semdiff-compact-paged, review-fan-out] Add `plugins/s/skills/review/tests/test_semdiff_paging.py` with failing tests: `semdiff files` output has no indentation; `--max-bytes 2000` truncates and marks `truncated`, `hunks_total`, `lines_added`, `lines_deleted`; `--file <path> --from-hunk 1` returns that file from its second hunk; `semdiff files` summary reports `insertions` 5 and `deletions` 2 for a commit adding 5 and deleting 2 lines.
- [x] 1.6 [req: semdiff-compact-paged] In `plugins/s/skills/review/scripts/semdiff.py`, change all five `json.dump(..., indent=2)` calls to `separators=(",", ":")`.
- [x] 1.7 [req: semdiff-compact-paged] In `plugins/s/skills/review/scripts/semdiff.py`, add `--max-bytes` (default 60000), `--file` and `--from-hunk` to the `diff` parser, and in `cmd_diff` fill hunks file by file in cohort order (contracts, database, api, frontend, other cohorts alphabetically, tests last) within the budget, counting an added file's `content`, marking the rest as specified in `plan.md`.
- [x] 1.8 [req: review-fan-out] In `plugins/s/skills/review/scripts/semdiff.py` `cmd_files`, add `insertions` and `deletions` totals to `summary` from `git diff --numstat` over the same endpoints (untracked files counted by line count in working-tree mode); confirm 1.5 passes.
- [x] 1.9 [req: structural-diff] Add to `plugins/s/skills/review/tests/test_semdiff_diff.py` a test that `semdiff diff HEAD~3 HEAD` output in this repository is no larger in bytes than `git diff -U3 HEAD~3...HEAD`, skipped when fewer than 4 commits exist; run it and fix sizing until it passes.

## 2. Permission-safe commands (H)

- [x] 2.1 [req: review-permission-safe-commands] Add `plugins/s/skills/review/tests/test_launchers.py` with failing tests: `plugins/s/bin/semdiff doctor` and `plugins/s/bin/review-gate --help` exit 0 when run with `cwd` set to a temporary directory outside the repo.
- [x] 2.2 [req: review-permission-safe-commands] Create `plugins/s/bin/semdiff`, an executable Python file that resolves `plugins/s/skills/review/scripts/semdiff.py` relative to its own `os.path.realpath(__file__)` and `os.execv`s `sys.executable` with it and the passed arguments.
- [x] 2.3 [req: review-permission-safe-commands] Create `plugins/s/bin/review-gate`, the same shape, resolving `plugins/s/skills/review/scripts/review_gate.py` relative to its own real path; confirm 2.1 passes.
- [x] 2.4 [req: review-permission-safe-commands] In `plugins/s/skills/review/tests/test_skill_references.py`, add a failing test that scans every fenced code block in `plugins/s/skills/review/SKILL.md`, in each file under `plugins/s/skills/review/references/`, and in `plugins/s/agents/review-finder.md` (skipped while absent), excluding `json` blocks, and fails on any `;`, `&&`, line-leading `cd `, or `$` expansion.

## 3. Strict machine output (G)

- [x] 3.1 [req: review-json-out] In `plugins/s/skills/review/tests/test_review_gate.py`, add failing tests for `validate-json`: a valid payload prints `OK` and exits 0; a fenced payload exits 1 naming a parse error; a two-path finding exits 1 naming its id; a bad severity, an unknown category, an empty `locations`, a verdict contradicting the counted findings, and a non-string `group` each exit 1.
- [x] 3.2 [req: review-json-out] In `plugins/s/skills/review/scripts/review_gate.py`, add `validate_payload(obj)` returning a list of error strings per `plan.md`, with a module constant `CATEGORIES` holding the category enum, and a `validate-json <path>` subparser printing `OK` or one error per line; confirm 3.1 passes.
- [x] 3.3 [req: review-json-out] In `plugins/s/skills/review/tests/test_skill_references.py`, add a test that `review_gate.CATEGORIES` equals the category set parsed from `plugins/s/skills/review/references/json-output.md`.

## 4. One path per finding (E)

- [x] 4.1 [req: review-finding-groups] In `plugins/s/skills/review/tests/test_review_gate.py`, add failing tests: `_parse_location("a.py:10-14")` yields path `a.py`, line 14, start 10, and the inline comment payload carries `start_line` 10 and `line` 14; `post` exits non-zero and posts nothing for a two-path finding; findings 3 and 4 sharing `group` render as `3a` and `3b` on consecutive summary rows; a migration test where a thread posted for a `["a.py:3","b.py:9"]` finding is matched by `prior` to both split, grouped findings and no duplicate inline comment is created.
- [x] 4.2 [req: review-finding-groups] Update the fixtures in `plugins/s/skills/review/tests/test_review_gate.py` that assert multi-file `locations` (near lines 2140, 2194 and 2749) to one path per finding.
- [x] 4.3 [req: review-finding-groups] In `plugins/s/skills/review/scripts/review_gate.py`, extend `_parse_location` and its callers to accept `path:START-END`, anchoring on END and carrying START as the comment's `start_line`.
- [x] 4.4 [req: review-finding-groups] In `plugins/s/skills/review/scripts/review_gate.py`, make `_finding_hash(path, what)` index-free, render every inline marker with it, and make `finding_identities` return the unindexed hash plus `_finding_hash(path, what, i)` for i in 1..15 per distinct path.
- [x] 4.5 [req: review-finding-groups] In `plugins/s/skills/review/scripts/review_gate.py`, reject a payload with any multi-path finding in `post` before any GitHub write, and number grouped rows `<n>a`, `<n>b` consecutively in the summary table near line 538; confirm 4.1 passes.

## 5. Fan-out, verifier and merge (B, D)

- [x] 5.1 [req: review-finding-merge] In `plugins/s/skills/review/tests/test_review_gate.py`, add failing tests for `merge`: exact duplicates collapse; `bug` findings at `a.py:10` (low) and `a.py:13` (medium) merge to one medium finding with both locations; identical `what` at `a.py:10` and `b.py:10` stay two; Jaccard 0.6 merges across categories in one file; the longer `why` is kept.
- [x] 5.2 [req: review-finding-merge] In `plugins/s/skills/review/scripts/review_gate.py`, add `merge_findings(findings)` per `plan.md` and a `merge <path>` subparser printing the compact merged array; confirm 5.1 passes.
- [x] 5.3 [req: review-fan-out, review-recording-verifier] Create `plugins/s/skills/review/references/fan-out.md` opening with a level-1 title and its load condition (the Agent tool is available), holding: the orchestrator's duties and its never-read-source rule; the effort-to-finder table from `plan.md`; the five lenses and the SKILL.md steps each covers; the brief template; the verify pass; writing candidates to a file and running `review-gate merge`; severity calibration; the `refuted` record; and the single-context fallback.
- [x] 5.4 [req: review-fan-out, review-context-reading, review-permission-safe-commands] Create `plugins/s/agents/review-finder.md` with frontmatter `name: review-finder`, a one-line description, and `tools: Read, Grep, Glob, Bash`. The body states: the brief it receives (plugin root, repo, base/head/merge-base commit ids, lens, file list); that it reads `<plugin-root>/skills/review/SKILL.md` and runs the `## Workflow` steps its lens covers, per `plugins/s/skills/review/references/fan-out.md`; the bounded context-reading step 2b; the one-command-per-call rule; the `verify` lens contract (`[{"id","state","reason"}]`, never removing a finding); and that its final message is one compact JSON array and nothing else.
- [x] 5.5 [req: review-fan-out] In `plugins/s/skills/review/tests/test_skill_references.py`, add tests that `plugins/s/skills/review/references/fan-out.md` names the effort 1–2 finders as only correctness and breadth, and that `plugins/s/agents/review-finder.md` declares exactly `tools: Read, Grep, Glob, Bash` and no `model:` or `mcpServers` key.

## 6. Skill and reference text (B, C, E, F, G, H)

- [x] 6.1 [req: review-fan-out, review-permission-safe-commands, review-skill-references] In `plugins/s/skills/review/SKILL.md`, add a `## Orchestration` section before `## Workflow` naming the fan-out flow and `plugins/s/skills/review/references/fan-out.md`; add the one-command rule to `## Guardrails`; replace every `python3 "$CLAUDE_PLUGIN_ROOT/skills/review/scripts/semdiff.py"` command with bare `semdiff`; replace `command -v difft` in `## Degradation` with `semdiff doctor`; add `fan-out.md` and `minor-findings.md` rows to the References table.
- [x] 6.2 [req: review-skill, review-context-reading] In `plugins/s/skills/review/SKILL.md`, delete "Never read whole files into context…" and step 2's "Do **not** open the raw files…"; add step 2b "Read what the change touches" with the six reads and the 40 KB budget from `plan.md`; state the hunk shape and `--file` paging in step 2.
- [x] 6.3 [req: review-skill] In `plugins/s/skills/review/SKILL.md` step 6, replace the recurrence sentence with the one-file rule and `group` id; in the rubric, replace "Pure style, naming, and formatting are never findings." with the convention-gated `maintainability` and `documentation` rules; in step 7, roll up per test file anchored at the nearest related test's line; in Presentation, derive effort from `semdiff files` summary counts and list refuted findings with the could-not-verify list.
- [x] 6.4 [req: review-json-out, review-skill] In `plugins/s/skills/review/SKILL.md`, describe `--json-out <path>` (Write, then `review-gate validate-json <path>`, fix once). In `plugins/s/skills/review/references/json-output.md`, add the first-`{`-last-`}` rule, `--json-out`, the optional `group` field, the one-path rule, `path:START-END`, the optional `refuted` array, and `documentation` and `maintainability` in the category enum.
- [x] 6.5 [req: review-skill] Create `plugins/s/skills/review/references/minor-findings.md` with a level-1 title, its load condition (the breadth finder), and three worked examples: an identifier casing that breaks nearby code's convention, a CHANGELOG claim the code does not deliver, and a duplicated mapping table.
- [x] 6.6 [req: review-permission-safe-commands] In `plugins/s/skills/review/references/posting.md`, `linters.md`, `spec-aware.md` and `call-site-tracing.md`, rewrite every command to a single bare `semdiff`, `review-gate` or `git -C <repo>` call with no `$` expansion or chaining; confirm 2.4 passes.
- [x] 6.7 [req: review-skill, review-json-out] In `plugins/s/harness/references/review.md`, mirror 6.4's payload edits; in `plugins/s/harness/bodies/review.md`, add the bounded context-reading pass, the convention-gated minor rules and the per-test-file coverage roll-up, and keep the one-file `group` rule and the strict-output rule in `plugins/s/harness/references/review.md` alone (payload shape lives there), so the rendered body stays under the 150-line ceiling `harness-command-bodies` owns.
- [x] 6.8 [req: review-skill-references] In `plugins/s/skills/review/tests/test_skill_references.py`, raise the SKILL.md ceiling assertion from 340 to 400 and update any assertion on the `command -v difft` probe, per-cohort roll-up, or style-never-a-finding wording to the new text; run `python3 -m unittest discover -s plugins/s/skills/review/tests` and grep its output for `OK` or `FAILED`.

## 7. Release

- [x] 7.1 [req: *] Bump `version` in `plugins/s/.claude-plugin/plugin.json` by one patch level.
- [x] 7.2 [req: *] Run `python3 -m unittest discover -s plugins/s/skills/review/tests` and `python3 -m unittest discover -s plugins/s/skills/build/tests`, grep each output for `OK` or `FAILED`, and fix every failure.

## Token usage breakdown

| Tool | Calls | Output tokens |
| --- | --- | --- |
| Bash | 148 | 91.7k |
| SubagentHandback | 5 | 7.2k |
| Agent | 5 | 3.5k |
| Monitor | 6 | 1.6k |
| SendMessage | 2 | 1.0k |
| (no tool) | 0 | 886 |
| bash | 1 | 284 |
| Edit | 1 | 283 |
| Read | 1 | 127 |
| ToolSearch | 1 | 56 |
| **Total** | 170 | 106.7k |
