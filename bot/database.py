"""Слой работы с SQLite через aiosqlite."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import aiosqlite

MODES = ("matrix", "astro", "combo")

# Статусы заказа: pending → paid → delivered; также canceled / failed
PAID_STATUSES = ("paid", "delivered")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id         INTEGER PRIMARY KEY,
    username        TEXT,
    full_name       TEXT,
    birth_date      TEXT,
    birth_time      TEXT,
    birth_city      TEXT,
    solar_city      TEXT,
    zodiac_sign     TEXT,
    arcana_personal INTEGER,
    arcana_year     INTEGER,
    arcana_finance  INTEGER,
    arcana_love     INTEGER,
    selected_mode   TEXT,
    free_used       TEXT NOT NULL DEFAULT '',
    pending_promo   TEXT,
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id           INTEGER NOT NULL REFERENCES users(user_id),
    tariff            TEXT NOT NULL,
    amount            INTEGER NOT NULL,
    status            TEXT NOT NULL DEFAULT 'pending',
    payment_id        TEXT,
    payment_url       TEXT,
    friend_name       TEXT,
    friend_birth_date TEXT,
    paid_at           TEXT,
    delivered_at      TEXT,
    created_at        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS promo_codes (
    code       TEXT PRIMARY KEY,
    order_id   INTEGER REFERENCES orders(id),
    owner_id   INTEGER NOT NULL,
    tariff     TEXT NOT NULL DEFAULT 'combo_2027',
    used_by    INTEGER,
    used_at    TEXT,
    created_at TEXT NOT NULL
);
"""

_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_orders_user ON orders(user_id);
CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status);
"""

# Колонки, добавленные после первой версии: докатываются на существующие базы
_MIGRATIONS = {
    "users": {"pending_promo": "TEXT", "solar_city": "TEXT"},
    "orders": {
        "payment_id": "TEXT",
        "payment_url": "TEXT",
        "friend_name": "TEXT",
        "friend_birth_date": "TEXT",
        "paid_at": "TEXT",
        "delivered_at": "TEXT",
    },
}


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
            await self._drop_old_tariff_check(db)
            for table, columns in _MIGRATIONS.items():
                async with db.execute(f"PRAGMA table_info({table})") as cur:
                    existing = {row[1] for row in await cur.fetchall()}
                for col, col_type in columns.items():
                    if col not in existing:
                        await db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}")
            await db.executescript(_INDEXES)
            await db.commit()

    @staticmethod
    async def _drop_old_tariff_check(db: aiosqlite.Connection) -> None:
        """В базе Этапа 1 был CHECK на tariff без gift_2027: пересоздаём таблицу orders."""
        async with db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='orders'") as cur:
            row = await cur.fetchone()
        if not row or "CHECK" not in row[0]:
            return
        await db.executescript(
            """
            ALTER TABLE orders RENAME TO orders_old;
            CREATE TABLE orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(user_id),
                tariff TEXT NOT NULL,
                amount INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                payment_id TEXT, payment_url TEXT, friend_name TEXT, friend_birth_date TEXT,
                paid_at TEXT, delivered_at TEXT,
                created_at TEXT NOT NULL
            );
            INSERT INTO orders (id, user_id, tariff, amount, status, created_at)
                SELECT id, user_id, tariff, amount, status, created_at FROM orders_old;
            DROP TABLE orders_old;
            """
        )

    async def _fetchone(self, sql: str, params: tuple = ()) -> dict[str, Any] | None:
        async with self._connect() as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(sql, params) as cur:
                row = await cur.fetchone()
        return dict(row) if row else None

    async def _fetchall(self, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
        async with self._connect() as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(sql, params) as cur:
                rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def _execute(self, sql: str, params: tuple = ()) -> int:
        """Выполняет запрос и возвращает число изменённых строк."""
        async with self._connect() as db:
            cur = await db.execute(sql, params)
            await db.commit()
            return cur.rowcount

    # ---------- users ----------
    async def ensure_user(self, user_id: int, username: str | None, full_name: str | None) -> None:
        await self._execute(
            """INSERT INTO users (user_id, username, full_name, created_at)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(user_id) DO UPDATE SET username = excluded.username""",
            (user_id, username, full_name, _now()),
        )

    async def get_user(self, user_id: int) -> dict[str, Any] | None:
        return await self._fetchone("SELECT * FROM users WHERE user_id = ?", (user_id,))

    async def save_profile(self, user_id: int, **fields: Any) -> None:
        allowed = {
            "full_name", "birth_date", "birth_time", "birth_city", "solar_city", "zodiac_sign",
            "arcana_personal", "arcana_year", "arcana_finance", "arcana_love", "selected_mode",
        }
        data = {k: v for k, v in fields.items() if k in allowed}
        if not data:
            return
        sets = ", ".join(f"{k} = ?" for k in data)
        await self._execute(f"UPDATE users SET {sets} WHERE user_id = ?", (*data.values(), user_id))

    async def get_free_used(self, user_id: int) -> set[str]:
        user = await self.get_user(user_id)
        if not user or not user.get("free_used"):
            return set()
        return {m for m in user["free_used"].split(",") if m}

    async def mark_free_used(self, user_id: int, mode: str) -> None:
        used = await self.get_free_used(user_id)
        used.add(mode)
        value = ",".join(m for m in MODES if m in used)
        await self._execute("UPDATE users SET free_used = ? WHERE user_id = ?", (value, user_id))

    async def set_pending_promo(self, user_id: int, code: str | None) -> None:
        await self._execute("UPDATE users SET pending_promo = ? WHERE user_id = ?", (code, user_id))

    # ---------- orders ----------
    async def create_order(
        self,
        user_id: int,
        tariff: str,
        amount: int,
        status: str = "pending",
        friend_name: str | None = None,
        friend_birth_date: str | None = None,
    ) -> int:
        async with self._connect() as db:
            cur = await db.execute(
                """INSERT INTO orders (user_id, tariff, amount, status, friend_name, friend_birth_date,
                                       paid_at, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (user_id, tariff, amount, status, friend_name, friend_birth_date,
                 _now() if status == "paid" else None, _now()),
            )
            await db.commit()
            return int(cur.lastrowid)

    async def get_order(self, order_id: int) -> dict[str, Any] | None:
        return await self._fetchone("SELECT * FROM orders WHERE id = ?", (order_id,))

    async def set_payment(self, order_id: int, payment_id: str, payment_url: str) -> None:
        await self._execute(
            "UPDATE orders SET payment_id = ?, payment_url = ? WHERE id = ?",
            (payment_id, payment_url, order_id),
        )

    async def pending_orders(self, max_age_minutes: int = 30) -> list[dict[str, Any]]:
        since = (datetime.now(timezone.utc) - timedelta(minutes=max_age_minutes)).isoformat(timespec="seconds")
        return await self._fetchall(
            """SELECT * FROM orders
               WHERE status = 'pending' AND payment_id IS NOT NULL AND created_at >= ?
               ORDER BY id""",
            (since,),
        )

    async def mark_paid(self, order_id: int) -> bool:
        """Атомарно переводит pending → paid. True только у того, кто перевёл первым."""
        changed = await self._execute(
            "UPDATE orders SET status = 'paid', paid_at = ? WHERE id = ? AND status = 'pending'",
            (_now(), order_id),
        )
        return changed == 1

    async def mark_delivered(self, order_id: int) -> None:
        await self._execute(
            "UPDATE orders SET status = 'delivered', delivered_at = ? WHERE id = ?", (_now(), order_id)
        )

    async def set_order_status(self, order_id: int, status: str, only_if: str | None = None) -> bool:
        if only_if:
            n = await self._execute(
                "UPDATE orders SET status = ? WHERE id = ? AND status = ?", (status, order_id, only_if)
            )
        else:
            n = await self._execute("UPDATE orders SET status = ? WHERE id = ?", (status, order_id))
        return n == 1

    # ---------- promo codes ----------
    async def create_promo(self, code: str, order_id: int, owner_id: int, tariff: str = "combo_2027") -> None:
        await self._execute(
            "INSERT INTO promo_codes (code, order_id, owner_id, tariff, created_at) VALUES (?, ?, ?, ?, ?)",
            (code, order_id, owner_id, tariff, _now()),
        )

    async def get_promo(self, code: str) -> dict[str, Any] | None:
        return await self._fetchone("SELECT * FROM promo_codes WHERE code = ?", (code,))

    async def get_promo_by_order(self, order_id: int) -> dict[str, Any] | None:
        return await self._fetchone("SELECT * FROM promo_codes WHERE order_id = ?", (order_id,))

    async def redeem_promo(self, code: str, user_id: int) -> dict[str, Any] | None:
        """Атомарно гасит промокод. Возвращает запись промокода или None, если он не найден или уже использован."""
        changed = await self._execute(
            "UPDATE promo_codes SET used_by = ?, used_at = ? WHERE code = ? AND used_by IS NULL",
            (user_id, _now(), code),
        )
        return await self.get_promo(code) if changed == 1 else None

    # ---------- stats ----------
    async def stats(self) -> dict[str, Any]:
        users = (await self._fetchone("SELECT COUNT(*) AS n FROM users"))["n"]
        rows = await self._fetchall("SELECT free_used FROM users WHERE free_used != ''")
        orders = await self._fetchone("SELECT COUNT(*) AS n FROM orders")
        paid = await self._fetchone(
            "SELECT COUNT(*) AS n, COALESCE(SUM(amount), 0) AS s FROM orders "
            "WHERE status IN ('paid', 'delivered') AND amount > 0"
        )
        by_tariff = {
            r["tariff"]: r["n"]
            for r in await self._fetchall("SELECT tariff, COUNT(*) AS n FROM orders GROUP BY tariff")
        }
        promos = await self._fetchone(
            "SELECT COUNT(*) AS n, COUNT(used_by) AS used FROM promo_codes"
        )

        free_by_mode = {m: 0 for m in MODES}
        for r in rows:
            for m in r["free_used"].split(","):
                if m in free_by_mode:
                    free_by_mode[m] += 1
        return {
            "users": users,
            "users_with_free": len(rows),
            "free_total": sum(free_by_mode.values()),
            "free_by_mode": free_by_mode,
            "orders": orders["n"],
            "paid_orders": paid["n"],
            "revenue": paid["s"],
            "orders_by_tariff": by_tariff,
            "promos": promos["n"],
            "promos_used": promos["used"],
        }
