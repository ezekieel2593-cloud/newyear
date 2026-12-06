"""Слой работы с SQLite через aiosqlite."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiosqlite

MODES = ("matrix", "astro", "combo")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id         INTEGER PRIMARY KEY,
    username        TEXT,
    full_name       TEXT,
    birth_date      TEXT,
    birth_time      TEXT,
    birth_city      TEXT,
    zodiac_sign     TEXT,
    arcana_personal INTEGER,
    arcana_year     INTEGER,
    arcana_finance  INTEGER,
    arcana_love     INTEGER,
    selected_mode   TEXT,
    free_used       TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(user_id),
    tariff     TEXT NOT NULL CHECK (tariff IN ('matrix_2027','astro_2027','combo_2027','duo_2027')),
    amount     INTEGER NOT NULL,
    status     TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_orders_user ON orders(user_id);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    """Тонкая обёртка над aiosqlite. free_used хранит список направлений через запятую."""

    def __init__(self, path: str) -> None:
        self.path = path

    def _connect(self) -> aiosqlite.Connection:
        return aiosqlite.connect(self.path)

    async def init(self) -> None:
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        async with self._connect() as db:
            await db.executescript(_SCHEMA)
            await db.commit()

    # ---------- users ----------
    async def ensure_user(self, user_id: int, username: str | None, full_name: str | None) -> None:
        async with self._connect() as db:
            await db.execute(
                """INSERT INTO users (user_id, username, full_name, created_at)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(user_id) DO UPDATE SET username = excluded.username""",
                (user_id, username, full_name, _now()),
            )
            await db.commit()

    async def get_user(self, user_id: int) -> dict[str, Any] | None:
        async with self._connect() as db:
            db.row_factory = aiosqlite.Row
            async with db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)) as cur:
                row = await cur.fetchone()
        return dict(row) if row else None

    async def save_profile(self, user_id: int, **fields: Any) -> None:
        allowed = {
            "full_name", "birth_date", "birth_time", "birth_city", "zodiac_sign",
            "arcana_personal", "arcana_year", "arcana_finance", "arcana_love", "selected_mode",
        }
        data = {k: v for k, v in fields.items() if k in allowed}
        if not data:
            return
        sets = ", ".join(f"{k} = ?" for k in data)
        async with self._connect() as db:
            await db.execute(f"UPDATE users SET {sets} WHERE user_id = ?", (*data.values(), user_id))
            await db.commit()

    async def get_free_used(self, user_id: int) -> set[str]:
        user = await self.get_user(user_id)
        if not user or not user.get("free_used"):
            return set()
        return {m for m in user["free_used"].split(",") if m}

    async def mark_free_used(self, user_id: int, mode: str) -> None:
        used = await self.get_free_used(user_id)
        used.add(mode)
        value = ",".join(m for m in MODES if m in used)
        async with self._connect() as db:
            await db.execute("UPDATE users SET free_used = ? WHERE user_id = ?", (value, user_id))
            await db.commit()

    # ---------- orders ----------
    async def create_order(self, user_id: int, tariff: str, amount: int, status: str = "pending") -> int:
        async with self._connect() as db:
            cur = await db.execute(
                "INSERT INTO orders (user_id, tariff, amount, status, created_at) VALUES (?, ?, ?, ?, ?)",
                (user_id, tariff, amount, status, _now()),
            )
            await db.commit()
            return int(cur.lastrowid)

    # ---------- stats ----------
    async def stats(self) -> dict[str, Any]:
        async with self._connect() as db:
            async with db.execute("SELECT COUNT(*) FROM users") as cur:
                users = (await cur.fetchone())[0]
            async with db.execute("SELECT free_used FROM users WHERE free_used != ''") as cur:
                rows = await cur.fetchall()
            async with db.execute("SELECT COUNT(*), COALESCE(SUM(amount), 0) FROM orders") as cur:
                orders, orders_sum = await cur.fetchone()
            async with db.execute("SELECT tariff, COUNT(*) FROM orders GROUP BY tariff") as cur:
                by_tariff = dict(await cur.fetchall())

        free_by_mode = {m: 0 for m in MODES}
        for (value,) in rows:
            for m in value.split(","):
                if m in free_by_mode:
                    free_by_mode[m] += 1
        return {
            "users": users,
            "users_with_free": len(rows),
            "free_total": sum(free_by_mode.values()),
            "free_by_mode": free_by_mode,
            "orders": orders,
            "orders_sum": orders_sum,
            "orders_by_tariff": by_tariff,
        }
