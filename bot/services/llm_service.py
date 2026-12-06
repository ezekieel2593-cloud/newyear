"""Генерация текстов через OpenAI-совместимый API с безопасным шаблонным fallback."""
from __future__ import annotations

import logging
from typing import Any

from openai import AsyncOpenAI

from bot.services.calculator import ARCANA, ELEMENTS, ZODIAC_EMOJI, arcana_title, element_of

log = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "Ты — тёплый и профессиональный эксперт по Матрице судьбы (22 старших аркана) и западной астрологии. "
    "Пишешь на русском языке, обращаешься на «ты», живо, образно и персонально, без воды и без медицинских, "
    "юридических или финансовых гарантий. Используй эмодзи умеренно. Не используй Markdown-разметку "
    "(звёздочки, решётки), только обычный текст с абзацами."
)

ELEMENT_TREND_2027 = {
    "Огонь": "2027 год зажигает для тебя зелёный свет: время смелых стартов, публичности и проектов, которые давно ждали своего часа.",
    "Земля": "2027 год про укрепление фундамента: деньги, дом и карьера выходят на новый уровень, если действовать системно.",
    "Воздух": "2027 год откроет двери через людей: новые знакомства, обучение и идеи принесут неожиданные возможности.",
    "Вода": "2027 год усилит интуицию и чувства: отношения станут глубже, а внутренний голос подскажет точные решения.",
}

TARIFF_TITLES = {
    "matrix_2027": "Матрица судьбы 2027",
    "astro_2027": "Астрология 2027",
    "combo_2027": "Комбо: Матрица + Астрология 2027",
    "duo_2027": "Комбо для себя и подруги 2027",
}


def _profile_block(u: dict[str, Any]) -> str:
    time = u.get("birth_time") or "неизвестно"
    lines = [
        f"Имя: {u.get('full_name') or 'не указано'}",
        f"Дата рождения: {u.get('birth_date')}",
        f"Время рождения: {time}",
        f"Город рождения: {u.get('birth_city') or 'не указан'}",
        f"Знак зодиака: {u.get('zodiac_sign')} (стихия {element_of(u.get('zodiac_sign') or '')})",
        f"Аркан характера: {arcana_title(u['arcana_personal'])}",
        f"Аркан 2027 года: {arcana_title(u['arcana_year'])}",
        f"Аркан финансов 2027: {arcana_title(u['arcana_finance'])}",
        f"Аркан отношений 2027: {arcana_title(u['arcana_love'])}",
    ]
    return "\n".join(lines)


class LLMService:
    def __init__(self, api_key: str, base_url: str, model: str, timeout: float = 60.0) -> None:
        self.model = model
        self.client: AsyncOpenAI | None = (
            AsyncOpenAI(api_key=api_key, base_url=base_url, timeout=timeout, max_retries=1)
            if api_key.strip()
            else None
        )

    async def _chat(self, prompt: str, max_tokens: int, temperature: float = 0.9) -> str | None:
        if self.client is None:
            return None
        try:
            resp = await self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
                max_tokens=max_tokens,
                temperature=temperature,
            )
            text = (resp.choices[0].message.content or "").strip()
            return text or None
        except Exception:  # noqa: BLE001 — сеть, баланс, лимиты: бот не должен падать
            log.exception("LLM request failed, using fallback")
            return None

    # ---------- бесплатный мини-разбор ----------
    async def generate_free_preview(self, user_data: dict[str, Any], mode: str) -> str:
        focus = {
            "matrix": "Сделай разбор главного аркана 2027 года по Матрице судьбы: его энергия, главный шанс и главная ловушка года.",
            "astro": "Опиши ключевой астрологический тренд 2027 года для этого человека с учётом знака зодиака, стихии, "
                     "времени и города рождения (если время неизвестно — работай с солнечным знаком).",
            "combo": "Сделай яркий синтез: соедини энергию аркана 2027 года и астрологический тренд знака зодиака в единую картину года.",
        }[mode]
        prompt = (
            f"Данные человека:\n{_profile_block(user_data)}\n\n"
            f"{focus}\n"
            "Формат: 2–3 коротких абзаца, всего до 900 символов, с эмодзи. Обращайся по имени. "
            "Пиши интригующе: в конце намекни, что самое важное (точные месяцы, деньги, любовь) раскрыто в полном PDF-прогнозе на 2027 год, "
            "но не продавай навязчиво."
        )
        text = await self._chat(prompt, max_tokens=700)
        return text or self.fallback_preview(user_data, mode)

    # ---------- полный отчёт (под PDF) ----------
    async def generate_full_report(self, user_data: dict[str, Any], tariff: str) -> str:
        systems = {
            "matrix_2027": "только по Матрице судьбы",
            "astro_2027": "только по астрологии",
            "combo_2027": "синтез Матрицы судьбы и астрологии",
            "duo_2027": "синтез Матрицы судьбы и астрологии",
        }.get(tariff, "синтез Матрицы судьбы и астрологии")
        prompt = (
            f"Данные человека:\n{_profile_block(user_data)}\n\n"
            f"Составь глубокий персональный прогноз на 2027 год ({systems}). Структура строго такая:\n"
            "1. Главная энергия 2027 года\n2. Любовь и отношения\n3. Деньги и финансы\n4. Карьера и реализация\n"
            "5. Здоровье и ресурс (без медицинских рекомендаций)\n"
            "6. Прогноз по 12 месяцам (январь–декабрь 2027, по 2–3 предложения на месяц)\n"
            "7. Персональные рекомендации и практики на год\n"
            "Заголовки разделов пиши отдельной строкой. Объём 6000–9000 символов."
        )
        text = await self._chat(prompt, max_tokens=4000, temperature=0.8)
        return text or self.fallback_full_report(user_data, tariff)

    # ---------- fallback ----------
    @staticmethod
    def fallback_preview(u: dict[str, Any], mode: str) -> str:
        name = u.get("full_name") or "друг"
        year_n = u["arcana_year"]
        year = ARCANA[year_n]
        sign = u.get("zodiac_sign") or ""
        element = element_of(sign)
        emoji = ZODIAC_EMOJI.get(sign, "✨")

        matrix_part = (
            f"🔮 {name}, твой главный аркан 2027 года — {year_n} «{year['name']}». "
            f"Это энергия, в которой ключевые темы — {year['meaning']}.\n\n"
            f"💰 Финансы ведёт аркан {arcana_title(u['arcana_finance'])}, "
            f"а в отношениях звучит {arcana_title(u['arcana_love'])}. "
            "Когда эти энергии работают в плюсе — год становится точкой роста."
        )
        astro_part = (
            f"{emoji} {name}, ты — {sign}, стихия {element}: {ELEMENTS.get(element, '')}. "
            f"{ELEMENT_TREND_2027.get(element, '')}\n\n"
            f"🌌 {'Точное время рождения позволит уточнить дома гороскопа' if not u.get('birth_time') else 'Твоё время рождения позволяет увидеть, в какие сферы придут главные перемены'}"
            f"{', а город ' + u['birth_city'] + ' задаёт личную карту неба' if u.get('birth_city') else ''}."
        )
        teaser = (
            "\n\n🗝 Самое интересное — в каких месяцах ждать денег, когда откроется окно для любви "
            "и где год может проверить на прочность — раскрыто в полном PDF-прогнозе на 2027 год."
        )

        if mode == "matrix":
            return matrix_part + teaser
        if mode == "astro":
            return astro_part + teaser
        combo = (
            f"✨ {name}, в 2027 году сходятся две силы: аркан {year_n} «{year['name']}» "
            f"({year['meaning']}) и стихия {element} твоего знака {sign} {emoji}.\n\n"
            f"{ELEMENT_TREND_2027.get(element, '')} Аркан года усиливает это: "
            f"финансы ведёт {arcana_title(u['arcana_finance'])}, любовь — {arcana_title(u['arcana_love'])}."
        )
        return combo + teaser

    @staticmethod
    def fallback_full_report(u: dict[str, Any], tariff: str) -> str:
        title = TARIFF_TITLES.get(tariff, "Прогноз 2027")
        year = ARCANA[u["arcana_year"]]
        return (
            f"{title}\n\n"
            f"Главная энергия 2027 года\nАркан {arcana_title(u['arcana_year'])}: {year['meaning']}.\n\n"
            f"Любовь и отношения\nАркан {arcana_title(u['arcana_love'])}: {ARCANA[u['arcana_love']]['meaning']}.\n\n"
            f"Деньги и финансы\nАркан {arcana_title(u['arcana_finance'])}: {ARCANA[u['arcana_finance']]['meaning']}.\n\n"
            f"Знак зодиака: {u.get('zodiac_sign')}. {ELEMENT_TREND_2027.get(element_of(u.get('zodiac_sign') or ''), '')}\n\n"
            "Подробный прогноз будет сгенерирован после подключения LLM."
        )
