#!/usr/bin/env python3
"""review_gate.py — publish an /s:review verdict to a GitHub pull request.

This is the mechanical half of the semantic-review gate: it consumes the
`/s:review --json` object and shapes GitHub payloads, but makes **no** findings
and assigns **no** severities of its own — the skill supplies the judgement.
Stdlib only. Every network call goes through an injectable `gh` command runner
so the logic is unit-testable without a network or a real repo.

Subcommands:
  post <pr> --from <json|->   upsert a summary comment, post anchored inline
       [--disposition <scope>] comments, and set a `semantic-review` commit
       [--model <tier>]        status on the PR's head SHA; the disposition
                              scope selects the status mapping and both
                              options are recorded in the summary
       [--status set|off|auto] `off` sets no status and runs no fast-pass;
                              `auto` is `off` where the CI gate workflow
                              exists at the base commit (or cannot be read)
       [--room-agent <name>]  speak as that room agent: finding tasks and the
       [--room-to <name>]     review heading name it, the review body carries
                              the full summary; --room-to addresses each task
  reply <pr> <comment-id>     post a reply onto the finding thread rooted at
       --body <text>          the given review comment (REST in_reply_to)
  autoreply <pr>              post the canonical policy reply onto every
       --disposition <scope>  gate-authored, unreplied finding thread the
       [--body <text>]        scope covers, so `resolve` has its evidence
  resolve <pr> [--check]      resolve gate-authored threads carrying
                              disposition evidence (a reply, or a later
                              commit); --check counts unresolved gate threads
                              without mutating
  protect [--remove]          add (or remove) `semantic-review` in the default
                              branch's required status check contexts and the
                              conversation-resolution requirement, creating the
                              protection when the branch has none
  prior <pr>                  report each gate-authored thread's identity
                              (hash), path, severity, what, and disposition
                              class (JSON) — the read-back `/s:review` consumes
                              before posting to suppress a previously-answered
                              finding; decides no suppression itself and
                              mutates nothing
  linked <pr>                 list the pull requests linked to the PR (JSON):
       [--repo <owner>/<repo>] repo, number, url, state, head_sha, source —
       [--search <terms>]     timeline cross-references, body URLs and
                              <owner>/<repo>#<n> shorthand, then --repo's
                              open PRs, up to 200, narrowed by --search where
                              given (which needs --repo); mutates nothing

The `gh` runner has signature ``gh(args, input=None) -> (rc, stdout, stderr)``
where ``args`` is everything after the ``gh`` executable.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
# The PR room's schema lives in the room skill; the gate renders its markers
# through it, never by hand, so the import is a hard dependency.
ROOM_SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "..", "room", "scripts"))
sys.path.insert(0, ROOM_SCRIPTS)

import room_schema  # noqa: E402

PROG = "review_gate"
# The environment variable a room runner passes the won review claim in.
CLAIM_ENV = "SHIPD_ROOM_CLAIM"
# Set to ``1`` for a turn that holds no claim: the poster then refuses to post.
CLAIM_REQUIRED_ENV = "SHIPD_ROOM_CLAIM_REQUIRED"
CONTEXT = "semantic-review"
# The review event follows the `semantic-review` status the poster sets:
# `APPROVE` on success, `REQUEST_CHANGES` on failure. This reverses the
# earlier `COMMENT`-only rule, because a required-approval merge rule counts
# only approval reviews. Keying the event on the status (never the raw
# verdict) means the review and the status cannot disagree under any
# disposition scope, so a `REQUEST_CHANGES` is only ever posted beside a red
# status and the next green post on the same head clears it with `APPROVE`.
DECISION_EVENTS = {"success": "APPROVE", "failure": "REQUEST_CHANGES"}
# Submitted instead of a decision when the acting login is the PR author (or
# either login is unreadable): GitHub rejects self-approval with a 422.
NEUTRAL_EVENT = "COMMENT"
MARKER = "<!-- shipd-semantic-review -->"
# The pre-rename marker. Every *read* still recognizes it — a PR whose summary
# predates the rename is edited in place, never duplicated — while every write
# emits MARKER only, so the old form retires as PRs are re-posted.
LEGACY_MARKER = "<!-- am-semantic-review -->"
# The ☕ brand line that opens the summary comment's visible body — the hidden
# MARKER above stays line 1 and unbranded, so upsert matching is untouched.
BRAND_LINE = "**☕ shipd** semantic review"

# The environment variable naming who a posted review runs for, so a review
# posted as a bot (``cursor[bot]``) still names the person whose automation
# sent it. Its value renders verbatim on its own line under the summary
# comment's brand line and under the submitted review's speaker heading.
BYLINE_ENV = "SHIPD_REVIEW_BYLINE"
BYLINE_MULTILINE_WARNING = ("warning: SHIPD_REVIEW_BYLINE spans several "
                            "lines; posting without a byline")


def _byline_raw():
    """The ``SHIPD_REVIEW_BYLINE`` value with surrounding whitespace
    stripped, or ``""`` when it is unset or blank."""
    return (os.environ.get(BYLINE_ENV) or "").strip()


def _byline():
    """The byline to render: the stripped value, or ``""`` when it is unset,
    blank, or still holds a line break (a byline is one line). A line break
    is anything ``str.splitlines`` breaks on, as ``_review_body_summary``
    splits the rendered summary that way."""
    value = _byline_raw()
    return "" if len(value.splitlines()) > 1 else value

# The gate's fixed participant identity in the PR room — the status context's
# own name, so the room and the required check name the same agent — and the
# skill an anchored finding's task asks a picker to have.
ROOM_AGENT = "semantic-review"
ROOM_SKILL = "review-finding"
# The CI gate workflow whose presence at the PR's base commit means the gate,
# not this poster, owns the `semantic-review` status (`--status auto`).
GATE_WORKFLOW_PATH = ".github/workflows/copilot-review-gate.yml"
PLUGIN_MANIFEST = os.path.normpath(
    os.path.join(HERE, "..", "..", "..", ".claude-plugin", "plugin.json"))

# Severity -> summary-table dot. These, the ✅/❌ verdict marker, and the ☕ of
# BRAND_LINE are the only emoji this script emits, mirroring the skill's three
# sanctioned sites.
_SEV_DOT = {"high": "\U0001F534", "medium": "\U0001F7E0", "low": "\U0001F7E1"}
_SEV_LABEL = {"high": "high", "medium": "med", "low": "low"}

# Disposition scopes — the review-stage option an invoker passes through. It
# selects the commit-status mapping only: the findings JSON and the rendered
# verdict stay severity-honest in every scope.
DISPOSITIONS = ("all", "high-only", "none")

# The single owner of the blocking threshold: only a counted finding of one of
# these severities (or an unknown one) makes the effective verdict
# `changes-requested`. A `low` never blocks and never opens a thread.
BLOCKING_SEVERITIES = ("high", "medium")

# Categories whose findings stay counted even when no location is touched:
# each is a defect the change causes outside its own lines (a caller left
# broken by a changed contract, an unmet scenario, an unlisted file or a
# missing test).
EXEMPT_CATEGORIES = ("untouched-caller", "spec-coverage", "contract",
                     "test-coverage")

# The finding categories a payload may carry — the single owner of the enum;
# `references/json-output.md` lists the same set and a test pins the two.
CATEGORIES = (
    "bug", "contract", "edge-case", "untouched-caller", "spec-coverage",
    "test-coverage", "security", "performance", "stability",
    "data-integrity", "description-drift", "documentation",
    "maintainability",
)

# The scopes `autoreply` acts under, and the canonical reply each posts. `all`
# is absent by design: it means per-finding judgement, which is the skill's job.
AUTOREPLY_DISPOSITIONS = ("high-only", "none")
_AUTOREPLY_BODY = {
    "high-only": ("Auto-dispositioned by review policy (disposition: "
                  "high-only): below the acting threshold; not implemented."),
    "none": ("Auto-dispositioned by review policy (disposition: none): "
             "findings are recorded, not dispositioned individually."),
}

_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")

# GraphQL: list a PR's review threads (root-comment author, comment count,
# creation time, and body) plus each thread's path, the PR's commit dates, and
# the authenticated viewer login, so `resolve` can pick gate-authored threads
# and judge disposition evidence, `autoreply` can read each root's severity,
# and `prior` can report where a finding lives.
# Pagination beyond 100 threads/comments is out of scope here, a known cap.
# The poster's file and comment listings read every page (see `_paged`).
_THREADS_QUERY = """
query($owner:String!, $name:String!, $number:Int!) {
  viewer { login }
  repository(owner:$owner, name:$name) {
    pullRequest(number:$number) {
      commits(last:100) { nodes { commit { committedDate } } }
      reviewThreads(first:100) {
        nodes {
          id
          isResolved
          path
          comments(first:100) {
            nodes { databaseId author { login } createdAt body }
          }
        }
      }
    }
  }
}
"""


class ReviewGateError(Exception):
    """A hard, run-blocking failure (a `gh` call the flow depends on failed)."""


def _noop(*_args, **_kwargs):
    pass


class RoomClaimLost(ReviewGateError):
    """The poster's room review claim is gone; ``main`` prints the line bare."""


def _fail(msg):
    raise ReviewGateError(msg)


# --- default (production) gh/git seams --------------------------------------

def _default_gh(args, input=None):
    proc = subprocess.run(
        ["gh"] + list(args), input=input, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def _default_git(args):
    proc = subprocess.run(
        ["git"] + list(args), text=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return proc.returncode, proc.stdout or "", proc.stderr or ""


# --- diff anchoring ---------------------------------------------------------

def commentable_lines(patch):
    """RIGHT-side commentable line numbers of a unified-diff ``patch``.

    A line is commentable on the PR's RIGHT (new-file) side when it is present
    there — i.e. context (` `) and added (`+`) lines. Removed (`-`) lines have
    no new-file number and are skipped. Returns a set of new-file line numbers.
    """
    lines = set()
    new_line = None
    for row in (patch or "").splitlines():
        m = _HUNK_RE.match(row)
        if m:
            new_line = int(m.group(1))
            continue
        if new_line is None:
            continue
        if row.startswith("+"):
            lines.add(new_line)
            new_line += 1
        elif row.startswith("-"):
            continue  # left side only
        elif row.startswith("\\"):
            continue  # "\ No newline at end of file"
        else:  # context line
            lines.add(new_line)
            new_line += 1
    return lines


_RANGE_RE = re.compile(r"^(.+):(\d+)(?:-(\d+))?$")


def _parse_location_range(location):
    """Split a ``path:LINE`` or ``path:START-END`` finding location into
    ``(path, start, end)``, ``start == end`` for a single line, or
    ``(None, None, None)`` when it is not an anchorable reference."""
    match = _RANGE_RE.match(location) if isinstance(location, str) else None
    if not match:
        return None, None, None
    start = int(match.group(2))
    end = int(match.group(3)) if match.group(3) else start
    if end < start:
        return None, None, None
    return match.group(1), start, end


def _parse_location(location):
    """Split a finding location into ``(path, line)`` or ``(None, None)``
    when it is not anchorable. A ``path:START-END`` range anchors on its END
    line; :func:`_parse_location_range` also yields the start."""
    path, _start, end = _parse_location_range(location)
    return path, end


def _parse_locations(f):
    """Extract and parse all locations from a finding, returning a list of
    ``(path, line)`` tuples (or ``(None, None)`` for unparseable entries),
    dropping entries that fail to parse."""
    locations = f.get("locations") or []
    result = []
    for loc in locations:
        path, line = _parse_location(loc)
        if path is not None:
            result.append((path, line))
        else:
            result.append((None, None))
    return result


def _split_findings(findings, commentable):
    """Partition ``findings`` into ``(anchored, unanchored)`` against the
    per-path ``commentable`` line sets. ``anchored`` items are
    ``(finding, path, line, index)`` tuples (one per finding, at its first
    anchorable location); ``unanchored`` is the raw findings (only if none of its locations are
    commentable)."""
    anchored, unanchored = [], []
    for f in findings:
        locations = _parse_locations(f)
        has_anchored = False
        for idx, (path, line) in enumerate(locations):
            if path is not None and line in commentable.get(path, set()):
                anchored.append((f, path, line, idx))
                has_anchored = True
                break
        if not has_anchored:
            unanchored.append(f)
    return anchored, unanchored


# --- rendering --------------------------------------------------------------

def _touched(path, start, end, files_by_name, commentable):
    """True when ``path:start-end`` is code the pull request touched: the path
    is in the PR's file list and either that file carries no readable patch
    (removed, binary, too large) or ANY line from ``start`` to ``end`` is a
    RIGHT-side added or context line inside one of its hunks."""
    if path not in files_by_name:
        return False
    if not (files_by_name[path].get("patch") or ""):
        return True
    lines = commentable.get(path, set())
    return any(start <= n <= end for n in lines)


def already_there(f, files_by_name, commentable):
    """True when finding ``f`` sits only in code the pull request did not
    change: it has a non-empty category outside ``EXEMPT_CATEGORIES``, every
    location parses to a path and line, and none is touched. Anything missing
    or unparsable fails closed (the finding stays counted)."""
    category = f.get("category")
    if not isinstance(category, str) or not category \
            or category in EXEMPT_CATEGORIES:
        return False
    locations = f.get("locations") or []
    if not locations:
        return False
    for loc in locations:
        path, start, end = _parse_location_range(loc)
        if path is None:
            return False
        if _touched(path, start, end, files_by_name, commentable):
            return False
    return True


def effective_verdict(counted, spec_coverage):
    """The verdict the counted findings support: `changes-requested` when any
    has a blocking or unknown severity (a missing one counts as `low`), or any
    ``spec_coverage`` entry is `unmet`; else `pass`."""
    for f in counted:
        sev = f.get("severity", "low")
        if sev in BLOCKING_SEVERITIES or sev not in ("high", "medium", "low"):
            return "changes-requested"
    for entry in (spec_coverage or []):
        if isinstance(entry, dict) and entry.get("state") == "unmet":
            return "changes-requested"
    return "pass"


def validate_payload(obj):
    """Errors in a ``--json`` review payload, one string each; empty when it
    is valid. Checks the required keys, the severity and category enums, the
    verdict recomputed with :func:`effective_verdict`, one path per finding
    (``path:LINE`` or ``path:START-END``), an optional string ``group`` and an
    optional ``refuted`` array."""
    if not isinstance(obj, dict):
        return ["payload is not a JSON object"]
    errors = []
    for key in ("verdict", "findings", "endpoints"):
        if key not in obj:
            errors.append("missing required key %r" % key)
    findings = obj.get("findings")
    if "findings" in obj and not isinstance(findings, list):
        errors.append("findings is not an array")
        findings = None
    if "endpoints" in obj and not isinstance(obj["endpoints"], dict):
        errors.append("endpoints is not an object")
    counted = []
    for n, f in enumerate(findings or [], start=1):
        if not isinstance(f, dict):
            errors.append("finding %d is not an object" % n)
            continue
        counted.append(f)
        fid = f.get("id") if isinstance(f.get("id"), str) and f.get("id") \
            else "finding %d" % n
        for key in ("id", "severity", "category", "locations", "what", "why",
                    "fix"):
            if key not in f:
                errors.append("%s: missing %r" % (fid, key))
        if "severity" in f and f["severity"] not in _SEV_LABEL:
            errors.append("%s: severity %r is not high, medium or low"
                          % (fid, f["severity"]))
        if "category" in f and f["category"] not in CATEGORIES:
            errors.append("%s: category %r is not one of %s"
                          % (fid, f["category"], ", ".join(CATEGORIES)))
        if "group" in f and not isinstance(f["group"], str):
            errors.append("%s: group must be a string" % fid)
        if "locations" in f:
            locs = f["locations"]
            if not isinstance(locs, list) or not locs:
                errors.append("%s: locations must be a non-empty array" % fid)
                continue
            paths = []
            for loc in locs:
                path, _start, _end = _parse_location_range(loc)
                if path is None:
                    errors.append("%s: location %r is not path:LINE or "
                                  "path:START-END" % (fid, loc))
                else:
                    paths.append(path)
            if len(set(paths)) > 1:
                errors.append("%s: locations name more than one path (%s); "
                              "emit one finding per file"
                              % (fid, ", ".join(sorted(set(paths)))))
    if "refuted" in obj:
        refuted = obj["refuted"]
        if not isinstance(refuted, list):
            errors.append("refuted is not an array")
        else:
            for n, r in enumerate(refuted, start=1):
                if not (isinstance(r, dict) and isinstance(r.get("id"), str)
                        and isinstance(r.get("reason"), str)):
                    errors.append("refuted entry %d needs string id and "
                                  "reason" % n)
    if "verdict" in obj and obj.get("verdict") not in ("pass",
                                                       "changes-requested"):
        errors.append("verdict must be one of pass, changes-requested")
    elif findings is not None and isinstance(obj.get("verdict"), str):
        # No diff is available here, so a finding outside the exempt
        # categories may sit wholly outside the hunks and not count (see
        # `already_there`). `pass` is contradicted only by what always
        # counts; `changes-requested` needs something that could count.
        spec = obj.get("spec_coverage")
        if obj["verdict"] == "pass":
            always = [f for f in counted
                      if f.get("category") in EXEMPT_CATEGORIES]
            want = effective_verdict(always, spec)
        else:
            want = effective_verdict(counted, spec)
        if obj["verdict"] != want:
            errors.append("verdict %r contradicts the findings (expected %r)"
                          % (obj["verdict"], want))
    return errors


def _cmd_validate_json(args, gh):
    try:
        with open(args.path, encoding="utf-8") as fh:
            obj = json.load(fh)
    except OSError as exc:
        print("cannot read %s: %s" % (args.path, exc))
        return 1
    except ValueError as exc:
        print("parse error: %s" % exc)
        return 1
    errors = validate_payload(obj)
    print("\n".join(errors) if errors else "OK")
    return 1 if errors else 0


_SEV_RANK = {"low": 0, "medium": 1, "high": 2}
_WORD_RE = re.compile(r"[a-z0-9_]+")


def _what_tokens(f):
    return set(_WORD_RE.findall(str(f.get("what", "")).lower()))


def _same_finding(a, b):
    """Whether two findings are duplicates: they share a path and either
    their ranges overlap or lie within 5 lines and their ``what`` token sets
    have a Jaccard similarity of 0.3 or more, or that similarity is 0.6 or
    more anywhere in the file. Category never decides alone."""
    ra = [r for r in map(_parse_location_range, a.get("locations") or [])
          if r[0] is not None]
    rb = [r for r in map(_parse_location_range, b.get("locations") or [])
          if r[0] is not None]
    shared = [(x, y) for x in ra for y in rb if x[0] == y[0]]
    if not shared:
        return False
    ta, tb = _what_tokens(a), _what_tokens(b)
    union = ta | tb
    if not union:
        return False
    jac = len(ta & tb) / len(union)
    if jac >= 0.6:
        return True
    return jac >= 0.3 and any(x[1] <= y[2] + 5 and y[1] <= x[2] + 5
                              for x, y in shared)


def _merge_pair(a, b):
    top, other = (b, a) if (_SEV_RANK.get(b.get("severity"), 0)
                            > _SEV_RANK.get(a.get("severity"), 0)) else (a, b)
    merged = dict(top)
    if len(str(other.get("why", ""))) > len(str(top.get("why", ""))):
        merged["why"] = other["why"]
    locations = list(top.get("locations") or [])
    for loc in other.get("locations") or []:
        if loc not in locations:
            locations.append(loc)
    merged["locations"] = locations
    return merged


def merge_findings(findings):
    """Deduplicate ``findings``, keeping the order of first appearance. A
    merged finding keeps the higher severity, the longer ``why`` and the union
    of both location sets, primary first; findings in different files never
    merge."""
    out = []
    for f in findings:
        for i, kept in enumerate(out):
            if _same_finding(kept, f):
                out[i] = _merge_pair(kept, f)
                break
        else:
            out.append(dict(f))
    changed = len(out) != len(findings)
    return merge_findings(out) if changed and len(out) > 1 and any(
        _same_finding(out[i], out[j]) for i in range(len(out))
        for j in range(i + 1, len(out))) else out


def _cmd_merge(args, gh):
    try:
        with open(args.path, encoding="utf-8") as fh:
            findings = json.load(fh)
    except (OSError, ValueError) as exc:
        raise ReviewGateError("cannot read %s: %s" % (args.path, exc))
    if not isinstance(findings, list):
        raise ReviewGateError("%s is not a JSON array" % args.path)
    print(json.dumps(merge_findings(findings), separators=(",", ":")))
    return 0


def status_state(verdict, findings=None, disposition="all"):
    """The `semantic-review` commit-status state under the acting ``disposition``
    scope — the one place merge policy acts on a review.

    ``all`` (the default): `success` iff the verdict is a clean pass.
    ``high-only``: `success` iff no finding carries severity `high` — the
    mediums and lows are auto-dispositioned, never implemented, so a red status
    over them would never clear. ``none``: always `success`; the honesty lives
    in the posted findings, not in a status nobody may act on.
    """
    if disposition == "none":
        return "success"
    if disposition == "high-only":
        highs = any((f.get("severity") == "high") for f in (findings or []))
        return "failure" if highs else "success"
    return "success" if verdict == "pass" else "failure"


def fast_pass_eligible(review):
    """Determine whether a pull request is eligible for automatic merging
    without human review.

    A pull request is eligible only when all of these hold:
    1. The review's `verdict` is `pass`.
    2. The review resolved a change whose `location` is `completed`.
    3. `spec_coverage` is non-empty and every entry's `state` is `met`.

    Returns True if eligible, False otherwise.
    """
    # Check verdict
    if review.get("verdict") != "pass":
        return False

    # Check change member and location
    change = review.get("change")
    if not change or change.get("location") != "completed":
        return False

    # Check spec_coverage
    spec_coverage = review.get("spec_coverage", [])
    if not spec_coverage:
        return False

    # Check that all states are "met"
    for coverage in spec_coverage:
        if coverage.get("state") != "met":
            return False

    return True


def _fast_pass_unmet_reason(review):
    """Determine which condition blocked fast-pass eligibility, returning a
    short human string naming the first unmet one. Returns None when all
    conditions are met (the review is eligible)."""
    # Check verdict
    if review.get("verdict") != "pass":
        return "verdict is not pass"

    # Check change member and location
    change = review.get("change")
    if not change:
        return "no change in scope"
    if change.get("location") != "completed":
        return "change location is not completed"

    # Check spec_coverage
    spec_coverage = review.get("spec_coverage", [])
    if not spec_coverage:
        return "spec_coverage is empty"

    # Check that all states are "met"
    for coverage in spec_coverage:
        if coverage.get("state") != "met":
            return "spec_coverage state is not met"

    return None


def _verdict_header(verdict):
    if verdict == "pass":
        return "## Findings: ✅ Ship it"
    return "## Findings: ❌ Fix required"


def _detail_cell(f):
    # Get the first location (primary site)
    locations = f.get("locations") or []
    loc = locations[0] if locations else ""
    # Add "(+N more)" if there are multiple locations
    if len(locations) > 1:
        loc = "%s (+%d more)" % (loc, len(locations) - 1)
    what = (f.get("what") or "").replace("|", "\\|")
    return ("%s — %s" % (loc, what)).strip(" —")


# What the summary says in place of the findings table when the review found
# nothing to report. The copilot skill body tells its reviewer to write the
# same sentence, so a clean review reads identically from either surface.
NO_PROBLEMS = "No problems found."


def review_footer(files):
    """The stat line that closes the summary comment: how much of the pull
    request the review covered, read from the PR's own file list (GitHub's
    per-file ``additions``/``deletions``), never from the reviewer's account
    of itself. Files that carry no line counts still count as files, and a
    list with none at all drops the line counts rather than printing zeros.
    ``None`` when ``files`` holds no usable entry, so the line is omitted
    rather than rendered empty."""
    entries = [f for f in (files or []) if isinstance(f, dict)]
    if not entries:
        return None
    count = len(entries)
    line = "Reviewed %d file%s" % (count, "" if count == 1 else "s")
    counted = [f for f in entries
               if _line_number(f.get("additions"))
               or _line_number(f.get("deletions"))]
    if counted:
        added = sum(f["additions"] for f in counted
                    if _line_number(f.get("additions")))
        removed = sum(f["deletions"] for f in counted
                      if _line_number(f.get("deletions")))
        line += ", +%d -%d lines" % (added, removed)
    return line + "."


HEAD_MARKER_FMT = "<!-- shipd-semantic-review-head %s -->"
_HEAD_MARKER_RE = re.compile(r"<!-- shipd-semantic-review-head (\S+) -->")
EARLIER_OPEN = "<details><summary>Earlier reviews</summary>"
EARLIER_CLOSE = "</details>"
_STAMP_RE = re.compile(r"^(\d{4}-\d\d-\d\d)T(\d\d:\d\d):\d\dZ$")


def _earlier_stamp(comment):
    """The `` — <YYYY-MM-DD HH:MM> UTC`` segment for a summary comment, from
    GitHub's own ``updated_at`` (else ``created_at``); empty when neither is
    present, the raw stamp when it does not parse."""
    stamp = comment.get("updated_at") or comment.get("created_at")
    if not stamp:
        return ""
    match = _STAMP_RE.match(stamp)
    if not match:
        return " \u2014 %s" % stamp
    return " \u2014 %s %s UTC" % match.groups()


def earlier_reviews(previous):
    """Entry lines for the Earlier-reviews block of a re-posted summary,
    newest first: one for the ``previous`` summary comment dict (``None`` →
    no entries), then every entry of its own Earlier-reviews block in
    order."""
    if not previous:
        return []
    body = previous.get("body") or ""
    verdict = "verdict unknown"
    for line in body.splitlines():
        if line.startswith("## Findings: "):
            verdict = line[len("## Findings: "):]
            break
    head = _HEAD_MARKER_RE.search(body)
    sha7 = head.group(1)[:7] if head else "unknown"
    entries = ["- %s \u2014 `%s`%s" % (verdict, sha7, _earlier_stamp(previous))]
    if EARLIER_OPEN in body:
        block = body.split(EARLIER_OPEN, 1)[1].split(EARLIER_CLOSE, 1)[0]
        entries += [ln for ln in block.splitlines() if ln.startswith("- ")]
    return entries


def _numbered_rows(findings):
    """``(label, finding)`` rows for the summary table. Findings sharing a
    non-empty ``group`` string sit on consecutive rows under one number with
    letters (``3a``, ``3b``), at the position of the group's first member; a
    finding with no group, or alone in its group, carries a plain number."""
    members = {}
    for f in findings:
        g = f.get("group")
        if isinstance(g, str) and g:
            members.setdefault(g, []).append(f)
    rows, placed, number = [], set(), 0
    for f in findings:
        if id(f) in placed:
            continue
        g = f.get("group")
        group = members.get(g, [f]) if isinstance(g, str) and g else [f]
        number += 1
        for k, member in enumerate(group):
            placed.add(id(member))
            label = ("%d%s" % (number, chr(ord("a") + k) if k < 26 else k)
                     if len(group) > 1 else str(number))
            rows.append((label, member))
    return rows


def render_summary(review, unanchored, disposition="all", model=None,
                   files=None, fast_pass_outcome=None, room=None,
                   head=None, earlier=None):
    """Render the marker-tagged summary comment body: the ☕ brand line, the
    verdict header, effort, the policy provenance lines, the
    ``# | rating | details`` findings table (or ``NO_PROBLEMS`` in its
    place), an "Additional findings" section carrying the ``unanchored``
    findings in full (they get no inline comment), and — given the PR's
    ``files`` list — the ``review_footer`` stat line as the last line. When
    ``fast_pass_outcome`` is provided, append a one-line fast-pass footer.

    The brand line opens the visible body — the hidden ``MARKER`` stays line 1
    and byte-identical, so upsert matching is unmoved.

    Provenance: a non-``all`` ``disposition`` adds a ``Disposition: <scope>``
    line so a green status over visible findings is explained on the PR, and a
    given ``model`` adds a ``Model: <tier>`` line recorded verbatim — symbolic
    tiers are never resolved here.

    Given a ``room`` (``{"context", "agent"}``, see ``_room``), the gate's
    PR-room Agent Card line follows the fast-pass line, above the footer
    block, so the footer stays last. The summary carries the card only — no
    Message — so it never lists as a room task.

    Given ``head`` (the PR head sha), a hidden ``HEAD_MARKER_FMT`` line
    records it just before the card line. Given a non-empty ``earlier`` (see
    ``earlier_reviews``), a collapsed ``Earlier reviews`` block lists those
    entries after the fast-pass line. A one-line ``SHIPD_REVIEW_BYLINE``
    value (``_byline``) renders as its own paragraph between the brand line
    and the verdict header. Without ``head``, ``earlier``, ``room`` and a
    byline the body is unchanged."""
    verdict = review.get("verdict")
    findings = review.get("findings") or []
    out = [MARKER, "", BRAND_LINE]
    byline = _byline()
    if byline:
        out += ["", byline]
    out += ["", _verdict_header(verdict), "",
           "Effort: %s/5" % review.get("effort", "?")]
    if disposition and disposition != "all":
        out.append("Disposition: %s" % disposition)
    if model:
        out.append("Model: %s" % model)
    out.append("")
    if findings:
        out.append("| # | rating | details |")
        out.append("| --- | --- | --- |")
        for label, f in _numbered_rows(findings):
            sev = f.get("severity", "low")
            rating = "%s %s" % (_SEV_DOT.get(sev, ""), _SEV_LABEL.get(sev, sev))
            detail = _detail_cell(f)
            if f.get("already_there"):
                detail += " (already there)"
            out.append("| %s | %s | %s |" % (label, rating.strip(), detail))
    else:
        out.append(NO_PROBLEMS)
    def bullets(group):
        for f in group:
            sev = f.get("severity", "low")
            locations = f.get("locations") or []
            loc = locations[0] if locations else "(no location)"
            dot = _SEV_DOT.get(sev, "")
            rated_sev = ("%s %s" % (dot, sev)) if dot else sev
            out.append(
                "- **%s** [%s] — %s" % (loc, rated_sev, f.get("what") or ""))
            if len(locations) > 1:
                out.append("  - Also recurs at: " + ", ".join(locations[1:]))
            why, fix = f.get("why"), f.get("fix")
            if why:
                out.append("  - Why: %s" % why)
            if fix:
                out.append("  - Fix: %s" % fix)

    unanchored = [f for f in unanchored if not f.get("already_there")]
    if unanchored:
        out += ["", "### Additional findings",
                "", "_Findings not anchored to a line in the PR diff:_", ""]
        bullets(unanchored)
    there = [f for f in findings if f.get("already_there")]
    if there:
        out += ["", "### Already there, reached by this change",
                "", "_Code this pull request did not change, reached by it. "
                "These never request changes._", ""]
        bullets(there)
    if fast_pass_outcome:
        out += ["", fast_pass_outcome]
    if earlier:
        out += ["", EARLIER_OPEN, ""] + list(earlier) + ["", EARLIER_CLOSE]
    if head or room:
        out.append("")
        if head:
            out.append(HEAD_MARKER_FMT % head)
        if room:
            out.append(_room_card_line(room))
    footer = review_footer(files)
    if footer:
        out += ["", footer]
    return "\n".join(out) + "\n"


def has_gate_marker(body):
    """True when ``body`` carries this gate's hidden marker in either its
    current or its pre-rename form — the single read-side identification every
    marker lookup goes through, so no path recognizes one form and not the
    other."""
    text = body or ""
    return MARKER in text or LEGACY_MARKER in text


# The marker an inline finding comment opens with: ``**<dot> <severity> — ``.
# One format string carries both placeholders — a dot prefix and the
# severity word — so `_sev_marker` (the renderer) and `_SEV_MARKER_RE` (the
# parser) are both derived from it and cannot drift apart.
_SEV_MARKER_FMT = "**%s%s — "


def _sev_marker(severity):
    """The marker an inline finding comment opens with. The renderer here and
    ``parse_severity`` both go through ``_SEV_MARKER_FMT``, so the pair cannot
    drift — the tests cover the render → parse round trip."""
    dot = _SEV_DOT.get(severity, "")
    return _SEV_MARKER_FMT % (("%s " % dot) if dot else "", severity)


# The parser side of `_sev_marker`, derived from `_SEV_MARKER_FMT` via a pair
# of sentinels so the literal format lives in exactly one place. The dot
# group is optional and non-capturing — a finding comment posted before the
# dot existed carries none — so the severity stays capture group 1 either
# way. `_DOT_SENTINEL` and its trailing space are substituted together so an
# absent dot does not leave a stray space behind.
_DOT_SENTINEL = "\x01"
_SEV_SENTINEL = "\x00"
_SEV_MARKER_RE = re.compile(
    "^" + re.escape(_SEV_MARKER_FMT % (_DOT_SENTINEL + " ", _SEV_SENTINEL))
    .replace(re.escape(_DOT_SENTINEL + " "),
             "(?:(?:%s) )?" % "|".join(_SEV_DOT.values()))
    .replace(re.escape(_SEV_SENTINEL), "(%s)" % "|".join(_SEV_DOT)))


def parse_severity(body):
    """The severity of a gate-authored inline finding comment, read back from
    the marker ``_inline_body`` rendered, or ``None`` when ``body`` does not
    open with one (a human's comment, or a body this gate did not write)."""
    match = _SEV_MARKER_RE.match((body or "").lstrip())
    return match.group(1) if match else None


def _parse_what(body):
    """The `what` text of a gate-authored inline finding comment, read back
    from its opening line — the same one `parse_severity` matches — or
    ``None`` when the body does not open with the severity marker."""
    first_line = (body or "").lstrip().split("\n", 1)[0]
    match = _SEV_MARKER_RE.match(first_line)
    if not match:
        return None
    rest = first_line[match.end():]
    if rest.endswith("**"):
        rest = rest[:-2]
    return rest


def _finding_hash(path, what, index=0):
    """The finding identity `_inline_body` embeds and `prior` matches against:
    the first twelve hex characters of the SHA-256 of ``path``, a newline,
    ``what`` lowercased with whitespace runs collapsed to a single space, and
    optionally an ``index``. Every marker the poster renders is index-free:
    one finding is one identity and one disposition, whatever its locations.
    The index is legacy — only `finding_identities` computes it, so a thread
    an earlier gate posted per location keeps matching.

    A line number is deliberately excluded — a finding's line moves as the
    diff around it changes, so an anchor-based identity would miss the
    recurrence it exists to catch. A non-zero ``index`` adds one more digest
    input; index 0 is byte-identical to the index-free hash."""
    normalized = " ".join((what or "").lower().split())
    # Only include index in the digest when it's non-zero (multi-location case)
    if index > 0:
        payload = "%s\n%s\n%d" % (path or "", normalized, index)
    else:
        payload = "%s\n%s" % (path or "", normalized)
    digest = hashlib.sha256(payload.encode("utf-8"))
    return digest.hexdigest()[:12]


_FINDING_MARKER_RE = re.compile(r"<!-- shipd-finding ([0-9a-f]{12}) -->")


def _extract_finding_hash(body):
    """The hash carried by a rendered inline body's hidden identity marker, or
    ``None`` when ``body`` carries none (a human's comment, or a body this
    gate did not write)."""
    match = _FINDING_MARKER_RE.search(body or "")
    return match.group(1) if match else None


def _line_number(value):
    """True when ``value`` is a usable line number — an int, and not the bool
    that ``isinstance(True, int)`` would otherwise let through."""
    return isinstance(value, int) and not isinstance(value, bool)


def _suggestion(f, commentable=None):
    """The ``(start_line, end_line, lines)`` of a finding's committable
    suggestion, or ``None`` when it declares none or declares one this poster
    will not commit.

    The reviewer supplies the judgement in an optional ``suggestion`` object —
    ``{"confident": true, "start_line": n, "end_line": m, "lines": [...]}`` —
    and this is the whitelist it must pass. Anything else degrades to prose
    rather than failing: a wrong shape costs a suggestion, never a review.

    * ``confident`` must be exactly ``True``: the reviewer's own declaration
      that the fix is right, which is what a one-click apply rests on.
    * A ``start_column``/``end_column`` key declares an edit *inside* a line,
      which a whole-line suggestion cannot express.
    * ``start_line``/``end_line`` must be ints with ``start_line <= end_line``:
      one contiguous range is the only shape GitHub commits, so a missing or
      inverted bound is a discontiguous fix by another name.
    * ``lines`` must be a non-empty list of strings — the whole replacement
      lines. Its length need not match the range: a fix may add or remove
      lines.
    * Given a ``commentable`` set, every line in the range must be in it; a
      comment spanning a line the diff does not carry is rejected outright,
      which would cost the whole review POST. ``None`` skips that check.
    """
    sug = f.get("suggestion")
    if not isinstance(sug, dict) or sug.get("confident") is not True:
        return None
    if "start_column" in sug or "end_column" in sug:
        return None
    start, end = sug.get("start_line"), sug.get("end_line")
    if not (_line_number(start) and _line_number(end)) or start > end:
        return None
    lines = sug.get("lines")
    if not isinstance(lines, list) or not lines:
        return None
    if not all(isinstance(line, str) for line in lines):
        return None
    if commentable is not None and not all(
            n in commentable for n in range(start, end + 1)):
        return None
    return start, end, lines


# The highest per-location index the earlier identity scheme could carry.
LEGACY_INDEX_MAX = 15


def finding_identities(f):
    """Every identity ``f`` may carry on a thread, so `prior --from` maps a
    thread to its finding across scheme changes: per distinct path, in
    location order, the index-free hash this gate renders now, then the
    legacy per-location hashes ``_finding_hash(path, what, i)`` for i in
    1..15. A finding once posted at ``a.py:3`` and ``b.py:9`` and since split
    by file therefore still finds both of its threads."""
    out, seen = [], set()
    for loc in f.get("locations") or []:
        path, _line = _parse_location(loc)
        if path is None or path in seen:
            continue
        seen.add(path)
        out.append(_finding_hash(path, f.get("what")))
        out += [_finding_hash(path, f.get("what"), i)
                for i in range(1, LEGACY_INDEX_MAX + 1)]
    return out


def _inline_body(f, suggestion=None, location_index=0, room=None):
    """The text body of one anchored inline comment — the finding's what / why
    / fix as prose, followed by a committable ``suggestion`` fenced block when
    ``suggestion`` is the ``(start, end, lines)`` triple ``_suggestion``
    accepted for this finding. The prose and the leading severity marker are
    the same either way, so ``parse_severity`` reads a suggestion-carrying body
    exactly as it reads any other.

    The hidden ``<!-- shipd-finding <hash> -->`` identity marker closes the
    body — after any suggestion fence, never before the leading severity
    marker, so `parse_severity`'s lstripped-start match stays untouched. The
    hash comes from `_finding_hash` against the finding's location path (the
    line dropped, so a moved line still matches), its `what` text, and
    nothing else: locations in one file share one identity, the unit of
    disposition.

    When a finding has multiple locations (all in one file), this one comment
    names every other site on an "Also recurs at:" line.

    Given a ``room``, one PR-room Message line (``_room_finding_line``) opens
    an ``input-required`` task for this site, placed before the blank line
    that precedes the closing identity marker; without one the body is
    unchanged.

    No emoji."""
    sev = f.get("severity", "low")
    parts = [_sev_marker(sev) + "%s**" % (f.get("what") or "")]
    if f.get("why"):
        parts.append("")
        parts.append(f["why"])
    if f.get("fix"):
        parts.append("")
        parts.append("Fix: %s" % f["fix"])
    if suggestion:
        parts += ["", "```suggestion"] + list(suggestion[2]) + ["```"]

    # Get all locations for the finding
    locations = f.get("locations") or []

    # Get the path for this location
    path = line = None
    if locations and location_index < len(locations):
        path, line = _parse_location(locations[location_index])

    # If there are multiple locations, append "Also recurs at:"
    if len(locations) > 1:
        other_locations = [locations[i] for i in range(len(locations))
                          if i != location_index]
        parts.append("")
        parts.append("Also recurs at: " + ", ".join(other_locations))

    digest = _finding_hash(path, f.get("what"))
    if room:
        parts += ["", _room_finding_line(room, f, path, line, digest)]
    parts += ["", "<!-- shipd-finding %s -->" % digest]
    return "\n".join(parts)


def _status_description(review, disposition="all"):
    all_findings = review.get("findings") or []
    findings = [f for f in all_findings if not f.get("already_there")]
    there = len(all_findings) - len(findings)
    verdict = review.get("verdict") or "unknown"
    suffix = ("" if not disposition or disposition == "all"
              else " (disposition %s)" % disposition)
    extra = ", %d already there" % there if there else ""
    if not findings:
        if there:
            return ("%s: %d already there%s" % (verdict, there, suffix))[:140]
        return ("%s: no findings%s" % (verdict, suffix))[:140]
    counts = {"high": 0, "medium": 0, "low": 0}
    for f in findings:
        counts[f.get("severity", "low")] = counts.get(f.get("severity", "low"), 0) + 1
    parts = ["%d %s" % (counts[s], s) for s in ("high", "medium", "low")
             if counts.get(s)]
    return ("%s: %s%s%s" % (verdict, ", ".join(parts), extra, suffix))[:140]


# --- PR room markers --------------------------------------------------------

def _plugin_version():
    """The plugin manifest's ``version``, read as `room.py join` reads it —
    ``""`` on any failure, so an unreadable manifest never blocks a post."""
    try:
        with open(PLUGIN_MANIFEST, encoding="utf-8") as fh:
            return str(json.load(fh).get("version") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def _room(repo, number, agent=ROOM_AGENT, to=None):
    """The room ``post`` threads to every renderer: the PR's context id, the
    speaking agent (the gate's fixed name unless ``--room-agent`` names one)
    and, where ``--room-to`` names one, the agent each finding task is
    addressed to."""
    return {"context": "%s#%d" % (repo, number), "agent": agent, "to": to}


def _room_card_line(room):
    """The gate's Agent Card marker line — the first-marker read of the
    summary sees the gate as a room participant."""
    card = room_schema.AgentCard(
        name=room["agent"], description="shipd semantic-review gate",
        skills=(CONTEXT,), version=_plugin_version())
    return room_schema.render_marker(
        room_schema.CARD_MARKER, room_schema.card_to_dict(card))


def _room_finding_line(room, f, path, line, digest):
    """An anchored finding's Message marker line: an ``input-required``
    round-1 task for any agent with the `review-finding` skill, addressed to
    no one (or to ``room["to"]`` when ``--room-to`` named an agent). No ``taskId`` — the review POST returns no per-comment ids, so
    ``build_tasks`` takes the inline comment's own id. The data part carries
    this site's identity ``digest`` and the finding's full ``locations`` list
    so a picker needs no prose parsing."""
    msg = room_schema.Message(
        role="agent",
        parts=({"kind": "text", "text": f.get("what") or ""},
               {"kind": "data",
                "data": {"severity": f.get("severity", "low"), "path": path,
                         "line": line, "hash": digest, "why": f.get("why"),
                         "fix": f.get("fix"),
                         "locations": list(f.get("locations") or [])}}),
        context_id=room["context"], agent=room["agent"],
        metadata=dict({"round": 1, "skill": ROOM_SKILL,
                       "state": "input-required"},
                      **({"to": room["to"]} if room.get("to") else {})))
    return room_schema.render_marker(
        room_schema.MESSAGE_MARKER, room_schema.message_to_dict(msg))


# --- gh interactions --------------------------------------------------------

def _resolve_pr(gh, pr):
    rc, out, err = gh(["pr", "view", str(pr),
                       "--json", "number,baseRefOid,headRefOid,url"])
    if rc != 0:
        _fail("gh pr view %s failed: %s" % (pr, err.strip()))
    d = json.loads(out)
    return d["number"], d["baseRefOid"], d["headRefOid"], d.get("url")


def _pr_merge_base(git, base_sha, head_sha):
    """The merge base of the pull request's own ``baseRefOid`` and
    ``headRefOid``, through the injectable ``git`` runner — what `post`'s
    base guard compares the review payload's own `endpoints.merge_base`
    against. Returns None when the runner fails (e.g. a shallow clone
    missing one of the two commits), which the guard treats as a mismatch —
    an unresolvable base is never treated as a verified one."""
    rc, out, _err = git(["merge-base", base_sha, head_sha])
    return out.strip() if rc == 0 and out.strip() else None


def _resolve_repo(gh):
    rc, out, err = gh(["repo", "view", "--json", "nameWithOwner"])
    if rc != 0:
        _fail("gh repo view failed: %s" % err.strip())
    return json.loads(out)["nameWithOwner"]


def _default_branch(gh):
    rc, out, err = gh(["repo", "view", "--json", "defaultBranchRef"])
    if rc != 0:
        _fail("resolving default branch failed: %s" % err.strip())
    return json.loads(out)["defaultBranchRef"]["name"]


# GitHub's largest page. A listing is complete once a page comes back short.
_PAGE_SIZE = 100
# A stop for a listing that never comes back short (GitHub caps a pull
# request's file listing at 3000 entries).
_MAX_PAGES = 50


def _paged(gh, path):
    """Every item of a GitHub list endpoint, read page by page. Returns
    ``(items, error)``; ``error`` is the failing page's stderr, else ``None``.
    One page holds at most ``_PAGE_SIZE`` items, so reading only the first
    silently drops the rest of a long listing."""
    items = []
    for page in range(1, _MAX_PAGES + 1):
        rc, out, err = gh(["api", "%s?per_page=%d&page=%d"
                           % (path, _PAGE_SIZE, page)])
        if rc != 0:
            return items, err.strip() or "gh api failed"
        batch = json.loads(out or "[]")
        items.extend(batch)
        if len(batch) < _PAGE_SIZE:
            return items, None
    return items, "listing exceeds %d pages" % _MAX_PAGES


def _pr_files(gh, repo, number):
    """Every file of the pull request. A pull request over one page of files
    must not lose the rest: a finding on a file the poster cannot see is
    filed as outside the diff, which can turn a failing verdict green."""
    files, err = _paged(gh, "repos/%s/pulls/%d/files" % (repo, number))
    if err:
        _fail("fetching PR files failed: %s" % err)
    return files


def _find_summary(gh, repo, number):
    """The existing summary comment dict (current or legacy marker), or
    ``None`` when the pull request has none. A listing cut short is never read
    as complete: a summary on an unread page would be posted a second time,
    and its record of earlier reviews lost."""
    comments, err = _paged(gh, "repos/%s/issues/%d/comments" % (repo, number))
    if err:
        _fail("fetching PR comments failed: %s" % err)
    return next((c for c in comments if has_gate_marker(c.get("body"))), None)


def _upsert_summary(gh, repo, number, body, known=None):
    """Create the marker summary comment or edit the existing one in place — a
    comment carrying either the current or the legacy marker is *the* summary,
    so a pre-rename PR is edited rather than given a second one. Returns the
    comment's html_url.

    ``known`` is a dict one `post` run shares across its upserts. Its ``id``
    is the summary's id, or ``None`` when the run's one listing found none.
    Each upsert records the id it wrote, so a later one edits that comment
    without listing the comments again: a listing that fails after the status
    is set would otherwise stop the post part-way. A write that answers with
    no id drops the key, so the next upsert lists the comments again."""
    if known is not None and "id" in known:
        comment_id = known["id"]  # None: the listing found no summary yet
    else:
        existing = _find_summary(gh, repo, number)
        comment_id = existing["id"] if existing else None
    payload = json.dumps({"body": body})
    if comment_id is not None:
        rc, out, err = gh(
            ["api", "repos/%s/issues/comments/%d" % (repo, comment_id),
             "-X", "PATCH", "--input", "-"], input=payload)
    else:
        rc, out, err = gh(
            ["api", "repos/%s/issues/%d/comments" % (repo, number),
             "-X", "POST", "--input", "-"], input=payload)
    if rc != 0:
        _fail("posting summary comment failed: %s" % err.strip())
    comment = json.loads(out or "{}")
    if known is not None:
        if comment.get("id") is not None:
            known["id"] = comment["id"]
        elif comment_id is None:
            # A create answered without an id: forget that none was found, so
            # the next upsert lists the comments instead of creating a second
            # one. An edit keeps the id it edited, which is still correct.
            known.pop("id", None)
    return comment.get("html_url")


def _set_status(gh, repo, sha, state, description, target_url):
    payload = json.dumps({"state": state, "context": CONTEXT,
                          "description": description,
                          "target_url": target_url or ""})
    rc, _out, err = gh(["api", "repos/%s/statuses/%s" % (repo, sha),
                        "-X", "POST", "--input", "-"], input=payload)
    if rc != 0:
        _fail("setting commit status failed: %s" % err.strip())


def _review_comment(f, path, line, commentable=None, location_index=0,
                    room=None):
    """One inline comment payload for an anchored finding. A finding carrying
    a committable suggestion anchors on the range that suggestion replaces —
    GitHub applies a suggestion to the lines its comment spans — and a
    multi-line range takes the ``start_line``/``line`` pair; every other
    finding keeps its location-line anchor unchanged.

    A suggestion attaches only when the finding's one comment anchors at
    locations[0]; otherwise the comment is prose only. ``room`` passes through to
    ``_inline_body``."""
    # Suggestions only attach to the primary location (index 0)
    suggestion = _suggestion(f, commentable) if location_index == 0 else None
    comment = {"path": path, "side": "RIGHT",
               "body": _inline_body(f, suggestion, location_index=location_index,
                                    room=room)}
    if suggestion is None:
        comment["line"] = line
        locations = f.get("locations") or []
        if location_index < len(locations):
            _p, loc_start, _end = _parse_location_range(
                locations[location_index])
            # A range spans several lines only when every line of it sits
            # in the diff's commentable lines; GitHub rejects a comment
            # crossing a hunk gap, so otherwise only the end line anchors.
            if (loc_start is not None and loc_start < line
                    and (commentable is None
                         or all(n in commentable
                                for n in range(loc_start, line + 1)))):
                comment["start_line"] = loc_start
                comment["start_side"] = "RIGHT"
        return comment
    start, end, _lines = suggestion
    if start != end:
        comment["start_line"] = start
        comment["start_side"] = "RIGHT"
    comment["line"] = end
    return comment


def _acting_login(gh):
    """The login the gate posts as, or ``""`` when it cannot be read.

    Reuses the room's reader: ``gh api user`` first, then the GraphQL
    viewer, because a GitHub App installation token is refused ``/user``."""
    import room
    return room._login(gh, {})


def _pr_author(gh, pr):
    """The login of pull request ``pr``'s author, or ``""`` when unreadable."""
    rc, out, _err = gh(["pr", "view", str(pr), "--json", "author"])
    if rc != 0:
        return ""
    try:
        data = json.loads(out or "null")
    except ValueError:
        return ""
    author = data.get("author") if isinstance(data, dict) else None
    return str(author.get("login") or "") if isinstance(author, dict) else ""


def _review_event(state, login, author):
    """The review event for status ``state``: the neutral ``COMMENT`` when
    either login is unknown or they name one account — GitHub rejects
    self-approval — else the decision the state maps to.
    ``room.same_account`` ignores case and matches a GitHub App's two names
    (``app/<slug>`` and ``<slug>[bot]``)."""
    import room
    if not login or not author or room.same_account(login, author):
        return NEUTRAL_EVENT
    return DECISION_EVENTS[state]


def _verdict_line(review, sha, disposition="all"):
    """The review body's verdict line: the summary header's verdict words in
    bold, the counts the commit status description carries after its first
    ``: ``, and the reviewed commit, e.g. ``**✅ Ship it** — no findings ·
    commit `dbc5a97` ``."""
    words = _verdict_header(review.get("verdict"))[len("## Findings: "):]
    counts = _status_description(review, disposition).split(": ", 1)[-1]
    return "**%s** \u2014 %s \u00b7 commit `%s`" % (words, counts, sha[:7])


def _post_review(gh, repo, number, sha, anchored, event, login,
                 commentable=None, room=None, summary=None, verdict=None):
    """Post one review of ``event`` with the ``anchored`` inline comments, each
    carrying its finding's committable suggestion where ``commentable`` — the
    per-path RIGHT-side line sets ``post`` already computed — admits one.
    ``login`` is the acting login for the heading. Given a ``room``, every
    inline comment opens a PR-room task. Returns True on success, False on
    rejection (e.g. a 422 from an un-anchorable line). The heading speaks as
    the room's agent; given ``summary`` (the rendered full summary, minus its
    hidden marker line) the body is the heading, a blank line, then that
    summary, in place of the pointer; otherwise it is the heading, the
    ``verdict`` line (`_verdict_line`), then the pointer. A one-line
    ``SHIPD_REVIEW_BYLINE`` value adds its own paragraph right after the
    heading, ahead of the rest."""
    comments = [
        _review_comment(f, p, ln,
                        None if commentable is None
                        else commentable.get(p, set()),
                        location_index=idx, room=room)
        for f, p, ln, idx in anchored]
    heading = "### " + room_schema.speaker_heading(
        (room or {}).get("agent") or ROOM_AGENT, "reviewer", login,
        brand=True)
    pointer = ("Semantic review: %d inline comments. Full report in the "
               "summary comment." % len(comments) if comments else
               "Semantic review posted. Full report in the summary comment.")
    body = ("%s\n\n%s" % (heading, summary) if summary
            else "\n".join(l for l in (heading, verdict, pointer) if l))
    byline = _byline()
    if byline:
        # One paragraph under the heading; the rest of the body is unchanged.
        rest = body[len(heading):].lstrip("\n")
        body = "%s\n\n%s\n\n%s" % (heading, byline, rest)
    payload = json.dumps({"commit_id": sha, "event": event,
                          "body": body, "comments": comments})
    rc, _out, _err = gh(["api", "repos/%s/pulls/%d/reviews" % (repo, number),
                         "-X", "POST", "--input", "-"], input=payload)
    return rc == 0


def _gate_workflow_present(gh, repo, base_sha):
    """Whether the CI gate workflow exists at the PR's base commit:
    ``"present"`` (the read succeeded), ``"absent"`` (``HTTP 404``) or
    ``"unreadable"`` (any other failure), with the failure text second."""
    rc, _out, err = gh(["api", "repos/%s/contents/%s?ref=%s"
                        % (repo, GATE_WORKFLOW_PATH, base_sha)])
    if rc == 0:
        return "present", ""
    if "HTTP 404" in (err or ""):
        return "absent", ""
    return "unreadable", (err or "").strip()


def _review_body_summary(text):
    """``render_summary`` text without its hidden marker line and the blank
    line after it, for use as a review body. The byline paragraph under the
    brand line is dropped too: ``_post_review`` places it under the speaker
    heading, once."""
    lines = text.splitlines()
    if lines and lines[0] == MARKER:
        lines = lines[1:]
        if lines and not lines[0].strip():
            lines = lines[1:]
    byline = _byline()
    if (byline and lines[:1] == [BRAND_LINE] and len(lines) >= 3
            and not lines[1].strip() and lines[2] == byline):
        lines = lines[:1] + lines[3:]
    return "\n".join(lines) + "\n"


def _room_claim_fence(gh, claim, head=None, posted=False):
    """Check the room review ``claim`` (a no-op without one); a lost claim
    stops the post before its next GitHub write. ``head`` is the pull
    request's current head the claim must name; ``posted`` words the failure
    for the check that runs after the summary is already posted."""
    if claim is None:
        return
    import room_claim
    try:
        if head is not None and claim.sha != head:
            raise room_claim.room.RoomError(
                "the pull request head moved from %s to %s"
                % (claim.sha[:7], head[:7]))
        room_claim.fence(gh, claim)
    except room_claim.room.RoomError as exc:
        raise RoomClaimLost(
            "room claim lost: %s; %s" % (exc, "summary posted, review not "
                                         "submitted" if posted
                                         else "nothing posted"))


def _reject_multi_path(review):
    """Refuse a payload whose finding names more than one path, before any
    write: a finding is one file's, and a defect across files is one finding
    per file linked by ``group``."""
    for n, f in enumerate(review.get("findings") or [], start=1):
        paths = []
        for loc in (f.get("locations") or []) if isinstance(f, dict) else []:
            path, _line = _parse_location(loc)
            if path is not None and path not in paths:
                paths.append(path)
        if len(paths) > 1:
            _fail("finding %s names more than one path (%s); emit one "
                  "finding per file, linked by `group`. Nothing was posted."
                  % (f.get("id") or n, ", ".join(paths)))


def post(pr, review, gh, out=_noop, disposition="all", model=None, git=None,
         status="set", room_agent=None, room_to=None):
    """Publish ``review`` (a parsed /s:review --json object) to pull request
    ``pr`` through the ``gh`` seam. ``disposition`` is the acting review-stage
    scope (see ``status_state``) and ``model`` the tier the reviewing session
    ran on, both recorded as provenance in the summary. ``git`` is the
    injectable runner the base guard computes the pull request's own merge
    base through; it defaults to the real ``git`` binary (``_default_git``),
    resolved lazily here rather than frozen as the parameter's own default so
    a test can patch the module attribute instead of threading the fake
    through every call. ``status`` is ``set`` (today's behaviour), ``off``
    (set no status, run no fast-pass) or ``auto`` (``off`` where the CI gate
    workflow exists at the base commit or cannot be read, else ``set``).
    ``room_agent`` makes the finding tasks and the review heading speak as
    that agent and puts the full summary in the review body; ``room_to``
    addresses each finding task to an agent. Returns a small result dict."""
    git = git or _default_git
    _reject_multi_path(review)
    claim = None
    if room_agent and os.environ.get(CLAIM_ENV):
        import room_claim
        try:
            claim = room_claim.Claim.from_env(os.environ[CLAIM_ENV])
        except room_claim.room.RoomError as exc:
            raise RoomClaimLost("room claim lost: %s; nothing posted" % exc)
    if room_agent and claim is None and \
            os.environ.get(CLAIM_REQUIRED_ENV) == "1":
        raise RoomClaimLost(
            "room claim lost: this turn holds no claim; nothing posted")
    number, base_sha, sha, pr_url = _resolve_pr(gh, pr)
    pr_merge_base = _pr_merge_base(git, base_sha, sha)
    payload_merge_base = (review.get("endpoints") or {}).get("merge_base")
    if not payload_merge_base:
        _fail("review payload carries no endpoints.merge_base — an "
              "unverified base is not a verified base. A --linear "
              "(two-dot) review carries no merge base and cannot be "
              "posted; re-run the review without --linear.")
    if payload_merge_base != pr_merge_base:
        _fail("base mismatch: the pull request's own merge base is %r, "
              "but the review's endpoints.merge_base is %r"
              % (pr_merge_base, payload_merge_base))
    repo = _resolve_repo(gh)
    # The PR room every summary upsert below carries; the reviews' own room
    # speaks as ``--room-agent`` while the summary card keeps the gate's name.
    room = _room(repo, number)
    review_room = (_room(repo, number, room_agent, room_to)
                   if room_agent else room)
    skip_reason = None
    if status == "off":
        skip_reason = "--status off"
    elif status == "auto":
        found, detail = _gate_workflow_present(gh, repo, base_sha)
        if found == "present":
            skip_reason = "gate workflow present"
        elif found == "unreadable":
            skip_reason = "gate workflow unreadable"
            out("warning: could not read %s at %s (%s); leaving the "
                "semantic-review status alone"
                % (GATE_WORKFLOW_PATH, base_sha[:7], detail or "no error"))
    files = _pr_files(gh, repo, number)
    commentable = {f.get("filename"): commentable_lines(f.get("patch") or "")
                   for f in files}
    files_by_name = {f.get("filename"): f for f in files}
    findings = [
        dict(f, already_there=True)
        if already_there(f, files_by_name, commentable) else f
        for f in (review.get("findings") or [])]
    counted = [f for f in findings if not f.get("already_there")]
    effective = effective_verdict(counted, review.get("spec_coverage"))
    if effective != review.get("verdict"):
        out("verdict reconciled: payload said %s, findings say %s"
            % (review.get("verdict"), effective))
    review = dict(review, verdict=effective, findings=findings)
    threadable = [f for f in counted
                  if f.get("severity", "low") in BLOCKING_SEVERITIES]
    anchored, unanchored = _split_findings(threadable, commentable)
    unanchored += [f for f in counted if f not in threadable]

    state = status_state(effective, counted, disposition)
    # Computed once, before the first upsert, so this run's own fold and
    # fast-pass re-upserts never add an entry.
    summary = _find_summary(gh, repo, number)
    earlier = earlier_reviews(summary)
    # The one comment listing of this run; every upsert below reuses its id.
    known = {"id": summary["id"] if summary else None}
    _room_claim_fence(gh, claim, head=sha)
    comment_url = _upsert_summary(
        gh, repo, number,
        render_summary(review, unanchored, disposition, model, files,
                       room=room, head=sha, earlier=earlier), known=known)
    if skip_reason is None:
        _set_status(gh, repo, sha, state,
                    _status_description(review, disposition), comment_url)
    out("summary comment: %s" % (comment_url or "(created)"))

    if _byline_raw() and not _byline():
        out(BYLINE_MULTILINE_WARNING)
    login = _acting_login(gh)
    author = _pr_author(gh, pr)
    event = _review_event(state, login, author)
    if event == NEUTRAL_EVENT and login and author:
        out("review comment-only: %s is the pull request author and GitHub "
            "rejects self-approval" % login)
    submitted = None
    # Every post submits one review, so each run leaves its own entry stating
    # its verdict: a decision because a required approval needs a review
    # object, and a neutral COMMENT body-only when nothing anchors.
    # ``commentable`` travels with the anchored findings: `_split_findings`
    # above stays the one decision on inline-vs-fold — an unanchorable
    # finding is already folded here, suggestion or not — and the same
    # sets it consulted then decide whether a suggestion's range is
    # committable, rather than a second anchoring pass over the diff.
    body_summary = (
        _review_body_summary(render_summary(
            review, unanchored, disposition, model, files))
        if room_agent else None)
    verdict = _verdict_line(review, sha, disposition)
    _room_claim_fence(gh, claim, posted=True)
    if _post_review(gh, repo, number, sha, anchored, event, login,
                    commentable, room=review_room, summary=body_summary,
                    verdict=verdict):
        submitted = event
    else:
        # An inline review was rejected: fold every finding into the
        # summary so nothing is lost, then retry with no inline comments
        # and the same event. A body-only review has nothing to fold.
        if anchored:
            out("inline review rejected; folding findings into the "
                "summary")
            _upsert_summary(
                gh, repo, number,
                render_summary(review, findings, disposition, model,
                               files, room=room, head=sha,
                               earlier=earlier), known=known)
        if room_agent and anchored:
            body_summary = _review_body_summary(render_summary(
                review, findings, disposition, model, files))
        # A neutral COMMENT that was already body-only is not re-sent: the
        # retry would be identical. A decision event keeps its one retry.
        if (anchored or event != NEUTRAL_EVENT) and _post_review(
                gh, repo, number, sha, [], event, login,
                room=review_room, summary=body_summary, verdict=verdict):
            submitted = event
        elif event != NEUTRAL_EVENT:
            if _post_review(gh, repo, number, sha, [], NEUTRAL_EVENT,
                            login, room=review_room,
                            summary=body_summary, verdict=verdict):
                submitted = NEUTRAL_EVENT
                out("review decision %s was not recorded; submitted a "
                    "comment review instead" % event)
            else:
                out("review decision %s was not recorded; the fallback "
                    "comment review was also rejected" % event)
        else:
            out("review was not recorded; the comment review was rejected")

    if claim is not None:
        import room_claim
        try:
            room_claim.mark_done(gh, claim)
            room_claim.set_status(gh, repo, sha, room_agent, "success",
                                  "review posted")
        except room_claim.room.RoomError as exc:
            out("warning: could not mark the room claim done: %s" % exc)

    # Fast-pass auto-merge logic
    fast_pass_armed = False
    fast_pass_outcome_line = None
    if skip_reason is not None:
        pass
    elif fast_pass_eligible(review):
        # Check if SHIPD_FAST_PASS variable is set
        rc, _, _ = gh(["variable", "get", "SHIPD_FAST_PASS"])
        if rc == 0:
            # Attempt to merge
            merge_rc, _, _ = gh(["pr", "merge", str(number), "--auto",
                                 "--squash", "--delete-branch"])
            if merge_rc == 0:
                fast_pass_armed = True
                fast_pass_outcome_line = "**Fast-pass:** armed — merging automatically."
                out("fast-pass auto-merge armed")
            else:
                fast_pass_outcome_line = "**Fast-pass:** not armed — merge call failed."
                out("fast-pass auto-merge merge call failed")
        else:
            fast_pass_outcome_line = "**Fast-pass:** not armed — SHIPD_FAST_PASS not enabled."
    else:
        reason = _fast_pass_unmet_reason(review)
        fast_pass_outcome_line = "**Fast-pass:** not armed — %s." % reason

    # Update the summary comment with the fast-pass outcome
    comment_url = _upsert_summary(
        gh, repo, number,
        render_summary(review, unanchored, disposition, model, files,
                       fast_pass_outcome=fast_pass_outcome_line,
                       room=room, head=sha, earlier=earlier), known=known)

    if skip_reason is None:
        out("semantic-review status: %s" % state)
    else:
        out("semantic-review status: not set (%s)" % skip_reason)
    return {"state": state, "summary_url": comment_url,
            "anchored": len(anchored), "unanchored": len(unanchored),
            "disposition": disposition, "fast_pass_armed": fast_pass_armed,
            "review_event": submitted, "status_set": skip_reason is None}


def _enabled(value):
    """Normalize a protection field to a bool — GET returns ``{"enabled": ...}``
    for the toggle fields, while PUT expects a bare boolean."""
    if isinstance(value, dict):
        return bool(value.get("enabled"))
    return bool(value)


def _pr_reviews_put(value):
    """Translate a GET-shaped ``required_pull_request_reviews`` object into the
    subset the PUT accepts, or ``None`` when the field is unset."""
    if not value:
        return None
    body = {
        "dismiss_stale_reviews": bool(value.get("dismiss_stale_reviews")),
        "require_code_owner_reviews": bool(
            value.get("require_code_owner_reviews")),
        "required_approving_review_count": value.get(
            "required_approving_review_count", 0),
    }
    if "require_last_push_approval" in value:
        body["require_last_push_approval"] = bool(
            value.get("require_last_push_approval"))
    return body


def _restrictions_put(value):
    """Translate GET-shaped ``restrictions`` (users/teams/apps objects) into the
    PUT's login/slug lists, or ``None`` when unrestricted."""
    if not value:
        return None
    return {
        "users": [u.get("login") for u in value.get("users", [])],
        "teams": [t.get("slug") for t in value.get("teams", [])],
        "apps": [a.get("slug") for a in value.get("apps", [])],
    }


# Optional toggle fields that PUT accepts as bare booleans; carried through from
# the current protection when present so the write preserves them.
_PROTECTION_TOGGLES = (
    "required_linear_history", "allow_force_pushes", "allow_deletions",
    "block_creations", "required_signatures", "lock_branch",
    "allow_fork_syncing",
)


def _not_protected(err):
    """True when a protection read failed because the branch simply has no
    protection yet — the ``Branch not protected (HTTP 404)`` gh reports. Any
    other failure (a denial, a missing repository, a transport error) is a real
    read failure and must not be mistaken for "unprotected"."""
    text = (err or "").lower()
    return "branch not protected" in text and "http 404" in text


def _protection_put_body(current, contexts, conversation, strict_default=True):
    """Build the full-protection PUT body from the ``current`` GET object,
    setting the required-check ``contexts`` and the ``conversation`` resolution
    flag while preserving every other protection field (translated to the PUT's
    flatter shape). The four keys PUT requires are always present (nullable).
    ``strict_default`` is the ``strict`` used when ``current`` names none — the
    creation case, where false keeps auto-merged PRs off the update-branch
    treadmill. The required checks are written as ``checks``, one entry per
    context with an explicit ``app_id`` of null, rather than the legacy
    ``contexts`` field: a null ``app_id`` states that any source may report the
    check, which is what lets a status posted by a person satisfy it."""
    rsc = current.get("required_status_checks") or {}
    body = {
        "required_status_checks": {
            "strict": bool(rsc.get("strict", strict_default)),
            "checks": [{"context": c, "app_id": None} for c in contexts],
        },
        "enforce_admins": _enabled(current.get("enforce_admins")),
        "required_pull_request_reviews": _pr_reviews_put(
            current.get("required_pull_request_reviews")),
        "restrictions": _restrictions_put(current.get("restrictions")),
        "required_conversation_resolution": conversation,
    }
    for field in _PROTECTION_TOGGLES:
        if field in current:
            body[field] = _enabled(current.get(field))
    return body


def protect(gh, remove=False, out=_noop):
    """Add (or with ``remove``, remove) the ``semantic-review`` required check
    **and** the ``required_conversation_resolution`` requirement on the default
    branch, preserving every other protection field. The pair is set together
    via the full-protection GET + PUT (conversation resolution has no
    sub-resource endpoint). An unprotected branch — whose read 404s — gains the
    minimal protection instead of failing: `semantic-review` required with
    ``strict`` false and conversation resolution on. A no-op when already in the
    desired state — exits zero and writes nothing. Returns
    ``{"changed": bool, "contexts": [...], "conversation_resolution": bool}``."""
    repo = _resolve_repo(gh)
    branch = _default_branch(gh)
    endpoint = "repos/%s/branches/%s/protection" % (repo, branch)
    rc, body, err = gh(["api", endpoint])
    if rc != 0:
        if not _not_protected(err):
            _fail("reading branch protection failed: %s" % err.strip())
        # No protection at all: create it from an empty current object rather
        # than failing, so a fresh repository can be gated in one call.
        current = {}
    else:
        current = json.loads(body or "{}")
    rsc = current.get("required_status_checks") or {}
    checks = rsc.get("checks")
    if checks is not None:
        # GitHub's GET has announced deprecation of the legacy ``contexts``
        # field in favor of ``checks`` (the shape the PUT above now writes).
        # Prefer it when present so a GET that stops sending ``contexts``
        # doesn't read back as "no checks required".
        contexts = [c.get("context") for c in checks if c.get("context")]
    else:
        contexts = list(rsc.get("contexts") or [])
    present = CONTEXT in contexts
    conv_now = _enabled(current.get("required_conversation_resolution"))
    want_conv = not remove
    conv_label = "required" if want_conv else "not required"

    contexts_ok = (not present) if remove else present
    if contexts_ok and conv_now == want_conv:
        out("%s already %s on %s: contexts %s; conversation resolution %s"
            % (CONTEXT, "absent" if remove else "required", branch,
               ", ".join(contexts), conv_label))
        return {"changed": False, "contexts": contexts,
                "conversation_resolution": conv_now}

    if remove:
        contexts = [c for c in contexts if c != CONTEXT]
    elif not present:
        contexts = contexts + [CONTEXT]

    body_obj = _protection_put_body(current, contexts, want_conv,
                                    strict_default=bool(current))
    rc, _out, err = gh(["api", endpoint, "-X", "PUT", "--input", "-"],
                       input=json.dumps(body_obj))
    if rc != 0:
        _fail("updating branch protection failed: %s" % err.strip())
    out("%s branch protection on %s: contexts %s; conversation resolution %s"
        % ("relaxed" if remove else "updated", branch,
           ", ".join(contexts), conv_label))
    return {"changed": True, "contexts": contexts,
            "conversation_resolution": want_conv}


# --- finding-thread disposition (reply + resolve) ---------------------------

def _as_utc(stamp):
    """Parse an ISO-8601 stamp into an aware datetime, or ``None`` when empty
    or unparsable. GraphQL mixes formats: ``DateTime`` fields (a thread's
    ``createdAt``) are UTC ``Z`` strings while ``GitTimestamp`` fields
    (``committedDate``) keep the commit's local UTC offset, so evidence
    comparisons must go through parsed datetimes, never the raw strings."""
    if not stamp:
        return None
    try:
        return datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None


def _comment_id_int(comment_id):
    """Coerce ``comment_id`` to an int, failing with the CLI's one-line
    diagnostic rather than a traceback on non-numeric input."""
    try:
        return int(comment_id)
    except (TypeError, ValueError):
        _fail("invalid comment id %r" % (comment_id,))


def _post_reply(gh, repo, number, comment_id, body):
    """Create a threaded reply under review comment ``comment_id`` via the REST
    ``in_reply_to`` create. Returns the new comment's html_url; a rejected
    create (unknown comment id) raises."""
    payload = json.dumps({"body": body, "in_reply_to": _comment_id_int(comment_id)})
    rc, body_out, err = gh(
        ["api", "repos/%s/pulls/%d/comments" % (repo, number),
         "-X", "POST", "--input", "-"], input=payload)
    if rc != 0:
        _fail("posting reply to comment %s failed: %s"
              % (comment_id, err.strip()))
    return json.loads(body_out or "{}").get("html_url")


def reply(pr, comment_id, body, gh, out=_noop):
    """Post ``body`` as a reply onto the finding thread rooted at review comment
    ``comment_id`` on pull request ``pr``, through the ``gh`` seam. Uses the REST
    ``in_reply_to`` create so the reply threads under the gate's comment. Returns
    ``{"url": <html_url>}``; a rejected create (unknown comment id) raises."""
    number, _base_sha, _sha, _url = _resolve_pr(gh, pr)
    repo = _resolve_repo(gh)
    url = _post_reply(gh, repo, number, comment_id, body)
    out("reply posted: %s" % (url or "(created)"))
    return {"url": url}


def _graphql(gh, query, **variables):
    """Run a GraphQL ``query`` through the ``gh`` seam with typed ``variables``
    (ints as ``-F``, strings as ``-f``); return the parsed ``data`` object."""
    args = ["api", "graphql", "-f", "query=%s" % query]
    for key, value in variables.items():
        flag = "-F" if isinstance(value, int) else "-f"
        args += [flag, "%s=%s" % (key, value)]
    rc, out_s, err = gh(args)
    if rc != 0:
        _fail("GraphQL query failed: %s" % err.strip())
    return json.loads(out_s or "{}").get("data") or {}


def _list_review_threads(gh, repo, number):
    """Return ``(viewer_login, commit_dates, threads)`` for pull request
    ``number``. Each thread is ``{"id", "isResolved", "path", "comments"}``
    where ``comments`` is the ordered list of
    ``{"databaseId", "author", "createdAt", "body"}`` (author being the
    login)."""
    owner, _, name = repo.partition("/")
    data = _graphql(gh, _THREADS_QUERY, owner=owner, name=name, number=int(number))
    viewer = (data.get("viewer") or {}).get("login")
    pull = ((data.get("repository") or {}).get("pullRequest") or {})
    commit_dates = [
        (n.get("commit") or {}).get("committedDate")
        for n in ((pull.get("commits") or {}).get("nodes") or [])]
    commit_dates = [d for d in commit_dates if d]
    threads = []
    for node in ((pull.get("reviewThreads") or {}).get("nodes") or []):
        comments = [
            {"databaseId": c.get("databaseId"),
             "author": (c.get("author") or {}).get("login"),
             "createdAt": c.get("createdAt"),
             "body": c.get("body") or ""}
            for c in ((node.get("comments") or {}).get("nodes") or [])]
        threads.append({"id": node.get("id"),
                        "isResolved": bool(node.get("isResolved")),
                        "path": node.get("path"),
                        "comments": comments})
    return viewer, commit_dates, threads


def _resolve_thread(gh, thread_id):
    _graphql(gh, room_schema.RESOLVE_THREAD_MUTATION, threadId=thread_id)


def resolve(pr, gh, check=False, out=_noop):
    """Resolve gate-authored review threads on ``pr`` that carry disposition
    evidence — a reply on the thread, or a commit landed after the thread was
    created. Gate-authored means the root comment's author is the authenticated
    viewer (the account the gate posts as); human-authored threads are never
    touched. Undispositioned gate threads are listed, left unresolved, and make
    the verb non-zero. ``check`` mutates nothing and only counts unresolved
    gate threads. Prints ``unresolved=<n>`` and returns a result dict."""
    number, _base_sha, _sha, _url = _resolve_pr(gh, pr)
    repo = _resolve_repo(gh)
    viewer, commit_dates, threads = _list_review_threads(gh, repo, number)

    gate_threads = [t for t in threads
                    if t["comments"] and t["comments"][0]["author"] == viewer]
    unresolved = [t for t in gate_threads if not t["isResolved"]]

    if check:
        n = len(unresolved)
        out("unresolved=%d" % n)
        return {"unresolved": n, "check": True,
                "resolved": [], "undispositioned": []}

    commit_stamps = [c for c in map(_as_utc, commit_dates)
                     if c is not None]
    resolved, undispositioned = [], []
    for t in unresolved:
        root = t["comments"][0]
        has_reply = len(t["comments"]) >= 2
        created = _as_utc(root["createdAt"])
        later_commit = created is not None and any(
            c > created for c in commit_stamps)
        if has_reply or later_commit:
            _resolve_thread(gh, t["id"])
            resolved.append(t["id"])
            out("resolved %s" % t["id"])
        else:
            undispositioned.append(t["id"])
            out("undispositioned (no reply, no later commit): %s" % t["id"])
    out("unresolved=%d" % len(undispositioned))
    return {"unresolved": len(undispositioned), "check": False,
            "resolved": resolved, "undispositioned": undispositioned}


def autoreply(pr, gh, disposition, body=None, out=_noop):
    """Post the canonical policy reply onto the gate-authored finding threads a
    cheapened review never dispositions individually, so ``resolve`` finds its
    evidence without per-finding judgement.

    A thread is eligible when it is unresolved, rooted at a comment authored by
    the authenticated viewer (the account the gate posts as — human threads are
    never touched), and carries no reply yet, which makes re-runs idempotent.
    Under ``high-only`` only ``medium``/``low`` roots are replied to: ``high``
    findings are the ones the flow still acts on, and a root whose severity
    cannot be parsed is left for judgement and reported. Under ``none``
    severity is not consulted and every eligible thread is replied to.

    Returns ``{"replied": n, "threads": [...], "unparsed": [...]}``."""
    if disposition not in AUTOREPLY_DISPOSITIONS:
        _fail("autoreply needs disposition %s, got %r"
              % (" or ".join(AUTOREPLY_DISPOSITIONS), disposition))
    number, _base_sha, _sha, _url = _resolve_pr(gh, pr)
    repo = _resolve_repo(gh)
    viewer, _commit_dates, threads = _list_review_threads(gh, repo, number)
    text = body or _AUTOREPLY_BODY[disposition]

    replied, unparsed = [], []
    for t in threads:
        comments = t["comments"]
        if t["isResolved"] or not comments:
            continue
        root = comments[0]
        if root["author"] != viewer:
            continue                      # human-authored: never touched
        if len(comments) > 1:
            continue                      # already dispositioned
        if disposition == "high-only":
            severity = parse_severity(root.get("body"))
            if severity is None:
                unparsed.append(t["id"])
                out("unparsed severity, left for judgment: %s" % t["id"])
                continue
            if severity == "high":
                continue
        _post_reply(gh, repo, number, root["databaseId"], text)
        replied.append(t["id"])
        out("replied %s" % t["id"])
    out("replied=%d" % len(replied))
    return {"replied": len(replied), "threads": replied, "unparsed": unparsed}


def _canonical_autoreply_bodies():
    """The set of exact reply bodies `autoreply` posts — matched verbatim by
    `prior` to tell a mechanical disposition from a reasoned one."""
    return set(_AUTOREPLY_BODY.values())


def prior(pr, gh, findings=None):
    """Report each gate-authored review thread on ``pr``: its identity hash,
    path, severity, `what`, resolution state, and disposition class. This is
    the evidence class only — it decides nothing about suppression (that
    judgement stays the `/s:review` skill's) and mutates nothing.

    Gate-authored means the root comment's author is the authenticated viewer
    (the account the gate posts as), exactly as `resolve` and `autoreply`
    already define it. A thread's non-root comments that are *all* exactly one
    of the canonical `autoreply` bodies classify `autoreplied`; any other
    reply classifies `replied`; no reply but a commit landed after the
    thread's creation classifies `commit-only`; neither classifies `none`.

    Returns a list of ``{"hash", "path", "severity", "what", "thread_id",
    "resolved", "disposition"}`` dicts, one per gate-authored thread. Given
    ``findings`` (a review payload's list), each entry also carries
    ``"finding"``: the ``id`` of the first finding whose
    ``finding_identities`` contain the entry's hash, or ``None``. Without
    ``findings`` no such key is added."""
    number, _base_sha, _sha, _url = _resolve_pr(gh, pr)
    repo = _resolve_repo(gh)
    viewer, commit_dates, threads = _list_review_threads(gh, repo, number)
    commit_stamps = [c for c in map(_as_utc, commit_dates) if c is not None]
    canonical = _canonical_autoreply_bodies()

    entries = []
    for t in threads:
        comments = t["comments"]
        if not comments or comments[0]["author"] != viewer:
            continue                      # human-authored: never reported
        root = comments[0]
        replies = comments[1:]
        if replies:
            disposition = ("autoreplied"
                           if all(r.get("body") in canonical for r in replies)
                           else "replied")
        else:
            created = _as_utc(root.get("createdAt"))
            later_commit = created is not None and any(
                c > created for c in commit_stamps)
            disposition = "commit-only" if later_commit else "none"
        body = root.get("body") or ""
        entries.append({
            "hash": _extract_finding_hash(body),
            "path": t.get("path"),
            "severity": parse_severity(body),
            "what": _parse_what(body),
            "thread_id": t["id"],
            "resolved": bool(t.get("isResolved")),
            "disposition": disposition,
        })
        if findings is not None:
            digest = entries[-1]["hash"]
            entries[-1]["finding"] = next(
                (f.get("id") for f in findings
                 if digest is not None
                 and digest in finding_identities(f)), None)
    return entries


# The most open pull requests `linked`'s search source asks `gh pr list`
# for. A listing that comes back this full may have stopped short, so the verb
# warns on stderr.
LINKED_SEARCH_LIMIT = 200

# A pull request URL in a body: owner, repository, number.
_PR_URL_RE = re.compile(
    r"https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/pull/(\d+)")

# The reviewed pull request's resolved URL: owner and repository, on any host
# (github.com or an Enterprise host).
_RESOLVED_PR_URL_RE = re.compile(r"^https?://[^/]+/([^/]+)/([^/]+)/pull/\d+")

# A pull request shorthand in a body: <owner>/<repo>#<number>. The lookbehind
# keeps it from matching inside a URL or a file path.
_PR_SHORTHAND_RE = re.compile(
    r"(?<![\w./-])([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)#(\d+)\b")


def _json_values(text):
    """Decode every JSON value in ``text`` in order. ``gh api --paginate``
    prints one array per page back to back, so a listing spanning pages is
    several concatenated arrays rather than one."""
    decoder = json.JSONDecoder()
    values, i, n = [], 0, len(text)
    while True:
        while i < n and text[i].isspace():
            i += 1
        if i >= n:
            return values
        value, i = decoder.raw_decode(text, i)
        values.append(value)


def _linked_head(gh, entry):
    """Fill ``entry``'s ``head_sha``, ``state`` and ``url`` from
    ``gh api repos/<repo>/pulls/<n>``. A failed read keeps the entry visible:
    ``head_sha`` null, ``state`` ``unknown``, and ``error`` holding the first
    stderr line."""
    rc, out, err = gh(["api", "repos/%s/pulls/%d"
                       % (entry["repo"], entry["number"])])
    if rc != 0:
        lines = [ln for ln in (err or "").splitlines() if ln.strip()]
        entry["error"] = (lines[0].strip() if lines
                          else "gh api exited %d" % rc)
        return
    pull = json.loads(out)
    entry["head_sha"] = (pull.get("head") or {}).get("sha")
    entry["state"] = ("merged" if pull.get("merged")
                      else pull.get("state") or "unknown")
    entry["url"] = pull.get("html_url") or entry["url"]


def linked(pr, gh, repo=None, search=None):
    """List the pull requests linked to ``pr``: each one's ``repo``,
    ``number``, ``url``, ``state`` (``open``, ``closed``, ``merged`` or
    ``unknown``), ``head_sha`` and ``source``. Read-only.

    Three sources, in order, the first winning a duplicate:
    ``cross-reference`` (the reviewed pull request's issue timeline),
    ``body`` (pull request URLs and ``<owner>/<repo>#<number>`` shorthand
    in its body), and, only with ``repo``, ``search`` (that repository's
    open pull requests, up to ``LINKED_SEARCH_LIMIT``, narrowed by
    ``search`` where given; a full listing warns on stderr). The reviewed
    pull request's repository comes from its URL, never the checkout. The
    reviewed pull request is never listed; with ``repo``, entries in other
    repositories are dropped. A failed timeline read fails the verb; a
    failed head read keeps its entry with an ``error`` field."""
    number, _base_sha, _sha, url = _resolve_pr(gh, pr)
    # The reviewed pull request's own repository, from its URL — never the
    # checkout's, which differs when <pr> is a URL into another repository.
    match = _RESOLVED_PR_URL_RE.match(url or "")
    if not match:
        _fail("cannot read the repository from the pull request URL %r"
              % (url,))
    self_repo = "%s/%s" % (match.group(1), match.group(2))
    want = repo.lower() if repo else None
    entries, seen = [], {(self_repo.lower(), int(number))}

    def add(entry_repo, entry_number, source, **fields):
        key = (entry_repo.lower(), int(entry_number))
        if key in seen or (want is not None and key[0] != want):
            return None
        seen.add(key)
        entry = {"repo": entry_repo, "number": int(entry_number),
                 "url": "https://github.com/%s/pull/%d"
                        % (entry_repo, int(entry_number)),
                 "state": "unknown", "head_sha": None, "source": source}
        entry.update(fields)
        entries.append(entry)
        return entry

    rc, out, err = gh(["api", "repos/%s/issues/%d/timeline"
                       % (self_repo, number), "--paginate"])
    if rc != 0:
        _fail("reading the timeline of %s#%d failed: %s"
              % (self_repo, number, err.strip()))
    events = [ev for page in _json_values(out)
              for ev in (page if isinstance(page, list) else [page])]
    to_read = []
    for ev in events:
        if not isinstance(ev, dict) or ev.get("event") != "cross-referenced":
            continue
        issue = (ev.get("source") or {}).get("issue") or {}
        if not issue.get("pull_request"):
            continue
        full_name = (issue.get("repository") or {}).get("full_name")
        if not full_name or issue.get("number") is None:
            continue
        entry = add(full_name, issue["number"], "cross-reference")
        if entry is not None:
            to_read.append(entry)

    rc, out, err = gh(["pr", "view", str(pr), "--json", "body"])
    if rc != 0:
        _fail("gh pr view %s failed: %s" % (pr, err.strip()))
    body = json.loads(out).get("body") or ""
    for owner, name, num in (_PR_URL_RE.findall(body)
                             + _PR_SHORTHAND_RE.findall(body)):
        entry = add("%s/%s" % (owner, name), int(num), "body")
        if entry is not None:
            to_read.append(entry)

    for entry in to_read:
        _linked_head(gh, entry)

    if repo:
        args = ["pr", "list", "--repo", repo, "--state", "open"]
        if search:
            args += ["--search", search]
        args += ["--limit", str(LINKED_SEARCH_LIMIT),
                 "--json", "number,url,headRefOid"]
        rc, out, err = gh(args)
        if rc != 0:
            _fail("gh pr list --repo %s failed: %s" % (repo, err.strip()))
        listing = json.loads(out or "[]")
        if len(listing) >= LINKED_SEARCH_LIMIT:
            sys.stderr.write(
                "%s: warning: the search listing reached the limit of %d open "
                "pull requests in %s; narrow it with --search\n"
                % (PROG, LINKED_SEARCH_LIMIT, repo))
        for found in listing:
            fields = {"state": "open", "head_sha": found.get("headRefOid")}
            if found.get("url"):
                fields["url"] = found["url"]
            add(repo, found["number"], "search", **fields)
    return entries


# --- CLI --------------------------------------------------------------------

def _load_review(src):
    if src == "-":
        return json.loads(sys.stdin.read())
    with open(src, encoding="utf-8") as fh:
        return json.load(fh)


def _cmd_post(args, gh, git=None):
    review = _load_review(args.from_)
    result = post(args.pr, review, gh, out=lambda m: print(m, file=sys.stderr),
                  disposition=args.disposition, model=args.model, git=git,
                  status=args.status, room_agent=args.room_agent,
                  room_to=args.room_to)
    print(json.dumps(result))
    return 0


def _cmd_reply(args, gh):
    result = reply(args.pr, args.comment_id, args.body, gh,
                   out=lambda m: print(m, file=sys.stderr))
    print(json.dumps(result))
    return 0


def _cmd_autoreply(args, gh):
    # ``replied=<n>`` goes to stdout so a driving flow can read the count.
    autoreply(args.pr, gh, args.disposition, body=args.body, out=print)
    return 0


def _cmd_resolve(args, gh):
    # The human/greppable lines (including ``unresolved=<n>``) go to stdout so
    # callers — the skill flow and the autopilot grade — can read the count.
    result = resolve(args.pr, gh, check=args.check, out=print)
    return 0 if result["unresolved"] == 0 else 1


def _cmd_protect(args, gh):
    result = protect(gh, remove=args.remove,
                     out=lambda m: print(m, file=sys.stderr))
    print(json.dumps(result))
    return 0


def _cmd_prior(args, gh):
    findings = None
    if args.from_:
        findings = _load_review(args.from_).get("findings") or []
    entries = prior(args.pr, gh, findings=findings)
    print(json.dumps(entries))
    return 0


def _cmd_linked(args, gh):
    entries = linked(args.pr, gh, repo=args.repo, search=args.search)
    print(json.dumps(entries))
    return 0


def main(argv=None, gh=None):
    gh = gh or _default_gh
    parser = argparse.ArgumentParser(prog=PROG, description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("post", help="publish a review verdict to a PR")
    p.add_argument("pr", help="PR number, URL, or branch")
    p.add_argument("--from", dest="from_", required=True,
                   help="path to the /s:review --json object, or - for stdin")
    p.add_argument("--disposition", choices=DISPOSITIONS, default="all",
                   help="review-stage disposition scope selecting the commit "
                        "status mapping (default: all)")
    p.add_argument("--model", default=None,
                   help="the model tier the reviewing session ran on, recorded "
                        "verbatim in the summary comment")
    p.add_argument("--status", choices=("set", "off", "auto"), default="set",
                   help="set: set the semantic-review status (default); off: "
                        "set none and run no fast-pass; auto: off where the "
                        "CI gate workflow exists at the PR's base commit (or "
                        "cannot be read), else set")
    p.add_argument("--room-agent", default=None,
                   help="speak as this room agent: finding tasks and the "
                        "review heading name it, and the review body carries "
                        "the full summary")
    p.add_argument("--room-to", default=None,
                   help="address each finding task to this room agent "
                        "(needs --room-agent)")
    p.set_defaults(func=_cmd_post)

    rp = sub.add_parser("reply", help="reply onto a finding thread")
    rp.add_argument("pr", help="PR number, URL, or branch")
    rp.add_argument("comment_id", help="the review comment id rooting the thread")
    rp.add_argument("--body", required=True, help="the reply text")
    rp.set_defaults(func=_cmd_reply)

    ar = sub.add_parser(
        "autoreply", help="post the canonical policy reply onto the gate "
                          "threads a disposition scope does not judge")
    ar.add_argument("pr", help="PR number, URL, or branch")
    ar.add_argument("--disposition", choices=AUTOREPLY_DISPOSITIONS,
                    required=True,
                    help="the acting disposition scope (high-only replies to "
                         "medium/low roots; none replies to every gate thread)")
    ar.add_argument("--body", default=None,
                    help="override the canonical policy reply text")
    ar.set_defaults(func=_cmd_autoreply)

    rs = sub.add_parser(
        "resolve", help="resolve gate-authored threads carrying disposition "
                        "evidence")
    rs.add_argument("pr", help="PR number, URL, or branch")
    rs.add_argument("--check", action="store_true",
                    help="count unresolved gate threads without mutating")
    rs.set_defaults(func=_cmd_resolve)

    pr = sub.add_parser(
        "protect", help="require (or --remove) semantic-review on the "
                        "default branch")
    pr.add_argument("--remove", action="store_true",
                    help="remove the context instead of adding it")
    pr.set_defaults(func=_cmd_protect)

    pv = sub.add_parser(
        "prior", help="report each gate thread's identity and disposition "
                      "class (JSON); decides no suppression, mutates nothing")
    pv.add_argument("pr", help="PR number, URL, or branch")
    pv.add_argument("--from", dest="from_", default=None,
                    help="review JSON file, or - for stdin; tags each entry "
                         "with the id of the payload finding it belongs to")
    pv.set_defaults(func=_cmd_prior)

    lk = sub.add_parser(
        "linked", help="list the pull requests linked to a PR (timeline "
                       "cross-references, body URLs and shorthand, and "
                       "--repo's open pull requests, up to 200, narrowed by "
                       "--search where given), each with its repository, "
                       "state and head commit (JSON); mutates nothing")
    lk.add_argument("pr", help="PR number, URL, or branch")
    lk.add_argument("--repo", default=None,
                    help="<owner>/<repo>: list only pull requests in this "
                         "repository, and list its open pull requests, up "
                         "to 200")
    lk.add_argument("--search", default=None,
                    help="search terms narrowing --repo's open pull "
                         "requests (needs --repo)")
    lk.set_defaults(func=_cmd_linked)

    vj = sub.add_parser(
        "validate-json", help="check a --json review payload file: prints "
                              "OK, or one error per line and exits 1")
    vj.add_argument("path", help="the payload file")
    vj.set_defaults(func=_cmd_validate_json)

    mg = sub.add_parser(
        "merge", help="deduplicate a JSON array of candidate findings and "
                      "print the merged array")
    mg.add_argument("path", help="the candidates file")
    mg.set_defaults(func=_cmd_merge)

    args = parser.parse_args(argv)
    if args.cmd == "post" and args.room_to and not args.room_agent:
        parser.error("--room-to needs --room-agent")
    if args.cmd == "linked" and args.search and not args.repo:
        parser.error("--search needs --repo")
    try:
        return args.func(args, gh)
    except RoomClaimLost as exc:
        sys.stderr.write("%s\n" % exc)
        return 1
    except ReviewGateError as exc:
        sys.stderr.write("%s: %s\n" % (PROG, exc))
        return 1


if __name__ == "__main__":
    sys.exit(main())
