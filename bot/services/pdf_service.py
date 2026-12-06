"""Рендер персональных PDF-гайдов и подарочных сертификатов через WeasyPrint.

WeasyPrint импортируется лениво: на Windows без GTK бот всё равно запустится,
а PDF будет работать в Docker-образе, где установлены системные библиотеки.
"""
from __future__ import annotations

import asyncio
import random
import re
import zlib
from datetime import datetime
from html import escape
from pathlib import Path
from typing import Any

from bot.services.calculator import ARCANA, ELEMENTS, ZODIAC_EMOJI, element_of
from bot.services.llm_service import MONTHS, REPORT_SECTIONS
from bot.tariffs import TARIFF_TITLES

# Эмодзи из LLM-текста в PDF не рендерятся (в DejaVu их нет): вырезаем.
_EMOJI_RE = re.compile(
    "[\U0001F000-\U0001FAFF\U00002700-\U000027BF\U00002B00-\U00002BFF\uFE0F\u200D\u20E3]"
)
_HEADING_PREFIX_RE = re.compile(r"^\s*(#{1,6}\s*|\d+[.)]\s*)")
_MONTH_RE = re.compile(rf"^\s*[-•]?\s*({'|'.join(MONTHS)})\s*[:—–-]\s*(.+)$", re.IGNORECASE)

CSS = """
@page {
  size: A4;
  margin: 20mm 18mm 22mm 18mm;
  background: linear-gradient(180deg, #0a0e24 0%, #141a40 55%, #0c1029 100%);
  @bottom-center {
    content: "Код 2027  ·  " counter(page);
    color: #b8975a; font-family: "DejaVu Sans", sans-serif; font-size: 8.5pt; letter-spacing: 1pt;
  }
}
@page cover { margin: 0; @bottom-center { content: none; } }

* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; }
body {
  font-family: "DejaVu Sans", "Liberation Sans", Arial, sans-serif;
  color: #ebe6f3; font-size: 10.5pt; line-height: 1.6;
}
.serif { font-family: "DejaVu Serif", Georgia, serif; }

/* ---------- обложка ---------- */
.cover {
  page: cover; position: relative; width: 210mm; height: 297mm; overflow: hidden;
  padding: 34mm 22mm 0 22mm; text-align: center;
  background: radial-gradient(circle at 50% 32%, #34397a 0%, #1a1f4d 38%, #0b0e25 75%, #06081a 100%);
  page-break-after: always;
}
.star { position: absolute; border-radius: 50%; background: #fdf8ec; z-index: 0; }
/* текст всегда поверх звёзд */
.cover > div, .cert > div { position: relative; z-index: 1; }
.cover > .star, .cert > .star { position: absolute; z-index: 0; }
.cover > .cover-foot { position: absolute; }
.cert > .frame, .cert > .frame2 { position: absolute; z-index: 0; }
.halo {
  width: 92mm; height: 92mm; margin: 10mm auto 8mm auto; border-radius: 50%;
  border: 1.2pt solid #d8b86a;
  background: radial-gradient(circle, rgba(255,247,226,0.30) 0%, rgba(216,184,106,0.12) 45%, rgba(10,14,36,0) 70%);
  padding-top: 18mm;
}
.halo .num { font-family: "DejaVu Serif", serif; font-size: 58pt; color: #f3d98f; line-height: 1; }
.halo .arc { font-size: 13pt; color: #f6efe0; margin-top: 3mm; letter-spacing: 1pt; }
.halo .lbl { font-size: 8pt; color: #b8975a; letter-spacing: 2pt; text-transform: uppercase; margin-top: 2mm; }
.brand { font-size: 9pt; letter-spacing: 5pt; color: #d8b86a; text-transform: uppercase; }
.title { font-family: "DejaVu Serif", serif; font-size: 30pt; color: #f7e7b4; margin: 6mm 0 2mm; letter-spacing: 1pt; }
.subtitle { font-size: 11pt; color: #cfc7e6; letter-spacing: 1pt; }
.name { font-family: "DejaVu Serif", serif; font-size: 24pt; color: #ffffff; margin-top: 4mm; }
.meta { font-size: 10pt; color: #cfc7e6; margin-top: 3mm; line-height: 1.8; }
.meta b { color: #f3d98f; font-weight: normal; }
.cover-foot { position: absolute; bottom: 16mm; left: 0; right: 0; font-size: 8.5pt; color: #8f87b3; letter-spacing: 2pt; }
.divider { width: 40mm; height: 0.8pt; background: #d8b86a; margin: 6mm auto; }

/* ---------- контент ---------- */
h1 {
  font-family: "DejaVu Serif", serif; font-weight: normal; font-size: 22pt; color: #f3d98f;
  margin: 0 0 6mm 0; letter-spacing: 0.5pt;
}
h2 {
  font-family: "DejaVu Serif", serif; font-weight: normal; font-size: 16pt; color: #f3d98f;
  margin: 9mm 0 4mm 0; padding-bottom: 2mm; border-bottom: 0.8pt solid rgba(216,184,106,0.55);
  page-break-after: avoid;
}
h2 .mark { color: #d8b86a; font-size: 12pt; }
h2.newpage { page-break-before: always; margin-top: 0; }
p { margin: 0 0 3.2mm 0; text-align: justify; hyphens: auto; }
.lead { color: #cfc7e6; font-size: 10pt; }

.codes { width: 100%; border-collapse: separate; border-spacing: 4mm; margin: 0 -4mm; }
.code {
  width: 50%; vertical-align: top; padding: 5mm 5mm 4mm; border-radius: 4mm;
  border: 0.8pt solid rgba(216,184,106,0.6);
  background: linear-gradient(160deg, rgba(255,247,226,0.10) 0%, rgba(255,247,226,0.02) 100%);
}
.code .k { font-size: 8pt; letter-spacing: 1.5pt; text-transform: uppercase; color: #b8975a; }
.code .v { font-family: "DejaVu Serif", serif; font-size: 17pt; color: #fff4d6; margin: 1.5mm 0; }
.code .d { font-size: 9pt; color: #cfc7e6; line-height: 1.45; }
.code.wide { width: 100%; }

.month {
  margin: 0 0 3mm 0; padding: 3mm 4mm; border-left: 2pt solid #d8b86a; border-radius: 1.5mm;
  background: rgba(255,247,226,0.05); page-break-inside: avoid;
}
.month .m { font-family: "DejaVu Serif", serif; color: #f3d98f; font-size: 11.5pt; }
.month p { margin: 1mm 0 0 0; }
ul.tips { margin: 0 0 4mm 0; padding-left: 0; list-style: none; }
ul.tips li { margin: 0 0 2.5mm 0; padding-left: 6mm; position: relative; }
ul.tips li:before { content: "✦"; color: #d8b86a; position: absolute; left: 0; }
.note { margin-top: 8mm; font-size: 8.5pt; color: #8f87b3; text-align: center; }

/* ---------- сертификат ---------- */
.cert {
  page: cover; position: relative; width: 210mm; height: 297mm; overflow: hidden; text-align: center;
  padding: 26mm 20mm 0;
  background: radial-gradient(circle at 50% 40%, #2f3474 0%, #171c48 45%, #07091d 100%);
}
.frame {
  position: absolute; top: 10mm; left: 10mm; right: 10mm; bottom: 10mm;
  border: 1pt solid #d8b86a; border-radius: 4mm;
}
.frame2 {
  position: absolute; top: 13mm; left: 13mm; right: 13mm; bottom: 13mm;
  border: 0.5pt solid rgba(216,184,106,0.5); border-radius: 3mm;
}
.cert .for { font-size: 11pt; color: #cfc7e6; margin-top: 10mm; letter-spacing: 2pt; text-transform: uppercase; }
.cert .who { font-family: "DejaVu Serif", serif; font-size: 30pt; color: #ffffff; margin: 3mm 0; }
.cert .what { font-size: 12pt; color: #f6efe0; margin: 8mm 12mm 0; line-height: 1.6; }
.promo {
  display: inline-block; margin: 12mm auto 4mm; padding: 5mm 12mm; border-radius: 3mm;
  border: 1.2pt dashed #f3d98f; background: rgba(255,247,226,0.08);
  font-family: "DejaVu Sans Mono", monospace; font-size: 24pt; color: #f7e7b4; letter-spacing: 3pt;
}
.how { font-size: 10pt; color: #cfc7e6; margin: 6mm 16mm 0; line-height: 1.7; }
.how b { color: #f3d98f; font-weight: normal; }
"""


def _clean(text: str) -> str:
    text = _EMOJI_RE.sub("", text)
    return text.replace("**", "").replace("__", "").strip()


def _stars(seed: int, count: int = 70) -> str:
    rnd = random.Random(seed)
    out = []
    for _ in range(count):
        size = rnd.choice([0.6, 0.8, 0.8, 1.0, 1.2, 1.6, 2.2])
        opacity = rnd.uniform(0.35, 0.95)
        out.append(
            f'<div class="star" style="left:{rnd.uniform(2, 206):.1f}mm;top:{rnd.uniform(2, 293):.1f}mm;'
            f'width:{size}mm;height:{size}mm;opacity:{opacity:.2f}"></div>'
        )
    return "".join(out)


def _match_section(line: str) -> str | None:
    """Название раздела, если строка — заголовок. Строки без «#» считаются заголовком только при точном совпадении."""
    is_hash = line.lstrip().startswith("#")
    stripped = _HEADING_PREFIX_RE.sub("", line).strip(" :*").lower()
    if not stripped:
        return None
    for title in REPORT_SECTIONS:
        t = title.lower()
        if stripped == t or (is_hash and (stripped.startswith(t[:12]) or t.startswith(stripped[:12]))):
            return title
    return stripped if is_hash else None


def report_text_to_html(text: str) -> str:
    """Превращает текст отчёта (заголовки «## …») в HTML с оформлением месяцев и списков."""
    html: list[str] = []
    tips: list[str] = []

    def flush_tips() -> None:
        if tips:
            html.append('<ul class="tips">' + "".join(f"<li>{t}</li>" for t in tips) + "</ul>")
            tips.clear()

    section_index = 0
    for raw in _clean(text).splitlines():
        line = raw.strip()
        if not line:
            continue
        section = _match_section(line)
        if section:
            flush_tips()
            # Навигатор и советы начинаем с новой страницы
            cls = ' class="newpage"' if section in (REPORT_SECTIONS[4], REPORT_SECTIONS[5]) else ""
            title = section if section in REPORT_SECTIONS else _HEADING_PREFIX_RE.sub("", line).strip()
            html.append(f'<h2{cls}><span class="mark">✦</span> {escape(title)}</h2>')
            section_index += 1
            continue
        m = _MONTH_RE.match(line)
        if m:
            flush_tips()
            html.append(
                f'<div class="month"><div class="m">{escape(m.group(1).capitalize())}</div>'
                f"<p>{escape(m.group(2).strip())}</p></div>"
            )
            continue
        if line[:2] in ("- ", "• ", "* ", "– ", "— "):
            tips.append(escape(line[2:].strip()))
            continue
        flush_tips()
        html.append(f"<p>{escape(line)}</p>")
    flush_tips()
    return "\n".join(html)


def _code_cell(label: str, value: str, desc: str, wide: bool = False) -> str:
    cls = "code wide" if wide else "code"
    colspan = ' colspan="2"' if wide else ""
    return (
        f'<td class="{cls}"{colspan}><div class="k">{escape(label)}</div>'
        f'<div class="v">{escape(value)}</div><div class="d">{escape(desc)}</div></td>'
    )


def build_report_html(profile: dict[str, Any], tariff: str, report_text: str) -> str:
    name = profile.get("full_name") or "Твой прогноз"
    sign = profile.get("zodiac_sign") or ""
    element = element_of(sign)
    yn = profile["arcana_year"]
    year = ARCANA[yn]
    zodiac_symbol = ZODIAC_EMOJI.get(sign, "")
    title = TARIFF_TITLES.get(tariff, "Прогноз 2027") if tariff != "duo_2027" else TARIFF_TITLES["combo_2027"]

    meta = [f"Дата рождения: <b>{escape(profile.get('birth_date') or '')}</b>"]
    meta.append(f"Время: <b>{escape(profile.get('birth_time') or 'не указано')}</b>")
    if profile.get("birth_city"):
        meta.append(f"Город: <b>{escape(profile['birth_city'])}</b>")
    sign_line = f"Знак: <b>{zodiac_symbol} {escape(sign)}</b> · стихия <b>{escape(element)}</b>" if sign else ""

    cover = f"""
<section class="cover">
  {_stars(seed=zlib.crc32(name.encode()))}
  <div class="brand">Код 2027 · Астро и Матрица</div>
  <div class="title">Персональный гайд на 2027 год</div>
  <div class="subtitle">{escape(title)}</div>
  <div class="halo">
    <div class="num">{yn}</div>
    <div class="arc">{escape(year['name'])}</div>
    <div class="lbl">аркан 2027 года</div>
  </div>
  <div class="name">{escape(name)}</div>
  <div class="divider"></div>
  <div class="meta">{' · '.join(meta)}<br>{sign_line}</div>
  <div class="cover-foot">СОЗДАНО {datetime.now().strftime('%d.%m.%Y')} · ТОЛЬКО ДЛЯ ТЕБЯ</div>
</section>"""

    rows = [
        "<tr>"
        + _code_cell("Личный аркан", f"{profile['arcana_personal']} · {ARCANA[profile['arcana_personal']]['name']}",
                     ARCANA[profile["arcana_personal"]]["meaning"])
        + _code_cell("Аркан года", f"{yn} · {year['name']}", year["meaning"])
        + "</tr>",
        "<tr>"
        + _code_cell("Аркан финансов", f"{profile['arcana_finance']} · {ARCANA[profile['arcana_finance']]['name']}",
                     ARCANA[profile["arcana_finance"]]["meaning"])
        + _code_cell("Аркан отношений", f"{profile['arcana_love']} · {ARCANA[profile['arcana_love']]['name']}",
                     ARCANA[profile["arcana_love"]]["meaning"])
        + "</tr>",
    ]
    if sign:
        rows.append(
            "<tr>" + _code_cell("Знак и стихия", f"{zodiac_symbol} {sign} · {element}",
                                f"Стихия {element}: {ELEMENTS.get(element, '')}.", wide=True) + "</tr>"
        )
    codes = f"""
<section>
  <h1>Твои коды 2027 года</h1>
  <p class="lead">Это опорные точки твоего года. Аркан года задаёт главную тему, аркан финансов подсказывает,
  как растут деньги, аркан отношений раскрывает сценарий любви. Возвращайся к этой странице,
  когда нужно быстро вспомнить свой курс.</p>
  <table class="codes">{''.join(rows)}</table>
  <p class="note">Расчёт по системе 22 старших арканов: числа больше 22 сводятся к сумме цифр.</p>
</section>"""

    body = f"""
<section>
  <h2 class="newpage"><span class="mark">✦</span> Как читать этот гайд</h2>
  <p>Этот прогноз составлен лично для тебя, {escape(name)}. Он не предсказывает судьбу,
  а показывает энергии и возможности 2027 года, на которые стоит опираться.</p>
  {report_text_to_html(report_text)}
  <p class="note">Прогноз носит информационно-развлекательный характер и не заменяет консультацию специалистов.</p>
</section>"""

    return f"""<!DOCTYPE html><html lang="ru"><head><meta charset="utf-8">
<title>Код 2027: {escape(name)}</title><style>{CSS}</style></head>
<body>{cover}{codes}{body}</body></html>"""


def build_certificate_html(friend_name: str, giver_name: str, promo_code: str, bot_username: str) -> str:
    link = f"t.me/{bot_username}?start=promo_{promo_code}" if bot_username else ""
    how_link = f"Открой ссылку <b>{escape(link)}</b><br>или " if link else ""
    return f"""<!DOCTYPE html><html lang="ru"><head><meta charset="utf-8">
<title>Подарочный сертификат</title><style>{CSS}</style></head><body>
<section class="cert">
  {_stars(seed=zlib.crc32(promo_code.encode()), count=80)}
  <div class="frame"></div><div class="frame2"></div>
  <div class="brand">Код 2027 · Астро и Матрица</div>
  <div class="title">Подарочный сертификат</div>
  <div class="divider"></div>
  <div class="for">для</div>
  <div class="who">{escape(friend_name)}</div>
  <div class="subtitle">с любовью от {escape(giver_name)}</div>
  <div class="what">Персональный PDF-прогноз на 2027 год<br>
  <b style="color:#f3d98f;font-weight:normal">Комбо: Матрица судьбы + Астрология</b><br>
  любовь · деньги · карьера · здоровье · 12 месяцев</div>
  <div class="promo">{escape(promo_code)}</div>
  <div class="how">{how_link}найди в Telegram бота <b>@{escape(bot_username or 'бота')}</b>,
  нажми «У меня есть промокод» и введи код.<br>Сертификат действует до 31.12.2027.</div>
</section></body></html>"""


def _render(html: str) -> bytes:
    from weasyprint import HTML  # ленивый импорт: нужен pango/cairo

    return HTML(string=html).write_pdf()


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r"[^\w\-]+", "_", name, flags=re.UNICODE).strip("_")
    return cleaned[:40] or "guide"


class PdfService:
    def __init__(self, pdf_dir: str, bot_username: str = "") -> None:
        self.dir = Path(pdf_dir)
        self.bot_username = bot_username

    async def _save(self, html: str, filename: str) -> Path:
        self.dir.mkdir(parents=True, exist_ok=True)
        data = await asyncio.to_thread(_render, html)
        path = self.dir / filename
        await asyncio.to_thread(path.write_bytes, data)
        return path

    async def render_report(self, profile: dict[str, Any], tariff: str, report_text: str, order_id: int) -> Path:
        html = build_report_html(profile, tariff, report_text)
        name = _safe_filename(profile.get("full_name") or "")
        return await self._save(html, f"Kod2027_{order_id}_{name}.pdf")

    async def render_certificate(self, friend_name: str, giver_name: str, promo_code: str, order_id: int) -> Path:
        html = build_certificate_html(friend_name, giver_name, promo_code, self.bot_username)
        return await self._save(html, f"Kod2027_gift_{order_id}_{_safe_filename(friend_name)}.pdf")
