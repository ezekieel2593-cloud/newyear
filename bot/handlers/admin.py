"""Админ-команды. Доступны только пользователю с ADMIN_ID."""
from __future__ import annotations

from html import escape

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from bot.config import get_settings
from bot.database import Database
from bot.services.calculator import parse_date
from bot.services.delivery import Delivery, profile_ready
from bot.services.llm_service import LLMService
from bot.tariffs import NEEDS_PROFILE, TARIFFS

router = Router(name="admin")
router.message.filter(F.from_user.id == get_settings().admin_id)

GIFT_USAGE = (
    "Использование:\n"
    "<code>/gift &lt;user_id&gt; &lt;tariff&gt;</code>\n"
    "Тарифы: " + ", ".join(TARIFFS) + "\n\n"
    "Для duo_2027: <code>/gift 123 duo_2027 Маша 21.06.1996</code>\n"
    "Для gift_2027: <code>/gift 123 gift_2027 Имя получателя</code>\n"
    "Пользователь должен хотя бы раз нажать /start, для matrix/astro/combo/duo — заполнить анкету."
)


@router.message(Command("llm"))
async def cmd_llm(message: Message, llm: LLMService) -> None:
    await message.answer("⏳ Проверяю подключение к ИИ...")
    await message.answer(escape((await llm.diagnose())[:3500]))


@router.message(Command("stats"))
async def cmd_stats(message: Message, db: Database) -> None:
    s = await db.stats()
    free = s["free_by_mode"]
    t = s["orders_by_tariff"]
    await message.answer(
        "📊 <b>Статистика</b>\n\n"
        f"👥 Всего пользователей: <b>{s['users']}</b>\n"
        f"🎁 Бесплатных расчётов: <b>{s['free_total']}</b> (у {s['users_with_free']} польз.)\n"
        f"   🔮 Матрица: {free['matrix']} · 🌌 Астро: {free['astro']} · ✨ Комбо: {free['combo']}\n"
        f"🧾 Создано заказов: <b>{s['orders']}</b>\n"
        f"💰 Оплачено: <b>{s['paid_orders']}</b> на <b>{s['revenue']} ₽</b>\n"
        f"   matrix: {t.get('matrix_2027', 0)} · astro: {t.get('astro_2027', 0)} · combo: {t.get('combo_2027', 0)} · "
        f"duo: {t.get('duo_2027', 0)} · gift: {t.get('gift_2027', 0)}\n"
        f"🎟 Промокодов: {s['promos']} (активировано {s['promos_used']})"
    )


@router.message(Command("gift"))
async def cmd_gift(message: Message, command: CommandObject, db: Database, delivery: Delivery) -> None:
    """Выдать PDF без оплаты: /gift <user_id> <tariff> [имя] [дата]."""
    args = (command.args or "").split()
    if len(args) < 2 or not args[0].lstrip("-").isdigit() or args[1] not in TARIFFS:
        await message.answer(GIFT_USAGE)
        return
    user_id, tariff, rest = int(args[0]), args[1], args[2:]

    user = await db.get_user(user_id)
    if not user:
        await message.answer("Пользователь не найден: он должен хотя бы раз нажать /start в боте.")
        return
    if tariff in NEEDS_PROFILE and not profile_ready(user):
        await message.answer("У пользователя не заполнена анкета (имя, дата, время, город).")
        return

    friend_name = friend_date = None
    if tariff == "duo_2027":
        if len(rest) < 2:
            await message.answer(GIFT_USAGE)
            return
        friend_name, raw_date = " ".join(rest[:-1]), rest[-1]
        try:
            friend_date = parse_date(raw_date).strftime("%d.%m.%Y")
        except ValueError:
            await message.answer("Неверная дата подруги, нужен формат ДД.ММ.ГГГГ")
            return
    elif tariff == "gift_2027":
        friend_name = " ".join(rest) or "Дорогой друг"

    order_id = await db.create_order(user_id, tariff, 0, status="paid",
                                     friend_name=friend_name, friend_birth_date=friend_date)
    await message.answer(f"⏳ Заказ №{order_id} ({tariff}) создан, генерирую PDF для {user_id}…")
    ok = await delivery.deliver_safe(message.bot, order_id)
    await message.answer(f"✅ Заказ №{order_id} выдан." if ok else f"❌ Заказ №{order_id}: ошибка выдачи, см. логи.")


@router.message(Command("redeliver"))
async def cmd_redeliver(message: Message, command: CommandObject, db: Database, delivery: Delivery) -> None:
    """Повторная выдача оплаченного заказа: /redeliver <order_id>."""
    arg = (command.args or "").strip()
    if not arg.isdigit():
        await message.answer("Использование: <code>/redeliver &lt;order_id&gt;</code>")
        return
    order = await db.get_order(int(arg))
    if not order:
        await message.answer("Заказ не найден.")
        return
    if order["status"] not in ("paid", "delivered"):
        await message.answer(f"Заказ не оплачен (статус: {escape(order['status'])}).")
        return
    if order["status"] == "delivered":
        await db.set_order_status(order["id"], "paid")
    ok = await delivery.deliver_safe(message.bot, order["id"])
    await message.answer("✅ Отправлено повторно." if ok else "❌ Снова ошибка, см. логи.")
