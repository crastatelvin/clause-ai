"""Section-aware detection of missing contract protections.

A protection is present only when the document actually contains protective
language for it. Two failure modes are common in naive keyword detectors and
both are handled here:

* **A heading is not proof.** A "Limitation of Liability" section that says
  nothing about a cap does not satisfy the limitation-of-liability protection.
* **Negated language is not proof.** "The parties agree there is no limitation
  of liability or cap on damages" must not count as a cap, even though it
  contains both "liability" and "cap".

Proof is looked for inside a section span, so a body match that sits far from
the heading still counts as long as it is in the same section, and text that
falls outside every heading (a preamble) is still considered because a section
span cannot cover it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from ..models import MissingClause, Section
from .rulepack import CompiledProtection, RulePack

# Cues that a sentence is denying or carving out the protection rather than
# granting it. Matched against the sentence that contains the body proof.
NEGATION_CUES = re.compile(
    r"(?i)\b(?:"
    r"no|not|never|neither|nor|without|except|excluding|excluded|"
    r"other than|apart from|does not apply|shall not apply|will not apply"
    r")\b"
)

# A formula, not a noun phrase: language that states an actual limit. When a
# sentence contains one, negation words elsewhere in it ("in no event shall
# liability exceed X") do not deny the protection. A bare mention such as
# "no maximum liability was agreed" is deliberately not matched here.
AFFIRMATIVE_LANGUAGE = re.compile(
    r"(?i)(?:"
    r"\b(?:shall|will|must)\b[^.]{0,80}?\bexceed\b|"
    r"\b(?:is|are)\s+limited\s+to\b|"
    r"\blimited\s+to\b|"
    r"\bcapp?ed\s+(?:at|to)\b|"
    r"\bsubject\s+to\s+(?:a|the)\s+(?:cap|limit|maximum)\b|"
    r"\bmaximum\s+(?:aggregate\s+)?(?:liability|amount|damages)\s+(?:shall|will|is|are)\b"
    r")"
)

Status = Literal["present", "no_section", "no_body"]

SENTENCE_LIMIT = 400


@dataclass(frozen=True, slots=True)
class ProtectionStatus:
    """What the detector concluded about one protection."""

    protection_id: str
    status: Status
    section: str | None = None
    proof: str | None = None

    @property
    def present(self) -> bool:
        return self.status == "present"


def check_protection(
    text: str,
    sections: list[Section],
    protection: CompiledProtection,
) -> ProtectionStatus:
    """Decide whether ``protection`` is present in ``text``.

    ``present`` requires an affirmative body match inside a section span (or
    outside every span when the document has headings). A heading match alone is
    reported as ``no_body`` so the caller can explain *why* it is missing.
    """
    titled = [
        section
        for section in sections
        if any(pattern.search(section.title) for pattern in protection.headings)
    ]

    section_hit = _first_section_proof(text, sections, protection)
    if section_hit is not None:
        title, excerpt = section_hit
        return ProtectionStatus(
            protection_id=protection.spec.id,
            status="present",
            section=title,
            proof=excerpt,
        )

    outside = _outside_sections_proof(text, sections, protection)
    if outside is not None:
        return ProtectionStatus(
            protection_id=protection.spec.id,
            status="present",
            section=None,
            proof=outside,
        )

    if not sections:
        document_proof = _document_proof(text, protection)
        if document_proof is not None:
            return ProtectionStatus(
                protection_id=protection.spec.id,
                status="present",
                section=None,
                proof=document_proof,
            )

    if titled:
        return ProtectionStatus(
            protection_id=protection.spec.id,
            status="no_body",
            section=titled[0].title,
        )
    return ProtectionStatus(protection_id=protection.spec.id, status="no_section")


def detect(
    text: str,
    sections: list[Section],
    pack: RulePack,
) -> list[MissingClause]:
    """Every required protection the document does not contain."""
    missing: list[MissingClause] = []
    for protection in pack.protections:
        status = check_protection(text, sections, protection)
        if status.present:
            continue
        missing.append(
            MissingClause(
                id=f"mc_{protection.spec.id}",
                name=protection.spec.name,
                importance=protection.spec.importance,
                rationale=_rationale(protection, status),
                suggested_clause=protection.spec.suggested_clause,
                detected_by="rule",
            )
        )
    return missing


def _rationale(protection: CompiledProtection, status: ProtectionStatus) -> str:
    base = protection.spec.rationale.strip()
    if status.status == "no_body" and status.section:
        return (
            f"{base} A section titled '{status.section}' exists but contains no "
            "protective language, so the protection is not actually granted."
        )
    return base


# --------------------------------------------------------------------------- #
# Proof search
# --------------------------------------------------------------------------- #


def _first_section_proof(
    text: str,
    sections: list[Section],
    protection: CompiledProtection,
) -> tuple[str | None, str] | None:
    for section in sections:
        body = _slice(text, section.char_start, section.char_end)
        excerpt = _affirmative_proof(body, protection)
        if excerpt is not None:
            return section.title, excerpt
    return None


def _outside_sections_proof(
    text: str,
    sections: list[Section],
    protection: CompiledProtection,
) -> str | None:
    """Proof sitting between headings (or before the first one)."""
    if not sections:
        return None
    gaps: list[str] = []
    cursor = 0
    for section in sorted(sections, key=lambda item: item.char_start):
        if section.char_start > cursor:
            gaps.append(_slice(text, cursor, section.char_start))
        cursor = max(cursor, section.char_end)
    if cursor < len(text):
        gaps.append(_slice(text, cursor, len(text)))
    for gap in gaps:
        excerpt = _affirmative_proof(gap, protection)
        if excerpt is not None:
            return excerpt
    return None


def _document_proof(text: str, protection: CompiledProtection) -> str | None:
    return _affirmative_proof(text, protection)


def _affirmative_proof(body: str, protection: CompiledProtection) -> str | None:
    """The first body match that is not negated or carved out."""
    for pattern in protection.body:
        for match in pattern.finditer(body):
            sentence = _sentence(body, match.start(), match.end())
            if _negated(sentence):
                continue
            return sentence[:SENTENCE_LIMIT]
    return None


def _negated(sentence: str) -> bool:
    """True when the sentence denies the protection instead of granting it."""
    if AFFIRMATIVE_LANGUAGE.search(sentence):
        return False
    return NEGATION_CUES.search(sentence) is not None


def _sentence(body: str, start: int, end: int) -> str:
    left = max(body.rfind(". ", 0, start), body.rfind("\n", 0, start))
    left = 0 if left < 0 else left + 1
    right_candidates = [
        index for index in (body.find(". ", end), body.find("\n", end)) if index >= 0
    ]
    right = min(right_candidates) + 1 if right_candidates else len(body)
    return body[left:right].strip()


def _slice(text: str, start: int, end: int) -> str:
    return text[max(0, start) : max(start, end)]


__all__ = [
    "AFFIRMATIVE_LANGUAGE",
    "NEGATION_CUES",
    "ProtectionStatus",
    "SENTENCE_LIMIT",
    "Status",
    "check_protection",
    "detect",
]
