"""Inline-клавиатуры бота."""
from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot.config import get_settings

MODE_TITLES = {
    "matrix": "🔮 Прогноз по Матрице судьбы",
    "astro": "🌌 Прогноз по Астрологии",
    "combo": "✨ Комбо: Матрица + Астрология",
}


def _btn(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


def main_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [_btn("✨ Рассчитать мой 2027 год бесплатно", "menu:calc")],
        [_btn("💎 Тарифы и что внутри PDF", "menu:tariffs")],
        [_btn("🎁 Подарить прогноз близкому", "menu:gift")],
        [_btn("🎟 У меня есть промокод", "menu:promo")],
    ])


def unknown_time() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[_btn("🕰 Не знаю точное время", "time:unknown")]])


def solar_city() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[_btn("📍 В том же городе, где родился(ась)", "solar:same")]])


def modes(free_used: set[str] | None = None) -> InlineKeyboardMarkup:
    free_used = free_used or set()
    rows = []
    for mode, title in MODE_TITLES.items():
        mark = " ✅" if mode in free_used else ""
        rows.append([_btn(title + mark, f"mode:{mode}")])
    rows.append([_btn("📝 Изменить данные", "nav:edit")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def purchase(mode: str) -> InlineKeyboardMarkup:
    s = get_settings()
    kb = InlineKeyboardBuilder()
    if mode == "astro":
        kb.row(_btn(f"🌌 Полный PDF: Астрология 2027 — {s.price_single} ₽", "buy:astro_2027"))
    elif mode == "matrix":
        kb.row(_btn(f"🔮 Полный PDF: Матрица 2027 — {s.price_single} ₽", "buy:matrix_2027"))
    kb.row(_btn(f"✨ Полный PDF: Комбо 2-в-1 — {s.price_combo} ₽ 🔥", "buy:combo_2027"))
    kb.row(_btn(f"👯‍♀️ Для себя + подруги (2 Комбо) — {s.price_duo} ₽", "buy:duo_2027"))
    if mode == "combo":
        kb.row(
            _btn(f"🔮 Только Матрица — {s.price_single} ₽", "buy:matrix_2027"),
            _btn(f"🌌 Только Астро — {s.price_single} ₽", "buy:astro_2027"),
        )
    if mode in ("astro", "combo"):
        kb.row(_btn("📍 Изменить город дня рождения 2027", "solar:change"))
    kb.row(_btn("🔄 Другое направление", "nav:modes"), _btn("📝 Изменить данные", "nav:edit"))
    return kb.as_markup()


def tariffs_menu() -> InlineKeyboardMarkup:
    s = get_settings()
    return InlineKeyboardMarkup(inline_keyboard=[
        [_btn(f"🔮 Матрица 2027 — {s.price_single} ₽", "buy:matrix_2027")],
        [_btn(f"🌌 Астрология 2027 — {s.price_single} ₽", "buy:astro_2027")],
        [_btn(f"✨ Комбо 2-в-1 — {s.price_combo} ₽ 🔥", "buy:combo_2027")],
        [_btn(f"👯‍♀️ Для себя + подруги — {s.price_duo} ₽", "buy:duo_2027")],
        [_btn(f"🎁 Подарочный сертификат — {s.price_gift} ₽", "buy:gift_2027")],
        [_btn("✨ Сначала бесплатный расчёт", "menu:calc")],
        [_btn("⬅️ В меню", "nav:menu")],
    ])


def gift_menu() -> InlineKeyboardMarkup:
    s = get_settings()
    return InlineKeyboardMarkup(inline_keyboard=[
        [_btn(f"🎁 Подарочный сертификат (Комбо) — {s.price_gift} ₽", "buy:gift_2027")],
        [_btn(f"👯‍♀️ Для себя + подруги — {s.price_duo} ₽", "buy:duo_2027")],
        [_btn("⬅️ В меню", "nav:menu")],
    ])


def checkout(order_id: int, pay_url: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💳 Оплатить через СБП / Картой РФ", url=pay_url)],
        [_btn("🔄 Я оплатил — проверить платёж", f"check:{order_id}")],
        [_btn("⬅️ Назад к тарифам", "nav:tariffs")],
    ])


def cancel_to_tariffs() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[_btn("⬅️ Отмена", "nav:tariffs")]])


def back_to_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[_btn("⬅️ В меню", "nav:menu")]])


CHANNEL_URL = "https://t.me/ladyadelinaa"
CHANNEL_USERNAME = "ladyadelinaa"


def subscription_required(mode: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📣 Подписаться на канал", url=CHANNEL_URL)],
        [_btn("✅ Я подписался(ась) — проверить", f"subcheck:{mode}")],
        [_btn("⬅️ В меню", "nav:menu")],
    ])
