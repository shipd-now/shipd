<!-- doc-type: how-to -->

# Review PRs automatically with GitHub Fan and Grok Build

This page wires `/s:review` into a GitHub App webhook. A semantic review lands
on a pull request the moment someone asks you to review it. It lands again on
every push after, until the review passes. Three parts: **GitHub Fan**,
**Grok Build**, and **shipd**. GitHub Fan fans org webhook events out to
personal webhooks. Grok Build runs webhook automations on self-hosted workers.

shipd is this repo, cloned per run.

## The pipeline

```
GitHub event (review requested / push)
  → GitHub Fan webhook (per-user, event-filtered)
    → Grok Build automation (webhook trigger)
      → worker clones shipd, runs the review skill
        → review-gate post upserts the verdict on the PR
```

One review per PR head. The poster upserts the same summary comment, re-stamps
the head SHA, and drops findings a human already answered. A clean pass posts
COMMENT, or APPROVE when the acting login is readable and differs from the
author. Findings post as REQUEST_CHANGES.

## 1. Create the Grok Build automation

In cursor.com → Automations → New:

- **Trigger:** webhook. Generate an auth header and copy it.
- **Pool:** a self-hosted pool with your repos checked out (e.g.
  `cursor-workers-general`).
- **Model:** Opus-tier recommended; cheaper models skip the call-site tracing
  the skill asks for.
- **Instructions:** see the appendix below.

## 2. Point GitHub Fan at it

In GitHub Fan, add a webhook:

- **Address:** the automation's webhook URL.
- **Auth header:** `Authorization: Bearer <the generated header>`. The copy
  button gives the token alone; add the `Bearer ` prefix yourself.
- **Events:** "I'm asked to review" and "New commits are pushed to a PR I'm
  asked to review (every push)".

Send a test ping. It returns HTTP 200 and starts a run that reports the wiring
works. A webhook pauses after 3 failed deliveries; a test ping revives it.

## 3. Test without posting

Two stop words in the payload. `test: true` reports the wiring works and
stops. `dry_run: true` runs the full review and stops before posting. The run
reports the verdict and the review body it would have posted.

## Guards that matter

Hard-won from live failures; keep them in the instructions:

- **Review the PR's current commits only.** Re-resolve `baseRefOid` and
  `headRefOid` before posting; if either moved, re-review. PRs merge and
  rebase mid-run.
- **`review-gate post` is the only posting path.** It aborts on a merge-base
  mismatch before writing anything. Never post through the raw API around it.
- **No approval over unread files.** A truncated or skipped file downgrades the
  post to a COMMENT worded as incomplete.
- **No probe posts.** A run posts the finished review and nothing else.
- **Drafts, closed and merged PRs stop the run** before any analysis.

## Known limits

- **Worker drift.** Some pool workers have `gh` authed without org repo access
  ("Could not resolve to a Repository"); `review-gate post` fails there. The
  run reports and stops. Bake gh auth and shipd into the worker image to fix.
- **Clone per run.** Each run clones shipd at main: always latest, but unpinned
  and ~1 minute of setup. Pin a tag once the pipeline is stable.

## Attribution

Reviews post as the factory's GitHub App, so PR authors cannot tell whose bot
reviewed them. Two knobs fix that:

- `--room-agent "<name>"` on `review-gate post` names the speaker in the review
  heading: `☕ shipd · <name> · reviewer (for @cursor[bot])`.
- `SHIPD_REVIEW_BYLINE` in the environment adds one line under the summary
  comment's brand line and under the review heading, e.g.
  `Requested by @mikkel-sc · GitHub Fan → Grok Build automation`.

Use both.

## Appendix: the automation instructions

```text
A GitHub Fan webhook fired about a PR Mikkel is reviewing. Payload fields:
event, message, repo, number, title, url, actor, author, draft. A test ping
carries test: true. Events include review_requested (Mikkel was asked to
review) and a new-commits/push event (the author pushed after review).

Setup, once per run:
- git clone --depth 1 https://github.com/shipd-now/shipd /tmp/shipd
- export PATH="/tmp/shipd/plugins/s/bin:$PATH" (this gives you semdiff and
  review-gate)
- Read /tmp/shipd/plugins/s/skills/review/SKILL.md and follow it. difftastic is
  already installed; do not install anything.
- Make gh reliable: GHBIN=$(ls -1 ~/.local/share/mise/installs/gh/*/*/bin/gh
  2>/dev/null | tail -1); if that prints a path, export
  PATH="$(dirname "$GHBIN"):$PATH". If gh still fails, report and stop.
- export SHIPD_REVIEW_BYLINE="Requested by @mikkel-sc · GitHub Fan → Grok Build
  automation"

1. If the ping is a test (test: true), report that the wiring works and stop.
2. Resolve the PR: gh pr view <number> -R <repo> --json
   number,baseRefOid,headRefOid,url,title,body,state,isDraft,author,
   reviewRequests. If it is closed, merged or a draft, report that and stop.
3. Fetch both commit ids, then review by commit id: semdiff files <base>
   <head>, then semdiff diff <base> <head>. Review cohort by cohort,
   foundational layers first. Verify every finding against the code before you
   report it.
4. Build the /s:review --json payload as the skill's references/json-output.md
   describes (findings, could_not_verify, spec_coverage).
5. Approval guard: APPROVE only when every changed source file was diffed in
   full and no finding is open. If any changed source file was skipped,
   truncated or over the difftastic graph budget, post COMMENT instead: name
   those files in Could not verify, say a human must review them, and word the
   verdict as incomplete - never "Ship it" or "No problems found" over an
   unread file.
6. Dry run: if the ping carries dry_run: true, stop here. Post nothing, run no
   review-gate command that writes, and report the verdict, the full review
   body you would have posted, and the endpoints you reviewed.
7. Post once from the repo checkout: review-gate post <number> --from
   <payload.json> --status off --room-agent "mikkel-sc's review bot". This
   applies to every non-test event, including pushes: the poster upserts the
   existing summary comment, re-stamps the head SHA, and drops findings a human
   already answered, so re-reviewing after a push is safe. Required changes go
   out as a REQUEST_CHANGES review; a clean review posts as a COMMENT; APPROVE
   only under the guard in step 5, and only when the acting login differs from
   the PR author. Immediately before posting, re-run the gh pr view from step
   2: if baseRefOid or headRefOid differ from the commits you reviewed, re-run
   steps 3-5 on the fresh commits first. Post only a review of the PR's current
   commits. If review-gate fails for any reason, including a 403 on its summary
   comment, do not post the review any other way - report the error and stop.
   Never post a test, probe or placeholder review or comment: the only thing
   you ever post is the finished review.
8. If a write returns 403 or fails, do not retry. Report the payload, the
   permissions you found and the error.
9. Never edit code, push, merge or close the PR. Report: the verdict, the
   finding count, the review URL, and the files you could not verify.
```
