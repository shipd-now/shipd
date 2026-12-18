---
id: review-byline
epic: null
depends_on: []
files:
  - plugins/s/skills/review/scripts/review_gate.py
  - plugins/s/skills/review/tests/test_review_gate.py
  - plugins/s/skills/review/references/posting.md
  - plugins/s/.claude-plugin/plugin.json
  - .shipd/verified/semantic-review/spec.md
layers: [cli]
risk_flags: [public_api]
ratings: [code=low, integration=low, unknowns=low, risk=low, novelty=low]
allow_large: true
allow_large_reason: "one ~20-line render change; the files are its tests, docs and version bump"
---

# Render a SHIPD_REVIEW_BYLINE attribution line in posted reviews

## Context
A review posted by a GitHub App token reads as `cursor[bot]`, which tells a pull request author nothing about whose automation sent it. The factory needs one line, set once in its setup, that names the person behind the automation. The reference implementation in pull request 468 renders the line but accepts a multi-line value and changes the review body's line breaks.

## Scope
- **In:** An environment variable `SHIPD_REVIEW_BYLINE` that `review_gate.py post` renders verbatim under the summary comment's brand line and under the submitted review's speaker heading, with its docs, tests and version bump.
- **Out:** A `--byline` flag, emoji or format checks on the value, the room's own comment headings, and the pipeline write-up `docs/github-fan-review-automation.md`.

## Decisions
- The variable is `SHIPD_REVIEW_BYLINE`, held in the constant `BYLINE_ENV` in `review_gate.py`; a helper `_byline()` returns the value stripped of surrounding whitespace, or `""`.
- An unset or blank value renders nothing: every posted body is byte-identical to the body this version posts today.
- A value that still holds a line break after stripping renders nothing, and `post` prints one line `warning: SHIPD_REVIEW_BYLINE spans several lines; posting without a byline`.
- The summary comment's lines are the marker, a blank line, the brand line, a blank line, the byline, a blank line, then the verdict header and the rest unchanged; the marker stays line 1, byte-identical, so upsert matching is unmoved.
- The submitted review's body is the speaker heading, a blank line, the byline, a blank line, then exactly the text that would have followed the heading without a byline; the verdict and pointer lines keep their single line break.
- The byline renders on fresh posts, in-place re-post edits and the body-only retries alike, because every path builds its body through the same two render sites.
- The plugin version in `plugins/s/.claude-plugin/plugin.json` rises from `0.6.398` to `0.6.399`.

## Tasks
- [effort: standard] Add `BYLINE_ENV`, `_byline()` and the multi-line guard to `plugins/s/skills/review/scripts/review_gate.py`, and render the byline in `render_summary` and `_post_review`.
- [effort: standard] Add tests in `plugins/s/skills/review/tests/test_review_gate.py` for the set, unset, blank and multi-line values in both bodies, and for the marker staying line 1.
- [effort: mechanical] Document `SHIPD_REVIEW_BYLINE` in `plugins/s/skills/review/references/posting.md`: what it renders, where, and that unset, blank or multi-line renders nothing.
- [effort: mechanical] Add one sentence to the `summary-brand-mark` requirement in `.shipd/verified/semantic-review/spec.md` placing the optional byline between the brand line and the verdict header.
- [effort: mechanical] Bump the version in `plugins/s/.claude-plugin/plugin.json` to `0.6.399`.

## Finish Goal
**Done when:** With `SHIPD_REVIEW_BYLINE` set, a posted review's summary comment and review body each show that line once under their heading, and with it unset the posted text is unchanged.

### Checks
- `python3 -B -m unittest discover -s plugins/s/skills/review/tests`
- `python3 -B plugins/s/skills/build/scripts/spec_lint.py`

### Scenarios
**Byline names the automation's owner**
- **Given** `SHIPD_REVIEW_BYLINE` is `Requested by @mikkel-sc · GitHub Fan → Grok Build automation` and a pull request with a passing review payload
- **When** `review_gate.py post` posts the review against a fake `gh`
- **Then** the summary comment's line 1 is the unchanged marker, the byline is the first non-blank line after the brand line, the review body's third line is the byline, and a blank or two-line value posts bodies byte-identical to an unset run
- **Checkable** sandbox
