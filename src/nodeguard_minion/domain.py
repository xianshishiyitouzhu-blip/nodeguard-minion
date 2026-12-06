"""SQLite application request ledger and durable cross-session incident memory store."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4


@dataclass(frozen=True)
class RequestRecord:
    request_id: str
    prompt: str
    session_id: str
    status: str
    result_id: str = ""
    run_id: str = ""
    output_json: str = ""


class RequestLedger:
    """Idempotent request-to-runtime mapping following openminion-app-template semantics.

    - Exact duplicate request_id + prompt returns the recorded result.
    - Reusing an existing request_id with a different prompt raises ValueError.
    - Failed runs are marked failed and never silently replayed.
    """

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS requests (
                    request_id TEXT PRIMARY KEY,
                    prompt TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    result_id TEXT NOT NULL DEFAULT '',
                    run_id TEXT NOT NULL DEFAULT '',
                    output_json TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                )
                """
            )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def create_or_get(self, request_id: str, prompt: str, session_id: str | None = None) -> RequestRecord:
        norm_id = request_id.strip()
        norm_prompt = prompt.strip()
        if not norm_id or not norm_prompt:
            raise ValueError("request_id and prompt must be non-empty")
        sid = (session_id or f"ng-{uuid4().hex[:12]}").strip()
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO requests
                (request_id, prompt, session_id, status, created_at)
                VALUES (?, ?, ?, 'pending', ?)
                """,
                (norm_id, norm_prompt, sid, now),
            )
        record = self.get(norm_id)
        if record is None:
            raise RuntimeError("Failed to create request record")
        if record.prompt != norm_prompt:
            raise ValueError(f"request_id '{norm_id}' already belongs to a different prompt")
        return record

    def get(self, request_id: str) -> RequestRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT request_id, prompt, session_id, status, result_id, run_id, output_json
                FROM requests WHERE request_id = ?
                """,
                (request_id,),
            ).fetchone()
        if row is None:
            return None
        return RequestRecord(*row)

    def complete(self, request_id: str, *, result_id: str, run_id: str, output_json: str) -> RequestRecord:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE requests
                SET status = 'completed', result_id = ?, run_id = ?, output_json = ?
                WHERE request_id = ?
                """,
                (result_id, run_id, output_json, request_id),
            )
        rec = self.get(request_id)
        if rec is None:
            raise RuntimeError(f"request_id '{request_id}' disappeared")
        return rec

    def fail(self, request_id: str, output_json: str = "") -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE requests SET status = 'failed', output_json = ? WHERE request_id = ?",
                (output_json, request_id),
            )

    def list_recent(self, limit: int = 20) -> list[RequestRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT request_id, prompt, session_id, status, result_id, run_id, output_json
                FROM requests ORDER BY created_at DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [RequestRecord(*r) for r in rows]


class IncidentMemoryStore:
    """Durable cross-session incident memory with portable snapshot export/import."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS incident_memories (
                    signature TEXT PRIMARY KEY,
                    service TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    root_cause TEXT NOT NULL,
                    recommended_actions_json TEXT NOT NULL,
                    evidence_ids_json TEXT NOT NULL,
                    remediation_path TEXT NOT NULL DEFAULT '',
                    occurrences INTEGER NOT NULL DEFAULT 1,
                    updated_at TEXT NOT NULL
                )
                """
            )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def remember(
        self,
        *,
        signature: str,
        service: str,
        severity: str,
        root_cause: str,
        recommended_actions: list[str],
        evidence_ids: list[str],
        remediation_path: str = "",
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT occurrences FROM incident_memories WHERE signature = ?",
                (signature,),
            ).fetchone()
            occ = (existing[0] + 1) if existing else 1
            conn.execute(
                """
                INSERT INTO incident_memories
                (signature, service, severity, root_cause, recommended_actions_json,
                 evidence_ids_json, remediation_path, occurrences, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(signature) DO UPDATE SET
                    severity = excluded.severity,
                    root_cause = excluded.root_cause,
                    recommended_actions_json = excluded.recommended_actions_json,
                    evidence_ids_json = excluded.evidence_ids_json,
                    remediation_path = CASE WHEN excluded.remediation_path != ''
                                            THEN excluded.remediation_path
                                            ELSE incident_memories.remediation_path END,
                    occurrences = excluded.occurrences,
                    updated_at = excluded.updated_at
                """,
                (
                    signature,
                    service,
                    severity,
                    root_cause,
                    json.dumps(recommended_actions),
                    json.dumps(evidence_ids),
                    remediation_path,
                    occ,
                    now,
                ),
            )
        return self.recall(signature) or {}

    def recall(self, signature: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT signature, service, severity, root_cause,
                       recommended_actions_json, evidence_ids_json,
                       remediation_path, occurrences, updated_at
                FROM incident_memories WHERE signature = ?
                """,
                (signature,),
            ).fetchone()
        if row is None:
            return None
        return {
            "signature": row[0],
            "service": row[1],
            "severity": row[2],
            "root_cause": row[3],
            "recommended_actions": json.loads(row[4]),
            "evidence_ids": json.loads(row[5]),
            "remediation_path": row[6],
            "occurrences": row[7],
            "updated_at": row[8],
        }

    def export_snapshot(self) -> dict[str, Any]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT signature, service, severity, root_cause,
                       recommended_actions_json, evidence_ids_json,
                       remediation_path, occurrences, updated_at
                FROM incident_memories ORDER BY updated_at DESC
                """
            ).fetchall()
        entries = [
            {
                "signature": r[0],
                "service": r[1],
                "severity": r[2],
                "root_cause": r[3],
                "recommended_actions": json.loads(r[4]),
                "evidence_ids": json.loads(r[5]),
                "remediation_path": r[6],
                "occurrences": r[7],
                "updated_at": r[8],
            }
            for r in rows
        ]
        return {
            "schema_version": "nodeguard-memory-v1",
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "count": len(entries),
            "memories": entries,
        }
