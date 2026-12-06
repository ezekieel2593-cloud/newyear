from aiogram.fsm.state import State, StatesGroup


class Profile(StatesGroup):
    name = State()
    birth_date = State()
    birth_time = State()
    birth_city = State()
