"""Async-friendly SQLite database manager for receipt scans and bot settings."""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from database.models import ParsedReceipt, ScanRecord

logger = logging.getLogger(__name__)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


class Database:
    """Thread-safe SQLite wrapper using asyncio.to_thread for non-blocking bot operations."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = asyncio.Lock()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    async def initialize(self, default_scanning_enabled: bool = True, initial_authorized_users: Optional[List[int]] = None) -> None:
        await asyncio.to_thread(
            self._initialize_sync,
            default_scanning_enabled,
            initial_authorized_users or [],
        )

    def _initialize_sync(self, default_scanning_enabled: bool, initial_authorized_users: List[int]) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS scans (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    chat_id INTEGER NOT NULL,
                    username TEXT,
                    provider TEXT,
                    amount TEXT,
                    currency TEXT,
                    transaction_date TEXT,
                    transaction_id TEXT,
                    transaction_id_norm TEXT,
                    sender_name TEXT,
                    sender_account_masked TEXT,
                    receiver_name TEXT,
                    receiver_account_masked TEXT,
                    payment_type TEXT,
                    status_text TEXT,
                    missing_fields_json TEXT,
                    unreadable_fields_json TEXT,
                    explanation_my TEXT,
                    raw_json TEXT,
                    is_duplicate INTEGER NOT NULL DEFAULT 0,
                    is_blurry INTEGER NOT NULL DEFAULT 0,
                    source_engine TEXT NOT NULL DEFAULT 'ocr',
                    verification_status TEXT NOT NULL DEFAULT 'UNVERIFIED_OCR_ONLY',
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_scans_tx_norm
                    ON scans(transaction_id_norm);
                CREATE INDEX IF NOT EXISTS idx_scans_user_id
                    ON scans(user_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS authorized_users (
                    user_id INTEGER PRIMARY KEY,
                    added_by INTEGER,
                    note TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS bot_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )

            now = _utc_now_iso()
            conn.execute(
                "INSERT OR IGNORE INTO bot_settings (key, value, updated_at) VALUES (?, ?, ?)",
                ("scanning_enabled", "true" if default_scanning_enabled else "false", now),
            )
            conn.execute(
                "INSERT OR IGNORE INTO bot_settings (key, value, updated_at) VALUES (?, ?, ?)",
                ("default_language", "my", now),
            )
            for uid in initial_authorized_users:
                conn.execute(
                    "INSERT OR IGNORE INTO authorized_users (user_id, added_by, note, created_at) VALUES (?, ?, ?, ?)",
                    (int(uid), 0, "seed_from_env", now),
                )
            conn.commit()
        logger.info("SQLite database initialized at %s", self.db_path)

    async def check_duplicate(self, tx_id_norm: Optional[str]) -> Tuple[bool, Optional[str], int]:
        """Check whether a normalized transaction ID already exists in SQLite."""
        if not tx_id_norm:
            return False, None, 0
        return await asyncio.to_thread(self._check_duplicate_sync, tx_id_norm)

    def _check_duplicate_sync(self, tx_id_norm: str) -> Tuple[bool, Optional[str], int]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) AS cnt, MIN(created_at) AS first_seen
                FROM scans
                WHERE transaction_id_norm = ?
                """,
                (tx_id_norm,),
            ).fetchone()
            count = int(row["cnt"]) if row else 0
            first_seen = row["first_seen"] if row else None
            return count > 0, first_seen, count

    async def save_scan(
        self,
        user_id: int,
        chat_id: int,
        username: Optional[str],
        receipt: ParsedReceipt,
    ) -> int:
        """Persist scan result (never marks payment verified automatically)."""
        async with self._lock:
            return await asyncio.to_thread(self._save_scan_sync, user_id, chat_id, username, receipt)

    def _save_scan_sync(
        self,
        user_id: int,
        chat_id: int,
        username: Optional[str],
        receipt: ParsedReceipt,
    ) -> int:
        now = _utc_now_iso()
        tx_norm = receipt.normalized_tx_id()
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO scans (
                    user_id, chat_id, username,
                    provider, amount, currency, transaction_date,
                    transaction_id, transaction_id_norm,
                    sender_name, sender_account_masked,
                    receiver_name, receiver_account_masked,
                    payment_type, status_text,
                    missing_fields_json, unreadable_fields_json,
                    explanation_my, raw_json,
                    is_duplicate, is_blurry, source_engine,
                    verification_status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(user_id),
                    int(chat_id),
                    username,
                    receipt.provider,
                    receipt.amount,
                    receipt.currency,
                    receipt.transaction_date,
                    receipt.transaction_id,
                    tx_norm,
                    receipt.sender_name,
                    receipt.sender_account_masked,
                    receipt.receiver_name,
                    receipt.receiver_account_masked,
                    receipt.payment_type,
                    receipt.status_text,
                    json.dumps(receipt.missing_fields, ensure_ascii=False),
                    json.dumps(receipt.unreadable_fields, ensure_ascii=False),
                    receipt.explanation_my,
                    json.dumps(receipt.to_json_dict(), ensure_ascii=False),
                    1 if receipt.is_duplicate else 0,
                    1 if receipt.is_blurry else 0,
                    receipt.source_engine,
                    "UNVERIFIED_OCR_ONLY",
                    now,
                ),
            )
            conn.commit()
            return int(cursor.lastrowid)

    async def get_user_history(self, user_id: int, limit: int = 10) -> List[ScanRecord]:
        return await asyncio.to_thread(self._get_history_sync, user_id, limit)

    async def get_all_history(self, limit: int = 20) -> List[ScanRecord]:
        return await asyncio.to_thread(self._get_history_sync, None, limit)

    def _get_history_sync(self, user_id: Optional[int], limit: int) -> List[ScanRecord]:
        safe_limit = max(1, min(int(limit), 50))
        with self._connect() as conn:
            if user_id is None:
                rows = conn.execute(
                    "SELECT * FROM scans ORDER BY id DESC LIMIT ?",
                    (safe_limit,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM scans WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                    (int(user_id), safe_limit),
                ).fetchall()
        return [
            ScanRecord(
                id=int(r["id"]),
                user_id=int(r["user_id"]),
                chat_id=int(r["chat_id"]),
                username=r["username"],
                provider=r["provider"],
                amount=r["amount"],
                currency=r["currency"],
                transaction_date=r["transaction_date"],
                transaction_id=r["transaction_id"],
                sender_name=r["sender_name"],
                receiver_name=r["receiver_name"],
                payment_type=r["payment_type"],
                status_text=r["status_text"],
                is_duplicate=bool(r["is_duplicate"]),
                is_blurry=bool(r["is_blurry"]),
                source_engine=r["source_engine"],
                verification_status=r["verification_status"],
                created_at=r["created_at"],
            )
            for r in rows
        ]

    async def get_stats(self, user_id: Optional[int] = None) -> Dict[str, Any]:
        return await asyncio.to_thread(self._get_stats_sync, user_id)

    def _get_stats_sync(self, user_id: Optional[int]) -> Dict[str, Any]:
        where_clause = "WHERE user_id = ?" if user_id is not None else ""
        params: tuple[Any, ...] = (int(user_id),) if user_id is not None else ()
        with self._connect() as conn:
            totals = conn.execute(
                f"""
                SELECT
                    COUNT(*) AS total_scans,
                    SUM(CASE WHEN is_duplicate = 1 THEN 1 ELSE 0 END) AS duplicate_scans,
                    SUM(CASE WHEN is_blurry = 1 THEN 1 ELSE 0 END) AS blurry_scans,
                    COUNT(DISTINCT user_id) AS unique_users
                FROM scans
                {where_clause}
                """,
                params,
            ).fetchone()
            providers = conn.execute(
                f"""
                SELECT COALESCE(provider, 'Unknown') AS provider, COUNT(*) AS cnt
                FROM scans
                {where_clause}
                GROUP BY COALESCE(provider, 'Unknown')
                ORDER BY cnt DESC
                LIMIT 10
                """,
                params,
            ).fetchall()
        return {
            "total_scans": int(totals["total_scans"] or 0),
            "duplicate_scans": int(totals["duplicate_scans"] or 0),
            "blurry_scans": int(totals["blurry_scans"] or 0),
            "unique_users": int(totals["unique_users"] or 0),
            "by_provider": [(row["provider"], int(row["cnt"])) for row in providers],
        }

    # --- Authorization Management ---

    async def add_authorized_user(self, user_id: int, added_by: int, note: str = "") -> None:
        await asyncio.to_thread(self._add_authorized_user_sync, user_id, added_by, note)

    def _add_authorized_user_sync(self, user_id: int, added_by: int, note: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO authorized_users (user_id, added_by, note, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET added_by=excluded.added_by, note=excluded.note
                """,
                (int(user_id), int(added_by), note[:120], _utc_now_iso()),
            )
            conn.commit()

    async def remove_authorized_user(self, user_id: int) -> bool:
        return await asyncio.to_thread(self._remove_authorized_user_sync, user_id)

    def _remove_authorized_user_sync(self, user_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM authorized_users WHERE user_id = ?", (int(user_id),))
            conn.commit()
            return cur.rowcount > 0

    async def is_user_authorized(self, user_id: int) -> bool:
        return await asyncio.to_thread(self._is_user_authorized_sync, user_id)

    def _is_user_authorized_sync(self, user_id: int) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM authorized_users WHERE user_id = ?",
                (int(user_id),),
            ).fetchone()
            return row is not None

    async def list_authorized_users(self) -> List[Dict[str, Any]]:
        return await asyncio.to_thread(self._list_authorized_users_sync)

    def _list_authorized_users_sync(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT user_id, added_by, note, created_at FROM authorized_users ORDER BY user_id ASC"
            ).fetchall()
        return [dict(r) for r in rows]

    # --- Settings Management ---

    async def get_setting(self, key: str, default: str = "") -> str:
        return await asyncio.to_thread(self._get_setting_sync, key, default)

    def _get_setting_sync(self, key: str, default: str) -> str:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM bot_settings WHERE key = ?", (key,)).fetchone()
            return str(row["value"]) if row else default

    async def set_setting(self, key: str, value: str) -> None:
        await asyncio.to_thread(self._set_setting_sync, key, value)

    def _set_setting_sync(self, key: str, value: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO bot_settings (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
                """,
                (key.strip(), str(value).strip(), _utc_now_iso()),
            )
            conn.commit()

    async def get_all_settings(self) -> Dict[str, str]:
        return await asyncio.to_thread(self._get_all_settings_sync)

    def _get_all_settings_sync(self) -> Dict[str, str]:
        with self._connect() as conn:
            rows = conn.execute("SELECT key, value FROM bot_settings ORDER BY key ASC").fetchall()
        return {str(r["key"]): str(r["value"]) for r in rows}

    async def is_scanning_enabled(self) -> bool:
        val = await self.get_setting("scanning_enabled", "true")
        return val.strip().lower() in {"1", "true", "yes", "on"}
