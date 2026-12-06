"""Основной сценарий: меню → сбор данных → выбор направления → мини-прогноз → покупка."""
from __future__ import annotations

import re
from html import escape

from aiogram import F, Router
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.config import get_settings
from bot.database import Database
from bot.keyboards import inline as kb
from bot.services.calculator import ARCANA, ZODIAC_EMOJI, calculate_profile, parse_date
from bot.services.llm_service import TARIFF_TITLES, LLMService
from bot.states import Profile

router = Router(name="start")

TIME_RE = re.compile(r"^([01]?\d|2[0-3])[:.\- ]([0-5]\d)$")

WELCOME = (
    "🌟 <b>Код 2027 | Астро и Матрица</b>\n\n"
    "Каким будет твой 2027 год? Здесь Матрица судьбы и астрология сходятся в одном "
    "персональном прогнозе: любовь, деньги, карьера и 12 месяцев с точными подсказками.\n\n"
    "🎁 Начни с <b>бесплатного мини-разбора</b>. Он займёт 1 минуту."
)

PDF_CONTENTS = (
    "📖 <b>Что внутри PDF-прогноза на 2027 год</b>\n\n"
    "• Главная энергия и задача твоего 2027 года\n"
    "• ❤️ Любовь и отношения: окна возможностей и риски\n"
    "• 💰 Деньги и финансы: когда расти, когда беречь\n"
    "• 🚀 Карьера и реализация\n"
    "• 🌿 Здоровье и личный ресурс\n"
    "• 🗓 Прогноз по всем 12 месяцам 2027 года\n"
    "• 🗝 Персональные рекомендации и практики\n"
)


def _tariff_price(tariff: str) -> int:
    s = get_settings()
    return {
        "matrix_2027": s.price_single,
        "astro_2027": s.price_single,
        "combo_2027": s.price_combo,
        "duo_2027": s.price_duo,
    }[tariff]


def _profile_ready(user: dict | None) -> bool:
    return bool(user and user.get("birth_date") and user.get("arcana_year"))


# ---------------- меню ----------------
@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext, db: Database) -> None:
    await state.clear()
    u = message.from_user
    await db.ensure_user(u.id, u.username, u.full_name)
    await message.answer(WELCOME, reply_markup=kb.main_menu())


@router.callback_query(F.data == "nav:menu")
async def nav_menu(call: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await call.message.answer(WELCOME, reply_markup=kb.main_menu())
    await call.answer()


@router.callback_query(F.data == "menu:tariffs")
async def menu_tariffs(call: CallbackQuery) -> None:
    s = get_settings()
    text = (
        PDF_CONTENTS
        + "\n💎 <b>Тарифы</b>\n\n"
        f"🔮 <b>Матрица 2027</b>: {s.price_single} ₽\n"
        f"🌌 <b>Астрология 2027</b>: {s.price_single} ₽\n"
        f"✨ <b>Комбо 2-в-1</b> (синтез обеих систем): <b>{s.price_combo} ₽</b> 🔥 самый популярный\n"
        f"👯‍♀️ <b>Для себя + подруги</b> (2 Комбо): {s.price_duo} ₽, выгода {2 * s.price_combo - s.price_duo} ₽\n"
    )
    await call.message.answer(text, reply_markup=kb.tariffs_menu())
    await call.answer()


@router.callback_query(F.data == "menu:gift")
async def menu_gift(call: CallbackQuery) -> None:
    text = (
        "🎁 <b>Прогноз на 2027 год в подарок</b>\n\n"
        "Отличный подарок на Новый год или день рождения: персональный PDF по Матрице судьбы "
        "и астрологии.\n\n"
        "👯‍♀️ Тариф <b>«Для себя + подруги»</b>: два Комбо-прогноза по выгодной цене. "
        "После оплаты бот попросит данные второго человека."
    )
    await call.message.answer(text, reply_markup=kb.gift_menu())
    await call.answer()


# ---------------- сбор данных (FSM) ----------------
@router.callback_query(F.data.in_({"menu:calc", "nav:edit"}))
async def start_calc(call: CallbackQuery, state: FSMContext, db: Database) -> None:
    u = call.from_user
    await db.ensure_user(u.id, u.username, u.full_name)
    await state.clear()
    await state.set_state(Profile.name)
    await call.message.answer("✍️ <b>Шаг 1 из 4.</b> Как тебя зовут?")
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
async def step_city(message: Message, state: FSMContext, db: Database) -> None:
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
    if not _profile_ready(user):
        await call.message.answer("Сначала давай рассчитаем твой код 2027 👇", reply_markup=kb.main_menu())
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
    if not _profile_ready(user):
        await call.message.answer("Сначала давай рассчитаем твой код 2027 👇", reply_markup=kb.main_menu())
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
        f"<b>{title}: бесплатный мини-разбор</b>\n\n{escape(text)}\n\n"
        "👇 <b>Получи полный PDF-прогноз на 2027 год:</b>",
        reply_markup=kb.purchase(mode),
    )


# ---------------- тарифы / предзаказ ----------------
@router.callback_query(F.data.startswith("buy:"))
async def buy(call: CallbackQuery, db: Database) -> None:
    tariff = call.data.split(":", 1)[1]
    if tariff not in TARIFF_TITLES:
        await call.answer()
        return
    u = call.from_user
    await db.ensure_user(u.id, u.username, u.full_name)
    price = _tariff_price(tariff)
    order_id = await db.create_order(u.id, tariff, price, status="pending")

    extra = {
        "matrix_2027": "🔮 Расчёт по 22 арканам: аркан характера, года, финансов и отношений.",
        "astro_2027": "🌌 Астрологический прогноз с учётом знака, стихии, времени и места рождения.",
        "combo_2027": "✨ Синтез двух систем: где Матрица и звёзды совпадают, там главные события года.",
        "duo_2027": "👯‍♀️ Два Комбо-прогноза: для тебя и для подруги (данные подруги спросим после оплаты).",
    }[tariff]
    await call.message.answer(
        f"🧾 <b>Заказ №{order_id}: {TARIFF_TITLES[tariff]}</b>\n"
        f"Стоимость: <b>{price} ₽</b>\n\n"
        f"{extra}\n\n{PDF_CONTENTS}\n"
        "📩 PDF придёт прямо в этот чат сразу после оплаты.\n\n"
        "⏳ Онлайн-оплата подключается. Совсем скоро здесь можно будет оплатить картой.",
        reply_markup=kb.checkout(tariff),
    )
    await call.answer()


@router.callback_query(F.data.startswith("pay:"))
async def pay_stub(call: CallbackQuery) -> None:
    await call.answer("Оплата скоро будет доступна 🙏 Мы сохранили твой предзаказ!", show_alert=True)


@router.callback_query(F.data == "nav:back")
async def nav_back(call: CallbackQuery, db: Database) -> None:
    user = await db.get_user(call.from_user.id)
    if _profile_ready(user) and user.get("selected_mode"):
        await call.message.answer(
            "Выбери тариф полного прогноза на 2027 год 👇",
            reply_markup=kb.purchase(user["selected_mode"]),
        )
    else:
        await call.message.answer(WELCOME, reply_markup=kb.main_menu())
    await call.answer()


@router.message(Profile.birth_date)
@router.message(Profile.birth_time)
@router.message(Profile.birth_city)
@router.message(Profile.name)
async def non_text(message: Message) -> None:
    await message.answer("Пожалуйста, ответь текстом ✍️")
