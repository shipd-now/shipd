# Fan-out review

The skill reads this file when the Agent tool is available, to run the review
as an orchestrator that dispatches `s:review-finder` sub-agents by lens.

Where the Agent tool is unavailable, skip this file and run `## Workflow` in
one context, as a single pass.

## The orchestrator's duties

The orchestrator is the main session. It keeps four jobs and does nothing else:

- resolve the endpoints, with the base-freshness fetch from SKILL.md;
- run `semdiff files <base> <head>` and score the effort from its summary
  counts (`files`, `insertions`, `deletions`) plus the cohorts touched;
- ask the user any question, and post to a named pull request;
- union the finders' output, apply the severity rubric, and present.

It never reads a diff or a source file. Every read of the change belongs to a
finder, so the main context stays small and cheap.

## Effort to finders

| Effort | Finders |
| --- | --- |
| 1-2 | `correctness-<cohort>` (at most 4, small cohorts merged) and `breadth` |
| 3 | adds `risk` and `tests` |
| 4-5 | adds `contracts-and-packaging` |

At effort 1 and 2 the finders are only correctness and breadth. Spawn every
finder in one message so they run in parallel. Merge, then spawn the `verify`
finder over the merged candidates.

## The lenses

Each finder opens `<plugin-root>/skills/review/SKILL.md` and runs only the
`## Workflow` steps its lens covers.

| Lens | Steps it runs |
| --- | --- |
| `correctness-<cohort>` | 1 to 5 over that cohort's files: structural diff, downstream impact, call-site values, new code, plus step 2b |
| `breadth` | 3b linters, 5c breadth sweep, 5d PR description and the spec-aware pass; it reads `references/minor-findings.md` |
| `risk` | 5b, the six risk triggers, over every changed file |
| `tests` | step 7, whether an existing test would fail if each changed behaviour regressed |
| `contracts-and-packaging` | changed contracts, constants and manifests: every consumer, and each manifest against the code it ships |
| `verify` | rates each candidate; see The verify pass |

## The brief

Give each finder one brief with these fields, and nothing it can derive itself:

- the plugin root, as an absolute path;
- the repository, as an absolute path;
- the base, head and merge-base commit ids from the endpoints;
- the lens;
- the file list for that lens;
- for `breadth`, the spec-aware change name and the pull request number, where
  either applies.

A finder returns one compact JSON object,
`{"findings":[...],"could_not_verify":[...],"spec_coverage":[...]}`, with
`spec_coverage` only when a change is in scope, and nothing else. Its findings
are in the shape of `references/json-output.md`, one path per finding. Skipped
reads go in `could_not_verify`, never in a finding's `why`.

## The verify pass

Spawn one more `s:review-finder` with the lens `verify`. Hand it the merged
candidates and the endpoints. For each candidate it reads the cited lines and
returns `{"id","state","reason"}`, where `state` is `confirmed` or `refuted`.

The verifier never removes a finding. The orchestrator keeps every finding
and copies each refuted id and its reason into the payload's `refuted` array
and into the human report beside the could-not-verify list.

## Merge

- Write the finders' `findings` arrays, joined into one array, to a file with
  the Write tool.
- Run `review-gate merge <file>` as one bare command. It prints the
  deduplicated array: findings in one file merge when their ranges overlap or
  lie within 5 lines and their wording is similar, or when their wording
  matches closely anywhere in the file.
  The merged finding keeps the higher severity and the longer `why`.
- Union every finder's `could_not_verify` into the payload's
  `could_not_verify`, and carry the `spec_coverage` entries into its
  `spec_coverage`.
- Number the merged findings `f1`, `f2`, and so on. Give findings that came
  from one cross-file defect a shared `group` id.

## Severity calibration

After the merge the orchestrator applies the severity rubric in SKILL.md to
every finding, including the impact floor and the exposure floor. A finder's
severity is a proposal. Raise a finding the rubric floors higher; never lower
one on the verifier's say-so.

## The refuted record

A refuted finding stays in `findings`. The payload's `refuted` array carries
`{"id","reason"}` for each one. The record exists so a later per-finding
measurement can show whether the verifier's kills would spare valid findings.

## Single-context fallback

When the Agent tool is unavailable, or a finder fails twice, run the missing
lens's steps yourself from `## Workflow`, and name the fallback in the
could-not-verify list.
