"""Покупка: выбор тарифа → (данные подруги / получателя) → платёж ЮKassa → проверка → выдача PDF."""
from __future__ import annotations

import logging
from html import escape

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.config import get_settings
from bot.database import Database
from bot.keyboards import inline as kb
from bot.services.calculator import parse_date
from bot.services.delivery import Delivery, profile_ready
from bot.services.payment_service import PaymentError, PaymentService
from bot.states import DuoFriend, GiftFriend, PromoInput
from bot.tariffs import NEEDS_PROFILE, TARIFF_DESCRIPTIONS, TARIFF_TITLES, TARIFFS, tariff_price
from bot.texts import NEED_PROFILE, PROMO_RESULTS

log = logging.getLogger(__name__)
router = Router(name="payment")

ADMIN_TEST_MARK = "admin_test"
ADMIN_TEST_MESSAGE = "🛠 Режим админа: оплата пропущена, собираю ваш PDF-гайд на 2027 год..."
VIP_TEST_MARK = "vip_test"
VIP_TEST_MESSAGE = "💎 VIP-доступ: оплата не требуется, собираю ваш PDF-гайд на 2027 год (30–60 секунд)..."


async def _create_checkout(
    message: Message,
    user_id: int,
    tariff: str,
    db: Database,
    payments: PaymentService,
    delivery: Delivery,
    friend_name: str | None = None,
    friend_birth_date: str | None = None,
    username: str | None = None,
) -> None:
    """Создаёт заказ и платёж ЮKassa, отправляет экран оплаты.
    Для админа и VIP (is_free_access): выдача без оплаты."""
    settings = get_settings()
    if settings.is_free_access(user_id, username):
        # Без ЮKassa. Пометка admin_test / vip_test в payment_id, сумма 0, чтобы не искажать выручку.
        is_admin = settings.is_admin(user_id)
        order_id = await db.create_order(user_id, tariff, 0, status="paid", friend_name=friend_name,
                                         friend_birth_date=friend_birth_date)
        await db.set_payment(order_id, ADMIN_TEST_MARK if is_admin else VIP_TEST_MARK, "")
        await message.answer(ADMIN_TEST_MESSAGE if is_admin else VIP_TEST_MESSAGE)
        log.info("Free access order %s: user=%s @%s tariff=%s", order_id, user_id, username, tariff)
        delivery.spawn(delivery.deliver_safe(message.bot, order_id))
        return

    price = tariff_price(tariff)
    if not payments.enabled:
        await message.answer(
            "⏳ Онлайн-оплата временно недоступна. Попробуй чуть позже, мы уже чиним 🙏",
            reply_markup=kb.cancel_to_tariffs(),
        )
        return

    order_id = await db.create_order(user_id, tariff, price, friend_name=friend_name,
                                     friend_birth_date=friend_birth_date)
    try:
        created = await payments.create(
            order_id, price, f"Код 2027: {TARIFF_TITLES[tariff]} (заказ №{order_id})", user_id
        )
    except PaymentError:
        await db.set_order_status(order_id, "failed")
        await message.answer(
            "😔 Не удалось создать платёж. Попробуй ещё раз через минуту.",
            reply_markup=kb.cancel_to_tariffs(),
        )
        return
    await db.set_payment(order_id, created.payment_id, created.confirmation_url)

    extra = ""
    if friend_name and friend_birth_date:
        extra = f"\n👯‍♀️ Второй гайд: <b>{escape(friend_name)}</b>, {friend_birth_date}"
    elif friend_name:
        extra = f"\n🎁 Сертификат для: <b>{escape(friend_name)}</b>"
    await message.answer(
        f"🧾 <b>Заказ №{order_id}: {TARIFF_TITLES[tariff]}</b>\n"
        f"Стоимость: <b>{price} ₽</b>{extra}\n\n"
        f"{TARIFF_DESCRIPTIONS[tariff]}\n\n"
        "💳 Нажми «Оплатить» и оплати через СБП или картой любого банка РФ.\n"
        "📩 Сразу после оплаты PDF придёт в этот чат автоматически (обычно 30–60 секунд).\n\n"
        "Если что-то пошло не так, нажми «Я оплатил — проверить платёж».",
        reply_markup=kb.checkout(order_id, created.confirmation_url),
    )


# ---------------- выбор тарифа ----------------
@router.callback_query(F.data.startswith("buy:"))
async def buy(call: CallbackQuery, state: FSMContext, db: Database, payments: PaymentService,
              delivery: Delivery) -> None:
    tariff = call.data.split(":", 1)[1]
    if tariff not in TARIFFS:
        await call.answer()
        return
    u = call.from_user
    await db.ensure_user(u.id, u.username, u.full_name)
    await state.clear()
    await call.answer()

    user = await db.get_user(u.id)
    if tariff in NEEDS_PROFILE and not profile_ready(user):
        await call.message.answer(NEED_PROFILE, reply_markup=kb.main_menu())
        return

    if tariff == "duo_2027":
        await state.set_state(DuoFriend.name)
        await call.message.answer(
            "👯‍♀️ <b>Для себя + подруги</b>\n\nКак зовут подругу? Это имя будет на обложке её гайда.",
            reply_markup=kb.cancel_to_tariffs(),
        )
        return
    if tariff == "gift_2027":
        await state.set_state(GiftFriend.name)
        await call.message.answer(
            "🎁 <b>Подарочный сертификат</b>\n\nКак зовут получателя подарка? Имя будет на сертификате.",
            reply_markup=kb.cancel_to_tariffs(),
        )
        return

    await _create_checkout(call.message, u.id, tariff, db, payments, delivery, username=u.username)


# ---------------- данные подруги (duo) ----------------
@router.message(DuoFriend.name, F.text)
async def duo_name(message: Message, state: FSMContext) -> None:
    name = message.text.strip()
    if not (1 <= len(name) <= 50) or name.startswith("/"):
        await message.answer("Напиши, пожалуйста, имя подруги (до 50 символов) 🙂")
        return
    await state.update_data(friend_name=name)
    await state.set_state(DuoFriend.birth_date)
    await message.answer(
        f"📅 Дата рождения {escape(name)} в формате <b>ДД.ММ.ГГГГ</b> (например <code>21.06.1996</code>):",
        reply_markup=kb.cancel_to_tariffs(),
    )


@router.message(DuoFriend.birth_date, F.text)
async def duo_date(message: Message, state: FSMContext, db: Database, payments: PaymentService,
                   delivery: Delivery) -> None:
    value = message.text.strip().replace("/", ".").replace("-", ".")
    try:
        d = parse_date(value)
    except ValueError:
        await message.answer("⚠️ Нужен формат <b>ДД.ММ.ГГГГ</b>, например <code>21.06.1996</code>")
        return
    data = await state.get_data()
    await state.clear()
    await _create_checkout(message, message.from_user.id, "duo_2027", db, payments, delivery,
                           friend_name=data["friend_name"], friend_birth_date=d.strftime("%d.%m.%Y"),
                           username=message.from_user.username)


# ---------------- получатель сертификата (gift) ----------------
@router.message(GiftFriend.name, F.text)
async def gift_name(message: Message, state: FSMContext, db: Database, payments: PaymentService,
                    delivery: Delivery) -> None:
    name = message.text.strip()
    if not (1 <= len(name) <= 50) or name.startswith("/"):
        await message.answer("Напиши, пожалуйста, имя получателя (до 50 символов) 🙂")
        return
    await state.clear()
    await _create_checkout(message, message.from_user.id, "gift_2027", db, payments, delivery, friend_name=name,
                           username=message.from_user.username)


@router.message(DuoFriend.name)
@router.message(DuoFriend.birth_date)
@router.message(GiftFriend.name)
@router.message(PromoInput.code)
async def non_text(message: Message) -> None:
    await message.answer("Пожалуйста, ответь текстом ✍️")


# ---------------- проверка платежа ----------------
@router.callback_query(F.data.startswith("check:"))
async def check_payment(call: CallbackQuery, db: Database, delivery: Delivery) -> None:
    try:
        order_id = int(call.data.split(":", 1)[1])
    except ValueError:
        await call.answer()
        return
    order = await db.get_order(order_id)
    if not order or order["user_id"] != call.from_user.id:
        await call.answer("Заказ не найден", show_alert=True)
        return

    if order["status"] in ("paid", "delivered"):
        await call.answer("✅ Этот заказ уже оплачен. PDF отправлен или придёт в течение минуты.", show_alert=True)
        return
    if order["status"] in ("canceled", "failed") or not order["payment_id"]:
        await call.answer("Платёж отменён. Выбери тариф заново, чтобы создать новый.", show_alert=True)
        return

    status = await delivery.check_order(call.message.bot, order)
    if status == "succeeded":
        await call.answer("✅ Оплата найдена!")
    elif status == "canceled":
        await call.answer("❌ Платёж отменён. Выбери тариф заново, чтобы оплатить.", show_alert=True)
    elif status is None:
        await call.answer("Не удалось связаться с платёжной системой. Попробуй через минуту.", show_alert=True)
    else:
        await call.answer(
            "⏳ Оплата пока не поступила. Если ты уже оплатил(-а), подожди минуту: бот проверит автоматически.",
            show_alert=True,
        )


@router.callback_query(F.data == "nav:tariffs")
async def back_to_tariffs(call: CallbackQuery, state: FSMContext, db: Database) -> None:
    await state.clear()
    user = await db.get_user(call.from_user.id)
    if profile_ready(user) and user.get("selected_mode"):
        await call.message.answer("Выбери тариф полного прогноза на 2027 год 👇",
                                  reply_markup=kb.purchase(user["selected_mode"]))
    else:
        await call.message.answer("💎 Выбери тариф 👇", reply_markup=kb.tariffs_menu())
    await call.answer()


# ---------------- промокод ----------------
@router.callback_query(F.data == "menu:promo")
async def promo_start(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(PromoInput.code)
    await call.message.answer("🎟 Введи промокод из подарочного сертификата (например <code>NY27-AB3CDE</code>):",
                              reply_markup=kb.back_to_menu())
    await call.answer()


@router.message(Command("promo"))
async def promo_command(message: Message, state: FSMContext, db: Database, delivery: Delivery) -> None:
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await state.set_state(PromoInput.code)
        await message.answer("🎟 Введи промокод:", reply_markup=kb.back_to_menu())
        return
    await _apply_promo(message, state, db, delivery, parts[1])


@router.message(PromoInput.code, F.text)
async def promo_input(message: Message, state: FSMContext, db: Database, delivery: Delivery) -> None:
    await _apply_promo(message, state, db, delivery, message.text)


async def _apply_promo(message: Message, state: FSMContext, db: Database, delivery: Delivery, code: str) -> None:
    from bot.handlers.start import ask_name  # локальный импорт: избегаем цикла

    u = message.from_user
    await db.ensure_user(u.id, u.username, u.full_name)
    await state.clear()
    result = await delivery.redeem_promo(message.bot, u.id, code)
    if result == "ok":
        return
    await message.answer(PROMO_RESULTS[result])
    if result == "need_profile":
        await ask_name(message, state)
