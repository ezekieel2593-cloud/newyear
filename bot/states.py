from aiogram.fsm.state import State, StatesGroup


class Profile(StatesGroup):
    name = State()
    birth_date = State()
    birth_time = State()
    birth_city = State()
    solar_city = State()  # город, где человек встречает день рождения 2027 (для карты Соляра)


class DuoFriend(StatesGroup):
    """Данные подруги для тарифа duo_2027."""
    name = State()
    birth_date = State()


class GiftFriend(StatesGroup):
    """Имя получателя подарочного сертификата gift_2027."""
    name = State()


class PromoInput(StatesGroup):
    code = State()
