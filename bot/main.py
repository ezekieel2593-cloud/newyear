"""Точка входа: python -m bot.main"""
from __future__ import annotations

import asyncio
import contextlib
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, BotCommandScopeDefault

from bot.config import get_settings
from bot.database import Database
from bot.handlers import admin, menu, payment, start
from bot.services.delivery import Delivery
from bot.services.llm_service import LLMService
from bot.services.payment_service import PaymentService
from bot.services.pdf_service import PdfService


BOT_COMMANDS = [
    BotCommand(command="start", description="Главное меню"),
    BotCommand(command="calc", description="Новый расчёт на 2027 год"),
    BotCommand(command="tariffs", description="Полные PDF-прогнозы"),
    BotCommand(command="promo", description="Активировать промокод"),
]


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = get_settings()

    db = Database(settings.db_path)
    await db.init()

    llm = LLMService(settings.llm_api_key, settings.llm_base_url, settings.llm_model)
    if settings.llm_enabled:
        logging.info("LLM включён: %s через %s", settings.llm_model, settings.llm_base_url)
    else:
        logging.warning("LLM_API_KEY пустой: тексты будут шаблонными, без ИИ")
    if not settings.llm_enabled:
        logging.warning("LLM_API_KEY не задан: используется шаблонный fallback")

    bot = Bot(settings.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))

    bot_username = settings.bot_username
    if not bot_username:
        bot_username = (await bot.get_me()).username or ""
        logging.info("BOT_USERNAME не задан, взят из Telegram: @%s", bot_username)

    payments = PaymentService(settings.yookassa_shop_id, settings.yookassa_secret_key, bot_username)
    if not payments.enabled:
        logging.warning("ЮKassa не настроена: оплата недоступна (YOOKASSA_SHOP_ID / YOOKASSA_SECRET_KEY)")
    pdf = PdfService(settings.pdf_dir, bot_username)
    delivery = Delivery(db, llm, pdf, payments, admin_id=settings.admin_id)

    dp = Dispatcher(storage=MemoryStorage(), db=db, llm=llm, payments=payments, delivery=delivery)
    # menu первым: кнопки нижнего меню работают в любом состоянии анкеты
    dp.include_routers(menu.router, admin.router, payment.router, start.router)
    await bot.set_my_commands(BOT_COMMANDS, scope=BotCommandScopeDefault())

    watcher = asyncio.create_task(delivery.watch_payments(bot)) if payments.enabled else None
    try:
        await bot.delete_webhook(drop_pending_updates=True)
        await dp.start_polling(bot)
    finally:
        if watcher:
            watcher.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await watcher
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
