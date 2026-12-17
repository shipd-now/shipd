<!-- doc-type: reference -->

# Semantic review reference

[The semantic review](semantic-review.md) is the main page: what the review
reads, what it looks for, and how it blocks a merge. This page lists the
engine's subcommands, the `--json` payload, the `lint` configuration key, the
`prior` verb's output, and the `linked` verb's output.

## The engine's subcommands

`semdiff` performs the mechanical work for the review through six subcommands:

| subcommand | what it returns |
|---|---|
| `files` | changed paths, grouped into architectural cohorts |
| `diff` | syntax-aware hunks, with formatting noise stripped |
| `context` | the references to a changed symbol |
| `change` | a planned change's deltas, tasks, and lint findings |
| `lint` | findings from the repository's own linters |
| `doctor` | the tools available on this machine |

## The `--json` payload

`--json` emits one object: `verdict`, `effort`, `findings`, `spec_coverage`,
and `could_not_verify`. `verdict` is `changes-requested` when any finding is
`high` or `medium`, and `pass` otherwise. `spec_coverage` appears only when a
planned change is in scope, and an unmet scenario also posts as a
`spec-coverage` finding in `findings` rated `high`.

Each entry in `findings` carries these fields:

| field | holds |
|---|---|
| `id` | a short label, unique within the payload |
| `severity` | `high`, `medium`, or `low` |
| `category` | one of the eleven values below |
| `locations` | a non-empty array of `path/to/file.ext:LINE`; the first is the primary site |
| `what` | a one-line statement of the defect |
| `why` | why it matters |
| `fix` | a concrete fix |
| `status` | `open` |
| `note` | reviewer commentary, or an empty string |
| `suggestion` | optional; see below |

`category` is one of: `bug`, `contract`, `edge-case`, `untouched-caller`,
`spec-coverage`, `test-coverage`, `security`, `performance`, `stability`,
`data-integrity`, or `description-drift`.

### The optional `suggestion` object

A finding carries `suggestion` only when the reviewer trusts the fix enough
to let GitHub apply it unread. The poster commits it as a GitHub suggestion
only when every one of these holds. Any other shape degrades the finding to
prose, never an error:

- `confident` is exactly `true`.
- `start_line` and `end_line` are integers, with `start_line <= end_line`.
- `lines` is a non-empty list of whole replacement lines, with no
  `start_column` or `end_column`.
- `locations[0]` anchors to a right-side line of the diff, and every line in
  `start_line..end_line` is in that diff too.

Source: `plugins/s/skills/review/references/json-output.md`.

## The review event

`review_gate.py post` submits one pull request review per post. Its event
follows the `semantic-review` commit status the poster sets:

| status | review event |
|---|---|
| `success` | `APPROVE` |
| `failure` | `REQUEST_CHANGES` |

The event follows the status, not the raw verdict, so the two never disagree
under any `--disposition` scope.

The poster derives the status from the findings, not from the payload's
`verdict`. A finding counts unless it has a `category` other than
`untouched-caller`, `spec-coverage`, `contract` or `test-coverage`. It also counts if any location is inside
the pull request's diff hunks. An added or context line is inside.

Under `all`, the status is `failure` only when a counted finding is `high` or
`medium`. An `unmet` `spec_coverage` entry also fails it. The poster prints a
`verdict reconciled:` line when the result differs from the payload. A `low`
finding folds into the summary with no inline comment, so it opens no thread.
The summary lists a finding in untouched code under `Already there, reached by
this change`. That finding never blocks.

The poster always submits a decision review, and that review always has a
body. It carries no inline comments when no finding anchors.

The review body opens with the speaker heading. The next line is the verdict
line: the verdict in bold, the finding counts, and the reviewed commit. For
example, ``**❌ Fix required** — 1 high, 1 low · commit `064b2ee` ``. A
sentence pointing at the summary comment follows. Each review states its own
verdict, so a later review never changes what an earlier one says.

The poster reads the acting login from `gh api user`, then from the GraphQL
viewer, because GitHub refuses that call for an App installation token.
GitHub rejects self-approval, so the poster submits no decision when the login
names the author (`gh pr view --json author`) or either login is unknown. The
match ignores case, and an App's `app/<slug>` and `<slug>[bot]` names match.
It submits one `COMMENT` review instead, always with a body and with no inline
comments when no finding anchors. For the author's login, it prints one line naming it.

If GitHub rejects a decision review, the poster retries it once with no inline
comments and the same event. If that is rejected too, it submits a body-only
`COMMENT` review and prints that the decision was not recorded. The result
carries `review_event`, the event actually submitted, or `null`.

## Room-reviewer flags

`review_gate.py post` takes three optional flags for an agent that reviews
through the pull request's room. A post without them behaves as before.

| flag | effect |
|---|---|
| `--status set\|off\|auto` | `set` (default) sets the `semantic-review` status and runs fast-pass. `off` sets no status, makes no fast-pass or merge call, and prints `semantic-review status: not set (<reason>)`. The review event still follows the status the disposition would set. `auto` reads `.github/workflows/copilot-review-gate.yml` at the base commit once. Exit 0 means the CI gate owns the status, so `auto` acts as `off`. `HTTP 404` means no gate, so `auto` acts as `set`. Any other failure acts as `off` and prints one warning, so an unreadable repository never has its gate's status overwritten. |
| `--room-agent <name>` | Finding tasks speak as `<name>`, and the review heading names it. The review body is the heading and the full summary: brand line, verdict, findings table, additional findings, and the `Reviewed` footer. The body carries no hidden marker and no Earlier-reviews block. The shared summary comment is still edited in place, and its card still names `semantic-review`. |
| `--room-to <name>` | Each finding task is addressed to `<name>`. The flag needs `--room-agent`; without it the poster exits `2`. |

With `--room-agent` and the `SHIPD_ROOM_CLAIM` variable set, the poster checks
its room review claim before its first write and again before it submits the
review. If it loses the claim, it posts nothing, prints a `room claim lost`
line, and exits `1`. After the review, it marks the claim done and sets the
`room-review/<agent>` status to `success`. See
[Review claims](room-review-claims.md).

## The `lint` configuration key

`lint` is an optional top-level key in `.shipd-config.json`. It configures the
`semdiff lint` subcommand.

| member | type | default | meaning |
|---|---|---|---|
| `run_scripts` | boolean | `false` | Permits `lint` to execute a repository-defined lint script (for example, a `package.json` `lint` script) instead of only reporting it as detected. |
| `disable` | list of strings | `[]` | Names detected linters `lint` skips, even where a marker and a binary are both present. |

Omitting `lint` runs no repository script and disables no detected linter.

Source: the `// lint` entry in
`plugins/s/skills/build/references/shipd.config.example.json`.

## The `prior` verb

`review_gate.py prior <pr>` reports every gate-authored review thread on a
pull request, without dispositioning or mutating any of them. Each entry
carries:

| field | holds |
|---|---|
| `hash` | the finding's identity hash, or `null` |
| `path` | the file the finding names |
| `severity` | `high`, `medium`, or `low` |
| `what` | the finding's one-line statement |
| `thread_id` | the review thread's ID |
| `resolved` | whether the thread is resolved |
| `disposition` | one of the four classes below |
| `finding` | with `--from`, the `id` of the payload finding this thread belongs to, or `null` |

`disposition` is one of:

| disposition | assigned when |
|---|---|
| `replied` | a reply exists, and it is not one of the canonical `autoreply` bodies |
| `autoreplied` | every reply is one of the canonical `autoreply` bodies |
| `commit-only` | no reply exists, but a commit landed after the thread opened |
| `none` | no reply exists, and no commit landed after the thread opened |

Only `replied` suppresses a recurrence of the same finding: `replied` is the
only disposition that shows a person read the finding and answered it. The
other three carry no such evidence, so a matching finding posts again.

The poster posts one comment per finding, at its first anchorable location.
An older pull request can carry one thread per location for the same finding.
Run `prior <pr> --from <review-json|->` to map each of those threads to its
finding. A thread matches when its `hash` equals the identity of any location
of a payload finding.

A thread posted before the identity marker shipped reports `hash` as `null`.
A `null` hash matches nothing, so such a finding always posts again — that
reads as the marker's start date, not as a bug.

Reposting the gate after a new push creates a new thread rather than updating
the old one. Running `prior` on such a pull request can return more entries
than the review has open findings, because one finding's history now spans
two `thread_id`s.

Source: the `prior` docstring in
`plugins/s/skills/review/scripts/review_gate.py`.

## The linked verb

`review_gate.py linked` lists the pull requests linked to a pull request. The
review reads a consumer in another repository at each listed head. The verb
mutates nothing on GitHub.

```
review_gate.py linked <pr> [--repo <owner>/<repo>] [--search <terms>]
```

`--repo` keeps only pull requests in that repository, and adds its open pull
requests. `--repo` alone lists every open pull request in that repository.
`--search` narrows that listing to the pull requests that match its terms.
`--search` needs `--repo`.

The listing stops at 200 open pull requests. When it returns 200, the verb
writes one warning line to stderr and still prints the array. Narrow
`--search` to bring the listing under the limit.

The verb reads the timeline of the repository in the reviewed pull request's
URL, never the current checkout's repository. Without `--repo`, it reads the
head of each cross-referenced or body-named pull request, in any repository.
`--repo` bounds those head reads to one repository.

The verb prints one JSON array. Each entry carries:

| field | holds |
|---|---|
| `repo` | the pull request's repository, as `<owner>/<repo>` |
| `number` | the pull request's number |
| `url` | the pull request's URL |
| `state` | `open`, `closed`, `merged`, or `unknown` |
| `head_sha` | the head commit, or `null` when the read failed |
| `source` | one of the three sources below |
| `error` | only on a failed read: the first line of the error |

The verb reads the sources in this order. A pull request from two sources
lists once, under the earlier one.

| source | where the pull request came from |
|---|---|
| `cross-reference` | a `cross-referenced` event on the reviewed pull request's timeline |
| `body` | a pull request URL or `<owner>/<repo>#<number>` shorthand in the reviewed pull request's body |
| `search` | an open pull request in `--repo`, narrowed by `--search` where given |

The reviewed pull request itself never appears in the list.

| exit | meaning |
|---|---|
| `0` | the array printed, even when it is empty or an entry carries `error` |
| `1` | a read the verb depends on failed, such as the timeline; stdout stays empty |
| `2` | a usage error, such as `--search` without `--repo` |

Source: the `linked` docstring in
`plugins/s/skills/review/scripts/review_gate.py`.
