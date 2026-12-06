"""Основной сценарий: меню → сбор данных → выбор направления → мини-прогноз."""
from __future__ import annotations

import re
from html import escape

from aiogram import F, Router
from aiogram.filters import CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.config import get_settings
from bot.database import Database
from bot.keyboards import inline as kb
from bot.keyboards.reply import main_reply
from bot.services.calculator import ARCANA, ZODIAC_EMOJI, calculate_profile, parse_date
from bot.services.delivery import Delivery, profile_ready
from bot.services.llm_service import LLMService
from bot.states import Profile
from bot.texts import NEED_PROFILE, PDF_CONTENTS, PROMO_RESULTS, WELCOME

router = Router(name="start")

TIME_RE = re.compile(r"^([01]?\d|2[0-3])[:.\- ]([0-5]\d)$")


async def ask_name(message: Message, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(Profile.name)
    await message.answer("✍️ <b>Шаг 1 из 4.</b> Как тебя зовут?")


# ---------------- меню ----------------
@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext, command: CommandObject, db: Database,
                    delivery: Delivery) -> None:
    await state.clear()
    u = message.from_user
    await db.ensure_user(u.id, u.username, u.full_name)

    # Deep link: t.me/<bot>?start=promo_<CODE>
    if command.args and command.args.lower().startswith("promo_"):
        result = await delivery.redeem_promo(message.bot, u.id, command.args)
        if result == "ok":
            return
        await message.answer(PROMO_RESULTS[result])
        if result == "need_profile":
            await ask_name(message, state)
            return

    await send_welcome(message)


# ---------------- общие экраны (используются и inline-кнопками, и нижним меню) ----------------
async def send_welcome(message: Message) -> None:
    # Нижнее меню крепится к приветствию, inline-меню идёт следующим сообщением
    await message.answer(WELCOME, reply_markup=main_reply())
    await message.answer("С чего начнём? 👇", reply_markup=kb.main_menu())


async def send_tariffs(message: Message) -> None:
    s = get_settings()
    text = (
        PDF_CONTENTS
        + "\n💎 <b>Тарифы</b>\n\n"
        f"🔮 <b>Матрица 2027</b>: {s.price_single} ₽\n"
        f"🌌 <b>Астрология 2027</b>: {s.price_single} ₽\n"
        f"✨ <b>Комбо 2-в-1</b> (синтез обеих систем): <b>{s.price_combo} ₽</b> 🔥 самый популярный\n"
        f"👯‍♀️ <b>Для себя + подруги</b> (2 именных Комбо-PDF): {s.price_duo} ₽, "
        f"выгода {2 * s.price_combo - s.price_duo} ₽\n"
        f"🎁 <b>Подарочный сертификат</b> (Комбо для друга): {s.price_gift} ₽\n"
    )
    await message.answer(text, reply_markup=kb.tariffs_menu())


async def send_gift(message: Message) -> None:
    text = (
        "🎁 <b>Прогноз на 2027 год в подарок</b>\n\n"
        "Отличный подарок на Новый год или день рождения!\n\n"
        "🎟 <b>Подарочный сертификат</b>: красивый именной PDF с промокодом. Друг сам введёт свои данные "
        "и получит полный Комбо-разбор.\n\n"
        "👯‍♀️ <b>Для себя + подруги</b>: два именных Комбо-PDF сразу, нужны имя и дата рождения подруги."
    )
    await message.answer(text, reply_markup=kb.gift_menu())


async def send_modes_or_calc(message: Message, state: FSMContext, db: Database, user_id: int) -> None:
    """Есть данные: сразу выбор направления. Нет: мягко переводим на анкету."""
    user = await db.get_user(user_id)
    if profile_ready(user):
        await state.clear()
        await message.answer(
            "Выбери направление прогноза на 2027 год 👇",
            reply_markup=kb.modes(await db.get_free_used(user_id)),
        )
        return
    await message.answer(
        "🌙 Чтобы открыть прогноз, мне нужны твои данные: имя, дата, время и город рождения. "
        "Это займёт меньше минуты ✨"
    )
    await ask_name(message, state)


@router.callback_query(F.data == "nav:menu")
async def nav_menu(call: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await call.message.answer("С чего начнём? 👇", reply_markup=kb.main_menu())
    await call.answer()


@router.callback_query(F.data == "menu:tariffs")
async def menu_tariffs(call: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await send_tariffs(call.message)
    await call.answer()


@router.callback_query(F.data == "menu:gift")
async def menu_gift(call: CallbackQuery) -> None:
    await send_gift(call.message)
    await call.answer()


# ---------------- сбор данных (FSM) ----------------
@router.callback_query(F.data.in_({"menu:calc", "nav:edit"}))
async def start_calc(call: CallbackQuery, state: FSMContext, db: Database) -> None:
    u = call.from_user
    await db.ensure_user(u.id, u.username, u.full_name)
    await ask_name(call.message, state)
    await call.answer()


@router.message(Profile.name, F.text)
async def step_name(message: Message, state: FSMContext) -> None:
    name = message.text.strip()
    if not (1 <= len(name) <= 50) or name.startswith("/"):
        await message.answer("Напиши, пожалуйста, имя (до 50 символов) 🙂")
        return
    await state.update_data(full_name=name)
    await state.set_state(Profile.birth_date)
    await message.answer(
        f"Приятно познакомиться, {escape(name)}! ✨\n\n"
        "📅 <b>Шаг 2 из 4.</b> Введи дату рождения в формате <b>ДД.ММ.ГГГГ</b>\n"
        "Например: <code>14.03.1995</code>"
    )


@router.message(Profile.birth_date, F.text)
async def step_date(message: Message, state: FSMContext) -> None:
    value = message.text.strip().replace("/", ".").replace("-", ".")
    try:
        d = parse_date(value)
    except ValueError:
        await message.answer(
            "⚠️ Не получилось распознать дату. Нужен формат <b>ДД.ММ.ГГГГ</b>, "
            "например <code>14.03.1995</code>"
        )
        return
    await state.update_data(birth_date=d.strftime("%d.%m.%Y"))
    await state.set_state(Profile.birth_time)
    await message.answer(
        "🕰 <b>Шаг 3 из 4.</b> Введи время рождения в формате <b>ЧЧ:ММ</b> (например <code>08:45</code>).\n"
        "Оно уточняет астрологический прогноз. Если не знаешь, нажми кнопку ниже 👇",
        reply_markup=kb.unknown_time(),
    )


async def _ask_city(message: Message, state: FSMContext) -> None:
    await state.set_state(Profile.birth_city)
    await message.answer("🏙 <b>Шаг 4 из 4.</b> В каком городе ты родился(-ась)?")


@router.message(Profile.birth_time, F.text)
async def step_time(message: Message, state: FSMContext) -> None:
    m = TIME_RE.match(message.text.strip())
    if not m:
        await message.answer(
            "⚠️ Нужен формат <b>ЧЧ:ММ</b>, например <code>08:45</code>. Или нажми «Не знаю точное время».",
            reply_markup=kb.unknown_time(),
        )
        return
    await state.update_data(birth_time=f"{int(m.group(1)):02d}:{m.group(2)}")
    await _ask_city(message, state)


@router.callback_query(Profile.birth_time, F.data == "time:unknown")
async def step_time_unknown(call: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(birth_time=None)
    await call.answer("Хорошо, посчитаем без точного времени")
    await _ask_city(call.message, state)


@router.message(Profile.birth_city, F.text)
async def step_city(message: Message, state: FSMContext, db: Database, delivery: Delivery) -> None:
    city = message.text.strip()
    if not (2 <= len(city) <= 80) or city.startswith("/"):
        await message.answer("Напиши, пожалуйста, название города 🙂")
        return
    data = await state.get_data()
    await state.clear()

    calc = calculate_profile(data["birth_date"])
    u = message.from_user
    await db.ensure_user(u.id, u.username, u.full_name)
    await db.save_profile(
        u.id,
        full_name=data["full_name"],
        birth_date=data["birth_date"],
        birth_time=data.get("birth_time"),
        birth_city=city,
        zodiac_sign=calc["zodiac_sign"],
        arcana_personal=calc["arcana_personal"],
        arcana_year=calc["arcana_year"],
        arcana_finance=calc["arcana_finance"],
        arcana_love=calc["arcana_love"],
    )

    # Если пользователь пришёл по промокоду: сразу выдаём подарок
    user = await db.get_user(u.id)
    if user and user.get("pending_promo"):
        result = await delivery.redeem_promo(message.bot, u.id, user["pending_promo"])
        if result == "ok":
            return
        await db.set_pending_promo(u.id, None)
        await message.answer(PROMO_RESULTS.get(result, PROMO_RESULTS["not_found"]))

    year = ARCANA[calc["arcana_year"]]
    sign = calc["zodiac_sign"]
    free_used = await db.get_free_used(u.id)
    await message.answer(
        "✅ <b>Готово! Твой код 2027 рассчитан.</b>\n\n"
        f"{ZODIAC_EMOJI.get(sign, '✨')} Знак: <b>{sign}</b> (стихия {calc['element']})\n"
        f"🔮 Аркан 2027 года: <b>{calc['arcana_year']} «{year['name']}»</b>\n\n"
        "Выбери, через какую систему посмотреть твой год. "
        "Каждое направление один раз можно посмотреть <b>бесплатно</b>, так что можно сравнить 👇",
        reply_markup=kb.modes(free_used),
    )


# ---------------- выбор направления и мини-прогноз ----------------
@router.callback_query(F.data == "nav:modes")
async def nav_modes(call: CallbackQuery, db: Database) -> None:
    user = await db.get_user(call.from_user.id)
    if not profile_ready(user):
        await call.message.answer(NEED_PROFILE, reply_markup=kb.main_menu())
    else:
        await call.message.answer(
            "Выбери направление прогноза на 2027 год 👇",
            reply_markup=kb.modes(await db.get_free_used(call.from_user.id)),
        )
    await call.answer()


@router.callback_query(F.data.startswith("mode:"))
async def choose_mode(call: CallbackQuery, db: Database, llm: LLMService) -> None:
    mode = call.data.split(":", 1)[1]
    if mode not in kb.MODE_TITLES:
        await call.answer()
        return
    uid = call.from_user.id
    user = await db.get_user(uid)
    if not profile_ready(user):
        await call.message.answer(NEED_PROFILE, reply_markup=kb.main_menu())
        await call.answer()
        return

    await db.save_profile(uid, selected_mode=mode)
    free_used = await db.get_free_used(uid)
    title = kb.MODE_TITLES[mode]

    if mode in free_used:
        await call.message.answer(
            f"{title}\n\n"
            "Бесплатный мини-разбор по этому направлению ты уже получил(-а) 💫\n"
            "Полная картина 2027 года по месяцам, деньгам и любви есть в персональном PDF 👇",
            reply_markup=kb.purchase(mode),
        )
        await call.answer()
        return

    await call.answer("Составляю твой прогноз…")
    wait = await call.message.answer("🔭 Считываю энергии 2027 года… Это займёт несколько секунд.")
    await call.message.bot.send_chat_action(call.message.chat.id, "typing")
    text = await llm.generate_free_preview(user, mode)
    await db.mark_free_used(uid, mode)
    try:
        await wait.delete()
    except Exception:  # noqa: BLE001
        pass

    await call.message.answer(
        # text уже безопасный HTML (экранирован в LLMService, разрешён только <b>)
        f"<b>{title}: бесплатный мини-разбор</b>\n\n{text}\n\n"
        "👇 <b>Получи полный PDF-прогноз на 2027 год:</b>",
        reply_markup=kb.purchase(mode),
    )


@router.message(Profile.birth_date)
@router.message(Profile.birth_time)
@router.message(Profile.birth_city)
@router.message(Profile.name)
async def non_text(message: Message) -> None:
    await message.answer("Пожалуйста, ответь текстом ✍️")
