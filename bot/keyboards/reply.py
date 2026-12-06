"""Постоянное нижнее меню (ReplyKeyboard)."""
from __future__ import annotations

from aiogram.types import KeyboardButton, ReplyKeyboardMarkup

BTN_CALC = "✨ Рассчитать мой 2027 год"
BTN_MODES = "🔮 Выбрать направление"
BTN_TARIFFS = "💎 Тарифы и пример PDF"
BTN_GIFT = "🎁 Подарить прогноз"
BTN_PROMO = "🎟 Ввести промокод"

ALL_BUTTONS = {BTN_CALC, BTN_MODES, BTN_TARIFFS, BTN_GIFT, BTN_PROMO}


def main_reply() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_CALC)],
            [KeyboardButton(text=BTN_MODES), KeyboardButton(text=BTN_TARIFFS)],
            [KeyboardButton(text=BTN_GIFT), KeyboardButton(text=BTN_PROMO)],
        ],
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder="Выбери действие в меню 👇",
    )
