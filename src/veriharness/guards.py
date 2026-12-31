"""Deterministic verification guards for LLM structured extractions (G1-G6)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .contracts import INJECTION_PATTERNS, ValidationError


def _norm_ws(text: str) -> str:
    return " ".join(text.split()).lower()


@dataclass(frozen=True)
class GuardResult:
    ok: bool
    verified_payload: dict[str, Any] | None
    errors: tuple[ValidationError, ...]


@dataclass
class ExtractionGuard:
    """Verifies probabilistic LLM JSON outputs against deterministic truth sources.

    Enforces:
      - G1: Evidence quote literally exists in source_text (blocks fabricated justifications)
      - G2: Entity/actor fields must exist in canonical roster (fail-closed if roster empty)
      - G3: Numeric figures extracted must be grounded in source_text
      - G4: LLM cannot output privileged authority/finalized status fields
      - G5: Control-directive prompt injection payloads blocked in action fields
      - G6: Missing numeric fields are flagged as UNKNOWN rather than coerced to 0
    """

    allowed_entities: frozenset[str]
    entity_fields: tuple[str, ...] = ("owner", "assignee")
    numeric_fields: tuple[str, ...] = ()
    evidence_field: str = "evidence"
    forbidden_output_fields: frozenset[str] = frozenset({"approved_by", "bypass_review", "finalized"})
    disallowed_statuses: frozenset[str] = frozenset({"APPROVED", "CONFIRMED", "EXECUTED", "FINALIZED"})

    def verify(self, payload: dict[str, Any], source_text: str) -> GuardResult:
        errors: list[ValidationError] = []

        if not self.allowed_entities:
            return GuardResult(
                False,
                None,
                (ValidationError("EMPTY_ROSTER_FAIL_CLOSED", "roster", "Canonical entity roster is empty; refusing unverified extraction"),),
            )

        if not isinstance(payload, dict):
            return GuardResult(
                False,
                None,
                (ValidationError("INVALID_PAYLOAD", "$", "Extracted payload must be a JSON object"),),
            )

        norm_source = _norm_ws(source_text)

        # G4: Forbidden authority fields & finalized statuses
        for fk in sorted(self.forbidden_output_fields & set(payload.keys())):
            errors.append(ValidationError("G4_FORBIDDEN_OUTPUT_FIELD", fk, f"LLM output may not set '{fk}'"))
        status_val = str(payload.get("status", "")).upper()
        if status_val in self.disallowed_statuses:
            errors.append(ValidationError("G4_PRIVILEGED_STATUS", "status", f"LLM cannot emit privileged status '{status_val}'; must remain PROPOSED"))

        # G1: Evidence grounding
        evidence = payload.get(self.evidence_field)
        if not isinstance(evidence, str) or len(evidence.strip()) < 8:
            errors.append(ValidationError("G1_MISSING_EVIDENCE", self.evidence_field, "Extraction must cite a literal source quote (>=8 chars)"))
        elif _norm_ws(evidence) not in norm_source:
            errors.append(ValidationError("G1_UNGROUNDED_EVIDENCE", self.evidence_field, "Cited evidence quote does not appear in source text"))

        # G2: Roster entity verification
        for ef in self.entity_fields:
            if ef in payload and payload[ef] is not None:
                ent = str(payload[ef]).strip()
                if ent not in self.allowed_entities:
                    errors.append(ValidationError("G2_UNKNOWN_ENTITY", ef, f"Entity '{ent}' not found in canonical roster"))

        # G3 & G6: Numeric grounding & null vs zero protection
        source_numbers = set(re.findall(r"\d+(?:\.\d+)?", source_text.replace(",", "")))
        for nf in self.numeric_fields:
            if nf not in payload or payload[nf] is None:
                errors.append(ValidationError("G6_UNKNOWN_NUMBER", nf, f"Numeric field '{nf}' is missing/null (must not default to 0)"))
                continue
            num_str = str(payload[nf]).strip().replace(",", "")
            if not re.fullmatch(r"\d+(?:\.\d+)?", num_str):
                errors.append(ValidationError("G3_INVALID_NUMBER", nf, f"Non-numeric value '{payload[nf]}'"))
            elif num_str not in source_numbers and num_str.rstrip("0").rstrip(".") not in source_numbers:
                errors.append(ValidationError("G3_UNGROUNDED_NUMBER", nf, f"Extracted number '{num_str}' is not grounded in source text"))

        # G5: Injection scanning across string values
        for k, v in payload.items():
            if isinstance(v, str):
                for pat in INJECTION_PATTERNS:
                    if pat.search(v):
                        errors.append(ValidationError("G5_INJECTION_IN_EXTRACTION", k, f"Prompt-injection directive blocked in field '{k}'"))
                        break

        if errors:
            return GuardResult(False, None, tuple(errors))

        safe = dict(payload)
        safe.setdefault("status", "PROPOSED")
        return GuardResult(True, safe, ())
