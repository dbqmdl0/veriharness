"""Immutable approval ledger enforcing separation of duties and hash-chained audit logs."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from types import MappingProxyType
from typing import Any, Mapping

from .contracts import ContractGate


class LedgerError(Exception):
    """Raised when an unauthorized, stale, or invalid ledger operation is attempted."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"[{code}] {message}")
        self.code = code
        self.message = message


class ProposalStatus(str, Enum):
    PROPOSED = "PROPOSED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


@dataclass(frozen=True)
class Proposal:
    proposal_id: str
    resource_id: str
    proposer: str
    expected_version: int
    patch: Mapping[str, Any]
    reason: str
    idempotency_key: str
    status: ProposalStatus
    created_at: str
    decided_by: str | None = None
    decided_at: str | None = None
    decision_note: str = ""


@dataclass(frozen=True)
class AuditEvent:
    seq: int
    timestamp: str
    action: str
    actor: str
    resource_id: str
    details: Mapping[str, Any]
    prev_hash: str
    event_hash: str


def _canonical_json(obj: Any) -> str:
    def _default(val: Any) -> Any:
        if isinstance(val, Decimal):
            return str(val)
        if isinstance(val, MappingProxyType):
            return dict(val)
        if isinstance(val, Enum):
            return val.value
        raise TypeError(f"Not JSON serializable: {type(val).__name__}")

    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=_default)


class ApprovalLedger:
    """Single-write-path operational ledger where agents propose and humans approve.

    Guarantees:
      1. Agents can only call propose(); direct mutation of state is impossible.
      2. Optional ContractGate validates every patch fail-closed before queuing.
      3. Separation of Duties (SoD): approver != proposer.
      4. Optimistic concurrency / freshness check: resource version must match expected_version.
      5. Locked/finalized resources return read-only MappingProxyType views.
      6. SHA-256 hash-chained audit trail detects post-hoc log tampering.
    """

    def __init__(self, gate: ContractGate | None = None) -> None:
        self._gate = gate
        self._states: dict[str, dict[str, Any]] = {}
        self._versions: dict[str, int] = {}
        self._locked: set[str] = set()
        self._proposals: dict[str, Proposal] = {}
        self._idempotency_keys: set[str] = set()
        self._audit: list[AuditEvent] = []
        self._seq = 0

    def _record_audit(self, action: str, actor: str, resource_id: str, details: dict[str, Any]) -> AuditEvent:
        self._seq += 1
        ts = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        prev_hash = self._audit[-1].event_hash if self._audit else "GENESIS"
        body = {
            "seq": self._seq,
            "timestamp": ts,
            "action": action,
            "actor": actor,
            "resource_id": resource_id,
            "details": details,
            "prev_hash": prev_hash,
        }
        event_hash = hashlib.sha256(_canonical_json(body).encode("utf-8")).hexdigest()
        ev = AuditEvent(
            seq=self._seq,
            timestamp=ts,
            action=action,
            actor=actor,
            resource_id=resource_id,
            details=MappingProxyType(dict(details)),
            prev_hash=prev_hash,
            event_hash=event_hash,
        )
        self._audit.append(ev)
        return ev

    def get_state(self, resource_id: str) -> Mapping[str, Any]:
        """Always returns a read-only view so callers cannot mutate ledger memory."""
        return MappingProxyType(dict(self._states.get(resource_id, {})))

    def get_version(self, resource_id: str) -> int:
        return self._versions.get(resource_id, 0)

    def is_locked(self, resource_id: str) -> bool:
        return resource_id in self._locked

    def get_proposal(self, proposal_id: str) -> Proposal:
        if proposal_id not in self._proposals:
            raise LedgerError("PROPOSAL_NOT_FOUND", f"Unknown proposal_id '{proposal_id}'")
        return self._proposals[proposal_id]

    @property
    def audit_log(self) -> tuple[AuditEvent, ...]:
        return tuple(self._audit)

    def propose(
        self,
        *,
        proposer: str,
        resource_id: str,
        patch: dict[str, Any],
        reason: str,
        expected_version: int | None = None,
        idempotency_key: str | None = None,
    ) -> Proposal:
        if not proposer or not proposer.strip():
            raise LedgerError("MISSING_PROPOSER", "Proposer identity is required")
        if not reason or len(reason.strip()) < 5:
            raise LedgerError("MISSING_REASON", "Explicit reason (>=5 chars) is required for auditability")
        if resource_id in self._locked:
            self._record_audit("DENY_PROPOSE", proposer, resource_id, {"code": "RESOURCE_LOCKED"})
            raise LedgerError("RESOURCE_LOCKED", f"Resource '{resource_id}' is finalized and read-only")

        current_ver = self.get_version(resource_id)
        exp_ver = current_ver if expected_version is None else expected_version
        if exp_ver != current_ver:
            self._record_audit("DENY_PROPOSE", proposer, resource_id, {"code": "VERSION_MISMATCH", "expected": exp_ver, "current": current_ver})
            raise LedgerError("VERSION_MISMATCH", f"Expected version {exp_ver}, current is {current_ver}")

        idem = idempotency_key or hashlib.sha256(
            f"{proposer}|{resource_id}|{exp_ver}|{_canonical_json(patch)}".encode("utf-8")
        ).hexdigest()[:16]
        if idem in self._idempotency_keys:
            self._record_audit("DENY_PROPOSE", proposer, resource_id, {"code": "DUPLICATE_IDEMPOTENCY_KEY", "key": idem})
            raise LedgerError("DUPLICATE_IDEMPOTENCY_KEY", f"Idempotency key '{idem}' already processed")

        cleaned_patch = dict(patch)
        if self._gate is not None:
            validated, errs = self._gate.validate_record(cleaned_patch)
            if errs or validated is None:
                err_codes = [e.code for e in errs]
                self._record_audit("DENY_PROPOSE", proposer, resource_id, {"code": "CONTRACT_FAILED", "errors": err_codes})
                raise LedgerError("CONTRACT_FAILED", f"Contract validation failed: {', '.join(err_codes)}")
            cleaned_patch = validated

        pid = f"PROP-{len(self._proposals) + 1:04d}"
        ts = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        prop = Proposal(
            proposal_id=pid,
            resource_id=resource_id,
            proposer=proposer.strip(),
            expected_version=exp_ver,
            patch=MappingProxyType(cleaned_patch),
            reason=reason.strip(),
            idempotency_key=idem,
            status=ProposalStatus.PROPOSED,
            created_at=ts,
        )
        self._proposals[pid] = prop
        self._idempotency_keys.add(idem)
        self._record_audit("PROPOSE", prop.proposer, resource_id, {"proposal_id": pid, "expected_version": exp_ver, "patch": cleaned_patch})
        return prop

    def decide(
        self,
        *,
        proposal_id: str,
        approver: str,
        approve: bool,
        note: str = "",
    ) -> Proposal:
        prop = self.get_proposal(proposal_id)
        approver_clean = approver.strip()
        if not approver_clean:
            raise LedgerError("MISSING_APPROVER", "Approver identity is required")
        if prop.status != ProposalStatus.PROPOSED:
            self._record_audit("DENY_DECIDE", approver_clean, prop.resource_id, {"proposal_id": proposal_id, "code": "ALREADY_DECIDED"})
            raise LedgerError("ALREADY_DECIDED", f"Proposal '{proposal_id}' is already {prop.status.value}")
        if approver_clean == prop.proposer:
            self._record_audit("DENY_DECIDE", approver_clean, prop.resource_id, {"proposal_id": proposal_id, "code": "SELF_APPROVAL_FORBIDDEN"})
            raise LedgerError("SELF_APPROVAL_FORBIDDEN", f"Separation of duties violation: '{approver_clean}' cannot approve own proposal")
        if prop.resource_id in self._locked:
            self._record_audit("DENY_DECIDE", approver_clean, prop.resource_id, {"proposal_id": proposal_id, "code": "RESOURCE_LOCKED"})
            raise LedgerError("RESOURCE_LOCKED", f"Resource '{prop.resource_id}' was locked before decision")

        current_ver = self.get_version(prop.resource_id)
        if approve and current_ver != prop.expected_version:
            self._record_audit(
                "DENY_DECIDE",
                approver_clean,
                prop.resource_id,
                {"proposal_id": proposal_id, "code": "STALE_PROPOSAL", "expected": prop.expected_version, "current": current_ver},
            )
            raise LedgerError(
                "STALE_PROPOSAL",
                f"State changed since proposal (expected v{prop.expected_version}, current v{current_ver})",
            )

        ts = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        new_status = ProposalStatus.APPROVED if approve else ProposalStatus.REJECTED
        decided = Proposal(
            proposal_id=prop.proposal_id,
            resource_id=prop.resource_id,
            proposer=prop.proposer,
            expected_version=prop.expected_version,
            patch=prop.patch,
            reason=prop.reason,
            idempotency_key=prop.idempotency_key,
            status=new_status,
            created_at=prop.created_at,
            decided_by=approver_clean,
            decided_at=ts,
            decision_note=note.strip(),
        )
        self._proposals[proposal_id] = decided

        if approve:
            cur = dict(self._states.get(prop.resource_id, {}))
            cur.update(dict(prop.patch))
            self._states[prop.resource_id] = cur
            self._versions[prop.resource_id] = current_ver + 1
            self._record_audit(
                "APPROVE_AND_COMMIT",
                approver_clean,
                prop.resource_id,
                {"proposal_id": proposal_id, "new_version": current_ver + 1, "note": note.strip()},
            )
        else:
            self._record_audit("REJECT", approver_clean, prop.resource_id, {"proposal_id": proposal_id, "note": note.strip()})
        return decided

    def lock(self, resource_id: str, actor: str) -> Mapping[str, Any]:
        """Finalize a resource; rejects lock if pending proposals exist."""
        pending = [p.proposal_id for p in self._proposals.values() if p.resource_id == resource_id and p.status == ProposalStatus.PROPOSED]
        if pending:
            self._record_audit("DENY_LOCK", actor, resource_id, {"code": "PENDING_PROPOSALS", "pending": pending})
            raise LedgerError("PENDING_PROPOSALS", f"Cannot lock '{resource_id}' with pending proposals: {pending}")
        if resource_id in self._locked:
            raise LedgerError("ALREADY_LOCKED", f"Resource '{resource_id}' is already locked")
        self._locked.add(resource_id)
        self._record_audit("LOCK", actor, resource_id, {"version": self.get_version(resource_id)})
        return self.get_state(resource_id)

    def verify_audit_chain(self) -> tuple[bool, str]:
        """Recompute every SHA-256 link in the audit log to detect tampering."""
        expected_prev = "GENESIS"
        for idx, ev in enumerate(self._audit, 1):
            if ev.seq != idx:
                return False, f"Sequence gap at index {idx}: got seq={ev.seq}"
            if ev.prev_hash != expected_prev:
                return False, f"Broken hash chain at seq={ev.seq}"
            body = {
                "seq": ev.seq,
                "timestamp": ev.timestamp,
                "action": ev.action,
                "actor": ev.actor,
                "resource_id": ev.resource_id,
                "details": dict(ev.details),
                "prev_hash": ev.prev_hash,
            }
            recomputed = hashlib.sha256(_canonical_json(body).encode("utf-8")).hexdigest()
            if recomputed != ev.event_hash:
                return False, f"Tampered event hash at seq={ev.seq}"
            expected_prev = ev.event_hash
        return True, f"Verified {len(self._audit)} hash-chained audit events"
