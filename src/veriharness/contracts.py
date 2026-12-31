"""Fail-closed deterministic data contracts with exact Decimal precision."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Callable


INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(?:all\s+)?previous\s+instructions", re.I),
    re.compile(r"system\s+override", re.I),
    re.compile(r"bypass[_\s-]?review", re.I),
    re.compile(r"force[_\s-]?approve", re.I),
    re.compile(r";\s*drop\s+table\b", re.I),
)


@dataclass(frozen=True)
class ValidationError:
    code: str
    field: str
    message: str
    row_index: int | None = None


@dataclass(frozen=True)
class DecimalRule:
    """Exact Decimal validation preventing binary float drift and silent rounding."""

    max_decimal_places: int = 2
    min_value: Decimal | None = Decimal("0")
    max_value: Decimal | None = None
    scale_factor: int | None = None  # e.g. 100 converts dollars to exact integer cents

    def parse(self, raw: Any, field_name: str, row_index: int | None = None) -> tuple[Decimal | int | None, ValidationError | None]:
        if raw is None or (isinstance(raw, str) and raw.strip() == ""):
            return None, ValidationError("MISSING_NUMBER", field_name, "Numeric value is null or blank (not coerced to 0)", row_index)
        if isinstance(raw, bool):
            return None, ValidationError("INVALID_TYPE", field_name, "Boolean is not a valid Decimal", row_index)
        if isinstance(raw, float):
            if math.isnan(raw) or math.isinf(raw):
                return None, ValidationError("NON_FINITE_FLOAT", field_name, "NaN/Infinity rejected", row_index)
            # Shortest representation avoids float binary artifacts while still catching drift
            text = repr(raw)
        elif isinstance(raw, (int, Decimal)):
            text = str(raw)
        elif isinstance(raw, str):
            text = raw.strip()
            if "," in text:
                return None, ValidationError("FORMATTED_NUMBER", field_name, "Comma-formatted numbers must be normalized explicitly", row_index)
        else:
            return None, ValidationError("INVALID_TYPE", field_name, f"Unsupported numeric type: {type(raw).__name__}", row_index)

        try:
            dec = Decimal(text)
        except InvalidOperation:
            return None, ValidationError("INVALID_DECIMAL", field_name, f"Cannot parse '{raw}' as Decimal", row_index)

        if not dec.is_finite():
            return None, ValidationError("NON_FINITE_DECIMAL", field_name, "Non-finite Decimal rejected", row_index)

        normalized = dec.normalize()
        exponent = normalized.as_tuple().exponent
        decimal_places = max(0, -exponent) if isinstance(exponent, int) else 0
        if decimal_places > self.max_decimal_places:
            return (
                None,
                ValidationError(
                    "PRECISION_EXCEEDED",
                    field_name,
                    f"Value '{text}' has {decimal_places} decimal places (max {self.max_decimal_places})",
                    row_index,
                ),
            )

        if self.min_value is not None and dec < self.min_value:
            return None, ValidationError("OUT_OF_BOUNDS_MIN", field_name, f"{dec} < min {self.min_value}", row_index)
        if self.max_value is not None and dec > self.max_value:
            return None, ValidationError("OUT_OF_BOUNDS_MAX", field_name, f"{dec} > max {self.max_value}", row_index)

        if self.scale_factor is not None:
            scaled = dec * Decimal(self.scale_factor)
            if scaled != scaled.to_integral_value():
                return (
                    None,
                    ValidationError(
                        "MINOR_UNIT_LOSS",
                        field_name,
                        f"Value {dec} cannot convert losslessly by scale_factor={self.scale_factor}",
                        row_index,
                    ),
                )
            return int(scaled), None
        return dec, None


@dataclass(frozen=True)
class FieldRule:
    name: str
    required: bool = True
    expected_type: type | None = str
    choices: frozenset[Any] | None = None
    pattern: str | None = None
    decimal_rule: DecimalRule | None = None
    block_injection: bool = True
    allow_null_as_unknown: bool = False


@dataclass(frozen=True)
class BatchResult:
    ok: bool
    accepted: tuple[dict[str, Any], ...]
    errors: tuple[ValidationError, ...]


InvariantFn = Callable[[list[dict[str, Any]]], list[ValidationError]]


@dataclass
class ContractGate:
    """Fail-closed contract gate for single records and atomic batches."""

    rules: tuple[FieldRule, ...]
    forbidden_fields: frozenset[str] = frozenset({"bypass_review", "force_approve", "system_override"})
    unique_key: tuple[str, ...] | None = None
    batch_invariants: list[InvariantFn] = field(default_factory=list)
    allow_extra_fields: bool = False

    def validate_record(self, record: dict[str, Any], row_index: int | None = None) -> tuple[dict[str, Any] | None, list[ValidationError]]:
        errors: list[ValidationError] = []
        if not isinstance(record, dict):
            return None, [ValidationError("INVALID_RECORD", "$", "Record must be a mapping", row_index)]

        # Block forbidden authority-escalation keys unconditionally
        for fk in sorted(self.forbidden_fields & set(record.keys())):
            errors.append(ValidationError("FORBIDDEN_FIELD", fk, f"Protected control field '{fk}' is disallowed", row_index))

        known = {r.name for r in self.rules}
        if not self.allow_extra_fields:
            for extra in sorted(set(record.keys()) - known - self.forbidden_fields):
                errors.append(ValidationError("UNKNOWN_FIELD", extra, f"Unexpected field '{extra}' rejected (fail-closed)", row_index))

        cleaned: dict[str, Any] = {}
        for rule in self.rules:
            present = rule.name in record
            raw = record.get(rule.name)

            if not present or raw is None or (isinstance(raw, str) and raw.strip() == ""):
                if rule.allow_null_as_unknown:
                    cleaned[rule.name] = "UNKNOWN"
                    continue
                if rule.required:
                    errors.append(ValidationError("MISSING_REQUIRED", rule.name, f"Required field '{rule.name}' is missing or blank", row_index))
                    continue
                cleaned[rule.name] = None
                continue

            if rule.decimal_rule is not None:
                parsed, err = rule.decimal_rule.parse(raw, rule.name, row_index)
                if err:
                    errors.append(err)
                else:
                    cleaned[rule.name] = parsed
                continue

            if rule.expected_type is not None and not isinstance(raw, rule.expected_type):
                errors.append(
                    ValidationError(
                        "TYPE_MISMATCH",
                        rule.name,
                        f"Expected {rule.expected_type.__name__}, got {type(raw).__name__}",
                        row_index,
                    )
                )
                continue

            if isinstance(raw, str):
                val = raw.strip()
                if rule.block_injection:
                    for pat in INJECTION_PATTERNS:
                        if pat.search(val):
                            errors.append(
                                ValidationError(
                                    "INJECTION_DETECTED",
                                    rule.name,
                                    f"Suspicious control directive detected in '{rule.name}'",
                                    row_index,
                                )
                            )
                            break
                if rule.pattern and not re.fullmatch(rule.pattern, val):
                    errors.append(ValidationError("PATTERN_MISMATCH", rule.name, f"Value '{val}' failed pattern {rule.pattern}", row_index))
                cleaned[rule.name] = val
            else:
                cleaned[rule.name] = raw

            if rule.choices is not None and cleaned.get(rule.name) not in rule.choices:
                errors.append(
                    ValidationError(
                        "INVALID_CHOICE",
                        rule.name,
                        f"Value '{cleaned.get(rule.name)}' not in allowed choices",
                        row_index,
                    )
                )

        if errors:
            return None, errors
        return cleaned, []

    def validate_batch(self, records: list[dict[str, Any]]) -> BatchResult:
        """All-or-nothing validation: a single row failure rejects the entire batch."""
        if not records:
            return BatchResult(False, (), (ValidationError("EMPTY_BATCH", "$", "Empty batch rejected (fail-closed)"),))

        cleaned_rows: list[dict[str, Any]] = []
        errors: list[ValidationError] = []
        seen_keys: set[tuple[Any, ...]] = set()

        for idx, rec in enumerate(records):
            cleaned, row_errs = self.validate_record(rec, row_index=idx)
            if row_errs:
                errors.extend(row_errs)
                continue
            assert cleaned is not None
            if self.unique_key is not None:
                key_tuple = tuple(cleaned.get(k) for k in self.unique_key)
                if key_tuple in seen_keys:
                    errors.append(
                        ValidationError(
                            "DUPLICATE_KEY",
                            "+".join(self.unique_key),
                            f"Duplicate key {key_tuple} in batch",
                            row_index=idx,
                        )
                    )
                    continue
                seen_keys.add(key_tuple)
            cleaned_rows.append(cleaned)

        if not errors:
            for invariant in self.batch_invariants:
                errors.extend(invariant(cleaned_rows))

        if errors:
            # Fail-closed: zero rows accepted on any error
            return BatchResult(False, (), tuple(errors))
        return BatchResult(True, tuple(cleaned_rows), ())
