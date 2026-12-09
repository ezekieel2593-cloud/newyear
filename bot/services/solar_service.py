"""Соляр (Solar Return) на 2027 год: точный астрономический расчёт.

Движок: libephemeris (ядро kerykeion, Swiss-Ephemeris-совместимый API, эфемериды NASA/JPL DE440,
данные внутри wheel, работает офлайн). Геокодинг: встроенный справочник городов → geopy/Nominatim
(OpenStreetMap, бесплатно, без ключей). Часовой пояс: timezonefinder (офлайн) + zoneinfo/tzdata
с историческими переходами времени.

Что считается:
- натальное Солнце (по дате, времени и городу рождения);
- точный момент возвращения Солнца в натальный градус в 2027 году (момент включения Соляра);
- Асцендент и MC Соляра, куспиды домов (Плацидус, за полярным кругом Порфирий) для города,
  где человек встречает день рождения 2027 года;
- Солнце, Луна, Меркурий, Венера, Марс, Юпитер, Сатурн (и высшие планеты) по знакам и домам Соляра;
- транзиты 2027 по домам Соляра: положения планет по месяцам, затмения, станции, смены знаков.

Безопасный fallback: если время рождения неизвестно или город не распознан, строится солярная
космограмма: момент возвращения Солнца (ориентировочно) и дома, отсчитанные от знака Солнца.
Любая ошибка расчёта даёт None, и тексты строятся по солнечному знаку: бот не падает.
"""
from __future__ import annotations

import asyncio
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from html import escape
from typing import Any
from zoneinfo import ZoneInfo

from bot.services.astro2027 import HOUSE_THEMES, SIGN_RULER, SIGNS

log = logging.getLogger(__name__)

SOLAR_YEAR = 2027
DEFAULT_TZ = "Europe/Moscow"
GEOCODER_USER_AGENT = "kod2027-telegram-bot/1.0"
GEOCODER_TIMEOUT = 6
SOLAR_TIMEOUT = 30  # секунд на весь расчёт (включая геокодинг)

MONTHS_RU = ["Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
             "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"]

# Падежи знаков: «23° Рыб», «в Рыбах», «переходит в Рыбы»
SIGN_GEN = {
    "Овен": "Овна", "Телец": "Тельца", "Близнецы": "Близнецов", "Рак": "Рака", "Лев": "Льва",
    "Дева": "Девы", "Весы": "Весов", "Скорпион": "Скорпиона", "Стрелец": "Стрельца",
    "Козерог": "Козерога", "Водолей": "Водолея", "Рыбы": "Рыб",
}
SIGN_PREP = {
    "Овен": "в Овне", "Телец": "в Тельце", "Близнецы": "в Близнецах", "Рак": "в Раке", "Лев": "во Льве",
    "Дева": "в Деве", "Весы": "в Весах", "Скорпион": "в Скорпионе", "Стрелец": "в Стрельце",
    "Козерог": "в Козероге", "Водолей": "в Водолее", "Рыбы": "в Рыбах",
}
SIGN_ACC = {
    "Овен": "в Овна", "Телец": "в Тельца", "Близнецы": "в Близнецов", "Рак": "в Рака", "Лев": "во Льва",
    "Дева": "в Деву", "Весы": "в Весы", "Скорпион": "в Скорпиона", "Стрелец": "в Стрельца",
    "Козерог": "в Козерога", "Водолей": "в Водолея", "Рыбы": "в Рыбы",
}

PLANET_GLYPHS = {
    "Солнце": "☉", "Луна": "☽", "Меркурий": "☿", "Венера": "♀", "Марс": "♂",
    "Юпитер": "♃", "Сатурн": "♄", "Уран": "♅", "Нептун": "♆", "Плутон": "♇",
}
# Порядок планет в карте; ID берутся из движка лениво
PLANETS = ["Солнце", "Луна", "Меркурий", "Венера", "Марс", "Юпитер", "Сатурн", "Уран", "Нептун", "Плутон"]
TABLE_PLANETS = ["Луна", "Венера", "Марс", "Юпитер", "Сатурн"]
MONTH_PLANETS = ["Солнце", "Меркурий", "Венера", "Марс", "Юпитер", "Сатурн"]

# ---------------- интерпретации (для шаблонных текстов и подписей) ----------------
SUN_HOUSE = {
    1: ("Год тебя самой себя", "Солнце в 1 доме Соляра: год личного перезапуска. Ты в центре сцены: "
        "меняются стиль, внешность и самоощущение, а мир откликается на твою инициативу. Самая сильная "
        "позиция, чтобы начать новый жизненный цикл."),
    2: ("Год денег и самоценности", "Солнце во 2 доме Соляра: в фокусе доход, ресурсы и то, во сколько ты "
        "себя оцениваешь. Это год, когда можно поднять планку заработка и выстроить финансовую подушку."),
    3: ("Год слов, дорог и новых знаний", "Солнце в 3 доме Соляра: обучение, поездки, переговоры и документы. "
        "Один разговор, курс или поездка способны развернуть траекторию всего года."),
    4: ("Год корней и своего дома", "Солнце в 4 доме Соляра: дом, семья, переезд, ремонт или покупка жилья. "
        "Ты закладываешь фундамент, на котором будешь стоять следующие годы."),
    5: ("Год любви и самовыражения", "Солнце в 5 доме Соляра: романы, творчество, дети и удовольствие. "
        "Сердце становится главным навигатором, а смелость быть собой притягивает людей и шансы."),
    6: ("Год формы и мастерства", "Солнце в 6 доме Соляра: работа, режим, здоровье и профессионализм. "
        "Маленькие ежедневные шаги в этом году дают самый большой результат."),
    7: ("Год партнёрства", "Солнце в 7 доме Соляра: брак, союзы, договоры и важный человек рядом. "
        "Главные события года придут через партнёра, клиента или серьёзные отношения."),
    8: ("Год глубокой трансформации", "Солнце в 8 доме Соляра: общие деньги, кредиты, инвестиции, близость "
        "и большие внутренние перемены. Год сбрасывания старой кожи и выхода на новую силу."),
    9: ("Год расширения горизонтов", "Солнце в 9 доме Соляра: путешествия, заграница, учёба, наставники и "
        "новая картина мира. Мир становится больше, и ты вместе с ним."),
    10: ("Год карьеры и признания", "Солнце в 10 доме Соляра: статус, повышение, публичность и большие цели. "
         "Один из самых сильных годов для карьеры: тебя замечают те, кто принимает решения."),
    11: ("Год друзей и сбывшихся желаний", "Солнце в 11 доме Соляра: команда, сообщества, соцсети и мечты. "
         "Нужные люди появляются сами, а давние планы получают поддержку."),
    12: ("Год тайного перерождения", "Солнце в 12 доме Соляра: главное происходит внутри. Завершение цикла, "
         "отдых, интуиция и подготовка к большому старту: плоды этого года раскроются чуть позже."),
}

ASC_MEANING = {
    "Овен": "год быстрых решений и смелых стартов: ты действуешь первой, не дожидаясь разрешения",
    "Телец": "год устойчивости, денег и удовольствия: ставка на надёжность и то, что приносит радость телу",
    "Близнецы": "год движения, общения и множества контактов: жизнь ускоряется и становится разнообразнее",
    "Рак": "год эмоций, дома и заботы: близкие люди и чувство безопасности выходят на первый план",
    "Лев": "год яркости и самопрезентации: тебя видно, и это лучшее время заявить о себе",
    "Дева": "год порядка и полезности: аналитика, здоровье и навыки превращаются в результат",
    "Весы": "год отношений и баланса: красота, договорённости и партнёрства задают тон",
    "Скорпион": "год глубины и страсти: всё всерьёз, по-настоящему и с сильными трансформациями",
    "Стрелец": "год расширения и оптимизма: поездки, обучение и большие планы зовут вперёд",
    "Козерог": "год целей и дисциплины: ты строишь статус и получаешь результат за системную работу",
    "Водолей": "год свободы и неожиданных поворотов: новые люди, технологии и смелые идеи",
    "Рыбы": "год интуиции и вдохновения: мягкость, творчество и доверие тонким знакам",
}
# «год целей и дисциплины — ты строишь статус…»: без двойных двоеточий во фразах вида «ASC …: {meaning}»
ASC_MEANING = {k: v.replace(": ", " — ", 1) for k, v in ASC_MEANING.items()}

PLANET_ROLE = {
    "Солнце": "главная тема и точка роста года",
    "Луна": "эмоции, потребности и главные бытовые хлопоты",
    "Меркурий": "мысли, переговоры, документы и обучение",
    "Венера": "любовь, удовольствия, красота и деньги",
    "Марс": "энергия, амбиции и точка возможных конфликтов",
    "Юпитер": "удача, рост и щедрость судьбы",
    "Сатурн": "ответственность, проверки и долгие результаты",
    "Уран": "внезапные перемены и свобода",
    "Нептун": "мечты, вдохновение и туман иллюзий",
    "Плутон": "глубинная трансформация и личная сила",
}

# ---------------- справочник городов (офлайн, до обращения к Nominatim) ----------------
_CITIES: dict[str, tuple[str, float, float]] = {
    # Россия
    "москва": ("Москва", 55.7558, 37.6173),
    "санкт-петербург": ("Санкт-Петербург", 59.9386, 30.3141),
    "новосибирск": ("Новосибирск", 55.0302, 82.9204),
    "екатеринбург": ("Екатеринбург", 56.8380, 60.5975),
    "казань": ("Казань", 55.7963, 49.1088),
    "нижний новгород": ("Нижний Новгород", 56.3269, 44.0065),
    "челябинск": ("Челябинск", 55.1599, 61.4026),
    "самара": ("Самара", 53.1959, 50.1002),
    "омск": ("Омск", 54.9893, 73.3682),
    "ростов-на-дону": ("Ростов-на-Дону", 47.2224, 39.7187),
    "уфа": ("Уфа", 54.7388, 55.9721),
    "красноярск": ("Красноярск", 56.0153, 92.8932),
    "воронеж": ("Воронеж", 51.6608, 39.2003),
    "пермь": ("Пермь", 58.0105, 56.2502),
    "волгоград": ("Волгоград", 48.7080, 44.5133),
    "краснодар": ("Краснодар", 45.0355, 38.9753),
    "саратов": ("Саратов", 51.5331, 46.0342),
    "тюмень": ("Тюмень", 57.1530, 65.5343),
    "тольятти": ("Тольятти", 53.5078, 49.4204),
    "ижевск": ("Ижевск", 56.8527, 53.2115),
    "барнаул": ("Барнаул", 53.3481, 83.7798),
    "ульяновск": ("Ульяновск", 54.3142, 48.4031),
    "иркутск": ("Иркутск", 52.2870, 104.3050),
    "хабаровск": ("Хабаровск", 48.4802, 135.0719),
    "ярославль": ("Ярославль", 57.6261, 39.8845),
    "владивосток": ("Владивосток", 43.1155, 131.8855),
    "махачкала": ("Махачкала", 42.9849, 47.5047),
    "томск": ("Томск", 56.4846, 84.9476),
    "оренбург": ("Оренбург", 51.7682, 55.0970),
    "кемерово": ("Кемерово", 55.3547, 86.0873),
    "новокузнецк": ("Новокузнецк", 53.7557, 87.1099),
    "рязань": ("Рязань", 54.6269, 39.6916),
    "астрахань": ("Астрахань", 46.3479, 48.0336),
    "набережные челны": ("Набережные Челны", 55.7436, 52.3958),
    "пенза": ("Пенза", 53.1959, 45.0183),
    "липецк": ("Липецк", 52.6031, 39.5708),
    "киров": ("Киров", 58.6036, 49.6680),
    "чебоксары": ("Чебоксары", 56.1439, 47.2489),
    "тула": ("Тула", 54.1931, 37.6173),
    "калининград": ("Калининград", 54.7104, 20.4522),
    "курск": ("Курск", 51.7304, 36.1926),
    "ставрополь": ("Ставрополь", 45.0445, 41.9691),
    "сочи": ("Сочи", 43.5855, 39.7231),
    "улан-удэ": ("Улан-Удэ", 51.8335, 107.5841),
    "тверь": ("Тверь", 56.8587, 35.9176),
    "магнитогорск": ("Магнитогорск", 53.4072, 58.9791),
    "иваново": ("Иваново", 57.0004, 40.9739),
    "брянск": ("Брянск", 53.2434, 34.3640),
    "белгород": ("Белгород", 50.5997, 36.5983),
    "сургут": ("Сургут", 61.2540, 73.3962),
    "владимир": ("Владимир", 56.1290, 40.4066),
    "архангельск": ("Архангельск", 64.5393, 40.5187),
    "смоленск": ("Смоленск", 54.7826, 32.0453),
    "калуга": ("Калуга", 54.5293, 36.2754),
    "чита": ("Чита", 52.0340, 113.4994),
    "мурманск": ("Мурманск", 68.9585, 33.0827),
    "якутск": ("Якутск", 62.0355, 129.6755),
    "севастополь": ("Севастополь", 44.6167, 33.5254),
    "симферополь": ("Симферополь", 44.9521, 34.1024),
    "петрозаводск": ("Петрозаводск", 61.7849, 34.3469),
    "кострома": ("Кострома", 57.7677, 40.9264),
    "новороссийск": ("Новороссийск", 44.7239, 37.7688),
    "вологда": ("Вологда", 59.2181, 39.8886),
    "орел": ("Орёл", 52.9703, 36.0635),
    "тамбов": ("Тамбов", 52.7212, 41.4523),
    "нижневартовск": ("Нижневартовск", 60.9344, 76.5531),
    "йошкар-ола": ("Йошкар-Ола", 56.6344, 47.8999),
    "грозный": ("Грозный", 43.3178, 45.6949),
    "петропавловск-камчатский": ("Петропавловск-Камчатский", 53.0370, 158.6559),
    "магадан": ("Магадан", 59.5682, 150.8085),
    "южно-сахалинск": ("Южно-Сахалинск", 46.9591, 142.7380),
    "норильск": ("Норильск", 69.3558, 88.1893),
    "великий новгород": ("Великий Новгород", 58.5228, 31.2698),
    "псков": ("Псков", 57.8136, 28.3496),
    "сыктывкар": ("Сыктывкар", 61.6688, 50.8364),
    "саранск": ("Саранск", 54.1838, 45.1749),
    "нальчик": ("Нальчик", 43.4853, 43.6071),
    "владикавказ": ("Владикавказ", 43.0205, 44.6819),
    "абакан": ("Абакан", 53.7210, 91.4424),
    "благовещенск": ("Благовещенск", 50.2907, 127.5272),
    "ханты-мансийск": ("Ханты-Мансийск", 61.0042, 69.0019),
    "анапа": ("Анапа", 44.8951, 37.3166),
    "пятигорск": ("Пятигорск", 44.0486, 43.0594),
    # СНГ и соседи
    "минск": ("Минск", 53.9006, 27.5590),
    "киев": ("Киев", 50.4501, 30.5234),
    "харьков": ("Харьков", 49.9935, 36.2304),
    "одесса": ("Одесса", 46.4825, 30.7233),
    "днепр": ("Днепр", 48.4647, 35.0462),
    "донецк": ("Донецк", 48.0159, 37.8028),
    "луганск": ("Луганск", 48.5740, 39.3078),
    "алматы": ("Алматы", 43.2220, 76.8512),
    "астана": ("Астана", 51.1694, 71.4491),
    "караганда": ("Караганда", 49.8047, 73.1094),
    "ташкент": ("Ташкент", 41.2995, 69.2401),
    "бишкек": ("Бишкек", 42.8746, 74.5698),
    "душанбе": ("Душанбе", 38.5598, 68.7870),
    "баку": ("Баку", 40.4093, 49.8671),
    "ереван": ("Ереван", 40.1792, 44.4991),
    "тбилиси": ("Тбилиси", 41.7151, 44.8271),
    "кишинев": ("Кишинёв", 47.0105, 28.8638),
    "рига": ("Рига", 56.9496, 24.1052),
    "вильнюс": ("Вильнюс", 54.6872, 25.2797),
    "таллин": ("Таллин", 59.4370, 24.7536),
    # Популярные места встречи дня рождения
    "стамбул": ("Стамбул", 41.0082, 28.9784),
    "анталья": ("Анталья", 36.8969, 30.7133),
    "дубай": ("Дубай", 25.2048, 55.2708),
    "лондон": ("Лондон", 51.5074, -0.1278),
    "париж": ("Париж", 48.8566, 2.3522),
    "берлин": ("Берлин", 52.5200, 13.4050),
    "рим": ("Рим", 41.9028, 12.4964),
    "мадрид": ("Мадрид", 40.4168, -3.7038),
    "барселона": ("Барселона", 41.3874, 2.1686),
    "прага": ("Прага", 50.0755, 14.4378),
    "варшава": ("Варшава", 52.2297, 21.0122),
    "вена": ("Вена", 48.2082, 16.3738),
    "белград": ("Белград", 44.7866, 20.4489),
    "тель-авив": ("Тель-Авив", 32.0853, 34.7818),
    "нью-йорк": ("Нью-Йорк", 40.7128, -74.0060),
    "майами": ("Майами", 25.7617, -80.1918),
    "лос-анджелес": ("Лос-Анджелес", 34.0522, -118.2437),
    "бангкок": ("Бангкок", 13.7563, 100.5018),
    "пхукет": ("Пхукет", 7.8804, 98.3923),
    "бали": ("Бали (Денпасар)", -8.6705, 115.2126),
    "денпасар": ("Денпасар", -8.6705, 115.2126),
    "пекин": ("Пекин", 39.9042, 116.4074),
    "шанхай": ("Шанхай", 31.2304, 121.4737),
    "токио": ("Токио", 35.6762, 139.6503),
    "мальдивы": ("Мале (Мальдивы)", 4.1755, 73.5093),
    "шарм-эль-шейх": ("Шарм-эль-Шейх", 27.9158, 34.3300),
    "хургада": ("Хургада", 27.2579, 33.8116),
}
_ALIASES = {
    "спб": "санкт-петербург", "питер": "санкт-петербург", "петербург": "санкт-петербург",
    "ленинград": "санкт-петербург", "с-петербург": "санкт-петербург", "санкт петербург": "санкт-петербург",
    "мск": "москва", "екб": "екатеринбург", "свердловск": "екатеринбург", "нск": "новосибирск",
    "н.новгород": "нижний новгород", "нижний": "нижний новгород", "горький": "нижний новгород",
    "ростов": "ростов-на-дону", "ростов на дону": "ростов-на-дону", "куйбышев": "самара",
    "сталинград": "волгоград", "царицын": "волгоград", "калинин": "тверь", "молотов": "пермь",
    "фрунзе": "бишкек", "алма-ата": "алматы", "нур-султан": "астана", "целиноград": "астана",
    "днепропетровск": "днепр", "киiв": "киев", "кыив": "киев", "ташкент узбекистан": "ташкент",
    "нью йорк": "нью-йорк", "тель авив": "тель-авив", "лос анджелес": "лос-анджелес",
    "петропавловск камчатский": "петропавловск-камчатский", "улан удэ": "улан-удэ",
    "йошкар ола": "йошкар-ола", "южно сахалинск": "южно-сахалинск", "ханты мансийск": "ханты-мансийск",
    "набережные челны": "набережные челны", "челны": "набережные челны",
}

# ---------------- движок эфемерид ----------------
_engine: Any = None
_engine_lock = threading.Lock()   # инициализация и вызовы движка (быстрые, держим последовательно)


def _swe() -> Any:
    """Ленивая инициализация libephemeris: офлайн-данные из wheel, без сетевых загрузок."""
    global _engine
    if _engine is None:
        import libephemeris as e  # noqa: PLC0415 — тяжёлый импорт только при первом расчёте

        for setter, value in (("set_calc_mode", "leb"), ("set_precision_tier", "base"),
                              ("set_network_policy", "sealed"), ("set_iers_delta_t_enabled", False),
                              ("set_auto_spk_download", False)):
            try:
                getattr(e, setter)(value)
            except Exception:  # noqa: BLE001 — другие версии API: работаем с настройками по умолчанию
                log.debug("libephemeris: %s(%r) недоступен", setter, value)
        _engine = e
    return _engine


def _planet_id(name: str) -> int:
    e = _swe()
    return {
        "Солнце": e.SUN, "Луна": e.MOON, "Меркурий": e.MERCURY, "Венера": e.VENUS, "Марс": e.MARS,
        "Юпитер": e.JUPITER, "Сатурн": e.SATURN, "Уран": e.URANUS, "Нептун": e.NEPTUNE, "Плутон": e.PLUTO,
    }[name]


def _calc(jd_ut: float, name: str) -> tuple[float, float]:
    """(эклиптическая долгота, скорость в °/сутки) в тропическом зодиаке."""
    e = _swe()
    values, _ = e.calc_ut(jd_ut, _planet_id(name), e.FLG_SPEED)
    return float(values[0]) % 360.0, float(values[3])


def _jd(dt_utc: datetime) -> float:
    hour = dt_utc.hour + dt_utc.minute / 60 + dt_utc.second / 3600
    return float(_swe().julday(dt_utc.year, dt_utc.month, dt_utc.day, hour))


def _dt(jd_ut: float) -> datetime:
    y, m, d, hour = _swe().revjul(jd_ut)
    base = datetime(int(y), int(m), int(d), tzinfo=timezone.utc)
    return base + timedelta(seconds=round(float(hour) * 3600))


# ---------------- форматирование ----------------
def sign_of(lon: float) -> str:
    return SIGNS[int((lon % 360) // 30)]


def fmt_deg(lon: float, case: str = "gen") -> str:
    """23°10′ Рыб (case=gen) или 23°10′ (без знака, case='')."""
    d = lon % 30
    deg, minutes = int(d), int((d - int(d)) * 60)
    sign = sign_of(lon)
    tail = {"gen": f" {SIGN_GEN[sign]}", "": ""}.get(case, f" {sign}")
    return f"{deg}°{minutes:02d}′{tail}"


def _utc_offset_label(dt: datetime) -> str:
    off = dt.utcoffset() or timedelta(0)
    total = int(off.total_seconds() // 60)
    sign = "+" if total >= 0 else "−"
    h, m = divmod(abs(total), 60)
    return f"UTC{sign}{h}" + (f":{m:02d}" if m else "")


# ---------------- геокодинг ----------------
@dataclass(frozen=True)
class Place:
    name: str
    lat: float
    lon: float
    tz: str


_geo_cache: dict[str, Place | None] = {}
_geo_lock = threading.Lock()
_last_nominatim = [0.0]
_tf: Any = None


_COUNTRY_TAILS = {"россия", "рф", "russia", "беларусь", "казахстан", "украина", "узбекистан"}


def _norm_city(city: str) -> str:
    """Ключ города: «г. Санкт-Петербург, Россия» → «санкт-петербург»; уточнения региона сохраняются."""
    s = city.strip().lower().replace("ё", "е")
    s = re.sub(r"^(г\.|гор\.|город)\s*", "", s)
    s = re.sub(r"\s+", " ", s).strip(" .")
    parts = [p.strip(" .") for p in s.split(",") if p.strip(" .")]
    parts = [p for i, p in enumerate(parts) if i == 0 or p not in _COUNTRY_TAILS]
    head = parts[0] if parts else s
    head = _ALIASES.get(head, head)
    return ", ".join([head, *parts[1:]])


def _tz_at(lat: float, lon: float) -> str:
    global _tf
    try:
        if _tf is None:
            from timezonefinder import TimezoneFinder  # noqa: PLC0415

            _tf = TimezoneFinder()
        name = _tf.timezone_at(lng=lon, lat=lat)
        if name:
            ZoneInfo(name)  # проверка, что зона есть в базе tzdata
            return name
    except Exception:  # noqa: BLE001
        log.warning("timezonefinder: не удалось определить пояс для %.3f, %.3f", lat, lon)
    off = round(lon / 15)
    return f"Etc/GMT{-off:+d}" if off else "UTC"


def _nominatim(city: str) -> Place | None:
    """Поиск города в OpenStreetMap. None: не найден. Исключение: сеть/сервис недоступны."""
    from geopy.geocoders import Nominatim  # noqa: PLC0415

    geocoder = Nominatim(user_agent=GEOCODER_USER_AGENT, timeout=GEOCODER_TIMEOUT)
    with _geo_lock:  # политика Nominatim: не чаще 1 запроса в секунду
        wait = 1.05 - (time.monotonic() - _last_nominatim[0])
        if wait > 0:
            time.sleep(wait)
        try:
            loc = geocoder.geocode(city, language="ru", exactly_one=True, featuretype="settlement")
            if loc is None:
                time.sleep(1.05)
                loc = geocoder.geocode(city, language="ru", exactly_one=True)
        finally:
            _last_nominatim[0] = time.monotonic()
    if loc is None:
        return None
    raw = getattr(loc, "raw", {}) or {}
    name = (raw.get("name") or str(loc.address).split(",")[0]).strip() or city.strip()
    lat, lon = float(loc.latitude), float(loc.longitude)
    return Place(name=name, lat=lat, lon=lon, tz=_tz_at(lat, lon))


def geocode(city: str | None) -> Place | None:
    """Координаты и часовой пояс города. None, если город не распознан или сервис недоступен."""
    if not city or len(city.strip()) < 2:
        return None
    key = _norm_city(city)
    if key in _geo_cache:
        return _geo_cache[key]
    if key in _CITIES:
        name, lat, lon = _CITIES[key]
        place: Place | None = Place(name, lat, lon, _tz_at(lat, lon))
    else:
        try:
            place = _nominatim(city.strip())
        except Exception as e:  # noqa: BLE001 — сеть: не кэшируем, попробуем в следующий раз
            log.warning("Геокодинг «%s» не удался: %s", city, e)
            return None
    _geo_cache[key] = place
    return place


async def geocode_async(city: str | None) -> Place | None:
    try:
        return await asyncio.wait_for(asyncio.to_thread(geocode, city), timeout=GEOCODER_TIMEOUT * 2 + 3)
    except Exception:  # noqa: BLE001
        log.warning("Геокодинг «%s»: таймаут", city)
        return None


# ---------------- небо 2027 (общее для всех) ----------------
@dataclass(frozen=True)
class SkyEvent:
    jd: float
    kind: str          # eclipse / station / ingress
    label: str         # «кольцеобразное солнечное затмение», «Меркурий разворачивается назад»
    lon: float
    planet: str = ""


@lru_cache(maxsize=2)
def sky_2027(year: int = SOLAR_YEAR) -> tuple[list[dict[str, tuple[float, float]]], list[SkyEvent]]:
    """Положения планет на 15 число каждого месяца года и события неба: затмения, станции, смены знаков."""
    e = _swe()
    start, end = float(e.julday(year, 1, 1, 0.0)), float(e.julday(year + 1, 1, 1, 0.0))

    monthly = []
    for m in range(1, 13):
        jd = float(e.julday(year, m, 15, 12.0))
        monthly.append({p: _calc(jd, p) for p in MONTH_PLANETS})

    events: list[SkyEvent] = []
    # Солнечные затмения
    total, annular, partial = (getattr(e, n, d) for n, d in
                               (("ECL_TOTAL", 4), ("ECL_ANNULAR", 8), ("ECL_PARTIAL", 16)))
    hybrid = getattr(e, "ECL_ANNULAR_TOTAL", 32)
    penumbral = getattr(e, "ECL_PENUMBRAL", 64)
    jd = start
    for _ in range(6):
        flags, tret = e.sol_eclipse_when_glob(jd)
        t = float(tret[0])
        if t >= end:
            break
        kind = ("полное" if flags & total else "кольцеобразное" if flags & annular
                else "гибридное" if flags & hybrid else "частное")
        events.append(SkyEvent(t, "eclipse", f"{kind} солнечное затмение", _calc(t, "Солнце")[0]))
        jd = t + 20
    # Лунные затмения
    jd = start
    for _ in range(6):
        flags, tret = e.lun_eclipse_when(jd)
        t = float(tret[0])
        if t >= end:
            break
        kind = ("полное" if flags & total else "полутеневое" if flags & penumbral and not flags & partial
                else "частное")
        events.append(SkyEvent(t, "eclipse", f"{kind} лунное затмение", _calc(t, "Луна")[0]))
        jd = t + 20
    # Станции (развороты) личных и социальных планет
    for planet in ("Меркурий", "Венера", "Марс", "Юпитер", "Сатурн"):
        jd = start
        for _ in range(12):
            res = e.find_station_ut(_planet_id(planet), jd)
            t, kind = float(res[0]), str(res[1]).upper()
            if t >= end:
                break
            label = (f"{planet} разворачивается в ретроградное движение" if kind.startswith("SR")
                     else f"{planet} становится директным")
            events.append(SkyEvent(t, "station", label, _calc(t, planet)[0], planet))
            jd = t + 2
    # Смены знаков Марса, Юпитера и Сатурна
    for planet in ("Марс", "Юпитер", "Сатурн"):
        prev = sign_of(_calc(start, planet)[0])
        day = start + 1
        while day < end:
            lon = _calc(day, planet)[0]
            sign = sign_of(lon)
            if sign != prev:
                events.append(SkyEvent(day, "ingress", f"{planet} переходит {SIGN_ACC[sign]}", lon, planet))
                prev = sign
            day += 1
    events.sort(key=lambda ev: ev.jd)
    return monthly, events


# ---------------- карта Соляра ----------------
@dataclass
class Body:
    name: str
    lon: float
    speed: float
    house: int

    @property
    def sign(self) -> str:
        return sign_of(self.lon)

    @property
    def retro(self) -> bool:
        return self.speed < 0 and self.name not in ("Солнце", "Луна")

    def short(self) -> str:
        """«Венера 12°05′ Тельца, 5 дом»"""
        return f"{self.name} {fmt_deg(self.lon)}{' (R)' if self.retro else ''}, {self.house} дом"


@dataclass
class SolarChart:
    year: int                      # год гида (календарный, напр. 2027) — для подписей и транзитов
    precise: bool                  # точные дома и ASC (есть время рождения и город)
    time_known: bool
    moment_utc: datetime
    tz: str
    place: Place | None            # где построен Соляр (город встречи ДР или город рождения)
    solar_city_input: str | None
    solar_city_found: bool
    natal_sun: float
    asc: float | None
    mc: float | None
    cusps: list[float]
    house_system: str
    bodies: dict[str, Body]
    notes: list[str] = field(default_factory=list)
    months: list[dict[str, Any]] = field(default_factory=list)
    events: list[SkyEvent] = field(default_factory=list)
    # Навигатор по календарному году гида (2027): какое возвращение активно в каком месяце
    guide_year: int = 0            # календарный год, для которого строим прогноз (2027)
    return_year: int = 0           # фактический год этого возвращения Солнца (может быть 2026)
    birthday_month: int = 0
    birthday_day: int = 0
    solar_before_bday: "SolarChart | None" = None  # соляр, активный ДО дня рождения в guide_year
    solar_after_bday: "SolarChart | None" = None   # соляр, активный С дня рождения в guide_year

    # ----- дома -----
    def house_of(self, lon: float) -> int:
        for i in range(12):
            a, b = self.cusps[i], self.cusps[(i + 1) % 12]
            if (lon - a) % 360 < (b - a) % 360:
                return i + 1
        return 1

    @property
    def sun_house(self) -> int:
        return self.bodies["Солнце"].house

    @property
    def focus_house(self) -> int:
        """Главный дом года: дом Солнца в точном Соляре; в космограмме дом Юпитера от Солнца."""
        return self.sun_house if self.precise else self.bodies["Юпитер"].house

    @property
    def focus_label(self) -> str:
        if self.precise:
            return f"Солнце в {self.sun_house} доме Соляра"
        return f"Юпитер в {self.focus_house} доме от твоего Солнца"

    @property
    def asc_sign(self) -> str | None:
        return sign_of(self.asc) if self.asc is not None else None

    @property
    def asc_ruler(self) -> str | None:
        return SIGN_RULER.get(self.asc_sign) if self.asc_sign else None

    def planets_in(self, house: int) -> list[Body]:
        return [b for b in self.bodies.values() if b.house == house]

    # ----- какой соляр активен для месяца календарного года -----
    @property
    def guide(self) -> int:
        return self.guide_year or self.year

    def chart_for_month(self, month: int) -> "SolarChart":
        """Соляр, активный в данном месяце guide_year (с учётом смены соляра в день рождения)."""
        bm = self.birthday_month
        if not bm:
            return self
        if month < bm:
            return self.solar_before_bday or self
        if month > bm:
            return self.solar_after_bday or self
        # месяц дня рождения: выбираем соляр, который покрывает большую часть месяца
        bd = self.birthday_day or 15
        return (self.solar_after_bday or self) if bd <= 15 else (self.solar_before_bday or self)

    def is_birthday_month(self, month: int) -> bool:
        return bool(self.birthday_month) and month == self.birthday_month

    # ----- время -----
    @property
    def moment_local(self) -> datetime:
        return self.moment_utc.astimezone(ZoneInfo(self.tz))

    @property
    def tz_label(self) -> str:
        city = self.place.name if self.place else "Москва"
        return f"{city}, {_utc_offset_label(self.moment_local)}"

    def moment_text(self) -> str:
        loc = self.moment_local
        if not self.time_known:
            return f"около {loc:%d.%m.%Y} (±1 день: время рождения неизвестно)"
        if not self.precise:
            return f"{loc:%d.%m.%Y}, около {loc:%H:%M} ({self.tz_label})"
        return f"{loc:%d.%m.%Y} в {loc:%H:%M} ({self.tz_label})"

    def moment_short(self) -> str:
        loc = self.moment_local
        if not self.time_known:
            return f"около {loc:%d.%m.%Y}"
        return f"{loc:%d.%m.%Y} в {loc:%H:%M}" + ("" if self.precise else " (≈)")

    def date_of(self, jd: float) -> str:
        return _dt(jd).astimezone(ZoneInfo(self.tz)).strftime("%d.%m")

    def event_text(self, ev: SkyEvent) -> str:
        h = self.house_of(ev.lon)
        where = f"{h} дом Соляра" if self.precise else f"{h} дом от Солнца"
        if ev.kind == "ingress":
            return f"{self.date_of(ev.jd)}: {ev.label} — {where} ({HOUSE_THEMES[h]})"
        return f"{self.date_of(ev.jd)}: {ev.label} в {fmt_deg(ev.lon)} — {where} ({HOUSE_THEMES[h]})"

    def events_in_month(self, month: int) -> list[SkyEvent]:
        tzinfo = ZoneInfo(self.tz)
        return [ev for ev in self.events if _dt(ev.jd).astimezone(tzinfo).month == month]

    def month_line(self, month: int) -> str:
        """Транзиты месяца по домам Соляра (данные для промпта)."""
        chart = self.chart_for_month(month)
        data = chart.months[month - 1]
        parts = []
        for name in MONTH_PLANETS:
            lon, speed, house = data[name]
            parts.append(f"{name} {SIGN_PREP[sign_of(lon)]}{' (R)' if speed < 0 and name != 'Солнце' else ''}"
                         f" — {house} дом")
        line = f"{MONTHS_RU[month - 1]}: " + "; ".join(parts)
        evs = chart.events_in_month(month)
        if evs:
            line += ". События: " + "; ".join(chart.event_text(ev) for ev in evs)

        bm = self.birthday_month
        guide = self.guide
        if bm and month == bm:
            # День рождения в guide_year: переключение солярного года
            bday_chart = self.solar_after_bday or self
            bday_moment = bday_chart.moment_short()
            if self.solar_before_bday is not None:
                # до ДР действует предыдущий соляр, после — новый (на guide_year)
                line += (f". В этом месяце день рождения: {bday_moment} включается Соляр на {guide} год "
                         f"(новый личный год). До этого момента действует предыдущий личный год, после — новый.")
            else:
                # dominant — предыдущий соляр, после ДР включится следующий
                next_chart = self.solar_after_bday
                if next_chart is not None:
                    line += (f". В этом месяце день рождения: {next_chart.moment_short()} включится следующий "
                             f"личный год (новый Соляр). До этой даты действует Соляр, по которому построен прогноз.")
                else:
                    line += f". Включение Соляра на {guide} год: {bday_moment} (старт нового личного года)."
        elif bm and month < bm and self.solar_before_bday is not None:
            # начало года до дня рождения: ещё прошлый соляр
            after = self.solar_after_bday or self
            line += (f". (До дня рождения ещё действует предыдущий личный год; "
                     f"Соляр на {guide} год включится {after.moment_short()}.)")
        return line


def _whole_sign_cusps(lon: float) -> list[float]:
    start = (int((lon % 360) // 30)) * 30.0
    return [(start + 30.0 * i) % 360 for i in range(12)]


def _natal_utc(birth_date: str, birth_time: str | None, tz: str) -> datetime:
    d = datetime.strptime(birth_date, "%d.%m.%Y")
    hh, mm = 12, 0
    if birth_time:
        hh, mm = (int(x) for x in birth_time.split(":")[:2])
    local = d.replace(hour=hh, minute=mm, tzinfo=ZoneInfo(tz))
    return local.astimezone(timezone.utc)


def _solar_return_jd(natal_sun: float, birth: date, return_year: int) -> float:
    """Точный момент (UT) возвращения Солнца в натальный градус около дня рождения в return_year."""
    e = _swe()
    day = min(birth.day, 28) if birth.month == 2 else birth.day
    approx = float(e.julday(return_year, birth.month, day, 0.0))
    jd = float(e.solcross_ut(natal_sun, approx - 4))
    if abs(jd - approx) > 5:  # на всякий случай: ньютоновское уточнение от даты ДР
        jd = approx
        for _ in range(30):
            lon, speed = _calc(jd, "Солнце")
            diff = (natal_sun - lon + 180) % 360 - 180
            jd += diff / (speed or 0.9856)
            if abs(diff) < 1e-7:
                break
    return jd


def _overlap_with_guide(birth: date, return_year: int, guide_year: int) -> int:
    """Сколько дней солярного года (от ДР return_year до ДР return_year+1) попадает в guide_year."""
    day = min(birth.day, 28) if birth.month == 2 else birth.day
    try:
        start = date(return_year, birth.month, day)
        end = date(return_year + 1, birth.month, day)
    except ValueError:
        start = date(return_year, birth.month, 28)
        end = date(return_year + 1, birth.month, 28)
    lo = max(start, date(guide_year, 1, 1))
    hi = min(end, date(guide_year, 12, 31))
    return max(0, (hi - lo).days)


def _pick_return_year(birth: date, guide_year: int) -> int:
    """Выбираем возвращение, которое покрывает большую часть guide_year.
    Для людей, родившихся в первой половине года, это возврат в guide_year.
    Для родившихся во второй половине — возврат в guide_year-1 (он начался в прошлом году,
    но действует на большую часть guide_year)."""
    y_prev, y_curr = guide_year - 1, guide_year
    return y_curr if _overlap_with_guide(birth, y_curr, guide_year) >= _overlap_with_guide(birth, y_prev, guide_year) else y_prev


def _build_chart_for_return(
    *,
    return_year: int,
    guide_year: int,
    birth: date,
    birth_time: str | None,
    natal_sun: float,
    place: Place | None,
    solar_input: str | None,
    solar_place: Place | None,
    notes: list[str],
) -> SolarChart:
    """Строит карту одного солнечного возвращения."""
    jd_sr = _solar_return_jd(natal_sun, birth, return_year)

    precise = bool(birth_time and place)
    asc = mc = None
    house_system = "дома от знака Солнца (солярная космограмма)"
    cusps = _whole_sign_cusps(natal_sun)
    if precise:
        e = _swe()
        try:
            res = e.houses_with_fallback(jd_sr, place.lat, place.lon, b"P")
            h_cusps, ascmc, used_fallback = res[0], res[1], bool(res[2])
            house_system = "Порфирий (Плацидус не работает за полярным кругом)" if used_fallback else "Плацидус"
        except Exception:  # noqa: BLE001 — старые версии API
            h_cusps, ascmc = e.houses(jd_sr, place.lat, place.lon, b"P")
            house_system = "Плацидус"
        cusps = [float(c) % 360 for c in list(h_cusps)[:12]]
        asc, mc = float(ascmc[0]) % 360, float(ascmc[1]) % 360

    chart = SolarChart(
        year=guide_year,
        precise=precise,
        time_known=bool(birth_time),
        moment_utc=_dt(jd_sr),
        tz=(place.tz if place else DEFAULT_TZ),
        place=place,
        solar_city_input=solar_input,
        solar_city_found=bool(solar_place),
        natal_sun=natal_sun,
        asc=asc,
        mc=mc,
        cusps=cusps,
        house_system=house_system,
        bodies={},
        notes=list(notes),
        guide_year=guide_year,
        return_year=return_year,
        birthday_month=birth.month,
        birthday_day=birth.day,
    )
    for name in PLANETS:
        lon, speed = _calc(jd_sr, name)
        chart.bodies[name] = Body(name, lon, speed, chart.house_of(lon))

    monthly, events = sky_2027(guide_year)
    chart.events = list(events)
    chart.months = [{p: (lon, sp, chart.house_of(lon)) for p, (lon, sp) in m.items()} for m in monthly]
    return chart


def build_solar(profile: dict[str, Any]) -> SolarChart | None:
    """Синхронный расчёт Соляра на guide_year. None при любой ошибке (тексты уйдут в fallback по знаку)."""
    birth_date = profile.get("birth_date")
    if not birth_date:
        return None
    try:
        birth = datetime.strptime(birth_date, "%d.%m.%Y").date()
        birth_time = profile.get("birth_time") or None
        birth_place = geocode(profile.get("birth_city"))
        solar_input = profile.get("solar_city") or None
        solar_place = geocode(solar_input) if solar_input else None
        if solar_input and solar_place is None and birth_place is not None \
                and _norm_city(solar_input) == _norm_city(profile.get("birth_city") or ""):
            solar_place = birth_place
        place = solar_place or birth_place

        notes: list[str] = []
        if not birth_time:
            notes.append("время рождения неизвестно: расчёт выполнен на 12:00, Асцендент и дома Соляра "
                         "не определяются, дома считаются от знака Солнца (солярная космограмма)")
        if not birth_place:
            notes.append("город рождения не распознан: время рождения переведено по московскому времени, "
                         "момент Соляра ориентировочный")
        if solar_input and not solar_place:
            notes.append(f"город встречи дня рождения «{solar_input}» не распознан: карта построена "
                         + ("по городу рождения" if birth_place else "по солнечному знаку"))

        with _engine_lock:
            birth_tz = birth_place.tz if birth_place else DEFAULT_TZ
            natal_dt = _natal_utc(birth_date, birth_time, birth_tz)
            natal_sun, _ = _calc(_jd(natal_dt), "Солнце")

            guide_year = SOLAR_YEAR
            # Два возврата, которые покрывают календарный guide_year:
            # - return in (guide_year-1): действует с ДР прошлого года до ДР guide_year (начало года)
            # - return in (guide_year): действует с ДР guide_year до ДР следующего года (конец года)
            return_prev_year = guide_year - 1
            return_next_year = guide_year

            dominant_year = _pick_return_year(birth, guide_year)
            secondary_year = return_next_year if dominant_year == return_prev_year else return_prev_year

            chart = _build_chart_for_return(
                return_year=dominant_year,
                guide_year=guide_year,
                birth=birth,
                birth_time=birth_time,
                natal_sun=natal_sun,
                place=place,
                solar_input=solar_input,
                solar_place=solar_place,
                notes=notes,
            )

            # Строим второй соляр для помесячной точности (чтобы месяцы до/после дня рождения
            # считались по правильной карте). Это важно для людей, родившихся не в самом начале года.
            try:
                secondary = _build_chart_for_return(
                    return_year=secondary_year,
                    guide_year=guide_year,
                    birth=birth,
                    birth_time=birth_time,
                    natal_sun=natal_sun,
                    place=place,
                    solar_input=solar_input,
                    solar_place=solar_place,
                    notes=notes,
                )
            except Exception:  # noqa: BLE001
                secondary = None
                log.warning("Второй соляр (%s) не рассчитан, используем только основной", secondary_year)

            if secondary is not None:
                # chart — dominant. Привязываем второй соляр к нужной стороне от дня рождения.
                if dominant_year == return_next_year:
                    # dominant = соляр, который включается в день рождения guide_year (покрывает конец года)
                    chart.solar_after_bday = None      # self — это и есть "после ДР"
                    chart.solar_before_bday = secondary  # возврат прошлого года — покрывает начало года
                else:
                    # dominant = соляр, который включился в день рождения прошлого года (покрывает начало года)
                    chart.solar_before_bday = None     # self — это и есть "до ДР"
                    chart.solar_after_bday = secondary  # возврат guide_year — включится в день рождения

        return chart
    except Exception:  # noqa: BLE001 — расчёт не должен ронять бота
        log.exception("Расчёт Соляра не удался для %s", profile.get("user_id") or profile.get("full_name"))
        return None


async def attach_solar(profile: dict[str, Any]) -> dict[str, Any]:
    """Копия профиля с ключом "solar" (SolarChart или None). Расчёт идёт в отдельном потоке."""
    if "solar" in profile:
        return profile
    try:
        chart = await asyncio.wait_for(asyncio.to_thread(build_solar, profile), timeout=SOLAR_TIMEOUT)
    except Exception:  # noqa: BLE001
        log.exception("Соляр: таймаут или ошибка, используется расчёт по знаку")
        chart = None
    return {**profile, "solar": chart}


# ---------------- представления ----------------
def solar_prompt_block(c: SolarChart) -> str:
    """Реальные параметры Соляра для LLM-промпта."""
    guide = c.guide
    lines = [
        f"СОЛЯР НА {guide} ГОД (личный астрологический год, рассчитан астрономически по эфемеридам NASA/JPL, тропический зодиак"
        + (f", дома: {c.house_system}" if c.precise else "") + "):",
        f"- Натальное Солнце: {fmt_deg(c.natal_sun)}",
        f"- Момент включения Соляра (возвращение Солнца в натальный градус): {c.moment_text()}",
        f"- Место построения карты: "
        + (f"{c.place.name} ({c.place.lat:.2f}, {c.place.lon:.2f})" if c.place else "не определено"),
    ]
    if c.return_year and c.return_year < guide:
        lines.append(
            f"- Пояснение: этот Соляр включился в {c.return_year} году (в день рождения), но именно он управляет "
            f"большей частью {guide} года — поэтому это Соляр на {guide} год. Так и объясняй пользователю просто."
        )
    elif c.solar_before_bday is not None:
        lines.append(
            f"- Пояснение: личный год на {guide} переключается в день рождения внутри {guide} года. "
            f"До дня рождения действует предыдущий Соляр ({c.solar_before_bday.moment_short()}), "
            f"с дня рождения — этот Соляр ({c.moment_short()})."
        )
    if c.precise and c.asc is not None:
        lines += [
            f"- Асцендент Соляра: {fmt_deg(c.asc)} (тон года: {ASC_MEANING[c.asc_sign]})",
            f"- MC (Середина Неба) Соляра: {fmt_deg(c.mc)}",
            f"- Управитель Асцендента Соляра: {c.asc_ruler} в {c.bodies[c.asc_ruler].house} доме Соляра",
            f"- ГЛАВНЫЙ ДОМ ГОДА: Солнце в {c.sun_house} доме Соляра ({HOUSE_THEMES[c.sun_house]})",
        ]
    else:
        lines += [
            "- Асцендент Соляра: не определяется (нет точного времени/города рождения)",
            f"- Дома считаются от знака Солнца ({sign_of(c.natal_sun)} = 1 дом)",
            f"- ГЛАВНАЯ СФЕРА ГОДА: Юпитер в {c.focus_house} доме от Солнца ({HOUSE_THEMES[c.focus_house]})",
        ]
    lines.append("- Планеты в карте Соляра (знак, градус, дом):")
    for name in PLANETS:
        b = c.bodies[name]
        lines.append(f"  {b.short()} ({HOUSE_THEMES[b.house]})")
    if c.precise:
        lines.append("- Знаки на куспидах домов Соляра: "
                     + ", ".join(f"{i + 1} — {sign_of(cusp)}" for i, cusp in enumerate(c.cusps)))
    if c.notes:
        lines.append("- Ограничения расчёта: " + "; ".join(c.notes))
    lines.append(
        f"\nТРАНЗИТЫ {guide} ГОДА ПО МЕСЯЦАМ (положения планет на 15 число месяца и события неба; "
        f"дом указан по карте Соляра, которая действует в этот месяц):"
    )
    lines += [c.month_line(m) for m in range(1, 13)]
    return "\n".join(lines)


def solar_summary_html(c: SolarChart | None) -> str:
    """Короткий блок для Telegram (безопасный HTML): дата Соляра, ASC, главный дом года."""
    if c is None:
        return ""
    guide = c.guide
    start = escape(c.moment_short())
    note = f" (включился в {c.return_year}, действует на {guide} год)" if c.return_year and c.return_year < guide else ""
    if c.precise:
        return (
            f"☀️ <b>Твой Соляр на {guide} год</b>\n"
            f"📅 Старт личного года: <b>{start}</b> ({escape(c.tz_label)}){note}\n"
            f"🧭 Настрой года: <b>{c.asc_sign}</b> — {ASC_MEANING[c.asc_sign]}\n"
            f"🎯 Главная тема года: <b>{HOUSE_THEMES[c.sun_house]}</b>"
        )
    return (
        f"☀️ <b>Твой Соляр на {guide} год</b>\n"
        f"📅 Старт личного года: <b>{start}</b>{note}\n"
        "🧭 Настрой года: <i>уточнится, если указать точное время рождения</i>\n"
        f"🎯 Главная тема года: <b>{HOUSE_THEMES[c.focus_house]}</b>"
    )


def solar_table(c: SolarChart) -> list[tuple[str, str, str]]:
    """Строки таблицы ключевых показателей Соляра для PDF: (показатель, значение, расшифровка)."""
    guide = c.guide
    rows = [("Старт личного года (Соляр)", c.moment_text(),
             f"с этого момента отсчитывается твой личный год на {guide}")]
    if c.place:
        rows.append(("Место встречи дня рождения", c.place.name, "по этому месту построена карта Соляра"))
    if c.precise and c.asc is not None:
        rows.append(("Настрой года (Асцендент Соляра)", fmt_deg(c.asc), ASC_MEANING[c.asc_sign]))
        rows.append(("Вершина года (MC)", fmt_deg(c.mc), "цели, статус и направление роста"))
    else:
        rows.append(("Настрой года (Асцендент Соляра)", "не определяется",
                     "для этой детали нужны точное время и город рождения"))
    sun = c.bodies["Солнце"]
    rows.append((f"{PLANET_GLYPHS['Солнце']} Солнце — главная тема года", f"{sun.house} дом · {fmt_deg(sun.lon)}",
                 HOUSE_THEMES[sun.house]))
    for name in TABLE_PLANETS:
        b = c.bodies[name]
        rows.append((f"{PLANET_GLYPHS[name]} {name}",
                     f"{b.house} дом · {fmt_deg(b.lon)}{' R' if b.retro else ''}",
                     f"{PLANET_ROLE[name]} → {HOUSE_THEMES[b.house]}"))
    return rows
