"""Выдача оплаченных заказов: генерация PDF, отправка в Telegram, промокоды, фоновая проверка платежей."""
from __future__ import annotations

import asyncio
import logging
import secrets
from html import escape
from typing import Any

from aiogram import Bot
from aiogram.types import FSInputFile

from bot.database import Database
from bot.services.calculator import calculate_profile
from bot.services.llm_service import LLMService, mode_of_tariff
from bot.services.payment_service import PaymentService
from bot.services.pdf_service import PdfService
from bot.services.solar_service import attach_solar

log = logging.getLogger(__name__)

PROMO_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # без 0/O, 1/I
PAID_MESSAGE = "✅ Оплата прошла! Собираем ваш персональный PDF-гайд на 2027 год (займёт 30–60 секунд)..."
WATCH_INTERVAL = 10
WATCH_MAX_AGE_MIN = 30


def new_promo_code() -> str:
    return "NY27-" + "".join(secrets.choice(PROMO_ALPHABET) for _ in range(6))


def normalize_promo(code: str) -> str:
    code = code.strip().upper().replace(" ", "")
    if code.startswith("PROMO_"):
        code = code[6:]
    return code


def profile_ready(user: dict | None) -> bool:
    return bool(user and user.get("birth_date") and user.get("arcana_year"))


def friend_profile(name: str, birth_date: str) -> dict[str, Any]:
    calc = calculate_profile(birth_date)
    return {"full_name": name, "birth_date": birth_date, "birth_time": None, "birth_city": None, **calc}


class Delivery:
    def __init__(self, db: Database, llm: LLMService, pdf: PdfService, payments: PaymentService,
                 admin_id: int = 0) -> None:
        self.db = db
        self.llm = llm
        self.pdf = pdf
        self.payments = payments
        self.admin_id = admin_id
        self._tasks: set[asyncio.Task] = set()
        self._in_progress: set[int] = set()

    # ---------- выдача ----------
    async def _send_report(self, bot: Bot, chat_id: int, profile: dict, tariff: str, order_id: int,
                           caption: str) -> None:
        if mode_of_tariff(tariff) != "matrix":
            # Один расчёт Соляра 2027 на отчёт: его же видят и LLM-промпт, и таблица в PDF
            profile = await attach_solar(profile)
        text = await self.llm.generate_full_report(profile, tariff)
        path = await self.pdf.render_report(profile, tariff, text, order_id)
        await bot.send_document(chat_id, FSInputFile(path, filename=path.name), caption=caption)

    async def deliver(self, bot: Bot, order_id: int) -> None:
        """Генерирует и отправляет PDF по заказу. Бросает исключение при ошибке."""
        if order_id in self._in_progress:
            return
        self._in_progress.add(order_id)
        try:
            order = await self.db.get_order(order_id)
            if not order:
                raise ValueError(f"order {order_id} not found")
            if order["status"] == "delivered":
                return
            uid, tariff = order["user_id"], order["tariff"]
            user = await self.db.get_user(uid) or {}
            await bot.send_chat_action(uid, "upload_document")

            if tariff == "gift_2027":
                await self._deliver_gift(bot, order, user)
            elif tariff == "duo_2027":
                if not profile_ready(user):
                    raise ValueError("buyer profile is empty")
                friend = friend_profile(order["friend_name"], order["friend_birth_date"])
                await asyncio.gather(
                    self._send_report(bot, uid, user, "combo_2027", order_id,
                                      f"✨ {escape(user.get('full_name') or '')}, твой персональный гайд на 2027 год"),
                    self._send_report(bot, uid, friend, "combo_2027", order_id,
                                      f"👯‍♀️ Гайд на 2027 год для {escape(friend['full_name'])}. Перешли его подруге 💌"),
                )
            else:
                if not profile_ready(user):
                    raise ValueError("buyer profile is empty")
                await self._send_report(bot, uid, user, tariff, order_id,
                                        "✨ Твой персональный гайд на 2027 год готов! Сохрани его 💫")

            await self.db.mark_delivered(order_id)
            await bot.send_message(
                uid,
                "💫 Спасибо, что ты с нами! Если гайд откликнулся, поделись ботом с подругой: "
                "ей тоже доступен бесплатный мини-разбор.",
            )
        finally:
            self._in_progress.discard(order_id)

    async def _deliver_gift(self, bot: Bot, order: dict, user: dict) -> None:
        promo = await self.db.get_promo_by_order(order["id"])
        if promo:
            code = promo["code"]
        else:
            code = new_promo_code()
            await self.db.create_promo(code, order["id"], order["user_id"], "combo_2027")
        giver = user.get("full_name") or "друга"
        friend = order.get("friend_name") or "Дорогой друг"
        path = await self.pdf.render_certificate(friend, giver, code, order["id"])
        link = f"https://t.me/{self.pdf.bot_username}?start=promo_{code}" if self.pdf.bot_username else ""
        await bot.send_document(
            order["user_id"],
            FSInputFile(path, filename=path.name),
            caption=(
                f"🎁 Подарочный сертификат для {escape(friend)} готов!\n\n"
                f"Промокод: <code>{code}</code>\n"
                + (f"Ссылка для активации: {link}\n" if link else "")
                + "Перешли сертификат другу: он активирует полный Комбо-разбор бесплатно."
            ),
        )

    async def deliver_safe(self, bot: Bot, order_id: int) -> bool:
        """Выдача с обработкой ошибок: уведомляет пользователя и админа."""
        try:
            await self.deliver(bot, order_id)
            return True
        except Exception as e:  # noqa: BLE001
            log.exception("Delivery failed for order %s", order_id)
            order = await self.db.get_order(order_id)
            if order:
                try:
                    await bot.send_message(
                        order["user_id"],
                        "⏳ Оплата получена, но при сборке PDF произошла задержка. "
                        "Мы уже разбираемся и пришлём гайд в ближайшее время 🙏",
                    )
                except Exception:  # noqa: BLE001
                    pass
            if self.admin_id:
                try:
                    await bot.send_message(
                        self.admin_id,
                        f"⚠️ Ошибка выдачи заказа №{order_id}: {escape(str(e))[:300]}\n"
                        f"Повторить: <code>/redeliver {order_id}</code>",
                    )
                except Exception:  # noqa: BLE001
                    pass
            return False

    # ---------- оплата ----------
    async def handle_paid(self, bot: Bot, order_id: int) -> bool:
        """Переводит заказ в paid (один раз) и запускает выдачу. True, если именно этот вызов обработал оплату."""
        if not await self.db.mark_paid(order_id):
            return False
        order = await self.db.get_order(order_id)
        await bot.send_message(order["user_id"], PAID_MESSAGE)
        if self.admin_id:
            try:
                await bot.send_message(
                    self.admin_id, f"💰 Оплачен заказ №{order_id}: {order['tariff']}, {order['amount']} ₽"
                )
            except Exception:  # noqa: BLE001
                pass
        self.spawn(self.deliver_safe(bot, order_id))
        return True

    async def check_order(self, bot: Bot, order: dict) -> str | None:
        """Проверяет платёж в ЮKassa и обрабатывает результат. Возвращает статус платежа."""
        status = await self.payments.get_status(order["payment_id"])
        if status == "succeeded":
            await self.handle_paid(bot, order["id"])
        elif status == "canceled":
            await self.db.set_order_status(order["id"], "canceled", only_if="pending")
        return status

    def spawn(self, coro) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def watch_payments(self, bot: Bot) -> None:
        """Фоновая задача: раз в 10 секунд проверяет неоплаченные заказы младше 30 минут."""
        log.info("Payment watcher started")
        while True:
            try:
                for order in await self.db.pending_orders(WATCH_MAX_AGE_MIN):
                    await self.check_order(bot, order)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                log.exception("Payment watcher iteration failed")
            await asyncio.sleep(WATCH_INTERVAL)

    # ---------- промокоды ----------
    async def redeem_promo(self, bot: Bot, user_id: int, code: str) -> str:
        """Активирует промокод. Возвращает: ok / not_found / used / need_profile."""
        code = normalize_promo(code)
        promo = await self.db.get_promo(code)
        if not promo:
            return "not_found"
        if promo["used_by"] is not None:
            return "used" if promo["used_by"] != user_id else "already_yours"
        user = await self.db.get_user(user_id)
        if not profile_ready(user):
            await self.db.set_pending_promo(user_id, code)
            return "need_profile"
        if not await self.db.redeem_promo(code, user_id):
            return "used"
        await self.db.set_pending_promo(user_id, None)
        order_id = await self.db.create_order(user_id, promo["tariff"], 0, status="paid")
        await bot.send_message(
            user_id, "🎁 Промокод активирован! Собираем твой персональный PDF-гайд на 2027 год (30–60 секунд)..."
        )
        self.spawn(self.deliver_safe(bot, order_id))
        try:
            await bot.send_message(promo["owner_id"], "💌 Твой подарочный сертификат только что активировали!")
        except Exception:  # noqa: BLE001
            pass
        return "ok"
