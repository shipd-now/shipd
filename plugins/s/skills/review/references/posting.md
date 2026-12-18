# Posting a review to a PR

The skill reads this file when a pull request is in scope for the review — a
pull request URL, `#<number>`, a bare number, or a branch the invoker points
at a pull request.

The review verdict gates a PR only once it reaches GitHub. Posting is a
**mechanical** step handled by a companion script — you supply the judgement
(the `--json` object), it shapes the GitHub payloads:

```
review-gate post <pr> --from <json|->
```

**A named pull request is posted to by default** — no ask required. Where the
invocation names a pull request, the review's verdict is published to it
through the poster. Where the invocation names no pull request, `/s:review`
reviews locally and posts nothing: a bare `/s:review` may describe code the
pull request's head does not carry, so it never posts as a side effect.

## Review stage options

The invoker — a driving session or the user — may pass five options with the
review. Each carries a default, so an invocation passing none changes
nothing:

- `disposition=<all|high-only|none>` (default `all`) — how much per-finding
  judgement this review is worth. It selects the posting flow's step 6 (see
  below) and passes straight through to the poster as `--disposition`, which
  maps the `semantic-review` commit status by scope: `all` → `success` iff no
  counted finding is `high` or `medium` and no scenario is `unmet` (the poster
  derives the verdict from the findings, ignoring `low` and already-there
  ones, and prints a `verdict reconciled:` line when it disagrees with the
  payload); `high-only` → `success` iff no counted finding is high; `none` →
  always `success`. The findings and the rendered verdict stay
  severity-honest in every scope — only the merge-gating status is
  policy-aware, and a non-`all` scope is stamped on the summary comment and in
  the status description so a green status over visible findings is explained
  on the PR.
- `model=<tier>` — the model tier this review was meant to run on, symbolic
  (`session`, `high`, `medium`, `low`) or a concrete id. Pass it
  through to the poster as `--model`; it is recorded verbatim as a `Model:`
  line in the summary. **Applying** the tier is the concern of the driver that
  spawns the reviewing session (the autopilot's `review` stage); this skill
  never spawns itself on another model, and interactively the tier is
  informational provenance only.
- `status=<set|off|auto>` (default `set`) — passes straight through as
  `--status`. `auto` sets no `semantic-review` status and arms no fast-pass
  where `.github/workflows/copilot-review-gate.yml` exists at the PR's base
  commit, because the CI gate owns that status there. It sets a normal status
  where the read returns 404, and none on any other read failure.
- `room-agent=<name>` — passes straight through as `--room-agent`. Finding
  tasks speak as that agent, and the submitted review's body carries the full
  branded summary under that agent's heading.
- `room-to=<name>` — passes straight through as `--room-to`. Each finding task
  is addressed to that agent. It needs `room-agent`.

The environment variable `SHIPD_REVIEW_BYLINE` adds an attribution line. A
review posted as a bot, such as `cursor[bot]`, does not say whose automation
sent it. Set the variable to one line naming that person, such as `Requested
by @mikkel-sc · GitHub Fan → Grok Build automation`. The poster renders it
verbatim under the summary comment's brand line and under the submitted
review's speaker heading. An unset or blank value renders nothing. A value
with a line break also renders nothing, and the poster prints one warning.

Never resolve the pipeline configuration yourself — this skill reads no
`autonomous-pipeline` key and infers no options. Whatever the invoker did not
pass, take as the default.

The flow:

1. **Resolve the target.** Accept whatever form the invocation named it in —
   a pull request URL, `#<number>`, a bare number, or a branch the invoker
   points at a pull request (usually the current `change/<name>`):

   ```
   gh pr view <target> --json number,baseRefOid,headRefOid,url,title,body
   ```

   This one call resolves the pull request's number, base commit, head
   commit, and URL together — never a local branch name. Resolving the base
   through a local `baseRefName` was the original defect this replaces.
   `title` and `body` feed the PR-description check
   (`references/pr-description.md`) as claims to verify against the diff,
   never as resolution metadata.
2. **Fetch both resolved commits, then review by commit id.** Fetch the
   pull request's head ref and its base so both commits are present locally
   whatever fork the head lives in:

   ```
   git -C <repo> fetch origin pull/<number>/head <baseRefOid>
   ```

   Then run the review as `diff <baseRefOid> <headRefOid>` so both sides are
   the exact commits GitHub resolved for this PR — the same three-dot
   semantics described under "Determine what to review". Do the full
   analysis; do not shortcut it. The rendered report names the base commit
   it used, so a reader can see precisely what the review compared.

   Where the review checks a consumer in another repository, list the
   linked pull requests before judging it:
   `review-gate linked <number> --repo <owner>/<repo> --search <symbol>`.
   The target pull request's own commits never show a migration that waits
   in another repository. `references/call-site-tracing.md` gives the
   procedure.
3. **Read prior dispositions and drop what was already answered.** Write the
   draft `--json` object for the findings this review is about to post to a
   temp file, run `review-gate prior <pr> --from <that file>`, and omit
   each finding whose `id` an entry classified `replied` names in its
   `finding` field. `finding` matches a thread at any of the finding's
   locations, including threads an earlier gate posted per location, so a
   human's reasoned answer anywhere suppresses the whole finding: reposting
   it unchanged only repeats it back at them. Leave every other finding in
   place — none of the other three classes is evidence a human dismissed it:
   - **`commit-only`** — only a commit landed after the thread, which is
     purely time-based and proves nothing about implementation; a recurrence
     after it is a regression, the most valuable finding the gate can produce.
   - **`autoreplied`** — one of the two canonical `autoreply` bodies fired
     mechanically; nobody actually assessed the finding.
   - **`none`** — nobody has dispositioned it at all.

   This step runs only when posting; a review that is not posting makes no
   `prior` call and omits nothing. Carry the omitted count and this PR forward
   to the final report (step 8).
4. **Emit the machine JSON to a temp file.** Produce the `--json` object (same
   shape and rules as Machine output mode) from the findings that survived
   step 3, and write it to a temp path with the Write tool (`<review-file>` below).
5. **Run the poster.** `review-gate post <pr> --from <review-file>`,
   adding `--disposition <scope>`, `--model <tier>`, `--status <mode>`,
   `--room-agent <name>` and `--room-to <name>` when the invoker passed them. It upserts the marker summary comment, posts one inline comment per
   finding at its first anchorable location, naming the others on an
   `Also recurs at:` line (folding a `high` or `medium`
   finding into the summary only when none of its locations anchor; a `low` always folds), and sets the
   `semantic-review` commit status on the head SHA by scope — under the default
   `all`, `success` iff no counted finding is `high` or `medium` and no
   scenario is `unmet`, else `failure`, with a `verdict reconciled:` line
   when that differs from the payload. `low` findings fold into the summary
   (no inline comment, so no thread) and findings in code the pull request did
   not change get their own `Already there, reached by this change` section;
   neither blocks. The review it
   submits follows that status: `APPROVE` on `success`, `REQUEST_CHANGES` on
   `failure`. An acting login equal to the pull request's author submits one
   `COMMENT` review on every post instead. The login is read from `gh api
   user`, then the GraphQL viewer (a GitHub App token is refused `/user`), and
   an App's `app/<slug>` and `<slug>[bot]` names match. An unreadable login
   submits `COMMENT` too. It
   always has a body, and carries no inline comments when no finding anchors.
   Before any of
   that, it computes the pull request's own merge base from `baseRefOid` and
   `headRefOid` and compares it with the payload's `endpoints.merge_base`; on
   a mismatch — or an absent `endpoints.merge_base` — it aborts before writing
   anything, naming both merge bases (or the missing field). A review run
   with `--linear` (two-dot) never carries `endpoints.merge_base` at all —
   `resolve_endpoints` omits it by design for that mode — so a `--linear`
   review always trips this guard and cannot be posted; re-run the review
   without `--linear` before posting it.

**The default ending, once posted.** Where the invoker asked for nothing
beyond the review, stop here: implement no finding, author no reply, run
neither `autoreply` nor `resolve` (steps 6 and 7 below), and leave every
posted thread open for the pull request's owner to action and resolve. Skip
straight to step 8's report.

6. **Disposition the findings — only where asked, by scope.** Run this step
   only when the invoker asked for the posted findings to be dispositioned —
   a driving session declaring `disposition=<scope>` (see "Review stage
   options" above), or the user asking for the findings to be implemented or
   answered. Absent that ask, skip straight to step 8: implement nothing,
   author no reply. Where dispositioning was asked for, a posted finding is
   advice nobody is required to read until it is dispositioned, and every
   gate thread must end up carrying disposition evidence. The loop acts only
   on findings the poster threaded (`high` or `medium` on a changed line);
   folded `low` and already-there findings carry no thread and need no
   reply. How much judgement you spend depends on the acting scope:
   - **`all` (the default) — every threaded finding.** Walk the findings
     (newest post first) and give each exactly one of two dispositions — never
     leave a finding with neither. A finding that is neither implemented (by
     your edit or by its suggestion having been applied) nor replied to is
     undispositioned, and `resolve` will refuse it:
     - **Implement** it when the suggestion is correct: make the edit, commit,
       and push. The push re-triggers the gate, so re-run the review + poster
       afterwards so the summary and status track the new head SHA.

       A finding whose committable `suggestion` block has already been
       **applied** on the pull request is implemented by that very act — the
       commit GitHub made is the evidence — so it needs no edit and **no
       separate reply**. Do not reply "applied" onto such a thread; `resolve`
       reads the later commit as the disposition, exactly as it does for a fix
       you pushed yourself.
     - **Push back** when you judge it not worth implementing: post a concrete,
       reasoned reply onto the finding's thread with

       ```
       review-gate reply <pr> <comment-id> --body "<the reason>"
       ```

       where `<comment-id>` is the inline review comment rooting that finding's
       thread. A bare "won't fix" is not a disposition — name the reason.
   - **`high-only` — judgement on the highs only.** Implement each **high**
     finding (or push back on it with a reasoned `reply`, exactly as under
     `all`), re-reviewing and re-posting after any push. Then cover the rest
     mechanically:

     ```
     review-gate autoreply <pr> --disposition high-only
     ```

     It posts the canonical policy reply onto every unreplied gate thread
     rooted at a medium or low finding, prints `replied=<n>`, and leaves the
     highs — and any thread whose severity it cannot parse — untouched, so a
     reported unparsed thread still needs your disposition.
   - **`none` — no per-finding judgement at all.** Do not implement and do not
     author individual replies; run

     ```
     review-gate autoreply <pr> --disposition none
     ```

     which replies to every unreplied gate thread regardless of severity. The
     findings stay posted and honest; they are simply recorded rather than
     acted on.

   `autoreply` skips threads that already carry a reply, so re-running it after
   a push is safe.
7. **Resolve the threads — only where dispositioning was asked for.** Skip
   this step too when step 6 did not run. Otherwise, once every finding is
   implemented, answered, or auto-replied, run

   ```
   review-gate resolve <pr>
   ```

   It resolves only the gate-authored threads that carry disposition evidence
   (a reply, or a commit landed after the thread was created), refuses any that
   carry neither (listing them as undispositioned and exiting non-zero), and
   never touches human-authored threads — humans resolve their own. Use
   `resolve <pr> --check` to read the unresolved count without mutating.
8. **Report back** the posted status state (`success`/`failure`), the summary
   comment URL, the acting disposition scope when it is not `all`, and, when
   step 3 omitted any finding, how many and the pull request whose threads
   answered them. Where steps 6 and 7 ran, additionally report the
   `unresolved=` count from `resolve` — which is **zero** on a completed
   disposition; any non-zero count means a finding still has no disposition,
   so go back to step 6. Where they did not run — the default ending —
   report that every posted thread was left open, with no `unresolved=`
   count to give.

The poster is idempotent: re-running after a new push edits the same summary
comment in place and re-stamps the status on the new head SHA. It performs no
analysis of its own — all judgement stays in this skill; the engine only
enforces that each finding was implemented or answered before its thread
resolves.
