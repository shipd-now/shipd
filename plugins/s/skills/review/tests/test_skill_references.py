#!/usr/bin/env python3
"""Structure tests for the `/s:review` skill's reference split.

`SKILL.md` used to carry every review-time concern inline, including three
sections that only fire on a condition (spec-aware review, `--json` machine
output, and PR posting). This module pins the split: those three sections
live under `references/`, `SKILL.md` names every file there by path, every
named path resolves, each reference states its own load condition, the
hot-path guidance (workflow, severity rubric, difftastic probe) stays inline,
and neither of the other two rubric surfaces (the copilot skill body and the
harness command body) points at a reference path that only resolves relative
to `${CLAUDE_PLUGIN_ROOT}`.

Mostly pure text-structure assertions — no production module is imported for
them, since the thing under test is prose shape, not code. The one exception
is `SeverityDotParityTest`, which imports `review_gate` to pin the vendored
copilot workflow's severity-dot rendering against the real module rather than
a second hard-coded restatement of it.
"""

import glob
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REVIEW_SKILL_DIR = os.path.normpath(os.path.join(HERE, ".."))
PLUGIN_S_ROOT = os.path.normpath(os.path.join(HERE, "..", "..", ".."))

SKILL_MD = os.path.join(REVIEW_SKILL_DIR, "SKILL.md")
REFERENCES_DIR = os.path.join(REVIEW_SKILL_DIR, "references")
JSON_OUTPUT_MD = os.path.join(REFERENCES_DIR, "json-output.md")
PR_DESCRIPTION_MD = os.path.join(REFERENCES_DIR, "pr-description.md")
COPILOT_SKILL_MD = os.path.join(
    PLUGIN_S_ROOT, "integrations", "copilot", "SKILL.md")
HARNESS_REVIEW_BODY = os.path.join(
    PLUGIN_S_ROOT, "harness", "bodies", "review.md")

# The finding taxonomy's two payload surfaces (review-taxonomy-parity). The
# harness reference ships to every harness declaring `file-references`, so it
# is reached from this tests directory via the plugin root, not the skill's
# own references/ directory.
HARNESS_REVIEW_MD = os.path.join(
    PLUGIN_S_ROOT, "harness", "references", "review.md")

# The vendored posting workflow (review-skill): its inline Python carries
# its own copy of the severity-dot map and marker format, independent of
# `review_gate.py`. `SeverityDotParityTest` pins the two together.
COPILOT_GATE_YML = os.path.join(
    PLUGIN_S_ROOT, "integrations", "copilot", "copilot-review-gate.yml")

# `review_gate.py` itself, imported the way test_review_gate.py does, so
# `SeverityDotParityTest` reads its real `_SEV_DOT`/`_sev_marker` rather
# than a value copied here that could drift from either side unnoticed.
SCRIPTS = os.path.join(REVIEW_SKILL_DIR, "scripts")
sys.path.insert(0, SCRIPTS)
import review_gate  # noqa: E402

# The full finding taxonomy both payload surfaces must accept.
ALL_TAXONOMY_VALUES = frozenset((
    "bug", "contract", "edge-case", "untouched-caller", "spec-coverage",
    "test-coverage", "security", "performance", "stability",
    "data-integrity", "description-drift",
))

# Matches the one line in a taxonomy site naming the finding field as
# `cohort`, `category`, or `kind` — whichever the file currently uses —
# followed by its `|`-separated list of quoted string values, e.g.
# `"cohort": "bug" | "contract" | ...,`. Scoped to these three candidate
# names so it never mismatches the neighbouring `"severity"` enum line.
TAXONOMY_FIELD_RE = re.compile(
    r'^\s*"(cohort|category|kind)":\s*(".*"),?\s*$')

# The risk-lens triggers, named exactly as plan.md's Implementation
# section orders them. Every surface that carries the lenses inline must
# name each of these verbatim (case-insensitively) — this is deliberately a
# literal match, not a loose keyword search, because the plan fixes this
# exact naming as the shared vocabulary across all three surfaces.
TRIGGER_PHRASES = (
    "secret or credential exposure",
    "authorization boundary",
    "unbounded work",
    "resource release",
    "migration reversibility",
    "packaging and dependency manifests",
)

# The five new-code checks, named exactly as plan.md's Implementation
# section orders them. Every surface that carries the checks inline must
# name each of these verbatim (case-insensitively) — this is deliberately a
# literal match, not a loose keyword search, because the plan fixes this
# exact naming as the shared vocabulary across all surfaces.
NEW_CODE_CHECKS = (
    "wrong quantity measured",
    "escape hatch lapsing the guarantee",
    "termination on hostile input",
    "boundary agreement",
    "doc comment versus code",
)

# The checks whose detail moved into `call-site-tracing.md`. Same rule as
# NEW_CODE_CHECKS: the detail may live in a conditionally-loaded reference,
# but the name stays inline, so skipping the read costs guidance depth and
# never the check's existence.
DOWNSTREAM_CHECKS = (
    "untouched callers",
    "every match is a candidate",
    "misses extensionless scripts",
    "changed constants are contract changes",
    "uneven sibling sites",
    "consumers in another repository",
)

CALL_SITE_VALUE_CHECKS = (
    "unreachable guard",
    "comment / intent vs. actual behaviour",
)

# Proxies for "the exposure severity floor is stated": a floor sentence puts
# the word `high` in the same neighbourhood as the trigger it floors. `re`'s
# DOTALL lets the window span a wrapped line; the window is generous (160
# chars) because the floor is a full clause, not an adjacent word.
_EXPOSURE_FLOOR_PATTERNS = (
    re.compile(r"(?is)(?:secret|credential).{0,160}\bhigh\b"),
    re.compile(r"(?is)\bhigh\b.{0,160}(?:secret|credential)"),
)
_AUTHZ_FLOOR_PATTERNS = (
    re.compile(r"(?is)authorization boundary.{0,160}\bhigh\b"),
    re.compile(r"(?is)\bhigh\b.{0,160}authorization boundary"),
)

# Proxies for "the description check runs in both directions". The shipped
# v0.6.253 wording asked only for "verify every claim against the diff",
# which cannot reach an undersell: unmentioned scope has no claim to check,
# so a benchmark run matched the undersell case 0 times out of 3 in every
# configuration. Each surface must name the second direction explicitly.
_BOTH_DIRECTIONS_PATTERNS = (
    re.compile(r"(?is)both\s+directions"),
    re.compile(r"(?is)(?:never\s+mentions|does\s+not\s+mention|unmentioned)"),
)

# Proxies for "the impact severity floor is stated": the low rubric lists
# *kinds* of defect, and a surface carrying it must say the kind does not set
# the severity — otherwise a data-loss bug arriving as a "swallowed error"
# gets rated low, and low never blocks a merge. Each surface must say both
# that the list is kinds-not-severities and that impact overrides it.
_IMPACT_FLOOR_PATTERNS = (
    # `[*_\s]*` so markdown emphasis around the word — "names *kinds* of
    # defect" — does not defeat the match.
    re.compile(r"(?is)kinds?[*_\s]+of[*_\s]+defect,?[*_\s]+not[*_\s]+severit"),
    re.compile(r"(?is)data loss.{0,200}\b(?:medium|high)\b"),
)

# The rubric bullet's own label for the floor, as `pr-description.md` cites
# it. Matched as the whole bullet opening rather than as a bare "impact floor"
# substring over the file: step 5c independently says "the rubric's impact
# floor", so the bare substring survives the rubric itself being renamed —
# exactly the one-surface-renamed break `ImpactFloorParityTest` exists to
# catch.
IMPACT_FLOOR_LABEL = "- **impact floor.**"

# Proxy for "step 5c points at the rubric's own category list". The step must
# tie the kinds it hunts to the rubric inside one sentence; `[^.]` keeps the
# match from spanning a sentence boundary. A bare "rubric" substring does not
# work here, because step 5c's second sentence names the rubric for the
# impact floor and so survives the pointer being trimmed away entirely —
# which is the trim the test's docstring records as having already happened.
_BREADTH_SWEEP_POINTER_PATTERN = re.compile(r"(?is)\bkinds?\b[^.]{0,60}\brubric\b")

MOVED_HEADINGS = (
    "## Machine output mode",
    "## Posting to a PR",
    "## Spec-aware review",
)

# Proxies for "the generalised further-location permission is stated, and the
# fix-site prohibition on a symptom is qualified by it rather than standing
# as a flat ban". `review-location-impact` generalised the rule already
# carried for `description-drift`'s further location so the location field's
# "fix site, never a symptom" parenthetical and the permission read as one
# rule rather than a contradiction a reviewer could read either reference or
# the inline surface and land on. `review-runtime-location` requires the
# permission to additionally cover the run-time shape — a site correct in
# isolation where the defect surfaces at run time — rather than the
# "independently shows the defect" wording that excluded it. The gap before
# "run time" is widened to 260 (from 220) because the run-time shape is now
# tied inline to the "conjunction of two lines neither wrong alone" clause
# that scopes it, which lengthens the sentence on both surfaces. `[*_\s]+`
# guards every join against markdown emphasis defeating the match.
_LOCATION_RULE_PATTERN = re.compile(
    r"(?is)fix[*_\s]+site.{0,40}(?:never|not)[*_\s]+(?:a[*_\s]+)?symptom"
    r".{0,140}further[*_\s]+(?:location|site).{0,260}run[*_\s]+time"
    r".{0,60}correct[*_\s]+in[*_\s]+isolation")

# The run-time shape's scope: it applies only where the defect is the
# conjunction of two lines, neither wrong alone (e.g. a manifest omission and
# the import that names it) — never to an ordinary single-cause bug's
# downstream symptom trace, which would otherwise satisfy "correct in
# isolation" and "surfaces at run time" just as easily. Pinned directly so a
# future edit cannot drop the scoping clause while leaving the run-time shape
# itself in place.
_RUNTIME_SHAPE_SCOPE_PATTERN = re.compile(
    r"(?is)conjunction[*_\s]+of[*_\s]+two[*_\s]+lines.{0,40}neither"
    r"[*_\s]+wrong[*_\s]+alone.{0,120}run[*_\s]+time")

# The specific exclusive wording that caused the regression this change
# fixes: a further location added *only* where the site independently shows
# the defect "on its own terms" — a predicate a correct import can never
# satisfy. Its absence is pinned directly (`test_skill_references.py`
# §review-runtime-location) rather than inferred from the new text's
# presence, because a reviewer could add the run-time shape alongside the
# old exclusive sentence and leave the exclusion intact.
_EXCLUSIVE_LOCATION_FORM_PATTERN = re.compile(
    r"(?is)further[*_\s]+(?:location|site).{0,40}only[*_\s]+where"
    r".{0,80}independently[*_\s]+shows[*_\s]+the[*_\s]+defect")

# Matches from the `- **low**` bullet marker through the first occurrence of
# the word "findings" and the rest of that line — the bullet always ends
# "... are never findings[.,]...", so this captures exactly the bullet's own
# text without spilling into whatever rule or sentence follows it (which, on
# the harness body and the copilot template, sits on the very next line with
# no blank-line or bullet-marker boundary to stop a looser scan).
LOW_BULLET_RE = re.compile(r"-\s*\*\*low\*\*.*?\bfindings\b[^\n]*",
                           re.DOTALL | re.IGNORECASE)


def _low_bullet_text(text):
    match = LOW_BULLET_RE.search(text)
    if match is None:
        raise AssertionError("no '- **low**' bullet found")
    return match.group(0)

# Matches a reference path as SKILL.md is expected to name it, e.g.
# "${CLAUDE_PLUGIN_ROOT}/skills/review/references/spec-aware.md".
REFERENCE_PATH_RE = re.compile(
    r"\$\{CLAUDE_PLUGIN_ROOT\}/skills/review/references/([\w-]+\.md)")

REFERENCES_UNDER_SKILL_RE = re.compile(r"skills/review/references/")

# Matches one `## References` table row naming a reference file, capturing
# its filename and the "Load when" cell text, e.g.
# "| `${CLAUDE_PLUGIN_ROOT}/skills/review/references/spec-aware.md` | ... |".
TABLE_ROW_RE = re.compile(
    r"^\|\s*`?\$\{CLAUDE_PLUGIN_ROOT\}/skills/review/references/"
    r"([\w-]+\.md)`?\s*\|\s*(.+?)\s*\|\s*$",
    re.MULTILINE)

# Lowercased tokens too generic to count as evidence two sentences agree.
STOPWORDS = frozenset((
    "this", "that", "when", "only", "file", "reads", "skill", "which",
    "with", "been", "they", "from", "into",
))

MIN_SHARED_CONTENT_WORDS = 3


def _read(path):
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


# The `copilot-review-skill` capability spec, reached from the plugin root via
# the repository root. Two of its requirements used to carry their own copies
# of wording other requirements own — the severity rubric's `low` definition
# and the gate's verdict-reader semantics — and each copy went stale when its
# owner changed, surviving two versions because nothing compared them.
REPO_ROOT = os.path.normpath(os.path.join(PLUGIN_S_ROOT, "..", ".."))
# The two `docs/` pages whose requirements demand the full trigger and
# category enumerations. They are the only enumeration surfaces no test pinned,
# and that gap shipped two requirements unmet: strengthening them from "all
# five" and "all ten" to "every trigger the owner defines" and "every value the
# surfaces accept" left both docs stale with lint, docs_lint and every test
# green. A seventh trigger or twelfth category would do it again.
DOCS_ROOT = os.path.join(REPO_ROOT, "docs")
SEMANTIC_REVIEW_DOC = os.path.join(DOCS_ROOT, "semantic-review.md")
RISK_LENSES_MD = os.path.join(REFERENCES_DIR, "risk-lenses.md")
SEMANTIC_REVIEW_REFERENCE_DOC = os.path.join(
    DOCS_ROOT, "semantic-review-reference.md")

COPILOT_CAPABILITY_SPEC = os.path.join(
    REPO_ROOT, ".shipd", "verified", "copilot-review-skill", "spec.md")


def _requirement(spec_text, req_id):
    """The one requirement block carrying ``id: <req_id>``, or None."""
    for block in re.split(r"(?=^### Requirement: )", spec_text, flags=re.M):
        if re.search(r"^id: %s$" % re.escape(req_id), block, re.M):
            return block
    return None


def _flat(text):
    """Whitespace-normalised, lowercased — so a reflow cannot change a match.

    Every surface compared here wraps at a different width (`SKILL.md`
    indents its rubric bullet, the copilot template runs flush left, the spec
    wraps at 79), so any cross-surface comparison has to normalise first.
    """
    return re.sub(r"\s+", " ", text).lower()


def _content_words(text):
    """Lowercased alphabetic tokens of length >= 4, minus STOPWORDS.

    Backticks and other punctuation fall out for free: only letter runs are
    matched, so "`--json`" yields "json" and "poster's" yields "poster".
    """
    return {
        word.lower()
        for word in re.findall(r"[A-Za-z]+", text)
        if len(word) >= 4 and word.lower() not in STOPWORDS
    }


def _reference_condition_sentence(path):
    """The paragraph directly under the level-1 title in a reference file.

    Same region `test_each_reference_opens_with_title_and_condition` already
    inspects: the non-blank lines after the title, up to the next blank
    line, joined into one string.
    """
    lines = _read(path).splitlines()
    title_idx = next(i for i, ln in enumerate(lines) if ln.strip())
    condition_lines = []
    for ln in lines[title_idx + 1:]:
        if not ln.strip():
            if condition_lines:
                break
            continue
        condition_lines.append(ln)
    return " ".join(condition_lines)


def _text_excluding_references_section(text):
    """`text` with its `## References` section removed.

    Used to confirm a trigger phrase is stated in the workflow itself, not
    only in the References table's summary row for `risk-lenses.md`.
    """
    lines = text.splitlines()
    result = []
    in_references = False
    for ln in lines:
        if ln.startswith("## References"):
            in_references = True
            continue
        if in_references:
            if ln.startswith("## "):
                in_references = False
            else:
                continue
        result.append(ln)
    return "\n".join(result)


def _missing_triggers(text):
    # Collapse all whitespace runs (including newlines) to a single space
    # before matching. Markdown reflows prose at ~80 columns, so a multi-word
    # trigger phrase can legitimately wrap across a line break even though
    # the prose states it perfectly well; without this normalization, a
    # cosmetic wrap reads as a missing trigger. Do not simplify this back to
    # a plain substring check on `text.lower()`.
    lowered = re.sub(r"\s+", " ", text.lower())
    return [phrase for phrase in TRIGGER_PHRASES if phrase not in lowered]


def _missing_checks(text):
    # Collapse all whitespace runs (including newlines) to a single space
    # before matching, using the same rationale as `_missing_triggers`.
    lowered = re.sub(r"\s+", " ", text.lower())
    return [check for check in NEW_CODE_CHECKS if check not in lowered]


def _missing_named(text, names):
    """Which of ``names`` are absent from ``text``, same matching as above."""
    lowered = re.sub(r"\s+", " ", text.lower())
    return [name for name in names if name not in lowered]


def _exposure_floor_stated(text):
    return (
        any(p.search(text) for p in _EXPOSURE_FLOOR_PATTERNS)
        and any(p.search(text) for p in _AUTHZ_FLOOR_PATTERNS)
    )


def _impact_floor_stated(text):
    return all(p.search(text) for p in _IMPACT_FLOOR_PATTERNS)


def _both_directions_stated(text):
    return all(p.search(text) for p in _BOTH_DIRECTIONS_PATTERNS)


def _taxonomy_field_and_values(path):
    """The `--json` taxonomy line's field name and its quoted enum values.

    Returns `(field_name, frozenset_of_values)` for the one line in `path`
    matching `TAXONOMY_FIELD_RE` — the line naming the finding taxonomy as
    `cohort`, `category`, or `kind`, whichever the file currently uses.
    """
    text = _read(path)
    for line in text.splitlines():
        match = TAXONOMY_FIELD_RE.match(line)
        if match:
            field = match.group(1)
            values = frozenset(re.findall(r'"([\w-]+)"', match.group(2)))
            return field, values
    raise AssertionError(
        f"no cohort/category/kind taxonomy line found in {path}")


class SkillMdStructureTest(unittest.TestCase):
    """Assertions about `SKILL.md` itself."""

    @classmethod
    def setUpClass(cls):
        cls.text = _read(SKILL_MD)
        cls.lines = cls.text.splitlines()

    def test_under_line_ceiling(self):
        """SKILL.md's ceiling is 400 again (review-bench-recall); the history
        below explains the earlier fall from 400 to 340.

        review-revert-to-260 removes the related-file-context step, the
        verify stage, the two-stage rubric split, and everything else that
        raised the ceiling to 400 across v0.6.261-v0.6.274, keeping only the
        further-location keeper from v0.6.263. The file lands at 332 lines —
        v0.6.260's 327 plus the five lines the further-location sentence
        adds — so 340 is the smallest round figure above the real count,
        resuming the ceiling's job of guarding against bloat rather than
        sitting dozens of lines clear of the file. `review-skill-references`
        owns this figure; it is not restated anywhere else.

        It rose to 350 in `review-further-location-distance`, reaching 343,
        and came back to 340 here in `review-revert-distance` when that change
        was reverted and the file returned to 336.

        The distance condition did exactly what it was built to do — near
        further locations fell from 11 to 1 over three rounds — and bought
        nothing: precision moved 0.283 to 0.278 while matches per round fell
        8.7 to 5.7, past the measured noise floor.

        The premise was arithmetically false, which is why the revert did not
        wait on a second round set. Those near anchors matched the judge 10 of
        11 times: they were *redundant*, covering nothing another candidate did
        not already cover, but they were matched. ReviewBench scores each
        location as its own candidate, and removing any subset whose own match
        rate exceeds the overall precision necessarily lowers precision. These
        matched at 91% against an overall 28%, so the ban stripped true
        positives at more than three times the rate the average candidate
        carries them: precision could only fall.

        Note what that arithmetic does and does not close. It closes every
        wording that *suppresses* these anchors, whatever the wording — 91%
        beats 28% however the clause is phrased. It does not by itself close a
        rule that *relocates* a near anchor instead, since a relocated
        candidate is not a removed one. What closes those is the measured
        behaviour in the next paragraph. The two together are why the idea is
        closed rather than deferred.

        Two results outlive the attempt, recorded here so they are not
        re-derived. **Faced with a prohibition it cannot satisfy, the reviewer
        drops the whole finding** rather than reporting it with fewer anchors:
        `chronicle #12` was anchored at `files.rs:5→10` under v0.6.276 and
        vanished entirely under v0.6.280. That is a general caution about
        adding prohibitions to this prompt, and it is also what closes a
        relocation wording. **The packaging risk lens went silent**: zero
        rounds mentioned `npm pack` or tarballs against two of three at
        v0.6.276, and the `package.json` files-allowlist finding disappeared
        rather than losing an anchor. There is no grounded explanation for
        that; it is recorded rather than theorised about.

        Keep the measuring discipline the last raise recorded: measure this
        figure, never add to the last number written here. The 332 two
        paragraphs up went stale the moment v0.6.276 added four lines.
        """
        self.assertLess(
            len(self.lines), 400,
            "SKILL.md must stay under 400 lines: review-bench-recall raises "
            "the ceiling from 340 for the fan-out section and the "
            "one-command rule, which cannot move to a reference")

    def test_no_moved_headings_remain(self):
        for heading in MOVED_HEADINGS:
            self.assertNotIn(
                heading, self.text,
                f"{heading!r} should have moved to a reference file")

    def test_workflow_steps_stayed_inline(self):
        self.assertIn("## Workflow", self.text)
        self.assertIn("### 1. Map the change", self.text)
        self.assertIn("### 7. Check test coverage, rolled up per test file",
                      self.text)

    def test_severity_rubric_stayed_inline(self):
        self.assertIn("Severity rubric.", self.text)
        self.assertIn("**high**", self.text)
        self.assertIn("**medium**", self.text)
        self.assertIn("**low**", self.text)

    def test_difft_probe_stayed_inline(self):
        self.assertIn("semdiff doctor", self.text)
        self.assertNotIn("command -v difft", self.text)

    def test_base_freshness_block_stayed_inline(self):
        self.assertIn("Base freshness", self.text)

    def test_degradation_section_stops_rather_than_completes(self):
        """Difftastic is now required: a still-missing `difft` after the one
        `doctor --fix` attempt must stop the review, not complete it on the
        text engine."""
        match = re.search(r"^## Degradation\n(.*?)(?=\n## |\Z)", self.text,
                          re.DOTALL | re.MULTILINE)
        self.assertIsNotNone(match, "no '## Degradation' section found")
        section = match.group(1)
        self.assertNotIn("Complete the review anyway", section)
        self.assertNotIn("never blocks a review", section)
        self.assertIn("stop", section.lower())
        self.assertIn("no verdict", section.lower())

    def test_risk_lens_triggers_stated_inline(self):
        """Every trigger appears in the workflow, not only the table.

        `SKILL.md` can read a reference file, so a trigger named only in the
        `## References` table (and left implicit in the workflow) would let
        a reviewer who never opens `risk-lenses.md` miss it entirely — the
        opposite of the "always visible" design this change requires.
        """
        inline_text = _text_excluding_references_section(self.text)
        missing = _missing_triggers(inline_text)
        self.assertFalse(
            missing,
            f"trigger(s) not named inline in SKILL.md (outside the "
            f"References table): {missing}")

    def test_risk_lens_exposure_floor_stated(self):
        self.assertTrue(
            _exposure_floor_stated(self.text),
            "SKILL.md must state that a secret/credential exposure finding "
            "and an authorization-boundary finding both carry severity "
            "`high`")

    def test_new_code_checks_named_inline(self):
        """All five new-code checks appear in the workflow, not only the table.

        `SKILL.md` can read a reference file, so a check named only in the
        `## References` table (and left implicit in the workflow) would let
        a reviewer who never opens `new-code-checks.md` miss it entirely — the
        opposite of the "always visible" design this change requires.
        """
        inline_text = _text_excluding_references_section(self.text)
        missing = _missing_checks(inline_text)
        self.assertFalse(
            missing,
            f"check(s) not named inline in SKILL.md (outside the "
            f"References table): {missing}")

    def test_extracted_call_site_check_names_stay_inline(self):
        """The checks moved into `call-site-tracing.md` keep their names here.

        Same rule the risk lenses and the new-code checks already follow: a
        check that applies to every diff carrying the thing it inspects may
        defer its *detail* to a conditionally-loaded reference, but never its
        name — otherwise a reviewer who skips the read loses the check
        itself, not just the guidance behind it.
        """
        inline_text = _text_excluding_references_section(self.text)
        for label, names in (("downstream-impact", DOWNSTREAM_CHECKS),
                             ("call-site-value", CALL_SITE_VALUE_CHECKS)):
            with self.subTest(group=label):
                missing = _missing_named(inline_text, names)
                self.assertFalse(
                    missing,
                    f"{label} check(s) not named inline in SKILL.md "
                    f"(outside the References table): {missing}")

    def test_breadth_sweep_points_at_the_rubric_categories(self):
        """The breadth-sweep step tells the reviewer what to look for.

        A line-budget trim once dropped "end to end" and the pointer at the
        severity rubric's own category list from this step, leaving only a
        vague "revisit each file" instruction — the categories are what the
        sweep exists to find, so losing the pointer silently weakens it.

        The pointer is pinned as "kinds … rubric" within one sentence, not as
        a bare "rubric" substring: the step's second sentence names the rubric
        for the impact floor, so a bare substring stays satisfied by that
        sentence alone and the trim above passes undetected.
        """
        match = re.search(r"^### 5c\. [^\n]*\n(.*?)(?=\n### |\Z)", self.text,
                          re.DOTALL | re.MULTILINE)
        self.assertIsNotNone(match, "no '### 5c.' breadth-sweep step found")
        section = match.group(1).lower()
        self.assertIn("end to end", section)
        self.assertRegex(
            section, _BREADTH_SWEEP_POINTER_PATTERN,
            "step 5c must point at the severity rubric's own kind list as "
            "what the sweep hunts; naming the rubric only for the impact "
            "floor leaves the sweep with no stated target")

    def test_every_reference_file_is_named(self):
        named = set(REFERENCE_PATH_RE.findall(self.text))
        on_disk = {
            os.path.basename(p)
            for p in glob.glob(os.path.join(REFERENCES_DIR, "*.md"))
        }
        missing = on_disk - named
        self.assertFalse(
            missing,
            f"reference file(s) not named in SKILL.md: {sorted(missing)}")

    def test_every_named_reference_path_resolves(self):
        named = set(REFERENCE_PATH_RE.findall(self.text))
        self.assertTrue(named, "SKILL.md should name at least one reference")
        for name in named:
            path = os.path.join(REFERENCES_DIR, name)
            self.assertTrue(
                os.path.isfile(path),
                f"SKILL.md names {name!r}, but {path} does not exist")


class ReferenceFileStructureTest(unittest.TestCase):
    """Each file under `references/` states its own trigger up front."""

    def test_each_reference_opens_with_title_and_condition(self):
        paths = sorted(glob.glob(os.path.join(REFERENCES_DIR, "*.md")))
        self.assertTrue(paths, "expected at least one reference file")
        for path in paths:
            with self.subTest(path=path):
                lines = [ln for ln in _read(path).splitlines()]
                non_blank = [ln for ln in lines if ln.strip()]
                self.assertTrue(non_blank, f"{path} is empty")
                self.assertRegex(
                    non_blank[0], r"^# \S",
                    f"{path} must open with a level-1 title")
                self.assertFalse(
                    non_blank[0].startswith("## "),
                    f"{path} title must be level-1, not level-2")
                rest = "\n".join(non_blank[1:3])
                self.assertRegex(
                    rest, r"[Rr]eads this file",
                    f"{path} must state its load condition directly under "
                    "the title")


class OtherRubricSurfacesUntouchedTest(unittest.TestCase):
    """The copilot skill and the harness review body stay reference-free."""

    def test_copilot_skill_names_no_reference_path(self):
        text = _read(COPILOT_SKILL_MD)
        self.assertNotRegex(text, REFERENCES_UNDER_SKILL_RE)

    def test_harness_review_body_names_no_reference_path(self):
        text = _read(HARNESS_REVIEW_BODY)
        self.assertNotRegex(text, REFERENCES_UNDER_SKILL_RE)


class TestCoverageRollupTest(unittest.TestCase):
    """Both surfaces raise test-coverage findings per cohort, not per finding.

    Step 7 originally wrote one test-coverage finding for each finding, at
    every severity. That multiplies with the findings themselves: a
    benchmarking run measured 50 test-coverage findings across three rounds
    against 7 golden testing findings in the whole set, half of every low
    finding produced, burying the defects the step exists to flag.
    """

    def test_both_surfaces_roll_up_per_cohort(self):
        for path in (SKILL_MD, HARNESS_REVIEW_BODY):
            with self.subTest(path=path):
                text = re.sub(r"\s+", " ", _read(path).lower())
                # `[*_`\s]+` between words so markdown emphasis and code
                # ticks — "**one** `test-coverage` finding" — do not defeat
                # the match, the same trap the impact-floor patterns hit.
                self.assertRegex(
                    text,
                    r"one[*_`\s]+test-coverage[*_`\s]+finding[*_`\s]+per"
                    r"[*_`\s]+test[*_`\s]+file",
                    f"{path} must raise one test-coverage finding per test "
                    "file")
                self.assertIn(
                    "never one per finding", text,
                    f"{path} must rule out the per-finding form explicitly")


class DescriptionCheckDirectionsTest(unittest.TestCase):
    """Every surface carrying the description check names both directions.

    Checking each claim against the diff finds contradictions and oversells.
    It cannot find an undersell: unmentioned scope has no claim to iterate
    over, so the pass has to run the other way too — the diff's substantial
    content against what the description is silent about. The first shipped
    wording asked only for the claim direction and matched the benchmark's
    undersell case 0 of 3 rounds in every configuration.

    `pr-description.md` carries the full method; `SKILL.md` and the harness
    body each have to name the second direction themselves, since a reader
    who never opens the reference would otherwise run one pass and believe
    the check complete.
    """

    def test_every_description_surface_names_both_directions(self):
        paths = (SKILL_MD, HARNESS_REVIEW_BODY,
                 os.path.join(REFERENCES_DIR, "pr-description.md"))
        for path in paths:
            with self.subTest(path=path):
                self.assertTrue(
                    _both_directions_stated(_read(path)),
                    f"{path} must name both directions of the description "
                    "check — each claim against the diff, and the diff's "
                    "substance against what the description never mentions")


class LocationRuleGeneralisedTest(unittest.TestCase):
    """The two reference-free surfaces state the generalised location rule.

    `review-skill`'s location field used to forbid a symptom site inline
    while `review-risk-lenses`'s packaging lens separately permitted one for
    a file-not-shipped finding — one requirement forbade what the other
    mandated. Measured on v0.6.261: the pg-pool finding named the second
    location in only 1 of 3 rounds, because the permission lived in a
    conditionally-read reference while the prohibition sat on the always-read
    surface. `review-location-impact` generalises the rule inline instead, so
    the fix-site prohibition and the further-location permission read as one
    rule on both surfaces that can read no reference file. The copilot
    template is excluded here on purpose — it carries no fix-site or symptom
    rule to begin with, so there is nothing for the generalisation to attach
    to.
    """

    def test_both_reference_free_surfaces_state_the_generalised_rule(self):
        """The permission must cover the run-time shape, not just symmetry.

        v0.6.262's wording required a further location to "independently
        show the defect on its own terms" — a predicate a correct import
        never satisfies, since the import itself is not wrong. Measured by
        benchy-cf over three rounds of the same three PRs, the pg-pool
        file-not-shipped finding named its second location in 1 of 3 rounds
        on v0.6.261 and 0 of 3 on v0.6.262: generalising the rule inline
        fixed the drift between surfaces but, applied literally, excluded
        the exact run-time site it was written to permit.
        """
        for path in (SKILL_MD, HARNESS_REVIEW_BODY):
            with self.subTest(path=path):
                self.assertRegex(
                    _read(path), _LOCATION_RULE_PATTERN,
                    f"{path} must state the fix-site prohibition on a "
                    "symptom together with the further-location permission, "
                    "not as an unqualified ban, and the permission must "
                    "cover the run-time shape — a site correct in isolation "
                    "where the defect surfaces at run time")

    def test_neither_surface_states_the_exclusive_form(self):
        """The regression's exact wording must not still be present.

        The old sentence — a further location added *only* where the site
        independently shows the defect on its own terms — is the specific
        wording that excluded the run-time site. Pinning its absence
        directly catches a rewording that adds the new shapes without
        dropping the old exclusion.
        """
        for path in (SKILL_MD, HARNESS_REVIEW_BODY):
            with self.subTest(path=path):
                self.assertNotRegex(
                    _read(path), _EXCLUSIVE_LOCATION_FORM_PATTERN,
                    f"{path} must not state that a further location is "
                    "added only where the site independently shows the "
                    "defect — that exclusive form is the wording that "
                    "excluded the run-time site")

    def test_description_drift_states_no_separate_exclusive_rule(self):
        """The description-drift case must rely on the general permission.

        The general further-location sentence says the packaging and
        description-drift cases rely on it "so no other requirement SHALL
        grant it separately" — but, until this test, three sites still
        granted the description-drift case its own separate, exclusive
        permission ("a further location added only where that site
        independently shows the drift"), the same disproven exclusive shape
        the general rule just dropped, just with "drift" in place of
        "defect". `_EXCLUSIVE_LOCATION_FORM_PATTERN` does not catch this
        variant, so it is pinned directly here across every surface that
        states the description-drift rule.
        """
        exclusive_drift_pattern = re.compile(
            r"(?is)only[*_\s]+where.{0,80}independently[*_\s]+shows"
            r"[*_\s]+the[*_\s]+drift")
        for path in (SKILL_MD, HARNESS_REVIEW_BODY, PR_DESCRIPTION_MD):
            with self.subTest(path=path):
                self.assertNotRegex(
                    _read(path), exclusive_drift_pattern,
                    f"{path} must not grant description-drift's further "
                    "location its own exclusive rule — it must rely on the "
                    "general further-location permission instead")

    def test_runtime_shape_is_scoped_to_the_conjunction_case(self):
        """The run-time shape must not read as licence for symptom tracing.

        Read alone, "the line at which the defect surfaces at run time even
        though that line is correct in isolation" is satisfied by almost any
        downstream crash site for an ordinary single-cause bug — any
        intermediate call site is "correct in isolation" and is somewhere
        the defect "surfaces at run time". The clause is only valid for a
        defect that is the conjunction of two lines, neither wrong alone
        (the pg-pool manifest/import case); pinning that scoping phrase next
        to "run time" on both always-read surfaces stops a future edit from
        widening the shape back into general symptom-anchoring licence.
        """
        for path in (SKILL_MD, HARNESS_REVIEW_BODY):
            with self.subTest(path=path):
                self.assertRegex(
                    _read(path), _RUNTIME_SHAPE_SCOPE_PATTERN,
                    f"{path} must tie the run-time further-location shape "
                    "to a defect that is the conjunction of two lines, "
                    "neither wrong alone — not state it as an unscoped "
                    "licence to anchor at any correct-in-isolation site")



class RiskLensCountsAgreeTest(unittest.TestCase):
    """`risk-lenses.md`'s header counts match the triggers it documents.

    `review-risk-lenses` fixes the shape: **five** lenses — security,
    performance, stability, data integrity, packaging — expressed as **six**
    triggers, because security splits into exposure and authorization.

    The file's own header said "Five triggers, four lenses" — both numbers
    wrong and transposed — while documenting six sections, and it stayed that
    way through every version of this benchmark series. It is on the
    `/s:review` prompt path, so a reviewer reading it was told to expect four
    lenses and five triggers before reading six, with the sixth — packaging and
    dependency manifests — the one most likely to be dropped as surplus to a
    stated count.

    Nothing compared the header to the sections, which is the only reason it
    survived. The count words are asserted, not just the section tally,
    because a file can document six sections under a sentence that still says
    five.

    Four assertions, and the scope of the last two matters. The first two read
    this file alone. The third compares `TRIGGER_PHRASES` against this file's
    sections. The fourth reads `SKILL.md` step 5b and requires its trigger
    bullets to be exactly that tuple — and it is the fourth that catches a
    seventh trigger reaching the skill and not this file, since
    `test_risk_lens_triggers_stated_inline` already pins every tuple entry
    into the skill, so both containments close. An earlier version of this
    class advertised that guarantee on the third assertion, which never opened
    `SKILL.md` at all, so a seventh trigger in step 5b alone left every test
    green. The name said one thing and the code did another.
    """

    def test_the_header_states_six_triggers_and_five_lenses(self):
        flat = _flat(_read(RISK_LENSES_MD))
        self.assertIn(
            "six triggers, five lenses", flat,
            "risk-lenses.md's header must state the counts "
            "`review-risk-lenses` fixes: six triggers, five lenses")
        self.assertNotIn(
            "five triggers, four lenses", flat,
            "risk-lenses.md still carries the transposed counts")

    def test_the_header_count_matches_the_sections_it_documents(self):
        text = _read(RISK_LENSES_MD)
        sections = re.findall(r"^## (.+)$", text, re.M)
        self.assertEqual(
            6, len(sections),
            "risk-lenses.md documents one section per trigger, so six; got %s"
            % ", ".join(sections))

    def test_every_trigger_the_skill_names_has_a_section(self):
        sections = [s.lower() for s in
                    re.findall(r"^## (.+)$", _read(RISK_LENSES_MD), re.M)]
        for phrase in TRIGGER_PHRASES:
            with self.subTest(trigger=phrase):
                self.assertTrue(
                    any(phrase in s for s in sections),
                    "risk-lenses.md has no section for the %r trigger that "
                    "SKILL.md names" % phrase)

    def test_the_skill_names_no_trigger_beyond_the_pinned_set(self):
        """`SKILL.md` step 5b names exactly the pinned triggers.

        This is the assertion that catches a seventh trigger added to the
        skill and not to this file. Its sibling above compares the tuple
        against the reference file and never reads the skill; without this
        one, nothing did.
        """
        section = re.search(
            r"^### 5b\. Risk lenses\n(.*?)(?=^### )",
            _read(SKILL_MD), re.M | re.S)
        self.assertIsNotNone(
            section, "no '### 5b. Risk lenses' section found in SKILL.md")
        named = {b.lower()
                 for b in re.findall(r"^- \*\*(.+?)\*\*", section.group(1),
                                     re.M)}
        self.assertEqual(
            set(TRIGGER_PHRASES), named,
            "SKILL.md step 5b and TRIGGER_PHRASES must name the same "
            "triggers; only in SKILL.md: %s; only in TRIGGER_PHRASES: %s"
            % (sorted(named - set(TRIGGER_PHRASES)),
               sorted(set(TRIGGER_PHRASES) - named)))


class PublishedDocsCarryEveryEnumerationTest(unittest.TestCase):
    """The two `docs/` pages name every trigger and every category value.

    `project-readme`'s `semantic-review-doc` requires its guide to name every
    trigger `review-risk-lenses` defines, and `semantic-review-reference-doc`
    requires its reference to name every `category` value the payload surfaces
    accept. Neither doc was pinned by any test, and that is exactly how both
    requirements shipped **unmet**: the guide said "Five triggers" after a
    sixth was added, and the reference said "one of the ten values below"
    after `description-drift` made eleven — with the whole-library lint,
    `docs_lint.py` and every test green.

    The reference doc carries two independent sites: a table cell that states
    the count and a prose list that enumerates the values but names no count.
    One assertion covers each, because a doc can list eleven values under a
    sentence that still says ten — pinning the enumeration alone would leave
    the count site free to go stale, and pinning the count alone would leave
    the enumeration free to.
    """

    def test_the_guide_names_every_trigger(self):
        missing = _missing_triggers(_read(SEMANTIC_REVIEW_DOC))
        self.assertEqual(
            [], missing,
            "docs/semantic-review.md must name every risk-lens trigger; "
            "missing: %s" % ", ".join(missing))

    def test_the_guide_states_no_stale_trigger_count(self):
        flat = _flat(_read(SEMANTIC_REVIEW_DOC))
        self.assertIn(
            "six triggers", flat,
            "the guide states a trigger count, so it must be the real one")
        self.assertNotIn(
            "five triggers", flat,
            "the guide still states the pre-packaging count of five")

    def test_the_reference_names_every_category_value(self):
        flat = _flat(_read(SEMANTIC_REVIEW_REFERENCE_DOC))
        missing = sorted(v for v in ALL_TAXONOMY_VALUES if v not in flat)
        self.assertEqual(
            [], missing,
            "docs/semantic-review-reference.md must name every `category` "
            "value both payload surfaces accept; missing: %s"
            % ", ".join(missing))

    def test_the_reference_states_no_stale_category_count(self):
        flat = _flat(_read(SEMANTIC_REVIEW_REFERENCE_DOC))
        self.assertIn(
            "eleven values", flat,
            "the reference's table cell names a count, so it must be the real "
            "one — it said ten while listing ten, and both were stale")
        self.assertNotIn(
            "ten values", flat,
            "the reference still states the pre-description-drift count")


class CopilotCapabilityRestatesNoOwnedWordingTest(unittest.TestCase):
    """`skill-template` restates neither the rubric nor the verdict reader.

    This capability has twice carried its own copy of wording another
    requirement owns, and both copies went stale when the owner changed:

    - The severity rubric's `low` definition and impact floor, owned by
      `semantic-review`'s `review-skill`. v0.6.275's revert rewrote the
      copilot template to the kinds-list `low` without amending this
      capability, so it demanded "a real defect whose impact is contained"
      for two versions while the template said otherwise.
    - The gate's verdict-reader semantics, owned by this same file's
      `gate-workflow-template`. That requirement records why the
      last-non-empty-line rule was abandoned — the Copilot CLI streamed
      session narration after the report, so the gate fell open — yet
      `skill-template` went on demanding the template state it.

    Neither was caught by CI. Both were caught by a human reading two
    requirements side by side, which is not a control. These assertions are
    that control: a future copy fails here instead of surviving.
    """

    # Phrases each owner states and this requirement therefore must not. Kept
    # short and single-clause so no wrap can split one, and matched against
    # whitespace-normalised text as well.
    OWNED_PHRASES = (
        ("review-skill (the low definition)", "impact is contained"),
        ("review-skill (the low kinds list)", "swallowed errors"),
        ("review-skill (the style exclusion)", "pure style"),
        ("review-skill (an impact instance)", "loses the only copy"),
        ("gate-workflow-template (the reader)", "last non-empty line"),
    )

    def setUp(self):
        self.block = _requirement(
            _read(COPILOT_CAPABILITY_SPEC), "skill-template")
        self.assertIsNotNone(
            self.block,
            "copilot-review-skill must still carry a skill-template "
            "requirement; this test has nothing to check without it")
        # The normative prose alone — the region before the first scenario.
        # The owner-naming assertions read this rather than the whole block:
        # two of this requirement's scenarios also name an owner, so a block
        # -wide substring stays satisfied after the deferral sentence itself
        # is deleted from the prose, which is the very loss it guards against.
        self.prose = self.block.split("#### Scenario")[0]

    def test_the_requirement_restates_no_owned_wording(self):
        flat = _flat(self.block)
        for owner, phrase in self.OWNED_PHRASES:
            with self.subTest(phrase=phrase):
                self.assertNotIn(
                    phrase, flat,
                    "skill-template restates %r, which %s owns. Defer to the "
                    "owner instead — a second copy is what went stale twice."
                    % (phrase, owner))

    def test_the_requirement_names_both_owners(self):
        flat = _flat(self.prose)
        for owner in ("review-skill", "gate-workflow-template"):
            with self.subTest(owner=owner):
                self.assertIn(
                    owner, flat,
                    "skill-template defers to %s, so it must name it — a "
                    "deferral that names no owner points at nothing" % owner)


class CopilotTemplateRubricMatchesSkillTest(unittest.TestCase):
    """The copilot template's rubric says what `SKILL.md`'s says.

    The template is vendored byte-for-byte into a GitHub Actions runner and
    can read no reference file, so it carries the rubric inline rather than by
    pointer. That inline copy is deliberate — and it is exactly why it can
    drift, as it did at v0.6.274: `SKILL.md` already carried the kinds-list
    `low` while this template still read "a real defect whose impact is
    contained", and the three impact instances sat on the template and not on
    `SKILL.md`. v0.6.275's revert closed that divergence on both surfaces and
    left the stale copy in the capability spec instead — which is
    `CopilotCapabilityRestatesNoOwnedWordingTest`'s subject, not this one's.

    Compared element by element rather than as one literal, because the two
    surfaces legitimately differ in presentation: `SKILL.md` labels the floor
    "**Impact floor.**" and the template states it unlabelled, and the
    template adds ", at any severity" to its style exclusion.
    """

    RUBRIC_ELEMENTS = (
        ("the low definition", "a real but minor defect"),
        ("the kinds list", "swallowed errors"),
        ("the floor", "of defect, not severities"),
        ("instance 1", "hides a failure"),
        ("instance 2", "drops the record"),
        ("instance 3", "loses the only copy"),
    )

    def test_skill_gates_minor_findings_on_a_named_convention(self):
        """The style exclusion is `SKILL.md`'s alone now: the template is out
        of review-bench-recall's scope and keeps its own wording."""
        skill = _flat(_read(SKILL_MD))
        self.assertIn("names the convention the change breaks", skill)
        self.assertIn("is never a finding", skill)

    def test_both_surfaces_state_every_rubric_element(self):
        skill, template = _flat(_read(SKILL_MD)), _flat(_read(COPILOT_SKILL_MD))
        for name, fragment in self.RUBRIC_ELEMENTS:
            with self.subTest(element=name):
                self.assertIn(
                    fragment, skill,
                    "SKILL.md owns the rubric, so %s must be there" % name)
                self.assertIn(
                    fragment, template,
                    "the copilot template mirrors SKILL.md's rubric and can "
                    "read no reference, so %s must be inline there too" % name)


class CopilotTemplateMarkerMatchesGateTest(unittest.TestCase):
    """The template's verdict-reader prose says what `gate-workflow-template`
    states, and never the rule that requirement records as abandoned.

    `skill-template`'s scenario "The marker instruction matches the reader"
    has two halves: the requirement restates the reader's semantics nowhere
    (`CopilotCapabilityRestatesNoOwnedWordingTest`), and the template's own
    instruction *agrees* with the owner. Only the first half had a control.
    The second is the pair that actually went stale: the gate moved off the
    last-non-empty-line rule, and the prose describing it to the reviewing
    agent is a second copy that nothing compared.

    Element by element on whitespace-normalised text, as the rubric parity
    test is, because the two surfaces state the same reader in their own
    register — the requirement in SHALL prose about the workflow, the
    template as an instruction to the agent writing the body.
    """

    # The owner's statement of the reader, and the template's. Each fragment
    # is single-clause and occurs exactly once on its own surface.
    OWNER_ELEMENTS = (
        ("the last-equal-line rule", "last line equal to a verdict marker"),
        ("whole-line equality", "compare whole lines for equality"),
    )
    TEMPLATE_ELEMENTS = (
        ("the last-equal-line rule", "last line equal to a marker"),
        ("whole-line equality", "exact equality against the whole line"),
        ("the backwards scan", "scanning the body backwards"),
        ("the substring exclusion", "never by a substring match"),
    )
    # The rule `gate-workflow-template` records as abandoned. The owner states
    # it to explain why it was dropped; the template must not state it at all.
    ABANDONED = "last non-empty line"

    def setUp(self):
        self.owner = _requirement(
            _read(COPILOT_CAPABILITY_SPEC), "gate-workflow-template")
        self.assertIsNotNone(
            self.owner,
            "copilot-review-skill must still carry a gate-workflow-template "
            "requirement; this test has nothing to compare without it")
        self.template = _read(COPILOT_SKILL_MD)

    def test_the_owner_still_states_the_reader(self):
        flat = _flat(self.owner)
        for name, fragment in self.OWNER_ELEMENTS:
            with self.subTest(element=name):
                self.assertIn(
                    fragment, flat,
                    "gate-workflow-template owns the reader's semantics, so "
                    "%s must be stated there — the template defers to it and "
                    "a deferral to nothing is what this guards" % name)

    def test_the_template_states_the_same_reader(self):
        flat = _flat(self.template)
        for name, fragment in self.TEMPLATE_ELEMENTS:
            with self.subTest(element=name):
                self.assertIn(
                    fragment, flat,
                    "the copilot template describes the reader to the agent "
                    "writing the body, so %s must agree with the one "
                    "gate-workflow-template states" % name)

    def test_the_template_drops_the_abandoned_rule(self):
        self.assertNotIn(
            self.ABANDONED, _flat(self.template),
            "the copilot template states %r, the reader "
            "gate-workflow-template records as abandoned — the Copilot CLI "
            "streams session narration after the report, so that rule fell "
            "open" % self.ABANDONED)


class ImpactFloorNamesInstancesTest(unittest.TestCase):
    """Every surface stating the impact floor names its three instances.

    The floor names four *categories* — data loss, data corruption, a security
    exposure, a broken guarantee. A category is harder to recognise in a diff
    than a situation is, so the floor also names three situations a reviewer
    meets: a success response that hides a failure, a cleanup path that drops
    the record and leaves the data (or the reverse), and an error path that
    loses the only copy.

    This is measured, not stylistic. v0.6.262 added these instances and all
    three of ReviewBench's severity targets moved to `medium` in 3 of 3 rounds,
    holding until the v0.6.275 revert took them out as part of a bundle.

    Matched on whitespace-normalised text, and by a short fragment per
    instance rather than a long literal, because each of these sentences wraps
    at a different column on each of the three surfaces — `SKILL.md` indents
    its rubric bullet, the harness body indents four spaces inside a numbered
    step, and the copilot template runs flush left.
    """

    # One short, distinctive fragment per instance. Each is well inside a
    # single wrapped line on all three surfaces, so normalising whitespace is
    # enough and no fragment can be split by a reflow.
    INSTANCE_FRAGMENTS = (
        "hides a failure",
        "drops the record",
        "loses the only copy",
    )

    def test_all_floor_surfaces_name_the_instances(self):
        for path in (SKILL_MD, HARNESS_REVIEW_BODY, COPILOT_SKILL_MD):
            flat = re.sub(r"\s+", " ", _read(path)).lower()
            for fragment in self.INSTANCE_FRAGMENTS:
                with self.subTest(path=path, fragment=fragment):
                    self.assertIn(
                        fragment, flat,
                        "%s states the impact floor, so it must name the "
                        "instance %r beside it" % (path, fragment))


class MinorFindingsRubricTest(unittest.TestCase):
    """minor-findings.md states the impact floor beside its low rubric, and
    the documentation rule matches the spec: low, or medium for an API
    consumer."""

    MINOR = os.path.join(REFERENCES_DIR, "minor-findings.md")

    def test_minor_findings_states_floor_and_instances(self):
        flat = re.sub(r"\s+", " ", _read(self.MINOR)).lower()
        for fragment in ("impact floor", "hides a failure",
                         "drops the record", "loses the only copy"):
            with self.subTest(fragment=fragment):
                self.assertIn(fragment, flat)

    def test_minor_findings_does_not_say_documentation_always_low(self):
        flat = re.sub(r"\s+", " ", _read(self.MINOR)).lower()
        self.assertNotIn("is `low` and never blocks", flat)

    def test_skill_documentation_rule_allows_medium_for_api_consumer(self):
        flat = re.sub(r"\s+", " ", _read(SKILL_MD)).lower()
        self.assertIn("misleads an api consumer", flat)


class ImpactFloorParityTest(unittest.TestCase):
    """All three rubric surfaces carrying the low bullet also carry its
    impact floor.

    The low rubric lists kinds of defect — a swallowed error, a leak on a
    rare path, dead code. Without a floor saying the kind does not set the
    severity, a data-loss bug that arrives as a swallowed error gets rated
    `low`, and low never blocks a merge. A benchmarking run found exactly
    that: a file lost when `chmod` failed after a rename, rated low.

    v0.6.262 moved the copilot template off this loop while it still carried
    the older style-and-nits rubric. This revert's task 1.5 rewrote that
    bullet to the same kinds-list wording the other two surfaces carry, so
    the template rejoins the loop here.
    """

    def test_all_rubric_surfaces_state_the_impact_floor(self):
        for path in (SKILL_MD, HARNESS_REVIEW_BODY, COPILOT_SKILL_MD):
            with self.subTest(path=path):
                self.assertTrue(
                    _impact_floor_stated(_read(path)),
                    f"{path} must state that the low rubric names kinds of "
                    "defect rather than severities, and that impact (data "
                    "loss, corruption, exposure, a broken guarantee) floors "
                    "a finding at medium or high")

    def test_a_reference_citing_the_floor_calls_it_by_its_shipped_name(self):
        """A reference that defers to the floor names it as the rubric does.

        `references/pr-description.md` does not restate the rubric; it points
        at it — "severity by the normal high/medium/low rubric and its impact
        floor". That citation is a cross-surface name, so it breaks silently
        when one surface is renamed and the other is not.

        It broke exactly that way in this revert. v0.6.261 renamed the floor
        to "impact rule", and the revert restored "Impact floor." in
        `SKILL.md` while this reference was left pointing at the retired
        name. Nothing failed, because no test compared the two. This one
        does.

        The pairing is `SKILL.md` alone, not every rubric surface. Only
        `SKILL.md` gives the floor a label, and only `SKILL.md` has a
        `references/` directory to defer to — the harness body and the
        copilot template state the floor's substance as prose with no name
        and never read this file, exactly as at v0.6.260. A test demanding
        the label on those two would be asserting a parity they have no
        reason to hold.

        The `SKILL.md` half is pinned at the rubric bullet's own label, not
        as a bare "impact floor" substring over the whole file: step 5c
        independently says "the rubric's impact floor", so a bare substring
        stays satisfied even when the rubric bullet itself is renamed — the
        one-surface-renamed break this test exists to catch.
        """
        reference = _read(PR_DESCRIPTION_MD).lower()
        self.assertIn(
            "impact floor", reference,
            "pr-description.md cites the rubric's floor by name, so it must "
            "use the name SKILL.md's rubric actually carries")
        self.assertNotIn(
            "impact rule", reference,
            "pr-description.md still cites the floor by v0.6.261's retired "
            "name; SKILL.md's rubric says 'Impact floor'")
        self.assertIn(
            IMPACT_FLOOR_LABEL, _read(SKILL_MD).lower(),
            "SKILL.md's rubric must label the floor 'Impact floor.' — the "
            "name its own reference cites; the phrase appearing elsewhere "
            "in the file is not that label")


class CopilotLowBulletDropsStaleWordingTest(unittest.TestCase):
    """The copilot template's `low` bullet does not carry its pre-revert
    stale wording.

    At v0.6.260 this surface still read "style, naming, minor redundancy,
    defensive nits" — wrong, and contradicting the rubric it mirrors. Task
    1.5 rewrote it to the skill's kinds-list wording instead of restoring
    that stale text verbatim, so this pins the one divergence from a literal
    v0.6.260 restore on this file.
    """

    def test_copilot_low_bullet_drops_the_style_and_nits_wording(self):
        bullet = _low_bullet_text(_read(COPILOT_SKILL_MD)).lower()
        for phrase in ("redundancy", "defensive nits"):
            self.assertNotIn(
                phrase, bullet,
                f"copilot template's low bullet still carries {phrase!r}, "
                "the stale v0.6.260 wording task 1.5 was meant to replace")


class HarnessBodyAsksForAConcreteFixTest(unittest.TestCase):
    """The harness body's report step still asks for a *concrete* fix and an
    *explicit* severity.

    `SKILL.md` can state the per-finding fields as a labelled list —
    **location**, **what**, **why**, **fix**, **severity** — because the bold
    labels carry the demand. The harness body has no such list: it asks in
    running prose, so the adjectives are the demand. "Give each finding a fix"
    invites a gesture at one; "a concrete fix" asks for the edit.

    This exists because those two words were lost twice. v0.6.262 compressed
    "a concrete fix, and an explicit severity" to "a fix, and severity" to buy
    one line against the then-140 ceiling, and the compression travelled inside
    the same hunk as that change's location rule. `review-revert-to-260` then
    carried the hunk forward as a keeper and restored the words only after a
    reader compared the file against v0.6.260 by hand.

    That is the fourth time compressing this file has silently dropped real
    content; `test_harness_bodies.py`'s own ceiling docstring records the first
    three. The file can defer nothing to a reference, so it is the one most
    often squeezed — which is exactly why its instructions need pins rather
    than vigilance.
    """

    def test_the_report_step_asks_for_both(self):
        body = _read(HARNESS_REVIEW_BODY)
        # Whitespace-normalised for the same reason `_missing_triggers` does
        # it: the body reflows its prose at ~76 columns, and the phrase sits
        # at the tail of a sentence that already wraps, so a reflow could put
        # a line break inside it. That would make a plain substring over the
        # raw text stop matching and fail the test on a cosmetic rewrap —
        # a false alarm, not a vacuous pass. The phrase is contiguous today;
        # normalising keeps it matched whatever the wrap position becomes.
        flat = re.sub(r"\s+", " ", body)
        self.assertIn(
            "a concrete fix, and an explicit severity", flat,
            "the harness body's report step must ask for a concrete fix and "
            "an explicit severity; it has no bold field labels to carry that "
            "demand, and these two words have been compressed away before")


class ReferenceFreeSurfacesCarryRiskLensesTest(unittest.TestCase):
    """The harness body and the copilot template carry the lenses inline.

    Neither surface can read `references/risk-lenses.md` — the harness body
    ships into other repositories with no `${CLAUDE_PLUGIN_ROOT}`, and the
    copilot template is vendored byte-for-byte into a GitHub Actions runner —
    so both must name every trigger and the exposure floor in their own
    body text.
    """

    def test_harness_review_body_names_all_triggers_and_floor(self):
        text = _read(HARNESS_REVIEW_BODY)
        missing = _missing_triggers(text)
        self.assertFalse(
            missing,
            f"trigger(s) not named in the harness review body: {missing}")
        self.assertTrue(
            _exposure_floor_stated(text),
            "the harness review body must state the exposure severity "
            "floor for secret/credential and authorization-boundary "
            "findings")

    def test_copilot_skill_names_all_triggers_and_floor(self):
        text = _read(COPILOT_SKILL_MD)
        missing = _missing_triggers(text)
        self.assertFalse(
            missing,
            f"trigger(s) not named in the copilot skill template: {missing}")
        self.assertTrue(
            _exposure_floor_stated(text),
            "the copilot skill template must state the exposure severity "
            "floor for secret/credential and authorization-boundary "
            "findings")


class JsonOutputTaxonomyTest(unittest.TestCase):
    """The `--json` finding taxonomy grows the four risk-lens values."""

    def test_category_enum_accepts_lens_values(self):
        text = _read(JSON_OUTPUT_MD)
        line = next(
            (ln for ln in text.splitlines() if '"category":' in ln), None)
        self.assertIsNotNone(
            line, "expected a `\"category\":` line in json-output.md")
        for value in ("security", "performance", "stability",
                      "data-integrity"):
            self.assertIn(
                f'"{value}"', line,
                f"category enum is missing {value!r}: {line!r}")


class TaxonomyFieldParityTest(unittest.TestCase):
    """Both `--json` taxonomy surfaces name the field `category` and agree.

    `cohort` names only the architectural grouping `semdiff files` emits and
    `kind` names only a file's added/deleted/modified state in `semdiff
    diff` — neither may double as the finding taxonomy's field name. The two
    taxonomy sites (the plugin skill reference and the harness reference
    that ships to every harness declaring `file-references`) must also agree
    on the exact set of accepted values, since a value added to one alone
    would silently skip the other.
    """

    @classmethod
    def setUpClass(cls):
        cls.json_field, cls.json_values = _taxonomy_field_and_values(
            JSON_OUTPUT_MD)
        cls.harness_field, cls.harness_values = _taxonomy_field_and_values(
            HARNESS_REVIEW_MD)

    def test_json_output_names_the_field_category(self):
        self.assertEqual(
            self.json_field, "category",
            f"{JSON_OUTPUT_MD} names the taxonomy field "
            f"{self.json_field!r}, expected 'category'")

    def test_harness_reference_names_the_field_category(self):
        self.assertEqual(
            self.harness_field, "category",
            f"{HARNESS_REVIEW_MD} names the taxonomy field "
            f"{self.harness_field!r}, expected 'category'")

    def test_neither_site_names_the_field_cohort_or_kind(self):
        for path, field in (
            (JSON_OUTPUT_MD, self.json_field),
            (HARNESS_REVIEW_MD, self.harness_field),
        ):
            with self.subTest(path=path):
                self.assertNotIn(
                    field, ("cohort", "kind"),
                    f"{path} still names the finding taxonomy {field!r}")

    def test_value_sets_are_exactly_equal(self):
        symmetric_diff = self.json_values ^ self.harness_values
        self.assertFalse(
            symmetric_diff,
            "taxonomy value sets disagree between "
            f"{JSON_OUTPUT_MD} and {HARNESS_REVIEW_MD}: "
            f"symmetric difference {sorted(symmetric_diff)}")

    def test_value_set_contains_all_eleven_values(self):
        missing = ALL_TAXONOMY_VALUES - self.json_values
        self.assertFalse(
            missing,
            f"{JSON_OUTPUT_MD} taxonomy is missing values: "
            f"{sorted(missing)}")


class BaseFreshnessParityTest(unittest.TestCase):
    """The fetch-before-every-mode rule is stated on both surfaces that run
    outside `${CLAUDE_PLUGIN_ROOT}` resolution: the skill's own `SKILL.md`
    and the harness command body, which cannot read a file under
    `skills/review/references/`."""

    def test_both_surfaces_state_the_fetch_before_every_mode_rule(self):
        for path in (SKILL_MD, HARNESS_REVIEW_BODY):
            with self.subTest(path=path):
                text = _read(path)
                self.assertIn(
                    "every mode", text,
                    f"{path} does not state the fetch runs in every mode")
                self.assertIn(
                    "remote-tracking refs only", text,
                    f"{path} does not name the fetch's write scope")


class EndpointsFieldParityTest(unittest.TestCase):
    """The `endpoints` object is specified identically by both
    machine-payload surfaces: the plugin skill's `json-output.md` and the
    harness reference that ships to every harness declaring
    `file-references`."""

    FIELDS = ("base_given", "base", "base_sha", "head_given", "head",
              "head_sha", "merge_base", "mode")

    def test_both_surfaces_name_the_same_endpoints_field_set(self):
        for path in (JSON_OUTPUT_MD, HARNESS_REVIEW_MD):
            with self.subTest(path=path):
                text = _read(path)
                for field in self.FIELDS:
                    self.assertIn(
                        f'"{field}"', text,
                        f"{path} does not name endpoints field {field!r}")

    def test_skill_freezes_head_and_handles_empty_head(self):
        text = _read(SKILL_MD)
        for needle in ("rev-parse --verify", "head_given",
                       "Nothing to review"):
            self.assertIn(needle, text,
                          f"SKILL.md does not contain {needle!r}")


class TableConditionAgreementTest(unittest.TestCase):
    """Pins agreement between a `## References` table cell and its file.

    The table's "Load when" cell is a summary a reviewer reads without
    opening the reference; the reference file states the same condition in
    full. If the cell drifts from the file (as it once did for
    spec-aware.md, dropping the auto-trigger half of the rule), a reader who
    trusts only the table misses the real trigger. This does not require the
    two texts match exactly — only that they share enough substantive
    vocabulary to be recognizably the same condition.
    """

    def test_table_cell_agrees_with_reference_condition(self):
        table_rows = TABLE_ROW_RE.findall(_read(SKILL_MD))
        self.assertTrue(
            table_rows, "expected at least one reference row in the "
            "SKILL.md References table")
        for name, cell in table_rows:
            with self.subTest(reference=name):
                path = os.path.join(REFERENCES_DIR, name)
                sentence = _reference_condition_sentence(path)
                cell_words = _content_words(cell)
                sentence_words = _content_words(sentence)
                shared = cell_words & sentence_words
                self.assertGreaterEqual(
                    len(shared), MIN_SHARED_CONTENT_WORDS,
                    f"{name}: table cell {cell!r} shares only "
                    f"{sorted(shared)} with its file's condition sentence "
                    f"{sentence!r} — need at least "
                    f"{MIN_SHARED_CONTENT_WORDS} shared content words")


class ChangeFieldParityTest(unittest.TestCase):
    """The `change` object is specified identically by both
    machine-payload surfaces: the plugin skill's `json-output.md` and the
    harness reference that ships to every harness declaring
    `file-references`. It carries `slug`, `location`, and `dir`."""

    FIELDS = ("slug", "location", "dir")

    def test_both_surfaces_name_the_same_change_field_set(self):
        for path in (JSON_OUTPUT_MD, HARNESS_REVIEW_MD):
            with self.subTest(path=path):
                text = _read(path)
                self.assertIn(
                    '"change"', text,
                    f"{path} does not name a `change` member")
                for field in self.FIELDS:
                    self.assertIn(
                        f'"{field}"', text,
                        f"{path} does not name change field {field!r}")


class PostingRoomOptionsTest(unittest.TestCase):
    """posting.md names the status and room options and their poster flags."""

    def test_posting_reference_names_the_options(self):
        with open(os.path.join(REFERENCES_DIR, "posting.md"),
                  encoding="utf-8") as handle:
            text = handle.read()
        for needle in ("status=", "--status", "auto", "room-agent=",
                       "--room-agent", "room-to=", "--room-to"):
            self.assertIn(needle, text, "posting.md does not name %r" % needle)


class PostingDefaultInvertedTest(unittest.TestCase):
    """Posting fires by default once a pull request is in scope, not only on
    an explicit request. Pinned against both the `SKILL.md` References table
    row for `posting.md` and that file's own condition sentence, so neither
    surface can drift back to gating on an explicit ask.
    """

    def test_table_row_and_condition_state_pull_request_default(self):
        table_rows = TABLE_ROW_RE.findall(_read(SKILL_MD))
        row = next(
            (cell for name, cell in table_rows if name == "posting.md"),
            None)
        self.assertIsNotNone(
            row, "expected a References table row for posting.md")
        posting_path = os.path.join(REFERENCES_DIR, "posting.md")
        condition = _reference_condition_sentence(posting_path)
        for text, label in (
            (row, "SKILL.md References table row for posting.md"),
            (condition, "posting.md condition sentence"),
        ):
            lowered = text.lower()
            self.assertIn(
                "pull request", lowered,
                f"{label} must state the file is read when a pull request "
                f"is in scope: {text!r}")
            self.assertNotIn(
                "explicitly requested", lowered,
                f"{label} must not gate on posting being explicitly "
                f"requested: {text!r}")


class ReferenceFreeSurfacesPostingDefaultTest(unittest.TestCase):
    """The two surfaces that cannot read `posting.md` — the harness review
    body and the harness review reference — carry the posting-default
    inversion in their own prose: a named pull request is posted to by
    default, and dispositioning the findings is asked for rather than
    automatic. Neither may still gate posting on an explicit request.
    """

    _NEGATIVE_PHRASES = (
        "post only when the user explicitly asks",
        "Post only on an explicit request",
    )

    def test_neither_surface_gates_posting_on_an_explicit_request(self):
        for path in (HARNESS_REVIEW_BODY, HARNESS_REVIEW_MD):
            with self.subTest(path=path):
                text = _read(path)
                for phrase in self._NEGATIVE_PHRASES:
                    self.assertNotIn(
                        phrase, text,
                        f"{path} must not gate posting on an explicit "
                        f"request: found {phrase!r}")

    def test_both_state_the_default_and_the_opt_in_disposition(self):
        for path in (HARNESS_REVIEW_BODY, HARNESS_REVIEW_MD):
            with self.subTest(path=path):
                lowered = re.sub(r"\s+", " ", _read(path).lower())
                self.assertIn(
                    "pull request", lowered,
                    f"{path} must name the pull request it posts to")
                self.assertIn(
                    "by default", lowered,
                    f"{path} must state that posting to a named pull "
                    f"request happens by default")
                self.assertIn(
                    "disposition", lowered,
                    f"{path} must state that dispositioning the findings "
                    f"is opt-in, asked for rather than automatic")


HEREDOC_PY_RE = re.compile(r"<<'PY'\n(.*?)\n( *)PY\n", re.DOTALL)


def _extract_heredoc_python(yml_text):
    """The posting step's inline Python: the body of the `<<'PY' ... PY`
    heredoc that builds the payload in `copilot-review-gate.yml`, dedented to real module-level
    Python source."""
    # The step carries several heredocs now (the changed-files count and the
    # report extraction come first); the payload builder is the one that
    # defines `footer`.
    match = next((m for m in HEREDOC_PY_RE.finditer(yml_text)
                  if "def footer(" in m.group(1)), None)
    if not match:
        raise AssertionError(
            "expected a <<'PY' ... PY heredoc in copilot-review-gate.yml")
    body, indent = match.group(1), match.group(2)
    lines = []
    for line in body.split("\n"):
        if line.startswith(indent):
            lines.append(line[len(indent):])
        elif not line.strip():
            lines.append("")
        else:
            raise AssertionError(
                "heredoc line under-indented relative to its PY "
                "terminator: %r" % line)
    return "\n".join(lines)


def _workflow_namespace():
    """Executes the posting step's constants and function definitions in an
    isolated namespace, so a test reads `SEV_DOT`, `inline_body`, and
    `prose` from the real workflow source rather than a value hard-coded
    here that could silently drift from it.

    The source unpacks `sys.argv` at module scope before any function is
    defined, so `sys.argv` is stubbed for the exec; the module's tail (past
    the constants and function definitions) reads and writes real files
    named from those argv entries, which this test has no business
    touching, so the source is cut before that point.
    """
    source = _extract_heredoc_python(_read(COPILOT_GATE_YML))
    cutoff = source.index("with open(body_path")
    source = source[:cutoff]
    namespace = {}
    old_argv = sys.argv
    try:
        sys.argv = ["prog", "body", "findings", "files", "payload",
                    "fallback", "neutral", "classes"]
        exec(compile(source, COPILOT_GATE_YML, "exec"), namespace)
    finally:
        sys.argv = old_argv
    return namespace


class FooterParityTest(unittest.TestCase):
    """Both posting surfaces close the posted body with the same stat line,
    counted from the pull request's own file list. The workflow's `footer`
    carries its own copy of the format, so it is pinned here against the real
    `review_gate.review_footer` rather than a restatement of it."""

    CASES = (
        [],
        ["junk"],
        [{"filename": "a.py"}],
        [{"filename": "a.py", "additions": 12, "deletions": 3}],
        [{"filename": "a.py", "additions": 12, "deletions": 3},
         {"filename": "b.py", "additions": 100, "deletions": 0},
         {"filename": "c.py", "patch": ""}],
        [{"filename": "a.py", "additions": True, "deletions": 3}],
    )

    @classmethod
    def setUpClass(cls):
        cls.workflow = _workflow_namespace()

    def test_workflow_footer_matches_review_gate(self):
        footer = self.workflow["footer"]
        for files in self.CASES:
            with self.subTest(files=files):
                expected = review_gate.review_footer(files)
                block = footer(files)
                if expected is None:
                    self.assertEqual(block, [])
                else:
                    self.assertEqual(block, ["", expected])

    def test_workflow_footer_ignores_a_non_list_diff(self):
        self.assertEqual(self.workflow["footer"](None), [])
        self.assertEqual(self.workflow["footer"]({"filename": "a.py"}), [])

    def test_folded_footer_keeps_the_verdict_marker_last(self):
        """The footer is folded above the verdict marker, so the gate's
        backwards marker scan still reads the marker from the body's last
        non-blank line, with the footer directly above it."""
        fold, footer = self.workflow["fold"], self.workflow["footer"]
        files = [{"filename": "a.py", "additions": 12, "deletions": 3}]
        for marker in self.workflow["MARKERS"]:
            with self.subTest(marker=marker):
                body = "## Findings: x\n\nsome text\n\n%s\n" % marker
                folded = fold(body, footer(files))
                lines = [ln for ln in folded.splitlines() if ln.strip()]
                self.assertEqual(lines[-1], marker)
                self.assertEqual(lines[-2], "Reviewed 1 file, +12 -3 lines.")
        bare = fold("no marker here\n", footer(files))
        self.assertEqual([ln for ln in bare.splitlines() if ln.strip()],
                         ["no marker here", "Reviewed 1 file, +12 -3 lines."])


class NoProblemsWordingTest(unittest.TestCase):
    """A clean review says "No problems found." on every surface that renders
    one — `review_gate.py`, the copilot reviewer's body instructions, and the
    review skill's own report rules — and the retired "No findings." wording
    appears on none of them."""

    SURFACES = (SKILL_MD, COPILOT_SKILL_MD)

    def test_review_gate_constant(self):
        self.assertEqual(review_gate.NO_PROBLEMS, "No problems found.")

    def test_prose_surfaces_carry_the_wording(self):
        for path in self.SURFACES:
            with self.subTest(path=os.path.basename(path)):
                text = _read(path)
                self.assertIn("No problems found.", text)
                self.assertNotIn("No findings.", text)

    def test_prose_surfaces_name_the_footer(self):
        for path in self.SURFACES:
            with self.subTest(path=os.path.basename(path)):
                self.assertIn("Reviewed N files, +A -D lines.", _read(path))


class FindingLocationSchemaTest(unittest.TestCase):
    """The `location` field becomes `locations`, an array of site strings.

    Both `json-output.md` and `harness/references/review.md` document a
    finding's location as a non-empty `locations` array, where `locations[0]`
    is the primary/fix site and any further entries are recurring sites.
    """

    def test_json_output_documents_locations_array(self):
        text = _read(JSON_OUTPUT_MD)
        # Check for the locations array in the example
        self.assertIn(
            '"locations":', text,
            f"{JSON_OUTPUT_MD} must document a `locations` array field")
        self.assertIn(
            '"locations": [', text,
            f"{JSON_OUTPUT_MD} must show `locations` as a non-empty array")
        # Check that the old singular location is not present
        self.assertNotIn(
            '"location": "path/to/file.ext:LINE"', text,
            f"{JSON_OUTPUT_MD} must not contain the singular `location` "
            "string field")

    def test_harness_reference_documents_locations_array(self):
        text = _read(HARNESS_REVIEW_MD)
        # Check for the locations array in the example
        self.assertIn(
            '"locations":', text,
            f"{HARNESS_REVIEW_MD} must document a `locations` array field")
        self.assertIn(
            '"locations": [', text,
            f"{HARNESS_REVIEW_MD} must show `locations` as a non-empty array")
        # Check that the old singular location is not present
        self.assertNotIn(
            '"location": "path/to/file.ext:LINE"', text,
            f"{HARNESS_REVIEW_MD} must not contain the singular `location` "
            "string field")

    def test_both_surfaces_document_locations_identically(self):
        json_text = _read(JSON_OUTPUT_MD)
        harness_text = _read(HARNESS_REVIEW_MD)
        # Both should mention locations as the primary/fix site
        for path, text in [
            (JSON_OUTPUT_MD, json_text),
            (HARNESS_REVIEW_MD, harness_text),
        ]:
            with self.subTest(path=path):
                self.assertIn(
                    "locations[0]", text,
                    f"{path} must state that locations[0] is the "
                    "primary/fix site")
                self.assertIn(
                    "non-empty", text,
                    f"{path} must state that locations is a non-empty array")


class SeverityDotParityTest(unittest.TestCase):
    """The `review-skill` requirement binds both posting surfaces —
    `review_gate.py` and the vendored `copilot-review-gate.yml` workflow —
    to render the identical severity dot, but each carries its own copy of
    the dot map and the marker format. Nothing failed if the workflow's copy
    drifted from `review_gate.py`'s until this test: it pins the workflow's
    rendering against the real `review_gate` module, not a second
    hard-coded restatement of it.
    """

    @classmethod
    def setUpClass(cls):
        cls.workflow = _workflow_namespace()

    def test_sev_dot_maps_are_identical(self):
        self.assertEqual(self.workflow["SEV_DOT"], review_gate._SEV_DOT)

    def test_inline_body_opens_with_review_gates_marker(self):
        inline_body = self.workflow["inline_body"]
        for sev in ("high", "medium", "low"):
            with self.subTest(severity=sev):
                body = inline_body({"severity": sev, "detail": "something"})
                expected_prefix = review_gate._sev_marker(sev)
                self.assertTrue(
                    body.startswith(expected_prefix),
                    "workflow inline_body for %r opens with %r, expected "
                    "the review_gate marker %r"
                    % (sev, body, expected_prefix))

    def test_folded_finding_bracket_matches_render_summary(self):
        prose = self.workflow["prose"]
        for sev in ("high", "medium", "low"):
            with self.subTest(severity=sev):
                block = prose([{"severity": sev, "detail": "something",
                                 "path": "z.py", "start_line": 1}])
                dot = review_gate._SEV_DOT[sev]
                expected_bracket = "[%s %s]" % (dot, sev)
                joined = "\n".join(block)
                self.assertIn(
                    expected_bracket, joined,
                    "workflow folded finding is missing %r: %r"
                    % (expected_bracket, joined))


class ExternalConsumerRuleTest(unittest.TestCase):
    """A consumer in another repository is read at a named ref
    (external-consumer-refs, copilot-external-consumer-refs).

    A reviewer once read such a consumer at its default branch and blocked a
    pull request whose migration was already open in the consumer
    repository. The procedure lives in `call-site-tracing.md`, the posting
    flow names the `linked` verb, and the two reference-free rubric surfaces
    carry the rule with the raw timeline call, since neither ships
    `review_gate.py`.
    """

    def _assert_holds(self, path, needles):
        text = _read(path).lower()
        for needle in needles:
            with self.subTest(path=os.path.basename(path), needle=needle):
                self.assertIn(needle.lower(), text,
                              "%s does not hold %r" % (path, needle))

    def test_call_site_tracing_carries_the_procedure(self):
        self._assert_holds(
            os.path.join(REFERENCES_DIR, "call-site-tracing.md"),
            ("## Consumers in another repository",
             "review-gate linked", "?ref=", "could-not-verify"))

    def test_posting_flow_names_the_verb(self):
        self._assert_holds(os.path.join(REFERENCES_DIR, "posting.md"),
                           ("review-gate linked",))

    def test_reference_free_surfaces_carry_the_rule(self):
        for path in (COPILOT_SKILL_MD, HARNESS_REVIEW_BODY):
            self._assert_holds(path,
                               ("another repository", "?ref=", "/timeline"))


def _fenced_blocks(text):
    """(info string, body) of every fenced code block in ``text``."""
    blocks, info, body = [], None, []
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped.startswith("```"):
            if info is None:
                info, body = stripped[3:].strip().lower(), []
            else:
                blocks.append((info, "\n".join(body)))
                info = None
        elif info is not None:
            body.append(line)
    return blocks


class CategoryEnumParityTest(unittest.TestCase):
    """`review_gate.CATEGORIES` and json-output.md name the same categories."""

    def test_categories_match_json_output(self):
        line = next(ln for ln in _read(JSON_OUTPUT_MD).splitlines()
                    if '"category":' in ln)
        self.assertEqual(set(re.findall(r'"([a-z-]+)"', line)) - {"category"},
                         set(review_gate.CATEGORIES))


REVIEW_FINDER_MD = os.path.join(PLUGIN_S_ROOT, "agents", "review-finder.md")


class PermissionSafeCommandsTest(unittest.TestCase):
    """Every command the review skill instructs is one call: no `;`, no
    `&&`, no leading `cd`, no `$` expansion (review-permission-safe-commands),
    so a restricted permission allowlist can match it."""

    def _files(self):
        files = [SKILL_MD]
        files += sorted(glob.glob(os.path.join(REFERENCES_DIR, "*.md")))
        if os.path.exists(REVIEW_FINDER_MD):
            files.append(REVIEW_FINDER_MD)
        return files

    def test_no_chained_or_expanding_command_in_fences(self):
        offences = []
        for path in self._files():
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            for info, body in _fenced_blocks(text):
                if info == "json":
                    continue
                for line in body.split("\n"):
                    if (";" in line or "&&" in line or "$" in line
                            or re.match(r"\s*cd\s", line)):
                        offences.append("%s: %s" % (
                            os.path.relpath(path, PLUGIN_S_ROOT),
                            line.strip()))
        self.assertEqual(offences, [])

    def test_every_git_command_names_the_repo(self):
        """A backticked or fenced command beginning `git ` carries `-C `."""
        offences = []
        for path in self._files():
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            commands = []
            for info, body in _fenced_blocks(text):
                commands += [ln.strip() for ln in body.split("\n")]
            commands += re.findall(r"`([^`\n]+)`", text)
            for cmd in commands:
                if re.match(r"git\s", cmd) and not re.match(r"git -C ", cmd):
                    offences.append("%s: %s" % (
                        os.path.relpath(path, PLUGIN_S_ROOT), cmd))
        self.assertEqual(offences, [])


FAN_OUT_MD =os.path.join(REFERENCES_DIR, "fan-out.md")


class FanOutFilesTest(unittest.TestCase):
    """The fan-out reference and the lean finder agent (review-fan-out)."""

    def test_effort_one_two_runs_only_correctness_and_breadth(self):
        text = _read(FAN_OUT_MD)
        row = next(ln for ln in text.splitlines() if ln.startswith("| 1-2"))
        self.assertIn("correctness", row)
        self.assertIn("breadth", row)
        for other in ("risk", "tests", "contracts-and-packaging"):
            self.assertNotIn(other, row)
        self.assertIn("only correctness and breadth", text)

    def test_spawn_instructions_use_the_registered_agent_type(self):
        for path in (SKILL_MD, FAN_OUT_MD):
            text = _read(path)
            self.assertNotRegex(text, r"(?<!s:)review-finder", path)
            self.assertIn("s:review-finder", text)

    def test_finder_declares_exactly_the_four_tools(self):
        text = _read(REVIEW_FINDER_MD)
        front = text.split("---")[1]
        self.assertRegex(front, r"(?m)^tools: Read, Grep, Glob, Bash$")
        self.assertNotRegex(front, r"(?m)^model:")
        self.assertNotIn("mcpServers", front)


if __name__ == "__main__":
    unittest.main()
