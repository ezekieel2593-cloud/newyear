"""Расчёты по Матрице судьбы (22 старших аркана) и определение знака зодиака."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime

TARGET_YEAR = 2027

ARCANA: dict[int, dict[str, str]] = {
    1: {"name": "Маг", "meaning": "воля, старт новых проектов, умение превращать идеи в результат"},
    2: {"name": "Верховная Жрица", "meaning": "интуиция, тайные знания, внутренний голос и мудрость"},
    3: {"name": "Императрица", "meaning": "изобилие, женственность, творчество и рост во всём"},
    4: {"name": "Император", "meaning": "структура, лидерство, стабильность и личная власть"},
    5: {"name": "Иерофант", "meaning": "наставничество, традиции, обучение и сильные союзы"},
    6: {"name": "Влюблённые", "meaning": "любовь, важный выбор, гармония и притяжение"},
    7: {"name": "Колесница", "meaning": "движение вперёд, победы, путешествия и уверенный контроль"},
    8: {"name": "Справедливость", "meaning": "баланс, честность, закон причины и следствия"},
    9: {"name": "Отшельник", "meaning": "поиск себя, глубина, мудрость и осознанные решения"},
    10: {"name": "Колесо Фортуны", "meaning": "удача, судьбоносные повороты, циклы и шанс"},
    11: {"name": "Сила", "meaning": "энергия, смелость, страсть и внутренняя мощь"},
    12: {"name": "Повешенный", "meaning": "новый взгляд, служение, отпускание старого"},
    13: {"name": "Смерть", "meaning": "трансформация, обновление, завершение старых циклов"},
    14: {"name": "Умеренность", "meaning": "гармония, исцеление, терпение и золотая середина"},
    15: {"name": "Дьявол", "meaning": "харизма, магнетизм, деньги и работа с искушениями"},
    16: {"name": "Башня", "meaning": "резкие перемены, освобождение, построение нового фундамента"},
    17: {"name": "Звезда", "meaning": "надежда, вдохновение, известность и исполнение желаний"},
    18: {"name": "Луна", "meaning": "интуиция, тайны, творчество и работа со страхами"},
    19: {"name": "Солнце", "meaning": "успех, радость, ясность и яркая самореализация"},
    20: {"name": "Суд", "meaning": "пробуждение, связь с родом, второй шанс"},
    21: {"name": "Мир", "meaning": "целостность, завершение, расширение границ и масштаб"},
    22: {"name": "Шут", "meaning": "свобода, лёгкость, новые начинания и доверие жизни"},
}

# (знак, стихия, (месяц_начала, день_начала))
_ZODIAC = [
    ("Козерог", "Земля", (12, 22)),
    ("Водолей", "Воздух", (1, 20)),
    ("Рыбы", "Вода", (2, 19)),
    ("Овен", "Огонь", (3, 21)),
    ("Телец", "Земля", (4, 20)),
    ("Близнецы", "Воздух", (5, 21)),
    ("Рак", "Вода", (6, 21)),
    ("Лев", "Огонь", (7, 23)),
    ("Дева", "Земля", (8, 23)),
    ("Весы", "Воздух", (9, 23)),
    ("Скорпион", "Вода", (10, 23)),
    ("Стрелец", "Огонь", (11, 22)),
]

ZODIAC_EMOJI = {
    "Овен": "♈", "Телец": "♉", "Близнецы": "♊", "Рак": "♋", "Лев": "♌", "Дева": "♍",
    "Весы": "♎", "Скорпион": "♏", "Стрелец": "♐", "Козерог": "♑", "Водолей": "♒", "Рыбы": "♓",
}

ELEMENTS = {
    "Огонь": "энергия, смелость и инициатива",
    "Земля": "практичность, стабильность и материальный результат",
    "Воздух": "идеи, общение и новые связи",
    "Вода": "чувства, интуиция и глубина отношений",
}


def digit_sum(n: int) -> int:
    return sum(int(c) for c in str(abs(n)))


def reduce_arcana(n: int) -> int:
    """Приводит число к диапазону 1–22: пока > 22 — сумма цифр."""
    n = abs(n)
    while n > 22:
        n = digit_sum(n)
    return n if n > 0 else 22


def parse_date(value: str) -> date:
    """Парсит ДД.ММ.ГГГГ. Бросает ValueError при неверном формате или нереальной дате."""
    d = datetime.strptime(value.strip(), "%d.%m.%Y").date()
    if not (1900 <= d.year <= date.today().year) or d > date.today():
        raise ValueError("date out of range")
    return d


def zodiac_sign(d: date) -> tuple[str, str]:
    """Возвращает (знак, стихия)."""
    md = (d.month, d.day)
    result = _ZODIAC[0]  # Козерог по умолчанию (конец декабря — начало января)
    for sign in _ZODIAC[1:]:
        if md >= sign[2]:
            result = sign
    if md >= _ZODIAC[0][2]:
        result = _ZODIAC[0]
    return result[0], result[1]


@dataclass(slots=True)
class MatrixResult:
    personal: int
    year: int
    finance: int
    love: int

    def as_dict(self) -> dict[str, int]:
        return asdict(self)


def calc_matrix(d: date, target_year: int = TARGET_YEAR) -> MatrixResult:
    personal = reduce_arcana(d.day)
    year = reduce_arcana(digit_sum(d.day) + digit_sum(d.month) + digit_sum(target_year))
    finance = reduce_arcana(year + d.month)
    love = reduce_arcana(year + personal)
    return MatrixResult(personal=personal, year=year, finance=finance, love=love)


def arcana_title(n: int) -> str:
    return f"{n} — {ARCANA[n]['name']}"


def calculate_profile(birth_date: str) -> dict[str, object]:
    """Полный расчёт для сохранения в БД."""
    d = parse_date(birth_date)
    m = calc_matrix(d)
    sign, element = zodiac_sign(d)
    return {
        "zodiac_sign": sign,
        "element": element,
        "arcana_personal": m.personal,
        "arcana_year": m.year,
        "arcana_finance": m.finance,
        "arcana_love": m.love,
    }


def element_of(sign: str) -> str:
    for name, element, _ in _ZODIAC:
        if name == sign:
            return element
    return ""
