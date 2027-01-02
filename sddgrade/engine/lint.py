"""Deterministic lint — turns Spec-Kit conventions into measurable findings.

Three layers, all free and reproducible:
1. Required-section checks (template-derived) → completeness.
2. Generic lexical pitfall checks (catalog ``patterns``) → one finding per pitfall/artifact.
3. Dedicated structural & cross-artifact checks keyed by pitfall id.

The judge handles semantic pitfalls (``method = "judge"``) the lint layer can't.
"""

from __future__ import annotations

import re
from pathlib import Path

from ..adapters.base import ArtifactAdapter, _FENCE_RE
from ..catalog import Pitfall, load_catalog
from ..model import Artifact, ArtifactType, Dimension, Finding, Section, Severity, Source

# A genuine marker has a colon and a question: [NEEDS CLARIFICATION: auth method?].
# Bare '[NEEDS CLARIFICATION]' mentions are template prose talking ABOUT markers.
_CLARIFICATION_RE = re.compile(r"\[NEEDS CLARIFICATION:", re.IGNORECASE)
_NO_CLARIF_RE = re.compile(r"no\s+\[needs\s+clarif", re.IGNORECASE)
# The template's literal demonstration placeholder ('Use [NEEDS CLARIFICATION:
# specific question] for any assumption ...' in 'For AI Generation') — template
# prose, not an author-written marker.
_CLARIF_INSTRUCTION_RE = re.compile(
    r"\[needs clarification:\s*specific question\]", re.IGNORECASE
)


def _count_real_clarification_markers(raw: str) -> int:
    """Count genuine [NEEDS CLARIFICATION: ...] markers, excluding template boilerplate.

    Template-aware (#69): skips lines inside fenced code blocks (the canonical
    Spec-Kit 'Execution Flow (main)' body is fenced), blockquote lines (template
    instructions start with '>'), checklist lines that reference the marker as the
    item being verified ('- [ ] No [NEEDS CLARIFICATION] markers remain'), and
    instruction lines that demonstrate the marker ('Use [NEEDS CLARIFICATION:
    specific question] ...'). Requires the ':' of a real marker.
    """
    lines = raw.splitlines()
    fenced = _fence_mask(lines)
    count = 0
    for line, in_fence in zip(lines, fenced):
        if in_fence:
            continue
        stripped = line.lstrip()
        if stripped.startswith(">"):
            continue
        if _NO_CLARIF_RE.search(stripped):
            continue
        if _CLARIF_INSTRUCTION_RE.search(stripped):
            continue
        if _CLARIFICATION_RE.search(line):
            count += 1
    return count
_TASK_LINE_RE = re.compile(r"^\s*-?\s*\[[ xX]\]")  # a checkbox bullet
_TASK_ID_RE = re.compile(r"\bT\d{2,}\b")
_US_TAG_RE = re.compile(r"\[US\d+\]", re.IGNORECASE)
_US_TAG_NUM_RE = re.compile(r"\[US(\d+)\]", re.IGNORECASE)  # capturing variant
_US_HEADING_RE = re.compile(r"user stor(?:y|ies)\s*(\d+)", re.IGNORECASE)
_ESTIMATE_RE = re.compile(
    r"""
    \b\d+\s*sp\b              # story points: "3 sp", "3sp"
    | \bsp\s*[:=]\s*\d+       # "sp: 3"
    | \b\d+\s*pts?\b           # "3 pt", "3 pts"
    | \(\d+\s*points?\)        # "(3 points)"
    | \[(?:XS|XL|XXL)\]        # t-shirt in brackets: "[XL]", "[XXL]" (avoid [S]/[L] false pos)
    | \bsize\s*[:=]\s*(?:XS|S|M|L|XL|XXL)\b   # "size: M"
    | \bt-?shirt\s*[:=]\s*(?:XS|S|M|L|XL|XXL)\b  # "t-shirt: L"
    | \b\d+\s*(?:h\b|hr\b|hrs\b|hours?\b)    # "2h", "2 hrs", "2 hours"
    | \b\d+(?:\.\d+)?\s*days?\b               # "1 day", "2 days"
    """,
    re.IGNORECASE | re.VERBOSE,
)
_DIGIT_RE = re.compile(r"\d")
_FILE_PATH_RE = re.compile(r"[\w./-]+\.[A-Za-z0-9]{1,5}\b")
_NFR_RE = re.compile(
    r"\b(latency|throughput|response time|uptime|availab|scalab|concurren|"
    r"requests per second|\brps\b|performance|load handling)\b",
    re.IGNORECASE,
)
_REQUIREMENTish_RE = re.compile(r"\b(shall|must|should|FR-\d|NFR-\d)\b", re.IGNORECASE)
_SHALL_RE = re.compile(r"\bshall\b", re.IGNORECASE)
# EARS shapes: ubiquitous ("The <system> shall ...") or keyword-led (When/While/Where/If ... shall).
_EARS_UBIQUITOUS_RE = re.compile(r"\bthe\s+[\w-]+(?:\s+[\w-]+){0,5}\s+shall\b", re.IGNORECASE)
_EARS_KEYWORD_RE = re.compile(r"\b(when|while|where|if)\b.*\bshall\b", re.IGNORECASE)


def _ears_pattern(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Advisory (info): 'shall' requirements that don't match an EARS shape."""
    p = catalog.get("REQ-EARS-PATTERN")
    if p is None or not p.applies_to(art.type):
        return []
    offenders: list[int] = []
    for i, line in enumerate(art.raw.splitlines(), start=1):
        if _SHALL_RE.search(line) and not (
            _EARS_UBIQUITOUS_RE.search(line) or _EARS_KEYWORD_RE.search(line)
        ):
            offenders.append(i)
    if offenders:
        return [
            _from_pitfall(
                p, art.path,
                f"{len(offenders)} 'shall' requirement(s) not in an EARS pattern (advisory).",
                line=offenders[0],
            )
        ]
    return []


def _nfr_without_threshold(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Requirement lines naming an NFR quality but stating no numeric threshold."""
    p = catalog.get("SPEC-NFR-NO-THRESHOLD")
    if p is None or not p.applies_to(art.type):
        return []
    for i, line in enumerate(art.raw.splitlines(), start=1):
        # Strip requirement IDs (FR-001, NFR-2, T012, US3) so their digits don't
        # masquerade as a measurable threshold.
        without_ids = re.sub(r"\b(?:FR|NFR|US|T)-?\d+\b", "", line, flags=re.IGNORECASE)
        if (
            _NFR_RE.search(line)
            and _REQUIREMENTish_RE.search(line)
            and not _DIGIT_RE.search(without_ids)
        ):
            return [
                _from_pitfall(
                    p, art.path,
                    "Non-functional requirement stated with no measurable threshold.",
                    line=i,
                )
            ]
    return []


# Line-leading Gherkin keywords (Given/When/Then at start of a line, allowing
# optional bullet prefix).  "And" / "But" are continuations, not primary keywords,
# so they don't trigger the triad check by themselves.
_GHERKIN_GIVEN_RE = re.compile(r"^\s*[-*+]?\s*given\b", re.IGNORECASE | re.MULTILINE)
_GHERKIN_WHEN_RE = re.compile(r"^\s*[-*+]?\s*when\b", re.IGNORECASE | re.MULTILINE)
_GHERKIN_THEN_RE = re.compile(r"^\s*[-*+]?\s*then\b", re.IGNORECASE | re.MULTILINE)


_PASSIVE_VERB_RE = re.compile(
    r"\b(?:shall|must|should|will)\s+be\s+\w+ed\b"
    r"|\bto\s+be\s+\w+ed\b",
    re.IGNORECASE,
)


def _passive_voice(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Requirement lines using passive voice (be + past participle, no clear actor)."""
    p = catalog.get("SPEC-PASSIVE-VOICE")
    if p is None or not p.applies_to(art.type):
        return []
    hits: list[int] = []
    for i, line in enumerate(art.raw.splitlines(), start=1):
        if _REQUIREMENTish_RE.search(line) and _PASSIVE_VERB_RE.search(line):
            hits.append(i)
    if not hits:
        return []
    return [
        _from_pitfall(
            p, art.path,
            f"Requirement uses passive voice (no clear actor): {len(hits)} line(s).",
            line=hits[0],
        )
    ]


_NEGATIVE_REQ_RE = re.compile(
    r"\b(?:shall|must|should)\s+not\b",
    re.IGNORECASE,
)

# Pronoun subject immediately before a modal verb ("it shall", "they must", etc.)
# Does not include "will" — that word is not in _REQUIREMENTish_RE so those lines
# are not reached by this check.
_VAGUE_SUBJECT_RE = re.compile(
    r"\b(it|they|this|that|these|those)\s+(?:shall|must|should)\b",
    re.IGNORECASE,
)
# Requirement line with no noun subject — starts (after optional bullet/FR prefix) directly
# with a modal verb: "FR-001: shall generate a report" / "- Shall display the result"
_SUBJECTLESS_RE = re.compile(
    r"^\s*(?:[-*]\s*)?(?:(?:FR|NFR)-\d+\s*:\s*)?(?:shall|must|should|will)\b",
    re.IGNORECASE,
)


def _negative_requirement(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Requirement lines that state what the system must NOT do."""
    p = catalog.get("SPEC-NEGATIVE-REQUIREMENT")
    if p is None or not p.applies_to(art.type):
        return []
    hits: list[int] = []
    for i, line in enumerate(art.raw.splitlines(), start=1):
        if _REQUIREMENTish_RE.search(line) and _NEGATIVE_REQ_RE.search(line):
            hits.append(i)
    if not hits:
        return []
    return [
        _from_pitfall(
            p, art.path,
            f"Negative requirement (shall/must not): {len(hits)} line(s); prefer positive bounded statements.",
            line=hits[0],
        )
    ]


def _unclear_actor(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Requirement lines whose grammatical subject is a vague pronoun or entirely absent."""
    p = catalog.get("SPEC-UNCLEAR-ACTOR")
    if p is None or not p.applies_to(art.type):
        return []
    hits: list[int] = []
    for i, line in enumerate(art.raw.splitlines(), start=1):
        if not _REQUIREMENTish_RE.search(line):
            continue
        if _VAGUE_SUBJECT_RE.search(line) or _SUBJECTLESS_RE.match(line):
            hits.append(i)
    if not hits:
        return []
    return [
        _from_pitfall(
            p, art.path,
            f"Requirement has unclear actor (pronoun or missing subject): {len(hits)} line(s).",
            line=hits[0],
        )
    ]


_STORY_OPENER_RE = re.compile(
    r"^\s*(?:[-*+]?\s*)?as an?\s+\S",
    re.IGNORECASE,
)
_I_WANT_RE = re.compile(r"\bi\s+want\b", re.IGNORECASE)
_I_WANT_TO_RE = re.compile(r"\bi\s+want\s+to\b", re.IGNORECASE)
_SO_THAT_RE = re.compile(r"\bso\s+that\b", re.IGNORECASE)
# Compound-want detector: any 'and' as a whole word in the want-clause portion.
_COMPOUND_AND_RE = re.compile(r"\band\b", re.IGNORECASE)
# SPEC-STORY-VAGUE-ACTOR: story opener where the actor is the bare generic noun
# "user" or "end user" (with optional hyphen).  Qualified actors like
# "As a logged-in user" or "As an admin user" do NOT match because the
# adjective/qualifier appears *before* "user" and is captured by the \S+ slot
# in _STORY_OPENER_RE, so those lines start "as a logged-in" not "as a user".
_VAGUE_ACTOR_RE = re.compile(
    r"^\s*(?:[-*+]?\s*)?as\s+an?\s+(?:end[- ]?)?user\b",
    re.IGNORECASE,
)

# SPEC-US-VAGUE-BENEFIT: "so that" clause with unmeasurable benefit words.
_US_VAGUE_BENEFIT_RE = re.compile(
    r"\bso\s+that\b.{0,120}"
    r"\b(?:more\s+efficiently|more\s+easily|better|seamlessly|conveniently"
    r"|improve|enhance|easier|faster\s+way|more\s+effective|more\s+productive"
    r"|more\s+streamlined)\b",
    re.IGNORECASE,
)
_US_BENEFIT_METRIC_RE = re.compile(r"[\d%]")

# Vague outcome adverbs in Gherkin Then clauses (SPEC-AC-VAGUE-OUTCOME).
_VAGUE_OUTCOME_RE = re.compile(
    r"\b(?:correctly|properly|appropriately|as\s+expected|as\s+intended)\b",
    re.IGNORECASE,
)

# Open-ended enumeration markers that make scope impossible to bound (REQ-UNBOUNDED-SCOPE).
_UNBOUNDED_SCOPE_RE = re.compile(
    r"\betc\.?\b"
    r"|\band\s+so\s+on\b"
    r"|\band\s+others\b"
    r"|\band\s+more\b"
    r"|\bincluding\s+but\s+not\s+limited\s+to\b"
    r"|\bor\s+similar\b",
    re.IGNORECASE,
)
# Broader requirement filter: includes "will" and "want" in addition to _REQUIREMENTish_RE.
_REQ_BROAD_RE = re.compile(
    r"\b(?:shall|must|should|will|want|FR-\d|NFR-\d)\b",
    re.IGNORECASE,
)

# Rollback vocabulary: any mention of a recovery/undo strategy (PLAN-MISSING-ROLLBACK).
_ROLLBACK_RE = re.compile(
    r"\brollback\b|\brevert\b|\bfallback\b|\brecovery\b|\bundo\b|\bback\s+out\b",
    re.IGNORECASE,
)
# Deployment vocabulary: signs that a plan.md covers a deployment (guard).
_DEPLOY_VOCAB_RE = re.compile(
    r"\bdeploy(?:ment|ing|ed)?\b|\brelease\b|\bship(?:ping|ped)?\b"
    r"|\bproduction\b|\bstaging\b|\bprod\b",
    re.IGNORECASE,
)
# Section-title guard: a Deployment or Release section triggers the check.
_DEPLOY_SECTION_RE = re.compile(r"\b(?:deployment|release)\b", re.IGNORECASE)

# Future-tense phrasing in requirements — enforceability defect (SPEC-FUTURE-TENSE-REQ).
# ISO/IEC/IEEE 29148:2018 mandates present-tense normative statements; "will be" and
# similar future-tense constructions express intent rather than obligation.
_FUTURE_TENSE_RE = re.compile(
    r"\b(will\s+be|would\s+be|will\s+support|will\s+allow|will\s+provide|will\s+enable|will\s+handle)\b",
    re.IGNORECASE,
)

# Object pronoun following a modal verb — dangling reference (SPEC-PRONOUN-ANTECEDENT).
# Matches: "shall ... it/them/their/this/that/these/those" within one sentence (no period).
# Uses _strict_req_mask so only requirement-bearing lines are examined.
_PRONOUN_ANTECEDENT_RE = re.compile(
    r"\b(?:shall|must)\b[^.\n]{0,120}\b(it|them|their|this|that|these|those)\b",
    re.IGNORECASE,
)


def _pronoun_antecedent(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Requirement lines where a modal verb is followed by a vague object pronoun (SPEC-PRONOUN-ANTECEDENT)."""
    p = catalog.get("SPEC-PRONOUN-ANTECEDENT")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _strict_req_mask(art, lines)
    hits: list[tuple[int, str]] = []
    for i, line in enumerate(lines):
        if fenced[i] or not req_mask[i]:
            continue
        # Skip lines where the pronoun is only the subject (SPEC-UNCLEAR-ACTOR covers those).
        # A subject pronoun appears BEFORE the modal; our regex anchors at the modal, so any
        # match is necessarily post-modal (object position) — but we still skip if the entire
        # subject pronoun + modal pattern fires on the same line to avoid double-counting a
        # line that SPEC-UNCLEAR-ACTOR already surfaces.
        if _VAGUE_SUBJECT_RE.search(line):
            continue
        m = _PRONOUN_ANTECEDENT_RE.search(line)
        if not m:
            continue
        hits.append((i + 1, m.group(1).lower()))
    if not hits:
        return []
    examples = ", ".join(sorted({h[1] for h in hits})[:3])
    return [
        _from_pitfall(
            p,
            art.path,
            f"SPEC-PRONOUN-ANTECEDENT: {len(hits)} requirement line(s) reference ambiguous object pronoun(s) ({examples}) after a modal verb.",
            line=hits[0][0],
        )
    ]


def _future_tense_req(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Requirement lines using future-tense phrasing instead of normative shall/must (SPEC-FUTURE-TENSE-REQ)."""
    p = catalog.get("SPEC-FUTURE-TENSE-REQ")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _strict_req_mask(art, lines)
    hits: list[tuple[int, str]] = []
    for i, line in enumerate(lines):
        if fenced[i] or not req_mask[i]:
            continue
        m = _FUTURE_TENSE_RE.search(line)
        if not m:
            continue
        # A line that also contains shall/must is a mixed normative statement — skip.
        if _MANDATORY_MODAL_RE.search(line):
            continue
        hits.append((i + 1, m.group(1).lower()))
    if not hits:
        return []
    examples = ", ".join(sorted({h[1] for h in hits})[:3])
    return [
        _from_pitfall(
            p,
            art.path,
            f"SPEC-FUTURE-TENSE-REQ: {len(hits)} requirement line(s) use future-tense phrasing ({examples}) instead of normative 'shall'/'must'.",
            line=hits[0][0],
        )
    ]


# Requirements section with prose but no normative statements (SPEC-REQ-SECTION-PROSE-ONLY).
# IBM RQA Completeness L1 / QVscribe Identifiability / ISO 29148 §5.2.
_PROSE_REQ_SECTION_RE = re.compile(
    r"\b(?:functional\s+)?requirements?\b", re.IGNORECASE
)
_FORMAL_REQ_INDICATOR_RE = re.compile(
    r"\b(?:shall|must)\b|\b(?:FR|NFR|AC|US)-\d+\b",
    re.IGNORECASE,
)


def _req_section_prose_only(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Requirements section with substantial body text but no normative statements (SPEC-REQ-SECTION-PROSE-ONLY)."""
    p = catalog.get("SPEC-REQ-SECTION-PROSE-ONLY")
    if p is None or not p.applies_to(art.type):
        return []
    out: list[Finding] = []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    for s in art.sections:
        if not _PROSE_REQ_SECTION_RE.search(s.title):
            continue
        body = s.body.strip()
        if len(body) < 30:
            continue
        # Strip fenced blocks from the section body before checking for normative indicators.
        # We need to check only non-fenced lines of the section.
        section_lines = body.splitlines()
        section_fenced = _fence_mask(section_lines)
        clean_body = "\n".join(
            ln for ln, in_fence in zip(section_lines, section_fenced) if not in_fence
        )
        if not _FORMAL_REQ_INDICATOR_RE.search(clean_body):
            out.append(
                _from_pitfall(
                    p,
                    art.path,
                    f"SPEC-REQ-SECTION-PROSE-ONLY: section '{s.title}' contains prose but no normative statements (shall/must or FR-/NFR-/AC-/US- IDs).",
                    line=s.line,
                )
            )
    return out


def _req_no_id(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Normative requirement line (shall/must) in a requirements section missing a formal ID (SPEC-REQ-NO-ID)."""
    p = catalog.get("SPEC-REQ-NO-ID")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    secs = art.sections
    hits: list[tuple[int, str]] = []
    for idx, s in enumerate(secs):
        if not _REQ_SECTION_TITLE_RE.search(s.title):
            continue
        start = s.line - 1
        end = secs[idx + 1].line - 1 if idx + 1 < len(secs) else len(lines)
        # Guard: skip sections with no normative modal — SPEC-REQ-SECTION-PROSE-ONLY covers those.
        section_has_modal = any(
            not fenced[i] and not lines[i].lstrip().startswith("#") and _MANDATORY_MODAL_RE.search(lines[i])
            for i in range(start, min(end, len(lines)))
        )
        if not section_has_modal:
            continue
        for i in range(start, min(end, len(lines))):
            ln = lines[i]
            if fenced[i] or not ln.strip() or ln.lstrip().startswith("#"):
                continue
            if _MANDATORY_MODAL_RE.search(ln) and not _STRICT_REQ_ID_LINE_RE.search(ln):
                hits.append((i + 1, ln.strip()))
    if not hits:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"SPEC-REQ-NO-ID: {len(hits)} normative requirement line(s) lack a formal identifier (FR-/NFR-/AC-/US-NNN); first at line {hits[0][0]}.",
            line=hits[0][0],
        )
    ]


# Spec with no Out-of-Scope / Non-Goals section despite having substantial requirements (SPEC-MISSING-OUT-OF-SCOPE).
# Amazon Kiro, Tessl, ISO 29148 §5.2.4.
_OUT_OF_SCOPE_HEADING_RE = re.compile(
    r"out[\s._-]*of[\s._-]*scope|non[\s._-]?goal|not\s+in\s+scope|exclusion|"
    r"scope[\s._-]*boundar|won.?t\s+do|will\s+not",
    re.IGNORECASE,
)
# Matches a normative indicator line: shall/must modal or formal FR-/NFR-/AC-/US- identifier.
_NORMATIVE_LINE_RE = re.compile(
    r"\b(?:shall|must)\b|\b(?:FR|NFR|AC|US)-\d+\b",
    re.IGNORECASE,
)
# US-NNN section heading title prefix (SPEC-FR-NO-STORY guard): matches section titles
# that begin with a US-NNN identifier — e.g. "US-001", "US-001: Login Feature".
# Applied to art.sections[i].title (the text after stripping leading '#' characters).
_US_NNN_TITLE_RE = re.compile(r"^US-\d+\b", re.IGNORECASE)
# FR or NFR identifier on a line (SPEC-FR-NO-STORY):
_FR_NFR_LINE_RE = re.compile(r"\b(?:FR|NFR)-\d+\b", re.IGNORECASE)
# FR-NNN only (not NFR-NNN) — used by SPEC-AC-NO-FR-LINK co-reference check.
# \bFR-\d+\b cannot match NFR-NNN because 'F' in NFR is not at a word boundary.
_FR_ID_RE = re.compile(r"\bFR-\d+\b", re.IGNORECASE)
# Capturing variant — used by XREF-FR-NO-AC to collect individual FR-NNN tokens.
_FR_ID_CAPTURE_RE = re.compile(r"\b(FR-\d+)\b", re.IGNORECASE)
# AC-NNN non-capturing variant for presence checks (SPEC-AC-NO-FR-LINK).
# (A capturing variant _AC_ID_RE is used by the XREF-AC-NO-TASK cross-artifact check.)
_AC_NNN_RE = re.compile(r"\bAC-\d+\b", re.IGNORECASE)


def _spec_ac_no_fr_link(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Spec with both FR-NNN and AC-NNN identifiers but no line co-referencing both (SPEC-AC-NO-FR-LINK).

    Guard: only fires when both FR-NNN and AC-NNN identifiers appear on non-fenced lines.
    When the guard fires: scans every non-fenced line for one that contains both an
    FR-NNN identifier and an AC-NNN identifier.  Returns one aggregate finding if no
    such co-reference line exists.

    Canon Fit Criterion / MAQA Traceability Level-2: every AC must explicitly reference
    the FR it validates so coverage completeness can be checked mechanically.
    """
    p = catalog.get("SPEC-AC-NO-FR-LINK")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    # Guard: both identifier types must appear somewhere in the spec.
    has_fr = any(not fenced[i] and _FR_ID_RE.search(ln) for i, ln in enumerate(lines))
    has_ac = any(not fenced[i] and _AC_NNN_RE.search(ln) for i, ln in enumerate(lines))
    if not (has_fr and has_ac):
        return []
    # Check: is there any non-fenced line containing both an FR-NNN and an AC-NNN?
    for i, ln in enumerate(lines):
        if fenced[i]:
            continue
        if _FR_ID_RE.search(ln) and _AC_NNN_RE.search(ln):
            return []  # co-reference found → silent
    return [
        _from_pitfall(
            p,
            art.path,
            "SPEC-AC-NO-FR-LINK: spec defines both FR-NNN and AC-NNN identifiers but no line "
            "co-references both; add explicit FR↔AC links (e.g. 'AC-001 [FR-001]: …').",
        )
    ]


def _xref_fr_no_ac(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """FR-NNN identifiers in spec with no AC-NNN line co-referencing them (XREF-FR-NO-AC).

    Guard: both FR-NNN and AC-NNN must appear on non-fenced, non-heading spec lines.
    For each FR-NNN that no AC-NNN-bearing line also mentions, emits one finding at the
    FR's first definition line.

    ISO/IEC/IEEE 29148:2018 §5.2.8 bidirectional traceability / Canon Volere Fit Criterion.
    """
    p = catalog.get("XREF-FR-NO-AC")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)

    # Collect FR-NNN IDs from non-fenced, non-heading lines; record first occurrence lineno.
    fr_lines: dict[str, int] = {}  # normalised "FR-NNN" → 1-based line number
    has_ac = False
    for lineno, (ln, in_fence) in enumerate(zip(lines, fenced), start=1):
        if in_fence or ln.lstrip().startswith("#"):
            continue
        for m in _FR_ID_CAPTURE_RE.finditer(ln):
            key = m.group(1).upper()
            if key not in fr_lines:
                fr_lines[key] = lineno
        if _AC_NNN_RE.search(ln):
            has_ac = True

    # Guard: both identifier types must exist.
    if not fr_lines or not has_ac:
        return []

    # Collect which FR-NNNs are co-referenced on AC-NNN-bearing lines.
    referenced: set[str] = set()
    for ln, in_fence in zip(lines, fenced):
        if in_fence or ln.lstrip().startswith("#"):
            continue
        if not _AC_NNN_RE.search(ln):
            continue
        for m in _FR_ID_CAPTURE_RE.finditer(ln):
            referenced.add(m.group(1).upper())

    # Emit one finding per orphaned FR-NNN, ordered numerically.
    out: list[Finding] = []
    for fr_id in sorted(fr_lines, key=lambda x: int(x.split("-")[1])):
        if fr_id not in referenced:
            out.append(
                _from_pitfall(
                    p,
                    art.path,
                    f"XREF-FR-NO-AC: {fr_id} has no AC-NNN line that co-references it; "
                    "add 'AC-NNN [FR-NNN]: …' or tag an existing AC line with the FR identifier.",
                    line=fr_lines[fr_id],
                )
            )
    return out


def _spec_fr_no_story(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """FR-/NFR- lines in spec outside any US-NNN section with no [US#] link (SPEC-FR-NO-STORY).

    Guard: only fires when the spec has ≥1 section heading whose title begins with
    'US-NNN' (e.g. '## US-001', '### US-001: Login').  Specs that organise stories
    under 'User Story N' headings (the common Spec-Kit format) are not subject to this
    check — it targets the US-NNN-headed layout where every FR is expected to live
    inside its parent US section or carry an explicit '[US#]' cross-reference tag.
    """
    p = catalog.get("SPEC-FR-NO-STORY")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard: at least one US-NNN section heading must exist.
    us_sections = [s for s in art.sections if _US_NNN_TITLE_RE.match(s.title)]
    if not us_sections:
        return []
    # Build the set of 0-indexed line numbers that are inside a US-NNN section.
    # Each US-NNN section spans from its heading line up to (but not including)
    # the line of the next heading at the same or lower depth.
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    us_lines: set[int] = set()
    for idx, s in enumerate(art.sections):
        if not _US_NNN_TITLE_RE.match(s.title):
            continue
        start = s.line - 1  # 0-indexed heading line
        # End is the next sibling/ancestor heading line, or EOF.
        end = len(lines)
        for following in art.sections[idx + 1:]:
            if following.level <= s.level:
                end = following.line - 1  # 0-indexed
                break
        for i in range(start, end):
            us_lines.add(i)
    # Collect FR-/NFR- lines that are outside all US-NNN sections and have no [US#] tag.
    orphans: list[int] = []
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        if not _FR_NFR_LINE_RE.search(line):
            continue
        if i in us_lines:
            continue
        if _US_TAG_RE.search(line):
            continue
        orphans.append(i + 1)  # 1-indexed
    if not orphans:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"SPEC-FR-NO-STORY: {len(orphans)} FR-/NFR- line(s) sit outside any US-NNN section "
            f"with no [US#] link — unowned requirement(s).",
            line=orphans[0],
        )
    ]


def _spec_us_no_ac(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """US-NNN section with no AC-NNN acceptance-criteria lines in its span (SPEC-US-NO-AC).

    Guard: spec must have ≥1 section heading whose title begins with 'US-NNN'.
    For each US-NNN section compute its span (heading to next sibling/ancestor heading)
    and scan for _AC_NNN_RE.  Aggregate finding for all stories missing AC lines.
    """
    p = catalog.get("SPEC-US-NO-AC")
    if p is None or not p.applies_to(art.type):
        return []
    us_sections = [s for s in art.sections if _US_NNN_TITLE_RE.match(s.title)]
    if not us_sections:
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    missing_ac: list[str] = []
    for idx, s in enumerate(art.sections):
        if not _US_NNN_TITLE_RE.match(s.title):
            continue
        start = s.line - 1  # 0-indexed heading line
        end = len(lines)
        for following in art.sections[idx + 1:]:
            if following.level <= s.level:
                end = following.line - 1
                break
        has_ac = any(
            not fenced[i] and _AC_NNN_RE.search(lines[i])
            for i in range(start, end)
        )
        if not has_ac:
            missing_ac.append(s.title.strip())
    if not missing_ac:
        return []
    examples = ", ".join(f"'{t}'" for t in missing_ac[:3])
    suffix = f" (+{len(missing_ac) - 3} more)" if len(missing_ac) > 3 else ""
    noun = "story" if len(missing_ac) == 1 else "stories"
    return [_from_pitfall(
        p, art.path,
        f"SPEC-US-NO-AC: {len(missing_ac)} user {noun} lack any AC-NNN "
        f"acceptance-criteria line: {examples}{suffix}.",
    )]


# SPEC-MAQA-AC-CONDITIONAL: conditional or non-normative modal language in Gherkin Then clauses.
# Explicit conditionals: if, unless, depending, provided that, in the event.
_THEN_CONDITIONAL_RE = re.compile(
    r"\b(?:if|unless|depending|provided\s+that|in\s+the\s+event)\b",
    re.IGNORECASE,
)
# Non-normative modals that make the step optional rather than mandatory.
_THEN_OPTIONAL_MODAL_RE = re.compile(r"\b(?:should|may|might|could)\b", re.IGNORECASE)


def _spec_maqa_ac_conditional(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Then clause with conditional or non-normative modal language (SPEC-MAQA-AC-CONDITIONAL).

    MAQA binary-verifiability rule: every Then step must be an unconditional, binary
    assertion.  Conditional language (if/unless/depending) makes the outcome
    context-dependent; non-normative modals (should/may/might/could) make it optional.
    Both make the step impossible to evaluate as a deterministic pass/fail test.

    Guard: only fires in formal-Gherkin mode — at least one Given line-leader AND one
    When line-leader must each start their own line.  Prose ACs are not checked.
    """
    p = catalog.get("SPEC-MAQA-AC-CONDITIONAL")
    if p is None or not p.applies_to(art.type):
        return []
    raw = art.raw
    # Require formal Gherkin mode: both a Given and a When line-leader present.
    if not (_GHERKIN_GIVEN_RE.search(raw) and _GHERKIN_WHEN_RE.search(raw)):
        return []
    lines = raw.splitlines()
    fenced = _fence_mask(lines)
    hits: list[int] = []
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        if not _GHERKIN_THEN_RE.match(line):
            continue
        if _THEN_CONDITIONAL_RE.search(line) or _THEN_OPTIONAL_MODAL_RE.search(line):
            hits.append(i + 1)  # 1-indexed
    if not hits:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"SPEC-MAQA-AC-CONDITIONAL: {len(hits)} Then clause(s) use conditional or non-normative "
            "modal language (if/unless/depending/should/may/might/could); replace with a binary, "
            "unconditional assertion.",
            line=hits[0],
        )
    ]


# SPEC-GHERKIN-MISSING-GIVEN: When step without a preceding Given in the same scenario block.
_SCENARIO_HEADING_RE = re.compile(r"^\s*(?:#+\s*)?scenario(?:\s+outline)?\b", re.IGNORECASE)


def _spec_gherkin_missing_given(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """When step without a preceding Given in the same scenario block (SPEC-GHERKIN-MISSING-GIVEN).

    MAQA completeness rule: every Gherkin scenario must declare its initial state (Given)
    before the action (When). A When without Given leaves the precondition undefined,
    making the test non-reproducible across environments.

    Guard: formal-Gherkin mode — at least one When line-leader AND one Then line-leader
    present in the document.  Prose ACs without a When/Then structure are skipped.
    Block boundaries are: a Scenario:/Scenario Outline: heading, or 2+ consecutive blank
    lines before another When.
    """
    p = catalog.get("SPEC-GHERKIN-MISSING-GIVEN")
    if p is None or not p.applies_to(art.type):
        return []
    raw = art.raw
    # Require formal Gherkin mode: a When line-leader AND a Then line-leader present.
    if not (_GHERKIN_WHEN_RE.search(raw) and _GHERKIN_THEN_RE.search(raw)):
        return []
    lines = raw.splitlines()
    fenced = _fence_mask(lines)

    hits: list[int] = []
    in_block_given = False  # whether a Given appeared since the last block reset
    blank_streak = 0

    for i, line in enumerate(lines):
        if fenced[i]:
            blank_streak = 0
            continue
        stripped = line.strip()

        if not stripped:
            blank_streak += 1
            if blank_streak >= 2:
                # Two or more consecutive blank lines reset the scenario block.
                in_block_given = False
            continue
        blank_streak = 0

        # Scenario:/Scenario Outline: heading resets the block.
        if _SCENARIO_HEADING_RE.match(line):
            in_block_given = False
            continue

        # Given line-leader: mark that the current block has a Given.
        if _GHERKIN_GIVEN_RE.match(line):
            in_block_given = True
            continue

        # When line-leader without a preceding Given in this block → fire.
        if _GHERKIN_WHEN_RE.match(line) and not in_block_given:
            hits.append(i + 1)  # 1-indexed

    if not hits:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"SPEC-GHERKIN-MISSING-GIVEN: {len(hits)} When step(s) without a preceding Given "
            "in the same scenario block; add a Given step to declare the system's initial state.",
            line=hits[0],
        )
    ]


# SPEC-GHERKIN-MULTIPLE-WHEN: Gherkin scenario with 2+ When line-leaders in one block.


def _spec_gherkin_multiple_when(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Gherkin scenario with 2+ When steps in the same block (SPEC-GHERKIN-MULTIPLE-WHEN).

    MAQA precision rule: each Gherkin scenario must exercise exactly one action (When step).
    Multiple When steps in a single block indicate a compound action that makes failure
    isolation impossible — when the scenario fails, it is unclear which When caused it.

    Guard: formal-Gherkin mode — at least one When line-leader AND at least one Then
    line-leader present anywhere in the document.
    Block boundaries: a Scenario:/Scenario Outline: heading, or 2+ consecutive blank lines.
    Within each block, count When line-leaders; if count >= 2, fire one aggregate finding
    anchored at the first offending second-When line.
    """
    p = catalog.get("SPEC-GHERKIN-MULTIPLE-WHEN")
    if p is None or not p.applies_to(art.type):
        return []
    raw = art.raw
    # Require formal Gherkin mode: a When line-leader AND a Then line-leader present.
    if not (_GHERKIN_WHEN_RE.search(raw) and _GHERKIN_THEN_RE.search(raw)):
        return []
    lines = raw.splitlines()
    fenced = _fence_mask(lines)

    hits: list[int] = []  # 1-indexed line numbers of offending second-When per block
    when_count_in_block = 0
    blank_streak = 0
    fired_this_block = False  # only fire once per block

    for i, line in enumerate(lines):
        if fenced[i]:
            blank_streak = 0
            continue
        stripped = line.strip()

        if not stripped:
            blank_streak += 1
            if blank_streak >= 2:
                # Two or more consecutive blank lines reset the scenario block.
                when_count_in_block = 0
                fired_this_block = False
            continue
        blank_streak = 0

        # Scenario:/Scenario Outline: heading resets the block.
        if _SCENARIO_HEADING_RE.match(line):
            when_count_in_block = 0
            fired_this_block = False
            continue

        # When line-leader: increment counter; fire if this is the second+ in the block.
        if _GHERKIN_WHEN_RE.match(line):
            when_count_in_block += 1
            if when_count_in_block >= 2 and not fired_this_block:
                hits.append(i + 1)  # 1-indexed
                fired_this_block = True

    if not hits:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"SPEC-GHERKIN-MULTIPLE-WHEN: {len(hits)} scenario block(s) contain 2+ When steps; "
            "split each compound scenario into separate single-action scenarios.",
            line=hits[0],
        )
    ]


# SPEC-GHERKIN-UI-COUPLED: Given/When/Then steps that name UI mechanics.
_GHERKIN_STEP_RE = re.compile(r"^\s*[-*+]?\s*(?:given|when|then|and|but)\b(.*)$", re.IGNORECASE)
_GHERKIN_UI_RE = re.compile(
    r"\b(?:click(?:s|ed|ing)?|double.?click(?:s|ed)?|tap(?:s|ped|ping)?|"
    r"press(?:es|ed|ing)?\s+(?:the\s+)?(?:\w+\s+)?(?:button|key)|"
    r"(?:text\s*(?:field|box)|input\s+field|drop.?down|checkbox|radio\s+button)|"
    r"xpath|css\s+selector)\b|(?<!\w)#[A-Za-z][\w-]*\s+(?:field|element|button)\b",
    re.IGNORECASE,
)
_QUOTED_RE = re.compile(r'"[^"]*"|\'[^\']*\'')


def _spec_gherkin_ui_coupled(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Gherkin step names UI mechanics (SPEC-GHERKIN-UI-COUPLED)."""
    p = catalog.get("SPEC-GHERKIN-UI-COUPLED")
    if p is None or not p.applies_to(art.type):
        return []
    raw = art.raw
    if not (_GHERKIN_WHEN_RE.search(raw) and _GHERKIN_THEN_RE.search(raw)):
        return []
    lines = raw.splitlines()
    fenced = _fence_mask(lines)
    hits: list[int] = []
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        m = _GHERKIN_STEP_RE.match(line)
        if not m:
            continue
        body = _QUOTED_RE.sub('""', m.group(1))
        if _GHERKIN_UI_RE.search(body):
            hits.append(i + 1)
    if not hits:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"SPEC-GHERKIN-UI-COUPLED: {len(hits)} Gherkin step(s) describe UI mechanics "
            "(click/tap/button/field); rewrite declaratively in business terms.",
            line=hits[0],
        )
    ]


# SPEC-GHERKIN-SCENARIO-OUTLINE-NO-EXAMPLES: Scenario Outline block missing Examples table.
_SCENARIO_OUTLINE_RE = re.compile(
    r"^\s*(?:#+\s*)?scenario\s+(?:outline|template)\b", re.IGNORECASE
)
_GHERKIN_EXAMPLES_RE = re.compile(
    r"^\s*(?:examples?|scenarios?)\s*:", re.IGNORECASE
)


def _spec_gherkin_scenario_outline_no_examples(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Scenario Outline block with no Examples table (SPEC-GHERKIN-SCENARIO-OUTLINE-NO-EXAMPLES).

    Gherkin Reference §3.3: a Scenario Outline / Scenario Template block MUST be followed
    by an Examples: (or Scenarios:) table with at least one data row.  Without it the
    parameterised scenario is never instantiated — no test runs — so all requirement
    coverage attributed to the outline is illusory.

    Guard: formal-Gherkin mode — at least one When line-leader AND at least one Then
    line-leader present in the document.
    Block boundaries: a new Scenario/Scenario Outline heading, or 2+ consecutive blank lines.
    """
    p = catalog.get("SPEC-GHERKIN-SCENARIO-OUTLINE-NO-EXAMPLES")
    if p is None or not p.applies_to(art.type):
        return []
    raw = art.raw
    # Require formal Gherkin mode: a When line-leader AND a Then line-leader present.
    if not (_GHERKIN_WHEN_RE.search(raw) and _GHERKIN_THEN_RE.search(raw)):
        return []
    lines = raw.splitlines()
    fenced = _fence_mask(lines)

    hits: list[int] = []  # 1-indexed line numbers of offending Scenario Outline headings
    in_outline = False     # tracking a Scenario Outline block?
    outline_line: int = 0  # 1-indexed line number of the active Scenario Outline heading
    has_examples = False   # Examples: appeared in the current outline block?
    blank_streak = 0

    def _close_block() -> None:
        nonlocal in_outline, has_examples, outline_line
        if in_outline and not has_examples:
            hits.append(outline_line)
        in_outline = False
        has_examples = False
        outline_line = 0

    for i, line in enumerate(lines):
        if fenced[i]:
            blank_streak = 0
            continue
        stripped = line.strip()

        if not stripped:
            blank_streak += 1
            if blank_streak >= 2:
                _close_block()
            continue
        blank_streak = 0

        # Scenario Outline: / Scenario Template: — close current block, start a new outline.
        if _SCENARIO_OUTLINE_RE.match(line):
            _close_block()
            in_outline = True
            has_examples = False
            outline_line = i + 1  # 1-indexed
            continue

        # Plain Scenario: heading (not outline) — just close the current block.
        if _SCENARIO_HEADING_RE.match(line):
            _close_block()
            continue

        # Examples: / Scenarios: header inside an outline block satisfies the requirement.
        if in_outline and _GHERKIN_EXAMPLES_RE.match(line):
            has_examples = True

    # Close any block still open at end-of-file.
    _close_block()

    if not hits:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"SPEC-GHERKIN-SCENARIO-OUTLINE-NO-EXAMPLES: {len(hits)} Scenario Outline block(s) "
            "have no Examples table; add an 'Examples:' section with at least one data row so "
            "the scenario is actually instantiated and executed.",
            line=hits[0],
        )
    ]


# SPEC-GHERKIN-NO-THEN: Gherkin scenario block with When step but no Then assertion.

def _spec_gherkin_no_then(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Scenario block with at least one When step but zero Then steps (SPEC-GHERKIN-NO-THEN).

    Gherkin Reference §3: every Scenario must end with a Then step that asserts the
    observable outcome of the When action.  A When-only scenario can never produce a
    pass/fail assertion — it is a non-verifiable test.

    Guard: formal-Gherkin mode — at least one When line-leader AND at least one Then
    line-leader present anywhere in the document (ensures we do not fire on prose-only
    or non-Gherkin specs).  Per-block check: if a block has ≥1 When but zero Then, fire.

    Block boundaries: a new Scenario:/Scenario Outline: heading, or 2+ consecutive blank
    lines.  Fenced-code-block lines are excluded via _fence_mask().
    Applies to spec artifacts only.
    """
    p = catalog.get("SPEC-GHERKIN-NO-THEN")
    if p is None or not p.applies_to(art.type):
        return []
    raw = art.raw
    # Require formal-Gherkin mode: both When and Then line-leaders exist somewhere.
    if not (_GHERKIN_WHEN_RE.search(raw) and _GHERKIN_THEN_RE.search(raw)):
        return []
    lines = raw.splitlines()
    fenced = _fence_mask(lines)

    hits: list[int] = []  # 1-indexed line numbers of first When in offending blocks
    block_when_line: int = 0   # 1-indexed line of first When in current block (0 = none seen)
    block_has_then: bool = False  # has a Then appeared in current block?
    blank_streak: int = 0

    def _close_block() -> None:
        nonlocal block_when_line, block_has_then
        if block_when_line and not block_has_then:
            hits.append(block_when_line)
        block_when_line = 0
        block_has_then = False

    for i, line in enumerate(lines):
        if fenced[i]:
            blank_streak = 0
            continue
        stripped = line.strip()

        if not stripped:
            blank_streak += 1
            if blank_streak >= 2:
                _close_block()
            continue
        blank_streak = 0

        # Any Scenario: / Scenario Outline: heading resets the block.
        if _SCENARIO_HEADING_RE.match(line) or _SCENARIO_OUTLINE_RE.match(line):
            _close_block()
            continue

        # When line-leader: record first occurrence in this block.
        if _GHERKIN_WHEN_RE.match(line):
            if block_when_line == 0:
                block_when_line = i + 1  # 1-indexed

        # Then line-leader: mark block satisfied.
        if _GHERKIN_THEN_RE.match(line):
            block_has_then = True

    # Close any block still open at end-of-file.
    _close_block()

    if not hits:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"SPEC-GHERKIN-NO-THEN: {len(hits)} Gherkin scenario block(s) have a When step "
            "but no Then assertion; add a Then step to each block to state the observable "
            "expected outcome so the scenario can produce a pass/fail result.",
            line=hits[0],
        )
    ]


# ---------------------------------------------------------------------------
# SPEC-GHERKIN-DUPLICATE-SCENARIO
# Two or more Gherkin Scenario blocks in the same spec share an identical title.
# ---------------------------------------------------------------------------

# Matches the Scenario: / Scenario Outline: / Scenario Template: heading prefix.
# Strips optional leading #-header markers, list bullets, and whitespace.
_SCENARIO_TITLE_RE = re.compile(
    r"^\s*(?:#+\s*|[-*+]\s*)?scenario(?:\s+(?:outline|template))?\s*:\s*(.*)",
    re.IGNORECASE,
)


def _spec_gherkin_duplicate_scenario(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Two or more Gherkin scenarios share an identical title (SPEC-GHERKIN-DUPLICATE-SCENARIO).

    Duplicate scenario titles violate ISO 29148 §5.2.6 unique-identification, MAQA
    test-artefact uniqueness, and QVscribe Level-1 Clarity.  Concrete harms: (1) test
    runners report both under the same name — you cannot tell which failed; (2) a
    developer who searches by name stops at the first hit and misses the second;
    (3) traceability matrices that key on scenario names produce ambiguous rows.

    Guard: formal-Gherkin mode — a When line-leader AND a Then line-leader are both
    present in the document.
    Detection: collect Scenario:/Scenario Outline:/Scenario Template: titles from
    non-fenced lines; normalise interior whitespace; case-sensitive comparison.
    Fire one aggregate finding anchored at the second occurrence of the first
    duplicate pair found.
    Applies to spec artifacts only.
    """
    p = catalog.get("SPEC-GHERKIN-DUPLICATE-SCENARIO")
    if p is None or not p.applies_to(art.type):
        return []
    raw = art.raw
    # Require formal-Gherkin mode: both When and Then line-leaders present.
    if not (_GHERKIN_WHEN_RE.search(raw) and _GHERKIN_THEN_RE.search(raw)):
        return []
    lines = raw.splitlines()
    fenced = _fence_mask(lines)

    seen: dict[str, int] = {}   # title → 1-indexed line of first occurrence
    dup_pairs: list[tuple[int, str]] = []  # (1-indexed duplicate line, title)

    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        m = _SCENARIO_TITLE_RE.match(line)
        if m:
            # Normalise: collapse interior whitespace, strip edges.
            title = " ".join(m.group(1).split())
            if not title:
                continue
            lineno = i + 1  # 1-indexed
            if title in seen:
                dup_pairs.append((lineno, title))
            else:
                seen[title] = lineno

    if not dup_pairs:
        return []
    first_dup_line, first_dup_title = dup_pairs[0]
    return [
        _from_pitfall(
            p,
            art.path,
            f"SPEC-GHERKIN-DUPLICATE-SCENARIO: {len(dup_pairs)} duplicate scenario "
            f"title(s) found; first duplicate is '{first_dup_title}' (second occurrence "
            "at this line). Give each Gherkin scenario a unique, descriptive title.",
            line=first_dup_line,
        )
    ]


# SPEC-GHERKIN-SCENARIO-UNNAMED: Gherkin Scenario block with no title after the colon.
# ---------------------------------------------------------------------------


def _spec_gherkin_scenario_unnamed(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Gherkin Scenario/Outline/Template block with no title (SPEC-GHERKIN-SCENARIO-UNNAMED).

    Cucumber BDD specification requires every scenario to carry a descriptive name.
    Test runners (JUnit, Allure, Cucumber HTML) index results by scenario title; an
    unnamed scenario appears as an anonymous entry in all reports, making failures
    unidentifiable and traceability matrices ambiguous.  The existing
    SPEC-GHERKIN-DUPLICATE-SCENARIO explicitly skips empty titles, so unnamed scenarios
    are invisible to all existing checks.

    Guard: formal-Gherkin mode — a When line-leader AND a Then line-leader present.
    Detection: non-fenced Scenario:/Scenario Outline:/Scenario Template: line whose
    captured title group (after the colon) is empty.
    One aggregate finding at the first offending line.
    Applies to spec artifacts only.
    """
    p = catalog.get("SPEC-GHERKIN-SCENARIO-UNNAMED")
    if p is None or not p.applies_to(art.type):
        return []
    raw = art.raw
    # Require formal-Gherkin mode: both When and Then line-leaders present.
    if not (_GHERKIN_WHEN_RE.search(raw) and _GHERKIN_THEN_RE.search(raw)):
        return []
    lines = raw.splitlines()
    fenced = _fence_mask(lines)

    hits: list[int] = []
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        m = _SCENARIO_TITLE_RE.match(line)
        if m and not m.group(1).strip():
            hits.append(i + 1)

    if not hits:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"SPEC-GHERKIN-SCENARIO-UNNAMED: {len(hits)} Scenario block(s) have no title "
            "after the colon. Give each Gherkin scenario a unique, descriptive title so test "
            "reports and traceability matrices remain identifiable.",
            line=hits[0],
        )
    ]


# SPEC-GHERKIN-NO-ERROR-SCENARIO: Gherkin suite with ≥2 scenarios but no error/failure path.
_GHERKIN_ERROR_VOCAB_RE = re.compile(
    r"""
    \b(?:
        error
        | fail(?:ure|s|ed)?
        | invalid
        | exception
        | not\s+found
        | unauthori[sz]ed
        | forbidden
        | reject(?:ed|s)?
        | timeout
        | expired
        | denied
        | unavailable
        | unknown
    )\b
    | \b[45]\d{2}\b          # HTTP 4xx / 5xx status codes
    """,
    re.VERBOSE | re.IGNORECASE,
)


def _spec_gherkin_no_error_scenario(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Gherkin scenario suite covers no error or failure path (SPEC-GHERKIN-NO-ERROR-SCENARIO).

    Guard: (1) formal-Gherkin mode (both When and Then line-leaders exist in the doc);
           (2) ≥2 Scenario/Scenario Outline/Scenario Template heading lines present.
    Detection: scan non-fenced scenario-title lines and non-fenced Then-clause lines for
    error-vocabulary.  If none match, fire one aggregate finding at line 1.
    Sources: MAQA completeness, Canon Volere §5 exception fit criteria,
             ISO/IEC/IEEE 29148:2018 §5.2.5(d) — 'exception behaviors are defined'.
    Applies to spec artifacts only.
    """
    p = catalog.get("SPEC-GHERKIN-NO-ERROR-SCENARIO")
    if p is None or not p.applies_to(art.type):
        return []
    raw = art.raw
    # Formal-Gherkin guard: both When and Then must exist.
    if not (_GHERKIN_WHEN_RE.search(raw) and _GHERKIN_THEN_RE.search(raw)):
        return []
    lines = raw.splitlines()
    fenced = _fence_mask(lines)

    # Count scenario headings and collect their titles + Then lines for error scan.
    scenario_count = 0
    has_error_vocab = False

    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        stripped = _INLINE_CODE_RE.sub("", line)
        # Scenario title lines
        if _SCENARIO_TITLE_RE.match(line):
            scenario_count += 1
            if _GHERKIN_ERROR_VOCAB_RE.search(stripped):
                has_error_vocab = True
        # Then-clause lines
        elif _GHERKIN_THEN_RE.match(line):
            if _GHERKIN_ERROR_VOCAB_RE.search(stripped):
                has_error_vocab = True

    # Need ≥2 scenarios before we require negative coverage.
    if scenario_count < 2:
        return []
    if has_error_vocab:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            "SPEC-GHERKIN-NO-ERROR-SCENARIO: spec has "
            f"{scenario_count} Gherkin scenario(s) but none covers an error or failure "
            "path. Add at least one scenario that tests an invalid input, unauthorised "
            "access, or system error condition.",
            line=1,
        )
    ]


# SPEC-GHERKIN-BACKGROUND-MISUSED: Background block contains When or Then steps.
_BACKGROUND_HEADING_RE = re.compile(r"^\s*(?:#+\s*)?background\s*:", re.IGNORECASE)
_SCENARIO_HEADING_FULL_RE = re.compile(
    r"^\s*(?:#+\s*)?scenario(?:\s+(?:outline|template))?\s*:",
    re.IGNORECASE,
)
_GHERKIN_WHEN_OR_THEN_RE = re.compile(
    r"^\s*[-*+]?\s*(?:when|then)\b", re.IGNORECASE
)


def _spec_gherkin_background_misused(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Gherkin Background block contains When or Then steps (SPEC-GHERKIN-BACKGROUND-MISUSED).

    Gherkin spec: Background may only contain Given steps. A When step in Background
    replays an action before every scenario (coupling tests); a Then step asserts before
    any action, which is semantically incoherent. Guard: at least one Background: heading
    (non-fenced) AND formal-Gherkin mode (When + Then both present in doc).
    """
    p = catalog.get("SPEC-GHERKIN-BACKGROUND-MISUSED")
    if p is None or not p.applies_to(art.type):
        return []
    raw = art.raw
    lines = raw.splitlines()
    fenced = _fence_mask(lines)

    # Quick pre-check: need a Background: heading at all.
    has_background = any(
        not fenced[i] and _BACKGROUND_HEADING_RE.match(line)
        for i, line in enumerate(lines)
    )
    if not has_background:
        return []
    # Formal-Gherkin guard: When and Then must both exist somewhere in doc.
    if not (_GHERKIN_WHEN_RE.search(raw) and _GHERKIN_THEN_RE.search(raw)):
        return []

    in_background = False
    blank_streak = 0
    first_hit: int | None = None

    for i, line in enumerate(lines):
        if fenced[i]:
            blank_streak = 0
            continue
        stripped = line.strip()
        if not stripped:
            blank_streak += 1
            if blank_streak >= 2 and in_background:
                in_background = False
            continue
        blank_streak = 0

        if _BACKGROUND_HEADING_RE.match(line):
            in_background = True
            continue

        # A Scenario heading ends the background block.
        if _SCENARIO_HEADING_FULL_RE.match(line):
            in_background = False
            continue

        if in_background and _GHERKIN_WHEN_OR_THEN_RE.match(line):
            if first_hit is None:
                first_hit = i + 1  # 1-indexed

    if first_hit is None:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            "SPEC-GHERKIN-BACKGROUND-MISUSED: Background block contains When or Then "
            "step(s); Background may only hold Given (precondition) steps. Move action "
            "and assertion steps into individual Scenario blocks.",
            line=first_hit,
        )
    ]


# SPEC-QVSCRIBE-AND-OR: "and/or" ambiguous conjunction on requirement-bearing lines.
_AND_OR_RE = re.compile(r"\band/or\b", re.IGNORECASE)


def _spec_qvscribe_and_or(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """'and/or' ambiguous conjunction on requirement-bearing lines (SPEC-QVSCRIBE-AND-OR).

    QVscribe Level-1 Clarity defect and ISO 29148 §5.2.5(a) 'unambiguous' characteristic.
    'and/or' is inherently ambiguous — readers cannot determine whether both must be
    satisfied (AND), either suffices (inclusive OR), or exactly one applies (exclusive OR).
    Check is scoped to requirement-bearing lines only via _requirement_mask() to avoid
    false positives in prose paragraphs; fenced code blocks are always excluded.
    """
    p = catalog.get("SPEC-QVSCRIBE-AND-OR")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _requirement_mask(art, lines)
    first_line: int | None = None
    count = 0
    for i, line in enumerate(lines):
        if fenced[i] or not req_mask[i]:
            continue
        if _AND_OR_RE.search(line):
            count += 1
            if first_line is None:
                first_line = i + 1  # 1-indexed
    if count == 0:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"SPEC-QVSCRIBE-AND-OR: {count} requirement line(s) use ambiguous 'and/or' conjunction; "
            "replace with 'and' or 'or' depending on intent.",
            line=first_line,
        )
    ]


# SPEC-QVSCRIBE-SHALL-BE-ABLE-TO: "shall be able to" dilutes mandatory obligation to a latent capability.
_SHALL_BE_ABLE_TO_RE = re.compile(r"\bshall\s+be\s+able\s+to\b", re.IGNORECASE)


def _spec_qvscribe_shall_be_able_to(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """'shall be able to' capability phrasing dilutes mandatory obligation (SPEC-QVSCRIBE-SHALL-BE-ABLE-TO).

    QVscribe's Level-1 Capability/Optionality defect: 'shall' mandates that an action
    *occurs*; 'shall be able to' only mandates that the *capability exists* — a system
    could pass acceptance if the capability is wired up but never exercised. IBM RQA
    enforceability check and ISO/IEC/IEEE 29148:2018 §5.2.5(i) 'verifiable' both require
    the requirement to state what the system *does*, not merely what it *can do*.
    Check is scoped to requirement-bearing lines via _requirement_mask(); fenced blocks
    are always excluded.
    """
    p = catalog.get("SPEC-QVSCRIBE-SHALL-BE-ABLE-TO")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _requirement_mask(art, lines)
    first_line: int | None = None
    count = 0
    for i, line in enumerate(lines):
        if fenced[i] or not req_mask[i]:
            continue
        if _SHALL_BE_ABLE_TO_RE.search(line):
            count += 1
            if first_line is None:
                first_line = i + 1  # 1-indexed
    if count == 0:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"SPEC-QVSCRIBE-SHALL-BE-ABLE-TO: {count} requirement line(s) use 'shall be able to', "
            "diluting a mandatory obligation to a latent capability; "
            "replace with 'shall <verb>' to state what the system does, not what it can do.",
            line=first_line,
        )
    ]


# SPEC-QVSCRIBE-CAPABILITY-HEDGE: 'shall be capable of' / 'shall be allowed to' /
# 'shall be permitted to' / 'shall be designed to' / 'shall be intended to' /
# 'shall be expected to' — all dilute mandatory obligation to capability/design intent.
# Companion to SPEC-QVSCRIBE-SHALL-BE-ABLE-TO, covering the broader family of hedging forms.
_CAPABILITY_HEDGE_RE = re.compile(
    r"""(?:
        \bshall\s+be\s+capable\s+of\b
        | \bshall\s+be\s+allowed\s+to\b
        | \bshall\s+be\s+permitted\s+to\b
        | \bshall\s+be\s+designed\s+to\b
        | \bshall\s+be\s+intended\s+to\b
        | \bshall\s+be\s+expected\s+to\b
    )""",
    re.IGNORECASE | re.VERBOSE,
)


def _spec_qvscribe_capability_hedge(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Capability-hedging phrases that dilute mandatory obligation (SPEC-QVSCRIBE-CAPABILITY-HEDGE).

    'shall be capable of / allowed to / permitted to / designed to / intended to /
    expected to' all convert a direct mandatory behaviour into a latent capability or
    design intent. QVscribe Level-1 Capability/Optionality defect (QV-103 extension);
    IBM RQA Obligation Level; ISO 29148 §5.2.5(i) verifiable.

    Scoped via _requirement_mask() / _fence_mask(); spec-only; one aggregate finding
    at the first offending line.  Does not overlap with SPEC-QVSCRIBE-SHALL-BE-ABLE-TO
    ('shall be able to') — each check covers a distinct set of phrases.
    """
    p = catalog.get("SPEC-QVSCRIBE-CAPABILITY-HEDGE")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _requirement_mask(art, lines)
    first_line: int | None = None
    count = 0
    for i, line in enumerate(lines):
        if fenced[i] or not req_mask[i]:
            continue
        if _CAPABILITY_HEDGE_RE.search(line):
            count += 1
            if first_line is None:
                first_line = i + 1  # 1-indexed
    if count == 0:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"SPEC-QVSCRIBE-CAPABILITY-HEDGE: {count} requirement line(s) use a capability-hedging "
            "phrase ('shall be capable of', 'shall be allowed to', 'shall be permitted to', "
            "'shall be designed to', 'shall be intended to', or 'shall be expected to'), "
            "diluting a mandatory obligation to a latent capability or design intent; "
            "replace with 'shall <verb>' to state the observable, verifiable behaviour directly.",
            line=first_line,
        )
    ]


# SPEC-QVSCRIBE-TEMPORAL-UNBOUNDED: temporal universals in requirement lines.
# QVscribe Continuance defect: 'always'/'never'/'at all times'/'continuously' on a normative
# line cannot be verified by any finite test suite (ISO 29148 §5.2.5(i) verifiability).
_TEMPORAL_UNIVERSAL_RE = re.compile(
    r"""(?:
        \balways\b
        | \bnever\b
        | \bat\s+all\s+times?\b
        | \bcontinuously\b
        | \bat\s+every\b
        | \bat\s+no\s+time\b
        | \binvariably\b
        | \bperpetually\b
        | \bwithout\s+exception\b
    )""",
    re.IGNORECASE | re.VERBOSE,
)


def _spec_qvscribe_temporal_unbounded(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Temporal universal in a requirement line makes it unverifiable (SPEC-QVSCRIBE-TEMPORAL-UNBOUNDED).

    QVscribe's Continuance defect class: words like 'always', 'never', 'at all times',
    'continuously' appear on requirement-bearing lines and render the requirement
    unverifiable — no finite test suite can prove a system 'always' behaves correctly.
    ISO/IEC/IEEE 29148:2018 §5.2.5(i) 'verifiable' requires each requirement to allow
    a concrete pass/fail decision; temporal universals only permit falsification.
    The correct form is a measurable threshold (uptime %, RTO, RPO) or a scoped assertion.
    Check is scoped to requirement-bearing lines via _requirement_mask(); fenced blocks
    are always excluded.
    """
    p = catalog.get("SPEC-QVSCRIBE-TEMPORAL-UNBOUNDED")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _requirement_mask(art, lines)
    first_line: int | None = None
    count = 0
    for i, line in enumerate(lines):
        if fenced[i] or not req_mask[i]:
            continue
        if _TEMPORAL_UNIVERSAL_RE.search(line):
            count += 1
            if first_line is None:
                first_line = i + 1  # 1-indexed
    if count == 0:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"SPEC-QVSCRIBE-TEMPORAL-UNBOUNDED: {count} requirement line(s) use a temporal universal "
            "('always', 'never', 'at all times', 'continuously', etc.) that cannot be verified by a "
            "finite test suite; replace with a measurable threshold (e.g. '99.9% uptime per month', "
            "'within 5 seconds', 'zero data loss on graceful shutdown').",
            line=first_line,
        )
    ]


# SPEC-QVSCRIBE-VAGUE-QUANTIFIER: indefinite quantity words in requirement-bearing lines.
_VAGUE_QUANTIFIER_RE = re.compile(
    r"\b(?:several|many|few|some|various|numerous|a\s+number\s+of|a\s+variety\s+of)\b",
    re.IGNORECASE,
)


def _spec_qvscribe_vague_quantifier(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Indefinite quantity words in SHALL/MUST requirements (SPEC-QVSCRIBE-VAGUE-QUANTIFIER).

    QVscribe Rule QV-112 classifies indefinite quantifiers as Level-1 clarity defects.
    Words like 'several', 'many', 'few', 'some', 'various', 'numerous', 'a number of',
    and 'a variety of' leave the pass/fail criterion undefined — testers cannot determine
    when the requirement is satisfied. ISO/IEC/IEEE 29148:2018 §5.2.5 requires every
    requirement to be verifiable; an indefinite quantity provides no stopping condition.
    Scoped to requirement-bearing lines via _requirement_mask(); fenced blocks excluded.
    """
    p = catalog.get("SPEC-QVSCRIBE-VAGUE-QUANTIFIER")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _requirement_mask(art, lines)
    first_line: int | None = None
    count = 0
    for i, line in enumerate(lines):
        if fenced[i] or not req_mask[i]:
            continue
        if _VAGUE_QUANTIFIER_RE.search(line):
            count += 1
            if first_line is None:
                first_line = i + 1  # 1-indexed
    if count == 0:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"SPEC-QVSCRIBE-VAGUE-QUANTIFIER: {count} requirement line(s) use an indefinite "
            "quantity word (several/many/few/some/various/numerous/a number of/a variety of); "
            "replace with a measurable threshold (e.g. 'at least 50', 'a minimum of 200').",
            line=first_line,
        )
    ]


# SPEC-QVSCRIBE-WEAKENED-EXCEPT: open-ended carve-out on requirement-bearing lines.
_WEAKENED_EXCEPT_RE = re.compile(
    r"\b(?:except(?:\s+(?:when|where|as|in\s+cases?\s+where))?|unless(?:\s+otherwise)?)\b",
    re.IGNORECASE,
)

# SPEC-EARS-TRIGGER-INVERSION: 'shall' placed before EARS trigger keyword (when/while/if/where).
# EARS syntax (Mavin et al. 2009; ISO/IEC/IEEE 29148:2018) requires the trigger to open the
# sentence: "When X, the system shall Y".  Inverted ordering "shall … when" is a structural defect.
_EARS_TRIGGER_INVERSION_RE = re.compile(
    r"\bshall\b[^.;!?\n]{1,80}\b(?:when|while|if|where)\b",
    re.IGNORECASE,
)


def _spec_qvscribe_weakened_except(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Requirement line weakened by open-ended 'except'/'unless' carve-out (SPEC-QVSCRIBE-WEAKENED-EXCEPT).

    QVscribe classifies open-ended qualifiers as a Weakness (Level-2 Completeness defect).
    Phrases like 'except when', 'except where', 'unless', 'unless otherwise' silently expand
    non-compliance scope without bounding the carve-out conditions, making the requirement
    untestable. ISO/IEC/IEEE 29148:2018 §5.2.5(b) requires every requirement to be complete.
    Scoped to requirement-bearing lines via _requirement_mask(); fenced blocks excluded.
    One aggregate finding anchored at the first offending line.
    """
    p = catalog.get("SPEC-QVSCRIBE-WEAKENED-EXCEPT")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _requirement_mask(art, lines)
    first_line: int | None = None
    count = 0
    for i, line in enumerate(lines):
        if fenced[i] or not req_mask[i]:
            continue
        if _WEAKENED_EXCEPT_RE.search(line):
            count += 1
            if first_line is None:
                first_line = i + 1  # 1-indexed
    if count == 0:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"SPEC-QVSCRIBE-WEAKENED-EXCEPT: {count} requirement line(s) contain an open-ended "
            "carve-out (except/except when/except where/unless/unless otherwise) that leaves "
            "the non-compliance boundary undefined and untestable; enumerate all exception "
            "conditions explicitly or remove the carve-out.",
            line=first_line,
        )
    ]


def _spec_ears_trigger_inversion(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Requirement line with EARS trigger keyword placed after 'shall' (SPEC-EARS-TRIGGER-INVERSION).

    EARS (Easy Approach to Requirements Syntax, Mavin et al. 2009; ISO/IEC/IEEE 29148:2018)
    places the trigger keyword (When/While/If/Where) before the normative modal (shall):
    'When X, the system shall Y'.  A common authoring error inverts this to
    'The system shall Y, when X', placing 'shall' before the trigger.  This inversion breaks
    the EARS grammar and hampers traceability tooling that relies on trigger position as a
    structural signal.
    Scoped to requirement-bearing lines via _requirement_mask(); fenced blocks excluded.
    One aggregate finding anchored at the first offending line.
    """
    p = catalog.get("SPEC-EARS-TRIGGER-INVERSION")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _requirement_mask(art, lines)
    first_line: int | None = None
    count = 0
    for i, line in enumerate(lines):
        if fenced[i] or not req_mask[i]:
            continue
        if _EARS_TRIGGER_INVERSION_RE.search(line):
            count += 1
            if first_line is None:
                first_line = i + 1  # 1-indexed
    if count == 0:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"SPEC-EARS-TRIGGER-INVERSION: {count} requirement line(s) place 'shall' before an "
            "EARS trigger keyword (when/while/if/where); move the trigger clause to the start of "
            "the sentence: 'When X, the system shall Y'.",
            line=first_line,
        )
    ]


# SPEC-QVSCRIBE-BICONDITIONAL: 'if and only if' in normative requirement lines.
# The exact phrase is a formal logic biconditional that creates two unstated test obligations
# (A→B and B→A).  Testers routinely verify only the forward direction; the reverse constraint
# is silently skipped in acceptance test suites. QVscribe Level-1 Clarity defect;
# ISO/IEC/IEEE 29148:2018 §5.2.5(a) 'unambiguous'.
_BICONDITIONAL_RE = re.compile(
    r"\bif\s+and\s+only\s+if\b",
    re.IGNORECASE,
)


def _spec_qvscribe_biconditional(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Requirement line containing biconditional 'if and only if' (SPEC-QVSCRIBE-BICONDITIONAL).

    A biconditional in a requirement creates two implicit test obligations: the forward
    implication (condition → outcome) and the reverse (outcome absent → condition absent).
    Natural-language readers typically verify only the forward direction, leaving the
    reverse obligation untested.  QVscribe classifies this as a Level-1 Clarity defect.
    ISO/IEC/IEEE 29148:2018 §5.2.5(a) requires every requirement to be unambiguous —
    interpretable in exactly one way.
    Scoped to requirement-bearing lines via _requirement_mask(); fenced blocks excluded.
    One aggregate finding anchored at the first offending line.
    """
    p = catalog.get("SPEC-QVSCRIBE-BICONDITIONAL")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _requirement_mask(art, lines)
    first_line: int | None = None
    count = 0
    for i, line in enumerate(lines):
        if fenced[i] or not req_mask[i]:
            continue
        if _BICONDITIONAL_RE.search(line):
            count += 1
            if first_line is None:
                first_line = i + 1  # 1-indexed
    if count == 0:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"SPEC-QVSCRIBE-BICONDITIONAL: {count} requirement line(s) use 'if and only if', "
            "creating two implicit test obligations (forward and reverse implication) that are "
            "not individually labeled; split into two explicit one-directional requirements "
            "with distinct identifiers so each direction can be traced to a test case.",
            line=first_line,
        )
    ]


# SPEC-QVSCRIBE-ABSOLUTE-TERM: unprovable absolute perfection claim in normative requirement.
# Pattern A — '100 %' + quality-attribute word.
_ABSOLUTE_100PCT_RE = re.compile(
    r"""
    \b100\s*%\s*
    (?:uptime|availability|reliability|accuracy|consistency|coverage|fault[\s-]?free|error[\s-]?free|complian)
    """,
    re.IGNORECASE | re.VERBOSE,
)
# Pattern B — 'zero' + failure-mode word.
_ABSOLUTE_ZERO_RE = re.compile(
    r"""
    \bzero\s+
    (?:downtime|errors?|defects?|failures?|data\s+loss|latency)
    \b
    """,
    re.IGNORECASE | re.VERBOSE,
)
# Pattern C — absolute adverb + quality term.
_ABSOLUTE_ADVERB_RE = re.compile(
    r"""
    \b(?:fully|completely|perfectly)\s+
    (?:operational|compliant|functional|consistent|reliable|available|accurate)
    \b
    """,
    re.IGNORECASE | re.VERBOSE,
)


def _spec_qvscribe_absolute_term(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Requirement line asserting absolute perfection (100%/zero/fully) (SPEC-QVSCRIBE-ABSOLUTE-TERM).

    Three distinct patterns fire this check:
      A) '100 %' adjacent to a quality-attribute word (uptime, availability, …)
      B) 'zero' adjacent to a failure-mode word (errors, defects, data loss, …)
      C) adverbs 'fully'/'completely'/'perfectly' modifying a system quality term.

    Each pattern imposes a standard no finite test suite can confirm.  QVscribe classifies
    this as a Verifiability defect.  ISO/IEC/IEEE 29148:2018 §5.2.5(i) requires requirements
    to be verifiable by finite means.
    Scoped to requirement-bearing lines via _requirement_mask(); fenced blocks excluded.
    One aggregate finding anchored at the first offending line.
    """
    p = catalog.get("SPEC-QVSCRIBE-ABSOLUTE-TERM")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _requirement_mask(art, lines)
    first_line: int | None = None
    count = 0
    for i, line in enumerate(lines):
        if fenced[i] or not req_mask[i]:
            continue
        if (
            _ABSOLUTE_100PCT_RE.search(line)
            or _ABSOLUTE_ZERO_RE.search(line)
            or _ABSOLUTE_ADVERB_RE.search(line)
        ):
            count += 1
            if first_line is None:
                first_line = i + 1  # 1-indexed
    if count == 0:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"SPEC-QVSCRIBE-ABSOLUTE-TERM: {count} requirement line(s) claim absolute perfection "
            "('100%', 'zero failures', 'fully compliant', etc.) — no finite test suite can "
            "confirm such a standard; replace with a bounded, measurable threshold "
            "(e.g. '99.95% uptime per month', 'RPO=0 for committed transactions').",
            line=first_line,
        )
    ]


# SPEC-QVSCRIBE-TIMEBOX-VAGUE: vague timing constraint in normative requirement.
# Matches qualitative timing phrases that give no numeric bound.
_TIMEBOX_VAGUE_RE = re.compile(
    r"""
    \b(?:
        as\s+soon\s+as\s+possible
        | ASAP
        | promptly
        | in\s+a\s+timely\s+manner
        | without\s+(?:undue\s+)?delay
        | at\s+the\s+earliest\s+(?:opportunity|convenience)
    )\b
    """,
    re.IGNORECASE | re.VERBOSE,
)
# Silence when a numeric time unit appears on the same line (concrete bound present).
_TIMEBOX_NUMERIC_UNIT_RE = re.compile(
    r"""
    \d+\s*
    (?:ms|milliseconds?|seconds?|secs?|minutes?|mins?|hours?|hrs?|days?)\b
    | per\s+(?:second|minute|hour|day)\b
    """,
    re.IGNORECASE | re.VERBOSE,
)


def _spec_qvscribe_timebox_vague(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Vague timing constraint on a requirement-bearing line (SPEC-QVSCRIBE-TIMEBOX-VAGUE).

    QVscribe 'Imprecise Timebox' defect class — fires when a requirement line
    substitutes a qualitative timing phrase ('as soon as possible', 'ASAP',
    'promptly', 'in a timely manner', 'without delay') for a numeric bound.
    ISO/IEC/IEEE 29148:2018 §5.2.5(i) requires every requirement to be verifiable
    by finite means; 'promptly' supplies no stopping condition for acceptance
    testing.

    Distinct from SPEC-QVSCRIBE-TEMPORAL-UNBOUNDED (temporal universals like
    'always'/'never') and SPEC-NFR-NO-THRESHOLD (missing numeric value entirely).
    This fires on any requirement-bearing line using a vague time adverb.

    Scoped to non-fenced requirement-bearing lines via _requirement_mask().
    Silenced when the same line also contains a numeric time unit (the concrete
    bound makes the requirement verifiable despite the qualifier).
    One aggregate finding anchored at the first offending line.
    """
    p = catalog.get("SPEC-QVSCRIBE-TIMEBOX-VAGUE")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _requirement_mask(art, lines)
    first_line: int | None = None
    count = 0
    for i, line in enumerate(lines):
        if fenced[i] or not req_mask[i]:
            continue
        if _TIMEBOX_VAGUE_RE.search(line) and not _TIMEBOX_NUMERIC_UNIT_RE.search(line):
            count += 1
            if first_line is None:
                first_line = i + 1  # 1-indexed
    if count == 0:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"SPEC-QVSCRIBE-TIMEBOX-VAGUE: {count} requirement line(s) use a vague timing "
            "phrase ('as soon as possible', 'promptly', 'without delay', etc.) with no "
            "numeric bound — no finite acceptance test can determine when the requirement "
            "is satisfied; replace with a measurable threshold "
            "(e.g. 'within 2 seconds', 'within 500 ms at ≤200 req/s').",
            line=first_line,
        )
    ]


# SPEC-QVSCRIBE-INDIRECT-REFERENCE: intra-document positional cross-reference in a
# normative requirement line ("as mentioned above", "see section", "per section", etc.)
# makes the requirement non-self-contained.
# QVscribe Indirect Reference defect (Level 2 Clarity); ISO 29148 §5.2.1.2.
_INDIRECT_REF_RE = re.compile(
    r"""(?:
        \bthe\s+above\b
        | \bas\s+mentioned\s+above\b
        | \bas\s+stated\s+above\b
        | \bas\s+described\s+above\b
        | \bsee\s+section\b
        | \bper\s+section\b
        | \brefer\s+to\s+section\b
        | \bas\s+per\s+section\b
        | \bin\s+section\s+\d
        | \bas\s+in\s+section\s+\d
    )""",
    re.IGNORECASE | re.VERBOSE,
)


def _indirect_ref_in_parens(line: str, match_start: int) -> bool:
    """Return True if match_start falls inside an open parenthetical on *line*."""
    depth = 0
    for ch in line[:match_start]:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
    return depth > 0


def _spec_qvscribe_indirect_reference(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Normative requirement with intra-document positional cross-reference (SPEC-QVSCRIBE-INDIRECT-REFERENCE).

    QVscribe Level-2 Clarity defect.  Phrases like 'as mentioned above', 'see section',
    or 'per section 3.2' make the requirement's meaning contingent on document position,
    breaking standalone traceability (ISO/IEC/IEEE 29148:2018 §5.2.1.2).

    Scoped to requirement-bearing lines via _requirement_mask()/_fence_mask().
    Parenthetical references ('see section' inside '(...)') are silenced because
    they add context without making the requirement itself positional.
    Blockquote lines ('>') are always skipped.
    """
    p = catalog.get("SPEC-QVSCRIBE-INDIRECT-REFERENCE")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _requirement_mask(art, lines)
    first_line: int | None = None
    count = 0
    for i, line in enumerate(lines):
        if fenced[i] or not req_mask[i]:
            continue
        if line.lstrip().startswith(">"):
            continue
        m = _INDIRECT_REF_RE.search(line)
        if m and not _indirect_ref_in_parens(line, m.start()):
            count += 1
            if first_line is None:
                first_line = i + 1  # 1-indexed
    if count == 0:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"SPEC-QVSCRIBE-INDIRECT-REFERENCE: {count} requirement line(s) use a positional "
            "cross-reference ('as mentioned above', 'see section', etc.) making the requirement "
            "non-self-contained; state the referenced content inline or use a labelled "
            "identifier (e.g. FR-007) instead of a document position.",
            line=first_line,
        )
    ]


# SPEC-MAQA-MISSING-PRIORITY: spec with ≥3 FR- lines but no priority annotation.
_PRIORITY_MARKER_RE = re.compile(
    r"""(?:
        \b(?:must\s+have|should\s+have|could\s+have|won.?t\s+have)\b
        | \bMoSCoW\b
        | \bP[123]\b
        | \bpriority\s*[:=]\s*(?:high|medium|low|critical)\b
        | \bHigh\s+Priority\b
        | \bMedium\s+Priority\b
        | \bLow\s+Priority\b
    )""",
    re.IGNORECASE | re.VERBOSE,
)


def _spec_maqa_missing_priority(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Spec with ≥3 FR- requirement lines but no priority annotation (SPEC-MAQA-MISSING-PRIORITY).

    MAQA 'Modifiability' attribute and INVEST 'Negotiable' principle require requirements
    to carry relative priority so teams can triage scope cuts without full re-analysis.
    Guard: ≥3 non-fenced lines with \\bFR-\\d+\\b (formal FR identifiers are in use).
    Check: no priority marker (MoSCoW, P1/P2/P3, High/Medium/Low) anywhere in document.
    """
    p = catalog.get("SPEC-MAQA-MISSING-PRIORITY")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    # Guard: ≥3 non-fenced lines with FR- identifiers.
    fr_count = sum(1 for i, ln in enumerate(lines) if not fenced[i] and _FR_ID_RE.search(ln))
    if fr_count < 3:
        return []
    # Check: any non-fenced line carries a priority marker → silent.
    for i, ln in enumerate(lines):
        if not fenced[i] and _PRIORITY_MARKER_RE.search(ln):
            return []
    return [
        _from_pitfall(
            p,
            art.path,
            "SPEC-MAQA-MISSING-PRIORITY: spec has 3+ FR- requirements but no priority "
            "annotation (MoSCoW, P1/P2/P3, or High/Medium/Low); add priority labels so "
            "teams can triage scope cuts without renegotiating the whole spec.",
            line=1,
        )
    ]


def _spec_missing_out_of_scope(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Spec with ≥3 normative requirement lines but no Out-of-Scope/Non-Goals heading (SPEC-MISSING-OUT-OF-SCOPE)."""
    p = catalog.get("SPEC-MISSING-OUT-OF-SCOPE")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard: only fire when the spec has enough normative requirement lines to be substantial.
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    normative_count = sum(
        1 for i, ln in enumerate(lines)
        if not fenced[i] and _NORMATIVE_LINE_RE.search(ln)
    )
    if normative_count < 3:
        return []
    # Check whether any heading matches an out-of-scope/non-goals pattern.
    for s in art.sections:
        if _OUT_OF_SCOPE_HEADING_RE.search(s.title):
            return []
    return [
        _from_pitfall(
            p,
            art.path,
            "SPEC-MISSING-OUT-OF-SCOPE: spec has substantial requirements but no Out-of-Scope / Non-Goals section.",
        )
    ]


# SPEC-MISSING-GLOSSARY: spec with ≥3 FR-/NFR- lines but no Glossary/Definitions heading.
_GLOSSARY_HEADING_RE = re.compile(
    r"(?:glossary|definitions?\b|terms?\s+and\s+definitions?|abbreviations?)",
    re.IGNORECASE,
)
_REQ_ID_RE = re.compile(r"\b(?:FR|NFR)-\d+\b", re.IGNORECASE)


def _spec_missing_glossary(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Spec with ≥3 FR-/NFR- requirement lines but no Glossary/Definitions heading (SPEC-MISSING-GLOSSARY).

    ISO/IEC/IEEE 29148:2018 §5.2.1 mandates a terms-and-definitions clause in every
    requirements specification. Guard: ≥3 non-fenced lines with formal FR-/NFR- identifiers.
    Check: no section heading matches glossary/definitions/terms-and-definitions/abbreviations.
    """
    p = catalog.get("SPEC-MISSING-GLOSSARY")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    # Guard: ≥3 non-fenced lines with FR- or NFR- identifiers.
    req_count = sum(
        1 for i, ln in enumerate(lines)
        if not fenced[i] and _REQ_ID_RE.search(ln)
    )
    if req_count < 3:
        return []
    # Check: any section heading that matches the glossary/definitions pattern → silent.
    for s in art.sections:
        if _GLOSSARY_HEADING_RE.search(s.title):
            return []
    return [
        _from_pitfall(
            p,
            art.path,
            "SPEC-MISSING-GLOSSARY: spec has 3+ FR-/NFR- requirements but no Glossary or "
            "Definitions section; add a shared vocabulary so all readers interpret terms "
            "identically (ISO/IEC/IEEE 29148:2018 §5.2.1).",
            line=1,
        )
    ]


# SPEC-MISSING-MOTIVATION: spec with ≥3 FR-/NFR- lines but no Problem Statement /
# Motivation / Background heading.  Kiro spec template + Tessl spec-first + ISO 29148 §5.2.4.
_MOTIVATION_HEADING_RE = re.compile(
    r"(?:problem\s+statement|motivation|background|rationale|context|purpose"
    r"|^why$|^problem$)",
    re.IGNORECASE,
)


def _spec_missing_motivation(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Spec with ≥3 FR-/NFR- lines but no Problem Statement / Motivation heading.

    Amazon Kiro mandates a "Problem" section before requirements; Tessl requires the
    spec to explain the *why* before the *what*; ISO/IEC/IEEE 29148:2018 §5.2.4
    mandates a scope/purpose clause.  Guard: ≥3 non-fenced lines with FR-/NFR-
    identifiers.  Check: no section heading matches the motivation-keyword set.
    Distinct from SPEC-MISSING-OUT-OF-SCOPE (non-goals) and SPEC-MISSING-GLOSSARY.
    """
    p = catalog.get("SPEC-MISSING-MOTIVATION")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    # Guard: ≥3 non-fenced lines with FR- or NFR- identifiers.
    req_count = sum(
        1 for i, ln in enumerate(lines)
        if not fenced[i] and _REQ_ID_RE.search(ln)
    )
    if req_count < 3:
        return []
    # Check: any section heading that matches the motivation/problem pattern → silent.
    for s in art.sections:
        if _MOTIVATION_HEADING_RE.search(s.title):
            return []
    return [
        _from_pitfall(
            p,
            art.path,
            "SPEC-MISSING-MOTIVATION: spec has 3+ FR-/NFR- requirements but no "
            "Problem Statement, Motivation, or Background section; add a section "
            "explaining the user need so implementers understand the intent behind "
            "the requirements (Kiro spec template / ISO/IEC/IEEE 29148:2018 §5.2.4).",
            line=1,
        )
    ]


# SPEC-MISSING-REVISION-HISTORY: spec with ≥3 FR-/NFR- lines but no revision /
# version-history / changelog heading.  ISO/IEC/IEEE 29148:2018 §5.2.1,
# IEEE 830-1998 §3.1, Canon Volere §4, Spec-Kit document preamble practice.
_REVISION_HISTORY_RE = re.compile(
    r"(?:revision\s+history|version\s+history|change\s*log|document\s+history"
    r"|amendment\s+history|revision\s+log|document\s+revisions)",
    re.IGNORECASE,
)


def _spec_missing_revision_history(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Spec with ≥3 FR-/NFR- lines but no revision-history / changelog heading.

    ISO/IEC/IEEE 29148:2018 §5.2.1 requires document-identification metadata including
    a version history so reviewers can determine which version they are reading.
    Guard: ≥3 non-fenced lines with formal FR-/NFR- identifiers (reuses _REQ_ID_RE).
    Check: no section heading matches the revision-history keyword set.
    Only applies to SPEC artifacts (plan/tasks have no version-history requirement here).
    """
    p = catalog.get("SPEC-MISSING-REVISION-HISTORY")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    # Guard: ≥3 non-fenced lines with FR- or NFR- identifiers.
    req_count = sum(
        1 for i, ln in enumerate(lines)
        if not fenced[i] and _REQ_ID_RE.search(ln)
    )
    if req_count < 3:
        return []
    # Check: any section heading that matches the revision-history pattern → silent.
    for s in art.sections:
        if _REVISION_HISTORY_RE.search(s.title):
            return []
    return [
        _from_pitfall(
            p,
            art.path,
            "SPEC-MISSING-REVISION-HISTORY: spec has 3+ FR-/NFR- requirements but no "
            "Revision History, Version History, or Changelog section; add a version "
            "table so reviewers can determine which version they are reading and what "
            "changed between versions (ISO/IEC/IEEE 29148:2018 §5.2.1).",
            line=1,
        )
    ]


# SPEC-NFR-NO-UNIT: NFR line with a numeric threshold but no measurement unit.
# Complements SPEC-NFR-NO-THRESHOLD (no number at all) — fires when a number IS
# present but has no unit, leaving the threshold unverifiable ("200 what?").
_NFR_UNIT_RE = re.compile(
    # Abbreviated units that often appear glued to digits (e.g. "200ms", "4GB"):
    # match either immediately after a digit (optional space) OR at a word boundary.
    r"(?:(?<=\d)\s*|\b)(?:ms|MB|GB|KB|TB|GiB|MiB|KiB)\b"
    r"|\bmilliseconds?\b"                              # milliseconds written out
    r"|\bsecs?\b|\bsecond(?:s)?\b"                    # seconds
    r"|\bmin(?:ute)?s?\b"                              # minutes
    r"|\bhours?\b"                                     # hours
    r"|\bdays?\b"                                      # days
    r"|\bweeks?\b"                                     # weeks
    r"|\bpercent(?:age)?\b"                            # percent written out
    r"|(?<=\d)\s*%"                                    # digit followed by %
    r"|\bbytes?\b"                                     # bytes
    r"|\brps\b|\brpm\b|\btps\b|\bqps\b"               # rate abbreviations
    r"|\bper\s+second\b|\bper\s+minute\b|\bper\s+hour\b"  # "per X" time rates
    r"|\bvCPU\b|\bcores?\b",                           # compute units
    re.IGNORECASE,
)


# SPEC-MISSING-ASSUMPTIONS: spec with ≥3 FR-/NFR- lines but no Assumptions /
# Constraints / Preconditions heading.  ISO/IEC/IEEE 29148:2018 §5.2.1, Canon Volere
# §6 (Project Constraints) + §10 (Assumptions), Kiro spec-template, Tessl spec-first.
_ASSUMPTIONS_HEADING_RE = re.compile(
    r"(?:assumptions?|constraints?|preconditions?|prerequisites?"
    r"|boundary\s+conditions?"
    r"|dependencies\s+and\s+constraints?"
    r"|scope\s+and\s+constraints?)",
    re.IGNORECASE,
)


def _spec_missing_assumptions(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Spec with ≥3 FR-/NFR- lines but no Assumptions / Constraints heading.

    ISO/IEC/IEEE 29148:2018 §5.2.1 mandates documenting assumptions about the
    operating environment and constraints bounding the solution.  Canon Volere §6/§10
    and Kiro spec-template both require an explicit Assumptions/Constraints block.
    Guard: ≥3 non-fenced lines with FR-/NFR- identifiers.
    Check: no section heading matches the assumptions/constraints keyword set.
    Distinct from SPEC-MISSING-MOTIVATION, SPEC-MISSING-OUT-OF-SCOPE,
    SPEC-MISSING-GLOSSARY, and SPEC-MISSING-REVISION-HISTORY.
    """
    p = catalog.get("SPEC-MISSING-ASSUMPTIONS")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    # Guard: ≥3 non-fenced lines with FR- or NFR- identifiers.
    req_count = sum(
        1 for i, ln in enumerate(lines)
        if not fenced[i] and _REQ_ID_RE.search(ln)
    )
    if req_count < 3:
        return []
    # Check: any section heading that matches the assumptions/constraints pattern → silent.
    for s in art.sections:
        if _ASSUMPTIONS_HEADING_RE.search(s.title):
            return []
    return [
        _from_pitfall(
            p,
            art.path,
            "SPEC-MISSING-ASSUMPTIONS: spec has 3+ FR-/NFR- requirements but no "
            "Assumptions, Constraints, or Preconditions section; add a section "
            "documenting environmental assumptions and solution constraints so "
            "implementers know the boundaries they must work within "
            "(ISO/IEC/IEEE 29148:2018 §5.2.1 / Canon Volere §6+§10).",
            line=1,
        )
    ]


# SPEC-MISSING-STAKEHOLDER: spec with ≥3 FR-/NFR- lines but no Stakeholders / User Roles /
# Personas / Actors heading.  ISO/IEC/IEEE 29148:2018 §5.1.2 (stakeholder identification),
# Amazon Kiro spec template, AIDE spec-quality framework.
_STAKEHOLDER_HEADING_RE = re.compile(
    r"(?:stakeholders?"
    r"|user\s+roles?"
    r"|personas?"
    r"|affected\s+parties?"
    r"|actors?(?:\s|$)"
    r"|user\s+types?)",
    re.IGNORECASE,
)


def _spec_missing_stakeholder(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Spec with ≥3 FR-/NFR- lines but no Stakeholders/User Roles/Personas heading.

    ISO/IEC/IEEE 29148:2018 §5.1.2 mandates stakeholder identification as a
    prerequisite to an SRS.  Amazon Kiro spec template and AIDE both require an
    explicit Stakeholders section.  Guard: ≥3 non-fenced lines with FR-/NFR- IDs.
    Check: no section heading matches the stakeholder keyword set.
    Distinct from SPEC-STORY-VAGUE-ACTOR (individual story actor names).
    """
    p = catalog.get("SPEC-MISSING-STAKEHOLDER")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_count = sum(
        1 for i, ln in enumerate(lines)
        if not fenced[i] and _REQ_ID_RE.search(ln)
    )
    if req_count < 3:
        return []
    for s in art.sections:
        if _STAKEHOLDER_HEADING_RE.search(s.title):
            return []
    return [
        _from_pitfall(
            p,
            art.path,
            "SPEC-MISSING-STAKEHOLDER: spec has 3+ FR-/NFR- requirements but no "
            "Stakeholders, User Roles, or Personas section; add a section listing "
            "each stakeholder group, their role, and their primary concern so "
            "implementers can prioritise conflicting needs "
            "(ISO/IEC/IEEE 29148:2018 §5.1.2 / Amazon Kiro spec template).",
            line=1,
        )
    ]


# SPEC-MISSING-ACCEPTANCE-SECTION: spec with ≥3 FR-/NFR- lines but no Acceptance Criteria
# / Verification / Testing Criteria / Definition-of-Done / Fit Criteria / Test Cases /
# Test Plan heading.  Canon Volere (fit criteria), MAQA (binary verifiability),
# ISO/IEC/IEEE 29148:2018 §5.2.4(b), Amazon Kiro spec template, AIDE.
_ACCEPTANCE_HEADING_RE = re.compile(
    r"(?:acceptance[- ]criteri"
    r"|acceptance[- ]test"
    r"|\bverification\b"
    r"|testing[- ]criteri"
    r"|definition[- ]of[- ]done"
    r"|fit[- ]criteri"
    r"|test[- ]cases?"
    r"|test[- ]plan)",
    re.IGNORECASE,
)


def _spec_missing_acceptance_section(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Spec with ≥3 FR-/NFR- lines but no Acceptance Criteria/Verification heading.

    Canon Volere (fit criteria), MAQA (binary verifiability), and
    ISO/IEC/IEEE 29148:2018 §5.2.4(b) require every requirement to be
    verifiable.  Guard: ≥3 non-fenced FR-/NFR- lines.  Check: no section
    heading matches the acceptance/verification keyword set.
    Distinct from SPEC-AC-VAGUE-OUTCOME and SPEC-MAQA-AC-CONDITIONAL (which
    check the content of individual Then clauses).
    """
    p = catalog.get("SPEC-MISSING-ACCEPTANCE-SECTION")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_count = sum(
        1 for i, ln in enumerate(lines)
        if not fenced[i] and _REQ_ID_RE.search(ln)
    )
    if req_count < 3:
        return []
    for s in art.sections:
        if _ACCEPTANCE_HEADING_RE.search(s.title):
            return []
    return [
        _from_pitfall(
            p,
            art.path,
            "SPEC-MISSING-ACCEPTANCE-SECTION: spec has 3+ FR-/NFR- requirements but no "
            "Acceptance Criteria, Verification, or Definition-of-Done section; add a "
            "section listing testable conditions that confirm each requirement is correctly "
            "implemented (Canon Volere fit criteria / MAQA binary verifiability / "
            "ISO/IEC/IEEE 29148:2018 §5.2.4(b)).",
            line=1,
        )
    ]


# SPEC-MISSING-SCOPE: spec with ≥3 FR-/NFR- lines but no Scope section heading.
# ISO/IEC/IEEE 29148:2018 §5.2.1 "System or software product scope"; Canon Volere §2;
# Amazon Kiro and Tessl spec templates.  Distinct from SPEC-MISSING-OUT-OF-SCOPE
# (non-goals) — both sections are independently required.
_SCOPE_HEADING_RE = re.compile(
    r"(?:(?:system|project|product|application|solution|feature)\s+)?scope\b",
    re.IGNORECASE,
)
_SCOPE_NEGATIVE_RE = re.compile(
    r"(?:out[- ]of[- ]scope|non[- ]?goals?|exclusions?|excluded)",
    re.IGNORECASE,
)


def _spec_missing_scope(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Spec with ≥3 FR-/NFR- lines but no Scope section heading.

    ISO/IEC/IEEE 29148:2018 §5.2.1 requires a scope clause identifying the
    system-of-interest and delimiting its boundary.  Guard: ≥3 non-fenced
    lines with FR-/NFR- IDs.  Check: no section heading matches the scope
    keyword set (excluding 'Out of Scope' / 'Non-goals' headings).
    Distinct from SPEC-MISSING-OUT-OF-SCOPE (non-goals) and
    SPEC-MISSING-MOTIVATION (problem statement).
    """
    p = catalog.get("SPEC-MISSING-SCOPE")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_count = sum(
        1 for i, ln in enumerate(lines)
        if not fenced[i] and _REQ_ID_RE.search(ln)
    )
    if req_count < 3:
        return []
    for s in art.sections:
        if _SCOPE_HEADING_RE.search(s.title) and not _SCOPE_NEGATIVE_RE.search(s.title):
            return []
    return [
        _from_pitfall(
            p,
            art.path,
            "SPEC-MISSING-SCOPE: spec has 3+ FR-/NFR- requirements but no Scope section; "
            "add a '## Scope' (or '## System Scope' / '## Project Scope') section "
            "near the top delimiting what the system covers in this release "
            "(ISO/IEC/IEEE 29148:2018 §5.2.1 / Canon Volere §2).",
            line=1,
        )
    ]


# SPEC-MISSING-INTERFACE-SECTION: spec with ≥5 normative lines (shall/must/FR-) but no
# External Interfaces / API Contracts / Integration Points section heading.
# ISO/IEC/IEEE 29148:2018 §9.6.5.3; IEEE 830-1998 §3.2 External Interface Requirements.
_INTERFACE_HEADING_RE = re.compile(
    r"""
    \b(?:
        external\s+(?:interfaces?|systems?|services?|apis?)   # External Interface(s) / External System(s)
        | integration[- ]points?                               # Integration Point(s)
        | api[- ]contracts?                                    # API Contract(s)
        | system[- ](?:interfaces?|boundaries|boundary)        # System Interface(s) / System Boundary
        | interfaces?                                          # bare Interface / Interfaces
    )\b
    """,
    re.IGNORECASE | re.VERBOSE,
)
_INTERFACE_FR_RE = re.compile(r"\bFR-\d+\b")
_INTERFACE_NORMATIVE_RE = re.compile(r"\b(?:shall|must)\b|\b(?:FR|NFR)-\d+\b", re.IGNORECASE)


def _spec_missing_interface_section(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Spec with ≥5 normative lines but no External Interfaces / API Contracts heading.

    ISO/IEC/IEEE 29148:2018 §9.6.5.3 requires external interface requirements.
    Guard: ≥5 non-fenced normative lines (shall/must/FR-/NFR-) AND ≥1 FR-NNN
    line present (pure-NFR specs are skipped).  Check: no section heading
    contains an interface-class keyword.
    """
    p = catalog.get("SPEC-MISSING-INTERFACE-SECTION")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    normative_count = 0
    has_fr = False
    for i, ln in enumerate(lines):
        if fenced[i]:
            continue
        if _INTERFACE_NORMATIVE_RE.search(ln):
            normative_count += 1
        if _INTERFACE_FR_RE.search(ln):
            has_fr = True
    if normative_count < 5 or not has_fr:
        return []
    for s in art.sections:
        if _INTERFACE_HEADING_RE.search(s.title):
            return []
    return [
        _from_pitfall(
            p,
            art.path,
            "SPEC-MISSING-INTERFACE-SECTION: spec has 5+ normative requirements but no "
            "External Interfaces / Integration Points / API Contracts section; "
            "add a section naming each external system or API the feature interacts with "
            "(ISO/IEC/IEEE 29148:2018 §9.6.5.3 / IEEE 830-1998 §3.2).",
            line=1,
        )
    ]


# SPEC-REFERENCE-UNRESOLVED: normative requirement cites external standard via bracket
# notation (e.g., [RFC 7662], [ISO 27001]) but spec has no References/Bibliography section.
# QVscribe QV-201 "Incomplete Requirement"; IBM RQA external-reference check;
# ISO/IEC/IEEE 29148:2018 §5.2.5(b) completeness.
_EXTERNAL_REF_RE = re.compile(
    r"\[(?:RFC|ISO|IEEE|NIST|GDPR|HIPAA|PCI|DOC|STD|SEC|REG|ECMA|W3C|IETF|OWASP)"
    r"\s*[\w./-]+\]",
    re.IGNORECASE,
)
_REF_SECTION_RE = re.compile(
    r"\b(?:references?|bibliography|external\s+standards?|normative\s+references?)\b",
    re.IGNORECASE,
)
_NORMATIVE_REF_LINE_RE = re.compile(
    r"\b(?:shall|must)\b|\bFR-\d+\b|\bNFR-\d+\b",
    re.IGNORECASE,
)


def _spec_reference_unresolved(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Normative requirement cites external standard via bracket notation but no References section (SPEC-REFERENCE-UNRESOLVED).

    Guard: collect bracket citations ([RFC …], [ISO …], [IEEE …], etc.) on non-fenced
    normative lines (shall/must/FR-/NFR-). If zero citations found, skip.
    Check: any section heading matching references/bibliography/normative-references → silent.
    Fire one aggregate finding at the first offending line.
    Spec-only; fenced-code-block lines excluded.
    """
    p = catalog.get("SPEC-REFERENCE-UNRESOLVED")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    # Collect citation tokens on normative, non-fenced lines.
    first_line: int | None = None
    citation_count = 0
    for i, ln in enumerate(lines):
        if fenced[i]:
            continue
        if not _NORMATIVE_REF_LINE_RE.search(ln):
            continue
        if _EXTERNAL_REF_RE.search(ln):
            citation_count += 1
            if first_line is None:
                first_line = i + 1  # 1-indexed
    if citation_count == 0:
        return []
    # Check: any section heading matches the references pattern → silent.
    for s in art.sections:
        if _REF_SECTION_RE.search(s.title):
            return []
    plural = "s" if citation_count > 1 else ""
    return [
        _from_pitfall(
            p,
            art.path,
            f"SPEC-REFERENCE-UNRESOLVED: {citation_count} normative requirement{plural} cite "
            f"external standard(s) via bracket notation (e.g., [RFC …], [ISO …]) but the spec "
            f"has no References or Bibliography section; add a '## References' section listing "
            f"each cited standard with its full title and URL so implementers can locate the "
            f"constraints they must satisfy (ISO/IEC/IEEE 29148:2018 §5.2.5(b), QVscribe QV-201).",
            line=first_line or 1,
        )
    ]


def _spec_nfr_no_unit(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """NFR line with a numeric threshold but no measurement unit (SPEC-NFR-NO-UNIT).

    Canon's Scale/Meter/Must rule: every numeric NFR threshold must carry a unit.
    Guard: non-fenced line matches _NFR_RE + _REQUIREMENTish_RE and has a digit
    after stripping requirement IDs (so the digit is a threshold, not an ID).
    Check: no recognized unit token on the same line.
    Distinct from SPEC-NFR-NO-THRESHOLD (no number at all) — this fires when a
    number exists but lacks a unit (Canon, QVscribe Level-1, ISO 29148 §5.2.5(i)).
    """
    p = catalog.get("SPEC-NFR-NO-UNIT")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    for i, (line, in_fence) in enumerate(zip(lines, fenced), start=1):
        if in_fence:
            continue
        # Strip requirement IDs so their digits don't count as a threshold.
        without_ids = re.sub(r"\b(?:FR|NFR|US|T)-?\d+\b", "", line, flags=re.IGNORECASE)
        if (
            _NFR_RE.search(line)
            and _REQUIREMENTish_RE.search(line)
            and _DIGIT_RE.search(without_ids)
            and not _NFR_UNIT_RE.search(line)
        ):
            return [
                _from_pitfall(
                    p, art.path,
                    "SPEC-NFR-NO-UNIT: non-functional requirement states a numeric threshold "
                    "with no measurement unit (Canon Scale/Meter/Must; ISO 29148 §5.2.5(i)). "
                    "Qualify the number — e.g. '200ms', '99.9%', '500 req/s'.",
                    line=i,
                )
            ]
    return []


# SPEC-NFR-NO-LOAD-CONTEXT: performance/latency NFR with a unit'd threshold but no
# stated load or measurement context. Complements SPEC-NFR-NO-THRESHOLD (no number)
# and SPEC-NFR-NO-UNIT (number, no unit): fires when number + unit are both present
# but the measurement context (concurrent users, RPS, peak load, p95, ...) is not.
_LATENCY_NFR_VOCAB_RE = re.compile(
    r"\b(?:latency|throughput|response\s+time|response\s+latency|uptime|availability)\b"
    # Also cover the canonical "shall respond within/in/by <N><time-unit>" idiom.
    r"|\brespond(?:s|ing)?\s+(?:within|in|by|under|after|before)\b",
    re.IGNORECASE,
)
# Time-unit token attached to a digit (200ms, 2 seconds, 30s). Kept narrow so the
# check only fires for latency/throughput thresholds; storage/rate units live under
# other pitfalls (SPEC-NFR-NO-UNIT covers those).
_TIME_THRESHOLD_UNIT_RE = re.compile(
    r"\d+(?:\.\d+)?\s*(?:ms|milliseconds?|secs?|seconds?|s\b)"
    r"|\d+(?:\.\d+)?\s*(?:mins?|minutes?|hours?|hrs?|days?)",
    re.IGNORECASE,
)
# Load / measurement context: concurrent users, RPS/TPS/QPS, peak/load, p95/p99,
# "at N users/requests/concurrent". Any hit silences the check.
_LOAD_CONTEXT_RE = re.compile(
    r"\bconcurrent\b|\busers?\b"
    r"|\brequests?\s+per\s+second\b|\brps\b|\btps\b|\bqps\b"
    r"|\bpeak\b|\bload\b"
    r"|\bp9[0-9]\b|\bpercentile\b"
    r"|\bat\s+\d+\s+(?:users?|requests?|concurrent)\b",
    re.IGNORECASE,
)


def _spec_nfr_no_load_context(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Performance NFR states unit'd time threshold but no load/scale context.

    Canon Volere fit-criterion rule: every NFR needs Scale/Meter/Must AND the
    measurement context (at what load level the threshold applies). A "200ms" that
    is unitised (SPEC-NFR-NO-UNIT silent) and present (SPEC-NFR-NO-THRESHOLD silent)
    is still unverifiable if the tester does not know the load conditions.

    Guards (all must fire):
      1. non-fenced line, and
      2. matches performance vocabulary (_LATENCY_NFR_VOCAB_RE), and
      3. matches a normative modal / requirement id (_REQUIREMENTish_RE), and
      4. has a digit+time-unit threshold (_TIME_THRESHOLD_UNIT_RE).
    Silence: any load-context token on the same line (_LOAD_CONTEXT_RE).

    Fire one aggregate finding, anchored at the first offending line.
    """
    p = catalog.get("SPEC-NFR-NO-LOAD-CONTEXT")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    for i, (line, in_fence) in enumerate(zip(lines, fenced), start=1):
        if in_fence:
            continue
        if not _LATENCY_NFR_VOCAB_RE.search(line):
            continue
        if not _REQUIREMENTish_RE.search(line):
            continue
        if not _TIME_THRESHOLD_UNIT_RE.search(line):
            continue
        if _LOAD_CONTEXT_RE.search(line):
            continue
        return [
            _from_pitfall(
                p, art.path,
                "SPEC-NFR-NO-LOAD-CONTEXT: performance requirement states a unit'd threshold "
                "with no load/scale context (Canon Volere fit-criterion; MAQA verifiability). "
                "Qualify the measurement — e.g. 'at 500 concurrent users', 'p95 under peak load'.",
                line=i,
            )
        ]
    return []


# SPEC-NFR-STATISTICAL-AMBIGUITY: latency NFR qualified by "average"/"mean" instead
# of a percentile specifier. The mean masks tail behaviour; p99 can be an order of
# magnitude higher than the mean under realistic load distributions (Google SRE Book,
# Ch.4). ISO 29148 §5.2.5(a) unambiguous + §5.2.5(i) verifiable. Distinct from
# SPEC-NFR-NO-LOAD-CONTEXT (fires even when load IS stated, because the statistical
# qualifier is the problem) and from SPEC-QVSCRIBE-TIMEBOX-VAGUE (fires on vague
# adverbs, not on a present but statistically misleading qualifier).
_LATENCY_QUALITY_RE = re.compile(
    r"\b(?:latency|response[\s-]?time|throughput|query\s+time|processing\s+time)\b",
    re.IGNORECASE,
)
_MEAN_AVERAGE_RE = re.compile(
    r"\b(?:average|mean)\b",
    re.IGNORECASE,
)
_PERCENTILE_SPECIFIER_RE = re.compile(
    r"\b(?:p\d{2,3}|percentile|median|p99|p95|p50)\b",
    re.IGNORECASE,
)
_NORMATIVE_MODAL_RE = re.compile(
    r"\b(?:shall|must)\b",
    re.IGNORECASE,
)


def _spec_nfr_statistical_ambiguity(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Latency NFR uses mean/average instead of a percentile specifier (SPEC-NFR-STATISTICAL-AMBIGUITY).

    ISO 29148 §5.2.5(a) unambiguous + §5.2.5(i) verifiable: a latency threshold
    stated as "average" or "mean" is ambiguous because mean latency masks tail
    behaviour. This check fires even when load IS stated ('at 100 rps, average
    response time shall be < 200ms') because the statistical qualifier itself is the
    problem. QVscribe Imprecise Measurement defect.

    Guards (all must fire on the same non-fenced line):
      1. Latency/performance vocabulary (_LATENCY_QUALITY_RE)
      2. Mean/average qualifier (_MEAN_AVERAGE_RE)
      3. Normative modal: shall/must (_NORMATIVE_MODAL_RE)
    Silence: any percentile specifier on the same line (_PERCENTILE_SPECIFIER_RE).
    Fire one aggregate finding anchored at the first offending line.
    """
    p = catalog.get("SPEC-NFR-STATISTICAL-AMBIGUITY")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _requirement_mask(art, lines)
    for i, (line, in_fence, in_req) in enumerate(zip(lines, fenced, req_mask), start=1):
        if in_fence or not in_req:
            continue
        if not _LATENCY_QUALITY_RE.search(line):
            continue
        if not _MEAN_AVERAGE_RE.search(line):
            continue
        if not _NORMATIVE_MODAL_RE.search(line):
            continue
        if _PERCENTILE_SPECIFIER_RE.search(line):
            continue
        return [
            _from_pitfall(
                p, art.path,
                "SPEC-NFR-STATISTICAL-AMBIGUITY: latency/performance NFR uses 'average' or "
                "'mean' as the statistical qualifier, which masks tail behaviour and is "
                "ambiguous (ISO 29148 §5.2.5(a)/(i); QVscribe Imprecise Measurement). "
                "Replace with a percentile specifier — e.g. 'p95 response time shall be "
                "≤ 200ms at 500 concurrent users'.",
                line=i,
            )
        ]
    return []


# SPEC-NFR-PERCENT-CONTEXT-MISSING: NFR line with a percentage value but no named
# metric (percent of what?). Canon Volere Scale/Meter/Must principle requires every
# NFR to name the metric being measured. '99.9%' alone is unverifiable because it
# could mean uptime, success rate, coverage, throughput, or infinitely many others.
# QVscribe §QV-104 (Clarity) + ISO 29148 §5.2.5(a) Unambiguous.
# Distinct from SPEC-NFR-NO-UNIT (fires when no unit at all) and
# SPEC-NFR-STATISTICAL-AMBIGUITY (fires on mean vs. percentile qualifier).
_PERCENT_MARKER_RE = re.compile(
    r"(?:%|\bpercent(?:age)?\b)",
    re.IGNORECASE,
)
_NFR_METRIC_CONTEXT_RE = re.compile(
    r"\b(?:"
    r"uptime"
    r"|availability"
    r"|latency"
    r"|throughput"
    r"|accuracy"
    r"|reliability"
    r"|coverage"
    r"|success\s*rate"
    r"|error\s*rate"
    r"|response\s*time"
    r"|failure\s*rate"
    r"|consistency"
    r"|compliance"
    r"|recall"
    r"|precision"
    r"|f1"
    r"|apdex"
    r"|sla"
    r"|slo"
    r"|sli"
    r"|capacity"
    r"|utili[sz]ation"
    r")\b",
    re.IGNORECASE,
)


def _spec_nfr_percent_context_missing(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """NFR line with a percentage value but no named metric (SPEC-NFR-PERCENT-CONTEXT-MISSING).

    Canon Volere Scale/Meter/Must principle: every NFR must name what is being
    measured. A bare '99.9%' without a metric noun ('uptime', 'success rate',
    'coverage', etc.) has infinitely many interpretations and is therefore
    unverifiable (ISO 29148 §5.2.5(a) Unambiguous, QVscribe §QV-104 Clarity).

    Guards (all must apply on the same non-fenced requirement line):
      1. Line is in requirement scope (_requirement_mask / _fence_mask)
      2. Line contains a percentage marker (_PERCENT_MARKER_RE)
    Silence: any named metric noun on the same line (_NFR_METRIC_CONTEXT_RE).
    Fire one aggregate finding anchored at the first offending line.
    Spec-only; plan artifacts are skipped.
    """
    p = catalog.get("SPEC-NFR-PERCENT-CONTEXT-MISSING")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _requirement_mask(art, lines)
    for i, (line, in_fence, in_req) in enumerate(zip(lines, fenced, req_mask), start=1):
        if in_fence or not in_req:
            continue
        if not _PERCENT_MARKER_RE.search(line):
            continue
        # Silence when a named metric noun is present on the same line
        if _NFR_METRIC_CONTEXT_RE.search(line):
            continue
        return [
            _from_pitfall(
                p, art.path,
                "SPEC-NFR-PERCENT-CONTEXT-MISSING: non-functional requirement states a "
                "percentage with no named metric — '99.9% of what?' is unanswerable. "
                "Add the metric noun: e.g. '99.9% uptime', '95% success rate', "
                "'80% test coverage' (Canon Volere Scale; ISO 29148 §5.2.5(a); "
                "QVscribe §QV-104 Clarity).",
                line=i,
            )
        ]
    return []


# SPEC-MISSING-PII-HANDLING: spec references personal data (PII/GDPR/CCPA) but
# contains no privacy or data-retention statement. Canon Volere Legal/Regulatory
# NFR category + ISO 25010 §4.2.2.5 Confidentiality + GDPR Art. 25 Data
# Protection by Design.
_PII_TRIGGER_RE = re.compile(
    r"\b(?:"
    r"PII"
    r"|personal\s+data"
    r"|personal\s+information"
    r"|email\s+address(?:es)?"
    r"|phone\s+number"
    r"|date\s+of\s+birth"
    r"|social\s+security"
    r"|user\s+profile"
    r"|GDPR"
    r"|CCPA"
    r"|HIPAA"
    r"|sensitive\s+data"
    r"|personally\s+identifiable"
    r")\b",
    re.IGNORECASE,
)
_PII_SILENCE_RE = re.compile(
    r"(?:"
    r"\bdata[\s_-]retention\b"
    r"|\bprivacy\b"
    r"|\banonymis?[ez]\w*"        # anonymize/anonymise/anonymised/anonymized
    r"|\bpseudonymis?[ez]\w*"     # pseudonymize/pseudonymise/pseudonymised/pseudonymized
    r"|\bconsent\b"
    r"|\bdata[\s_-]minimis?[ez]\w*"  # minimise/minimize
    r"|\bdata[\s_-]protection\b"
    r"|\bpurge\w*\b"               # purge/purged/purges
    r"|\bright\s+to\s+(?:erasure|deletion)\b"
    r")",
    re.IGNORECASE,
)


# SPEC-EARS-VAGUE-TRIGGER: EARS event-driven/state-driven requirement with a qualitative
# trigger condition that cannot be objectively tested (EARS §4.4; ISO 29148 §5.2.5(i)).
# Fires when the line has 'shall' and matches a vague trigger in one of three forms:
#   - Adjective-before-noun: "high load", "heavy traffic"
#     (when|while|if) ... (high|heavy|excessive|elevated|abnormal|peak) (load|traffic|demand|usage|volume)
#   - Noun-predicate: "load is high", "traffic is heavy"
#     (when|while|if) ... (load|traffic|demand|usage|volume) ... (high|heavy|excessive|elevated|abnormal|peak)
#   - Spike form: "traffic spikes", "load spikes"
# Silenced when the line also contains a numeric threshold (digit + unit) that grounds the trigger.
_EARS_VAGUE_TRIGGER_PATTERN_RE = re.compile(
    r"""
    (?:
        # Adjective-before-noun form: "high load", "heavy traffic"
        \b(?:when|while|if)\b
        [^.;\n]{0,80}
        \b(?:high|heavy|excessive|elevated|abnormal|peak)\s+
        (?:load|traffic|demand|usage|volume)\b
    |
        # Noun-predicate form: "load is high", "traffic is heavy"
        \b(?:when|while|if)\b
        [^.;\n]{0,80}
        \b(?:load|traffic|demand|usage|volume)\b
        [^.;\n]{0,30}
        \b(?:high|heavy|excessive|elevated|abnormal|peak)\b
    |
        # Spike form: "traffic spikes", "load spikes"
        \b(?:load|traffic|demand|usage)\s+spikes?\b
    )
    """,
    re.IGNORECASE | re.VERBOSE,
)
_EARS_VAGUE_TRIGGER_SHALL_RE = re.compile(r"\bshall\b", re.IGNORECASE)
_EARS_VAGUE_TRIGGER_NUMERIC_RE = re.compile(
    r"\b\d+\s*(?:%|rps|qps|req|users?|connections?|ms|MB|GB|tps)\b",
    re.IGNORECASE,
)


def _spec_ears_vague_trigger(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """EARS event-driven requirement with qualitative/unmeasurable trigger condition (SPEC-EARS-VAGUE-TRIGGER).

    EARS (Mavin et al. 2009; ISO/IEC/IEEE 29148:2018 §4.4 and §5.2.5(i)) requires event-driven
    triggers to be objectively observable — the precondition must be deterministically true or
    false at test time. Triggers like 'when the load is high' or 'when traffic spikes' are
    qualitative; acceptance testing cannot determine whether the trigger has fired without a
    numeric threshold (e.g. 'when CPU exceeds 80%', 'when request rate exceeds 1000 rps').
    Distinct from SPEC-EARS-TRIGGER-INVERSION which checks word-order errors ('shall … when');
    this checks the semantic quality of the trigger content when word order is correct.
    Scoped to requirement-bearing lines via _requirement_mask(); fenced blocks excluded.
    One aggregate finding anchored at the first offending line.
    """
    p = catalog.get("SPEC-EARS-VAGUE-TRIGGER")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _requirement_mask(art, lines)
    first_line: int | None = None
    count = 0
    for i, line in enumerate(lines):
        if fenced[i] or not req_mask[i]:
            continue
        # Must have 'shall' on the line (EARS event-driven form)
        if not _EARS_VAGUE_TRIGGER_SHALL_RE.search(line):
            continue
        # Must match a vague trigger pattern
        if not _EARS_VAGUE_TRIGGER_PATTERN_RE.search(line):
            continue
        # Silenced when a numeric threshold grounds the trigger
        if _EARS_VAGUE_TRIGGER_NUMERIC_RE.search(line):
            continue
        count += 1
        if first_line is None:
            first_line = i + 1  # 1-indexed
    if count == 0:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"SPEC-EARS-VAGUE-TRIGGER: {count} requirement line(s) use an EARS event-driven form "
            "('when/while/if ... shall') with a qualitative trigger condition (e.g. 'when the load "
            "is high', 'when traffic spikes') that cannot be deterministically tested without a "
            "numeric threshold. Replace with a measurable trigger: 'when CPU exceeds 80%', "
            "'when request rate exceeds 1000 rps' (EARS §4.4; ISO 29148 §5.2.5(i) verifiable).",
            line=first_line,
        )
    ]


# SPEC-EARS-WHILE-EVENT-TRIGGER: EARS While-clause uses a discrete user action verb (click,
# submit, select, etc.) instead of a persistent system state — misusing the EARS state-driven
# pattern (EARS Mavin et al. RE 2009; ISO/IEC/IEEE 29148:2018 Annex C).
# EARS defines two conditional patterns:
#   State-driven (While): "While <persistent state>, the system shall <response>"
#   Event-driven (When):  "When <discrete event>, the system shall <response>"
# "While the user submits the form, the system shall validate" is semantically wrong —
# it implies continuous validation for the duration of the submit event.
# The correct keyword is "When".
# Fires when: \bwhile\b + discrete-action-verb + \bshall\b (all in order, within 80 chars each)
# Distinct from SPEC-EARS-TRIGGER-INVERSION (word-order) and SPEC-EARS-VAGUE-TRIGGER (qualitative).
_EARS_WHILE_EVENT_TRIGGER_RE = re.compile(
    r"""
    \bwhile\b              # EARS While keyword
    [^.;\n]{0,80}          # While-clause text (within sentence boundary)
    \b(?:
        clicks?|presses?|submits?|selects?|enters?|types?|navigates?|
        uploads?|downloads?|triggers?|fires?|invokes?|drags?|drops?|swipes?
    )\b                    # discrete one-time user action verb
    [^.;\n]{0,80}          # remainder before modal
    \bshall\b              # normative modal (confirms EARS form)
    """,
    re.IGNORECASE | re.VERBOSE,
)
_EARS_WHILE_EVENT_SHALL_RE = re.compile(r"\bshall\b", re.IGNORECASE)


def _spec_ears_while_event_trigger(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """EARS While-clause uses a discrete user action instead of a persistent state (SPEC-EARS-WHILE-EVENT-TRIGGER).

    EARS (Mavin et al. RE 2009; ISO/IEC/IEEE 29148:2018 Annex C) defines:
    - State-driven (While): the While-clause describes a continuous condition that persists.
    - Event-driven (When): the When-clause describes a one-time discrete trigger.
    Using a discrete action verb (click, submit, select) in a While-clause is a keyword-choice
    error: it implies continuous behaviour for the duration of the event rather than a
    one-time response to the event. SPEC-EARS-TRIGGER-INVERSION catches word-order errors;
    SPEC-EARS-VAGUE-TRIGGER catches qualitative trigger conditions; this check catches
    While/When misclassification when word order is correct but the keyword is wrong.
    Scoped to requirement-bearing lines via _requirement_mask(); fenced blocks excluded.
    One aggregate finding anchored at the first offending line.
    """
    p = catalog.get("SPEC-EARS-WHILE-EVENT-TRIGGER")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _requirement_mask(art, lines)
    first_line: int | None = None
    count = 0
    for i, line in enumerate(lines):
        if fenced[i] or not req_mask[i]:
            continue
        if not _EARS_WHILE_EVENT_SHALL_RE.search(line):
            continue
        if not _EARS_WHILE_EVENT_TRIGGER_RE.search(line):
            continue
        count += 1
        if first_line is None:
            first_line = i + 1  # 1-indexed
    if count == 0:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"SPEC-EARS-WHILE-EVENT-TRIGGER: {count} requirement line(s) use an EARS While-clause "
            "with a discrete user action verb (click/submit/select/enter/navigate) instead of a "
            "persistent system state. Replace 'While' with 'When' for one-time events: "
            "'When the user submits the form, the system shall validate' (not 'While the user "
            "submits…'). Reserve 'While' for persistent states: 'While the user is authenticated' "
            "(EARS Mavin et al. RE 2009; ISO/IEC/IEEE 29148:2018 Annex C).",
            line=first_line,
        )
    ]


# SPEC-SUBJECTIVE-ADJECTIVE: normative requirement line containing an unmeasurable subjective
# quality adjective (QVscribe Level-1 Clarity Rule QV-114; ISO 29148 §5.2.5(a) Unambiguous,
# §5.2.5(i) Verifiable).  Words like 'user-friendly', 'intuitive', 'seamless', 'elegant', etc.
# give no objective pass/fail criterion — testers cannot determine when the requirement is met.
# Distinct from SPEC-QVSCRIBE-VAGUE-QUANTIFIER (quantity words) and
# SPEC-QVSCRIBE-TIMEBOX-VAGUE (timing adverbs): this targets quality adjectives.
_SUBJECTIVE_ADJ_RE = re.compile(
    r"""
    \b(?:
        user[\s-]friendly               # "user-friendly" / "user friendly"
        | intuitive                      # no measurable threshold
        | seamless                       # implies frictionless without criterion
        | easy[\s-]to[\s-]use            # subjective ease
        | easy[\s-]to[\s-]understand     # subjective clarity
        | easy[\s-]to[\s-]navigate       # subjective navigation
        | elegant                        # aesthetic claim
        | modern                         # temporal/aesthetic claim
        | \brobust\b                     # vague resilience (not a numeric SLA)
        | \bclean\b                      # aesthetic code/UI claim
        | \bfast\b                       # needs a measurable bound
        | \bsimple\b                     # subjective simplicity
    )\b
    """,
    re.IGNORECASE | re.VERBOSE,
)

# Silence if the same line contains a numeric measurable comparator
# (e.g. "< 2 s", "≤ 500 ms", "≥ 95%") — the adjective is grounded by a concrete bound.
_SUBJECTIVE_ADJ_NUMERIC_SILENCE_RE = re.compile(
    r"\b\d+\s*(?:ms|s\b|sec\b|min\b|%|rps|qps|req|users?|concurrent|tps|KB|MB|GB)\b"
    r"|\b(?:p\d{2,3}|percentile)\b",
    re.IGNORECASE,
)


def _spec_subjective_adjective(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Normative requirement line with unmeasurable subjective adjective (SPEC-SUBJECTIVE-ADJECTIVE).

    QVscribe Rule QV-114 (Subjective Language) classifies adjectives like 'user-friendly',
    'intuitive', 'seamless', 'modern', 'simple', 'fast', 'clean', 'elegant', and 'robust'
    as Level-1 clarity defects when they appear in normative requirement lines without an
    accompanying measurable criterion.  ISO/IEC/IEEE 29148:2018 §5.2.5(a) Unambiguous requires
    a single interpretation; §5.2.5(i) Verifiable requires finite-means testability.
    Scoped to requirement-bearing lines via _requirement_mask(); fenced blocks excluded.
    Silenced when the same line contains a numeric measurable comparator (digit + unit).
    One aggregate finding anchored at the first offending line.
    """
    p = catalog.get("SPEC-SUBJECTIVE-ADJECTIVE")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _requirement_mask(art, lines)
    first_line: int | None = None
    count = 0
    for i, line in enumerate(lines):
        if fenced[i] or not req_mask[i]:
            continue
        if not _SUBJECTIVE_ADJ_RE.search(line):
            continue
        # Silence: line already contains a numeric measurable bound
        if _SUBJECTIVE_ADJ_NUMERIC_SILENCE_RE.search(line):
            continue
        count += 1
        if first_line is None:
            first_line = i + 1  # 1-indexed
    if count == 0:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"SPEC-SUBJECTIVE-ADJECTIVE: {count} normative requirement line(s) contain an "
            "unmeasurable subjective adjective (user-friendly/intuitive/seamless/elegant/robust/"
            "simple/fast/clean/modern/easy-to-use); replace with a measurable criterion "
            "(e.g. 'task completion rate ≥ 90% in ≤ 30 s' instead of 'intuitive interface').",
            line=first_line,
        )
    ]


def _spec_missing_pii_handling(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Spec references PII/personal data with no privacy or data-retention statement (SPEC-MISSING-PII-HANDLING).

    Canon Volere Legal/Regulatory NFR + ISO 25010 §4.2.2.5 Confidentiality +
    GDPR Article 25 (Data Protection by Design). Fires when:
      1. A non-fenced, non-blockquote line matches PII trigger vocabulary.
      2. No privacy silence token appears anywhere in the document.
    Fires one aggregate finding anchored at the first PII-trigger line.
    """
    p = catalog.get("SPEC-MISSING-PII-HANDLING")
    if p is None or not p.applies_to(art.type):
        return []
    # Fast path: if any silence token appears anywhere, the spec already addresses privacy.
    if _PII_SILENCE_RE.search(art.raw):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    for i, (line, in_fence) in enumerate(zip(lines, fenced), start=1):
        if in_fence:
            continue
        # Skip blockquote lines (> prefix)
        if line.lstrip().startswith(">"):
            continue
        if _PII_TRIGGER_RE.search(line):
            return [
                _from_pitfall(
                    p, art.path,
                    "SPEC-MISSING-PII-HANDLING: spec references personal data or a regulated data "
                    "category (e.g. PII, GDPR, CCPA, email address) but contains no privacy or "
                    "data-retention statement. Add a Privacy/Compliance section covering data "
                    "minimisation, retention schedule, pseudonymisation/anonymisation, and consent "
                    "(Canon Volere Legal NFR; ISO 25010 §4.2.2.5; GDPR Art. 25).",
                    line=i,
                )
            ]
    return []


def _plan_missing_rollback(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Deployment plans that never mention a rollback/revert/fallback strategy (PLAN-MISSING-ROLLBACK)."""
    p = catalog.get("PLAN-MISSING-ROLLBACK")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard: only fire when the plan uses deployment vocabulary or has a Deployment/Release section.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    # Silent when any rollback vocabulary is present anywhere in the document.
    if _ROLLBACK_RE.search(art.raw):
        return []
    return [_from_pitfall(p, art.path, "Deployment plan has no rollback/revert/fallback strategy.")]


# Requirement ID pattern: FR-NNN, NFR-NNN, AC-NNN, or US-NNN (REQ-DUPLICATE-ID).
_REQ_ID_RE = re.compile(r"\b((?:FR|NFR|AC|US)-\d+)\b", re.IGNORECASE)
# AC-only requirement ID (XREF-AC-NO-TASK): captures the digit portion for normalisation.
_AC_ID_RE = re.compile(r"\bAC-(\d+)\b", re.IGNORECASE)

# Phase/Step heading pattern: section titles that name phases or steps (PLAN-NO-TESTING-STRATEGY guard).
_PHASE_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s.*\b(?:phase|step)\b", re.IGNORECASE | re.MULTILINE)
# Testing vocabulary: any mention of testing or verification strategy.
_TESTING_VOCAB_RE = re.compile(
    r"\b(?:test(?:s|ing)?|coverage|validat(?:e|ion)|verif(?:y|ication))\b",
    re.IGNORECASE,
)


def _plan_no_testing_strategy(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Multi-phase plan with no testing vocabulary (PLAN-NO-TESTING-STRATEGY)."""
    p = catalog.get("PLAN-NO-TESTING-STRATEGY")
    if p is None or not p.applies_to(art.type):
        return []
    phase_matches = _PHASE_HEADING_RE.findall(art.raw)
    if len(phase_matches) < 2:
        return []
    if _TESTING_VOCAB_RE.search(art.raw):
        return []
    return [_from_pitfall(p, art.path, "Multi-phase plan has no testing or verification strategy.")]


# Observability vocabulary: monitoring/logging/metrics/tracing/alerting/SLO/SLA (PLAN-MISSING-OBSERVABILITY).
_OBSERVABILITY_RE = re.compile(
    r"\bmonitor(?:ing)?\b|\blogging\b|\blog\s+level\b|\bmetrics?\b"
    r"|\bobservabilit\w+\b|\btrac(?:e|ing)\b|\balert(?:ing)?\b"
    r"|\bdashboard\b|\bSLO\b|\bSLA\b",
    re.IGNORECASE,
)


def _plan_missing_observability(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Deployment plans that never mention observability (PLAN-MISSING-OBSERVABILITY)."""
    p = catalog.get("PLAN-MISSING-OBSERVABILITY")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard: only fire when the plan uses deployment vocabulary or has a Deployment/Release section.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    # Silent when any observability vocabulary is present.
    if _OBSERVABILITY_RE.search(art.raw):
        return []
    return [_from_pitfall(p, art.path, "Deployment plan has no observability strategy (monitoring, logging, metrics, or alerting).")]


# Security-hardening vocabulary: auth/TLS/encrypt/secrets/RBAC/IAM/firewall/token/vault (PLAN-MISSING-SECURITY).
_SECURITY_RE = re.compile(
    r"\bauth(?:entication|orization|oriz)?\b|\bTLS\b|\bSSL\b|\bencrypt\w*\b"
    r"|\bsecret(?:s)?\b|\bcredential(?:s)?\b|\bcertif(?:icate|y)?\b"
    r"|\bRBAC\b|\bIAM\b|\bfirewall\b|\baccess[\s\-]control\b"
    r"|\btoken(?:s)?\b|\bmTLS\b|\bvault\b",
    re.IGNORECASE,
)


def _plan_missing_security(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Deployment plans that never mention security hardening (PLAN-MISSING-SECURITY)."""
    p = catalog.get("PLAN-MISSING-SECURITY")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard: only fire when the plan uses deployment vocabulary or has a Deployment/Release section.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    # Silent when any security vocabulary is present.
    if _SECURITY_RE.search(art.raw):
        return []
    return [_from_pitfall(p, art.path, "Deployment plan has no security hardening mention (auth, TLS, encryption, secrets management, or access control).")]


# Scaling vocabulary: capacity-related terms that imply resource planning is needed (PLAN-MISSING-CAPACITY).
_SCALING_VOCAB_RE = re.compile(
    r"\bscal(?:e|es|ing|able)\b|\breplicas?\b|\binstances?\b|\bnodes?\b"
    r"|\bpods?\b|\bautoscal\w*\b|\bhorizontally\b|\bvertically\b",
    re.IGNORECASE,
)
# Capacity numbers: a digit immediately followed by a resource unit (PLAN-MISSING-CAPACITY).
_CAPACITY_NUMBER_RE = re.compile(
    r"\d+\s*(?:replicas?|instances?|nodes?|pods?|vcpu|GB|MB|RAM|memory|cpu|cores?|workers?)\b",
    re.IGNORECASE,
)


def _plan_missing_capacity(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Deployment plans that mention scaling but state no concrete capacity numbers (PLAN-MISSING-CAPACITY)."""
    p = catalog.get("PLAN-MISSING-CAPACITY")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard: only fire when the plan uses scaling vocabulary.
    if not _SCALING_VOCAB_RE.search(art.raw):
        return []
    # Silent when any capacity number is present.
    if _CAPACITY_NUMBER_RE.search(art.raw):
        return []
    return [_from_pitfall(p, art.path, "Deployment plan mentions scaling but states no capacity numbers (replicas, instances, GB RAM, vCPU, etc.).")]


# Third-party integration vocabulary: any "<word> API", webhook, OAuth, third-party, external
# service/endpoint/provider (PLAN-THIRD-PARTY-NO-FALLBACK).
_THIRD_PARTY_RE = re.compile(
    r"\b\w[\w-]*\s+API\b"
    r"|\bwebhook\b"
    r"|\bOAuth\b"
    r"|\bthird[-\s]party\b"
    r"|\bexternal\s+(?:service|endpoint|provider)\b",
    re.IGNORECASE,
)
# Resilience vocabulary: fallback, retry, timeout, circuit breaker, degradation, unavailable,
# offline, error hand* (PLAN-THIRD-PARTY-NO-FALLBACK).
_RESILIENCE_RE = re.compile(
    r"\bfallback\b|\bretr(?:y|ied|ies|ying)\b|\btimeout\b"
    r"|\bcircuit[\s-]breaker\b"
    r"|\bdegrad(?:e|ation)\b"
    r"|\bunavailable\b|\boffline\b"
    r"|\berror\s+hand\w+\b",
    re.IGNORECASE,
)


# Health-check / readiness-probe vocabulary (PLAN-MISSING-HEALTH-CHECK).
_HEALTH_CHECK_RE = re.compile(
    r"\bhealth[\s-]?check[s]?\b"
    r"|\bhealthcheck\b"
    r"|\bliveness[\s-]?probe[s]?\b"
    r"|\breadiness[\s-]?probe[s]?\b"
    r"|\bhealth\s+endpoint\b"
    r"|\bhealth\s+status\b"
    r"|/health\b"
    r"|/ready\b"
    r"|/ping\b",
    re.IGNORECASE,
)


def _plan_missing_health_check(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Deployment plans with no health-check or readiness-probe mention (PLAN-MISSING-HEALTH-CHECK)."""
    p = catalog.get("PLAN-MISSING-HEALTH-CHECK")
    if p is None or not p.applies_to(art.type):
        return []
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    if _HEALTH_CHECK_RE.search(art.raw):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "Deployment plan mentions deploying/releasing to production but has no health-check or readiness-probe vocabulary.",
    )]


def _plan_third_party_no_fallback(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Integration plans that name an external API/service but lack resilience vocabulary (PLAN-THIRD-PARTY-NO-FALLBACK)."""
    p = catalog.get("PLAN-THIRD-PARTY-NO-FALLBACK")
    if p is None or not p.applies_to(art.type):
        return []
    if not _THIRD_PARTY_RE.search(art.raw):
        return []
    if _RESILIENCE_RE.search(art.raw):
        return []
    return [_from_pitfall(p, art.path, "Integration plan names an external service or API but has no resilience vocabulary (retry, timeout, fallback, circuit breaker, or graceful degradation).")]


# Schema-change vocabulary: signs a plan alters the persistent data model (PLAN-MISSING-MIGRATION guard).
_SCHEMA_CHANGE_RE = re.compile(
    r"\bschema[\s_-]change\b"
    r"|\balter\s+table\b"
    r"|\badd\s+(?:column|field|table)\b"
    r"|\bnew\s+table\b"
    r"|\bdrop\s+(?:column|table)\b"
    r"|\brename\s+(?:column|table)\b"
    r"|\bdatabase[\s_-](?:change|update|migration)\b"
    r"|\bdb[\s_-]migration\b"
    r"|\badd\s+index\b",
    re.IGNORECASE,
)
# Migration-strategy vocabulary: any mention of a data migration plan (PLAN-MISSING-MIGRATION).
_MIGRATION_STRATEGY_RE = re.compile(
    r"\bmigration[\s_-](?:script|plan|strategy|step|guide)\b"
    r"|\bmigrate[\s_-]data\b"
    r"|\bdata[\s_-]migration\b"
    r"|\bbackfill\b"
    r"|\balembic\b"
    r"|\bflyway\b"
    r"|\bliquibase\b"
    r"|\bschema[\s_-]version\b"
    r"|\brollback[\s_-](?:migration|schema)\b"
    r"|\bup\.sql\b"
    r"|\bdown\.sql\b",
    re.IGNORECASE,
)


def _plan_missing_migration(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Plans that mention schema changes but have no data-migration strategy (PLAN-MISSING-MIGRATION)."""
    p = catalog.get("PLAN-MISSING-MIGRATION")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard: only fire when the plan references schema-change operations on non-fenced lines.
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    schema_hit = next(
        (i + 1 for i, line in enumerate(lines) if not fenced[i] and _SCHEMA_CHANGE_RE.search(line)),
        None,
    )
    if schema_hit is None:
        return []
    # Silent when any migration-strategy vocabulary is present anywhere in the document.
    if _MIGRATION_STRATEGY_RE.search(art.raw):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "Plan mentions schema changes (ALTER TABLE / new column / new table) but has no data-migration strategy.",
        line=schema_hit,
    )]


# Runbook / incident-response vocabulary (PLAN-MISSING-RUNBOOK).
_RUNBOOK_RE = re.compile(
    r"\brunbook\b"
    r"|\bplaybook\b"
    r"|\bincident[- ]response\b"
    r"|\bon[- ]?call\b"
    r"|\boncall\b"
    r"|\bescalation\s+(?:proc\w*|path|guide)\b"
    r"|\bops\s+(?:guide|procedure)\b"
    r"|\boperational\s+(?:guide|procedure|playbook)\b",
    re.IGNORECASE,
)


def _plan_missing_runbook(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Deployment plans with no runbook or incident-response reference (PLAN-MISSING-RUNBOOK)."""
    p = catalog.get("PLAN-MISSING-RUNBOOK")
    if p is None or not p.applies_to(art.type):
        return []
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    if _RUNBOOK_RE.search(art.raw):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "Deployment plan mentions deploying/releasing to production but has no runbook or incident-response reference.",
    )]


# Async messaging vocabulary: signs a plan describes asynchronous processing (PLAN-ASYNC-NO-DLQ guard).
# Uses the bare form of each word (no plural/inflected variants) to avoid matching negation
# contexts such as "async/queueing is unjustified" in plans that explicitly opt out of messaging.
_ASYNC_MESSAGING_RE = re.compile(
    r"\bqueue\b"
    r"|\bconsumer\b"
    r"|\bproducer\b"
    r"|\bkafka\b"
    r"|\bsqs\b"
    r"|\bsns\b"
    r"|\brabbitmq\b"
    r"|\bpub[/\s-]?sub\b"
    r"|\bevent[- ]?bus\b"
    r"|\bmessage[- ]?broker\b"
    r"|\bcelery\b"
    r"|\bworker[- ]?queue\b"
    r"|\basync(?:hronous)?\s+(?:task|job|message|process)s?\b",
    re.IGNORECASE,
)

# DLQ / poison-message vocabulary: silence the check when any of these are present (PLAN-ASYNC-NO-DLQ).
_DLQ_RE = re.compile(
    r"\bDLQ\b"
    r"|\bdead[- ]letter\b"
    r"|\bpoison[- ](?:message|pill)\b"
    r"|\bunprocessable\b"
    r"|\bmessage[- ]requeue\b"
    r"|\bnack\b"
    r"|\bbreak[- ]queue\b",
    re.IGNORECASE,
)


def _plan_async_no_dlq(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Plans that describe async messaging but have no dead-letter queue strategy (PLAN-ASYNC-NO-DLQ)."""
    p = catalog.get("PLAN-ASYNC-NO-DLQ")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    # Guard: any non-fenced line mentions async messaging.
    async_hit: int | None = None
    for i, line in enumerate(lines):
        if not fenced[i] and _ASYNC_MESSAGING_RE.search(line):
            async_hit = i + 1
            break
    if async_hit is None:
        return []
    # Silence: any line (fenced or not) mentions DLQ / poison-message handling.
    if _DLQ_RE.search(art.raw):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "Plan describes async messaging but has no dead-letter queue or poison-message handling strategy.",
        line=async_hit,
    )]


# Literal IPv4:port pattern on a plan prose line (PLAN-HARDCODED-CONFIG guard A).
_IPV4_PORT_RE = re.compile(
    r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}:\d{2,5}\b",
)

# Credential assignment that is not a placeholder (PLAN-HARDCODED-CONFIG guard B).
# Silenced when value starts with *, < or ${ (masked / templated / env-var reference).
_CREDENTIAL_ASSIGN_RE = re.compile(
    r"\b(?:password|api_key|secret_key|db_pass(?:word)?|private_key|access_key)"
    r"\s*=\s*"
    r"(?!\*+|<|\$\{)"   # negative lookahead: not a placeholder
    r"[^\s]",            # must be followed by a non-space character
    re.IGNORECASE,
)

# Section headings that deliberately contain examples — skip them to avoid false positives.
_EXAMPLE_SECTION_RE = re.compile(r"\b(?:example|sample|reference|demo)\b", re.IGNORECASE)


def _plan_hardcoded_config(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Plan lines with a literal IPv4:port or non-placeholder credential assignment (PLAN-HARDCODED-CONFIG).

    Tessl spec-first / Twelve-Factor App Factor III (Config): plans that hard-code a
    server address or credential are environment-specific and create a secret-leak risk.
    Fenced blocks and 'example'/'sample'/'reference' sections are excluded to avoid
    flagging intentionally illustrative content.
    """
    p = catalog.get("PLAN-HARDCODED-CONFIG")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)

    # Build a mask of lines that belong to intentionally illustrative sections.
    example_section: list[bool] = [False] * len(lines)
    secs = art.sections
    for idx, s in enumerate(secs):
        if _EXAMPLE_SECTION_RE.search(s.title):
            start = s.line - 1
            end = secs[idx + 1].line - 1 if idx + 1 < len(secs) else len(lines)
            for i in range(start, min(end, len(lines))):
                example_section[i] = True

    first_hit: int | None = None
    for i, line in enumerate(lines):
        if fenced[i] or example_section[i]:
            continue
        if _IPV4_PORT_RE.search(line) or _CREDENTIAL_ASSIGN_RE.search(line):
            first_hit = i + 1
            break

    if first_hit is None:
        return []
    return [_from_pitfall(
        p,
        art.path,
        "Plan contains a hard-coded IP address:port or credential assignment; "
        "use environment variables or a secrets manager instead (Twelve-Factor Factor III).",
        line=first_hit,
    )]


# Feature-launch vocabulary: signs a plan introduces a user-visible feature (PLAN-NO-FEATURE-FLAG guard).
# Uses anchored word forms to avoid matching "re-introduce" or "introductory" as launch signals.
_FEATURE_LAUNCH_RE = re.compile(
    r"\bintroduc(?:e|ing|es|ed)\b"
    r"|\bnew\s+feature\b"
    r"|\blaunch(?:es|ing|ed)?\b"
    r"|\broll(?:ing|ed)?\s+out\b"
    r"|\brollout\b"
    r"|\bnew\s+capability\b"
    r"|\bnew\s+endpoint\b"
    r"|\bnew\s+functionality\b"
    r"|\bship(?:ping|ped|s)?\s+(?:the\s+)?(?:new\s+)?feature\b",
    re.IGNORECASE,
)

# Silence tokens: any phased-rollout or feature-flag vocabulary makes the plan safe (PLAN-NO-FEATURE-FLAG).
_FEATURE_FLAG_RE = re.compile(
    r"\bfeature[\s_-]?flag\b"
    r"|\bfeature[\s_-]?toggle\b"
    r"|\bcanary\b"
    r"|\bdark[\s-]launch\w*\b"
    r"|\bblue[\s-]?green\b"
    r"|\bphased[\s-]?rollout\b"
    r"|\bphased[\s-]?deploy\w*\b"
    r"|\bkill[\s_-]switch\b"
    r"|\bpercent(?:age)?\s+of\s+(?:users?|traffic|requests?)\b"
    r"|\btraffic[\s-]?split\b"
    r"|\bflag[\s_-]?(?:gate|guard)\b"
    r"|\blaunch[\s_-]?darkly\b"
    r"|\bgradual[\s-]rollout\b",
    re.IGNORECASE,
)


def _plan_no_feature_flag(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Deployment plan introduces a user-visible feature with no phased-rollout strategy (PLAN-NO-FEATURE-FLAG).

    Amazon Kiro production-readiness and Tessl spec-first require plans that ship a new
    feature to state how the rollout will be staged (feature flags, canary releases,
    dark-launch, blue-green, or percentage-based traffic splits). This is distinct from
    PLAN-MISSING-ROLLBACK (recovery after a bad deploy) and PLAN-MISSING-HEALTH-CHECK
    (detecting a bad deploy via probes). A plan that exposes a new feature to the full user
    base at once forfeits the ability to limit blast radius if the feature malfunctions.
    """
    p = catalog.get("PLAN-NO-FEATURE-FLAG")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard A: deployment vocabulary must be present (reuse existing deploy guard constants).
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    # Guard B: find the first non-fenced line with feature-launch vocabulary.
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    launch_hit: int | None = None
    for i, line in enumerate(lines):
        if not fenced[i] and _FEATURE_LAUNCH_RE.search(line):
            launch_hit = i + 1
            break
    if launch_hit is None:
        return []
    # Silence: any phased-rollout or feature-flag token anywhere in the document.
    if _FEATURE_FLAG_RE.search(art.raw):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "Deployment plan introduces a new feature or capability but has no phased-rollout or feature-flag strategy.",
        line=launch_hit,
    )]


# API-surface vocabulary for PLAN-NO-RATE-LIMITING: REST/GraphQL/gRPC/HTTP endpoints, webhooks, routes.
_API_VOCAB_RE = re.compile(
    r"\bapi\b"
    r"|\brest(?:ful)?\b"
    r"|\bgraphql\b"
    r"|\bgrpc\b"
    r"|\bhttp\s+endpoint\b"
    r"|\bwebhook\b"
    r"|\broute\b",
    re.IGNORECASE,
)

# Silence tokens: any rate-limiting, throttling, quota, or circuit-breaker vocabulary silences the check.
_RATE_LIMIT_SILENCE_RE = re.compile(
    r"rate.?limit"
    r"|throttl"
    r"|\bquota\b"
    r"|\bratelimit\b"
    r"|\brate_limit\b"
    r"|\bapi.?gateway\b"
    r"|\bcircuit.?break"
    r"|\bback.?pressure\b",
    re.IGNORECASE,
)


def _plan_no_rate_limiting(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Deployment plan describes an API surface with no rate-limiting or throttling strategy (PLAN-NO-RATE-LIMITING).

    OWASP API4:2023 Unrestricted Resource Consumption classifies missing rate-limiting as a
    high-severity API security/reliability risk. Tessl's production-readiness gate and Kiro's
    deployment checklist both require a throttling or quota strategy before an API goes live.
    This is distinct from PLAN-MISSING-SECURITY (auth/TLS/secrets), PLAN-THIRD-PARTY-NO-FALLBACK
    (outbound resilience), and PLAN-MISSING-HEALTH-CHECK (readiness probes).
    """
    p = catalog.get("PLAN-NO-RATE-LIMITING")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard A: deployment vocabulary must be present (reuse existing deploy guard constants).
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    # Guard B: API vocabulary must appear on at least one non-fenced line.
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    api_hit: int | None = None
    for i, line in enumerate(lines):
        if not fenced[i] and _API_VOCAB_RE.search(line):
            api_hit = i + 1
            break
    if api_hit is None:
        return []
    # Silence: any rate-limiting, throttling, quota, or circuit-breaker token anywhere in the document.
    if _RATE_LIMIT_SILENCE_RE.search(art.raw):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "Deployment plan describes an API surface but has no rate-limiting, throttling, or quota strategy.",
        line=api_hit,
    )]


# ---------------------------------------------------------------------------
# PLAN-NO-IDEMPOTENCY: retry/reprocess vocab with no idempotency guarantee.
# ---------------------------------------------------------------------------

# Trigger: any non-fenced plan line contains retry/reprocess/at-least-once semantics.
_RETRY_VOCAB_RE = re.compile(
    r"\bretry\b"
    r"|\bretr(?:ies|ied|y)\b"
    r"|\breprocess\w*"
    r"|\bat.?least.?once\b"
    r"|\brequeue\b"
    r"|\breplay\b"
    r"|\bredelivery\b"
    r"|\bresubmit\b"
    r"|\bbackoff\b"
    r"|\bback-off\b",
    re.IGNORECASE,
)

# Silence: idempotency / exactly-once / deduplication vocabulary anywhere in the document.
_IDEMPOTENCY_RE = re.compile(
    r"\bidempoten"
    r"|\bexactly.?once\b"
    r"|\bdeduplicat"
    r"|\bdedupe\b"
    r"|\bunique\b.*\bconstraint\b"
    r"|\bconditional\b.*\bwrite\b",
    re.IGNORECASE,
)


def _plan_no_idempotency(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Deployment plan with retry/reprocess logic but no idempotency guarantee (PLAN-NO-IDEMPOTENCY).

    Any plan that introduces retry semantics (retry, reprocess, at-least-once delivery,
    requeue, replay, resubmit, backoff) without an idempotency strategy has an unaddressed
    failure mode: repeated operations produce duplicate side-effects (double charges, duplicate
    records, repeated emails) that are silent and extremely hard to remediate in production.

    Sources: Amazon Kiro production-readiness gate; Tessl spec-first; ISO 25010 §4.2.1.2
    Fault Tolerance; Twelve-Factor App (stateless, retry-safe processes).
    Distinct from PLAN-ASYNC-NO-DLQ (dead-letter queues) and PLAN-MISSING-ROLLBACK (undo deploys).
    """
    p = catalog.get("PLAN-NO-IDEMPOTENCY")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard: deployment vocabulary must be present (reuse existing deploy guard constants).
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    # Trigger: any non-fenced line mentions retry/reprocess/at-least-once/etc.
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    retry_hit: int | None = None
    for i, line in enumerate(lines):
        if not fenced[i] and _RETRY_VOCAB_RE.search(line):
            retry_hit = i + 1
            break
    if retry_hit is None:
        return []
    # Silence: idempotency / exactly-once / deduplication vocab anywhere in the document.
    if _IDEMPOTENCY_RE.search(art.raw):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "Deployment plan describes retry/reprocess logic but has no idempotency guarantee "
        "or deduplication strategy.",
        line=retry_hit,
    )]


# ---------------------------------------------------------------------------
# PLAN-MISSING-IDEMPOTENCY-STRATEGY: write-operation vocab with no idempotency strategy.
# ---------------------------------------------------------------------------

# Trigger: plan line contains write-operation vocabulary (POST, insert, queue consumer, etc.)
_WRITE_OP_VOCAB_RE = re.compile(
    r"\bPOST\s+/"
    r"|\bcreate\s+endpoint\b"
    r"|\bwrites?\s+to\s+(?:the\s+)?(?:db|database)\b"
    r"|\binserts?\s+(?:into\b|a\b|the\b|new\b)"
    r"|\bmessage\s+consumer\b"
    r"|\bevent\s+handler\b"
    r"|\bqueue\s+worker\b"
    r"|\bwebhook\s+handler\b"
    r"|\bpayment\s+processing\b"
    r"|\bcharge(?:s|d)?\b.*\bcustomer\b"
    r"|\border\s+creation\b"
    r"|\bprocess(?:es|ing)?\s+(?:a\s+)?(?:message|event|payment|order)\b",
    re.IGNORECASE,
)

# Silence: idempotency vocabulary anywhere in the document.
_IDEMPOTENCY_STRATEGY_SILENCE_RE = re.compile(
    r"\bidempoten"
    r"|\bexactly.?once\b"
    r"|\bdeduplicat"
    r"|\bdedupe\b"
    r"|\bat.?most.?once\b"
    r"|\bduplicate\s+detection\b"
    r"|\bx-idempotency\b"
    r"|\bupsert\b"
    r"|\bon\s+conflict\b"
    r"|\bunique\b.*\bconstraint\b"
    r"|\bconditional\b.*\bwrite\b",
    re.IGNORECASE,
)


def _plan_missing_idempotency_strategy(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Plan with write-operation vocabulary but no idempotency strategy (PLAN-MISSING-IDEMPOTENCY-STRATEGY).

    A plan that describes POST endpoints, message consumers, payment processing, or other
    write operations without an idempotency strategy risks duplicate side-effects on retry:
    duplicate charges, duplicate records, repeated notifications.

    Distinct from PLAN-NO-IDEMPOTENCY (fires on retry/reprocess vocab, this fires on write vocab).
    Sources: Kiro production-readiness (Data Integrity), Stripe/AWS idempotency best practices,
    ISO 25010 §8.4.3 Fault Tolerance.
    """
    p = catalog.get("PLAN-MISSING-IDEMPOTENCY-STRATEGY")
    if p is None or not p.applies_to(art.type):
        return []
    has_deploy_section = any(_DEPLOY_SECTION_RE.search(s.title) for s in art.sections)
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    write_hit: int | None = None
    for i, line in enumerate(lines):
        if not fenced[i] and not line.lstrip().startswith("#") and _WRITE_OP_VOCAB_RE.search(line):
            write_hit = i + 1
            break
    if write_hit is None:
        return []
    if _IDEMPOTENCY_STRATEGY_SILENCE_RE.search(art.raw):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "Deployment plan describes write operations (POST endpoints, message consumers, "
        "payment processing) but has no idempotency strategy.",
        line=write_hit,
    )]


# ---------------------------------------------------------------------------
# PLAN-MISSING-CIRCUIT-BREAKER: retry/timeout vocab with no circuit-breaker strategy.
# ---------------------------------------------------------------------------

# Trigger: any non-fenced plan line mentions retry or timeout semantics.
_CIRCUIT_BREAKER_TRIGGER_RE = re.compile(
    r"\bretry\b"
    r"|\bretr(?:ies|ied)\b"
    r"|\bbackoff\b"
    r"|\bback-off\b"
    r"|\btimeout\b"
    r"|\btime-out\b"
    r"|\bmax.?attempt"
    r"|\battempt.?limit\b"
    r"|\bretry.?polic"
    r"|\bexponential.?backoff\b",
    re.IGNORECASE,
)

# Silence: any circuit-breaker / fault-isolation vocabulary anywhere in the document.
_CIRCUIT_BREAKER_SILENCE_RE = re.compile(
    r"circuit.?break"
    r"|\bhystrix\b"
    r"|\bresilience4j\b"
    r"|\bpolly\b"
    r"|\bsentinel\b"
    r"|\bfailsafe\b"
    r"|\bbulkhead\b"
    r"|\bfault.?isol"
    r"|\btimeout.?strateg"
    r"|\bfallback.?strateg"
    r"|\bopen.?state\b"
    r"|\bhalf.?open\b"
    r"|\btripped?\b",
    re.IGNORECASE,
)


def _plan_missing_circuit_breaker(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Deployment plan with retry/timeout logic but no circuit-breaker strategy (PLAN-MISSING-CIRCUIT-BREAKER).

    When a downstream service degrades, unbounded retries without a circuit breaker exhaust
    thread pools and connection limits, causing cascading failures across the whole system.
    Kiro production-readiness gate and Tessl fault-tolerance checklist both require an explicit
    circuit-breaker or fault-isolation strategy for any plan that introduces retry/timeout vocab.

    Sources: Netflix Hystrix; Resilience4j; CNCF Resilience Trail Map; Kiro production gate;
    ISO/IEC 25010:2011 §4.2.1.2 Fault Tolerance.
    Distinct from PLAN-NO-IDEMPOTENCY (retry side-effects) and PLAN-THIRD-PARTY-NO-FALLBACK
    (fallback path absence).
    """
    p = catalog.get("PLAN-MISSING-CIRCUIT-BREAKER")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard: deployment vocabulary must be present.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    # Trigger: any non-fenced, non-heading line contains retry/timeout vocabulary.
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    trigger_hit: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        if line.lstrip().startswith("#"):
            continue
        if _CIRCUIT_BREAKER_TRIGGER_RE.search(line):
            trigger_hit = i + 1
            break
    if trigger_hit is None:
        return []
    # Silence: circuit-breaker vocabulary anywhere in the document.
    if _CIRCUIT_BREAKER_SILENCE_RE.search(art.raw):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "Deployment plan mentions retry or timeout strategy but has no circuit-breaker "
        "or fault-isolation pattern.",
        line=trigger_hit,
    )]


# ---------------------------------------------------------------------------
# PLAN-MISSING-API-DOCUMENTATION: API endpoint vocab with no documentation strategy.
# ---------------------------------------------------------------------------

# Trigger: non-fenced plan line exposes an API endpoint.
_API_ENDPOINT_VOCAB_RE = re.compile(
    r"\bGET\s+/"
    r"|\bPOST\s+/"
    r"|\bPUT\s+/"
    r"|\bPATCH\s+/"
    r"|\bDELETE\s+/"
    r"|\bREST(?:ful)?\s+(?:API|endpoint|service|resource)"
    r"|\bAPI\s+endpoint"
    r"|\bHTTP\s+endpoint"
    r"|\bgraphql\s+(?:API|endpoint|schema|query|mutation)"
    r"|\bgrpc\s+(?:service|endpoint|method|API)"
    r"|\bwebhook\s+endpoint"
    r"|\bAPI\s+route"
    r"|\bHTTP\s+(?:resource|route)"
    r"|\bendpoint\s+(?:GET|POST|PUT|PATCH|DELETE|route|path|URL)"
    r"|\bexpose[sd]?\s+(?:an?\s+)?(?:API|endpoint|REST|HTTP)"
    r"|\bpublishes?\s+(?:an?\s+)?(?:API|endpoint)"
    r"|\bAPI\s+(?:call|request|response|handler)",
    re.IGNORECASE,
)

# Silence: any API documentation vocabulary anywhere in the document.
_API_DOC_SILENCE_RE = re.compile(
    r"\bopenapi\b"
    r"|\bswagger\b"
    r"|\bapi\s+spec(?:ification)?"
    r"|\bapi\s+ref(?:erence)?"
    r"|\bapi\s+doc(?:umentation|s)?"
    r"|\bapi\s+contract\b"
    r"|\bredoc\b"
    r"|\bapi[\s_-]blueprint\b"
    r"|\braml\b"
    r"|\bapidoc\b"
    r"|\bstoplight\b"
    r"|\bapi-docs\b"
    r"|\bapi_docs\b"
    r"|\bgenerate[sd]?\s+(?:the\s+)?(?:API|SDK)\s+(?:docs?|reference|spec)"
    r"|\bdocument(?:ed)?\s+(?:the\s+)?API",
    re.IGNORECASE,
)


def _plan_missing_api_documentation(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Deployment plan exposes API endpoints with no documentation strategy (PLAN-MISSING-API-DOCUMENTATION).

    Undocumented APIs leave the surface contract with consumers unspecified, causing integration
    ambiguity and silent breaking changes. Canon Volere requires fit criteria to be testable and
    documented; Kiro's production-readiness gate requires API contracts to be versioned and
    documented before release; OpenAPI/Swagger best practices require an API spec for every
    deployed endpoint. ISO/IEC 25010 maintainability sub-characteristic requires sufficient
    documentation for the system to be understood and modified.

    Sources: Canon Volere (documented fit criteria); Kiro production-readiness API gate;
    Tessl API quality (documentation completeness); OpenAPI Initiative best practices;
    ISO/IEC 25010:2023 §4.3.3 Maintainability.
    Distinct from PLAN-MISSING-API-VERSIONING (version strategy) and PLAN-NO-INPUT-VALIDATION
    (request schema enforcement).
    """
    p = catalog.get("PLAN-MISSING-API-DOCUMENTATION")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard: deployment vocabulary must be present.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    # Trigger: any non-fenced, non-heading line exposes API endpoint vocabulary.
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    trigger_hit: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        if line.lstrip().startswith("#"):
            continue
        if _API_ENDPOINT_VOCAB_RE.search(line):
            trigger_hit = i + 1
            break
    if trigger_hit is None:
        return []
    # Silence: API documentation vocabulary anywhere in the document.
    if _API_DOC_SILENCE_RE.search(art.raw):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "Deployment plan exposes API endpoints with no API documentation strategy "
        "(OpenAPI/Swagger/API spec/API reference).",
        line=trigger_hit,
    )]


# ---------------------------------------------------------------------------
# PLAN-MISSING-API-CHANGELOG: versioned-API plan with no changelog/migration-guide strategy.
# ---------------------------------------------------------------------------
# Trigger: plan line with API versioning / breaking-change vocabulary.
_API_VERSION_CHANGE_RE = re.compile(
    r"\b/api/v\d"
    r"|\b(?:v1|v2|v3|v4)\b"
    r"|\bbreaking[.\s_-]?change"
    r"|\bbackward[.\s_-]?compat"
    r"|\bdeprecati?on?\b"
    r"|\bdeprecated?\b"
    r"|\bapi[.\s_-]?migration\b"
    r"|\bmajor[.\s_-]?version\b"
    r"|\bapi[.\s_-]?breaking\b",
    re.IGNORECASE,
)

# Silence: any changelog / migration-guide vocabulary anywhere in non-fenced text.
_API_CHANGELOG_SILENCE_RE = re.compile(
    r"\bchangelog\b"
    r"|\bmigration[.\s_-]?guide\b"
    r"|\brelease[.\s_-]?notes?\b"
    r"|\bapi[.\s_-]?release[.\s_-]?notes?\b"
    r"|\bdeprecation[.\s_-]?notice\b"
    r"|\bbreaking[.\s_-]?change[.\s_-]?polic"
    r"|\bapi[.\s_-]?changelog\b"
    r"|\bupgrade[.\s_-]?guide\b"
    r"|\bmigration[.\s_-]?path\b"
    r"|\bno[.\s_-]?breaking[.\s_-]?changes?\b"
    r"|\bnon[.\s_-]?breaking\b"
    r"|\bbackward[.\s_-]?compat[^\n]*guarantee"
    r"|\bsunset[.\s_-]?polic"
    r"|\bdeprecation[.\s_-]?polic",
    re.IGNORECASE,
)


def _plan_missing_api_changelog(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Plan describes a versioned or breaking-change API with no changelog or migration guide
    (PLAN-MISSING-API-CHANGELOG).

    Having a versioning scheme is not enough — consumers need a migration guide, changelog,
    or breaking-change policy to safely adopt the new version. Semver.org, the Google API
    Design Guide, and Zalando RESTful API Guidelines all require an API changelog or
    migration guide whenever breaking changes are introduced.

    Guard: deploy vocabulary present.
    Trigger: ≥1 non-fenced, non-heading plan line contains API versioning / breaking-change vocab.
    Silence: any changelog, migration-guide, release-notes, or sunset-policy vocabulary
             anywhere in the non-fenced document text.
    """
    p = catalog.get("PLAN-MISSING-API-CHANGELOG")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard: must look like a deployment plan.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    # Trigger: versioning / breaking-change vocabulary on a non-fenced, non-heading line.
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    trigger_line: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        if line.lstrip().startswith("#"):
            continue
        if _API_VERSION_CHANGE_RE.search(line):
            trigger_line = i + 1
            break
    if trigger_line is None:
        return []
    # Silence: changelog / migration vocabulary anywhere in non-fenced text.
    non_fenced_text = "\n".join(line for i, line in enumerate(lines) if not fenced[i])
    if _API_CHANGELOG_SILENCE_RE.search(non_fenced_text):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-MISSING-API-CHANGELOG: deployment plan introduces or modifies a versioned "
        "API (breaking changes, deprecations, or multiple API versions) with no changelog "
        "or consumer migration guide. Consumers cannot safely adopt the new version without "
        "knowing what changed and how to migrate. Add an 'API Changelog' or 'Migration "
        "Guide' section covering: (1) a summary of breaking vs. non-breaking changes; "
        "(2) a migration path from the previous version; (3) a deprecation/sunset timeline "
        "for removed endpoints or fields; (4) where the full changelog is published "
        "(CHANGELOG.md, release notes, API portal). "
        "(Semver.org migration expectations; Google API Design Guide §Versioning; "
        "Zalando RESTful API Guidelines #deprecation; Kiro consumer-notification gate).",
        line=trigger_line,
    )]


# ---------------------------------------------------------------------------
# PLAN-MISSING-WEBHOOK-RELIABILITY: webhook vocab with no retry/idempotency/signature strategy.
# ---------------------------------------------------------------------------

# Trigger: any non-fenced plan line mentions webhook delivery vocabulary.
_WEBHOOK_VOCAB_RE = re.compile(
    r"\bwebhook\b"
    r"|\bevent[.\s_-]callback\b"
    r"|\bevent[.\s_-]subscription\b"
    r"|\boutbound[.\s_-]event\b"
    r"|\bdeliver(?:y|s)?[.\s_-]endpoint\b"
    r"|\bcallback[.\s_-](?:url|endpoint)\b"
    r"|\bpush[.\s_-].*endpoint\b",
    re.IGNORECASE,
)

# Silence: any reliability vocabulary for webhook delivery anywhere in the document.
_WEBHOOK_RELIABILITY_SILENCE_RE = re.compile(
    r"\bretry\b"
    r"|\bretr(?:ies|ied)\b"
    r"|\bidempoten"
    r"|\bat.?least.?once\b"
    r"|\bexactly.?once\b"
    r"|\bdelivery[.\s_-]guarantee\b"
    r"|\bwebhook[.\s_-]secret\b"
    r"|\bhmac\b"
    r"|\bsignature[.\s_-]verif"
    r"|\bexponential[.\s_-]backoff\b"
    r"|\back(?:nowledge)?\b",
    re.IGNORECASE,
)


def _plan_missing_webhook_reliability(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Deployment plan mentions webhooks but no retry/idempotency/signature strategy (PLAN-MISSING-WEBHOOK-RELIABILITY).

    Webhook delivery is inherently unreliable: endpoints may be unavailable, time out, or
    return transient errors. Without a retry strategy events are silently lost; without
    idempotency controls a retry causes duplicate side effects; without HMAC signature
    verification the receiver cannot authenticate the sender.

    Sources: Stripe webhook reliability guide; GitHub webhook security docs;
    Twilio webhook delivery; Kiro production-readiness event-delivery gate;
    ISO/IEC 25010:2023 §4.2.1 Reliability.
    Distinct from PLAN-ASYNC-NO-DLQ (message-queue dead-letter queues) and
    PLAN-NO-IDEMPOTENCY (general retry side-effects).
    """
    p = catalog.get("PLAN-MISSING-WEBHOOK-RELIABILITY")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard: deployment vocabulary must be present.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    # Trigger: any non-fenced, non-heading line contains webhook vocabulary.
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    trigger_hit: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        if line.lstrip().startswith("#"):
            continue
        if _WEBHOOK_VOCAB_RE.search(line):
            trigger_hit = i + 1
            break
    if trigger_hit is None:
        return []
    # Silence: reliability vocabulary anywhere in the document.
    if _WEBHOOK_RELIABILITY_SILENCE_RE.search(art.raw):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "Deployment plan mentions webhook delivery but has no retry, idempotency, "
        "or signature-verification strategy.",
        line=trigger_hit,
    )]


# ---------------------------------------------------------------------------
# PLAN-NO-EVENT-SCHEMA: event-driven plan with no event schema/contract strategy.
# ---------------------------------------------------------------------------

# Trigger: any non-fenced plan line contains event-bus / messaging-system vocabulary.
_EVENT_BUS_VOCAB_RE = re.compile(
    r"\bkafka\b"
    r"|\brabbitmq\b"
    r"|\b(?:amazon\s+)?sqs\b"
    r"|\b(?:amazon\s+)?sns\b"
    r"|\bnats\b"
    r"|\beventbridge\b"
    r"|\bpub/?sub\b"
    r"|\bpubsub\b"
    r"|\bactivemq\b"
    r"|\bpulsar\b"
    r"|\bazure[\s_-]service[\s_-]bus\b"
    r"|message[\s_-]queue"
    r"|event[\s_-]bus\b"
    r"|message[\s_-]broker"
    r"|event[\s_-]stream\b"
    r"|event[\s_-]topic\b",
    re.IGNORECASE,
)

# Silence: any event-schema / contract vocabulary anywhere in the document.
_EVENT_SCHEMA_SILENCE_RE = re.compile(
    r"\basyncapi\b"
    r"|\bcloudevents?\b"
    r"|schema[\s_-]registry"
    r"|event[\s_-]schema\b"
    r"|event[\s_-]contract\b"
    r"|message[\s_-]schema\b"
    r"|payload[\s_-]schema\b"
    r"|message[\s_-]format\b"
    r"|\bavro\b"
    r"|protobuf[\s_-]schema"
    r"|json[\s_-]schema",
    re.IGNORECASE,
)


def _plan_no_event_schema(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Deployment plan uses event-driven messaging but no event schema/contract (PLAN-NO-EVENT-SCHEMA).

    Event-driven systems break silently at integration boundaries when producers and
    consumers share no schema contract.  Without an AsyncAPI spec, CloudEvents definition,
    or schema registry entry, a field rename or type change breaks all downstream consumers
    with no compile-time or deploy-time signal.

    Sources: AsyncAPI specification (asyncapi.com); CloudEvents (cloudevents.io);
    Confluent Schema Registry compatibility guide; Kiro production-readiness service-
    contract gate; Tessl contract-first event design; ISO/IEC 25010:2023 Interoperability.
    Distinct from PLAN-MISSING-WEBHOOK-RELIABILITY (HTTP callback delivery) and
    PLAN-ASYNC-NO-DLQ (dead-letter queue for failed deliveries).
    """
    p = catalog.get("PLAN-NO-EVENT-SCHEMA")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard: deployment vocabulary must be present.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    # Trigger: any non-fenced, non-heading line contains event-bus vocabulary.
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    trigger_hit: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        if line.lstrip().startswith("#"):
            continue
        if _EVENT_BUS_VOCAB_RE.search(line):
            trigger_hit = i + 1
            break
    if trigger_hit is None:
        return []
    # Silence: event schema vocabulary anywhere in the document.
    if _EVENT_SCHEMA_SILENCE_RE.search(art.raw):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "Deployment plan uses event-driven messaging (Kafka/SQS/RabbitMQ/…) but "
        "has no event schema or contract strategy (AsyncAPI, CloudEvents, schema registry).",
        line=trigger_hit,
    )]


# ---------------------------------------------------------------------------
# PLAN-NO-MULTI-TENANT-ISOLATION: multi-tenant plan with no tenant data isolation strategy.
# ---------------------------------------------------------------------------

# Trigger: any non-fenced, non-heading plan line contains multi-tenancy vocabulary.
_MULTI_TENANT_VOCAB_RE = re.compile(
    r"\bmulti[_\s-]?tenant(?:s|ed|ing)?\b"
    r"|\bmulti[_\s-]?org(?:anization)?\b"
    r"|\bsaas\s+platform\b"
    r"|\bper[_\s-]tenant\b"
    r"|\btenant[_\s]id\b"
    r"|\btenant\s+id\b"
    r"|\borganization[_\s]id\b"
    r"|\bworkspace\s+isolation\b",
    re.IGNORECASE,
)

# Silence: any tenant isolation strategy vocabulary anywhere in the document.
_MULTI_TENANT_ISOLATION_SILENCE_RE = re.compile(
    r"\brow[_\s-]?level[_\s-]?security\b"
    r"|\brls\b"
    r"|schema[_\s-]per[_\s-]tenant"
    r"|database[_\s-]per[_\s-]tenant"
    r"|tenant[_\s-]?isolation\b"
    r"|data[_\s-]?segregation\b"
    r"|tenant[_\s-]?namespace\b"
    r"|tenant[_\s-]?scope\b"
    r"|tenant[_\s-]?filter\b"
    r"|cell[_\s-]?architecture\b"
    r"|silo[_\s-]?architecture\b",
    re.IGNORECASE,
)


def _plan_no_multi_tenant_isolation(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Multi-tenant deployment plan with no tenant data isolation strategy (PLAN-NO-MULTI-TENANT-ISOLATION).

    Multi-tenant SaaS systems risk cross-tenant data leakage when no isolation strategy
    is documented.  The three canonical strategies are row-level security (RLS),
    schema-per-tenant, and database-per-tenant.  AWS Well-Architected SaaS Lens and
    OWASP Multi-Tenancy Cheat Sheet require explicit isolation boundaries; ISO 27001
    A.9.4 mandates access restrictions on shared systems.
    """
    p = catalog.get("PLAN-NO-MULTI-TENANT-ISOLATION")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard: deployment vocabulary must be present.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    # Trigger: any non-fenced, non-heading line contains multi-tenancy vocabulary.
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    trigger_hit: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        if line.lstrip().startswith("#"):
            continue
        if _MULTI_TENANT_VOCAB_RE.search(line):
            trigger_hit = i + 1
            break
    if trigger_hit is None:
        return []
    # Silence: tenant isolation strategy vocabulary anywhere in the document.
    if _MULTI_TENANT_ISOLATION_SILENCE_RE.search(art.raw):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "Deployment plan references multi-tenant/SaaS vocabulary but has no tenant data "
        "isolation strategy (row-level security, schema-per-tenant, database-per-tenant).",
        line=trigger_hit,
    )]


# ---------------------------------------------------------------------------
# PLAN-NO-GRACEFUL-SHUTDOWN: process stop/restart vocab with no graceful-shutdown strategy.
# ---------------------------------------------------------------------------

# Trigger: any non-fenced plan line mentions process lifecycle stop/restart events.
_PROCESS_STOP_VOCAB_RE = re.compile(
    r"\brestart\b"
    r"|\bstop(?:s|ping|ped)?\b"
    r"|\bshutdown\b"
    r"|\bshut\s+down\b"
    r"|\bterminate\b"
    r"|\bkill(?:ing)?\b"
    r"|\bSIGTERM\b"
    r"|\bSIGKILL\b"
    r"|\brolling\s+(?:update|deploy|restart)\b"
    r"|\bzero[- ]?downtime\b"
    r"|\bblue[- ]?green\b"
    r"|\bcanary\s+deploy\b",
    re.IGNORECASE,
)

# Silence: any graceful-shutdown, connection-drain, or in-flight-request vocabulary silences
# the check anywhere in the document.
_GRACEFUL_SHUTDOWN_RE = re.compile(
    r"\bgraceful(?:ly)?\b"
    r"|\bconnection\s+drain\b"
    r"|\bdrain(?:ing)?\b"
    r"|\bin[- ]?flight\b"
    r"|\blame\s+duck\b"
    r"|\bpre[- ]?stop\b"
    r"|\bshutdown\s+hook\b"
    r"|\blifecycle\s+hook\b"
    r"|\bterminationGracePeriodSeconds\b"
    r"|\bstop\s+timeout\b"
    r"|\bwait(?:ing)?\s+for\s+(?:requests?|connection|job)\b"
    r"|\bfinish(?:ing)?\s+(?:current|in[- ]?flight|outstanding)\b",
    re.IGNORECASE,
)


def _plan_no_graceful_shutdown(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Deployment plan mentions process stop/restart but has no graceful-shutdown strategy
    (PLAN-NO-GRACEFUL-SHUTDOWN).

    Twelve-Factor App Factor VI (Disposability) requires processes to shut down gracefully on
    SIGTERM. Without a graceful-shutdown strategy, rolling deployments drop in-flight requests,
    corrupt in-progress DB transactions, or leave message queues in inconsistent state.
    Amazon Kiro production-readiness checklist requires a stated shutdown strategy for all
    stateful processes. This is distinct from PLAN-MISSING-ROLLBACK (deploy undo),
    PLAN-NO-IDEMPOTENCY (retry safety), and PLAN-NO-RATE-LIMITING (client quota).
    """
    p = catalog.get("PLAN-NO-GRACEFUL-SHUTDOWN")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard: deployment vocabulary must be present (reuse existing deploy guard constants).
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    # Trigger: any non-fenced line contains process-stop/restart vocabulary.
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    stop_hit: int | None = None
    for i, line in enumerate(lines):
        if not fenced[i] and _PROCESS_STOP_VOCAB_RE.search(line):
            stop_hit = i + 1
            break
    if stop_hit is None:
        return []
    # Silence: any graceful-shutdown / connection-drain / in-flight token anywhere in the doc.
    if _GRACEFUL_SHUTDOWN_RE.search(art.raw):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "Deployment plan describes process stop/restart but has no graceful-shutdown strategy.",
        line=stop_hit,
    )]


# ---------------------------------------------------------------------------
# PLAN-NO-BACKUP-STRATEGY: database/persistent-store vocab with no backup or
# disaster-recovery strategy.
# ---------------------------------------------------------------------------

# Trigger: any non-fenced plan line mentions a database or persistent data store.
_DB_STORE_VOCAB_RE = re.compile(
    r"\bpostgres(?:ql)?\b"
    r"|\bmysql\b"
    r"|\bmariadb\b"
    r"|\bmongodb?\b"
    r"|\bredis\b"
    r"|\bcassandra\b"
    r"|\bdynamodb\b"
    r"|\baurora\b"
    r"|\brds\b"
    r"|\belasticsearch\b"
    r"|\bopensearch\b"
    r"|\bneo4j\b"
    r"|\bcouchdb\b"
    r"|\bfirestore\b"
    r"|\bcockroachdb\b"
    r"|\bdatabase\b"
    r"|\bdata[- ]?store\b"
    r"|\bdata[- ]?volume\b"
    r"|\bpersistent\s+(?:storage|volume|disk)\b"
    r"|\bblob\s+storage\b"
    r"|\bobject\s+storage\b"
    r"|\bs3\s+bucket\b"
    r"|\bgcs\s+bucket\b"
    r"|\bazure\s+blob\b",
    re.IGNORECASE,
)

# Silence: any backup / restore / disaster-recovery vocabulary anywhere in the document.
# NOTE: bare 'recovery' and 'replica' are intentionally excluded — they are too broad
# ('disaster recovery are out of scope' would silence; MongoDB 'replica set' is not backup).
_BACKUP_RECOVERY_RE = re.compile(
    r"\bbackup\b"
    r"|\bback[- ]?up\b"
    r"|\brestore\b"
    r"|\bdisaster[- ]?recov\w*"
    r"|\bdata\s+recov\w*"
    r"|\bpoint[- ]?in[- ]?time\b"
    r"|\bpitr\b"
    r"|\bsnapshot\b"
    r"|\b(?:pg_dump|mysqldump)\b"
    r"|\brpo\b"
    r"|\brto\b"
    r"|\bretention\s+polic\w*"
    r"|\barchive\b"
    r"|\breplication\s+factor\b"
    r"|\bcross[- ]?region\b"
    r"|\bgeo[- ]?redundan\w*"
    r"|\bfailover\b"
    r"|\bstandby\s+replica\b"
    r"|\bdr\s+replica\b",
    re.IGNORECASE,
)


def _plan_no_backup_strategy(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Deployment plan mentions a database or persistent data store but has no
    backup/disaster-recovery strategy (PLAN-NO-BACKUP-STRATEGY).

    ISO/IEC 25010:2023 §4.2.1.4 and AWS Well-Architected REL-9 both require a stated
    backup and recovery strategy for any persistent data store in a deployment plan.
    Amazon Kiro production-readiness checklist mandates RPO, RTO, and restore procedures
    for every database-bearing plan. This is distinct from PLAN-MISSING-MIGRATION
    (schema change strategy) and PLAN-MISSING-ROLLBACK (deploy undo).
    """
    p = catalog.get("PLAN-NO-BACKUP-STRATEGY")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard: deployment vocabulary must be present.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    # Trigger: any non-fenced line mentions a database or persistent data store.
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    db_hit: int | None = None
    for i, line in enumerate(lines):
        if not fenced[i] and _DB_STORE_VOCAB_RE.search(line):
            db_hit = i + 1
            break
    if db_hit is None:
        return []
    # Silence: any backup/restore/disaster-recovery/snapshot token anywhere in the doc.
    if _BACKUP_RECOVERY_RE.search(art.raw):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "Deployment plan mentions a database or persistent data store but has no "
        "backup or disaster-recovery strategy.",
        line=db_hit,
    )]


# PLAN-MISSING-DATA-BACKUP-VERIFY: plan mentions backup but no restore-verification step.
# ---------------------------------------------------------------------------

# Trigger: non-fenced, non-heading plan line mentions backup vocabulary.
_BACKUP_VOCAB_RE = re.compile(
    r"\bbackups?\b"
    r"|\bback[- ]?ups?\b"
    r"|\bsnapshots?\b"
    r"|\bpg_dump\b"
    r"|\bmysqldump\b"
    r"|\bmongodump\b"
    r"|\brdb\s+snapshots?\b"
    r"|\bwal\s+archive\b"
    r"|\bvelero\b"
    r"|\brestic\b",
    re.IGNORECASE,
)

# Silence: any restore-testing / verification vocabulary anywhere in the document.
_BACKUP_VERIFY_SILENCE_RE = re.compile(
    r"\brestore\s+test\w*"
    r"|\brecovery\s+test\w*"
    r"|\bbackup\s+verif\w*"
    r"|\bvalidate\s+backup\b"
    r"|\btest\s+restore\b"
    r"|\bbackup\s+drill\b"
    r"|\bdr\s+drill\b"
    r"|\brestore\s+procedure\b"
    r"|\bbackup\s+rotation\b"
    r"|\brecovery\s+validation\b"
    r"|\bpoint[- ]?in[- ]?time\s+restore\b"
    r"|\bpitr\b",
    re.IGNORECASE,
)


def _plan_missing_data_backup_verify(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Deployment plan mentions a backup strategy but provides no vocabulary for
    backup verification or restore testing (PLAN-MISSING-DATA-BACKUP-VERIFY).

    Having a backup plan without evidence the restore works is a production risk.
    Kiro production-readiness checklist and NIST SP 800-34 Rev.1 §3.4.3 both
    require documented restore-testing procedures.
    """
    p = catalog.get("PLAN-MISSING-DATA-BACKUP-VERIFY")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard: deployment vocabulary must be present.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    # Trigger: at least one non-fenced, non-heading line mentions backup vocab.
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    trigger_line: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        if line.lstrip().startswith("#"):
            continue
        if _BACKUP_VOCAB_RE.search(line):
            trigger_line = i + 1
            break
    if trigger_line is None:
        return []
    # Silence: any restore-verification vocabulary anywhere in the document.
    if _BACKUP_VERIFY_SILENCE_RE.search(art.raw):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "Deployment plan mentions a backup strategy but has no restore-verification "
        "or recovery-testing step.",
        line=trigger_line,
    )]


# PLAN-NO-DATA-RETENTION: deployment plan mentions persistent storage but has no
# data-retention, TTL, purge, or deletion-policy statement.
# ---------------------------------------------------------------------------

# Trigger: non-fenced plan lines mentioning storage-related vocab. ≥2 hits required.
_PLAN_STORAGE_VOCAB_RE = re.compile(
    r"\bpostgres(?:ql)?\b"
    r"|\bmysql\b"
    r"|\bmariadb\b"
    r"|\bmongodb?\b"
    r"|\bredis\b"
    r"|\bcassandra\b"
    r"|\bdynamodb\b"
    r"|\bdatabase\b"
    r"|\bdata[- ]?store\b"
    r"|\bpersist(?:ence|ed)?\b"
    r"|\brecords?\b"
    r"|\blogs?\b"
    r"|\bblob\b"
    r"|\bs3\b"
    r"|\bbucket\b"
    r"|\btable\b"
    r"|\bappend[- ]?only\b"
    r"|\bevent[- ]?store\b",
    re.IGNORECASE,
)

# Silence: any retention / TTL / purge vocabulary anywhere in the document.
# Use \w* suffix where past-tense forms (purged, archived, expired) must match.
_PLAN_RETENTION_RE = re.compile(
    r"\bretenti(?:on|on[- ]period)\b"
    r"|\bttl\b"
    r"|\btime[- ]?to[- ]?live\b"
    r"|\bpurge\w*"          # purge, purged, purging, purges
    r"|\bdeletion[- ]?polic\w*"
    r"|\bdata[- ]?lifecycle\b"
    r"|\barchiv\w+"         # archive, archival, archived, archiving
    r"|\bexpir\w+"          # expire, expiry, expiration, expired, expires
    r"|\bdata[- ]?age\b"
    r"|\bauto[- ]?delete\w*"
    r"|\brotate[- ]?logs?\w*",  # rotate, rotation, rotated
    re.IGNORECASE,
)


def _plan_no_data_retention(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Deployment plan mentions persistent storage but has no data-retention policy
    (PLAN-NO-DATA-RETENTION).

    Kiro's Production Readiness Review mandates a 'Data Lifecycle' gate: every service
    that stores data must document retention periods, purge schedules, and archival rules.
    Without a retention policy, services accumulate unbounded storage, unintentionally
    retain PII past legal obligations (GDPR Art. 5(1)(e) storage-limitation; ISO/IEC
    27001:2022 A.8.10), and fail compliance audits.

    This is distinct from PLAN-NO-BACKUP-STRATEGY (disaster-recovery restore),
    PLAN-MISSING-MIGRATION (schema change strategy), and SPEC-MISSING-PII-HANDLING
    (privacy/encryption in spec).

    Guard: ≥2 non-fenced lines match storage-vocab regex (prevents false positives on
    plans that merely mention a datastore in passing with no lifecycle concern).
    Silence: any retention-vocab token anywhere in the document.
    Applies to plan artifacts only.
    """
    p = catalog.get("PLAN-NO-DATA-RETENTION")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)

    # Collect non-fenced storage-vocab hits; need ≥2 to fire.
    storage_hits: list[int] = []  # 1-indexed line numbers
    for i, line in enumerate(lines):
        if not fenced[i] and _PLAN_STORAGE_VOCAB_RE.search(line):
            storage_hits.append(i + 1)
            if len(storage_hits) >= 2:
                break

    if len(storage_hits) < 2:
        return []

    # Silence: any retention/TTL/purge vocabulary anywhere in the document.
    if _PLAN_RETENTION_RE.search(art.raw):
        return []

    return [
        _from_pitfall(
            p,
            art.path,
            "PLAN-NO-DATA-RETENTION: plan references persistent storage but states no "
            "data-retention period, TTL, purge schedule, or archival policy. "
            "Add a Data Lifecycle section documenting how long each store's data is "
            "kept and how it is removed (e.g. 'events purged after 90 days', "
            "'session tokens TTL 24 h', 'S3 objects archived to Glacier after 30 days').",
            line=1,
        )
    ]


# ---------------------------------------------------------------------------
# PLAN-MISSING-DR-STRATEGY: production database deployment plan with no
# disaster-recovery strategy (RPO/RTO/failover/multi-AZ).
# ---------------------------------------------------------------------------

# Trigger: relational-DB vocabulary on a non-fenced, non-heading plan line.
_RELATIONAL_DB_RE = re.compile(
    r"\bpostgres(?:ql)?\b"
    r"|\bmysql\b"
    r"|\bmariadb\b"
    r"|\baurora\b"
    r"|\brds\b"
    r"|\bsql\s+server\b"
    r"|\bcockroachdb\b"
    r"|\btidb\b"
    r"|\bdatabase\b"
    r"|\b(?<!\w)db(?!\w)",
    re.IGNORECASE,
)

# Trigger: production-deploy indicator anywhere in the document.
# Named _DR_PROD_INDICATOR_RE to avoid conflict with _PROD_DEPLOY_RE at line ~6505.
_DR_PROD_INDICATOR_RE = re.compile(
    r"\bproduction\b"
    r"|\bprod\s+deploy\b"
    r"|\bgo[- ]live\b",
    re.IGNORECASE,
)

# Silence: DR vocabulary anywhere in the document.
_DR_VOCAB_RE = re.compile(
    r"\b(?:dr)\b"
    r"|\bdisaster[- ]?recovery\b"
    r"|\brpo\b"
    r"|\brto\b"
    r"|\bfailover\b"
    r"|\bmulti[- ]az\b"
    r"|\bmulti[- ]region\b"
    r"|\bsecondary\s+region\b"
    r"|\bstandby\b"
    r"|\bgeo[- ]redundan\w*"
    r"|\breplica(?:\s+across|\s+in)\b"
    r"|\brecovery\s+point\b"
    r"|\brecovery\s+time\b"
    r"|\bdr\s+plan\b",
    re.IGNORECASE,
)


def _plan_missing_dr_strategy(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Production database deployment plan with no disaster-recovery strategy
    (PLAN-MISSING-DR-STRATEGY).

    Kiro production-readiness gates require an explicit DR strategy; ISO/IEC 25010:2023
    Availability sub-characteristic mandates mean-time-to-recover planning; AWS
    Well-Architected REL09 requires defined RTO/RPO for each workload. Distinct from
    PLAN-MISSING-ROLLBACK (deploy pipeline failures), PLAN-NO-BACKUP-STRATEGY (data
    preservation), and PLAN-MISSING-HEALTH-CHECK (instance failure detection).
    """
    p = catalog.get("PLAN-MISSING-DR-STRATEGY")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard: deployment vocabulary.
    has_deploy_section = any(_DEPLOY_SECTION_RE.search(s.title) for s in art.sections)
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    # Guard: production-deploy indicator anywhere in the doc.
    if not _DR_PROD_INDICATOR_RE.search(art.raw):
        return []
    # Trigger: first non-fenced, non-heading relational-DB line.
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    db_hit: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        if line.lstrip().startswith("#"):
            continue
        if _RELATIONAL_DB_RE.search(line):
            db_hit = i + 1
            break
    if db_hit is None:
        return []
    # Silence: DR vocabulary present anywhere in the doc.
    if _DR_VOCAB_RE.search(art.raw):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "Deployment plan provisions a production relational database but has no "
        "disaster-recovery strategy — no RPO, RTO, failover, multi-AZ, multi-region, "
        "standby, or geo-redundancy mention. Add a DR Strategy section with RTO, RPO, "
        "and failover mechanism.",
        line=db_hit,
    )]


# ---------------------------------------------------------------------------
# PLAN-AUTH-WITHOUT-AUTHZ: deployment plan has authentication vocabulary but no
# authorization vocabulary (OWASP API1:2023 Broken Object Level Authorization).
# ---------------------------------------------------------------------------

# Trigger: non-fenced plan line mentions authentication concepts.
_AUTHN_VOCAB_RE = re.compile(
    r"\blogin\b"
    r"|\bsign[- ]?in\b"
    r"|\bsign[- ]?up\b"
    r"|\bregistr(?:ation|er|ation\s+flow)\b"
    r"|\bauthentication\b"
    r"|\bauthenticate\b"
    r"|\bpassword\b"
    r"|\bcredential[s]?\b"
    r"|\bjwt\b"
    r"|\boauth\b"
    r"|\bsaml\b"
    r"|\bsso\b"
    r"|\bsession[- ]?token[s]?\b"
    r"|\bbearer[- ]?token[s]?\b"
    r"|\bapi[- ]?key[s]?\b",
    re.IGNORECASE,
)

# Silence: any authorization concept anywhere in the document.
_AUTHZ_VOCAB_RE = re.compile(
    r"\bauthoriz(?:ation|e|ing)\b"
    r"|\bauthoris(?:ation|e|ing)\b"
    r"|\brbac\b"
    r"|\brole[- ]?based\b"
    r"|\baccess[- ]?control\b"
    r"|\b\bacl\b"
    r"|\bpermission[s]?\b"
    r"|\bprivilege[s]?\b"
    r"|\bleast[- ]?privilege\b"
    r"|\bentitlement[s]?\b"
    r"|\bpolicy[- ]?decision\b"
    r"|\bpolicy[- ]?enforcement\b"
    r"|\b(?:pep|pdp)\b"
    r"|\b(?:opa|casbin|spring[- ]?security|aws[- ]?iam|iam[- ]?policy|iam[- ]?role)\b",
    re.IGNORECASE,
)


def _plan_auth_without_authz(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Deployment plan mentions authentication but has no authorization strategy
    (PLAN-AUTH-WITHOUT-AUTHZ).

    OWASP API1:2023 (Broken Object Level Authorization) is the #1 API security risk.
    OWASP ASVS 4.0 §4 separates Authentication (identity verification) from Authorization
    (access decisions). A plan that implements JWT/OAuth/login but never discusses roles,
    permissions, or access-control policies ships without authorization controls — the
    most common source of privilege-escalation and data-leakage CVEs.

    This is distinct from PLAN-MISSING-SECURITY, which fires when ALL security vocabulary
    is absent. Once any auth token appears, PLAN-MISSING-SECURITY is silent; this check
    specifically surfaces the authn/authz gap within an otherwise auth-aware plan.

    Guard: deploy vocabulary must be present.
    Trigger: ≥1 non-fenced line has authentication vocabulary.
    Silence: any authorization vocabulary anywhere in the document.
    """
    p = catalog.get("PLAN-AUTH-WITHOUT-AUTHZ")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard: must look like a deployment plan.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    # Trigger: find first non-fenced line with authentication vocab.
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    authn_hit: int | None = None
    for i, line in enumerate(lines):
        if not fenced[i] and _AUTHN_VOCAB_RE.search(line):
            authn_hit = i + 1
            break
    if authn_hit is None:
        return []
    # Silence: any authorization vocabulary anywhere in the document.
    if _AUTHZ_VOCAB_RE.search(art.raw):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-AUTH-WITHOUT-AUTHZ: plan describes authentication (login/JWT/OAuth/session) "
        "but states no authorization strategy (no RBAC, ACL, role, permission, or "
        "access-control vocabulary). Add an Authorization section covering the access "
        "model, role definitions, and per-endpoint enforcement (OWASP API1:2023).",
        line=authn_hit,
    )]


# ---------------------------------------------------------------------------
# PLAN-NO-CACHING-STRATEGY
# ---------------------------------------------------------------------------
_CACHE_VOCAB_RE = re.compile(
    r"\bredis\b"
    r"|\bmemcach(?:ed)?\b"
    r"|\bcdn\b"
    r"|(?<!un)cach(?:e[sd]?|ing)\b"
    r"|\bvarnish\b"
    r"|\bnginx[- ]?cache\b"
    r"|\bedge[- ]cache\b"
    r"|\bcache[- ]layer\b"
    r"|\bcloudfront\b"
    r"|\bcloudflare\b",
    re.IGNORECASE,
)

# Silence: any cache-management strategy token found anywhere in the document.
_CACHE_STRATEGY_RE = re.compile(
    r"cache[- ]?invalid"
    r"|cache[- ]?bust"
    r"|\bttl\b"
    r"|time[- ]?to[- ]?live"
    r"|\bevict"
    r"|expir[yi]"
    r"|\bstale\b"
    r"|warm[- ]?up"
    r"|\bpurge\b"
    r"|write[- ]?through"
    r"|write[- ]?back"
    r"|write[- ]?around"
    r"|read[- ]?through"
    r"|\bcache[- ]?key\b"
    r"|\bmax[- ]?age\b"
    r"|\bcache[- ]?control\b"
    r"|cache[- ]?hit"
    r"|cache[- ]?miss"
    r"|cache[- ]?bypass"
    r"|cache[- ]?strategy",
    re.IGNORECASE,
)


def _plan_no_caching_strategy(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Deployment plan mentions a caching layer but has no invalidation/TTL/eviction strategy
    (PLAN-NO-CACHING-STRATEGY).

    A caching layer without an explicit strategy for invalidation, TTL, or eviction is a
    common source of stale-data bugs, cache-stampede incidents, and compliance failures.
    Tessl (infrastructure-drift prevention) and the Twelve-Factor App require stateless
    processes to document how backing caches are managed. ISO 25010 Reliability mandates
    that served data reflects the authoritative store.

    Guard: deploy vocabulary must be present.
    Trigger: ≥1 non-fenced plan line mentions a caching technology (Redis, CDN, Varnish…).
    Silence: any cache-management term (TTL, invalidate, evict, stale, write-through…)
             appears anywhere in the non-fenced document.
    """
    p = catalog.get("PLAN-NO-CACHING-STRATEGY")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard: must look like a deployment plan.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    # Trigger: find first non-fenced line with cache vocabulary.
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    cache_hit: int | None = None
    for i, line in enumerate(lines):
        if not fenced[i] and _CACHE_VOCAB_RE.search(line):
            cache_hit = i + 1
            break
    if cache_hit is None:
        return []
    # Silence: any cache-management strategy appears anywhere in the document.
    non_fenced_text = "\n".join(
        line for i, line in enumerate(lines) if not fenced[i]
    )
    if _CACHE_STRATEGY_RE.search(non_fenced_text):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-NO-CACHING-STRATEGY: plan introduces a caching layer (Redis/CDN/Varnish/…) "
        "but states no cache-invalidation, TTL, or eviction strategy. Without a lifecycle "
        "plan, stale data is silently served and cache-stampede events can overwhelm the "
        "origin. Add a Cache Strategy section covering invalidation trigger, TTL/eviction "
        "policy, and fallback behaviour on cache miss (Tessl, Twelve-Factor, ISO 25010).",
        line=cache_hit,
    )]


# ---------------------------------------------------------------------------
# PLAN-MISSING-API-VERSIONING: plan introduces/modifies an API with no versioning strategy.
# ---------------------------------------------------------------------------

# Trigger: non-fenced plan line with API-change vocabulary.
_API_CHANGE_VOCAB_RE = re.compile(
    r"\bnew\s+(?:api\s+)?endpoint\b"
    r"|\badd(?:ing|s)?\s+(?:a\s+)?(?:rest(?:ful)?|http|api|new)\s+(?:endpoint|route|api)\b"
    r"|\b(?:expos(?:es?|ing)|introduc(?:es?|ing)|publish(?:es|ing)?)\b[^\n]*\b(?:api|endpoint|route)\b"
    r"|\b(?:modif(?:y|ies|ied|ying)|chang(?:e[sd]?|ing))\b[^\n]*\b(?:api|endpoint|contract)\b"
    r"|\b(?:api|endpoint|route)\b[^\n]*\b(?:add|creat|updat|remov|delet)",
    re.IGNORECASE,
)

# Silence: any API versioning or compatibility vocabulary silences the check.
_API_VERSION_RE = re.compile(
    r"/v\d+"
    r"|api[- ]?version"
    r"|x-api-version"
    r"|version\s+header"
    r"|\bsemver\b"
    r"|\bdeprecati?on?\b"
    r"|\bdeprecated?\b"
    r"|\bbackward[- ]?compat"
    r"|\bforward[- ]?compat"
    r"|\bbreaking[- ]?change"
    r"|\bcontract[- ]?test"
    r"|\bconsumer[- ]?driven\b",
    re.IGNORECASE,
)


def _plan_missing_api_versioning(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Deployment plan introduces or modifies an API with no versioning strategy
    (PLAN-MISSING-API-VERSIONING).

    OpenSpec and Spec-Kit require version-stable API contracts. ISO/IEC/IEEE 29148:2018
    §5.2.7 (compatibility) and Tessl's consumer-contract stability principle require that
    any API-change plan state a versioning scheme and deprecation timeline. Without a
    versioning strategy a single breaking change silently breaks every downstream consumer.

    Guard: deploy vocabulary must be present.
    Trigger: ≥1 non-fenced plan line matches API-change vocabulary.
    Silence: any versioning or backward-compat token anywhere in the document.
    """
    p = catalog.get("PLAN-MISSING-API-VERSIONING")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard: must look like a deployment plan.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    # Trigger: find first non-fenced line with API-change vocabulary.
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    api_change_hit: int | None = None
    for i, line in enumerate(lines):
        if not fenced[i] and _API_CHANGE_VOCAB_RE.search(line):
            api_change_hit = i + 1
            break
    if api_change_hit is None:
        return []
    # Silence: any versioning or compatibility vocabulary anywhere in the document.
    non_fenced_text = "\n".join(line for i, line in enumerate(lines) if not fenced[i])
    if _API_VERSION_RE.search(non_fenced_text):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-MISSING-API-VERSIONING: plan introduces or modifies an API endpoint but "
        "states no versioning strategy (URL prefix /vN, Accept-version header, semver, "
        "deprecation timeline, backward-compat commitment). Without a versioning policy "
        "a single breaking change silently breaks every downstream consumer. Add an API "
        "Versioning section covering the scheme, breaking-change policy, and sunset plan "
        "(OpenSpec, Spec-Kit, ISO 29148 §5.2.7, Tessl consumer-contract stability).",
        line=api_change_hit,
    )]


# ---------------------------------------------------------------------------
# PLAN-MISSING-SLO: plan for user-facing service with no SLO/availability target.
# ---------------------------------------------------------------------------

# Trigger: user-facing vocabulary — user/customer/client AND service/api/endpoint/web/dashboard.
_SLO_USER_SIGNAL_RE = re.compile(
    r"\b(?:user[s]?|customer[s]?|client[s]?)\b",
    re.IGNORECASE,
)
_SLO_SERVICE_SIGNAL_RE = re.compile(
    r"\b(?:service|api|endpoint|web[- ]?app|dashboard|portal|ui|frontend|front[- ]end)\b",
    re.IGNORECASE,
)

# Silence: any SLO vocabulary anywhere in the document.
_SLO_VOCAB_RE = re.compile(
    r"\bslo\b"
    r"|\bsla\b"
    r"|service[- ]level"
    r"|\buptime\b"
    r"|\bavailability\b"
    r"|\berror[- ]?budget\b"
    r"|\breliability[- ]target\b"
    r"|99[.]9|99[.]99|99[.]999"
    r"|\bp99\b"
    r"|\bp95\b"
    r"|\bpercentile\b"
    r"|\blatency[- ]target\b"
    r"|\btarget[- ]latency\b"
    r"|\bfour[- ]nines?\b"
    r"|\bfive[- ]nines?\b",
    re.IGNORECASE,
)


def _plan_missing_slo(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Deployment plan for a user-facing service with no SLO/availability target
    (PLAN-MISSING-SLO).

    Google SRE Book and MAQA require every user-facing service deployment to state
    an explicit SLO (availability, latency, error-rate). ISO/IEC/IEEE 29148:2018 §5.2.3
    (verifiability) applies: an operational requirement with no measurable threshold
    cannot be verified. Without an SLO there is no objective criterion for alerting,
    on-call escalation, or post-incident review.

    Guard: deploy vocabulary present + user-facing signal (user/customer/client +
           service/API/endpoint/web/dashboard).
    Silence: any SLO vocabulary present anywhere in the document.
    """
    p = catalog.get("PLAN-MISSING-SLO")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard: must look like a deployment plan.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    non_fenced_text = "\n".join(line for i, line in enumerate(lines) if not fenced[i])
    # Guard: must mention both a user-type actor and a service component.
    if not _SLO_USER_SIGNAL_RE.search(non_fenced_text):
        return []
    if not _SLO_SERVICE_SIGNAL_RE.search(non_fenced_text):
        return []
    # Silence: any SLO vocabulary present.
    if _SLO_VOCAB_RE.search(non_fenced_text):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-MISSING-SLO: deployment plan for a user-facing service states no "
        "Service Level Objective (SLO), availability target, or reliability budget. "
        "Without an SLO there is no objective threshold for alerting, on-call "
        "escalation, or post-incident review. Add an SLO section stating at least "
        "one measurable target — e.g., '99.9% availability, p99 latency ≤ 300 ms, "
        "error rate < 0.1%' — and the error budget that follows from it "
        "(Google SRE Book, MAQA, ISO 29148 §5.2.3).",
        line=1,
    )]


# ---------------------------------------------------------------------------
# PLAN-NO-SECRETS-MANAGEMENT: plan references secrets/credentials with no
# secrets-management strategy (Vault, Secrets Manager, etc.).
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# PLAN-CONTAINER-NO-RESOURCE-LIMITS — containerised plan with no resource limits.
# ---------------------------------------------------------------------------

# Trigger: container/orchestration vocabulary on non-fenced non-heading plan lines.
_CONTAINER_VOCAB_RE = re.compile(
    r"\bdocker\b"
    r"|\bcontainer\s+image\b"
    r"|\bcontaineris[e|i]d\b"
    r"|\bkubernetes\b"
    r"|\bk8s\b"
    r"|\bpod\b"
    r"|\bhelm\s+chart\b"
    r"|\bhelm\s+release\b"
    r"|\bdeployment\.yaml\b"
    r"|\bkustomize\b"
    r"|\boci\s+image\b",
    re.IGNORECASE | re.VERBOSE,
)

# Silence: resource limits/requests vocabulary anywhere in non-fenced text.
_RESOURCE_LIMITS_RE = re.compile(
    r"resources?\.limits"
    r"|resources?\.requests"
    r"|\bcpu\s+limit"
    r"|\bmemory\s+limit"
    r"|\blimits\s*:"
    r"|\brequests\s*:"
    r"|\b--cpu\b"
    r"|\b--memory\b"
    r"|\bmem_limit\b"
    r"|\bcpu_shares\b"
    r"|\bulimit\b",
    re.IGNORECASE,
)


def _plan_container_no_resource_limits(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Containerised deployment plan with no resource limits (PLAN-CONTAINER-NO-RESOURCE-LIMITS).

    Kiro production-readiness gate and Tessl require CPU/memory resource limits on
    every container before the workload ships to production. A container without
    limits can exhaust node capacity and trigger cascading OOM kills.

    Guard: deploy vocabulary present (_DEPLOY_VOCAB_RE/_DEPLOY_SECTION_RE).
    Container-vocab guard: ≥1 non-fenced non-heading line matches container/orchestration vocab.
    Silence: any resource-limits vocabulary present anywhere in non-fenced text.
    """
    p = catalog.get("PLAN-CONTAINER-NO-RESOURCE-LIMITS")
    if p is None or not p.applies_to(art.type):
        return []
    # Deploy guard.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    non_fenced_text = "\n".join(line for i, line in enumerate(lines) if not fenced[i])
    # Silence: resource limits/requests mentioned anywhere.
    if _RESOURCE_LIMITS_RE.search(non_fenced_text):
        return []
    # Container-vocab trigger: find first matching non-fenced non-heading line.
    trigger_line: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        if line.lstrip().startswith("#"):
            continue
        if _CONTAINER_VOCAB_RE.search(line):
            trigger_line = i + 1
            break
    if trigger_line is None:
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-CONTAINER-NO-RESOURCE-LIMITS: deployment plan references containers or "
        "Kubernetes/Helm/Docker workloads but specifies no CPU or memory resource limits "
        "or requests. Add 'resources.limits' and 'resources.requests' to every container "
        "spec to prevent runaway processes from exhausting node capacity "
        "(Kiro production-readiness, Tessl, CNCF production checklist, ISO 25010 Capacity).",
        line=trigger_line,
    )]


# PLAN-NO-MULTI-REPLICA — container/K8s plan with no replica count or HA strategy.
# ---------------------------------------------------------------------------

# Trigger: container/K8s orchestration vocabulary (broader than _CONTAINER_VOCAB_RE).
_MULTI_REPLICA_K8S_VOCAB_RE = re.compile(
    r"\bkubernetes\b"
    r"|\bk8s\b"
    r"|\bpod\b"
    r"|\bhelm\s+(?:chart|install|deploy|release)\b"
    r"|\bdeployment\.yaml\b"
    r"|\bkustomize\b"
    r"|\boci\s+image\b"
    r"|\bcontainer\s+image\b"
    r"|\becs\s+(?:task|service|cluster)\b"
    r"|\baws\s+fargate\b"
    r"|\bgoogle\s+cloud\s+run\b"
    r"|\bazure\s+container\b"
    r"|\bdocker\s+(?:compose|swarm)\b",
    re.IGNORECASE | re.VERBOSE,
)

# Silence: any replica-count or HA vocabulary anywhere in non-fenced text.
_MULTI_REPLICA_SILENCE_RE = re.compile(
    r"\breplicas?\b"
    r"|\breplicacount\b"
    r"|\bdesired[\s_-]?count\b"
    r"|\bmin(?:imum)?[\s_-]?replicas?\b"
    r"|\bmax(?:imum)?[\s_-]?replicas?\b"
    r"|\binstance[\s_-]?count\b"
    r"|\bnum[\s_-]?instances?\b"
    r"|\b(?<![a-z])ha(?![a-z])\b"
    r"|\bhigh[\s_-]?availability\b"
    r"|\b(?<![a-z])hpa(?![a-z])\b"
    r"|\bhorizontal[\s_-]?pod[\s_-]?autoscaler\b"
    r"|\bauto[\s_-]?scal(?:e|ing)\b"
    r"|\b(?<![a-z])asg(?![a-z])\b"
    r"|\bmulti[\s_-]?instance\b"
    r"|\bmulti[\s_-]?replica\b"
    r"|\bredundan(?:cy|t)\b"
    r"|\bactive[\s_-]?active\b"
    r"|\bactive[\s_-]?passive\b",
    re.IGNORECASE,
)


def _plan_no_multi_replica(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Container/K8s deployment plan with no replica count or HA strategy (PLAN-NO-MULTI-REPLICA).

    A single-replica container deployment is a SPOF: rolling updates, node evictions, and
    pod crashes cause full downtime until the replacement starts. CNCF Production Readiness
    Checklist requires multiple instances; AWS Well-Architected REL-10 and Google SRE Book
    Chapter 26 both mandate ≥2 replicas for user-facing workloads. Kiro's HA gate fires when
    no replica count or HA strategy appears in a containerised plan.

    Guard: deploy vocabulary present AND ≥1 non-fenced non-heading line matches K8s/container vocab.
    Silence: any replica/HA vocabulary present anywhere in non-fenced text.
    """
    p = catalog.get("PLAN-NO-MULTI-REPLICA")
    if p is None or not p.applies_to(art.type):
        return []
    # Deploy guard.
    has_deploy_section = any(_DEPLOY_SECTION_RE.search(s.title) for s in art.sections)
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    non_fenced_text = "\n".join(line for i, line in enumerate(lines) if not fenced[i])
    # Silence: any HA/replica vocab anywhere in non-fenced text.
    if _MULTI_REPLICA_SILENCE_RE.search(non_fenced_text):
        return []
    # K8s-vocab trigger: find first matching non-fenced non-heading line.
    trigger_line: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        if line.lstrip().startswith("#"):
            continue
        if _MULTI_REPLICA_K8S_VOCAB_RE.search(line):
            trigger_line = i + 1
            break
    if trigger_line is None:
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-NO-MULTI-REPLICA: deployment plan uses containers or Kubernetes/ECS "
        "but specifies no replica count, HPA, or high-availability strategy. "
        "A single-replica deployment is a SPOF during rolling updates and node evictions. "
        "Add 'replicas: N' (≥2) or an HPA to prevent zero-availability gaps "
        "(CNCF Production Readiness Checklist, AWS Well-Architected REL-10, "
        "Google SRE Book Chapter 26, Kiro HA gate).",
        line=trigger_line,
    )]


# Trigger: secrets/credential vocabulary on non-fenced non-heading plan lines.
_SECRETS_TRIGGER_RE = re.compile(
    r"\bapi[_\-\s]?key\b"
    r"|\bpassword\b"
    r"|\bpasswd\b"
    r"|\bcredential(?:s)?\b"
    r"|\bsecret(?!s?[\s\-]?manager)\b"
    r"|\btoken(?!iz(?:e|ation))\b"
    r"|\bprivate[_\-\s]?key\b",
    re.IGNORECASE,
)

# Silence: any secrets-management strategy vocabulary anywhere in the document.
_SECRETS_MGMT_RE = re.compile(
    r"\bvault\b"
    r"|\bsecrets?[\s\-]manager\b"
    r"|\baws[\s\-]secrets?\b"
    r"|\bgcp[\s\-]secrets?\b"
    r"|\bazure[\s\-]key[\s\-]vault\b"
    r"|\bssm[\s\-]parameter\b"
    r"|\bparameter[\s\-]store\b"
    r"|\bsealed[\s\-]secrets?\b"
    r"|\bexternal[\s\-]secrets?\b"
    r"|\.env(?:\.example)?\b"
    r"|\benv(?:ironment)?[\s\-]var(?:iable)?s?\b",
    re.IGNORECASE,
)


def _plan_no_secrets_management(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Deployment plan references secrets or credentials with no secrets-management
    strategy (PLAN-NO-SECRETS-MANAGEMENT).

    Twelve-Factor App Factor III (Config) requires credentials to be stored in the
    environment via a proper secrets management tool, never in code or unmanaged config.
    Tessl production-readiness gate and Kiro deployment gate both require a secrets
    lifecycle plan. OWASP Top 10 2021 A02 Cryptographic Failures covers secrets leakage.

    Guard: deploy vocabulary present.
    Trigger: ≥1 non-fenced non-heading line contains api key/password/credential/secret/token/private key.
    Silence: any secrets-management vocabulary present anywhere in the doc.
    """
    p = catalog.get("PLAN-NO-SECRETS-MANAGEMENT")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard: must look like a deployment plan.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    # Silence: any secrets-management token anywhere in non-fenced text.
    non_fenced_text = "\n".join(line for i, line in enumerate(lines) if not fenced[i])
    if _SECRETS_MGMT_RE.search(non_fenced_text):
        return []
    # Trigger: scan non-fenced non-heading lines for secrets trigger vocab.
    trigger_line: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        stripped = line.lstrip()
        if stripped.startswith("#"):
            continue
        if _SECRETS_TRIGGER_RE.search(line):
            trigger_line = i + 1
            break
    if trigger_line is None:
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-NO-SECRETS-MANAGEMENT: deployment plan references secrets, credentials, "
        "API keys, passwords, or tokens but has no secrets-management strategy. "
        "Store credentials in a dedicated secrets store (HashiCorp Vault, AWS Secrets "
        "Manager, GCP Secret Manager, Azure Key Vault, AWS SSM Parameter Store, "
        "Kubernetes Sealed Secrets, or External Secrets Operator) and inject them at "
        "runtime via environment variables or mounted files "
        "(Twelve-Factor App Factor III, Tessl, Kiro, OWASP Top 10 2021 A02).",
        line=trigger_line,
    )]


# ---------------------------------------------------------------------------
# PLAN-NO-INPUT-VALIDATION: API deployment plan with no input-validation strategy.
# ---------------------------------------------------------------------------

# API vocabulary trigger — reuses _API_VOCAB_RE (already defined above) but adds
# request-body/payload variants for plans that may not use the generic "route" word.
_INPUT_VALIDATION_API_RE = re.compile(
    r"\bapi\b"
    r"|\brest(?:ful)?\b"
    r"|\bgraphql\b"
    r"|\bgrpc\b"
    r"|\bhttp\s+endpoint\b"
    r"|\bwebhook\b"
    r"|\broute\b"
    r"|\brequest\s+body\b"
    r"|\brequest\s+payload\b"
    r"|\bpost\s+endpoint\b",
    re.IGNORECASE | re.VERBOSE,
)

# Silence: any input-validation, sanitization, or schema-validation vocabulary silences the check.
_INPUT_VALIDATION_SILENCE_RE = re.compile(
    r"\bvalidat"
    r"|\bsanitiz"
    r"|\bsanitis"
    r"|\bschema\s+validat"
    r"|\bjson\s+schema\b"
    r"|\bopenapi\s+schema\b"
    r"|\binput\s+sanit"
    r"|\ballowed?\s+values?\b"
    r"|\bwhitelist\b"
    r"|\ballowlist\b"
    r"|\bzod\b"
    r"|\bjoi\b"
    r"|\byup\b"
    r"|\bpydantic\b"
    r"|\bcerberus\b"
    r"|\bmarshmallow\b"
    r"|\bform\s+validat"
    r"|\btype\s+check"
    r"|\brequest\s+validat"
    r"|\bpayload\s+validat",
    re.IGNORECASE,
)


def _plan_no_input_validation(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Deployment plan exposes API endpoints with no input-validation strategy (PLAN-NO-INPUT-VALIDATION).

    OWASP API Security Top 10:2023 API6 (Unrestricted Access to Sensitive Business Flows)
    and OWASP Top 10:2021 A03 (Injection) require explicit input-validation strategies for
    any plan that exposes endpoints. Amazon Kiro production-readiness checklist requires an
    input-validation section. Without it, APIs accept malformed or malicious payloads,
    enabling injection and undefined behavior.

    Guard A: deployment vocabulary present.
    Guard B: API vocabulary on ≥1 non-fenced line.
    Silence: any validation/sanitization/schema-validation token anywhere in non-fenced text.
    """
    p = catalog.get("PLAN-NO-INPUT-VALIDATION")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard A: must look like a deployment plan.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    # Guard B: API vocabulary must appear on at least one non-fenced line.
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    api_hit: int | None = None
    for i, line in enumerate(lines):
        if not fenced[i] and _INPUT_VALIDATION_API_RE.search(line):
            api_hit = i + 1
            break
    if api_hit is None:
        return []
    # Silence: any validation/sanitization/schema-validation token anywhere in non-fenced text.
    non_fenced_text = "\n".join(line for i, line in enumerate(lines) if not fenced[i])
    if _INPUT_VALIDATION_SILENCE_RE.search(non_fenced_text):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-NO-INPUT-VALIDATION: deployment plan describes API endpoints but has no "
        "input-validation or schema-validation strategy. Add a validation section stating "
        "which library or middleware validates request bodies (e.g., Zod, Joi, Pydantic, "
        "JSON Schema, OpenAPI request validation, marshmallow) and the rejection behavior "
        "(OWASP API6:2023, OWASP A03:2021 Injection, Kiro production-readiness).",
        line=api_hit,
    )]


# Relational database vocabulary that triggers PLAN-DB-NO-CONNECTION-POOLING.
# Intentionally excludes generic terms like 'data store' and 'persistent storage'
# to avoid false positives on plans that explicitly state no relational database is used.
_DB_RELATIONAL_VOCAB_RE = re.compile(
    r"\bpostgres(?:ql)?\b"
    r"|\bmysql\b"
    r"|\bmariadb\b"
    r"|\baurora\b"
    r"|\brds\b"
    r"|\bsql\s+server\b"
    r"|\bcockroachdb\b"
    r"|\btidb\b"
    r"|\bdatabase\b",
    re.IGNORECASE,
)

# Silence: any connection-pooling vocabulary anywhere in the document.
_CONNECTION_POOL_RE = re.compile(
    r"\bconnection[\s_-]?pool\b"
    r"|\bpool[\s_-]?size\b"
    r"|\bpool[\s_-]?timeout\b"
    r"|\bpgbouncer\b"
    r"|\bpgpool\b"
    r"|\bconnection[\s_-]?limit\b"
    r"|\bmax[\s_-]?connections\b"
    r"|\bpool[\s_-]?config\b"
    r"|\bconnection[\s_-]?management\b"
    r"|\bdb[\s_-]?pool\b"
    r"|\bhikari(?:cp)?\b"
    r"|\bc3p0\b"
    r"|\bdruid\b",
    re.IGNORECASE,
)


def _plan_db_no_connection_pooling(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Deployment plan provisions a relational database but has no connection-pooling
    strategy (PLAN-DB-NO-CONNECTION-POOLING).

    Every production relational database has a finite max_connections ceiling.
    A plan that provisions a database without a connection-pool strategy opens one
    OS-level connection per thread, exhausting the database budget under moderate load.
    Amazon Kiro production-readiness and AWS RDS best practices require a
    connection-pooling strategy. Distinct from PLAN-MISSING-CAPACITY and
    PLAN-NO-RATE-LIMITING.

    Guard: deployment vocabulary present.
    Trigger: ≥1 non-fenced non-heading line matches relational DB vocab.
    Silence: any connection-pooling token anywhere in non-fenced text.
    """
    p = catalog.get("PLAN-DB-NO-CONNECTION-POOLING")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard: must look like a deployment plan.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    # Trigger: any non-fenced non-heading line mentions a relational database.
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    db_hit: int | None = None
    for i, line in enumerate(lines):
        if not fenced[i] and not line.startswith("#") and _DB_RELATIONAL_VOCAB_RE.search(line):
            db_hit = i + 1
            break
    if db_hit is None:
        return []
    # Silence: any connection-pooling token anywhere in the non-fenced text.
    non_fenced_text = "\n".join(line for i, line in enumerate(lines) if not fenced[i])
    if _CONNECTION_POOL_RE.search(non_fenced_text):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-DB-NO-CONNECTION-POOLING: deployment plan provisions a relational database "
        "but has no connection-pooling strategy. Add a connection pooling section naming "
        "the pool technology (e.g., PgBouncer, HikariCP, SQLAlchemy pool) and specify "
        "pool_size, max_connections, and pool_timeout "
        "(Kiro production-readiness, AWS RDS best practices, Twelve-Factor VI).",
        line=db_hit,
    )]


# ---------------------------------------------------------------------------
# PLAN-MISSING-AUDIT-LOG: plan describes privileged/admin operations with no
# audit-log strategy (ISO 27001 A.12.4.1, GDPR Art.30, OWASP A09:2021, Kiro).
# ---------------------------------------------------------------------------

# Trigger: admin/privileged/sensitive operation vocabulary on non-fenced lines.
_AUDIT_SENSITIVE_OP_RE = re.compile(
    r"\badmin\s+user\b"
    r"|\badmin(?:istrat\w+)?\s+(?:action|panel|dashboard|console|portal)\b"
    r"|\brole[\s_-]?(?:assignment|management|grant|change)\b"
    r"|\bassign\w*\s+role\b"
    r"|\bpermission[\s_-]?(?:management|grant|revoke|change)\b"
    r"|\buser[\s_-]?management\b"
    r"|\baccount[\s_-]?(?:creat|delet|terminat|suspend)\w*\b"
    r"|\bpassword[\s_-]?reset\b"
    r"|\bbulk[\s_-](?:delet|expor|impor|purge)\w*\b"
    r"|\bprivileged?(?:\s+\w+)?\s+(?:access|operation|action)\b",
    re.IGNORECASE,
)

# Silence: any audit-log strategy vocabulary anywhere in non-fenced text.
_AUDIT_LOG_RE = re.compile(
    r"\baudit[\s_-]?(?:log|trail|event|record|table|db)\b"
    r"|\baccess[\s_-]?log\b"
    r"|\bactivity[\s_-]?log\b"
    r"|\bevent[\s_-]?log\b"
    r"|\bsecurity[\s_-]?log\b"
    r"|\btransaction[\s_-]?log\b"
    r"|\bnon[\s_-]?repudiation\b"
    r"|\bcloudtrail\b"
    r"|\bstackdriver\b"
    r"|\bcloudwatch[\s_-]?logs?\b"
    r"|\bauditing\b",
    re.IGNORECASE,
)


def _plan_missing_audit_log(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Deployment plan describes privileged operations with no audit-log strategy
    (PLAN-MISSING-AUDIT-LOG).

    ISO 27001:2022 A.12.4.1 requires event logging for privileged actions.
    GDPR Art. 30 requires records of processing activities. Kiro production-readiness
    mandates an audit-logging gate for plans with admin/role/account operations.
    OWASP Top 10:2021 A09 flags missing security logging as a critical gap.

    Guard: deploy vocabulary present (_DEPLOY_VOCAB_RE/_DEPLOY_SECTION_RE).
    Trigger: ≥1 non-fenced non-heading line contains admin/privileged op vocab.
    Silence: any audit-log strategy vocabulary anywhere in non-fenced text.
    """
    p = catalog.get("PLAN-MISSING-AUDIT-LOG")
    if p is None or not p.applies_to(art.type):
        return []
    # Deploy guard.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    non_fenced_text = "\n".join(line for i, line in enumerate(lines) if not fenced[i])
    # Silence: audit-log vocabulary found anywhere.
    if _AUDIT_LOG_RE.search(non_fenced_text):
        return []
    # Trigger: find first matching non-fenced non-heading line.
    trigger_line: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        if line.lstrip().startswith("#"):
            continue
        if _AUDIT_SENSITIVE_OP_RE.search(line):
            trigger_line = i + 1
            break
    if trigger_line is None:
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-MISSING-AUDIT-LOG: deployment plan describes privileged operations "
        "(admin actions, role assignments, user management, or bulk data operations) "
        "but has no audit-log or audit-trail strategy. Add an audit-log section naming "
        "what operations are recorded, where logs are stored, and the retention period "
        "(ISO 27001:2022 A.12.4.1, GDPR Art. 30, OWASP A09:2021, Kiro).",
        line=trigger_line,
    )]


# PLAN-NO-PAGINATION: API deployment plan exposes list/search endpoints with no pagination strategy.
# ---------------------------------------------------------------------------

# Trigger: list/search/collection endpoint vocabulary on non-fenced non-heading lines.
_PLAN_LIST_VOCAB_RE = re.compile(
    r"\blist[\s_](?:endpoint|api|route|resource|view)\b"
    r"|\bsearch[\s_](?:endpoint|api|route)\b"
    r"|\bquery[\s_](?:endpoint|api|route)\b"
    r"|\bget[\s_-]all\b"
    r"|\bretrieve[\s_-]?all\b"
    r"|\bfetch[\s_-]?all\b"
    r"|\breturns?\s+(?:a\s+)?(?:list|collection)\s+of\b"
    r"|\bcollection[\s_](?:endpoint|api|route)\b"
    r"|\bGET\s+/\w+s\b"
    r"|\b/\w+s\s+(?:endpoint|route)\b",
    re.IGNORECASE | re.VERBOSE,
)

# Silence: any pagination vocabulary anywhere in non-fenced text silences the check.
_PAGINATION_RE = re.compile(
    r"\bpaginat"
    r"|\bpage[\s_-]?size\b"
    r"|\bper[\s_-]?page\b"
    r"|\bpage[\s_-]?token\b"
    r"|\bnext[\s_-]?token\b"
    r"|\bcursor\b"
    r"|\blimit\b"
    r"|\boffset\b"
    r"|\bscroll\b"
    r"|\btotal[\s_-]?count\b"
    r"|\bhas[\s_-]?next\b"
    r"|\bhas[\s_-]?more\b"
    r"|\bmax[\s_-]?results?\b"
    r"|\bpage[\s_-]?number\b"
    r"|\binfinite[\s_-]?scroll\b",
    re.IGNORECASE,
)


def _plan_no_pagination(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Deployment plan exposes list/search endpoints with no pagination strategy (PLAN-NO-PAGINATION).

    Unbounded collection APIs can exhaust memory, exceed gateway timeouts, and degrade
    service availability as data sets grow. Kiro production-readiness checklist,
    Tessl API design checklist, and OWASP API4:2023 all require pagination on
    collection endpoints.

    Guard A: deployment vocabulary present.
    Guard B: list/search/collection endpoint vocabulary on ≥1 non-fenced non-heading line.
    Silence: any pagination vocabulary anywhere in non-fenced text.
    """
    p = catalog.get("PLAN-NO-PAGINATION")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard A: must look like a deployment plan.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    # Guard B: list/search/collection endpoint vocabulary on ≥1 non-fenced non-heading line.
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    list_hit: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        if line.lstrip().startswith("#"):
            continue
        if _PLAN_LIST_VOCAB_RE.search(line):
            list_hit = i + 1
            break
    if list_hit is None:
        return []
    # Silence: any pagination vocabulary anywhere in non-fenced text.
    non_fenced_text = "\n".join(line for i, line in enumerate(lines) if not fenced[i])
    if _PAGINATION_RE.search(non_fenced_text):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-NO-PAGINATION: deployment plan describes list or search API endpoints "
        "but has no pagination strategy. Unbounded collection responses can exhaust "
        "memory and trigger gateway timeouts as the data set grows. Add a pagination "
        "section naming the strategy (offset-based: limit/offset; cursor-based: "
        "cursor/pageToken; keyset-based: after_id), the default and maximum page size, "
        "and the response envelope format (Kiro production-readiness, Tessl API design "
        "checklist, OWASP API4:2023 Unrestricted Resource Consumption).",
        line=list_hit,
    )]


# PLAN-MISSING-CORS-POLICY: browser-facing API deployment plan with no CORS policy.
# ---------------------------------------------------------------------------

# Trigger: browser-facing API vocabulary on non-fenced non-heading lines.
_BROWSER_API_VOCAB_RE = re.compile(
    r"\bSPA\b"
    r"|\bReact\b"
    r"|\bVue\b"
    r"|\bAngular\b"
    r"|\bNext\.?js\b"
    r"|\bNuxt\b"
    r"|\bfrontend\b"
    r"|\bweb[\s_-]?client\b"
    r"|\bbrowser[\s_-]?client\b"
    r"|\bbrowser[\s_-]?based\b"
    r"|\bfetch\s+API\b"
    r"|\bXMLHttpRequest\b",
    re.IGNORECASE,
)

# Silence: any CORS policy vocabulary anywhere in non-fenced text silences the check.
_CORS_SILENCE_RE = re.compile(
    r"\bCORS\b"
    r"|\bcross[\s_-]?origin\b"
    r"|\bAccess-Control-Allow-Origin\b"
    r"|\bAccess-Control-Allow-Headers\b"
    r"|\bAccess-Control-Allow-Methods\b"
    r"|\bsame[\s_-]?origin\b"
    r"|\bcors[\s_-]?policy\b"
    r"|\bcors[\s_-]?config\w*\b"
    r"|\bcors[\s_-]?middleware\b"
    r"|\bcors[\s_-]?headers?\b"
    r"|\ballow[\s_-]?origin\b"
    r"|\bpreflight\b",
    re.IGNORECASE,
)


def _plan_missing_cors_policy(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Browser-facing API deployment plan with no CORS policy (PLAN-MISSING-CORS-POLICY).

    CORS misconfiguration (OWASP API07:2023) allows cross-origin exploitation of
    browser-facing APIs. Tessl deployment checklist and Kiro production-readiness
    both require a CORS policy for every browser-exposed API.

    Guard: deploy vocabulary present.
    Trigger: ≥1 non-fenced non-heading line contains browser-facing API vocabulary.
    Silence: any CORS policy vocabulary anywhere in non-fenced text.
    """
    p = catalog.get("PLAN-MISSING-CORS-POLICY")
    if p is None or not p.applies_to(art.type):
        return []
    # Deploy guard.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    # Trigger: browser-facing API vocab on ≥1 non-fenced non-heading line.
    trigger_line: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        if line.lstrip().startswith("#"):
            continue
        if _BROWSER_API_VOCAB_RE.search(line):
            trigger_line = i + 1
            break
    if trigger_line is None:
        return []
    # Silence: CORS policy vocabulary anywhere in non-fenced text.
    non_fenced_text = "\n".join(line for i, line in enumerate(lines) if not fenced[i])
    if _CORS_SILENCE_RE.search(non_fenced_text):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-MISSING-CORS-POLICY: deployment plan describes a browser-facing API "
        "(SPA/React/Vue/Angular/Next.js/Nuxt/frontend/web client) but has no CORS "
        "policy. Without explicit CORS headers, malicious websites can make "
        "credentialed cross-origin requests to the API on behalf of authenticated "
        "users. Add a CORS policy section naming allowed origins, methods, headers, "
        "and whether credentials are permitted (OWASP API07:2023 Security "
        "Misconfiguration, Tessl deployment checklist, Kiro production-readiness).",
        line=trigger_line,
    )]


# ---------------------------------------------------------------------------
# PLAN-NO-CONTENT-SECURITY-POLICY
# ---------------------------------------------------------------------------
# Silence: CSP / related browser security-header vocabulary.
_CSP_SILENCE_RE = re.compile(
    r"\bcontent[\s_-]?security[\s_-]?policy\b"
    r"|\bCSP\b"
    r"|\bhelmet\b"
    r"|\bx[\s_-]?frame[\s_-]?options\b"
    r"|\bx[\s_-]?content[\s_-]?type\b"
    r"|\breport[\s_-]?uri\b"
    r"|\bnonce\b"
    r"|\bstrict[\s_-]?dynamic\b"
    r"|\bunsafe[\s_-]?inline\b"
    r"|\bunsafe[\s_-]?eval\b"
    r"|\bdefault[\s_-]?src\b"
    r"|\bscript[\s_-]?src\b"
    r"|\bsecurity[\s_-]?headers?\b",
    re.IGNORECASE,
)


def _plan_no_content_security_policy(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Browser-facing deployment plan with no CSP strategy (PLAN-NO-CONTENT-SECURITY-POLICY).

    CSP (Content-Security-Policy) is a mandatory XSS/injection defence for browser
    apps (OWASP A03:2021/A05:2021). A plan for a React/Vue/Angular/SPA/frontend app
    should state the CSP strategy; omitting it is a production-readiness gap.

    Reuses _BROWSER_API_VOCAB_RE as trigger.
    Guard: deploy vocabulary present.
    Trigger: ≥1 non-fenced non-heading line contains browser-facing vocab.
    Silence: any CSP / browser-security-header vocabulary anywhere in non-fenced text.
    """
    p = catalog.get("PLAN-NO-CONTENT-SECURITY-POLICY")
    if p is None or not p.applies_to(art.type):
        return []
    # Deploy guard.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    # Trigger: browser-facing vocab on ≥1 non-fenced non-heading line.
    trigger_line: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        if line.lstrip().startswith("#"):
            continue
        if _BROWSER_API_VOCAB_RE.search(line):
            trigger_line = i + 1
            break
    if trigger_line is None:
        return []
    # Silence: CSP / browser security-header vocabulary anywhere in non-fenced text.
    non_fenced_text = "\n".join(line for i, line in enumerate(lines) if not fenced[i])
    if _CSP_SILENCE_RE.search(non_fenced_text):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-NO-CONTENT-SECURITY-POLICY: deployment plan describes a browser-facing "
        "application (SPA/React/Vue/Angular/Next.js/Nuxt/frontend) but has no "
        "Content-Security-Policy (CSP) strategy. Without CSP, the application is "
        "vulnerable to XSS and data injection attacks. Add a CSP section naming the "
        "policy directives (default-src, script-src, style-src), delivery mechanism "
        "(HTTP header, meta tag, or middleware such as Helmet), and nonce/hash strategy "
        "for inline scripts. (OWASP A03:2021 Injection, A05:2021 Security "
        "Misconfiguration, Kiro security hardening checklist, Tessl deployment checklist).",
        line=trigger_line,
    )]


# ---------------------------------------------------------------------------
# PLAN-NO-CSRF-PROTECTION
# ---------------------------------------------------------------------------
# Silence: any CSRF / anti-forgery vocabulary anywhere in non-fenced text.
_CSRF_SILENCE_RE = re.compile(
    r"\bcsrf\b"
    r"|\bcross[\s_-]?site[\s_-]?request[\s_-]?forgery\b"
    r"|\bsamesite\b"
    r"|\banti[\s_-]?forgery\b"
    r"|\bsynchronizer[\s_-]?token\b"
    r"|\bdouble[\s_-]?submit\b"
    r"|\bcsrf[\s_-]?token\b"
    r"|\bcsurf\b"
    r"|\bcsrf[\s_-]?protection\b"
    r"|\bcsrf[\s_-]?middleware\b"
    r"|\bcsrf[\s_-]?header\b"
    r"|\bx[\s_-]?csrf[\s_-]?token\b"
    r"|\bcsrf[\s_-]?cookie\b",
    re.IGNORECASE,
)


def _plan_no_csrf_protection(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Browser-facing deployment plan with no CSRF protection (PLAN-NO-CSRF-PROTECTION).

    CSRF (Cross-Site Request Forgery) is OWASP A01/A05 and exploits the browser's
    automatic attachment of session cookies.  A plan for a React/Vue/Angular/SPA/frontend
    app that uses cookie-based auth must document CSRF mitigation.

    Guard: deploy vocabulary present.
    Trigger: ≥1 non-fenced non-heading line contains browser-facing API vocabulary.
    Silence: any CSRF / anti-forgery vocabulary anywhere in non-fenced text.
    """
    p = catalog.get("PLAN-NO-CSRF-PROTECTION")
    if p is None or not p.applies_to(art.type):
        return []
    # Deploy guard.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    # Trigger: browser-facing vocab on ≥1 non-fenced non-heading line.
    trigger_line: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        if line.lstrip().startswith("#"):
            continue
        if _BROWSER_API_VOCAB_RE.search(line):
            trigger_line = i + 1
            break
    if trigger_line is None:
        return []
    # Silence: CSRF / anti-forgery vocabulary anywhere in non-fenced text.
    non_fenced_text = "\n".join(line for i, line in enumerate(lines) if not fenced[i])
    if _CSRF_SILENCE_RE.search(non_fenced_text):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-NO-CSRF-PROTECTION: deployment plan describes a browser-facing application "
        "(SPA/React/Vue/Angular/Next.js/Nuxt/frontend) but has no Cross-Site Request "
        "Forgery (CSRF) protection strategy. Without CSRF mitigation, malicious sites can "
        "forge authenticated requests on behalf of logged-in users by exploiting the "
        "browser's automatic cookie attachment. Add a CSRF strategy section documenting: "
        "SameSite=Strict/Lax cookie attribute, CSRF token (synchronizer or double-submit "
        "pattern), or custom request header validation. "
        "(OWASP CSRF Prevention Cheat Sheet, OWASP A01:2021, Kiro security checklist, "
        "Tessl deployment checklist).",
        line=trigger_line,
    )]


# ---------------------------------------------------------------------------
# PLAN-NO-OUTPUT-SANITIZATION
# ---------------------------------------------------------------------------
# Trigger 2: user-generated content vocabulary on a non-fenced, non-heading line.
_UGC_VOCAB_RE = re.compile(
    r"\buser[\s_-]?comment\b"
    r"|\buser[\s_-]?profile\b"
    r"|\buser[\s_-]?generated\b"
    r"|\buser[\s_-]?content\b"
    r"|\buser[\s_-]?submission\b"
    r"|\buser[\s_-]?message\b"
    r"|\buser[\s_-]?post\b"
    r"|\buser[\s_-]?review\b"
    r"|\bdisplay(?:s|ed|ing)?\s+user\b"
    r"|\brender(?:s|ed|ing)?\s+user\b"
    r"|\bshow(?:s|n|ing)?\s+user\b"
    r"|\brender(?:s|ed|ing)?\s+(?:the\s+)?(?:raw\s+)?(?:user[\s_-]?)?input\b",
    re.IGNORECASE,
)

# Silence: output encoding / XSS-prevention vocabulary anywhere in non-fenced text.
_OUTPUT_SANITIZATION_SILENCE_RE = re.compile(
    r"\bXSS\b"
    r"|\bcross[\s_-]?site[\s_-]?scripting\b"
    r"|\boutput[\s_-]?encod\w*\b"
    r"|\boutput[\s_-]?escap\w*\b"
    r"|\bhtml[\s_-]?escap\w*\b"
    r"|\bhtml[\s_-]?encod\w*\b"
    r"|\bsanitiz\w*\b"
    r"|\bDOMPurify\b"
    r"|\bbleach\b"
    r"|\bmarkupsafe\b"
    r"|\bautoescape\b"
    r"|\bjinja2[\s_-]?autoescape\b"
    r"|\btemplate[\s_-]?escap\w*\b"
    r"|\bhtmlspecialchars\b"
    r"|\bhtml_escape\b"
    r"|\bescape_html\b"
    r"|\binnerText\b"
    r"|\btextContent\b"
    r"|\bsecure[\s_-]?output\b"
    r"|\boutput[\s_-]?filter\b",
    re.IGNORECASE,
)


def _plan_no_output_sanitization(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Browser-facing plan renders user-generated content with no XSS/output-encoding strategy (PLAN-NO-OUTPUT-SANITIZATION).

    OWASP A03:2021 (Injection) includes XSS via unsanitized output rendering.
    A plan describing a browser app that renders user-generated content (comments,
    profiles, messages, reviews, user submissions) must document an output-encoding
    or sanitization strategy to prevent reflected or stored XSS.

    Guard: deploy vocabulary present.
    Trigger 1: ≥1 non-fenced, non-heading line contains browser-facing app vocabulary.
    Trigger 2: ≥1 non-fenced, non-heading line contains user-generated content vocabulary.
    Silence: any output-encoding / XSS-prevention vocabulary anywhere in non-fenced text.
    """
    p = catalog.get("PLAN-NO-OUTPUT-SANITIZATION")
    if p is None or not p.applies_to(art.type):
        return []
    # Deploy guard.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    # Trigger 1: browser-facing vocab must be present on a non-fenced, non-heading line.
    has_browser_vocab = any(
        not fenced[i]
        and not lines[i].lstrip().startswith("#")
        and _BROWSER_API_VOCAB_RE.search(lines[i])
        for i in range(len(lines))
    )
    if not has_browser_vocab:
        return []
    # Trigger 2: user-generated content vocab — first non-fenced, non-heading match.
    trigger_line: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        if line.lstrip().startswith("#"):
            continue
        if _UGC_VOCAB_RE.search(line):
            trigger_line = i + 1
            break
    if trigger_line is None:
        return []
    # Silence: output encoding / XSS-prevention vocabulary anywhere in non-fenced text.
    non_fenced_text = "\n".join(line for i, line in enumerate(lines) if not fenced[i])
    if _OUTPUT_SANITIZATION_SILENCE_RE.search(non_fenced_text):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-NO-OUTPUT-SANITIZATION: deployment plan describes a browser-facing application "
        "that renders user-generated content (comments, profiles, messages, reviews, "
        "user input) but has no output encoding or sanitization strategy. Without HTML "
        "escaping or content sanitization, stored or reflected XSS attacks become possible "
        "when user-submitted text is displayed in a browser. Add an output-sanitization "
        "section documenting: (1) the templating engine's auto-escaping policy (e.g. "
        "Jinja2 autoescape=True, React JSX escapes by default), (2) a sanitization "
        "library for rich content (DOMPurify, bleach, markupsafe), or (3) use of "
        "textContent/innerText instead of innerHTML for plain-text output. "
        "(OWASP A03:2021 Injection, OWASP XSS Prevention Cheat Sheet, Tessl security "
        "checklist, Kiro production-readiness).",
        line=trigger_line,
    )]


# ---------------------------------------------------------------------------
# PLAN-MISSING-ACCESSIBILITY-TESTING
# ---------------------------------------------------------------------------
# Silence: any accessibility testing / a11y audit vocabulary anywhere in non-fenced text.
_A11Y_TEST_SILENCE_RE = re.compile(
    r"\baxe\b"
    r"|\baxe[\s_-]?core\b"
    r"|\bpa11y\b"
    r"|\blighthouse[\s_-]?audit\b"
    r"|\blighthouse[\s_-]?ci\b"
    r"|\bdeque\b"
    r"|\baria[\s_-]?testing\b"
    r"|\baccessibility[\s_-]?testing\b"
    r"|\baccessibility[\s_-]?check\b"
    r"|\baccessibility[\s_-]?audit\b"
    r"|\baccessibility[\s_-]?test\b"
    r"|\baccessibility[\s_-]?ci\b"
    r"|\bwcag[\s_-]?test\b"
    r"|\bscreen[\s_-]?reader[\s_-]?test\b"
    r"|\bscreen[\s_-]?reader[\s_-]?testing\b"
    r"|\bkeyboard[\s_-]?navigation[\s_-]?test\b"
    r"|\bkeyboard[\s_-]?navigation[\s_-]?testing\b"
    r"|\ba11y[\s_-]?test\b"
    r"|\ba11y[\s_-]?audit\b"
    r"|\bautomated[\s_-]?accessibility\b",
    re.IGNORECASE,
)


def _plan_missing_accessibility_testing(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Browser-facing deployment plan with no accessibility testing strategy (PLAN-MISSING-ACCESSIBILITY-TESTING).

    A plan describing a React/Vue/Angular/SPA/frontend app should state the
    accessibility testing strategy; omitting it means accessibility regressions
    have no detection mechanism.

    Guard: deploy vocabulary present.
    Trigger: ≥1 non-fenced non-heading line contains browser-facing API vocabulary.
    Silence: any a11y testing vocabulary anywhere in non-fenced text.
    """
    p = catalog.get("PLAN-MISSING-ACCESSIBILITY-TESTING")
    if p is None or not p.applies_to(art.type):
        return []
    # Deploy guard.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    # Trigger: browser-facing vocab on ≥1 non-fenced non-heading line.
    trigger_line: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        if line.lstrip().startswith("#"):
            continue
        if _BROWSER_API_VOCAB_RE.search(line):
            trigger_line = i + 1
            break
    if trigger_line is None:
        return []
    # Silence: a11y testing vocabulary anywhere in non-fenced text.
    non_fenced_text = "\n".join(line for i, line in enumerate(lines) if not fenced[i])
    if _A11Y_TEST_SILENCE_RE.search(non_fenced_text):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-MISSING-ACCESSIBILITY-TESTING: deployment plan describes a browser-facing "
        "application (SPA/React/Vue/Angular/Next.js/Nuxt/frontend) but has no "
        "accessibility testing strategy. Without axe-core, pa11y, or Lighthouse CI "
        "in the pipeline and a manual screen-reader/keyboard-navigation protocol, "
        "accessibility regressions ship undetected. Add an accessibility testing "
        "section documenting automated tooling (e.g. axe-core via jest-axe/cypress-axe, "
        "pa11y CI, Lighthouse CI score gate) and manual verification steps. "
        "(WCAG 2.1, Section 508, Tessl deployment checklist, ISO/IEC 25010 §4.1.5 "
        "Usability).",
        line=trigger_line,
    )]


# ---------------------------------------------------------------------------
# PLAN-MISSING-FILE-UPLOAD-LIMITS
# ---------------------------------------------------------------------------
# Trigger: file-upload vocabulary on a plan line.
_FILE_UPLOAD_TRIGGER_RE = re.compile(
    r"\bfile[\s_-]?upload\b"
    r"|\bupload[\s_-]?file\b"
    r"|\bmultipart/form-data\b"
    r"|\battachment[\s_-]?upload\b"
    r"|\bimage[\s_-]?upload\b"
    r"|\bdocument[\s_-]?upload\b"
    r"|\bupload[\s_-]?endpoint\b"
    r"|\bupload[\s_-]?API\b"
    r"|\baccepts?[\s_-]?uploads?\b"
    r"|\bstores?[\s_-]?uploads?\b",
    re.IGNORECASE,
)

# Silence: any upload-constraints vocabulary anywhere in non-fenced text.
_FILE_UPLOAD_LIMITS_SILENCE_RE = re.compile(
    r"\bfile[\s_-]?size[\s_-]?limit\b"
    r"|\bmax[\s_-]?(file[\s_-]?)?size\b"
    r"|\bsize[\s_-]?limit\b"
    r"|\ballowed[\s_-]?(file[\s_-]?)?types?\b"
    r"|\bmime[\s_-]?type\b"
    r"|\bcontent.type[\s_-]?validat\w*\b"
    r"|\bvirus[\s_-]?scan\b"
    r"|\bmalware[\s_-]?scan\b"
    r"|\bantivirus\b"
    r"|\bclamav\b"
    r"|\bfile[\s_-]?type[\s_-]?restrict\b"
    r"|\bupload[\s_-]?restrict\b"
    r"|\bmagic[\s_-]?byte\b"
    r"|\bextension[\s_-]?allow\w*\b",
    re.IGNORECASE,
)


def _plan_missing_file_upload_limits(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """File-upload plan with no size/type constraints or virus-scanning strategy.

    Guard: deploy vocabulary present.
    Trigger: ≥1 non-fenced non-heading line contains file-upload vocabulary.
    Silence: any upload-constraints vocabulary anywhere in non-fenced text.
    """
    p = catalog.get("PLAN-MISSING-FILE-UPLOAD-LIMITS")
    if p is None or not p.applies_to(art.type):
        return []
    # Deploy guard.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    # Trigger: file-upload vocab on ≥1 non-fenced non-heading line.
    trigger_line: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        if line.lstrip().startswith("#"):
            continue
        if _FILE_UPLOAD_TRIGGER_RE.search(line):
            trigger_line = i + 1
            break
    if trigger_line is None:
        return []
    # Silence: upload-constraints vocabulary anywhere in non-fenced text.
    non_fenced_text = "\n".join(line for i, line in enumerate(lines) if not fenced[i])
    if _FILE_UPLOAD_LIMITS_SILENCE_RE.search(non_fenced_text):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-MISSING-FILE-UPLOAD-LIMITS: deployment plan describes file-upload "
        "functionality but has no constraints on file size, accepted MIME types, "
        "or virus/malware scanning strategy. Unrestricted uploads can be exploited "
        "for denial-of-service (large files), stored XSS (HTML/JS uploads), or "
        "malware distribution (executables uploaded and served to other users). "
        "Add an upload constraints section documenting: maximum file size (enforced "
        "at gateway), an explicit allowlist of accepted MIME types (validated via "
        "magic-byte inspection), file extension restrictions, and an antivirus/malware "
        "scanning strategy (e.g. ClamAV, AWS Security Hub malware scan, or VirusTotal). "
        "(OWASP Unrestricted File Upload OTG-BUSLOGIC-008; OWASP A04:2021 Insecure "
        "Design; Kiro production-readiness security checklist).",
        line=trigger_line,
    )]


# ---------------------------------------------------------------------------
# PLAN-MISSING-SEARCH-INDEX-STRATEGY
# ---------------------------------------------------------------------------
# Trigger: search-endpoint vocabulary on a non-fenced, non-heading plan line.
_SEARCH_ENDPOINT_TRIGGER_RE = re.compile(
    r"\bfull[\s_-]?text[\s_-]?search\b"
    r"|\bsearch[\s_-]?endpoint\b"
    r"|\bsearch[\s_-]?API\b"
    r"|\bsearch[\s_-]?results?\b"
    r"|\bsearch[\s_-]?functionality\b"
    r"|\bsearch[\s_-]?feature\b"
    r"|\bGET\s+/search\b"
    r"|\bsearch[\s_-]?query\b"
    r"|\bkeyword[\s_-]?search\b"
    r"|\bproduct[\s_-]?search\b"
    r"|\buser[\s_-]?search\b"
    r"|\bdocument[\s_-]?search\b"
    r"|\bsearch[\s_-]?bar\b"
    r"|\bsearch[\s_-]?box\b",
    re.IGNORECASE,
)

# Silence: any search-index technology or strategy anywhere in non-fenced text.
_SEARCH_INDEX_SILENCE_RE = re.compile(
    r"\belasticsearch\b"
    r"|\bopensearch\b"
    r"|\bsolr\b"
    r"|\balgolia\b"
    r"|\btypesense\b"
    r"|\bmeilisearch\b"
    r"|\bsphinx[\s_-]?search\b"
    r"|\bfull[\s_-]?text[\s_-]?index\b"
    r"|\btsvector\b"
    r"|\bto_tsvector\b"
    r"|\bpg[\s_-]?search\b"
    r"|\bsearch[\s_-]?index\b"
    r"|\binverted[\s_-]?index\b"
    r"|\bsearch[\s_-]?cluster\b"
    r"|\bsearch[\s_-]?engine\b"
    r"|\bazure[\s_-]?cognitive[\s_-]?search\b"
    r"|\bgoogle[\s_-]?cloud[\s_-]?search\b"
    r"|\bvector[\s_-]?search\b"
    r"|\bsemantic[\s_-]?search\b",
    re.IGNORECASE,
)


def _plan_missing_search_index_strategy(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Plan with search endpoints but no search-index or full-text strategy.

    Guard: deploy vocabulary present.
    Trigger: ≥1 non-fenced non-heading line contains search-endpoint vocabulary.
    Silence: any search-index technology vocabulary anywhere in non-fenced text.
    """
    p = catalog.get("PLAN-MISSING-SEARCH-INDEX-STRATEGY")
    if p is None or not p.applies_to(art.type):
        return []
    # Deploy guard.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    # Trigger: search-endpoint vocab on ≥1 non-fenced non-heading line.
    trigger_line: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        if line.lstrip().startswith("#"):
            continue
        if _SEARCH_ENDPOINT_TRIGGER_RE.search(line):
            trigger_line = i + 1
            break
    if trigger_line is None:
        return []
    # Silence: search-index technology vocabulary anywhere in non-fenced text.
    non_fenced_text = "\n".join(line for i, line in enumerate(lines) if not fenced[i])
    if _SEARCH_INDEX_SILENCE_RE.search(non_fenced_text):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-MISSING-SEARCH-INDEX-STRATEGY: deployment plan exposes a search "
        "endpoint or describes search functionality but names no search-index or "
        "full-text search strategy. Raw SQL LIKE/ILIKE queries have O(n) table-scan "
        "complexity that causes query timeouts and page-level locks at production "
        "data volumes, with no support for relevance ranking or faceted filtering. "
        "Add a 'Search Strategy' section naming the indexing technology (e.g. "
        "Elasticsearch/OpenSearch, Postgres tsvector GIN index, Algolia, Typesense, "
        "Meilisearch) and its operational details: index build/sync mechanism, "
        "query API, and re-index fallback strategy. "
        "(ISO/IEC 25010:2023 §8.4 Performance Efficiency; Tessl scale-readiness; "
        "Kiro production-readiness query-performance gate).",
        line=trigger_line,
    )]


# ---------------------------------------------------------------------------
# PLAN-MISSING-EMAIL-DELIVERY-STRATEGY
# ---------------------------------------------------------------------------
# Trigger: email-sending vocabulary on a non-fenced, non-heading plan line.
_EMAIL_SENDING_TRIGGER_RE = re.compile(
    r"\bsend(?:s|ing)?\s+email\b"
    r"|\bemail\s+notification\b"
    r"|\bemail\s+confirmation\b"
    r"|\bwelcome\s+email\b"
    r"|\bpassword[\s_-]?reset\s+email\b"
    r"|\btransactional\s+email\b"
    r"|\bSMTP\b"
    r"|\bnotification\s+email\b"
    r"|\bemails?\s+are\s+sent\b"
    r"|\bemail\s+alert\b"
    r"|\bemail\s+service\b",
    re.IGNORECASE,
)

# Silence: any email-delivery-infrastructure vocabulary anywhere in non-fenced text.
_EMAIL_DELIVERY_SILENCE_RE = re.compile(
    r"\bSES\b"
    r"|\bsendgrid\b"
    r"|\bpostmark\b"
    r"|\bmailgun\b"
    r"|\bsparkpost\b"
    r"|\bmandrill\b"
    r"|\bresend\b"
    r"|\bmailjet\b"
    r"|\bsmtp2go\b"
    r"|\bemail[\s_-]?deliverability\b"
    r"|\bbounce[\s_-]?handl(?:ing|ed|er|s)?\b"
    r"|\bunsubscribe\b"
    r"|\bDKIM\b"
    r"|\bSPF[\s_-]?record\b"
    r"|\bDMARC\b"
    r"|\bemail[\s_-]?provider\b"
    r"|\bemail[\s_-]?vendor\b"
    r"|\bMX[\s_-]?record\b"
    r"|\bemail[\s_-]?service[\s_-]?provider\b"
    r"|\b(?<!\w)ESP\b",
    re.IGNORECASE,
)


def _plan_missing_email_delivery_strategy(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Plan mentions sending email but names no delivery service or bounce-handling.

    Guard: deploy vocabulary present.
    Trigger: ≥1 non-fenced non-heading line contains email-sending vocabulary.
    Silence: any email delivery infrastructure vocabulary anywhere in non-fenced text.
    """
    p = catalog.get("PLAN-MISSING-EMAIL-DELIVERY-STRATEGY")
    if p is None or not p.applies_to(art.type):
        return []
    # Deploy guard.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    # Trigger: email-sending vocab on ≥1 non-fenced non-heading line.
    trigger_line: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        if line.lstrip().startswith("#"):
            continue
        if _EMAIL_SENDING_TRIGGER_RE.search(line):
            trigger_line = i + 1
            break
    if trigger_line is None:
        return []
    # Silence: delivery infrastructure vocabulary anywhere in non-fenced text.
    non_fenced_text = "\n".join(line for i, line in enumerate(lines) if not fenced[i])
    if _EMAIL_DELIVERY_SILENCE_RE.search(non_fenced_text):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-MISSING-EMAIL-DELIVERY-STRATEGY: deployment plan mentions sending "
        "email but names no email delivery service (SES, SendGrid, Postmark, "
        "Mailgun, etc.) and no bounce/unsubscribe handling strategy. Bare SMTP "
        "without a managed delivery provider causes deliverability failures, "
        "blacklisting, and regulatory violations (CAN-SPAM §7, GDPR Art. 6/7). "
        "Add an 'Email Delivery Strategy' section naming: (1) the ESP (AWS SES, "
        "SendGrid, Postmark, Mailgun, Resend); (2) DKIM/SPF/DMARC authentication; "
        "(3) bounce and complaint handling (suppression list); "
        "(4) unsubscribe mechanism for notification/marketing emails. "
        "(Kiro production-readiness email gate; CAN-SPAM Act §7; GDPR Art. 6/7; "
        "RFC 5321; RFC 8058).",
        line=trigger_line,
    )]


# ---------------------------------------------------------------------------
# PLAN-MISSING-SECRET-ROTATION
# ---------------------------------------------------------------------------
# Trigger: specific static-credential vocabulary (API keys, signing keys, etc.)
# on a non-fenced, non-heading plan line.
_SECRET_ROTATION_TRIGGER_RE = re.compile(
    r"\bapi[\s_-]?key\b"
    r"|\bsigning[\s_-]?key\b"
    r"|\bjwt[\s_-]?secret\b"
    r"|\boauth[\s_-]?secret\b"
    r"|\bclient[\s_-]?secret\b"
    r"|\bwebhook[\s_-]?secret\b"
    r"|\bencryption[\s_-]?key\b"
    r"|\bservice[\s_-]?account[\s_-]?key\b"
    r"|\bprivate[\s_-]?key\b",
    re.IGNORECASE,
)

# Silence: any rotation / expiry / lifecycle vocabulary anywhere in non-fenced text.
_SECRET_ROTATION_SILENCE_RE = re.compile(
    r"\brotat(?:e|es|ed|ing|ion)\b"
    r"|\bkey[\s_-]?rotat"
    r"|\bsecret[\s_-]?rotat"
    r"|\bcredential[\s_-]?rotat"
    r"|\bkey[\s_-]?expir"
    r"|\bsecret[\s_-]?expir"
    r"|\bcredential[\s_-]?expir"
    r"|\bttl[\s_-](?:for[\s_-])?secret"
    r"|\bkey[\s_-]?lifecycle\b"
    r"|\bsecret[\s_-]?lifecycle\b"
    r"|\bautomatic[\s_-]?rotation\b"
    r"|\bkms[\s_-]?key[\s_-]?rotation\b"
    r"|\bvault[\s_-]?dynamic\b"
    r"|\bshort[\s_-]?lived\b"
    r"|\bephemeral[\s_-]?credential",
    re.IGNORECASE,
)


def _plan_missing_secret_rotation(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Plan mentions API keys / signing keys but has no rotation or expiry strategy.

    Guard: deploy vocabulary present.
    Trigger: ≥1 non-fenced non-heading line contains specific static-credential vocab.
    Silence: any rotation/expiry/lifecycle vocabulary anywhere in non-fenced text.
    """
    p = catalog.get("PLAN-MISSING-SECRET-ROTATION")
    if p is None or not p.applies_to(art.type):
        return []
    # Deploy guard.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    # Trigger: static-credential vocab on ≥1 non-fenced non-heading line.
    trigger_line: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        if line.lstrip().startswith("#"):
            continue
        if _SECRET_ROTATION_TRIGGER_RE.search(line):
            trigger_line = i + 1
            break
    if trigger_line is None:
        return []
    # Silence: rotation/expiry vocabulary anywhere in non-fenced text.
    non_fenced_text = "\n".join(line for i, line in enumerate(lines) if not fenced[i])
    if _SECRET_ROTATION_SILENCE_RE.search(non_fenced_text):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-MISSING-SECRET-ROTATION: deployment plan provisions API keys, signing "
        "keys, or secrets with no rotation or expiry strategy. Long-lived static "
        "secrets are a critical attack surface — a leaked key grants persistent access "
        "until manually revoked. Add a 'Credential Rotation' section documenting: "
        "(1) rotation interval per credential type (e.g., API keys every 90 days, "
        "signing keys annually); (2) rotation mechanism (manual calendar alert, AWS "
        "KMS automatic rotation, HashiCorp Vault dynamic secrets, GCP Secret Manager "
        "rotation); (3) overlap/grace window for in-flight requests; (4) consumer "
        "update procedure. "
        "(AWS Well-Architected SEC02-BP03; NIST SP 800-57 §5.6 Cryptoperiods; "
        "CIS Controls v8 Control 5.4; OWASP API Security API2:2023).",
        line=trigger_line,
    )]


# ---------------------------------------------------------------------------
# PLAN-NO-STRUCTURED-LOGGING
# ---------------------------------------------------------------------------
# Trigger: application-logging vocabulary on a non-fenced, non-heading plan line.
_STRUCTURED_LOG_TRIGGER_RE = re.compile(
    r"\bapplication[\s_-]?log\b"
    r"|\bapp[\s_-]?log\b"
    r"|\bwrite[\s_-]?(?:to[\s_-]?)?log\b"
    r"|\blog[\s_-](?:entries|events|messages|statements|output)\b"
    r"|\blogger\b"
    r"|\blogs?\s+(?:all|every|each|request|error|event|message|exception)\b"
    r"|\berror[\s_-]?log\b"
    r"|\baccess[\s_-]?log\b"
    r"|\baudit[\s_-]?log\b"
    r"|\bservice[\s_-]?log\b",
    re.IGNORECASE,
)

# Silence: any structured-format vocabulary anywhere in non-fenced text.
_STRUCTURED_LOG_SILENCE_RE = re.compile(
    r"\bstructured[\s_-]?log\b"
    r"|\bjson[\s_-]?log\b"
    r"|\blogfmt\b"
    r"|\blog[\s_-]?format\b"
    r"|\blog[\s_-]?schema\b"
    r"|\becs[\s_-]?format\b"
    r"|\blog[\s_-]?json\b"
    r"|\bjson[\s_-]?format[\s_-]?log\b"
    r"|\blog[\s_-]?template\b"
    r"|\bstructured[\s_-]?logging\b"
    r"|\bopentelemetry[\s_-]?log\b"
    r"|\botel[\s_-]?log\b"
    r"|\bfluentd\b"
    r"|\bvector[\s_-]?log\b"
    r"|\bdatadog[\s_-]?log[\s_-]?format\b"
    r"|\bcloudwatch[\s_-]?log[\s_-]?format\b"
    r"|\bstackdriver[\s_-]?log\b"
    r"|\blog[\s_-]?drain\b",
    re.IGNORECASE,
)


def _plan_no_structured_logging(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Plan mentions logging but names no structured log format or schema strategy.

    Guard: deploy vocabulary present.
    Trigger: ≥1 non-fenced non-heading line contains application-logging vocabulary.
    Silence: any structured-format vocabulary anywhere in non-fenced text.
    """
    p = catalog.get("PLAN-NO-STRUCTURED-LOGGING")
    if p is None or not p.applies_to(art.type):
        return []
    # Deploy guard.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    # Trigger: logging vocab on ≥1 non-fenced non-heading line.
    trigger_line: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        if line.lstrip().startswith("#"):
            continue
        if _STRUCTURED_LOG_TRIGGER_RE.search(line):
            trigger_line = i + 1
            break
    if trigger_line is None:
        return []
    # Silence: structured-format vocabulary anywhere in non-fenced text.
    non_fenced_text = "\n".join(line for i, line in enumerate(lines) if not fenced[i])
    if _STRUCTURED_LOG_SILENCE_RE.search(non_fenced_text):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-NO-STRUCTURED-LOGGING: deployment plan mentions application logging "
        "but names no structured log format (JSON logs, logfmt, ECS) or log schema "
        "strategy. Unstructured text logs cannot be queried, alerted on, or "
        "correlated across services — teams cannot build dashboards or investigate "
        "incidents efficiently. Add a 'Logging Strategy' section documenting: "
        "(1) the structured format (JSON, logfmt, OpenTelemetry ECS); (2) the "
        "canonical fields (timestamp, level, service, trace_id, message); "
        "(3) the log transport and aggregation (Fluentd, Vector, CloudWatch, "
        "Datadog, Loki); (4) any sampling or PII-redaction rules. "
        "(12-Factor App Principle XI; OpenTelemetry Logging spec; "
        "Kiro production-readiness observability gate; Tessl engineering standards).",
        line=trigger_line,
    )]


# ---------------------------------------------------------------------------
# PLAN-MISSING-CDN
# ---------------------------------------------------------------------------
# Trigger: browser-facing / static-asset serving vocabulary.
_CDN_TRIGGER_VOCAB_RE = re.compile(
    r"\bSPA\b"
    r"|\bReact\b"
    r"|\bVue\b"
    r"|\bAngular\b"
    r"|\bNext\.?js\b"
    r"|\bNuxt\b"
    r"|\bSvelte\b"
    r"|\bfrontend\b"
    r"|\bweb[\s_-]?client\b"
    r"|\bstatic[\s_-]?assets?\b"
    r"|\bstatic[\s_-]?files?\b"
    r"|\bimages?\s+and\s+css\b"
    r"|\bcss\s+and\s+js\b",
    re.IGNORECASE,
)

# Silence: any CDN / edge-caching vocabulary anywhere in non-fenced text.
_CDN_SILENCE_RE = re.compile(
    r"\bCDN\b"
    r"|\bCloudFront\b"
    r"|\bCloudflare\b"
    r"|\bFastly\b"
    r"|\bAkamai\b"
    r"|\bedge[\s_-]?cache\b"
    r"|\bedge[\s_-]?network\b"
    r"|\bedgecast\b"
    r"|\bbunnycdn\b"
    r"|\bgcore\b"
    r"|\bazure[\s_-]?cdn\b"
    r"|\bgoogle[\s_-]?cloud[\s_-]?cdn\b"
    r"|\bcloud[\s_-]?storage.{0,10}cdn\b"
    r"|\bcdn.{0,10}s3\b"
    r"|\bs3.{0,10}cdn\b"
    r"|\bcache[\s_-]?control\b"
    r"|\bcache_control\b"
    r"|\bcache[\s_-]?headers?\b"
    r"|\bstatic[\s_-]?hosting\b"
    r"|\bcontent[\s_-]?delivery\b",
    re.IGNORECASE,
)


def _plan_missing_cdn(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Browser-facing deployment plan with no CDN/edge-caching strategy (PLAN-MISSING-CDN).

    Guard: deploy vocabulary present.
    Trigger: ≥1 non-fenced non-heading line contains browser/static-asset vocabulary.
    Silence: any CDN or edge-caching vocabulary anywhere in non-fenced text.
    """
    p = catalog.get("PLAN-MISSING-CDN")
    if p is None or not p.applies_to(art.type):
        return []
    has_deploy_section = any(_DEPLOY_SECTION_RE.search(s.title) for s in art.sections)
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    trigger_line: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        if line.lstrip().startswith("#"):
            continue
        if _CDN_TRIGGER_VOCAB_RE.search(line):
            trigger_line = i + 1
            break
    if trigger_line is None:
        return []
    non_fenced_text = "\n".join(line for i, line in enumerate(lines) if not fenced[i])
    if _CDN_SILENCE_RE.search(non_fenced_text):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-MISSING-CDN: deployment plan describes a browser-facing application or "
        "serves static assets (SPA/React/Vue/Angular/Next.js/Nuxt/Svelte/frontend/"
        "static assets) but has no CDN or edge-caching strategy. Without a CDN, "
        "static assets are served from the origin on every request, increasing latency "
        "for globally distributed users and adding unnecessary load to the origin server. "
        "Add a CDN section naming the provider (CloudFront/Cloudflare/Fastly/Akamai/"
        "Azure CDN/Google Cloud CDN), the cache-control headers strategy, and the "
        "cache-invalidation approach on deployments. "
        "(Tessl deployment checklist; AWS Well-Architected PE-11; Google Core Web Vitals).",
        line=trigger_line,
    )]


# ---------------------------------------------------------------------------
# PLAN-MISSING-CONTAINER-REGISTRY
# ---------------------------------------------------------------------------
# Trigger: reuses _CONTAINER_VOCAB_RE (docker/k8s/helm/pod/oci image).
# Silence: any container registry vocabulary anywhere in non-fenced text.
_CONTAINER_REGISTRY_SILENCE_RE = re.compile(
    r"\bECR\b"
    r"|\bGCR\b"
    r"|\bgcr\.io\b"
    r"|\bACR\b"
    r"|\bghcr\.io\b"
    r"|\bdocker\.io\b"
    r"|\bdocker[\s_-]?hub\b"
    r"|\bcontainer[\s_-]?registry\b"
    r"|\bimage[\s_-]?registry\b"
    r"|\bregistry\b"
    r"|\bimage[\s_-]?pull[\s_-]?policy\b"
    r"|\bimage[\s_-]?tag\b"
    r"|\bdocker[\s_-]?tag\b"
    r"|\bharbor\b"
    r"|\bnexus\b"
    r"|\bquay\.io\b"
    r"|\bartifactory\b"
    r"|\bcrane\b"
    r"|\bskopeo\b",
    re.IGNORECASE,
)


def _plan_missing_container_registry(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Container/Docker deployment plan with no image registry strategy (PLAN-MISSING-CONTAINER-REGISTRY).

    Guard: deploy vocabulary present.
    Trigger: ≥1 non-fenced non-heading line contains container/orchestration vocab.
    Silence: any container registry vocabulary anywhere in non-fenced text.
    """
    p = catalog.get("PLAN-MISSING-CONTAINER-REGISTRY")
    if p is None or not p.applies_to(art.type):
        return []
    has_deploy_section = any(_DEPLOY_SECTION_RE.search(s.title) for s in art.sections)
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    trigger_line: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        if line.lstrip().startswith("#"):
            continue
        if _CONTAINER_VOCAB_RE.search(line):
            trigger_line = i + 1
            break
    if trigger_line is None:
        return []
    non_fenced_text = "\n".join(line for i, line in enumerate(lines) if not fenced[i])
    if _CONTAINER_REGISTRY_SILENCE_RE.search(non_fenced_text):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-MISSING-CONTAINER-REGISTRY: deployment plan uses container/Docker/Kubernetes "
        "vocabulary but has no container image registry strategy. Without a defined registry, "
        "teams do not know where images are stored, how they are versioned/tagged, or whether "
        "they are scanned for vulnerabilities before deployment. Using public Docker Hub without "
        "digest pinning is a supply chain risk (OWASP CICD-SEC-9). Add a registry section "
        "naming the provider (ECR/GCR/ghcr.io/ACR/Harbor/Nexus), the image-tagging convention "
        "(semver or SHA-based; avoid 'latest' in production), the image pull policy, and the "
        "vulnerability scanning tool. "
        "(Kiro production-readiness; Tessl Deployment Checklist; CNCF best practices; "
        "OWASP CICD-SEC-9).",
        line=trigger_line,
    )]


# ---------------------------------------------------------------------------
# PLAN-MISSING-DISTRIBUTED-TRACING
# ---------------------------------------------------------------------------
# Trigger: microservices / service-mesh / multi-service orchestration vocab.
_MICROSERVICE_VOCAB_RE = re.compile(
    r"\bmicroservice[s]?\b"
    r"|\bservice[\s_-]?mesh\b"
    r"|\bservice[\s_-]?discovery\b"
    r"|\bapi[\s_-]?gateway\b"
    r"|\binter[\s_-]?service\b"
    r"|\bservice[\s_-]?to[\s_-]?service\b"
    r"|\bsidecar\b"
    r"|\bIstio\b"
    r"|\bEnvoy\b"
    r"|\bLinkerd\b"
    r"|\bevent[\s_-]?driven[\s_-]?(?:architecture|system|microservice)\b"
    r"|\bdistributed[\s_-]?system[s]?\b"
    r"|\bmultiple[\s_-]?service[s]?\b",
    re.IGNORECASE,
)

# Silence: any distributed-tracing tool or vocabulary anywhere in non-fenced text.
_DISTRIBUTED_TRACING_RE = re.compile(
    r"\bopentelemetry\b"
    r"|\bOTEL\b"
    r"|\bjaeger\b"
    r"|\bzipkin\b"
    r"|\bx[\s_-]?ray\b"
    r"|\bdistributed[\s_-]?trac(?:e|ing)\b"
    r"|\btrace[\s_-]?id\b"
    r"|\bcorrelation[\s_-]?id\b"
    r"|\btraceparent\b"
    r"|\bW3C[\s_-]?trace\b"
    r"|\btempo\b"
    r"|\bdynatrace\b"
    r"|\bnew[\s_-]?relic.*trac\b"
    r"|\bAPM\b"
    r"|\bOtlp\b"
    r"|\bOTLP\b",
    re.IGNORECASE,
)


def _plan_missing_distributed_tracing(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Microservices deployment plan with no distributed-tracing strategy.

    In a multi-service architecture, a single user request fans out across many
    services. Without distributed tracing (correlation IDs, spans, trace context
    propagation), diagnosing latency regressions and cross-service errors is nearly
    impossible. Kiro production-readiness gates require distributed tracing for any
    multi-service deployment. OpenTelemetry is the CNCF standard for trace
    instrumentation.

    Guard: deploy vocabulary present.
    Trigger: ≥1 non-fenced non-heading line with microservices/service-mesh vocab.
    Silence: any distributed-tracing vocabulary anywhere in non-fenced text.
    """
    p = catalog.get("PLAN-MISSING-DISTRIBUTED-TRACING")
    if p is None or not p.applies_to(art.type):
        return []
    # Deploy guard.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    # Trigger: microservices/service-mesh vocab on ≥1 non-fenced non-heading line.
    trigger_line: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        if line.lstrip().startswith("#"):
            continue
        if _MICROSERVICE_VOCAB_RE.search(line):
            trigger_line = i + 1
            break
    if trigger_line is None:
        return []
    # Silence: distributed-tracing vocabulary anywhere in non-fenced text.
    non_fenced_text = "\n".join(line for i, line in enumerate(lines) if not fenced[i])
    if _DISTRIBUTED_TRACING_RE.search(non_fenced_text):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-MISSING-DISTRIBUTED-TRACING: deployment plan describes a "
        "microservices or multi-service system but has no distributed-tracing "
        "strategy. Without trace context propagation (OpenTelemetry/Jaeger/Zipkin/"
        "X-Ray), diagnosing cross-service latency and errors is impractical. Add a "
        "distributed tracing section naming the instrumentation library, trace "
        "backend, and correlation-ID propagation approach (Kiro production-readiness, "
        "CNCF Cloud Native Trail Map — Observability).",
        line=trigger_line,
    )]


# ---------------------------------------------------------------------------
# PLAN-MISSING-API-GATEWAY
# ---------------------------------------------------------------------------
# Silence: any API gateway / ingress controller vocabulary anywhere in non-fenced text.
_API_GATEWAY_SILENCE_RE = re.compile(
    r"\bapi[\s_-]?gateway\b"
    r"|\bkong\b"
    r"|\baws[\s_-]?api[\s_-]?gateway\b"
    r"|\bazure[\s_-]?api[\s_-]?management\b"
    r"|\bnginx[\s_-]?ingress\b"
    r"|\benvoy[\s_-]?(?:proxy|gateway|ingress)\b"
    r"|\bistio[\s_-]?(?:ingress|gateway)\b"
    r"|\btraefik\b"
    r"|\bambassador\b"
    r"|\bapigee\b"
    r"|\bgravitee\b"
    r"|\btyk\b"
    r"|\bhaproxy\b"
    r"|\bingress[\s_-]?controller\b"
    r"|\breverse[\s_-]?proxy\b"
    r"|\bedge[\s_-]?service\b"
    r"|\bBFF\b"
    r"|\bbackend[\s_-]?for[\s_-]?frontend\b"
    r"|\bkubernetes[\s_-]?ingress\b"
    r"|\bk8s[\s_-]?ingress\b"
    r"|\baws[\s_-]?alb\b"
    r"|\bapplication[\s_-]?load[\s_-]?balancer\b",
    re.IGNORECASE,
)


def _plan_missing_api_gateway(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Microservices deployment plan with no API gateway or ingress strategy.

    Without a unified entry point (API gateway or ingress controller), microservices
    architectures suffer N-to-N coupling, duplicated auth/rate-limiting logic, and
    no centralized routing or security policy. Kiro production-readiness, Netflix/AWS
    microservices best practices, and CNCF Cloud Native Landscape all require an
    API gateway or ingress for any multi-service deployment.

    Guard: deploy vocabulary present.
    Trigger: ≥1 non-fenced non-heading line with microservices/service-mesh vocab.
    Silence: any API gateway / ingress controller vocabulary anywhere in non-fenced text.
    """
    p = catalog.get("PLAN-MISSING-API-GATEWAY")
    if p is None or not p.applies_to(art.type):
        return []
    # Deploy guard.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    # Trigger: microservices/service-mesh vocab on ≥1 non-fenced non-heading line.
    trigger_line: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        if line.lstrip().startswith("#"):
            continue
        if _MICROSERVICE_VOCAB_RE.search(line):
            trigger_line = i + 1
            break
    if trigger_line is None:
        return []
    # Silence: API gateway / ingress vocabulary anywhere in non-fenced text.
    non_fenced_text = "\n".join(line for i, line in enumerate(lines) if not fenced[i])
    if _API_GATEWAY_SILENCE_RE.search(non_fenced_text):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-MISSING-API-GATEWAY: deployment plan describes a microservices or "
        "multi-service system but has no API gateway or ingress controller strategy. "
        "Without a unified entry point, each service must implement its own auth, "
        "rate-limiting, and routing, creating N-to-N coupling. Add an API gateway or "
        "ingress strategy (Kong, AWS API Gateway, nginx ingress, Envoy, Traefik, "
        "Istio ingress, or a BFF) to centralize cross-cutting concerns "
        "(Kiro production-readiness, Netflix/AWS microservices best practices, CNCF).",
        line=trigger_line,
    )]


# ---------------------------------------------------------------------------
# PLAN-MISSING-CACHING-STRATEGY
# ---------------------------------------------------------------------------
# Trigger: read-heavy / hot-data / high-query vocabulary in a plan.
_READ_HEAVY_VOCAB_RE = re.compile(
    r"\bread[\s_-]?(?:heavy|intensive|dominated|bound)\b"
    r"|\bhigh[\s_-]?(?:read|query)\b"
    r"|\bfrequently[\s_-]?(?:accessed|queried|read)\b"
    r"|\bquery[\s_-]?(?:heavy|intensive|dominated)\b"
    r"|\bhot[\s_-]?(?:data|path|objects?|spot)\b"
    r"|\bdatabase[\s_-]?(?:contention|bottleneck|overload)\b"
    r"|\bn\+1[\s_-]?quer(?:y|ies)\b"
    r"|\b(?:millions?|billions?)\s+(?:of\s+)?(?:reads?|queries|lookups?)\b",
    re.IGNORECASE,
)

# Silence: any caching / read-scaling vocabulary anywhere in non-fenced text.
_CACHING_SILENCE_RE = re.compile(
    r"\bredis\b"
    r"|\bmemcached\b"
    r"|\belasticache\b"
    r"|\bhazelcast\b"
    r"|\bdragonflydb\b"
    r"|\bkeydb\b"
    r"|\bcdn\b"
    r"|\bcloudfront\b"
    r"|\bfastly\b"
    r"|\bakamai\b"
    r"|\bvarnish\b"
    r"|\bcache[\s_-]?(?:aside|layer|strategy|policy|ttl|invalidation|store|cluster|hit|warm)\b"
    r"|\bin[\s_-]?memory[\s_-]?cache\b"
    r"|\bdistributed[\s_-]?cache\b"
    r"|\bwrite[\s_-]?(?:through|behind|back)[\s_-]?cache\b"
    r"|\bhttp[\s_-]?(?:cache|caching)\b"
    r"|\bcache[\s_-]?control\b"
    r"|\betag\b"
    r"|\bread[\s_-]?replica\b"
    r"|\bdatabase[\s_-]?replica\b"
    r"|\bmaterialized[\s_-]?view\b"
    r"|\bquery[\s_-]?cache\b"
    r"|\bobject[\s_-]?cache\b"
    r"|\bpage[\s_-]?cache\b"
    r"|\bedge[\s_-]?cache\b",
    re.IGNORECASE,
)


def _plan_missing_caching_strategy(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Read-heavy deployment plan with no caching strategy (PLAN-MISSING-CACHING-STRATEGY).

    A plan that cites read-heavy workloads, hot data, or database contention without
    a caching strategy leaves a critical performance layer unaddressed. Kiro
    production-readiness, AWS Well-Architected (Performance Efficiency), and Google
    SRE best practices all require an explicit caching strategy for read-bound services.

    Guard: deploy vocabulary present.
    Trigger: ≥1 non-fenced non-heading line with read-heavy/hot-data vocab.
    Silence: any caching / read-scaling vocabulary anywhere in non-fenced text.
    """
    p = catalog.get("PLAN-MISSING-CACHING-STRATEGY")
    if p is None or not p.applies_to(art.type):
        return []
    # Deploy guard.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    # Trigger: read-heavy/hot-data vocab on ≥1 non-fenced non-heading line.
    trigger_line: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        if line.lstrip().startswith("#"):
            continue
        if _READ_HEAVY_VOCAB_RE.search(line):
            trigger_line = i + 1
            break
    if trigger_line is None:
        return []
    # Silence: caching vocabulary anywhere in non-fenced text.
    non_fenced_text = "\n".join(line for i, line in enumerate(lines) if not fenced[i])
    if _CACHING_SILENCE_RE.search(non_fenced_text):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-MISSING-CACHING-STRATEGY: deployment plan describes a read-heavy, "
        "hot-data, or high-query workload but has no caching strategy. Without a "
        "caching layer (Redis, Memcached, CDN, cache-aside), read-bound services "
        "routinely hit database bottlenecks in production. Add a caching strategy "
        "that specifies the cache store, TTL per entity type, invalidation approach, "
        "and cache-miss handling "
        "(Kiro production-readiness, AWS Well-Architected, Google SRE Book Ch 15).",
        line=trigger_line,
    )]


# ---------------------------------------------------------------------------
# PLAN-MISSING-LOAD-TEST
# ---------------------------------------------------------------------------
# Performance-sensitive signals: throughput, concurrency, TPS/RPS, peak load vocab.
_PERF_SENSITIVE_RE = re.compile(
    r"\bhigh[\s_-]?(?:volume|traffic|load|throughput)\b"
    r"|\bconcurrent[\s_-]?(?:users?|requests?|connections?|sessions?)\b"
    r"|\b(?:peak|burst)[\s_-]?(?:load|traffic|demand|throughput)\b"
    r"|\b\d[\d,]*\s*(?:k\s+)?(?:tps|rps|qps)\b"
    r"|\b(?:requests?|transactions?)\s+per\s+(?:second|minute)\b"
    r"|\bthroughput\s+(?:target|sla|slo|requirement|nfr|goal)\b"
    r"|\b\d[\d,]*\s+(?:thousand|million)\s+(?:concurrent|simultaneous)\b",
    re.IGNORECASE,
)

# Load-test silence: any of these terms means a load-test plan is present.
_LOAD_TEST_SILENCE_RE = re.compile(
    r"\bload[\s_-]?test\w*\b"
    r"|\bperformance[\s_-]?test\w*\b"
    r"|\bstress[\s_-]?test\w*\b"
    r"|\bsoak[\s_-]?test\w*\b"
    r"|\bvolume[\s_-]?test\w*\b"
    r"|\bperftest\b"
    r"|\bbenchmark(?:ing)?\b"
    r"|\bjmeter\b"
    r"|\bk6\b"
    r"|\blocust\b"
    r"|\bartillery\b"
    r"|\bgatling\b"
    r"|\bvegeta\b"
    r"|\bngrinder\b"
    r"|\bblaze?meter\b",
    re.IGNORECASE,
)


def _plan_missing_load_test(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Deployment plan with performance-sensitive targets but no load-test strategy (PLAN-MISSING-LOAD-TEST).

    Tessl spec-first requires plans citing throughput/concurrency/TPS targets to include
    a load-testing strategy. ISO 25010 §8.5 (Performance Efficiency testability) requires
    performance NFRs to be verified by performance tests. Distinct from
    PLAN-NO-TESTING-STRATEGY (fires when NO testing vocab exists): a plan can name unit
    and integration tests and still omit load testing entirely.
    """
    p = catalog.get("PLAN-MISSING-LOAD-TEST")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard A: deployment vocabulary must be present.
    has_deploy_section = any(_DEPLOY_SECTION_RE.search(s.title) for s in art.sections)
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    # Guard B: find first non-fenced non-heading line with performance-sensitive vocabulary.
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    perf_hit: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if _PERF_SENSITIVE_RE.search(line):
            perf_hit = i + 1
            break
    if perf_hit is None:
        return []
    # Silence: any load-test vocabulary anywhere in the document.
    if _LOAD_TEST_SILENCE_RE.search(art.raw):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-MISSING-LOAD-TEST: deployment plan specifies performance targets "
        "(throughput/concurrency/TPS/RPS/peak load) but has no load-testing or "
        "performance-testing strategy. Add a load-test section naming the tool "
        "(k6/JMeter/Locust/Gatling/Vegeta), target metrics, and pass/fail thresholds "
        "(Tessl spec-first deployment checklist, ISO 25010 §8.5 Performance Efficiency).",
        line=perf_hit,
    )]


# PLAN-MISSING-ENCRYPTION-AT-REST: sensitive data stored without at-rest encryption strategy.
# ---------------------------------------------------------------------------

# Storage trigger: plan mentions a persistent store that could hold sensitive data.
_ENCRYPTION_STORAGE_RE = re.compile(
    r"\bpostgres(?:ql)?\b"
    r"|\bmysql\b"
    r"|\bmariadb\b"
    r"|\bmongodb\b"
    r"|\bredis\b"
    r"|\bs3[\s_-]?bucket\b"
    r"|\bgcs[\s_-]?bucket\b"
    r"|\bazure[\s_-]?blob\b"
    r"|\bblob[\s_-]?storage\b"
    r"|\bobject[\s_-]?stor(?:age|e)\b"
    r"|\bdata(?:base|[\s_-]store|[\s_-]volume)\b"
    r"|\bpersistent[\s_-]stor(?:age|e)\b",
    re.IGNORECASE,
)

# Sensitivity trigger: plan deals with personal/sensitive data.
_ENCRYPTION_SENSITIVE_RE = re.compile(
    r"\buser[\s_-]?data\b"
    r"|\bpersonal[\s_-]?data\b"
    r"|\bP\.?I\.?I\.?\b"
    r"|\bemail[\s_-]?address\b"
    r"|\bphone[\s_-]?number\b"
    r"|\bpayment\b"
    r"|\bcredit[\s_-]?card\b"
    r"|\bhealth[\s_-]?record\b"
    r"|\bmedical[\s_-]?record\b"
    r"|\bsensitive[\s_-]?data\b"
    r"|\bpersonally[\s_-]identifiable\b"
    r"|\bHIPAA\b"
    r"|\bGDPR\b"
    r"|\bCCPA\b",
    re.IGNORECASE,
)

# Silence: any at-rest encryption vocabulary anywhere in non-fenced text.
_ENCRYPT_AT_REST_RE = re.compile(
    r"\bencrypt\w{0,10}\s+at[\s_-]?rest\b"
    r"|\bat[\s_-]?rest\s+\w{0,10}encr\w*\b"
    r"|\bkms\b"
    r"|\baes[\s_-]?(?:128|192|256)\b"
    r"|\bdata[\s_-]?encrypt\w*\b"
    r"|\bserver[\s_-]?side[\s_-]?encr\w*\b"
    r"|\bsse[\s_-]?[a-z0-9]{0,5}\b"
    r"|\btransparent[\s_-]?encr\w*\b"
    r"|\bdisk[\s_-]?encr\w*\b"
    r"|\bvolume[\s_-]?encr\w*\b"
    r"|\b(?:rds|ebs|gcs|azure)[\s_-]?encr\w*\b"
    r"|\btde\b"
    r"|\bcmk\b"
    r"|\bcustomer[\s_-]managed[\s_-]key\b",
    re.IGNORECASE,
)


def _plan_missing_encryption_at_rest(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Deployment plan stores sensitive data but has no at-rest encryption strategy
    (PLAN-MISSING-ENCRYPTION-AT-REST).

    OWASP A02:2021 (Cryptographic Failures) requires encryption at rest for sensitive data.
    GDPR Art. 32 mandates encryption of personal data as a technical security measure.
    SOC 2 CC6.1 requires assets containing sensitive data to be encrypted at rest.

    Guard: deploy vocabulary AND storage vocabulary AND sensitivity vocabulary must all be
    present in the document. Silence: any at-rest encryption vocabulary (_ENCRYPT_AT_REST_RE)
    found in non-fenced text. One aggregate finding at first storage-trigger line.
    """
    p = catalog.get("PLAN-MISSING-ENCRYPTION-AT-REST")
    if p is None or not p.applies_to(art.type):
        return []
    # Deploy guard.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    non_fenced_text = "\n".join(line for i, line in enumerate(lines) if not fenced[i])
    # Guard: storage vocabulary must be present.
    if not _ENCRYPTION_STORAGE_RE.search(non_fenced_text):
        return []
    # Guard: sensitivity vocabulary must be present.
    if not _ENCRYPTION_SENSITIVE_RE.search(non_fenced_text):
        return []
    # Silence: at-rest encryption vocabulary found anywhere in non-fenced text.
    if _ENCRYPT_AT_REST_RE.search(non_fenced_text):
        return []
    # Trigger: find first non-fenced non-heading storage-trigger line.
    trigger_line: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        if line.lstrip().startswith("#"):
            continue
        if _ENCRYPTION_STORAGE_RE.search(line):
            trigger_line = i + 1
            break
    if trigger_line is None:
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-MISSING-ENCRYPTION-AT-REST: deployment plan stores sensitive/personal data "
        "(PII, payment, health records, or GDPR-regulated data) in a database or object "
        "store with no encryption-at-rest strategy. Specify the encryption algorithm "
        "(AES-256), key management tool (AWS KMS, GCP KMS, Azure Key Vault), and whether "
        "encryption is server-side (SSE, TDE) or transparent "
        "(OWASP A02:2021 Cryptographic Failures, GDPR Art. 32, SOC 2 CC6.1).",
        line=trigger_line,
    )]


# PLAN-MISSING-DEPENDENCY-VULNERABILITY-SCAN: new packages/libraries without vuln scanning.
# ---------------------------------------------------------------------------

# Trigger: plan line describing installing or adding a new package/library/dependency.
_NEW_DEP_VOCAB_RE = re.compile(
    r"\bnpm\s+install\b"
    r"|\bpip\s+install\b"
    r"|\byarn\s+add\b"
    r"|\bpoetry\s+add\b"
    r"|\bgo\s+get\b"
    r"|\bcargo\s+add\b"
    r"|\bgem\s+install\b"
    r"|\bapt[\s-]get\s+install\b"
    r"|\bbrew\s+install\b"
    r"|\bnew\b.{0,30}\b(?:package|library|lib)\b"
    r"|\badd\b.{0,30}\bdependenc(?:y|ies)\b"
    r"|\bthird[\s-]?party\b.{0,20}\blib\b"
    r"|\bvendor\b.{0,20}\blib\b"
    r"|\binstall\b.{0,20}\bpackage\b"
    r"|\badd\b.{0,20}\bpackage\b",
    re.IGNORECASE,
)

# Silence: any dependency vulnerability scanning tool or strategy anywhere in the document.
_DEP_VULN_SCAN_SILENCE_RE = re.compile(
    r"\bsnyk\b"
    r"|\bdependabot\b"
    r"|\bdependency[\s-]check\b"
    r"|\bowasp\b.{0,20}\bdep\b"
    r"|\bnpm\s+audit\b"
    r"|\bpip[\s-]audit\b"
    r"|\bsafety[\s-]check\b"
    r"|\btrivy\b"
    r"|\bgrype\b"
    r"|\bosv[\s-]?scan\b"
    r"|\bgovulncheck\b"
    r"|\bbundler[\s-]audit\b"
    r"|\bvuln\w*[\s-]scan\b"
    r"|\bsecurity[\s-]audit\b"
    r"|\bsupply[\s-]chain\b"
    r"|\bsbom\b"
    r"|\bsoftware[\s-]bill\b",
    re.IGNORECASE,
)


def _plan_missing_dependency_vulnerability_scan(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Deployment plan introduces new dependencies but has no vulnerability scanning strategy
    (PLAN-MISSING-DEPENDENCY-VULNERABILITY-SCAN).

    OWASP A06:2021 (Vulnerable and Outdated Components) is a top-ten web application security
    risk. Kiro production-readiness gate and Tessl security checklist both require a dependency
    vulnerability audit step. ISO/IEC 27001 A.12.6 requires technical vulnerability management.
    """
    p = catalog.get("PLAN-MISSING-DEPENDENCY-VULNERABILITY-SCAN")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard: deployment vocabulary must be present.
    has_deploy_section = any(_DEPLOY_SECTION_RE.search(s.title) for s in art.sections)
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    # Trigger: find first non-fenced non-heading line with new-dependency vocabulary.
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    trigger_line: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if _NEW_DEP_VOCAB_RE.search(line):
            trigger_line = i + 1
            break
    if trigger_line is None:
        return []
    # Silence: any vulnerability scanning vocabulary anywhere in the document.
    if _DEP_VULN_SCAN_SILENCE_RE.search(art.raw):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-MISSING-DEPENDENCY-VULNERABILITY-SCAN: deployment plan introduces new "
        "packages or libraries but has no dependency vulnerability scanning strategy. Add a "
        "'Dependency Security Audit' section naming the scanner (Snyk, npm audit, pip-audit, "
        "Trivy, Dependabot), when it runs (CI step after install), and the policy for "
        "blocking deploys on HIGH/CRITICAL CVEs "
        "(OWASP A06:2021, Kiro production-readiness gate, ISO/IEC 27001 A.12.6).",
        line=trigger_line,
    )]


# PLAN-MISSING-PENETRATION-TEST: plan with auth/payment but no pen-test mention.
# ---------------------------------------------------------------------------

# Trigger: non-fenced plan line with auth/payment/PII vocabulary.
_PEN_TEST_AUTH_PAYMENT_RE = re.compile(
    r"\bauth(?:entication|enticate|orization|orize)?\b"
    r"|\bjwt\b"
    r"|\boauth\b"
    r"|\boidc\b"
    r"|\bsaml\b"
    r"|\bpasswords?\b"
    r"|\bpayments?\b"
    r"|\bstripe\b"
    r"|\bbraintree\b"
    r"|\bpaypal\b"
    r"|\bcard\s+(?:number|data|processing)\b"
    r"|\bcredit\s+card\b"
    r"|\bdebit\s+card\b"
    r"|\bpci[\s-]?dss\b"
    r"|\bpersonal\s+(?:data|information)\b"
    r"|\bpii\b"
    r"|\bphi\b"
    r"|\bgdpr\b"
    r"|\bhipaa\b",
    re.IGNORECASE,
)

# Silence: any penetration-testing or DAST vocabulary anywhere in document.
_PEN_TEST_SILENCE_RE = re.compile(
    r"\bpenetration[\s-]test\b"
    r"|\bpen[\s-]test\b"
    r"|\bpentest\b"
    r"|\bsecurity[\s-]audit\b"
    r"|\bsecurity[\s-]assessment\b"
    r"|\bdast\b"
    r"|\bdynamic[\s-]application[\s-]security\b"
    r"|\bred[\s-]team\b"
    r"|\bowasp[\s-]zap\b"
    r"|\bburp[\s-]suite\b"
    r"|\bappsec[\s-]review\b"
    r"|\bethical[\s-]hack\b"
    r"|\bsecurity[\s-]test\b",
    re.IGNORECASE,
)


def _plan_missing_penetration_test(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Deployment plan mentions auth/payment/PII but has no penetration testing mention
    (PLAN-MISSING-PENETRATION-TEST).

    OWASP ASVS V14, PCI DSS Req 11.3, NIST SP 800-115, and CIS Controls v8 #18 all
    require application-level penetration testing for systems handling authentication,
    payments, or personal data.
    """
    p = catalog.get("PLAN-MISSING-PENETRATION-TEST")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard: deployment vocabulary must be present.
    has_deploy_section = any(_DEPLOY_SECTION_RE.search(s.title) for s in art.sections)
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    # Silence: any pen-test vocabulary anywhere in the document.
    if _PEN_TEST_SILENCE_RE.search(art.raw):
        return []
    # Trigger: find first non-fenced non-heading line with auth/payment/PII vocabulary.
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    trigger_line: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if _PEN_TEST_AUTH_PAYMENT_RE.search(line):
            trigger_line = i + 1
            break
    if trigger_line is None:
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-MISSING-PENETRATION-TEST: deployment plan describes authentication, "
        "payment processing, or personal-data handling but has no mention of "
        "penetration testing or dynamic application security testing. Add a "
        "'Security Testing' section naming the approach (external pen test, DAST "
        "scan with OWASP ZAP/Burp Suite), scope, frequency, and go-live gate. "
        "(OWASP ASVS V14; PCI DSS Req 11.3; NIST SP 800-115; CIS Controls v8 #18).",
        line=trigger_line,
    )]


# PLAN-NO-TLS-ENFORCEMENT: plan exposes API/web service with no TLS/HTTPS transport security.
# ---------------------------------------------------------------------------

# Trigger: plan line with API-exposure vocabulary (REST, GraphQL, gRPC, webhook, web service…).
_TLS_API_VOCAB_RE = re.compile(
    r"\bapi\b"
    r"|\brest(?:ful)?\b"
    r"|\bgraphql\b"
    r"|\bgrpc\b"
    r"|\bwebhook\b"
    r"|\bhttp\s+(?:api|service|server|endpoint|request)\b"
    r"|\bweb\s+(?:service|server|application|app)\b"
    r"|\bexposes?\s+(?:port|endpoint)\b"
    r"|\bpublic\s+(?:api|endpoint|service)\b"
    r"|\bclient\s+(?:request|traffic)\b",
    re.IGNORECASE,
)

# Silence: any TLS/HTTPS/SSL vocabulary anywhere in the document.
_TLS_ENFORCEMENT_SILENCE_RE = re.compile(
    r"\btls\b"
    r"|\bhttps\b"
    r"|\bssl\b"
    r"|\bcertif(?:icate)?\b"
    r"|\bmtls\b"
    r"|\bmutual\s+tls\b"
    r"|\btransport\s+(?:layer\s+)?security\b"
    r"|\bacm\b"
    r"|\blet'?s\s+encrypt\b"
    r"|\bhsts\b"
    r"|\bstarttls\b"
    r"|\bport\s+443\b"
    r"|\btls[\s-]terminat\b"
    r"|\bssl[\s-]terminat\b"
    r"|\bssl[\s-]offload\b",
    re.IGNORECASE,
)


def _plan_no_tls_enforcement(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Deployment plan exposes an API or web service with no TLS/HTTPS transport security
    (PLAN-NO-TLS-ENFORCEMENT).

    OWASP A02:2021 (Cryptographic Failures) covers data in transit. The existing
    PLAN-MISSING-SECURITY fires only when ALL security vocabulary is absent — it is silenced
    the moment any auth keyword (JWT, OAuth) appears. A plan that mentions JWT but says nothing
    about TLS silences PLAN-MISSING-SECURITY while leaving transport encryption unaddressed.
    PLAN-MISSING-ENCRYPTION-AT-REST covers data at rest; this covers data in transit.

    Guard: deploy vocabulary present.
    Trigger: ≥1 non-fenced non-heading line contains API-exposure vocabulary.
    Silence: any TLS/HTTPS/SSL vocabulary present anywhere in the doc.
    """
    p = catalog.get("PLAN-NO-TLS-ENFORCEMENT")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard: must look like a deployment plan.
    has_deploy_section = any(
        _DEPLOY_SECTION_RE.search(s.title) for s in art.sections
    )
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    # Silence: any TLS/HTTPS/SSL vocabulary anywhere in the document (non-fenced).
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    non_fenced_text = "\n".join(line for i, line in enumerate(lines) if not fenced[i])
    if _TLS_ENFORCEMENT_SILENCE_RE.search(non_fenced_text):
        return []
    # Trigger: find first non-fenced non-heading line with API-exposure vocabulary.
    trigger_line: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        stripped = line.lstrip()
        if stripped.startswith("#"):
            continue
        if _TLS_API_VOCAB_RE.search(line):
            trigger_line = i + 1
            break
    if trigger_line is None:
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-NO-TLS-ENFORCEMENT: deployment plan exposes an API or web service but "
        "specifies no TLS/HTTPS transport security. Enforce TLS for all client-facing "
        "traffic: terminate TLS at the load balancer (AWS ALB with ACM certificate, "
        "nginx with Let's Encrypt, or a service-mesh sidecar for mTLS). Redirect HTTP "
        "to HTTPS (HSTS header, port 443 only). "
        "(OWASP A02:2021 Cryptographic Failures, Kiro security gate, CNCF security trail).",
        line=trigger_line,
    )]


# PLAN-MISSING-SMOKE-TEST: production/staging deploy with no post-deploy smoke-test strategy.
# ---------------------------------------------------------------------------

# Trigger: plan line describing a release to production or staging environment.
_PROD_DEPLOY_RE = re.compile(
    r"\bto\s+prod(?:uction)?\b"
    r"|\bprod(?:uction)?\s+(?:deploy\w*|release|environment)\b"
    r"|\bproduction\s+(?:release|environment|deploy\w*|pipeline)\b"
    r"|\bgo[\s_-]?live\b"
    r"|\bship\w*\s+to\s+prod(?:uction)?\b"
    r"|\bto\s+stag(?:ing)?\b"
    r"|\bstag(?:ing)?\s+(?:deploy\w*|environment|pipeline)\b"
    r"|\brelease\s+to\s+prod(?:uction)?\b",
    re.IGNORECASE,
)

# Silence: any post-deploy smoke test / verification vocabulary anywhere in the document.
_SMOKE_TEST_SILENCE_RE = re.compile(
    r"\bsmoke[\s_-]?test\b"
    r"|\bpost[\s_-]?deploy\w*\s+test\b"
    r"|\bpost[\s_-]?release\s+check\b"
    r"|\bsanity[\s_-]?check\b"
    r"|\bdeploy\w*\s+sanity\b"
    r"|\bpost[\s_-]?deploy\w*\s+verif\w*\b"
    r"|\bverif\w*\s+deploy\w*\b"
    r"|\bpost[\s_-]?deploy\w*\s+validat\w*\b"
    r"|\bdeploy\w*\s+validat\w*\b"
    r"|\bacceptance\s+test\w*\s+after\b"
    r"|\be2e\s+after\s+deploy\w*\b"
    r"|\bhealthcheck\s+after\s+deploy\w*\b"
    r"|\brollout\s+validat\w*\b"
    r"|\bdeployment\s+verif\w*\b"
    r"|\bdeployment\s+validat\w*\b",
    re.IGNORECASE,
)


def _plan_missing_smoke_test(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Deployment plan releases to production/staging but has no post-deploy smoke test
    (PLAN-MISSING-SMOKE-TEST).

    Kiro production-readiness gate requires a post-deploy verification step. Tessl's
    spec-first deployment checklist mandates a deploy-validation stage. Google SRE Book
    Ch.17 treats smoke tests as a mandatory post-deploy layer.

    Distinct from PLAN-NO-TESTING-STRATEGY (no testing at all), PLAN-MISSING-HEALTH-CHECK
    (runtime liveness probes), and PLAN-MISSING-LOAD-TEST (performance testing).
    """
    p = catalog.get("PLAN-MISSING-SMOKE-TEST")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard: deployment vocabulary must be present.
    has_deploy_section = any(_DEPLOY_SECTION_RE.search(s.title) for s in art.sections)
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    # Trigger: find first non-fenced non-heading line with production/staging deploy vocab.
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    trigger_line: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if _PROD_DEPLOY_RE.search(line):
            trigger_line = i + 1
            break
    if trigger_line is None:
        return []
    # Silence: any smoke-test / post-deploy verification vocabulary anywhere in the document.
    if _SMOKE_TEST_SILENCE_RE.search(art.raw):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-MISSING-SMOKE-TEST: deployment plan describes releasing to production or "
        "staging but has no post-deploy smoke-test or verification strategy. Add a "
        "'Post-Deploy Verification' section naming the tool (Postman, curl, Playwright, k6 "
        "smoke suite), the checks run (e.g. /health returns 200, key flows complete), and "
        "the rollback trigger on failure "
        "(Kiro production-readiness gate, Tessl deploy checklist, Google SRE Book Ch.17).",
        line=trigger_line,
    )]


# Silence: zero-downtime / canary / blue-green / rolling deployment vocabulary.
_ZERO_DOWNTIME_SILENCE_RE = re.compile(
    r"\bblue[\s/._-]?green\b"
    r"|\bcanary\s+(?:deploy\w*|release|rollout)\b"
    r"|\brolling\s+(?:deploy\w*|update|restart|release)\b"
    r"|\btraffic\s+(?:shifting|split(?:ting)?|shaping|switch(?:ing)?)\b"
    r"|\bprogressive\s+delivery\b"
    r"|\bzero[\s_-]?downtime\b"
    r"|\bshadow\s+deploy\w*\b"
    r"|\bin[\s_-]?place\s+.{0,20}health\b"
    r"|\bparallel\s+(?:instance|deploy\w*)\b"
    r"|\ba/b\s+deploy\w*\b"
    r"|\bfeature\s+toggle\s+deploy\w*\b"
    r"|\bmaxSurge\b"
    r"|\bmaxUnavailable\b",
    re.IGNORECASE,
)


def _plan_missing_zero_downtime_deploy(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Deployment plan releases to production but specifies no zero-downtime strategy
    (PLAN-MISSING-ZERO-DOWNTIME-DEPLOY).

    Kiro, Tessl, and CNCF production-readiness review require a blue-green, canary, or
    rolling-update deployment strategy for any user-facing service. Direct in-place
    replacement risks customer-visible downtime when the new version fails to start.

    Distinct from PLAN-MISSING-ROLLBACK (recovery after failure) and
    PLAN-MISSING-SMOKE-TEST (post-deploy verification).
    """
    p = catalog.get("PLAN-MISSING-ZERO-DOWNTIME-DEPLOY")
    if p is None or not p.applies_to(art.type):
        return []
    # Guard: deployment vocabulary must be present.
    has_deploy_section = any(_DEPLOY_SECTION_RE.search(s.title) for s in art.sections)
    has_deploy_vocab = _DEPLOY_VOCAB_RE.search(art.raw) is not None
    if not (has_deploy_section or has_deploy_vocab):
        return []
    # Trigger: first non-fenced non-heading line with production deploy vocabulary.
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    trigger_line: int | None = None
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if _PROD_DEPLOY_RE.search(line):
            trigger_line = i + 1
            break
    if trigger_line is None:
        return []
    # Silence: any zero-downtime deployment strategy vocabulary anywhere in the document.
    if _ZERO_DOWNTIME_SILENCE_RE.search(art.raw):
        return []
    return [_from_pitfall(
        p,
        art.path,
        "PLAN-MISSING-ZERO-DOWNTIME-DEPLOY: deployment plan describes releasing to "
        "production but specifies no zero-downtime deployment strategy. Add a deployment "
        "strategy section specifying blue-green, canary, or rolling update: which approach, "
        "traffic-shift percentages or batch sizes, health-check gates, and automatic "
        "rollback triggers on error-rate spikes "
        "(Kiro production-readiness gate, Tessl deployment best practices, "
        "CNCF production readiness review, AWS/GCP blue-green deployment guides).",
        line=trigger_line,
    )]


# Non-normative modal verbs that weaken requirements (REQ-WEAK-DIRECTIVE).
_WEAK_MODAL_RE = re.compile(r"\b(should|may|could|might)\b", re.IGNORECASE)
# Normative modal verbs that override: if shall/must also present, it's a legitimate conditional.
_MANDATORY_MODAL_RE = re.compile(r"\b(shall|must)\b", re.IGNORECASE)
# Explicit requirement-ID label: FR-N, NFR-N, AC-N, US-N on the same line.
_STRICT_REQ_ID_LINE_RE = re.compile(r"\b(?:FR|NFR|AC|US)-\d+\b", re.IGNORECASE)


def _strict_req_mask(art: Artifact, lines: list[str]) -> list[bool]:
    """True only for lines that are explicitly in a Requirements/Acceptance/Scenario section
    OR carry an FR-/NFR-/AC-/US- label.  Stricter than _requirement_mask — does NOT mark
    arbitrary prose lines containing 'should' as requirement-bearing."""
    mask = [False] * len(lines)
    secs = art.sections
    for idx, s in enumerate(secs):
        if not _REQ_SECTION_TITLE_RE.search(s.title):
            continue
        start = s.line - 1
        end = secs[idx + 1].line - 1 if idx + 1 < len(secs) else len(lines)
        for i in range(start, min(end, len(lines))):
            mask[i] = True
    for i, line in enumerate(lines):
        if not mask[i] and _STRICT_REQ_ID_LINE_RE.search(line):
            mask[i] = True
    return mask


def _weak_directive(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Requirement lines using non-normative modals instead of shall/must (REQ-WEAK-DIRECTIVE)."""
    p = catalog.get("REQ-WEAK-DIRECTIVE")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _strict_req_mask(art, lines)
    hits: list[tuple[int, str]] = []
    for i, line in enumerate(lines):
        if fenced[i] or not req_mask[i]:
            continue
        m = _WEAK_MODAL_RE.search(line)
        if not m:
            continue
        # Skip lines where shall/must also appears — legitimate EARS conditional.
        if _MANDATORY_MODAL_RE.search(line):
            continue
        hits.append((i + 1, m.group(1).lower()))
    if not hits:
        return []
    examples = ", ".join(sorted({h[1] for h in hits})[:3])
    return [
        _from_pitfall(
            p,
            art.path,
            f"REQ-WEAK-DIRECTIVE: {len(hits)} requirement line(s) use non-normative modal(s) ({examples}) instead of 'shall'/'must'.",
            line=hits[0][0],
        )
    ]


def _req_duplicate_id(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Duplicate FR/NFR/AC/US requirement identifiers within spec.md (REQ-DUPLICATE-ID)."""
    p = catalog.get("REQ-DUPLICATE-ID")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    counts: dict[str, int] = {}
    first_line: dict[str, int] = {}
    for i, line in enumerate(lines):
        if fenced[i] or not line.strip():
            continue
        for m in _REQ_ID_RE.finditer(line):
            uid = m.group(1).upper()
            counts[uid] = counts.get(uid, 0) + 1
            if uid not in first_line:
                first_line[uid] = i + 1
    dupes = sorted(uid for uid, cnt in counts.items() if cnt > 1)
    if not dupes:
        return []
    examples = ", ".join(dupes[:3])
    suffix = f" (and {len(dupes) - 3} more)" if len(dupes) > 3 else ""
    return [
        _from_pitfall(
            p,
            art.path,
            f"Duplicate requirement ID(s): {examples}{suffix}.",
            line=first_line[dupes[0]],
        )
    ]


def _tasks_untraced_task(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Tasks with T## id but no [US#] tag and no FR-/NFR-/AC-/US- reference (TASKS-UNTRACED-TASK)."""
    p = catalog.get("TASKS-UNTRACED-TASK")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    untraced = [
        (i + 1, ln)
        for i, ln in enumerate(lines)
        if not fenced[i]
        and _TASK_LINE_RE.match(ln)
        and _TASK_ID_RE.search(ln)
        and not _US_TAG_RE.search(ln)
        and not _REQ_ID_RE.search(ln)
    ]
    if not untraced:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"{len(untraced)} task line(s) with no requirement traceability link ([US#] or FR-/NFR-/AC-/US- ref).",
            line=untraced[0][0],
        )
    ]


def _tasks_no_estimate(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Tasks file with T## IDs but no effort estimate annotation (TASKS-NO-ESTIMATE)."""
    p = catalog.get("TASKS-NO-ESTIMATE")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    task_lines = [
        (i + 1, ln)
        for i, ln in enumerate(lines)
        if not fenced[i] and _TASK_LINE_RE.match(ln) and _TASK_ID_RE.search(ln)
    ]
    if len(task_lines) < 3:
        return []
    if any(_ESTIMATE_RE.search(ln) for ln in lines):
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"{len(task_lines)} task(s) with T## IDs but no effort estimate annotation"
            " (story points, t-shirt size, or hours).",
            line=task_lines[0][0],
        )
    ]


_PHASE_HEADING_DETECT_RE = re.compile(r"^#{1,4}\s+Phase\b", re.IGNORECASE)
_DEPENDENCY_HEADING_RE = re.compile(r"dependenc|execution.order", re.IGNORECASE)


def _tasks_no_phase_dependency(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Multi-phase tasks file with no execution-order/dependency section (TASKS-NO-PHASE-DEPENDENCY)."""
    p = catalog.get("TASKS-NO-PHASE-DEPENDENCY")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    phase_headings = [
        i + 1
        for i, ln in enumerate(lines)
        if not fenced[i] and _PHASE_HEADING_DETECT_RE.match(ln)
    ]
    if len(phase_headings) < 2:
        return []
    if any(_DEPENDENCY_HEADING_RE.search(ln) for ln in lines if ln.lstrip().startswith("#")):
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"{len(phase_headings)} Phase sections found but no Dependencies or Execution Order section.",
            line=1,
        )
    ]


_PARALLEL_TASK_RE = re.compile(r"^\s*-\s*\[[ xX]\]\s*(T\d{2,})\s*\[P\]", re.IGNORECASE)
_TASK_FILE_PATH_RE = re.compile(
    r"(?<![\w./-])[\w./-]*[\w-]\.(?:py|ts|js|go|rs|java|md|ya?ml|json|sql|tsx|jsx)\b"
)


def _tasks_parallel_same_file(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Two [P] tasks in one phase editing the same file (TASKS-PARALLEL-SAME-FILE)."""
    p = catalog.get("TASKS-PARALLEL-SAME-FILE")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    out: list[Finding] = []
    seen: dict[str, str] = {}  # path -> first task id in current phase
    reported: set[str] = set()
    for i, ln in enumerate(lines):
        if fenced[i]:
            continue
        if re.match(r"^#{1,3}\s", ln):
            seen, reported = {}, set()
            continue
        m = _PARALLEL_TASK_RE.match(ln)
        if not m:
            continue
        tid = m.group(1)
        for path in dict.fromkeys(x.lstrip("./") for x in _TASK_FILE_PATH_RE.findall(ln)):
            if path in seen and path not in reported:
                reported.add(path)
                out.append(
                    _from_pitfall(
                        p,
                        art.path,
                        f"Parallel tasks {seen[path]} and {tid} both edit {path} in the same phase.",
                        line=i + 1,
                    )
                )
            seen.setdefault(path, tid)
    return out


_TASKS_TESTING_VOCAB_RE = re.compile(
    r"\b(?:tests?|testing|unit[ _]tests?|integration[ _]tests?|e2e[ _]tests?"
    r"|verif(?:y|ies|ied|ication)|validat(?:e|es|ing|ion)|quality[ _]assurance)\b",
    re.IGNORECASE,
)


def _tasks_missing_testing_task(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Task file with 5+ T## tasks but no testing task (TASKS-MISSING-TESTING-TASK)."""
    p = catalog.get("TASKS-MISSING-TESTING-TASK")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    task_lines = [
        (i + 1, ln)
        for i, ln in enumerate(lines)
        if not fenced[i] and _TASK_LINE_RE.match(ln) and _TASK_ID_RE.search(ln)
    ]
    if len(task_lines) < 5:
        return []
    if any(_TASKS_TESTING_VOCAB_RE.search(ln) for _, ln in task_lines):
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"{len(task_lines)} T## task(s) found but no testing task"
            " (no test/verify/validate/e2e task).",
            line=1,
        )
    ]


_TASKS_DEPLOY_VOCAB_RE = re.compile(
    r"\b(?:deploy(?:ing|ment)?s?|release|publish(?:ing)?|go-live|go_live"
    r"|roll[\s-]?out|cut.?over|ship(?:ping)?|deliver(?:ing|y)?|launch(?:ing)?"
    r"|promote|production\s+push)\b",
    re.IGNORECASE,
)


def _tasks_missing_deployment_task(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Task file with 5+ T## tasks but no deployment/release task (TASKS-MISSING-DEPLOYMENT-TASK)."""
    p = catalog.get("TASKS-MISSING-DEPLOYMENT-TASK")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    task_lines = [
        (i + 1, ln)
        for i, ln in enumerate(lines)
        if not fenced[i] and _TASK_LINE_RE.match(ln) and _TASK_ID_RE.search(ln)
    ]
    if len(task_lines) < 5:
        return []
    if any(_TASKS_DEPLOY_VOCAB_RE.search(ln) for _, ln in task_lines):
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"{len(task_lines)} T## task(s) found but no deployment or release task"
            " (no deploy/release/ship/rollout task).",
            line=1,
        )
    ]


# TASKS-STORY-PHASE-NO-LABEL: task in a "Phase N: User Story N" section lacks a [USn] tag.
_TASK_STORY_PHASE_RE = re.compile(r"^#{2,4}\s*(?:\*\*)?(?:Phase\s*\d+\s*[:\-\u2013\u2014]\s*)?User Story\s*\d+", re.IGNORECASE)
_TASK_ANY_HEADING_RE = re.compile(r"^(#{1,6})\s")


def _tasks_story_phase_no_label(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Task under a user-story phase without a [USn] tag (TASKS-STORY-PHASE-NO-LABEL).

    Setup/Foundational/Polish phases are exempt: only tasks under a 'Phase N: User Story N'
    heading (including its '### Tests for/Implementation for' sub-headings) are checked.
    One aggregate finding per file.
    """
    p = catalog.get("TASKS-STORY-PHASE-NO-LABEL")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    in_story = False
    story_level = 0
    bad: list[int] = []
    for i, ln in enumerate(lines):
        if fenced[i]:
            continue
        hm = _TASK_ANY_HEADING_RE.match(ln)
        if hm:
            level = len(hm.group(1))
            if _TASK_STORY_PHASE_RE.match(ln) and re.search(r"phase|user story", ln, re.IGNORECASE):
                if not in_story or level <= story_level:
                    in_story, story_level = True, level
                continue
            if in_story and level <= story_level:
                in_story = False
            continue
        if in_story and _TASK_LINE_RE.match(ln) and _TASK_ID_RE.search(ln) and not _US_TAG_RE.search(ln):
            bad.append(i + 1)
    if not bad:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"{len(bad)} task(s) under a User Story phase lack a [USn] tag "
            f"(first at line {bad[0]}).",
            line=bad[0],
        )
    ]


# TASKS-DANGLING-DEPENDENCY: dependency on an undefined T-ID, or a T-ID defined twice.
_TASK_DEP_RE = re.compile(
    r"\b(?:depends?\s+on|dependent\s+on|blocked\s+by|requires?|after|needs?|following)\b"
    r"([^\n]*)",
    re.IGNORECASE,
)


def _tasks_dangling_dependency(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Task depends on an undefined T-ID or an ID is declared twice (TASKS-DANGLING-DEPENDENCY)."""
    p = catalog.get("TASKS-DANGLING-DEPENDENCY")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    defined: dict[str, int] = {}
    dup: list[tuple[int, str]] = []
    task_idx: list[int] = []
    for i, ln in enumerate(lines):
        if fenced[i] or not _TASK_LINE_RE.match(ln):
            continue
        m = _TASK_ID_RE.search(ln)
        if not m:
            continue
        task_idx.append(i)
        if m.group(0) in defined:
            dup.append((i + 1, m.group(0)))
        else:
            defined[m.group(0)] = i + 1
    if len(task_idx) < 2:
        return []
    dangling: list[tuple[int, str]] = []
    for i in task_idx:
        ln = lines[i]
        own = _TASK_ID_RE.search(ln)
        rest = ln[own.end():] if own else ln
        for dm in _TASK_DEP_RE.finditer(rest):
            for ref in _TASK_ID_RE.findall(dm.group(1)):
                if ref not in defined:
                    dangling.append((i + 1, ref))
    if not dangling and not dup:
        return []
    bits = []
    if dangling:
        bits.append(
            f"{len(dangling)} dependency reference(s) to undefined task ID(s) "
            f"(e.g. {dangling[0][1]})"
        )
    if dup:
        bits.append(f"{len(dup)} duplicate task ID declaration(s) (e.g. {dup[0][1]})")
    first = min([x[0] for x in dangling] + [x[0] for x in dup])
    return [
        _from_pitfall(
            p, art.path, "TASKS-DANGLING-DEPENDENCY: " + "; ".join(bits) + ".", line=first
        )
    ]


def _story_no_benefit(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """User stories missing the 'so that [benefit]' clause (Connextra format / INVEST Valuable)."""
    p = catalog.get("SPEC-STORY-NO-BENEFIT")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    # Guard: skip specs that use no user story format at all.
    has_stories = any(
        _STORY_OPENER_RE.match(line) and _I_WANT_RE.search(line) for line in lines
    )
    if not has_stories:
        return []
    missing: list[int] = []
    for i, line in enumerate(lines):
        if _STORY_OPENER_RE.match(line) and _I_WANT_RE.search(line):
            if _SO_THAT_RE.search(line):
                continue
            # Check next non-blank line for continuation.
            j = i + 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            if j < len(lines) and _SO_THAT_RE.search(lines[j]):
                continue
            missing.append(i + 1)  # 1-indexed
    if not missing:
        return []
    return [
        _from_pitfall(
            p, art.path,
            f"User story missing 'so that [benefit]' clause: {len(missing)} story(ies).",
            line=missing[0],
        )
    ]


def _spec_story_compound(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """User story header that bundles 2+ distinct wants via 'and' (INVEST Small violation)."""
    p = catalog.get("SPEC-STORY-COMPOUND")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    # Guard: skip specs that contain no Connextra 'I want to' story openers at all.
    # Requiring 'to' avoids false positives on quality-adjective wants
    # like "I want fast and intuitive search" where 'and' joins adjectives.
    has_stories = any(
        _STORY_OPENER_RE.match(line) and _I_WANT_TO_RE.search(line) for line in lines
    )
    if not has_stories:
        return []
    compound: list[int] = []
    for i, line in enumerate(lines):
        if not (_STORY_OPENER_RE.match(line) and _I_WANT_TO_RE.search(line)):
            continue
        # Extract the want-clause: from "I want to" up to "so that" (or end of line).
        want_match = _I_WANT_TO_RE.search(line)
        if want_match is None:
            continue
        want_portion = line[want_match.start():]
        so_that_match = _SO_THAT_RE.search(want_portion)
        if so_that_match:
            want_portion = want_portion[: so_that_match.start()]
        if _COMPOUND_AND_RE.search(want_portion):
            compound.append(i + 1)  # 1-indexed
    if not compound:
        return []
    return [
        _from_pitfall(
            p, art.path,
            f"SPEC-STORY-COMPOUND: user story header bundles multiple wants via 'and': {len(compound)} story(ies).",
            line=compound[0],
        )
    ]


def _spec_story_vague_actor(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """User story with generic 'a user' / 'an end user' actor instead of a specific role.

    INVEST "Negotiable" criterion requires each story to be tied to a named stakeholder
    group.  "As a user" provides no role context for prioritisation, scope negotiation,
    or persona-based testing.  ISO/IEC/IEEE 29148:2018 §5.2.1 requires identification
    of intended user classes.  Guard: spec must contain at least one Connextra
    story opener with "I want".  Only fires on lines where the actor is the bare
    generic noun "user" or "end user" (with optional hyphen); qualified actors like
    "As a logged-in user" or "As an admin user" do NOT match _VAGUE_ACTOR_RE because
    the qualifier precedes "user" and prevents the pattern from anchoring there.
    """
    p = catalog.get("SPEC-STORY-VAGUE-ACTOR")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    # Guard: skip specs with no Connextra user-story opener at all.
    has_stories = any(
        _STORY_OPENER_RE.match(line) and _I_WANT_RE.search(line) for line in lines
    )
    if not has_stories:
        return []
    vague: list[int] = []
    for i, line in enumerate(lines):
        if _VAGUE_ACTOR_RE.match(line) and _I_WANT_RE.search(line):
            vague.append(i + 1)  # 1-indexed
    if not vague:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"SPEC-STORY-VAGUE-ACTOR: {len(vague)} user story(ies) use a generic actor"
            " ('a user' / 'an end user') instead of a specific role; replace with a"
            " named stakeholder such as 'As an admin', 'As a billing manager'"
            " (INVEST Negotiable / ISO/IEC/IEEE 29148:2018 §5.2.1).",
            line=vague[0],
        )
    ]


_TECH_ACTOR_RE = re.compile(
    r"^\s*(?:[-*]\s*)?(?:\*\*|__)?as\s+(?:an?|the)\s+"
    r"(?:developer|engineer|programmer|system|backend|frontend|api|database|service|devops|dev\s+team)\b",
    re.IGNORECASE,
)


def _spec_story_technical_actor(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """User story written from a developer/system point of view (SPEC-STORY-TECHNICAL-ACTOR).

    INVEST 'Valuable': technical-actor stories are tasks, not user value. One finding per story.
    """
    p = catalog.get("SPEC-STORY-TECHNICAL-ACTOR")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fence = _fence_mask(lines)
    out: list[Finding] = []
    for i, line in enumerate(lines):
        if fence[i] or not _TECH_ACTOR_RE.match(line) or not _I_WANT_RE.search(line):
            continue
        out.append(
            _from_pitfall(
                p,
                art.path,
                "Story is written from a technical actor (developer/system) point of view;"
                " rewrite from the end user's or business stakeholder's perspective"
                " (INVEST Valuable).",
                line=i + 1,
            )
        )
    return out


_THRESH_VAL_RE = re.compile(
    r"\b\d[\d,]*(?:\.\d+)?\s*(?:ms|s|secs?|seconds?|minutes?|mb|gb|req/s|rps|tps)\b",
    re.IGNORECASE,
)
_THRESH_CMP_RE = re.compile(
    r"\b(?:within|under|below|less\s+than|more\s+than|greater\s+than|at\s+most|at\s+least"
    r"|no\s+more\s+than|no\s+less\s+than|up\s+to|maximum|max|minimum|min|exceed\w*|over"
    r"|fewer\s+than|not\s+(?:more|less)\s+than|for|after|every|each|per)\b|[\u2264\u2265<>]",
    re.IGNORECASE,
)


def _spec_nfr_threshold_no_bound_direction(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Numeric threshold with unit but no comparator (SPEC-NFR-THRESHOLD-NO-BOUND-DIRECTION).

    ISO 29148 §5.2.5 / Planguage: 'respond in 200 ms' leaves ceiling vs target vs exact
    undefined. Guard: spec with >=2 FR-/NFR- lines. One finding per offending line.
    """
    p = catalog.get("SPEC-NFR-THRESHOLD-NO-BOUND-DIRECTION")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fence = _fence_mask(lines)
    if sum(1 for i, ln in enumerate(lines) if not fence[i] and _FR_NFR_LINE_RE.search(ln)) < 2:
        return []
    out: list[Finding] = []
    for i, line in enumerate(lines):
        if fence[i] or not _FR_NFR_LINE_RE.search(line):
            continue
        body = re.sub(r"\b(?:FR|NFR)-\d+\b", "", line, flags=re.IGNORECASE)
        if _THRESH_VAL_RE.search(body) and not _THRESH_CMP_RE.search(body):
            out.append(
                _from_pitfall(
                    p,
                    art.path,
                    "Numeric threshold has no bound direction (ceiling/floor/exact); add"
                    " 'within', 'at most', 'at least', '\u2264' or '\u2265' so pass/fail is defined.",
                    line=i + 1,
                )
            )
    return out


def _spec_us_vague_benefit(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """User story 'so that' clause with unmeasurable vague benefit words (SPEC-US-VAGUE-BENEFIT).

    Guard: spec must contain at least one Connextra story opener.
    Trigger: a non-fenced story line (or its next line) contains 'so that' followed by
    a vague benefit token without any digit or '%' on the same clause.
    """
    p = catalog.get("SPEC-US-VAGUE-BENEFIT")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fence = _fence_mask(lines)
    has_stories = any(
        _STORY_OPENER_RE.match(line) and _I_WANT_RE.search(line) for line in lines
    )
    if not has_stories:
        return []
    offending: list[int] = []
    for i, line in enumerate(lines):
        if fence[i]:
            continue
        if not (_STORY_OPENER_RE.match(line) and _I_WANT_RE.search(line)):
            continue
        # Look for "so that" on same line or the immediately following non-blank line.
        candidate = line
        if not _SO_THAT_RE.search(line):
            j = i + 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            if j < len(lines) and _SO_THAT_RE.search(lines[j]):
                candidate = line + " " + lines[j]
            else:
                continue
        # Extract from "so that" onward and check for vague tokens without a metric.
        m = _SO_THAT_RE.search(candidate)
        if m is None:
            continue
        clause = candidate[m.start():]
        if _US_VAGUE_BENEFIT_RE.search(clause) and not _US_BENEFIT_METRIC_RE.search(clause):
            offending.append(i + 1)
    if not offending:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"SPEC-US-VAGUE-BENEFIT: {len(offending)} user story(ies) have a 'so that'"
            " clause with vague, unmeasurable benefit language (e.g., 'more efficiently',"
            " 'better', 'seamlessly'); replace with a concrete metric or threshold"
            " (INVEST Valuable / Canon Volere Fit Criterion / ISO 29148 §5.2.5(a)).",
            line=offending[0],
        )
    ]


def _spec_ac_vague_outcome(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Then clause with vague non-observable outcome word (SPEC-AC-VAGUE-OUTCOME).

    Guard: only fires in formal-Gherkin mode — at least one Given AND one When
    line-leader must each start their own line.  Prose ACs and single-line
    'Given … when … then …' styles are not subject to this check.
    """
    p = catalog.get("SPEC-AC-VAGUE-OUTCOME")
    if p is None or not p.applies_to(art.type):
        return []
    raw = art.raw
    # Require formal Gherkin mode: both a Given line-leader and a When line-leader.
    if not (_GHERKIN_GIVEN_RE.search(raw) and _GHERKIN_WHEN_RE.search(raw)):
        return []
    lines = raw.splitlines()
    fenced = _fence_mask(lines)
    hits: list[int] = []
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        if not _GHERKIN_THEN_RE.match(line):
            continue
        if _VAGUE_OUTCOME_RE.search(line):
            hits.append(i + 1)  # 1-indexed
    if not hits:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"SPEC-AC-VAGUE-OUTCOME: {len(hits)} Then clause(s) with vague outcome word "
            f"(correctly/properly/appropriately/as expected/as intended); replace with an observable state.",
            line=hits[0],
        )
    ]


def _unbounded_scope(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Requirement lines with open-ended enumerations that bound scope (REQ-UNBOUNDED-SCOPE)."""
    p = catalog.get("REQ-UNBOUNDED-SCOPE")
    if p is None or not p.applies_to(art.type):
        return []
    hits: list[int] = []
    for i, line in enumerate(art.raw.splitlines(), start=1):
        if _REQ_BROAD_RE.search(line) and _UNBOUNDED_SCOPE_RE.search(line):
            hits.append(i)
    if not hits:
        return []
    return [
        _from_pitfall(
            p, art.path,
            f"Requirement contains open-ended enumeration (unbounded scope): {len(hits)} line(s).",
            line=hits[0],
        )
    ]


def _from_pitfall(
    p: Pitfall, artifact_path: str, message: str, line: int | None = None
) -> Finding:
    return Finding(
        dimension=p.dimension,
        severity=p.severity,
        message=message,
        suggestion=p.fix,
        source=Source.LINT,
        pitfall_id=p.id,
        artifact_path=artifact_path,
        line=line,
    )


def lint(
    artifacts: list[Artifact], adapter: ArtifactAdapter, root: Path
) -> list[Finding]:
    """Run every deterministic check over a parsed artifact set."""
    catalog = load_catalog()
    findings: list[Finding] = []

    # Per-artifact checks. Required-section + lexical pitfalls apply universally;
    # structural checks are delegated to the adapter so each toolchain's rules stay
    # behind the adapter seam and lint() itself is toolchain-agnostic.
    for art in artifacts:
        findings.extend(_required_sections(art, adapter, root))
        findings.extend(_lexical_pitfalls(art, catalog))
        findings.extend(adapter.structural_checks(art, catalog))

    # Cross-artifact checks (story→task, entity→task, contract test) are also
    # toolchain-specific — delegate to the adapter.
    findings.extend(adapter.cross_artifact_checks(artifacts, catalog))
    return findings


# --------------------------------------------------------------------------- layer 1

def _required_sections(
    art: Artifact, adapter: ArtifactAdapter, root: Path
) -> list[Finding]:
    required = adapter.required_sections(art.type, root)
    if not required:
        return []
    present = [s.title for s in art.sections]

    def has(title: str) -> bool:
        needle = title.lower()
        return any(needle in p.lower() for p in present)

    out: list[Finding] = []
    for title in required:
        if not has(title):
            out.append(
                Finding(
                    dimension=Dimension.COMPLETENESS,
                    severity=Severity.MEDIUM,
                    message=f"Missing required section '{title}' in {art.type.value}.",
                    suggestion=f"Add a '## {title}' section "
                    f"(see the {getattr(adapter, 'name', 'toolchain')} "
                    f"{art.type.value} template).",
                    source=Source.LINT,
                    artifact_path=art.path,
                )
            )
    return out


# --------------------------------------------------------------------------- layer 2

_INLINE_CODE_RE = re.compile(r"`[^`]+`")

# Requirement-smell pitfalls: their patterns describe defects *in requirements*
# (ambiguity, hedging, tech leakage, speculation), so they only match in
# requirement-bearing contexts — not user-story narrative, overview prose, or
# out-of-scope declarations, where the same words are benign.
_REQUIREMENT_SCOPED_PITFALLS = frozenset({
    "SPEC-AMBIGUOUS-WORDING",
    "SPEC-COMPARATIVE-NO-REFERENCE",
    "SPEC-ESCAPE-CLAUSE",
    "SPEC-IMPL-DETAIL-LEAK",
    "SPEC-SPECULATIVE-FEATURE",
})

# Section titles whose contents are requirement-bearing.
_REQ_SECTION_TITLE_RE = re.compile(r"requirement|acceptance|scenario", re.IGNORECASE)

# A line that itself looks like a requirement: modal verb or an FR-/NFR- id
# (multi-digit, unlike _REQUIREMENTish_RE whose FR-\d\b only matches one digit).
_REQ_LINE_RE = re.compile(r"\b(?:shall|must|should)\b|\b(?:FR|NFR)-\d+", re.IGNORECASE)

# Sections that describe the problem domain (used to suppress impl-detail hits on
# terms that ARE the domain, e.g. a spec for a Python code-review tool).
_DOMAIN_SECTION_TITLE_RE = re.compile(
    r"^(overview|summary|introduction|purpose|background|context)\b", re.IGNORECASE
)


def _fence_mask(lines: list[str]) -> list[bool]:
    """True for lines inside (or delimiting) fenced code blocks — same fence
    tracking parse_sections uses."""
    mask: list[bool] = []
    in_fence = False
    for line in lines:
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            mask.append(True)
        else:
            mask.append(in_fence)
    return mask


def _requirement_mask(art: Artifact, lines: list[str]) -> list[bool]:
    """True for lines in a requirement-bearing context: inside a Requirements /
    Acceptance / Scenario section, or a line that itself looks like a requirement
    (shall/must/should, FR-/NFR- id)."""
    mask = [False] * len(lines)
    secs = art.sections
    for idx, s in enumerate(secs):
        if not _REQ_SECTION_TITLE_RE.search(s.title):
            continue
        start = s.line - 1  # include the heading line itself
        end = secs[idx + 1].line - 1 if idx + 1 < len(secs) else len(lines)
        for i in range(start, min(end, len(lines))):
            mask[i] = True
    for i, line in enumerate(lines):
        if not mask[i] and _REQ_LINE_RE.search(line):
            mask[i] = True
    return mask


def _domain_text(art: Artifact) -> str:
    """Lower-cased text of the spec's title and overview-like sections — a term
    appearing here is the problem domain, not a leaked implementation choice."""
    parts: list[str] = []
    for s in art.sections:
        if s.level == 1 or _DOMAIN_SECTION_TITLE_RE.match(s.title.strip()):
            parts.append(s.title)
            parts.append(s.body)
    if not parts:  # no headings at all — fall back to the first line
        lines = art.raw.splitlines()
        if lines:
            parts.append(lines[0])
    return "\n".join(parts).lower()


def _lexical_pitfalls(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """One finding per matching lexical pitfall, summarizing the matches.

    Fenced code blocks and inline code spans are never matched. Requirement-smell
    pitfalls (see _REQUIREMENT_SCOPED_PITFALLS) match only requirement-bearing
    lines; impl-detail hits on the spec's own domain terms are suppressed.
    """
    out: list[Finding] = []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask: list[bool] | None = None  # built lazily
    domain: str | None = None
    for p in catalog.values():
        if not p.compiled or not p.lint_detectable or not p.applies_to(art.type):
            continue
        scoped = p.id in _REQUIREMENT_SCOPED_PITFALLS
        if scoped and req_mask is None:
            req_mask = _requirement_mask(art, lines)
        hits: list[tuple[int, str]] = []
        for i, line in enumerate(lines, start=1):
            if fenced[i - 1]:
                continue
            if scoped and req_mask is not None and not req_mask[i - 1]:
                continue
            text = _INLINE_CODE_RE.sub("", line)
            for rx in p.compiled:
                m = rx.search(text)
                if not m:
                    continue
                if p.id == "SPEC-IMPL-DETAIL-LEAK":
                    if domain is None:
                        domain = _domain_text(art)
                    if m.group(0).lower() in domain:
                        continue  # the term is the problem domain, not a leak
                hits.append((i, m.group(0)))
                break
        if hits:
            examples = ", ".join(sorted({h[1] for h in hits})[:5])
            out.append(
                _from_pitfall(
                    p,
                    art.path,
                    f"{p.name}: {len(hits)} occurrence(s) (e.g. {examples}).",
                    line=hits[0][0],
                )
            )
    return out


# SPEC-NFR-AVAILABILITY-UNMEASURED: normative requirement with qualitative
# availability claim but no numeric SLA.  ISO/IEC/IEEE 29148:2018 §5.2.5(a)
# requires every requirement to be verifiable; 'highly available' has no
# pass/fail criterion.  Canon Volere §9 Fit Criterion requires uptime % or MTTR.
_AVAIL_CLAIM_RE = re.compile(
    r"\b(?:"
    r"highly\s+available"
    r"|always\s+available"
    r"|24[/x]7"
    r"|always[\s-]on"
    r"|continuously\s+available"
    r"|non[\s-]?stop"
    r"|round[\s-]the[\s-]clock"
    r")\b",
    re.IGNORECASE,
)
_AVAIL_NUMERIC_SILENCE_RE = re.compile(
    r"(?:"
    r"99\.\d+\s*%"
    r"|four[\s-]nines"
    r"|five[\s-]nines"
    r"|three[\s-]nines"
    r"|\d{1,2}\.\d+\s*%\s*(?:uptime|availability)"
    r")",
    re.IGNORECASE,
)


# SPEC-UI-MISSING-ACCESSIBILITY: spec with frontend/UI vocab in FR-/NFR- lines but no
# WCAG / a11y requirement.  Tessl frontend quality checklist, WCAG 2.1, Section 508,
# EN 301 549, ISO 9241-171:2008.
_UI_VOCAB_RE = re.compile(
    r"(?:"
    r"\bReact\b"
    r"|\bVue\b"
    r"|\bAngular\b"
    r"|\bSvelte\b"
    r"|\bNextjs?\b"
    r"|\bNuxt\b"
    r"|\bfrontend\b"
    r"|\bweb[\s_-]?app\b"
    r"|\buser[\s_-]?interface\b"
    r"|\bUI\b"
    r"|\bSPA\b"
    r"|\bweb[\s_-]?client\b"
    r"|\bbrowser\b"
    r"|\bpage\s+shall\b"
    r"|\bscreen\s+shall\b"
    r"|\bui[\s_-]?component\b"
    r")",
    re.IGNORECASE,
)
_ACCESSIBILITY_RE = re.compile(
    r"(?:"
    r"\bwcag\b"
    r"|(?<!\w)a11y(?!\w)"
    r"|\baccessib"
    r"|\bscreen[\s_-]?reader\b"
    r"|\bkeyboard[\s_-]?nav"
    r"|\baria[\s_-]?label\b"
    r"|\bcolor[\s_-]?contrast\b"
    r"|\bcolour[\s_-]?contrast\b"
    r"|\bfocus[\s_-]?order\b"
    r"|\btab[\s_-]?order\b"
    r"|\balt[\s_-]?text\b"
    r"|\bsection[\s_-]?508\b"
    r"|\ben[\s_-]?301[\s_-]?549\b"
    r"|\bassistive[\s_-]?tech"
    r"|\bhigh[\s_-]?contrast\b"
    r")",
    re.IGNORECASE,
)


def _spec_ui_missing_accessibility(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Spec with frontend/UI FR lines but no WCAG/a11y requirement (SPEC-UI-MISSING-ACCESSIBILITY).

    Guard: spec artifact + ≥3 non-fenced FR-/NFR- lines.
    Trigger: any non-fenced non-heading line has UI vocabulary (_UI_VOCAB_RE).
    Silence: any non-fenced line anywhere contains accessibility vocabulary
             (_ACCESSIBILITY_RE) → return [].
    Fires one aggregate finding at the first trigger line.
    Tessl frontend quality checklist, WCAG 2.1, Section 508, EN 301 549,
    ISO 9241-171:2008.
    """
    p = catalog.get("SPEC-UI-MISSING-ACCESSIBILITY")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_count = sum(
        1 for i, ln in enumerate(lines)
        if not fenced[i] and _REQ_ID_RE.search(ln)
    )
    if req_count < 3:
        return []
    # Document-level accessibility silence scan.
    for i, (ln, in_fence) in enumerate(zip(lines, fenced)):
        if not in_fence and _ACCESSIBILITY_RE.search(ln):
            return []
    # Find first UI-vocab trigger on a non-fenced non-heading line.
    trigger_line: int | None = None
    for i, (ln, in_fence) in enumerate(zip(lines, fenced), start=1):
        if in_fence:
            continue
        if ln.lstrip().startswith("#"):
            continue
        if _UI_VOCAB_RE.search(ln):
            trigger_line = i
            break
    if trigger_line is None:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            "SPEC-UI-MISSING-ACCESSIBILITY: spec contains frontend/UI requirements "
            "(React/Vue/Angular/SPA/browser) but no accessibility requirement — "
            "add a WCAG 2.1 Level AA conformance target and a11y NFR "
            "(Tessl frontend checklist, Section 508, EN 301 549, ISO 9241-171).",
            line=trigger_line,
        )
    ]


# SPEC-FR-COMPOUND: FR-/NFR- requirement line with two or more shall/must verbs.
_FR_ID_RE_STRICT = re.compile(r"\b(?:FR|NFR)-\d+\b", re.IGNORECASE)
_MODAL_VERB_RE = re.compile(r"\b(?:shall|must)\b", re.IGNORECASE)
_PAREN_CONTENT_RE = re.compile(r"\([^)]*\)")


def _spec_fr_compound(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """FR-/NFR- requirement line with two or more shall/must verbs (SPEC-FR-COMPOUND).

    ISO/IEC/IEEE 29148:2018 §5.2.5(f) atomicity: each requirement shall be a single,
    independently-verifiable statement.  A line carrying two explicit normative modal
    verbs bundles two separate requirements that must be split.  IBM RQA 'one verb per
    requirement' rule.  Scoped via _requirement_mask() / _fence_mask(); spec-only; fires
    one finding per offending line.  Parenthetical citations (e.g. 'per ISO 29148 §5.2.5')
    are stripped before counting to avoid false positives from normative-verb mentions
    inside citations.
    """
    p = catalog.get("SPEC-FR-COMPOUND")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _requirement_mask(art, lines)
    out: list[Finding] = []
    for i, (line, in_fence, in_req) in enumerate(zip(lines, fenced, req_mask), start=1):
        if in_fence or not in_req:
            continue
        if not _FR_ID_RE_STRICT.search(line):
            continue
        stripped = _PAREN_CONTENT_RE.sub("", line)
        if len(_MODAL_VERB_RE.findall(stripped)) >= 2:
            out.append(
                _from_pitfall(
                    p, art.path,
                    "SPEC-FR-COMPOUND: requirement line packs two or more normative "
                    "verbs (shall/must) into a single FR-/NFR- statement — violates "
                    "ISO 29148 §5.2.5(f) atomicity (IBM RQA: one verb per requirement). "
                    "Split into separate, individually-traceable FR/NFR lines.",
                    line=i,
                )
            )
    return out


# SPEC-REQ-TOO-LONG: normative requirement line longer than ~40 words.
_REQ_TOO_LONG_WORDS = 40
_REQ_TOO_LONG_NORM_RE = re.compile(r"\b(?:shall|must)\b|\b(?:FR|NFR)-\d+", re.IGNORECASE)


def _spec_req_too_long(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Normative requirement line over ~40 words (SPEC-REQ-TOO-LONG).

    ISO/IEC/IEEE 29148 (singular, concise); IBM RQA / QVscribe length metrics.
    One finding per offending line; fenced code and parenthetical citations excluded.
    """
    p = catalog.get("SPEC-REQ-TOO-LONG")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _requirement_mask(art, lines)
    out: list[Finding] = []
    for i, (line, in_fence, in_req) in enumerate(zip(lines, fenced, req_mask), start=1):
        if in_fence or not in_req or not _REQ_TOO_LONG_NORM_RE.search(line):
            continue
        words = re.findall(r"[A-Za-z0-9][\w'/-]*", _PAREN_CONTENT_RE.sub("", line))
        if len(words) > _REQ_TOO_LONG_WORDS:
            out.append(
                _from_pitfall(
                    p, art.path,
                    f"SPEC-REQ-TOO-LONG: requirement line is {len(words)} words "
                    f"(limit ~{_REQ_TOO_LONG_WORDS}) — long run-on requirements hide "
                    "multiple obligations (ISO 29148 singular/concise). Split it or "
                    "move detail into a bulleted sub-list.",
                    line=i,
                )
            )
    return out


# SPEC-STORY-NO-INDEPENDENT-TEST: "User Story N" chunk lacking an Independent Test line.
_STORY_HEAD_RE = re.compile(r"^(#{2,4})\s*(?:\*\*)?User Story\s*\d+", re.IGNORECASE)
_INDEP_TEST_RE = re.compile(r"independent\s+test", re.IGNORECASE)


def _spec_story_no_independent_test(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Spec-Kit user story without an 'Independent Test' line (SPEC-STORY-NO-INDEPENDENT-TEST).

    The Spec-Kit spec template requires each story to state how it can be verified on
    its own (INVEST 'Testable'/'Independent'). One finding per offending story.
    """
    p = catalog.get("SPEC-STORY-NO-INDEPENDENT-TEST")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    heads = [
        (i, len(m.group(1)))
        for i, (ln, f) in enumerate(zip(lines, fenced))
        if not f and (m := _STORY_HEAD_RE.match(ln))
    ]
    out: list[Finding] = []
    for i, level in heads:
        end = len(lines)
        for j in range(i + 1, len(lines)):
            hm = re.match(r"^(#{1,6})\s", lines[j])
            if hm and not fenced[j] and len(hm.group(1)) <= level:
                end = j
                break
        chunk = "\n".join(l for l, f in zip(lines[i + 1 : end], fenced[i + 1 : end]) if not f)
        if not _INDEP_TEST_RE.search(chunk):
            out.append(
                _from_pitfall(
                    p, art.path,
                    f"SPEC-STORY-NO-INDEPENDENT-TEST: '{lines[i].strip('# *').strip()}' has no "
                    "**Independent Test** line — state how this story can be verified on its own.",
                    line=i + 1,
                )
            )
    return out


def _spec_nfr_availability_unmeasured(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Normative req with qualitative availability claim, no numeric SLA (SPEC-NFR-AVAILABILITY-UNMEASURED).

    ISO 29148 §5.2.5(a): requirement must be verifiable.  'Highly available'
    has no binary acceptance criterion.  Canon Volere §9 requires uptime % or
    MTTR.  Fires on the first normative line that has a qualitative availability
    phrase (_AVAIL_CLAIM_RE) and no numeric SLA (_AVAIL_NUMERIC_SILENCE_RE).
    Spec-only.
    """
    p = catalog.get("SPEC-NFR-AVAILABILITY-UNMEASURED")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _requirement_mask(art, lines)
    for i, (line, in_fence, in_req) in enumerate(zip(lines, fenced, req_mask), start=1):
        if in_fence or not in_req:
            continue
        if not _AVAIL_CLAIM_RE.search(line):
            continue
        if _AVAIL_NUMERIC_SILENCE_RE.search(line):
            continue
        return [
            _from_pitfall(
                p, art.path,
                "SPEC-NFR-AVAILABILITY-UNMEASURED: normative requirement claims "
                "availability qualitatively (e.g. 'highly available', 'always available', "
                "'24/7') with no numeric SLA percentage — the requirement cannot be "
                "verified (ISO 29148 §5.2.5(a); Canon Volere §9 Fit Criterion; MAQA "
                "binary-verifiability). Replace with a measurable SLA: e.g. '99.9% "
                "uptime per calendar month'.",
                line=i,
            )
        ]
    return []


# SPEC-NFR-AVAILABILITY-SECTION-MISSING: spec with ≥3 NFR-\d+ lines but no
# availability/uptime/SLA vocabulary anywhere in the document.
# Sources: ISO/IEC 25010:2023 §4.2 (Availability); ISO 29148 §5.2.4;
#          Canon Volere §17; Kiro production-readiness gate.
_NFR_ONLY_ID_RE = re.compile(r"\bNFR-\d+\b", re.IGNORECASE)
_AVAIL_SECTION_VOCAB_RE = re.compile(
    r"(?:"
    r"\buptime\b"
    r"|\bavailability\b"
    r"|\bavailable\b"
    r"|24[/x]7"
    r"|\b99\.\d+\s*%"
    r"|\bfour[\s-]nines\b"
    r"|\bfive[\s-]nines\b"
    r"|\bthree[\s-]nines\b"
    r"|\bSLA\b"
    r"|\bservice[\s-]level\b"
    r"|\bdowntime\b"
    r"|\bMTTR\b"
    r"|\bMTBF\b"
    r"|\bhigh[\s-]?availability\b"
    r"|\bhighly[\s-]?available\b"
    r")",
    re.IGNORECASE,
)


def _spec_nfr_availability_section_missing(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Spec with ≥3 NFR lines but no availability/uptime/SLA vocabulary (SPEC-NFR-AVAILABILITY-SECTION-MISSING).

    ISO/IEC 25010:2023 §4.2 and Canon Volere §17 require an explicit availability
    NFR in service-oriented specs. Guard: ≥3 non-fenced NFR-\\d+ lines. Fires when
    no line in the document mentions availability vocabulary. Spec-only.
    Distinct from SPEC-NFR-AVAILABILITY-UNMEASURED (fires when availability IS
    mentioned but without a numeric SLA).
    """
    p = catalog.get("SPEC-NFR-AVAILABILITY-SECTION-MISSING")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    nfr_count = sum(
        1 for i, ln in enumerate(lines)
        if not fenced[i] and _NFR_ONLY_ID_RE.search(ln)
    )
    if nfr_count < 3:
        return []
    # Silence if any non-fenced line mentions availability vocabulary.
    for i, (line, in_fence) in enumerate(zip(lines, fenced)):
        if in_fence:
            continue
        if _AVAIL_SECTION_VOCAB_RE.search(line):
            return []
    return [
        _from_pitfall(
            p,
            art.path,
            "SPEC-NFR-AVAILABILITY-SECTION-MISSING: spec has 3+ NFR requirements "
            "but no availability, uptime, SLA, or downtime vocabulary — the system "
            "has no defined acceptance criterion for service continuity "
            "(ISO/IEC 25010:2023 §4.2; Canon Volere §17; Kiro production-readiness). "
            "Add an NFR stating the uptime percentage or MTTR target, e.g. "
            "'NFR-NNN: The service shall achieve 99.9% uptime per calendar month.'",
            line=1,
        )
    ]


# SPEC-NFR-COMPLIANCE-NO-STANDARD: normative requirement asserts compliance without
# naming a specific standard.
# Sources: IBM RQA verifiability; ISO/IEC/IEEE 29148:2018 §5.2.5(c); QVscribe precision.
_NFR_COMPLIANCE_TRIGGER_RE = re.compile(
    r"\b(?:compliant|compliance|complies|comply|conform(?:s|ance)?|regulatory)\b",
    re.IGNORECASE,
)
_NFR_COMPLIANCE_STANDARD_RE = re.compile(
    r"(?:"
    r"\bPCI[\s-]?DSS\b"
    r"|\bHIPAA\b"
    r"|\bSOC\s*[12]\b"
    r"|\bISO(?:[/\s]IEC)?\s*\d{4,5}\b"
    r"|\bGDPR\b"
    r"|\bCCPA\b"
    r"|\bWCAG\b"
    r"|\bFedRAMP\b"
    r"|\bNIST\b"
    r"|\bFIPS\b"
    r"|\bFERPA\b"
    r"|\bCOPPA\b"
    r"|\bADA\b"
    r"|\bSection\s*508\b"
    r"|\bDORA\b"
    r"|\bNIS2\b"
    r"|\bCSA\b"
    r"|\bCIS\s*Controls\b"
    r"|\bSOX\b"
    r"|\bGLBA\b"
    r"|\bOWASP\b"
    r"|\bRFC\s*\d+"
    r"|\bIEEE\s*\d+"
    r"|\bPCI\b"
    r"|\bPIPEDA\b"
    r")",
    re.IGNORECASE,
)


def _spec_nfr_compliance_no_standard(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """NFR compliance claim without naming a specific standard (SPEC-NFR-COMPLIANCE-NO-STANDARD).

    IBM RQA verifiability and ISO/IEC/IEEE 29148:2018 §5.2.5(c): a compliance
    requirement without a named standard cannot be verified.
    Guard: spec artifact, ≥2 non-fenced FR-/NFR- lines.
    """
    p = catalog.get("SPEC-NFR-COMPLIANCE-NO-STANDARD")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    fr_nfr_count = sum(
        1 for i, ln in enumerate(lines)
        if not fenced[i] and _STRICT_REQ_ID_LINE_RE.search(ln)
    )
    if fr_nfr_count < 2:
        return []
    req_mask = _requirement_mask(art, lines)
    first_line: int | None = None
    count = 0
    for i, line in enumerate(lines):
        if fenced[i] or not req_mask[i]:
            continue
        if not _NFR_COMPLIANCE_TRIGGER_RE.search(line):
            continue
        if _NFR_COMPLIANCE_STANDARD_RE.search(line):
            continue
        count += 1
        if first_line is None:
            first_line = i + 1
    if count == 0:
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            f"SPEC-NFR-COMPLIANCE-NO-STANDARD: {count} requirement line(s) assert compliance "
            "without naming a specific standard; a compliance requirement is not verifiable "
            "without knowing what standard must be met "
            "(IBM RQA verifiability; ISO/IEC/IEEE 29148:2018 §5.2.5(c)).",
            line=first_line,
        )
    ]


# SPEC-NFR-RECOVERABILITY-NO-RTO: normative NFR line asserts disaster-recovery,
# fault-tolerance, or failover without a measurable RTO or RPO target.
# Sources: ISO 25010 §4.2.3.1 Recoverability; Canon Volere Scale/Meter/Must;
#          ISO/IEC/IEEE 29148:2018 §5.2.5(i) (verifiable); Kiro production-readiness.
_NFR_RECOVERY_ADJ_RE = re.compile(
    r"(?:"
    r"\bdisaster[\s-]?recover"
    r"|\bfault[\s-]toleran"
    r"|\bbusiness[\s-]continuity\b"
    r"|\bfailover\b"
    r"|\brecoverable\b"
    r"|\bself[\s-]?healing\b"
    r"|\bdisaster[\s-]toleran"
    r"|\bactive[\s-]active\b"
    r"|\bactive[\s-]passive\b"
    r")",
    re.IGNORECASE,
)
_NFR_RTO_RPO_SILENCE_RE = re.compile(
    r"(?:"
    r"\brto\b"
    r"|\brpo\b"
    r"|\brecovery[\s-]time[\s-]objective\b"
    r"|\brecovery[\s-]point[\s-]objective\b"
    r"|\bwithin\s+\d+"
    r"|\d+\s*(?:minute|hour|second|min|hr|s)\b"
    r"|\bzero[\s-]data[\s-]loss\b"
    r"|\bno[\s-]data[\s-]loss\b"
    r"|\bmttr\b"
    r"|\bmtbf\b"
    r")",
    re.IGNORECASE,
)


def _spec_nfr_recoverability_no_rto(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Normative NFR line asserts recoverability/DR without RTO or RPO (SPEC-NFR-RECOVERABILITY-NO-RTO).

    ISO 25010 Recoverability and Canon Volere require recovery requirements to
    specify measurable RTO and/or RPO targets.  ISO 29148 §5.2.5(i): verifiable.
    Fires once per offending line.  Spec-only.
    """
    p = catalog.get("SPEC-NFR-RECOVERABILITY-NO-RTO")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _requirement_mask(art, lines)
    findings: list[Finding] = []
    for i, (line, in_fence, in_req) in enumerate(zip(lines, fenced, req_mask), start=1):
        if in_fence or not in_req:
            continue
        if not _NFR_RECOVERY_ADJ_RE.search(line):
            continue
        if _NFR_RTO_RPO_SILENCE_RE.search(line):
            continue
        findings.append(
            _from_pitfall(
                p, art.path,
                "SPEC-NFR-RECOVERABILITY-NO-RTO: normative requirement asserts "
                "disaster-recovery or fault-tolerance without a measurable RTO or RPO — "
                "the requirement cannot be verified (ISO 25010 Recoverability; "
                "ISO 29148 §5.2.5(i); Canon Volere Scale/Meter/Must). "
                "Add explicit targets, e.g. 'RTO ≤ 4 hours, RPO ≤ 1 hour'.",
                line=i,
            )
        )
    return findings


# SPEC-TBD-PLACEHOLDER: requirement line with TBD/TBC/TODO/FIXME placeholder.
_TBD_PLACEHOLDER_RE = re.compile(
    r"(?<![`\w])\b(TBD|TBC|TODO|FIXME)\b(?![`\w])",
    re.IGNORECASE,
)
_INLINE_CODE_RE = re.compile(r"`[^`]*`")


def _spec_tbd_placeholder(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Normative requirement line with TBD/TBC/TODO/FIXME placeholder (SPEC-TBD-PLACEHOLDER).

    ISO/IEC/IEEE 29148:2018 §5.2.4(a) requires requirements to be 'complete'.
    IBM RQA classifies TBD/TBC tokens as Level-1 completeness defects.
    Scoped via _requirement_mask() + _fence_mask().  Inline code spans are
    excluded.  One finding per offending line.  Spec-only.
    """
    p = catalog.get("SPEC-TBD-PLACEHOLDER")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _requirement_mask(art, lines)
    findings: list[Finding] = []
    for i, (line, in_fence, in_req) in enumerate(zip(lines, fenced, req_mask), start=1):
        if in_fence or not in_req:
            continue
        # Strip inline code spans so `TBD` inside backticks is ignored.
        stripped = _INLINE_CODE_RE.sub("", line)
        if _TBD_PLACEHOLDER_RE.search(stripped):
            findings.append(
                _from_pitfall(
                    p,
                    art.path,
                    f"SPEC-TBD-PLACEHOLDER: requirement line {i} contains a placeholder "
                    f"({_TBD_PLACEHOLDER_RE.search(stripped).group(0).upper()}) — "
                    "requirement is incomplete and unverifiable "
                    "(ISO 29148 §5.2.4(a) completeness; IBM RQA Level-1 defect). "
                    "Replace with a concrete, testable statement before baselining the spec.",
                    line=i,
                )
            )
    return findings


# SPEC-NFR-CONCURRENCY-UNQUANTIFIED: normative requirement claims concurrency
# or simultaneity without a numeric bound.
# Sources: ISO 29148 §5.2.5(a)/(i), QVscribe QV-104, Canon Volere Scale/Meter/Must.
_NFR_CONCURRENCY_RE = re.compile(
    r"(?:"
    r"\bconcurren(?:t|tly|cy)\b"
    r"|\bsimultan(?:eous|eously)\b"
    r"|\bparallel.{0,20}\b(?:users?|requests?|sessions?|connections?|clients?)\b"
    r"|\bat\s+the\s+same\s+time\b"
    r")",
    re.IGNORECASE,
)
_NFR_CONCURRENCY_NUMERIC_RE = re.compile(
    r"(?:"
    r"\d+\s*(?:concurrent|simultaneous|parallel|user|session|connection|client|request|thread)"
    r"|(?:up\s+to|at\s+least|minimum|maximum|min|max)[\s\w]{0,15}\d+"
    r")",
    re.IGNORECASE,
)


def _spec_nfr_concurrency_unquantified(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Normative req with concurrency claim but no numeric bound (SPEC-NFR-CONCURRENCY-UNQUANTIFIED).

    ISO 29148 §5.2.5(a) requires requirements to be verifiable.  'Support
    concurrent users' has no acceptance criterion without a count.  QVscribe
    QV-104 classifies this as an imprecise-measurement Level-1 defect.  Fires
    once per offending normative line.  Spec-only.
    """
    p = catalog.get("SPEC-NFR-CONCURRENCY-UNQUANTIFIED")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _requirement_mask(art, lines)
    findings: list[Finding] = []
    for i, (line, in_fence, in_req) in enumerate(zip(lines, fenced, req_mask), start=1):
        if in_fence or not in_req:
            continue
        if not _NFR_CONCURRENCY_RE.search(line):
            continue
        if _NFR_CONCURRENCY_NUMERIC_RE.search(line):
            continue
        findings.append(
            _from_pitfall(
                p, art.path,
                "SPEC-NFR-CONCURRENCY-UNQUANTIFIED: normative requirement claims "
                "concurrency or simultaneity without a numeric bound — the requirement "
                "cannot be verified (ISO 29148 §5.2.5(a); QVscribe QV-104 Imprecise "
                "Measurement; Canon Volere Scale/Meter/Must). Add a specific count: "
                "e.g. 'at least 500 concurrent users at steady state'.",
                line=i,
            )
        )
    return findings


# SPEC-NFR-SCALABILITY-NO-METRIC: scalability claim NFR with no numeric scale
# target.  Fires once per offending normative line.  Spec-only.
# Sources: ISO/IEC 25010 §6.2.2; QVscribe QV-104; Canon Volere Scale/Meter/Must;
# ISO/IEC/IEEE 29148:2018 §5.2.5(i).
_NFR_SCALABILITY_RE = re.compile(
    r"(?:"
    r"\bhorizontally\s+scalable\b"
    r"|\bvertically\s+scalable\b"
    r"|\belastically\s+scalable\b"
    r"|\bscal(?:es?\s+elastically|ing\s+elastically)\b"
    r"|\bscal(?:es?\s+(?:out|up|down)|ing\s+(?:out|up|down))\b"
    r"|\bscal(?:e|es|able)\s+to\s+meet\s+demand\b"
    r"|\bcan\s+scale\b"
    r"|\bhorizontally\s+scal(?:e|es|ing|able)\b"
    r"|\bvertically\s+scal(?:e|es|ing|able)\b"
    r"|\belastic\s+scal(?:ing|e|es|able)\b"
    r"|\bscalable\b"
    r")",
    re.IGNORECASE,
)
_NFR_SCALABILITY_NUMERIC_RE = re.compile(
    r"(?:"
    r"\d[\d,]*\s*(?:users?|requests?|nodes?|instances?|replicas?|tenants?|clients?|connections?|sessions?|pods?|workers?|cores?|vcpus?|threads?|servers?|rows?|records?|messages?|events?|transactions?|operations?)"
    r"|\d[\d,]*\s*(?:GB|MB|TB|KB|GiB|MiB|TiB|bytes?)\b"
    r"|\d[\d,]*\s*(?:rps|rpm|tps|qps)\b"
    r"|\d[\d,]*\s*(?:per\s+second|per\s+minute|per\s+hour|per\s+day)\b"
    r"|\d[\d,]*\s*x\b"
    r"|\d[\d,]*\s*%"
    r"|\bscal\w*\s+to\s+\d"
    r"|(?:up\s+to|at\s+least|minimum|maximum|min|max)[\s\w]{0,15}\d"
    r")",
    re.IGNORECASE,
)


def _spec_nfr_scalability_no_metric(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Normative req with scalability claim but no numeric scale target (SPEC-NFR-SCALABILITY-NO-METRIC).

    ISO/IEC 25010 §6.2.2 (Scalability) and QVscribe QV-104 require every
    scalability requirement to be verifiable.  'The system shall be scalable'
    has no acceptance criterion without a numeric target.  Fires once per
    offending normative line.  Spec-only.
    """
    p = catalog.get("SPEC-NFR-SCALABILITY-NO-METRIC")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _requirement_mask(art, lines)
    findings: list[Finding] = []
    for i, (line, in_fence, in_req) in enumerate(zip(lines, fenced, req_mask), start=1):
        if in_fence or not in_req:
            continue
        if not _NFR_SCALABILITY_RE.search(line):
            continue
        if _NFR_SCALABILITY_NUMERIC_RE.search(line):
            continue
        findings.append(
            _from_pitfall(
                p, art.path,
                "SPEC-NFR-SCALABILITY-NO-METRIC: normative requirement asserts "
                "scalability without a numeric target — the requirement cannot be "
                "verified (ISO/IEC 25010 §6.2.2; QVscribe QV-104 Imprecise "
                "Measurement; Canon Volere Scale/Meter/Must). Add a concrete scale "
                "target, e.g. 'shall scale to 10,000 concurrent users'.",
                line=i,
            )
        )
    return findings


# SPEC-NFR-RELIABILITY-UNMEASURED: normative requirement asserts reliability,
# fault-tolerance, or resilience quality without a measurable metric.
# Fires once per offending normative line.  Spec-only.
# Sources: ISO/IEC 25010:2023 §4.2 (Reliability characteristic);
# Volere Canon RF (Reliability & Fault Tolerance); QVscribe QV-104;
# ISO/IEC/IEEE 29148:2018 §5.2.5(i).
_NFR_RELIABILITY_RE = re.compile(
    r"(?:"
    r"\breliable\b"
    r"|\breliability\b"
    r"|\bfault[- ]toleran(?:t|ce)\b"
    r"|\bresilient\b"
    r"|\bresilience\b"
    r"|\bfaultless\b"
    r"|\bMTBF\b"
    r"|\bMTTR\b"
    r"|\bmean\s+time\s+(?:between|to)\b"
    r")",
    re.IGNORECASE,
)
_NFR_RELIABILITY_NUMERIC_RE = re.compile(
    r"(?:"
    r"\d[\d,]*\s*%"
    r"|\d[\d,]*\s*(?:hours?|hrs?|minutes?|mins?|seconds?|secs?|days?)\b"
    r"|\bMTBF\s*[><=]\s*\d"
    r"|\bMTTR\s*[<>=]\s*\d"
    r"|(?:error|failure|fault)\s+rate.*\d"
    r"|\d.*(?:error|failure|fault)\s+rate"
    r"|\d[\d,]*\s*(?:errors?|failures?|faults?)\s+per\b"
    r"|(?:less\s+than|fewer\s+than|at\s+most|below|under|no\s+more\s+than)\s+\d"
    r")",
    re.IGNORECASE,
)


def _spec_nfr_reliability_unmeasured(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Normative req asserting reliability/fault-tolerance without a metric (SPEC-NFR-RELIABILITY-UNMEASURED).

    ISO/IEC 25010:2023 §4.2 defines Reliability as a distinct quality characteristic
    separate from Availability, with sub-characteristics Faultlessness, Fault Tolerance
    and Recoverability.  Volere Canon requires a Scale and Meter for every NFR.
    ISO 29148 §5.2.5(i) demands verifiability.  'The system shall be fault-tolerant'
    has no acceptance criterion without a numeric metric (MTBF, MTTR, error rate, etc.).
    Fires once per offending normative line.  Spec-only.
    """
    p = catalog.get("SPEC-NFR-RELIABILITY-UNMEASURED")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _requirement_mask(art, lines)
    findings: list[Finding] = []
    for i, (line, in_fence, in_req) in enumerate(zip(lines, fenced, req_mask), start=1):
        if in_fence or not in_req:
            continue
        if not _NFR_RELIABILITY_RE.search(line):
            continue
        if _NFR_RELIABILITY_NUMERIC_RE.search(line):
            continue
        findings.append(
            _from_pitfall(
                p, art.path,
                "SPEC-NFR-RELIABILITY-UNMEASURED: normative requirement asserts "
                "reliability/fault-tolerance/resilience without a measurable metric — "
                "the requirement cannot be verified (ISO/IEC 25010:2023 §4.2; "
                "QVscribe QV-104 Imprecise Measurement; Canon Volere Scale/Meter/Must; "
                "ISO 29148 §5.2.5(i)). Add a concrete metric, e.g. 'MTBF > 100 hours', "
                "'MTTR < 4 hours', or 'error rate < 0.1%'.",
                line=i,
            )
        )
    return findings


# SPEC-NFR-STORAGE-NO-QUOTA: normative NFR line with storage/data-volume claim but
# no numeric size limit or growth projection.  Fires once per offending line.  Spec-only.
# Sources: Canon Volere Scale/Meter/Must; ISO 29148 §5.2.5(i) verifiability;
# QVscribe QV-104 Imprecise Measurement.
_NFR_STORAGE_VOCAB_RE = re.compile(
    r"(?:"
    r"\bdisk\s+usage\b"
    r"|\bdatabase\s+size\b"
    r"|\bstorage\s+capacity\b"
    r"|\bdata\s+volumes?\b"
    r"|\bfile\s+storage\b"
    r"|\bstorage\s+limit\b"
    r"|\bstorage\s+footprint\b"
    r"|\bobject\s+storage\b"
    r"|\bblob\s+storage\b"
    r"|\bdataset\s+size\b"
    r"|\bdata\s+size\b"
    r")",
    re.IGNORECASE,
)
_NFR_STORAGE_QUOTA_SILENCE_RE = re.compile(
    r"(?:"
    r"\d[\d,]*\s*(?:GB|MB|TB|PB|EB|GiB|MiB|TiB|PiB|KB|KiB|bytes?|kilobytes?|megabytes?|gigabytes?|terabytes?)\b"
    r"|\bquota\b"
    r"|\bsize\s+limit\b"
    r"|\bmax(?:imum)?\s+size\b"
    r"|\bgrowth\s+rate\b"
    r"|\bdata\s+retention\b"
    r"|\bttl\b"
    r"|\bdata\s+lifecycle\b"
    r"|\bper\s+user\b"
    r"|\bper\s+tenant\b"
    r"|\b\d[\d,.]*\s*(?:GB|MB|TB|PB|EB|GiB|MiB|TiB|PiB|KB|KiB|bytes?|kilobytes?|megabytes?|gigabytes?|terabytes?|files?|objects?|records?)\b"
    r"|\b(?:up\s+to|at\s+most|maximum|at\s+least|minimum|no\s+more\s+than)\s+\d"
    r")",
    re.IGNORECASE,
)


def _spec_nfr_storage_no_quota(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Normative NFR line with storage/data-volume claim but no numeric quota (SPEC-NFR-STORAGE-NO-QUOTA).

    Canon Volere requires a Scale (unit of measure) and Meter for every NFR.
    ISO 29148 §5.2.5(i) demands verifiability.  QVscribe QV-104 classifies a
    storage claim without a numeric bound as an imprecise measurement defect.
    'The system shall manage large volumes of data' provides no acceptance
    criterion — an implementation storing 1 MB satisfies it equally.
    Fires once per offending normative line.  Spec-only.
    """
    p = catalog.get("SPEC-NFR-STORAGE-NO-QUOTA")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _requirement_mask(art, lines)
    findings: list[Finding] = []
    for i, (line, in_fence, in_req) in enumerate(zip(lines, fenced, req_mask), start=1):
        if in_fence or not in_req:
            continue
        if not _NFR_STORAGE_VOCAB_RE.search(line):
            continue
        if _NFR_STORAGE_QUOTA_SILENCE_RE.search(line):
            continue
        findings.append(
            _from_pitfall(
                p, art.path,
                "SPEC-NFR-STORAGE-NO-QUOTA: normative requirement mentions storage or "
                "data volume without a numeric quota or size limit — the requirement "
                "cannot be verified (Canon Volere Scale/Meter/Must; ISO 29148 "
                "§5.2.5(i); QVscribe QV-104 Imprecise Measurement). Add a concrete "
                "size target, e.g. 'shall provide each user with a 10 GB storage "
                "quota' or 'shall support a total database size of up to 5 TB'.",
                line=i,
            )
        )
    return findings


# SPEC-NFR-MAINTAINABILITY-NO-METRIC: NFR line asserting maintainability without
# a measurable metric.  Fires once per offending line.  Spec-only.
# Sources: ISO/IEC 25010:2023 Maintainability; ISO 29148 §5.2.5(i); Volere Canon; MAQA.
_NFR_MAINTAINABILITY_RE = re.compile(
    r"(?:"
    r"\bmaintainable\b"
    r"|\bmaintainability\b"
    r"|\bcode\s+quality\b"
    r"|\btechnical\s+debt\b"
    r"|\bcodebase\s+quality\b"
    r")",
    re.IGNORECASE,
)
_NFR_MAINTAINABILITY_METRIC_RE = re.compile(
    r"(?:"
    r"\bcoverage\b"
    r"|\bcyclomatic\b"
    r"|\bcomplexity\b"
    r"|\d+\s*%"
    r"|\btest\s+coverage\b"
    r"|\bdefect\s+density\b"
    r"|\bcode\s+churn\b"
    r"|\bdebt\s+ratio\b"
    r"|\bcoupling\b"
    r")",
    re.IGNORECASE,
)


def _spec_nfr_maintainability_no_metric(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Normative req asserting maintainability without a measurable metric (SPEC-NFR-MAINTAINABILITY-NO-METRIC).

    ISO/IEC 25010:2023 Maintainability has measurable sub-characteristics.
    ISO 29148 §5.2.5(i) requires verifiability.  Fires once per offending line.  Spec-only.
    """
    p = catalog.get("SPEC-NFR-MAINTAINABILITY-NO-METRIC")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _requirement_mask(art, lines)
    findings: list[Finding] = []
    for i, (line, in_fence, in_req) in enumerate(zip(lines, fenced, req_mask), start=1):
        if in_fence or not in_req:
            continue
        if not _NFR_MAINTAINABILITY_RE.search(line):
            continue
        if _NFR_MAINTAINABILITY_METRIC_RE.search(line):
            continue
        findings.append(
            _from_pitfall(
                p, art.path,
                "SPEC-NFR-MAINTAINABILITY-NO-METRIC: normative requirement asserts "
                "maintainability/code quality/technical debt without a measurable metric — "
                "the requirement cannot be verified (ISO/IEC 25010:2023 Maintainability; "
                "ISO 29148 §5.2.5(i); Volere Canon Scale/Meter/Must; MAQA completeness). "
                "Add a concrete metric, e.g. 'test coverage ≥ 80%', "
                "'cyclomatic complexity ≤ 10', or 'technical debt ratio < 5%'.",
                line=i,
            )
        )
    return findings


# SPEC-QVSCRIBE-OPTIONAL-FEATURE: normative requirement (SHALL/MUST) weakened by
# optional-feature language.  Fires once per offending line.  Spec-only.
# Sources: QVscribe Level-1 Clarity (optional-feature phrasing);
#          ISO/IEC/IEEE 29148:2018 §5.2.5(c) (necessity).
_OPTIONAL_FEATURE_RE = re.compile(
    r"\b(?:"
    r"if\s+desired"
    r"|if\s+necessary"
    r"|if\s+required"
    r"|as\s+needed"
    r"|where\s+appropriate"
    r"|optionally"
    r"|if\s+applicable"
    r"|if\s+feasible"
    r"|if\s+possible"
    r"|when\s+requested"
    r"|if\s+the\s+user\s+wishes"
    r"|at\s+the\s+user(?:'s|s)\s+discretion"
    r")\b",
    re.IGNORECASE,
)


def _spec_qvscribe_optional_feature(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Normative requirement weakened by optional-feature language (SPEC-QVSCRIBE-OPTIONAL-FEATURE).

    ISO 29148 §5.2.5(c): requirements shall be necessary.  A SHALL/MUST statement
    qualified with 'if desired', 'optionally', 'if feasible', etc. is effectively
    optional and therefore not a true requirement.  QVscribe Level-1 Clarity flags
    these phrases as making normative statements non-mandatory.
    Scoped via _requirement_mask() / _fence_mask(); fires once per offending line.
    Spec-only.
    """
    p = catalog.get("SPEC-QVSCRIBE-OPTIONAL-FEATURE")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _requirement_mask(art, lines)
    findings: list[Finding] = []
    for i, (line, in_fence, in_req) in enumerate(zip(lines, fenced, req_mask), start=1):
        if in_fence or not in_req:
            continue
        if not _MANDATORY_MODAL_RE.search(line):
            continue
        if _OPTIONAL_FEATURE_RE.search(line):
            findings.append(
                _from_pitfall(
                    p, art.path,
                    "SPEC-QVSCRIBE-OPTIONAL-FEATURE: normative requirement (SHALL/MUST) contains "
                    "optional-feature language that makes it non-mandatory — a true requirement "
                    "must be necessary (ISO 29148 §5.2.5(c); QVscribe Level-1 Clarity). "
                    "Remove the optional qualifier or move the conditional behaviour to a "
                    "separate optional requirement.",
                    line=i,
                )
            )
    return findings


# SPEC-NFR-SECURITY-NO-MECHANISM: NFR line with bare security adjective but no
# concrete security mechanism.  Fires once per offending line.  Spec-only.
# Sources: ISO/IEC/IEEE 29148:2018 §5.2.5(a)(i); QVscribe Level-1 Clarity;
# Canon Volere §16; IBM RQA precision dimension.
_NFR_LINE_ID_RE = re.compile(r"\bNFR-\d+\b", re.IGNORECASE)
_NFR_SECURITY_ADJ_RE = re.compile(
    r"(?:"
    r"\bsecure\b"
    r"|\bsafe(?:ly)?\b"
    r"|\bprotected\b"
    r"|\bconfidential\b"
    r"|\bprivate\b"
    r"|\btamper[- ]?proof\b"
    r"|\bhack[- ]?proof\b"
    r")",
    re.IGNORECASE,
)
_NFR_SECURITY_MECHANISM_RE = re.compile(
    r"(?:"
    r"\btls\b"
    r"|\bhttps\b"
    r"|\bssl\b"
    r"|\bencrypt"
    r"|\brbac\b"
    r"|\bmfa\b"
    r"|\bauthenticat"
    r"|\bauthoriz"
    r"|\bcipher\b"
    r"|\bcertif"
    r"|\btoken\b"
    r"|\bjwt\b"
    r"|\boauth\b"
    r"|\bsaml\b"
    r"|\bhash\b"
    r"|\bhmac\b"
    r"|\bkms\b"
    r"|\bvault\b"
    r"|\bbcrypt\b"
    r"|\bargon\b"
    r"|\bpbkdf\b"
    r"|\bscrypt\b"
    r"|\baes\b"
    r"|\brsa\b"
    r"|\becdsa\b"
    r"|\bfirewall\b"
    r"|\bwaf\b"
    r"|\biam\b"
    r"|\bacl\b"
    r"|\brole[- ]based\b"
    r"|\battribute[- ]based\b"
    r"|\bzero[- ]trust\b"
    r")",
    re.IGNORECASE,
)


def _spec_nfr_security_no_mechanism(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """NFR line with bare security adjective but no concrete mechanism named.

    ISO 29148 §5.2.5(a) requires requirements to be unambiguous; §5.2.5(i)
    requires verifiability.  'NFR-005: data shall be secure' has no acceptance
    criterion without naming a mechanism (TLS, RBAC, encryption, etc.).
    QVscribe Level-1 Clarity flags this as imprecise.  Fires once per
    offending line.  Spec-only.
    """
    p = catalog.get("SPEC-NFR-SECURITY-NO-MECHANISM")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _requirement_mask(art, lines)
    findings: list[Finding] = []
    for i, (line, in_fence, in_req) in enumerate(zip(lines, fenced, req_mask), start=1):
        if in_fence or not in_req:
            continue
        if not _NFR_LINE_ID_RE.search(line):
            continue
        if not _NFR_SECURITY_ADJ_RE.search(line):
            continue
        if _NFR_SECURITY_MECHANISM_RE.search(line):
            continue
        findings.append(
            _from_pitfall(
                p, art.path,
                "SPEC-NFR-SECURITY-NO-MECHANISM: NFR line uses a bare security "
                "adjective (secure/safe/protected/confidential/private) with no "
                "concrete mechanism — the requirement cannot be verified "
                "(ISO 29148 §5.2.5(a)(i); QVscribe Level-1 Clarity; Canon Volere §16; "
                "IBM RQA precision). Name a mechanism: e.g. 'shall be encrypted with "
                "AES-256', 'shall require MFA', 'shall enforce RBAC'.",
                line=i,
            )
        )
    return findings


# SPEC-MISSING-ERROR-CODES: spec defines API/HTTP operations but no error response or
# HTTP status code specification.
# Sources: MAQA binary-verifiability; OpenAPI best practices (every operation needs ≥1
# error response); ISO/IEC 25010:2023 §4.2.4 fault tolerance; IBM RQA completeness.
_API_SPEC_VOCAB_RE = re.compile(
    r"(?:"
    r"\bHTTP\s+(?:GET|POST|PUT|PATCH|DELETE)\b"
    r"|\b(?:GET|POST|PUT|PATCH|DELETE)\s+/"
    r"|\bREST(?:ful)?\s+(?:API|endpoint|service|resource)\b"
    r"|\bAPI\s+endpoint\b"
    r"|\bHTTP\s+endpoint\b"
    r"|\brequest\s+body\b"
    r"|\bresponse\s+body\b"
    r"|\bAPI\s+call\b"
    r"|\bHTTP\s+(?:request|response|method)\b"
    r"|\bAPI\s+(?:request|response|handler)\b"
    r"|\bendpoints?\s+(?:shall|must|will)\b"
    r"|\bAPI\s+(?:shall|must|will)\b"
    r")",
    re.IGNORECASE,
)
_ERROR_CODE_SILENCE_RE = re.compile(
    r"(?:"
    r"\b4xx\b"
    r"|\b5xx\b"
    r"|\b(?:HTTP\s+)?(?:400|401|403|404|405|408|409|410|422|429|500|502|503|504)\b"
    r"|\berror\s+response\b"
    r"|\berror\s+code\b"
    r"|\bfailure\s+response\b"
    r"|\bfailure\s+case\b"
    r"|\bHTTP\s+error\b"
    r"|\bstatus\s+codes?\b"
    r"|\berror\s+handling\b"
    r"|\berror\s+scenario\b"
    r")",
    re.IGNORECASE,
)


def _spec_missing_error_codes(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Spec with API/HTTP vocab but no error response or status code spec.

    Guard: spec artifact + ≥3 non-fenced FR-/NFR- lines.
    Trigger: any non-fenced non-heading line matches API/HTTP vocabulary.
    Silence: any non-fenced line contains error-code or failure-response vocabulary.
    One aggregate finding at line 1.
    Sources: MAQA binary-verifiability; OpenAPI best practices; ISO/IEC 25010:2023
    §4.2.4 fault tolerance; IBM RQA completeness.
    """
    p = catalog.get("SPEC-MISSING-ERROR-CODES")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_count = sum(
        1 for i, ln in enumerate(lines)
        if not fenced[i] and _REQ_ID_RE.search(ln)
    )
    if req_count < 3:
        return []
    # Document-level silence: if any non-fenced line contains error-code vocabulary, pass.
    for in_fence, ln in zip(fenced, lines):
        if not in_fence and _ERROR_CODE_SILENCE_RE.search(ln):
            return []
    # Trigger: any non-fenced non-heading line with API/HTTP vocabulary.
    for in_fence, ln in zip(fenced, lines):
        if in_fence:
            continue
        if ln.lstrip().startswith("#"):
            continue
        if _API_SPEC_VOCAB_RE.search(ln):
            return [
                _from_pitfall(
                    p,
                    art.path,
                    "SPEC-MISSING-ERROR-CODES: spec defines API/HTTP operations but "
                    "specifies no error responses or HTTP status codes — add error cases "
                    "(4xx/5xx) for each operation to make acceptance criteria "
                    "binary-verifiable (MAQA binary-verifiability; OpenAPI best practices; "
                    "ISO/IEC 25010:2023 §4.2.4 fault tolerance; IBM RQA completeness).",
                    line=1,
                )
            ]
    return []


# SPEC-MISSING-I18N-STRATEGY: spec with i18n-relevant requirements but no
# internationalization strategy.
# Sources: ISO/IEC 25010 Portability/Adaptability; Canon Volere §9 Cultural and
# Political Requirements; W3C Internationalization Activity best practices;
# Kiro spec-first locale-aware requirements.
_I18N_VOCAB_RE = re.compile(
    r"(?:"
    r"\blocale\b"
    r"|\blanguage\s+support\b"
    r"|\bcurrency\b"
    r"|\btime\s*zone\b"
    r"|\btimezone\b"
    r"|\bmultilingual\b"
    r"|\bmulti.?language\b"
    r"|\btranslation\b"
    r")",
    re.IGNORECASE,
)
_I18N_STRATEGY_SILENCE_RE = re.compile(
    r"(?:"
    r"\bi18n\b"
    r"|\bl10n\b"
    r"|\bicu\b"
    r"|\blocale\s+bundle\b"
    r"|\bmessageformat\b"
    r"|\breact.?intl\b"
    r"|\bformatjs\b"
    r"|\bgettext\b"
    r"|\blocale\s+file\b"
    r"|\btranslation\s+file\b"
    r"|\blocale\s+pack\b"
    r"|\blocalisa?tion\b"
    r"|\blocalization\b"
    r")",
    re.IGNORECASE,
)


def _spec_missing_i18n_strategy(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Spec with i18n-relevant requirements but no internationalization strategy.

    Guard: spec artifact + ≥3 non-fenced FR-/NFR- lines.
    Trigger: any non-fenced FR-/NFR- line matches i18n vocabulary.
    Silence: any non-fenced line contains i18n/l10n strategy vocabulary.
    One aggregate finding at first trigger line.
    Sources: ISO/IEC 25010 Portability/Adaptability; Canon Volere §9;
    W3C Internationalization Activity; Kiro spec-first.
    """
    p = catalog.get("SPEC-MISSING-I18N-STRATEGY")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_lines = [
        (i, ln) for i, ln in enumerate(lines)
        if not fenced[i] and _REQ_ID_RE.search(ln)
    ]
    if len(req_lines) < 3:
        return []
    # Document-level silence: if any non-fenced line contains i18n strategy vocabulary, pass.
    for in_fence, ln in zip(fenced, lines):
        if not in_fence and _I18N_STRATEGY_SILENCE_RE.search(ln):
            return []
    # Trigger: any non-fenced FR-/NFR- line with i18n vocabulary.
    for i, ln in req_lines:
        if _I18N_VOCAB_RE.search(ln):
            return [
                _from_pitfall(
                    p,
                    art.path,
                    "SPEC-MISSING-I18N-STRATEGY: spec contains i18n-relevant requirements "
                    "(locale/currency/timezone/translation) but no internationalization "
                    "strategy — add an i18n/l10n section documenting the approach "
                    "(ICU MessageFormat, GNU gettext, react-intl/formatjs, locale files) "
                    "(ISO/IEC 25010 Portability; Canon Volere §9 Cultural Requirements; "
                    "W3C Internationalization Activity).",
                    line=i + 1,
                )
            ]
    return []


# SPEC-MISSING-DEPENDENCY-SECTION: spec references external SaaS services in requirements
# but has no External Dependencies / Third-Party section.
# Sources: ISO/IEC/IEEE 29148:2018 §5.5.3.3 external interface requirements;
# MAQA dependency completeness (every named external service must be documented);
# Spec-Kit external-dependencies convention.
_EXT_SVC_NAME_RE = re.compile(
    r"""(?:
        \bstripe\b
        | \bsendgrid\b
        | \btwilio\b
        | \bfirebase\b
        | \bauth0\b
        | \bokta\b
        | \bplaid\b
        | \bbraintree\b
        | \bpaypal\b
        | \bmailgun\b
        | \bpostmark\b
        | \bsendbird\b
        | \balgolia\b
        | \bcloudinary\b
        | \bpagerduty\b
        | \bsentry\b
        | \blaunchdarkly\b
        | \bzendesk\b
        | \bsalesforce\b
        | \bhubspot\b
        | \brecurly\b
        | \bavalara\b
        | \btaxjar\b
        | \bchargify\b
        | \bsupabase\b
        | \btypesense\b
        | \bmeilisearch\b
        | \bmixpanel\b
        | \bnew\s+relic\b
        | \bnewrelic\b
        | \bdatadog\b
        | \bgoogle\s+analytics\b
        | \bopenai\b
        | \bfreshdesk\b
    )""",
    re.IGNORECASE | re.VERBOSE,
)
_EXT_DEP_SECTION_RE = re.compile(
    r"""(?:
        \bexternal\s+dependen(?:cy|cies)\b
        | \bthird.party\s+(?:services?|dependen(?:cy|cies)|integrations?|vendors?|apis?)\b
        | \bexternal\s+(?:services?|systems?|integrations?|vendors?|apis?)\b
        | \bvendor\s+(?:dependen(?:cy|cies)|services?|integrations?)\b
        | \bapi\s+dependen(?:cy|cies)\b
        | \bservice\s+dependen(?:cy|cies)\b
        | \bthird.party\s+libraries?\b
        | \bexternal\s+libraries?\b
    )""",
    re.IGNORECASE | re.VERBOSE,
)


def _spec_missing_dependency_section(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Spec references external SaaS services but has no External Dependencies section.

    Guard: spec + ≥2 non-fenced FR-/NFR- lines.
    Trigger: any non-fenced non-heading line contains a known external service name.
    Silence: any section heading matches external-dependency section vocabulary.
    One aggregate finding at first trigger line.
    Sources: ISO/IEC/IEEE 29148:2018 §5.5.3.3; MAQA dependency completeness;
    Spec-Kit external-dependencies convention.
    """
    p = catalog.get("SPEC-MISSING-DEPENDENCY-SECTION")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_count = sum(
        1 for i, ln in enumerate(lines)
        if not fenced[i] and _REQ_ID_RE.search(ln)
    )
    if req_count < 2:
        return []
    # Silence: a section heading that names an external-dependency section.
    for s in art.sections:
        if _EXT_DEP_SECTION_RE.search(s.title):
            return []
    # Trigger: any non-fenced non-heading line with a known external service name.
    for i, ln in enumerate(lines):
        if fenced[i]:
            continue
        if ln.lstrip().startswith("#"):
            continue
        m = _EXT_SVC_NAME_RE.search(ln)
        if m:
            svc = m.group().strip()
            return [
                _from_pitfall(
                    p,
                    art.path,
                    f"SPEC-MISSING-DEPENDENCY-SECTION: spec references external service "
                    f"'{svc}' but has no External Dependencies / Third-Party section — "
                    "add a section listing each external service with its SLA, "
                    "authentication method, and fallback strategy "
                    "(ISO/IEC/IEEE 29148:2018 §5.5.3.3; MAQA dependency completeness).",
                    line=i + 1,
                )
            ]
    return []


# SPEC-QVSCRIBE-NOMINALIZATION: verbose nominalization instead of a direct verb.
_NOMINALIZATION_RE = re.compile(
    r"""(?:
        shall\s+provide\s+support\s+for
        | shall\s+perform\s+validation\s+of
        | shall\s+conduct\s+(?:a\s+)?review\s+of
        | shall\s+make\s+provision\s+for
        | shall\s+carry\s+out\s+(?:testing|processing|analysis|validation)\s+of
        | shall\s+provide\s+(?:the\s+)?ability\s+to
        | shall\s+perform\s+(?:the\s+)?function\s+of
    )""",
    re.IGNORECASE | re.VERBOSE,
)


def _spec_qvscribe_nominalization(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Normative requirement using verbose nominalization instead of a direct verb (SPEC-QVSCRIBE-NOMINALIZATION).

    QVscribe Level-3 Clarity / IBM RQA 'action noun' anti-pattern.
    Scoped to requirement-bearing lines via _requirement_mask() / _fence_mask().
    One finding per offending line.
    """
    p = catalog.get("SPEC-QVSCRIBE-NOMINALIZATION")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _requirement_mask(art, lines)
    findings: list[Finding] = []
    for i, line in enumerate(lines):
        if fenced[i] or not req_mask[i]:
            continue
        if _NOMINALIZATION_RE.search(line):
            findings.append(
                _from_pitfall(
                    p,
                    art.path,
                    "SPEC-QVSCRIBE-NOMINALIZATION: replace verbose nominalization with a direct verb "
                    "(e.g. 'shall provide support for X' → 'shall support X'; "
                    "'shall perform validation of Y' → 'shall validate Y').",
                    line=i + 1,
                )
            )
    return findings


# SPEC-REQ-WEAK-VERB: 'shall support/handle/manage' names no observable behaviour.
_WEAK_VERB_RE = re.compile(
    r"\b(?:shall|must)\s+(?:be\s+able\s+to\s+)?"
    r"(?:support|handle|manage|facilitate|accommodate|provide\s+for|allow\s+for|deal\s+with)\b",
    re.IGNORECASE,
)
_WEAK_VERB_SILENCE_RE = re.compile(
    r"\d|:|the\s+following|\b(?:N?FR|AC)-\d", re.IGNORECASE
)
_WEAK_VERB_ID_RE = re.compile(r"\b(?:N?FR)-\d+", re.IGNORECASE)


def _spec_req_weak_verb(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """Requirement whose main verb is support/handle/manage with no observable behaviour (SPEC-REQ-WEAK-VERB).

    Guard: spec with >=2 FR-/NFR- lines. One aggregate finding at the first offending line.
    """
    p = catalog.get("SPEC-REQ-WEAK-VERB")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    req_mask = _requirement_mask(art, lines)
    id_lines = sum(1 for i, ln in enumerate(lines) if not fenced[i] and _WEAK_VERB_ID_RE.search(ln))
    if id_lines < 2:
        return []
    for i, line in enumerate(lines):
        if fenced[i] or not req_mask[i]:
            continue
        # strip the leading "FR-001:" label so its own ID/colon does not trigger silence
        body = re.sub(r"^\W*(?:N?FR|AC)-\d+\s*[:.\-)]*", "", line, flags=re.IGNORECASE)
        if _WEAK_VERB_RE.search(body) and not _WEAK_VERB_SILENCE_RE.search(body):
            return [
                _from_pitfall(
                    p,
                    art.path,
                    "SPEC-REQ-WEAK-VERB: 'shall support/handle/manage ...' names no observable "
                    "behaviour; state what the system does (e.g. 'shall reject invalid input with "
                    "HTTP 400').",
                    line=i + 1,
                )
            ]
    return []


# SPEC-GHERKIN-THEN-MULTIPLE-ASSERTIONS: Gherkin scenario with 3+ Then/And assertion lines.
def _spec_gherkin_then_multiple_assertions(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Gherkin scenario block with 3+ assertion lines (SPEC-GHERKIN-THEN-MULTIPLE-ASSERTIONS).

    MAQA single-assertion principle: each scenario should verify one observable outcome.
    A Then step plus any And/But continuations (while in Then-context) each count as an
    assertion. When a scenario block accumulates ≥ 3 assertion lines, fire one finding
    anchored at the third assertion line.

    Block boundaries: Scenario:/Scenario Outline:/Scenario Template: heading, or 2+
    consecutive blank lines.

    Guard: formal-Gherkin mode — at least one When AND one Then line-leader in doc.
    Fenced blocks excluded. Spec-only.
    """
    p = catalog.get("SPEC-GHERKIN-THEN-MULTIPLE-ASSERTIONS")
    if p is None or not p.applies_to(art.type):
        return []
    raw = art.raw
    # Formal-Gherkin guard.
    if not (_GHERKIN_WHEN_RE.search(raw) and _GHERKIN_THEN_RE.search(raw)):
        return []
    lines = raw.splitlines()
    fenced = _fence_mask(lines)

    findings: list[Finding] = []
    then_count_in_block = 0
    blank_streak = 0
    fired_this_block = False
    last_keyword = None  # last non-And/But Gherkin keyword seen

    for i, line in enumerate(lines):
        if fenced[i]:
            blank_streak = 0
            continue
        stripped = line.strip()

        if not stripped:
            blank_streak += 1
            if blank_streak >= 2:
                then_count_in_block = 0
                fired_this_block = False
                last_keyword = None
            continue
        blank_streak = 0

        # Scenario:/Scenario Outline: heading resets the block.
        if _SCENARIO_HEADING_RE.match(line):
            then_count_in_block = 0
            fired_this_block = False
            last_keyword = None
            continue

        # Non-And/But keyword: update context; reset assertion counter on non-Then steps.
        m_nonab = _GHERKIN_NON_AND_BUT_LINE_RE.match(line)
        if m_nonab:
            kw = stripped.lstrip("-*+ ").split()[0].lower()
            if kw == "then":
                last_keyword = "then"
                then_count_in_block += 1
            elif kw in ("given", "when"):
                last_keyword = kw
            else:
                last_keyword = kw
            if then_count_in_block >= 3 and not fired_this_block and kw == "then":
                # This "then" is the 3rd+ assertion start line.
                findings.append(
                    _from_pitfall(
                        p,
                        art.path,
                        "SPEC-GHERKIN-THEN-MULTIPLE-ASSERTIONS: scenario block has 3+ "
                        "Then assertion lines; each scenario should verify one observable "
                        "outcome (MAQA single-assertion principle). Split into separate "
                        "focused scenarios.",
                        line=i + 1,
                    )
                )
                fired_this_block = True
            continue

        # And/But continuation inherits last_keyword context.
        if _GHERKIN_AND_BUT_LINE_RE.match(line):
            if last_keyword == "then":
                then_count_in_block += 1
                if then_count_in_block >= 3 and not fired_this_block:
                    findings.append(
                        _from_pitfall(
                            p,
                            art.path,
                            "SPEC-GHERKIN-THEN-MULTIPLE-ASSERTIONS: scenario block has 3+ "
                            "Then assertion lines; each scenario should verify one observable "
                            "outcome (MAQA single-assertion principle). Split into separate "
                            "focused scenarios.",
                            line=i + 1,
                        )
                    )
                    fired_this_block = True

    return findings


# SPEC-GHERKIN-GIVEN-ACTIVE-ACTION: Given step containing a user-action verb.
_GHERKIN_AND_BUT_LINE_RE = re.compile(r"^\s*[-*+]?\s*(?:and|but)\b", re.IGNORECASE)
_GHERKIN_NON_AND_BUT_LINE_RE = re.compile(
    r"^\s*[-*+]?\s*(?:given|when|then|background)\b", re.IGNORECASE
)
_GHERKIN_GIVEN_ACTIVE_ACTION_RE = re.compile(
    r"\b(?:presses?|clicks?|submits?|enters?|types?|fills?|selects?|navigates?|uploads?|drags?)\b",
    re.IGNORECASE,
)


def _spec_gherkin_given_active_action(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Given step that contains a user-action verb (SPEC-GHERKIN-GIVEN-ACTIVE-ACTION).

    Gherkin best practice: Given describes the initial precondition (system state), not
    a user action. 'Given the user clicks Submit' is really a When step placed incorrectly.
    When/And/But steps are tracked to detect And/But continuations of a Given line.

    Guard: formal-Gherkin mode — at least one When AND one Then line-leader in doc.
    One finding per offending line. Spec-only. Fenced blocks excluded.
    """
    p = catalog.get("SPEC-GHERKIN-GIVEN-ACTIVE-ACTION")
    if p is None or not p.applies_to(art.type):
        return []
    raw = art.raw
    # Formal-Gherkin guard: When and Then must both exist somewhere in the doc.
    if not (_GHERKIN_WHEN_RE.search(raw) and _GHERKIN_THEN_RE.search(raw)):
        return []
    lines = raw.splitlines()
    fenced = _fence_mask(lines)

    findings: list[Finding] = []
    last_keyword = None  # last non-And/But Gherkin keyword seen ("given","when","then",…)

    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        stripped = line.strip()
        if not stripped:
            continue

        # Scenario/Background heading resets keyword context.
        if _SCENARIO_HEADING_RE.match(line) or _BACKGROUND_HEADING_RE.match(line):
            last_keyword = None
            continue

        if _GHERKIN_NON_AND_BUT_LINE_RE.match(line):
            # Determine which keyword this is to update context.
            kw = stripped.lstrip("-*+ ").split()[0].lower()
            last_keyword = kw
            is_given_context = kw == "given"
        elif _GHERKIN_AND_BUT_LINE_RE.match(line):
            # And/But inherit context from the last non-And/But keyword.
            is_given_context = last_keyword == "given"
        else:
            continue

        if is_given_context and _GHERKIN_GIVEN_ACTIVE_ACTION_RE.search(line):
            findings.append(
                _from_pitfall(
                    p,
                    art.path,
                    "SPEC-GHERKIN-GIVEN-ACTIVE-ACTION: Given step describes an action "
                    "(e.g. 'Given the user clicks Submit') instead of a precondition state; "
                    "move user-action steps to a When clause.",
                    line=i + 1,
                )
            )
    return findings


# SPEC-GHERKIN-THEN-IMPERATIVE: Then step that starts with an imperative action verb.
_GHERKIN_THEN_IMPERATIVE_RE = re.compile(
    r"^(?:clicks?|navigates?|presses?|fills?|submits?|types?|selects?|uploads?|drags?"
    r"|chooses?|chose|opens?|closes?|taps?|swipes?|scrolls?|enters?|checks?|unchecks?)\b",
    re.IGNORECASE,
)
_GHERKIN_STEP_BODY_RE = re.compile(
    r"^\s*[-*+]?\s*(?:given|when|then|and|but)\s+", re.IGNORECASE
)


def _spec_gherkin_then_imperative(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Then step that opens with an imperative user-action verb (SPEC-GHERKIN-THEN-IMPERATIVE).

    Guard: formal-Gherkin mode — both When and Then must exist in the doc.
    Trigger: a Then step (or And/But continuing a Then) whose body — text after the
    step keyword — starts with an imperative action verb.  One finding per line.
    Spec-only. Fenced blocks excluded.
    """
    p = catalog.get("SPEC-GHERKIN-THEN-IMPERATIVE")
    if p is None or not p.applies_to(art.type):
        return []
    raw = art.raw
    if not (_GHERKIN_WHEN_RE.search(raw) and _GHERKIN_THEN_RE.search(raw)):
        return []
    lines = raw.splitlines()
    fenced = _fence_mask(lines)

    findings: list[Finding] = []
    last_keyword: str | None = None

    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        stripped = line.strip()
        if not stripped:
            continue

        if _SCENARIO_HEADING_RE.match(line) or _BACKGROUND_HEADING_RE.match(line):
            last_keyword = None
            continue

        if _GHERKIN_NON_AND_BUT_LINE_RE.match(line):
            kw = stripped.lstrip("-*+ ").split()[0].lower()
            last_keyword = kw
            is_then_context = kw == "then"
        elif _GHERKIN_AND_BUT_LINE_RE.match(line):
            is_then_context = last_keyword == "then"
        else:
            continue

        if not is_then_context:
            continue

        # Extract the body after the keyword.
        body = _GHERKIN_STEP_BODY_RE.sub("", line, count=1).strip()
        if _GHERKIN_THEN_IMPERATIVE_RE.match(body):
            findings.append(
                _from_pitfall(
                    p,
                    art.path,
                    "SPEC-GHERKIN-THEN-IMPERATIVE: Then clause starts with an imperative "
                    "action verb instead of asserting an observable outcome; rewrite as a "
                    "system-state assertion (e.g. 'Then the record is saved' rather than "
                    "'Then click Save').",
                    line=i + 1,
                )
            )
    return findings


# SPEC-GHERKIN-THEN-WITHOUT-WHEN: Gherkin scenario block with Then but no When trigger.


def _spec_gherkin_then_without_when(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Then step in a scenario block that has no When trigger step (SPEC-GHERKIN-THEN-WITHOUT-WHEN).

    Guard: formal-Gherkin mode — at least one non-fenced Then line-leader present in doc.
    Per-block: track When and Then step presence. Fire if block has Then but no When.
    Block boundaries: Scenario:/Scenario Outline: heading or 2+ consecutive blank lines.
    Fenced blocks excluded. Spec-only.
    """
    p = catalog.get("SPEC-GHERKIN-THEN-WITHOUT-WHEN")
    if p is None or not p.applies_to(art.type):
        return []
    raw = art.raw
    # Guard: at least one Then line-leader present (formal-Gherkin mode).
    if not _GHERKIN_THEN_RE.search(raw):
        return []
    lines = raw.splitlines()
    fenced = _fence_mask(lines)

    findings: list[Finding] = []
    block_then_line: int = 0    # 1-indexed first Then line in current block (0 = none)
    block_has_when: bool = False  # whether current block has a When step
    blank_streak: int = 0

    def _close_block() -> None:
        nonlocal block_then_line, block_has_when
        if block_then_line and not block_has_when:
            findings.append(
                _from_pitfall(
                    p,
                    art.path,
                    "SPEC-GHERKIN-THEN-WITHOUT-WHEN: scenario block has a Then assertion "
                    "but no When trigger step; add a 'When <action>' step before the "
                    "'Then <outcome>' step so the scenario specifies the trigger action "
                    "that produces the asserted outcome.",
                    line=block_then_line,
                )
            )
        block_then_line = 0
        block_has_when = False

    for i, line in enumerate(lines):
        if fenced[i]:
            blank_streak = 0
            continue
        stripped = line.strip()

        if not stripped:
            blank_streak += 1
            if blank_streak >= 2:
                _close_block()
            continue
        blank_streak = 0

        if _SCENARIO_HEADING_RE.match(line) or _SCENARIO_OUTLINE_RE.match(line):
            _close_block()
            continue

        if _GHERKIN_WHEN_RE.match(line):
            block_has_when = True
            continue

        if _GHERKIN_THEN_RE.match(line) and block_then_line == 0:
            block_then_line = i + 1  # 1-indexed, record first Then in block

    # Close any block still open at EOF.
    _close_block()

    return findings


# --------------------------------------------------------------------------- layer 3

def _structural(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    out: list[Finding] = []
    check = _STRUCTURAL_CHECKS.get(art.type)
    if check:
        out.extend(check(art, catalog))
    return out


def _spec_checks(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    out: list[Finding] = []

    # Unresolved [NEEDS CLARIFICATION] markers.
    clar_count = _count_real_clarification_markers(art.raw)
    if clar_count and (p := catalog.get("SPEC-UNRESOLVED-CLARIFICATION")):
        out.append(
            _from_pitfall(p, art.path, f"{clar_count} unresolved [NEEDS CLARIFICATION] marker(s).")
        )

    # Edge cases present and non-trivial.
    edge = art.section("Edge Cases")
    if (not edge or len(edge.body.strip()) < 10) and (p := catalog.get("SPEC-MISSING-EDGE-CASES")):
        out.append(_from_pitfall(p, art.path, "No meaningful Edge Cases section."))

    # Measurable success criteria. The numbers may live in a "Measurable Outcomes"
    # subsection, so check the whole Success Criteria block and any Measurable section.
    success_text = ""
    for s in art.sections:
        t = s.title.lower()
        if "success criteria" in t or "measurable" in t:
            success_text += "\n" + s.body
    if success_text.strip() and not _DIGIT_RE.search(success_text) and (
        p := catalog.get("SPEC-NON-MEASURABLE-SUCCESS")
    ):
        out.append(_from_pitfall(p, art.path, "Success Criteria contain no measurable values."))

    # Each user story has real acceptance criteria (Given/When/Then or an acceptance
    # block that isn't just a TODO).  Also look at sibling/child sections whose title
    # suggests acceptance criteria — the canonical Spec-Kit layout puts them in a
    # separate "### Acceptance Scenarios" section after "### Primary User Story".
    if p := catalog.get("SPEC-MISSING-ACCEPTANCE"):
        for i, s in enumerate(art.sections):
            if "user story" in s.title.lower():
                combined = s.body
                for following in art.sections[i + 1:]:
                    if following.level < s.level:
                        break  # parent section: stop
                    if "user story" in following.title.lower():
                        break  # next story: these sections belong to it
                    t = following.title.lower()
                    if "acceptance" in t or "scenario" in t:
                        combined += "\n" + following.body
                body = combined.lower()
                has_gwt = "given" in body and "when" in body
                has_block = "acceptance" in body and "todo" not in body
                if not (has_gwt or has_block):
                    out.append(
                        _from_pitfall(
                            p, art.path,
                            f"User story '{s.title}' has no acceptance criteria.",
                            line=s.line,
                        )
                    )

    # Malformed Gherkin: AC section is in "formal Gherkin mode" (≥2 distinct
    # keywords each leading their own line) but the triad is incomplete.
    # Single line-leading keywords are not checked — prose ACs written as
    # "- Given ..., when ..., then ..." have only Given line-leading and are fine.
    if p := catalog.get("SPEC-GHERKIN-MALFORMED-AC"):
        for i, s in enumerate(art.sections):
            if "user story" in s.title.lower():
                combined = s.body
                for following in art.sections[i + 1:]:
                    if following.level < s.level:
                        break
                    if "user story" in following.title.lower():
                        break
                    t = following.title.lower()
                    if "acceptance" in t or "scenario" in t:
                        combined += "\n" + following.body
                has_given = bool(_GHERKIN_GIVEN_RE.search(combined))
                has_when = bool(_GHERKIN_WHEN_RE.search(combined))
                has_then = bool(_GHERKIN_THEN_RE.search(combined))
                leading_count = sum([has_given, has_when, has_then])
                # Enter formal Gherkin mode only when ≥2 keywords each head their own line.
                if leading_count >= 2 and not (has_given and has_when and has_then):
                    missing = [kw for kw, ok in [("Given", has_given), ("When", has_when), ("Then", has_then)] if not ok]
                    out.append(
                        _from_pitfall(
                            p, art.path,
                            f"User story '{s.title}' has partial Gherkin AC (missing: {', '.join(missing)}).",
                            line=s.line,
                        )
                    )

    # Compound functional requirements (singular violation).
    if p := catalog.get("REQ-COMPOUND"):
        for i, line in enumerate(art.raw.splitlines(), start=1):
            if re.search(r"\bFR-\d|shall\b", line) and line.lower().count(" and ") >= 2:
                out.append(
                    _from_pitfall(
                        p, art.path,
                        "Requirement bundles multiple capabilities (not singular).",
                        line=i,
                    )
                )
                break

    out.extend(_nfr_without_threshold(art, catalog))
    out.extend(_passive_voice(art, catalog))
    out.extend(_negative_requirement(art, catalog))
    out.extend(_unclear_actor(art, catalog))
    out.extend(_ears_pattern(art, catalog))
    out.extend(_story_no_benefit(art, catalog))
    out.extend(_spec_story_compound(art, catalog))
    out.extend(_spec_story_vague_actor(art, catalog))
    out.extend(_spec_story_technical_actor(art, catalog))
    out.extend(_spec_nfr_threshold_no_bound_direction(art, catalog))
    out.extend(_spec_us_vague_benefit(art, catalog))
    out.extend(_unbounded_scope(art, catalog))
    out.extend(_req_duplicate_id(art, catalog))
    out.extend(_weak_directive(art, catalog))
    out.extend(_pronoun_antecedent(art, catalog))
    out.extend(_future_tense_req(art, catalog))
    out.extend(_req_section_prose_only(art, catalog))
    out.extend(_req_no_id(art, catalog))
    out.extend(_spec_missing_out_of_scope(art, catalog))
    out.extend(_spec_ac_vague_outcome(art, catalog))
    out.extend(_spec_fr_no_story(art, catalog))
    out.extend(_spec_ac_no_fr_link(art, catalog))
    out.extend(_xref_fr_no_ac(art, catalog))
    out.extend(_spec_us_no_ac(art, catalog))
    out.extend(_spec_qvscribe_and_or(art, catalog))
    out.extend(_spec_maqa_ac_conditional(art, catalog))
    out.extend(_spec_gherkin_missing_given(art, catalog))
    out.extend(_spec_gherkin_multiple_when(art, catalog))
    out.extend(_spec_gherkin_ui_coupled(art, catalog))
    out.extend(_spec_gherkin_scenario_outline_no_examples(art, catalog))
    out.extend(_spec_gherkin_no_then(art, catalog))
    out.extend(_spec_gherkin_duplicate_scenario(art, catalog))
    out.extend(_spec_gherkin_scenario_unnamed(art, catalog))
    out.extend(_spec_gherkin_no_error_scenario(art, catalog))
    out.extend(_spec_gherkin_background_misused(art, catalog))
    out.extend(_spec_maqa_missing_priority(art, catalog))
    out.extend(_spec_missing_glossary(art, catalog))
    out.extend(_spec_nfr_no_unit(art, catalog))
    out.extend(_spec_nfr_no_load_context(art, catalog))
    out.extend(_spec_qvscribe_shall_be_able_to(art, catalog))
    out.extend(_spec_qvscribe_capability_hedge(art, catalog))
    out.extend(_spec_qvscribe_temporal_unbounded(art, catalog))
    out.extend(_spec_missing_motivation(art, catalog))
    out.extend(_spec_qvscribe_vague_quantifier(art, catalog))
    out.extend(_spec_qvscribe_weakened_except(art, catalog))
    out.extend(_spec_ears_trigger_inversion(art, catalog))
    out.extend(_spec_qvscribe_biconditional(art, catalog))
    out.extend(_spec_qvscribe_absolute_term(art, catalog))
    out.extend(_spec_qvscribe_timebox_vague(art, catalog))
    out.extend(_spec_nfr_statistical_ambiguity(art, catalog))
    out.extend(_spec_missing_pii_handling(art, catalog))
    out.extend(_spec_ears_vague_trigger(art, catalog))
    out.extend(_spec_ears_while_event_trigger(art, catalog))
    out.extend(_spec_subjective_adjective(art, catalog))
    out.extend(_spec_missing_revision_history(art, catalog))
    out.extend(_spec_nfr_percent_context_missing(art, catalog))
    out.extend(_spec_missing_assumptions(art, catalog))
    out.extend(_spec_missing_stakeholder(art, catalog))
    out.extend(_spec_missing_acceptance_section(art, catalog))
    out.extend(_spec_missing_scope(art, catalog))
    out.extend(_spec_missing_interface_section(art, catalog))
    out.extend(_spec_reference_unresolved(art, catalog))
    out.extend(_spec_qvscribe_indirect_reference(art, catalog))
    out.extend(_spec_nfr_availability_unmeasured(art, catalog))
    out.extend(_spec_nfr_availability_section_missing(art, catalog))
    out.extend(_spec_nfr_recoverability_no_rto(art, catalog))
    out.extend(_spec_fr_compound(art, catalog))
    out.extend(_spec_req_too_long(art, catalog))
    out.extend(_spec_story_no_independent_test(art, catalog))
    out.extend(_spec_ui_missing_accessibility(art, catalog))
    out.extend(_spec_tbd_placeholder(art, catalog))
    out.extend(_spec_nfr_concurrency_unquantified(art, catalog))
    out.extend(_spec_nfr_scalability_no_metric(art, catalog))
    out.extend(_spec_nfr_storage_no_quota(art, catalog))
    out.extend(_spec_nfr_reliability_unmeasured(art, catalog))
    out.extend(_spec_nfr_maintainability_no_metric(art, catalog))
    out.extend(_spec_nfr_security_no_mechanism(art, catalog))
    out.extend(_spec_missing_error_codes(art, catalog))
    out.extend(_spec_missing_i18n_strategy(art, catalog))
    out.extend(_spec_missing_dependency_section(art, catalog))
    out.extend(_spec_nfr_compliance_no_standard(art, catalog))
    out.extend(_spec_qvscribe_nominalization(art, catalog))
    out.extend(_spec_req_weak_verb(art, catalog))
    out.extend(_spec_gherkin_given_active_action(art, catalog))
    out.extend(_spec_gherkin_then_multiple_assertions(art, catalog))
    out.extend(_spec_gherkin_then_imperative(art, catalog))
    out.extend(_spec_gherkin_then_without_when(art, catalog))
    out.extend(_spec_qvscribe_optional_feature(art, catalog))
    return out


def _plan_checks(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    out: list[Finding] = []

    clar_count = _count_real_clarification_markers(art.raw)
    if clar_count and (p := catalog.get("SPEC-UNRESOLVED-CLARIFICATION")):
        out.append(_from_pitfall(p, art.path, f"{clar_count} unresolved [NEEDS CLARIFICATION] marker(s)."))

    check_section = art.section("Constitution Check")
    if p := catalog.get("PLAN-CONSTITUTION-UNCHECKED"):
        if check_section is None:
            out.append(_from_pitfall(p, art.path, "No Constitution Check section."))
        elif "pass" not in check_section.body.lower():
            out.append(_from_pitfall(p, art.path, "Constitution Check is not marked as passing."))

    if check_section and (p := catalog.get("PLAN-UNJUSTIFIED-COMPLEXITY")):
        body = check_section.body.lower()
        # A real violation: an explicit FAIL, or "violation(s)" not negated by "no".
        has_violation = bool(re.search(r"\bfail\b", body)) or (
            re.search(r"\bviolation", body) is not None
            and re.search(r"\bno\s+violation", body) is None
        )
        ct = art.section("Complexity Tracking")
        ct_body = ct.body.lower() if ct else ""
        ct_justifies = ct is not None and len(ct.body.strip()) >= 15 and "no violation" not in ct_body
        if has_violation and not ct_justifies:
            out.append(
                _from_pitfall(p, art.path, "Constitution violation is not justified in Complexity Tracking.")
            )

    out.extend(_nfr_without_threshold(art, catalog))
    out.extend(_passive_voice(art, catalog))
    out.extend(_negative_requirement(art, catalog))
    out.extend(_unclear_actor(art, catalog))
    out.extend(_unbounded_scope(art, catalog))
    out.extend(_plan_missing_rollback(art, catalog))
    out.extend(_plan_no_testing_strategy(art, catalog))
    out.extend(_plan_missing_observability(art, catalog))
    out.extend(_plan_missing_security(art, catalog))
    out.extend(_plan_missing_capacity(art, catalog))
    out.extend(_plan_third_party_no_fallback(art, catalog))
    out.extend(_plan_missing_health_check(art, catalog))
    out.extend(_plan_missing_migration(art, catalog))
    out.extend(_plan_missing_runbook(art, catalog))
    out.extend(_plan_async_no_dlq(art, catalog))
    out.extend(_plan_no_idempotency(art, catalog))
    out.extend(_plan_missing_idempotency_strategy(art, catalog))
    out.extend(_plan_hardcoded_config(art, catalog))
    out.extend(_plan_no_feature_flag(art, catalog))
    out.extend(_plan_no_rate_limiting(art, catalog))
    out.extend(_plan_no_graceful_shutdown(art, catalog))
    out.extend(_plan_no_backup_strategy(art, catalog))
    out.extend(_plan_missing_data_backup_verify(art, catalog))
    out.extend(_plan_no_data_retention(art, catalog))
    out.extend(_plan_missing_dr_strategy(art, catalog))
    out.extend(_plan_auth_without_authz(art, catalog))
    out.extend(_plan_no_caching_strategy(art, catalog))
    out.extend(_plan_missing_api_versioning(art, catalog))
    out.extend(_plan_missing_slo(art, catalog))
    out.extend(_plan_no_secrets_management(art, catalog))
    out.extend(_plan_no_input_validation(art, catalog))
    out.extend(_plan_container_no_resource_limits(art, catalog))
    out.extend(_plan_no_multi_replica(art, catalog))
    out.extend(_plan_db_no_connection_pooling(art, catalog))
    out.extend(_plan_missing_audit_log(art, catalog))
    out.extend(_plan_no_pagination(art, catalog))
    out.extend(_plan_missing_cors_policy(art, catalog))
    out.extend(_plan_no_content_security_policy(art, catalog))
    out.extend(_plan_no_csrf_protection(art, catalog))
    out.extend(_plan_no_output_sanitization(art, catalog))
    out.extend(_plan_missing_accessibility_testing(art, catalog))
    out.extend(_plan_missing_caching_strategy(art, catalog))
    out.extend(_plan_missing_file_upload_limits(art, catalog))
    out.extend(_plan_missing_search_index_strategy(art, catalog))
    out.extend(_plan_missing_cdn(art, catalog))
    out.extend(_plan_missing_distributed_tracing(art, catalog))
    out.extend(_plan_missing_api_gateway(art, catalog))
    out.extend(_plan_missing_load_test(art, catalog))
    out.extend(_plan_missing_encryption_at_rest(art, catalog))
    out.extend(_plan_missing_smoke_test(art, catalog))
    out.extend(_plan_missing_zero_downtime_deploy(art, catalog))
    out.extend(_plan_missing_dependency_vulnerability_scan(art, catalog))
    out.extend(_plan_missing_penetration_test(art, catalog))
    out.extend(_plan_no_tls_enforcement(art, catalog))
    out.extend(_plan_missing_circuit_breaker(art, catalog))
    out.extend(_plan_missing_api_documentation(art, catalog))
    out.extend(_plan_missing_api_changelog(art, catalog))
    out.extend(_plan_missing_webhook_reliability(art, catalog))
    out.extend(_plan_no_event_schema(art, catalog))
    out.extend(_plan_no_multi_tenant_isolation(art, catalog))
    out.extend(_plan_missing_container_registry(art, catalog))
    out.extend(_plan_missing_email_delivery_strategy(art, catalog))
    out.extend(_plan_missing_secret_rotation(art, catalog))
    out.extend(_plan_no_structured_logging(art, catalog))
    out.extend(_spec_nfr_no_unit(art, catalog))
    out.extend(_spec_nfr_no_load_context(art, catalog))
    return out


def _tasks_checks(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    out: list[Finding] = []
    lines = art.raw.splitlines()

    # Malformed task lines: checkbox bullets without a T### id.
    if p := catalog.get("TASKS-MALFORMED"):
        bad = [
            (i, ln) for i, ln in enumerate(lines, start=1)
            if _TASK_LINE_RE.match(ln) and not _TASK_ID_RE.search(ln)
        ]
        if bad:
            out.append(
                _from_pitfall(
                    p, art.path,
                    f"{len(bad)} task line(s) missing a T### id or malformed.",
                    line=bad[0][0],
                )
            )

    # Tests-first: an "Implementation for User Story" section with no preceding
    # "Tests for User Story" section anywhere.
    if p := catalog.get("TASKS-TESTS-NOT-FIRST"):
        titles = [s.title.lower() for s in art.sections]
        has_impl = any("implementation for user story" in t for t in titles)
        has_tests = any("tests for user story" in t for t in titles)
        if has_impl and not has_tests:
            out.append(_from_pitfall(p, art.path, "Implementation tasks with no test tasks (Test-First)."))

    out.extend(_tasks_untraced_task(art, catalog))
    out.extend(_tasks_no_estimate(art, catalog))
    out.extend(_tasks_no_phase_dependency(art, catalog))
    out.extend(_tasks_missing_testing_task(art, catalog))
    out.extend(_tasks_missing_deployment_task(art, catalog))
    out.extend(_tasks_dangling_dependency(art, catalog))
    out.extend(_tasks_story_phase_no_label(art, catalog))
    out.extend(_tasks_parallel_same_file(art, catalog))
    return out


def _constitution_checks(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    # Placeholders handled by lexical layer (CONST-PLACEHOLDER/CONST-UNVERSIONED patterns).
    return []


# PK vocabulary: any of these words/phrases in an entity body indicate a primary key.
_DATA_MODEL_PK_VOCAB_RE = re.compile(
    r"""
    \b(?:
        primary[_\s]key
        | surrogate[_\s]key
        | unique[_\s]identifier
        | \bPK\b
        | \buuid\b
        | \bUUID\b
        | \bid\b
        | \bID\b
    )\b
    """,
    re.VERBOSE | re.IGNORECASE,
)


def _data_model_entity_no_pk(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    p = catalog.get("DATA-MODEL-ENTITY-NO-PK")
    if not p or art.type != ArtifactType.DATA_MODEL:
        return []

    entities = _entities(art)
    if not entities:
        return []

    # Map each entity name to its section body for PK scan.
    entity_sections = {
        s.title.strip(): s
        for s in art.sections
        if s.level >= 3 and s.title.strip().lower() not in _STRUCTURAL_HEADINGS
    }

    missing: list[str] = []
    for name in entities:
        sec = entity_sections.get(name)
        if sec is None:
            continue
        body = sec.body
        if not _DATA_MODEL_PK_VOCAB_RE.search(body):
            missing.append(name)

    if not missing:
        return []

    examples = ", ".join(f"'{n}'" for n in missing[:3])
    suffix = f" (and {len(missing) - 3} more)" if len(missing) > 3 else ""
    return [
        _from_pitfall(
            p, art.path,
            f"Data-model entity/entities with no primary-key or unique-identifier field: {examples}{suffix}.",
        )
    ]


_DATA_MODEL_TIMESTAMP_VOCAB_RE = re.compile(
    r"""
    \b(?:
        created_at | updated_at | created_on | updated_on
        | modified_at | modified_on | date_created | date_modified
        | inserted_at | last_modified | last_updated
        | creation_date | modification_date | audit_date | record_date | recorded_at
        | createdAt | updatedAt | modifiedAt
    )\b
    """,
    re.VERBOSE | re.IGNORECASE,
)


def _data_model_entity_no_timestamps(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    p = catalog.get("DATA-MODEL-ENTITY-NO-TIMESTAMPS")
    if not p or art.type != ArtifactType.DATA_MODEL:
        return []

    entities = _entities(art)
    if not entities:
        return []

    entity_sections = {
        s.title.strip(): s
        for s in art.sections
        if s.level >= 3 and s.title.strip().lower() not in _STRUCTURAL_HEADINGS
    }

    missing: list[str] = []
    for name in entities:
        sec = entity_sections.get(name)
        if sec is None:
            continue
        body = sec.body
        if not _DATA_MODEL_TIMESTAMP_VOCAB_RE.search(body):
            missing.append(name)

    if not missing:
        return []

    examples = ", ".join(f"'{n}'" for n in missing[:3])
    suffix = f" (and {len(missing) - 3} more)" if len(missing) > 3 else ""
    return [
        _from_pitfall(
            p, art.path,
            f"Data-model entity/entities with no audit-timestamp field (created_at/updated_at): {examples}{suffix}.",
        )
    ]


_DATA_MODEL_FK_TRIGGER_RE = re.compile(
    r"""
    \b(?:
        FK
        | foreign[_\s]key
        | \breferences\b
        | [a-z]\w+_id          # e.g. user_id, order_id (bare 'id' excluded by prefix)
    )\b
    """,
    re.VERBOSE | re.IGNORECASE,
)

_DATA_MODEL_INDEX_VOCAB_RE = re.compile(
    r"""
    \b(?:
        index(?:es)?
        | idx_\w+
        | unique\s+index
        | composite\s+index
        | b-?tree
        | hash\s+index
        | \bgin\b
        | \bgist\b
        | indexed(?:\s+on)?
        | create\s+index
        | clustered
        | covering\s+index
        | non-?clustered
        | db_index
    )\b
    """,
    re.VERBOSE | re.IGNORECASE,
)


def _entity_full_text(art: Artifact, entity_name: str) -> str:
    """Collect body of the named entity AND all its child sub-sections."""
    texts: list[str] = []
    entity_level = 0
    in_entity = False
    for sec in art.sections:
        if not in_entity:
            if sec.title.strip() == entity_name and sec.level >= 3:
                in_entity = True
                entity_level = sec.level
                texts.append(sec.body)
        else:
            if sec.level <= entity_level:
                break  # past the entity
            texts.append(sec.body)
    return "\n".join(texts)


def _data_model_entity_no_index(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    p = catalog.get("DATA-MODEL-ENTITY-NO-INDEX")
    if not p or art.type != ArtifactType.DATA_MODEL:
        return []

    entities = _entities(art)
    if not entities:
        return []

    missing: list[str] = []
    for name in entities:
        full_text = _entity_full_text(art, name)
        # Only flag entities that actually have FK fields.
        if not _DATA_MODEL_FK_TRIGGER_RE.search(full_text):
            continue
        if not _DATA_MODEL_INDEX_VOCAB_RE.search(full_text):
            missing.append(name)

    if not missing:
        return []

    examples = ", ".join(f"'{n}'" for n in missing[:3])
    suffix = f" (and {len(missing) - 3} more)" if len(missing) > 3 else ""
    return [
        _from_pitfall(
            p, art.path,
            f"Data-model entity/entities with foreign-key fields but no index declaration: {examples}{suffix}.",
        )
    ]


_DATA_MODEL_RELATIONSHIP_TRIGGER_RE = re.compile(
    r"""
    \b(?:
        foreign[_\s]key
        | \breferences\b
        | belongs[_\s]to
        | has[_\s]many
        | has[_\s]one
        | one-to-
        | many-to-
        | [a-z]\w+_id          # e.g. user_id, order_id (bare 'id' excluded by prefix)
    )\b
    """,
    re.VERBOSE | re.IGNORECASE,
)

_DATA_MODEL_CARDINALITY_RE = re.compile(
    r"""
    (?:
        \b(?:
            one-to-one
            | one-to-many
            | many-to-many
            | many-to-one
            | cardinality
            | multiplicity
        )\b
        | \b(?:1\s*:\s*1|1\s*:\s*[Nn]|[Nn]\s*:\s*[Mm]|[Nn]\s*:\s*1)\b
        | 1:\*
        | 0\s*\.\.[0-9*]
        | [0-9]\s*\.\.[0-9*]
    )
    """,
    re.VERBOSE | re.IGNORECASE,
)


def _data_model_no_cardinality(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    p = catalog.get("DATA-MODEL-NO-CARDINALITY")
    if not p or art.type != ArtifactType.DATA_MODEL:
        return []

    # Guard: ≥2 entity headings (level-3+, not structural sub-headings).
    entities = _entities(art)
    if len(entities) < 2:
        return []

    lines = art.raw.splitlines()
    fence_mask = _fence_mask(lines)

    # Silence: if cardinality notation appears anywhere in non-fenced text, skip.
    for i, line in enumerate(lines):
        if fence_mask[i]:
            continue
        if _DATA_MODEL_CARDINALITY_RE.search(line):
            return []

    # Trigger: find first non-fenced non-heading line with relationship vocabulary.
    for i, line in enumerate(lines):
        if fence_mask[i]:
            continue
        if line.lstrip().startswith("#"):
            continue
        if _DATA_MODEL_RELATIONSHIP_TRIGGER_RE.search(line):
            return [
                _from_pitfall(
                    p, art.path,
                    "Data model describes entity relationships (FK/references/belongs-to/has-many/"
                    "_id fields) but contains no cardinality declarations (1:1, 1:N, N:M, "
                    "one-to-many, etc.).",
                    line=i + 1,
                )
            ]
    return []


_SOFT_DELETE_ENTITY_TRIGGER_RE = re.compile(
    r"""
    \b(?:
        user
        | account
        | profile
        | order
        | post
        | message
        | comment
        | item
        | product
        | invoice
        | transaction
        | record
        | content
        | event
        | notification
    )\b
    """,
    re.VERBOSE | re.IGNORECASE,
)

_SOFT_DELETE_SILENCE_RE = re.compile(
    r"""
    \b(?:
        deleted_at
        | is_deleted
        | soft.?delete
        | archived_at
        | logical.?delete
        | tombstone
        | deleted
        | archived
    )\b
    """,
    re.VERBOSE | re.IGNORECASE,
)


def _data_model_missing_soft_delete(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    p = catalog.get("DATA-MODEL-MISSING-SOFT-DELETE")
    if not p or art.type != ArtifactType.DATA_MODEL:
        return []

    entities = _entities(art)
    if len(entities) < 2:
        return []

    lines = art.raw.splitlines()
    fence_mask = _fence_mask(lines)

    for i, line in enumerate(lines):
        if fence_mask[i]:
            continue
        if _SOFT_DELETE_SILENCE_RE.search(line):
            return []

    triggered: list[str] = [
        name for name in entities
        if _SOFT_DELETE_ENTITY_TRIGGER_RE.search(name)
    ]
    if not triggered:
        return []

    examples = ", ".join(f"'{n}'" for n in triggered[:3])
    suffix = f" (and {len(triggered) - 3} more)" if len(triggered) > 3 else ""
    return [
        _from_pitfall(
            p, art.path,
            f"Data model contains user-visible/transactional entity/entities with no soft-delete "
            f"strategy anywhere in the document: {examples}{suffix}.",
        )
    ]


_DATA_MODEL_ENUM_TYPE_RE = re.compile(r"\benum\b", re.IGNORECASE)
_DATA_MODEL_ENUM_VALUES_RE = re.compile(r"[/,(]")
_DATA_MODEL_TABLE_SEPARATOR_RE = re.compile(r"^\s*\|[\s\-:|]+\|\s*$")


def _data_model_enum_no_values(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """DATA-MODEL-ENUM-NO-VALUES: enum-typed field with no allowed values (ISO 29148 §5.2.5).

    Scans every non-fenced pipe-delimited table row in the data-model artifact.
    Fires when any cell matches \\benum\\b (case-insensitive) and neither that cell
    nor the last cell in the row contains a value-separator ('/', ',', or '(').
    One finding per offending row.
    """
    p = catalog.get("DATA-MODEL-ENUM-NO-VALUES")
    if p is None or art.type != ArtifactType.DATA_MODEL:
        return []

    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    out: list[Finding] = []

    for i, (ln, in_fence) in enumerate(zip(lines, fenced)):
        if in_fence:
            continue
        stripped = ln.strip()
        # Must be a pipe-delimited table row
        if not (stripped.startswith("|") and stripped.endswith("|")):
            continue
        # Skip separator rows (cells composed only of -, :, whitespace)
        if _DATA_MODEL_TABLE_SEPARATOR_RE.match(stripped):
            continue
        cells = [c.strip() for c in stripped.split("|")[1:-1]]
        if len(cells) < 2:
            continue
        # Skip header-like rows where all cells are title-case / no enum word
        enum_cell_idx: int | None = None
        for idx, cell in enumerate(cells):
            if _DATA_MODEL_ENUM_TYPE_RE.search(cell):
                enum_cell_idx = idx
                break
        if enum_cell_idx is None:
            continue
        enum_cell = cells[enum_cell_idx]
        last_cell = cells[-1]
        # Silence: enum cell or last (notes) cell already contains value separators
        if _DATA_MODEL_ENUM_VALUES_RE.search(enum_cell) or _DATA_MODEL_ENUM_VALUES_RE.search(last_cell):
            continue
        field_name = cells[0] if cells else "unknown"
        out.append(_from_pitfall(
            p, art.path,
            f"Enum-typed field '{field_name}' has no allowed values listed; "
            "add '/' or ',' separated values in the Type or Notes column.",
            line=i + 1,
        ))

    return out


_DATA_MODEL_FK_FIELD_TRIGGER_RE = re.compile(
    r"""
    \b(?:
        FK
        | foreign[_\s]key
        | \breferences\b
        | [a-z]\w+_id          # e.g. user_id, order_id (bare 'id' excluded by prefix)
    )\b
    """,
    re.VERBOSE | re.IGNORECASE,
)

_DATA_MODEL_FK_CONSTRAINT_SILENCE_RE = re.compile(
    r"""
    \b(?:
        foreign[_\s]key
        | \breferences\b
        | on[_\s]delete
        | on[_\s]update
        | cascade
        | restrict
        | set[_\s]null
        | no[_\s]action
        | fk_\w+
        | constraint
    )\b
    """,
    re.VERBOSE | re.IGNORECASE,
)


def _data_model_no_fk_constraint(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    p = catalog.get("DATA-MODEL-NO-FK-CONSTRAINT")
    if not p or art.type != ArtifactType.DATA_MODEL:
        return []

    entities = _entities(art)
    if not entities:
        return []

    missing: list[str] = []
    for name in entities:
        full_text = _entity_full_text(art, name)
        if not _DATA_MODEL_FK_FIELD_TRIGGER_RE.search(full_text):
            continue
        if not _DATA_MODEL_FK_CONSTRAINT_SILENCE_RE.search(full_text):
            missing.append(name)

    if not missing:
        return []

    examples = ", ".join(f"'{n}'" for n in missing[:3])
    suffix = f" (and {len(missing) - 3} more)" if len(missing) > 3 else ""
    return [
        _from_pitfall(
            p, art.path,
            f"Data-model entity/entities with FK field(s) but no referential-integrity "
            f"constraint vocabulary (ON DELETE/CASCADE/RESTRICT/CONSTRAINT fk_): {examples}{suffix}.",
        )
    ]


_DATA_MODEL_UNIQUE_SENSITIVE_RE = re.compile(
    r"""
    \b(?:
        email
        | username
        | user_name
        | \bslug\b
        | \bsku\b
        | serial_number
        | serial_no
        | external_id
        | \bhandle\b
        | \blogin\b
        | phone_number
        | phone_no
    )\b
    """,
    re.VERBOSE | re.IGNORECASE,
)

_DATA_MODEL_UNIQUE_CONSTRAINT_RE = re.compile(
    r"""
    \b(?:
        unique
        | uniqueness
        | unique[_\s]key
        | uk_\w+
        | uc_\w+
    )\b
    """,
    re.VERBOSE | re.IGNORECASE,
)


def _data_model_missing_unique_constraint(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    p = catalog.get("DATA-MODEL-MISSING-UNIQUE-CONSTRAINT")
    if not p or art.type != ArtifactType.DATA_MODEL:
        return []

    entities = _entities(art)
    if not entities:
        return []

    missing: list[str] = []
    for name in entities:
        full_text = _entity_full_text(art, name)
        if not _DATA_MODEL_UNIQUE_SENSITIVE_RE.search(full_text):
            continue
        if not _DATA_MODEL_UNIQUE_CONSTRAINT_RE.search(full_text):
            missing.append(name)

    if not missing:
        return []

    examples = ", ".join(f"'{n}'" for n in missing[:3])
    suffix = f" (and {len(missing) - 3} more)" if len(missing) > 3 else ""
    return [
        _from_pitfall(
            p, art.path,
            f"Data-model entity/entities with uniqueness-sensitive fields (email/username/slug/sku/…) "
            f"but no unique-constraint annotation: {examples}{suffix}.",
        )
    ]


_DATA_MODEL_TABLE_ROW_RE = re.compile(r"^\s*\|.+\|\s*$")

_DATA_MODEL_TYPE_VOCAB_RE = re.compile(
    r"""
    \b(?:
        varchar
        | string
        | text
        | integer
        | \bint\b
        | bigint
        | smallint
        | float
        | double
        | decimal
        | numeric
        | boolean
        | \bbool\b
        | uuid
        | date
        | datetime
        | timestamptz
        | timestamp
        | jsonb
        | json
        | bytes
        | blob
        | enum
        | array
        | bigserial
        | serial
    )\b
    """,
    re.VERBOSE | re.IGNORECASE,
)


def _data_model_missing_field_types(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    p = catalog.get("DATA-MODEL-MISSING-FIELD-TYPES")
    if p is None or art.type != ArtifactType.DATA_MODEL:
        return []

    entities = _entities(art)
    if not entities:
        return []

    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)

    def _entity_table_rows(entity_name: str) -> list[str]:
        """Collect non-fenced, non-separator table rows from the named entity body."""
        rows: list[str] = []
        entity_level = 0
        in_entity = False
        for i, line in enumerate(lines):
            sec_match = re.match(r"^(#{1,6})\s+(.*)", line)
            if sec_match:
                level = len(sec_match.group(1))
                title = sec_match.group(2).strip()
                if not in_entity:
                    if title == entity_name and level >= 3:
                        in_entity = True
                        entity_level = level
                else:
                    if level <= entity_level:
                        break
                continue
            if not in_entity:
                continue
            if fenced[i]:
                continue
            stripped = line.strip()
            if not (stripped.startswith("|") and stripped.endswith("|")):
                continue
            if _DATA_MODEL_TABLE_SEPARATOR_RE.match(stripped):
                continue
            cells = [c.strip() for c in stripped.split("|")[1:-1]]
            if len(cells) < 2:
                continue
            rows.append(stripped)
        return rows

    missing: list[str] = []
    for name in entities:
        rows = _entity_table_rows(name)
        if not rows:
            continue
        has_type = any(_DATA_MODEL_TYPE_VOCAB_RE.search(row) for row in rows)
        if not has_type:
            missing.append(name)

    if not missing:
        return []

    examples = ", ".join(f"'{n}'" for n in missing[:3])
    suffix = f" (and {len(missing) - 3} more)" if len(missing) > 3 else ""
    return [
        _from_pitfall(
            p, art.path,
            f"Data-model entity/entities with attribute tables but no data type annotations: "
            f"{examples}{suffix}.",
        )
    ]


_DATA_MODEL_STATUS_COLUMN_RE = re.compile(
    r"""
    \b(?:
        status | state | workflow_state | order_state | approval_status
        | payment_status | request_status | task_status | job_status
        | submission_state | review_state | booking_status | ticket_status
        | shipment_status | delivery_status | account_status | user_status
        | document_state | transaction_status | claim_status | case_status
    )\b
    """,
    re.VERBOSE | re.IGNORECASE,
)

_DATA_MODEL_STATE_MACHINE_SILENCE_RE = re.compile(
    r"""
    \b(?:
        FSM | finite[\s_-]state[\s_-]machine | state[\s_-]machine
        | valid[\s_-]transitions? | allowed[\s_-]transitions? | can[\s_-]transition
        | state[\s_-]diagram | status[\s_-]flow | status[\s_-]lifecycle
        | order[\s_-]states | state[\s_-]chart | statechart
        | transition[\s_-]table | transition[\s_-]rule
        | enum[\s_-]values | allowed[\s_-]values | valid[\s_-]states
        | state[\s_-]transition | transition[\s_-]from | transition[\s_-]to
    )\b
    """,
    re.VERBOSE | re.IGNORECASE,
)


def _data_model_entity_missing_state_machine(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    p = catalog.get("DATA-MODEL-ENTITY-MISSING-STATE-MACHINE")
    if not p or art.type != ArtifactType.DATA_MODEL:
        return []

    entities = _entities(art)
    if not entities:
        return []

    missing: list[str] = []
    for name in entities:
        full_text = _entity_full_text(art, name)
        if not _DATA_MODEL_STATUS_COLUMN_RE.search(full_text):
            continue
        if not _DATA_MODEL_STATE_MACHINE_SILENCE_RE.search(full_text):
            missing.append(name)

    if not missing:
        return []

    examples = ", ".join(f"'{n}'" for n in missing[:3])
    suffix = f" (and {len(missing) - 3} more)" if len(missing) > 3 else ""
    return [
        _from_pitfall(
            p, art.path,
            f"Data-model entity/entities have a status/state column but no valid-transition "
            f"or FSM documentation: {examples}{suffix}.",
        )
    ]


_DATA_MODEL_QUERY_CRITICAL_FIELD_RE = re.compile(
    r"""
    \b(?:
        email
        | slug
        | username  |  user_name
        | phone  |  mobile  |  phone_number
        | status
        | created_at  |  updated_at  |  deleted_at
    )\b
    """,
    re.VERBOSE | re.IGNORECASE,
)


def _data_model_missing_indexes(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    p = catalog.get("DATA-MODEL-MISSING-INDEXES")
    if p is None or art.type != ArtifactType.DATA_MODEL:
        return []

    entities = _entities(art)
    if not entities:
        return []

    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)

    missing: list[str] = []
    for entity_name in entities:
        full_text = _entity_full_text(art, entity_name)
        if _DATA_MODEL_INDEX_VOCAB_RE.search(full_text):
            continue

        entity_level = 0
        in_entity = False
        has_critical_field = False
        for i, line in enumerate(lines):
            sec_match = re.match(r"^(#{1,6})\s+(.*)", line)
            if sec_match:
                level = len(sec_match.group(1))
                title = sec_match.group(2).strip()
                if not in_entity:
                    if title == entity_name and level >= 3:
                        in_entity = True
                        entity_level = level
                else:
                    if level <= entity_level:
                        break
                continue
            if not in_entity:
                continue
            if fenced[i]:
                continue
            stripped = line.strip()
            if not (stripped.startswith("|") and stripped.endswith("|")):
                continue
            if _DATA_MODEL_TABLE_SEPARATOR_RE.match(stripped):
                continue
            cells = [c.strip() for c in stripped.split("|")[1:-1]]
            if cells and _DATA_MODEL_QUERY_CRITICAL_FIELD_RE.search(cells[0]):
                has_critical_field = True
                break

        if has_critical_field:
            missing.append(entity_name)

    if not missing:
        return []

    examples = ", ".join(f"'{n}'" for n in missing[:3])
    suffix = f" (and {len(missing) - 3} more)" if len(missing) > 3 else ""
    return [
        _from_pitfall(
            p, art.path,
            f"Data-model entity/entities have query-critical fields "
            f"(email/slug/username/phone/status/created_at/updated_at) but no index "
            f"declaration: {examples}{suffix}.",
        )
    ]


_DATA_MODEL_SENSITIVE_FIELD_RE = re.compile(
    r"""
    \b(?:
        password | passwd | pwd
        | hashed_password | password_hash | password_digest
        | ssn | social_security | social_security_number
        | dob | date_of_birth | birth_date
        | credit_card | card_number | card_no
        | cvv | cvc | cvv2 | csc
        | national_id | passport_number | passport_no
        | tax_id | tax_number | ein
    )\b
    """,
    re.VERBOSE | re.IGNORECASE,
)

_DATA_MODEL_PROTECTION_VOCAB_RE = re.compile(
    r"""
    \b(?:
        encrypt\w* | hash\w* | bcrypt | argon\w* | pbkdf\w* | scrypt
        | sha-?256 | sha-?512 | hmac | tokeniz\w*
        | mask\w* | redact\w* | pseudonym | obfuscat\w*
        | pii | gdpr | ccpa | sensitive | protected
    )\b
    | never\s+stored
    | not\s+stored
    """,
    re.VERBOSE | re.IGNORECASE,
)


def _data_model_sensitive_field_no_protection(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    p = catalog.get("DATA-MODEL-SENSITIVE-FIELD-NO-PROTECTION")
    if p is None or art.type != ArtifactType.DATA_MODEL:
        return []

    entities = _entities(art)
    if not entities:
        return []

    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)

    missing: list[str] = []
    for entity_name in entities:
        full_text = _entity_full_text(art, entity_name)
        if _DATA_MODEL_PROTECTION_VOCAB_RE.search(full_text):
            continue

        entity_level = 0
        in_entity = False
        has_sensitive_field = False
        for i, line in enumerate(lines):
            sec_match = re.match(r"^(#{1,6})\s+(.*?)\s*#*\s*$", line)
            if sec_match:
                level = len(sec_match.group(1))
                title = sec_match.group(2).strip()
                if not in_entity:
                    if title == entity_name and level >= 3:
                        in_entity = True
                        entity_level = level
                else:
                    if level <= entity_level:
                        break
                continue
            if not in_entity:
                continue
            if fenced[i]:
                continue
            stripped = line.strip()
            if not (stripped.startswith("|") and stripped.endswith("|")):
                continue
            if _DATA_MODEL_TABLE_SEPARATOR_RE.match(stripped):
                continue
            cells = [c.strip() for c in stripped.split("|")[1:-1]]
            if cells and _DATA_MODEL_SENSITIVE_FIELD_RE.search(cells[0]):
                has_sensitive_field = True
                break

        if has_sensitive_field:
            missing.append(entity_name)

    if not missing:
        return []

    examples = ", ".join(f"'{n}'" for n in missing[:3])
    suffix = f" (and {len(missing) - 3} more)" if len(missing) > 3 else ""
    return [
        _from_pitfall(
            p, art.path,
            f"Data-model entity/entities have sensitive/credential fields "
            f"(password/ssn/credit_card/dob/national_id) with no protection annotation "
            f"(encrypt/hash/mask/PII): {examples}{suffix}.",
        )
    ]


_DATA_MODEL_RELATIONSHIP_SECTION_RE = re.compile(
    r"""
    (?:
        relationships?                      # Relationships / Relationship
        | associations?                     # Associations / Association
        | entity[\s\-]?relationships?       # Entity-Relationship / Entity Relationship
        | ER\s+diagram s?                   # ER diagram
        | relational\s+model                # Relational Model
        | entity\s+relations?               # Entity Relations
        | data\s+relations?                 # Data Relations
    )
    """,
    re.VERBOSE | re.IGNORECASE,
)


def _data_model_missing_relationship_section(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    p = catalog.get("DATA-MODEL-MISSING-RELATIONSHIP-SECTION")
    if p is None or art.type != ArtifactType.DATA_MODEL:
        return []

    entities = _entities(art)
    if len(entities) < 3:
        return []

    for s in art.sections:
        if _DATA_MODEL_RELATIONSHIP_SECTION_RE.search(s.title):
            return []

    return [
        _from_pitfall(
            p,
            art.path,
            "DATA-MODEL-MISSING-RELATIONSHIP-SECTION: data model has 3+ entities but no "
            "section describing entity relationships (ER diagram, Relationships, "
            "Relational Model); add a Relationships section to document FK semantics, "
            "cardinality, and join paths (ISO 29148 §5.2.3, Chen ER notation, Crow's Foot).",
            line=1,
        )
    ]


_AUDIT_TABLE_NAME_RE = re.compile(
    r"""(?:
        \baudit[_\s]?log\b
        | \baudit[_\s]?event\b
        | \baudit[_\s]?trail\b
        | \bchange[_\s]?log\b
        | \bchange[_\s]?history\b
        | \bactivity[_\s]?log\b
        | \bevent[_\s]?log\b
        | \bmutation[_\s]?log\b
        | \bhistory[_\s]?log\b
        | \baudit[_\s]?record\b
        | \bchange[_\s]?event\b
        | \baudit\b
    )""",
    re.IGNORECASE | re.VERBOSE,
)


def _data_model_missing_audit_table(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """Data model with 3+ entities but no dedicated audit/changelog entity.

    Guard: data-model artifact, ≥3 entities (level-3+ headings, non-structural).
    Trigger: no entity name contains audit-log/changelog/activity-log vocabulary.
    One aggregate finding at line 1.
    Sources: GDPR Art.30; SOC 2 CC7.2; ISO 27001 A.12.4.3; CQRS event-sourcing.
    """
    p = catalog.get("DATA-MODEL-MISSING-AUDIT-TABLE")
    if p is None or art.type != ArtifactType.DATA_MODEL:
        return []

    entities = _entities(art)
    if len(entities) < 3:
        return []

    for name in entities:
        if _AUDIT_TABLE_NAME_RE.search(name):
            return []

    return [
        _from_pitfall(
            p,
            art.path,
            "DATA-MODEL-MISSING-AUDIT-TABLE: data model has 3+ entities but no dedicated "
            "audit/changelog entity (AuditLog, ChangeLog, ActivityLog, EventLog). "
            "Per-row timestamps don't capture who changed what or previous values — "
            "add an AuditLog entity with entity_type, entity_id, action, actor_id, "
            "old_value, new_value, created_at "
            "(GDPR Art.30; SOC 2 CC7.2; ISO 27001 A.12.4.3).",
            line=1,
        )
    ]


def _data_model_checks(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    out: list[Finding] = []
    out.extend(_data_model_entity_no_pk(art, catalog))
    out.extend(_data_model_entity_no_timestamps(art, catalog))
    out.extend(_data_model_entity_no_index(art, catalog))
    out.extend(_data_model_no_cardinality(art, catalog))
    out.extend(_data_model_missing_soft_delete(art, catalog))
    out.extend(_data_model_no_fk_constraint(art, catalog))
    out.extend(_data_model_enum_no_values(art, catalog))
    out.extend(_data_model_missing_unique_constraint(art, catalog))
    out.extend(_data_model_missing_field_types(art, catalog))
    out.extend(_data_model_entity_missing_state_machine(art, catalog))
    out.extend(_data_model_missing_indexes(art, catalog))
    out.extend(_data_model_sensitive_field_no_protection(art, catalog))
    out.extend(_data_model_missing_relationship_section(art, catalog))
    out.extend(_data_model_missing_audit_table(art, catalog))
    return out


_DECISION_LINE_RE = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*|__)?Decision(?:\*\*|__)?\s*:", re.IGNORECASE)
_RATIONALE_RE = re.compile(r"\bRationale\b", re.IGNORECASE)
_ALTERNATIVES_RE = re.compile(r"\bAlternatives?(?:\s+considered)?\b", re.IGNORECASE)


def _plan_research_decision_no_rationale(
    art: Artifact, catalog: dict[str, Pitfall]
) -> list[Finding]:
    """research.md Decision lacking Rationale / Alternatives (PLAN-RESEARCH-DECISION-NO-RATIONALE)."""
    p = catalog.get("PLAN-RESEARCH-DECISION-NO-RATIONALE")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fenced = _fence_mask(lines)
    starts = [i for i, ln in enumerate(lines) if not fenced[i] and _DECISION_LINE_RE.match(ln)]
    out: list[Finding] = []
    for n, i in enumerate(starts):
        end = len(lines)
        if n + 1 < len(starts):
            end = starts[n + 1]
        for j in range(i + 1, end):
            if not fenced[j] and re.match(r"^#{1,6}\s", lines[j]):
                end = j
                break
        block = "\n".join(lines[i:end])
        missing = []
        if not _RATIONALE_RE.search(block):
            missing.append("Rationale")
        if not _ALTERNATIVES_RE.search(block):
            missing.append("Alternatives considered")
        if missing:
            out.append(
                _from_pitfall(
                    p,
                    art.path,
                    f"Decision is missing {' and '.join(missing)}.",
                    line=i + 1,
                )
            )
    return out


def _research_checks(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    return _plan_research_decision_no_rationale(art, catalog)


_OAS_MARKER_RE = re.compile(r"\b(?:openapi|swagger)\s*[:=]", re.IGNORECASE)
_RESPONSES_KEY_RE = re.compile(r"^\s*['\"]?responses['\"]?\s*:", re.IGNORECASE)
_STATUS_KEY_RE = re.compile(r"^\s*['\"]?([1-5]\d\d|[1-5]XX|default)['\"]?\s*:", re.IGNORECASE)


def _contract_no_error_response(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    """OpenAPI contract with only success responses (CONTRACT-NO-ERROR-RESPONSE).

    Guard: non-fenced OpenAPI/Swagger marker and a 'responses:' key. One aggregate finding
    at the first 'responses:' line when status keys exist but none is 4xx/5xx/default.
    """
    p = catalog.get("CONTRACT-NO-ERROR-RESPONSE")
    if p is None or not p.applies_to(art.type):
        return []
    lines = art.raw.splitlines()
    fence = _fence_mask(lines)
    live = [(i, ln) for i, ln in enumerate(lines) if not fence[i]]
    if not any(_OAS_MARKER_RE.search(ln) for _, ln in live):
        return []
    first = next((i for i, ln in live if _RESPONSES_KEY_RE.match(ln)), None)
    if first is None:
        return []
    codes = [m.group(1).upper() for _, ln in live if (m := _STATUS_KEY_RE.match(ln))]
    if not codes or any(c[0] in "45" or c == "DEFAULT" for c in codes):
        return []
    return [
        _from_pitfall(
            p,
            art.path,
            "OpenAPI contract defines only success responses; add a 4xx/5xx or 'default'"
            " response so error behaviour is specified.",
            line=first + 1,
        )
    ]


def _contract_checks(art: Artifact, catalog: dict[str, Pitfall]) -> list[Finding]:
    return _contract_no_error_response(art, catalog)


_STRUCTURAL_CHECKS = {
    ArtifactType.SPEC: _spec_checks,
    ArtifactType.PLAN: _plan_checks,
    ArtifactType.TASKS: _tasks_checks,
    ArtifactType.CONSTITUTION: _constitution_checks,
    ArtifactType.DATA_MODEL: _data_model_checks,
    ArtifactType.RESEARCH: _research_checks,
    ArtifactType.CONTRACT: _contract_checks,
}


# Headings in constitution.md that are structural (not principle names).
_GENERIC_CONSTITUTION_HEADINGS: frozenset[str] = frozenset({
    "governance", "overview", "core principles", "introduction",
    "summary", "preamble", "history", "amendments", "ratification",
})

# Placeholder principle names left from the constitution template.
_PRINCIPLE_PLACEHOLDER_RE = re.compile(r"\[PRINCIPLE_\d", re.IGNORECASE)


def _constitution_principles(constitution: Artifact) -> list[str]:
    """Extract authored (non-placeholder) principle names from constitution.md headings."""
    names: list[str] = []
    for s in constitution.sections:
        if s.level not in (2, 3):
            continue
        name = s.title.strip()
        if not name:
            continue
        if name.lower() in _GENERIC_CONSTITUTION_HEADINGS:
            continue
        if _PRINCIPLE_PLACEHOLDER_RE.search(name):
            continue
        names.append(name)
    return names


# --------------------------------------------------------------------------- cross-artifact

def _cross_artifact(artifacts: list[Artifact], catalog: dict[str, Pitfall]) -> list[Finding]:
    out: list[Finding] = []
    by_feature: dict[str | None, list[Artifact]] = {}
    for a in artifacts:
        by_feature.setdefault(a.feature_id, []).append(a)

    # Constitution lives at repo root (feature_id=None); gather its principles once.
    constitution_global = _first(by_feature.get(None, []), ArtifactType.CONSTITUTION)
    global_principles = _constitution_principles(constitution_global) if constitution_global else []

    for feature, arts in by_feature.items():
        if feature is None:
            continue
        spec = _first(arts, ArtifactType.SPEC)
        tasks = _first(arts, ArtifactType.TASKS)
        data_model = _first(arts, ArtifactType.DATA_MODEL)
        contracts = [a for a in arts if a.type == ArtifactType.CONTRACT]
        plan = _first(arts, ArtifactType.PLAN)

        # Constitution crosscheck: plan's Constitution Check section must reference
        # at least one actual principle name from constitution.md.
        # Runs even without tasks.md (it's a plan-only check).
        if global_principles and plan and (p := catalog.get("SPECKIT-CONSTITUTION-CROSSCHECK")):
            check_section = plan.section("Constitution Check")
            if check_section and check_section.body.strip():
                body_lower = check_section.body.lower()
                matched = any(principle.lower() in body_lower for principle in global_principles)
                if not matched:
                    out.append(
                        _from_pitfall(
                            p, plan.path,
                            "Constitution Check does not reference any principle names from constitution.md.",
                        )
                    )

        if tasks is None:
            continue
        tasks_text = tasks.raw.lower()

        # Story → task.
        if spec and (p := catalog.get("XREF-STORY-NO-TASK")):
            story_nums = {m.group(1) for m in _US_HEADING_RE.finditer(spec.raw)}
            tagged = {m.group(0).lower() for m in _US_TAG_RE.finditer(tasks.raw)}
            for n in sorted(story_nums):
                if f"[us{n}]" not in tagged:
                    out.append(_from_pitfall(p, tasks.path, f"User Story {n} has no implementing task."))

        # Dangling req refs: task references an ID not defined in spec.md.
        if spec and (p := catalog.get("XREF-DANGLING-REQ-REF")):
            # Collect IDs defined in spec.md (skip fenced blocks)
            spec_lines = spec.raw.splitlines()
            spec_fenced = _fence_mask(spec_lines)
            spec_ids: set[str] = set()
            for ln, in_fence in zip(spec_lines, spec_fenced):
                if not in_fence:
                    for m in _REQ_ID_RE.finditer(ln):
                        spec_ids.add(m.group(1).upper())
            # Story headings "User Story N" normalise to US-N
            for m in _US_HEADING_RE.finditer(spec.raw):
                spec_ids.add(f"US-{m.group(1)}")
            # Guard: if spec defines no formal IDs, skip
            if spec_ids:
                task_lines = tasks.raw.splitlines()
                task_fenced = _fence_mask(task_lines)
                for ln, in_fence in zip(task_lines, task_fenced):
                    if in_fence or not _TASK_LINE_RE.match(ln):
                        continue
                    refs: set[str] = {m.group(1).upper() for m in _REQ_ID_RE.finditer(ln)}
                    refs |= {f"US-{m.group(1)}" for m in _US_TAG_NUM_RE.finditer(ln)}
                    dangling = sorted(refs - spec_ids)
                    if dangling:
                        examples = ", ".join(dangling[:3])
                        suffix = f" (+{len(dangling) - 3} more)" if len(dangling) > 3 else ""
                        out.append(_from_pitfall(
                            p, tasks.path,
                            f"Task references undefined requirement ID(s): {examples}{suffix}.",
                        ))

        # AC-NNN forward traceability: AC defined in spec but not referenced by any task.
        if spec and (p := catalog.get("XREF-AC-NO-TASK")):
            spec_lines = spec.raw.splitlines()
            spec_fenced = _fence_mask(spec_lines)
            spec_ac_ids: dict[str, int] = {}  # id → first line number (1-based)
            for lineno, (ln, in_fence) in enumerate(zip(spec_lines, spec_fenced), start=1):
                if not in_fence and not ln.lstrip().startswith("#"):
                    for m in _AC_ID_RE.finditer(ln):
                        ac_key = f"AC-{m.group(1)}"
                        if ac_key not in spec_ac_ids:
                            spec_ac_ids[ac_key] = lineno
            if spec_ac_ids:
                task_lines = tasks.raw.splitlines()
                task_fenced = _fence_mask(task_lines)
                referenced: set[str] = set()
                for ln, in_fence in zip(task_lines, task_fenced):
                    if not in_fence and _TASK_LINE_RE.match(ln):
                        for m in _AC_ID_RE.finditer(ln):
                            referenced.add(f"AC-{m.group(1)}")
                orphaned = sorted(
                    (ac for ac in spec_ac_ids if ac not in referenced),
                    key=lambda x: int(x.split("-")[1]),
                )
                if orphaned:
                    examples = ", ".join(orphaned[:3])
                    suffix = f" (+{len(orphaned) - 3} more)" if len(orphaned) > 3 else ""
                    out.append(_from_pitfall(
                        p, spec.path,
                        f"Acceptance-criteria ID(s) in spec.md have no task reference: {examples}{suffix}.",
                    ))

        # Entity → task.
        if data_model and (p := catalog.get("XREF-ENTITY-NO-TASK")):
            for entity in _entities(data_model):
                if not _entity_word_re(entity).search(tasks_text):
                    out.append(_from_pitfall(p, tasks.path, f"Entity '{entity}' is referenced by no task."))

        # Contract → contract test.
        if contracts and (p := catalog.get("XREF-CONTRACT-NO-TEST")):
            has_contract_test = "contract test" in tasks_text or "test_contract" in tasks_text
            if not has_contract_test:
                out.append(
                    _from_pitfall(p, tasks.path, f"{len(contracts)} contract(s) with no contract-test task.")
                )
    return out


def _first(arts: list[Artifact], atype: ArtifactType) -> Artifact | None:
    for a in arts:
        if a.type == atype:
            return a
    return None


# Structural sub-section titles that appear inside entity blocks but are not
# entity names themselves.  Treating these as entities produces bogus findings.
_STRUCTURAL_HEADINGS: frozenset[str] = frozenset({
    "attributes", "attribute",
    "fields", "field",
    "properties", "property",
    "validation rules", "validation rule", "validation",
    "state transitions", "state transition", "states", "state",
    "migrations", "migration",
    "relationships", "relationship",
    "indexes", "index", "indices",
    "constraints", "constraint",
    "notes", "note",
    "references", "reference",
    "examples", "example",
    "overview", "summary", "description",
    "schema", "schemas",
    "types", "type",
    "enums", "enum", "enumerations", "enumeration",
})

_ENTITY_WORD_RE_CACHE: dict[str, re.Pattern[str]] = {}


def _entity_word_re(entity: str) -> re.Pattern[str]:
    """Word-boundary pattern for *entity* (cached)."""
    key = entity.lower()
    if key not in _ENTITY_WORD_RE_CACHE:
        _ENTITY_WORD_RE_CACHE[key] = re.compile(
            r"(?<!\w)" + re.escape(key) + r"(?!\w)", re.IGNORECASE
        )
    return _ENTITY_WORD_RE_CACHE[key]


def _entities(data_model: Artifact) -> list[str]:
    """Entity names from data-model.md: level-3+ headings, skipping structural subsections."""
    names: list[str] = []
    for s in data_model.sections:
        if s.level >= 3 and s.title.strip():
            if s.title.strip().lower() not in _STRUCTURAL_HEADINGS:
                names.append(s.title.strip())
    return names
