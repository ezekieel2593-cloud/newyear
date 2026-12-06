"""Админ-команды. Доступны только пользователю с ADMIN_ID."""
from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import Message

from bot.config import get_settings
from bot.database import Database

router = Router(name="admin")
router.message.filter(F.from_user.id == get_settings().admin_id)


@router.message(Command("stats"))
async def cmd_stats(message: Message, db: Database) -> None:
    s = await db.stats()
    free = s["free_by_mode"]
    tariffs = s["orders_by_tariff"]
    await message.answer(
        "📊 <b>Статистика</b>\n\n"
        f"👥 Всего пользователей: <b>{s['users']}</b>\n"
        f"🎁 Бесплатных расчётов: <b>{s['free_total']}</b> (у {s['users_with_free']} польз.)\n"
        f"   🔮 Матрица: {free['matrix']} · 🌌 Астро: {free['astro']} · ✨ Комбо: {free['combo']}\n"
        f"🧾 Создано заказов: <b>{s['orders']}</b> на {s['orders_sum']} ₽\n"
        f"   matrix: {tariffs.get('matrix_2027', 0)} · astro: {tariffs.get('astro_2027', 0)} · "
        f"combo: {tariffs.get('combo_2027', 0)} · duo: {tariffs.get('duo_2027', 0)}"
    )
