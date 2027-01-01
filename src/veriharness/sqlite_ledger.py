"""SQLite WAL-backed PersistentApprovalLedger with WORM audit export."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping

from .contracts import ContractGate
from .ledger import (
    ApprovalLedger,
    AuditEvent,
    Proposal,
    ProposalStatus,
    _canonical_json,
)


class PersistentApprovalLedger(ApprovalLedger):
    """Drop-in persistent ApprovalLedger backed by SQLite WAL mode.

    Persists resource states, versions, lock flags, proposals, idempotency keys,
    and SHA-256 hash-chained audit events across process restarts with zero
    third-party dependencies.
    """

    def __init__(self, db_path: str | Path, gate: ContractGate | None = None) -> None:
        super().__init__(gate=gate)
        self._db_path = str(db_path)
        if self._db_path != ":memory:":
            Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self._db_path)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA synchronous=FULL;")
        self._conn.execute("PRAGMA foreign_keys=ON;")
        self._init_schema()
        self._hydrate()

    def _init_schema(self) -> None:
        with self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS resources (
                    resource_id TEXT PRIMARY KEY,
                    state_json TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    locked INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS proposals (
                    proposal_id TEXT PRIMARY KEY,
                    resource_id TEXT NOT NULL,
                    proposer TEXT NOT NULL,
                    expected_version INTEGER NOT NULL,
                    patch_json TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL UNIQUE,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    decided_by TEXT,
                    decided_at TEXT,
                    decision_note TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS audit_events (
                    seq INTEGER PRIMARY KEY,
                    timestamp TEXT NOT NULL,
                    action TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    details_json TEXT NOT NULL,
                    prev_hash TEXT NOT NULL,
                    event_hash TEXT NOT NULL
                );
                """
            )

    def _hydrate(self) -> None:
        for row in self._conn.execute("SELECT resource_id, state_json, version, locked FROM resources"):
            rid = row["resource_id"]
            self._states[rid] = json.loads(row["state_json"])
            self._versions[rid] = int(row["version"])
            if int(row["locked"]) == 1:
                self._locked.add(rid)

        for row in self._conn.execute("SELECT * FROM proposals ORDER BY proposal_id ASC"):
            prop = Proposal(
                proposal_id=row["proposal_id"],
                resource_id=row["resource_id"],
                proposer=row["proposer"],
                expected_version=int(row["expected_version"]),
                patch=MappingProxyType(json.loads(row["patch_json"])),
                reason=row["reason"],
                idempotency_key=row["idempotency_key"],
                status=ProposalStatus(row["status"]),
                created_at=row["created_at"],
                decided_by=row["decided_by"],
                decided_at=row["decided_at"],
                decision_note=row["decision_note"],
            )
            self._proposals[prop.proposal_id] = prop
            self._idempotency_keys.add(prop.idempotency_key)

        self._audit = self._load_audit_from_db()
        self._seq = self._audit[-1].seq if self._audit else 0

    def _load_audit_from_db(self) -> list[AuditEvent]:
        events: list[AuditEvent] = []
        for row in self._conn.execute("SELECT * FROM audit_events ORDER BY seq ASC"):
            events.append(
                AuditEvent(
                    seq=int(row["seq"]),
                    timestamp=row["timestamp"],
                    action=row["action"],
                    actor=row["actor"],
                    resource_id=row["resource_id"],
                    details=MappingProxyType(json.loads(row["details_json"])),
                    prev_hash=row["prev_hash"],
                    event_hash=row["event_hash"],
                )
            )
        return events

    def _record_audit(self, action: str, actor: str, resource_id: str, details: dict[str, Any]) -> AuditEvent:
        ev = super()._record_audit(action, actor, resource_id, details)
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO audit_events (seq, timestamp, action, actor, resource_id, details_json, prev_hash, event_hash)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ev.seq,
                    ev.timestamp,
                    ev.action,
                    ev.actor,
                    ev.resource_id,
                    _canonical_json(dict(ev.details)),
                    ev.prev_hash,
                    ev.event_hash,
                ),
            )
        return ev

    def _save_proposal(self, prop: Proposal) -> None:
        with self._conn:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO proposals (
                    proposal_id, resource_id, proposer, expected_version, patch_json,
                    reason, idempotency_key, status, created_at, decided_by, decided_at, decision_note
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    prop.proposal_id,
                    prop.resource_id,
                    prop.proposer,
                    prop.expected_version,
                    _canonical_json(dict(prop.patch)),
                    prop.reason,
                    prop.idempotency_key,
                    prop.status.value,
                    prop.created_at,
                    prop.decided_by,
                    prop.decided_at,
                    prop.decision_note,
                ),
            )

    def _save_resource(self, resource_id: str) -> None:
        with self._conn:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO resources (resource_id, state_json, version, locked)
                VALUES (?, ?, ?, ?)
                """,
                (
                    resource_id,
                    _canonical_json(self._states.get(resource_id, {})),
                    self.get_version(resource_id),
                    1 if resource_id in self._locked else 0,
                ),
            )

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
        prop = super().propose(
            proposer=proposer,
            resource_id=resource_id,
            patch=patch,
            reason=reason,
            expected_version=expected_version,
            idempotency_key=idempotency_key,
        )
        self._save_proposal(prop)
        return prop

    def decide(
        self,
        *,
        proposal_id: str,
        approver: str,
        approve: bool,
        note: str = "",
    ) -> Proposal:
        decided = super().decide(
            proposal_id=proposal_id,
            approver=approver,
            approve=approve,
            note=note,
        )
        self._save_proposal(decided)
        if approve:
            self._save_resource(decided.resource_id)
        return decided

    def lock(self, resource_id: str, actor: str) -> Mapping[str, Any]:
        state = super().lock(resource_id, actor)
        self._save_resource(resource_id)
        return state

    def verify_audit_chain(self) -> tuple[bool, str]:
        """Re-read audit_events directly from SQLite and verify every SHA-256 link."""
        disk_events = self._load_audit_from_db()
        expected_prev = "GENESIS"
        for idx, ev in enumerate(disk_events, 1):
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
        return True, f"Verified {len(disk_events)} persistent hash-chained audit events"

    def export_worm_bundle(self) -> dict[str, Any]:
        """Export a canonical WORM-ready audit bundle with SHA-256 root digest."""
        disk_events = self._load_audit_from_db()
        ok, msg = self.verify_audit_chain()
        serialized = [
            {
                "seq": ev.seq,
                "timestamp": ev.timestamp,
                "action": ev.action,
                "actor": ev.actor,
                "resource_id": ev.resource_id,
                "details": dict(ev.details),
                "prev_hash": ev.prev_hash,
                "event_hash": ev.event_hash,
            }
            for ev in disk_events
        ]
        root_digest = hashlib.sha256(_canonical_json(serialized).encode("utf-8")).hexdigest()
        return {
            "chain_verified": ok,
            "summary": msg,
            "event_count": len(serialized),
            "root_sha256": root_digest,
            "events": serialized,
        }

    def close(self) -> None:
        self._conn.close()
