"""Нижнее меню (ReplyKeyboard) и команды /calc, /tariffs.

Роутер подключается первым: нажатие кнопки меню срабатывает в любом состоянии FSM
и не попадает в анкету как «имя» или «город».
"""
from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from bot.database import Database
from bot.handlers.start import ask_name, send_gift, send_modes_or_calc, send_tariffs
from bot.keyboards import inline as kb
from bot.keyboards.reply import BTN_CALC, BTN_GIFT, BTN_MODES, BTN_PROMO, BTN_TARIFFS, main_reply
from bot.states import PromoInput

router = Router(name="menu")


async def _ensure(message: Message, db: Database) -> None:
    u = message.from_user
    await db.ensure_user(u.id, u.username, u.full_name)


@router.message(F.text == BTN_CALC)
@router.message(Command("calc"))
async def menu_calc(message: Message, state: FSMContext, db: Database) -> None:
    await _ensure(message, db)
    await message.answer("✨ Начинаем расчёт твоего 2027 года!", reply_markup=main_reply())
    await ask_name(message, state)


@router.message(F.text == BTN_MODES)
async def menu_modes(message: Message, state: FSMContext, db: Database) -> None:
    await _ensure(message, db)
    await send_modes_or_calc(message, state, db, message.from_user.id)


@router.message(F.text == BTN_TARIFFS)
@router.message(Command("tariffs"))
async def menu_tariffs(message: Message, state: FSMContext) -> None:
    await state.clear()
    await send_tariffs(message)


@router.message(F.text == BTN_GIFT)
async def menu_gift(message: Message, state: FSMContext) -> None:
    await state.clear()
    await send_gift(message)


@router.message(F.text == BTN_PROMO)
async def menu_promo(message: Message, state: FSMContext, db: Database) -> None:
    await _ensure(message, db)
    await state.set_state(PromoInput.code)
    await message.answer(
        "🎟 Введи промокод из подарочного сертификата (например <code>NY27-AB3CDE</code>):",
        reply_markup=kb.back_to_menu(),
    )
