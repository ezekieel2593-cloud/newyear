"""Рендер персональных PDF-гайдов и подарочных сертификатов через WeasyPrint.

Стиль: светлый мрамор, жемчужные сферы, тёплые коричнево-пудровые тона,
тонкий антиквенный шрифт заголовков, разреженные капительные подписи.

WeasyPrint импортируется лениво: на Windows без GTK бот всё равно запустится,
а PDF будет работать в Docker-образе, где установлены системные библиотеки.
"""
from __future__ import annotations

import asyncio
import base64
import math
import random
import re
import zlib
from datetime import datetime
from html import escape
from pathlib import Path
from typing import Any

from bot.services.calculator import ARCANA, ELEMENTS, ZODIAC_EMOJI, element_of
from bot.services.llm_service import ALL_SECTIONS, MONTHS
from bot.services.astro2027 import HOUSE_THEMES, SIGN_RULER, key_transit, saturn_theme
from bot.services.solar_service import SolarChart, fmt_deg, solar_table
from bot.tariffs import TARIFF_TITLES

# Эмодзи из LLM-текста в PDF не рендерятся: вырезаем.
_EMOJI_RE = re.compile(
    "[\U0001F000-\U0001FAFF\U00002700-\U000027BF\U00002B00-\U00002BFF\uFE0F\u200D\u20E3]"
)
_HEADING_PREFIX_RE = re.compile(r"^\s*(#{1,6}\s*|\d+[.)]\s*)")
_MONTH_RE = re.compile(rf"^\s*[-•]?\s*({'|'.join(MONTHS)})\s*[:—–-]\s*(.+)$", re.IGNORECASE)
# «5 дом (любовь и творчество): …», «5-й дом Соляра — …»
_HOUSE_RE = re.compile(
    r"^\s*[-•]?\s*(1[0-2]|[1-9])\s*(?:-?й)?\s+дом(?:\s+соляра)?\s*(?:\(([^)]{1,60})\))?\s*[:—–-]\s*(.+)$",
    re.IGNORECASE,
)

ZODIAC_GLYPHS = "♈♉♊♋♌♍♎♏♐♑♒♓"

# Палитра
INK = "#3b302c"       # основной текст
COCOA = "#5e4237"     # подписи, капитель
TAUPE = "#b7a59a"     # линии
PEARL = "#f7f3ef"     # фон

ASSETS = Path(__file__).resolve().parent.parent / "assets"


def _data_uri(name: str, mime: str = "image/jpeg") -> str:
    """Картинка фона, встроенная в HTML (не зависит от путей и base_url)."""
    path = ASSETS / name
    if not path.exists():
        return ""
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode()


COVER_BG = _data_uri("cover_bg.jpg")
PAGE_BG = _data_uri("page_bg.jpg")
COVER_PORTRAIT = _data_uri("cover_portrait.png", "image/png")

CSS = f"""
@page {{
  size: A4;
  margin: 24mm 20mm 22mm 20mm;
  background: #f7f4f1;
  @top-left {{
    content: "КОД 2027  /  ПЕРСОНАЛЬНЫЙ ГАЙД";
    font-family: "DejaVu Sans", sans-serif; font-size: 6.5pt; letter-spacing: 1.2pt; color: {COCOA};
    vertical-align: bottom; padding-bottom: 2mm; border-bottom: 0.4pt solid {TAUPE}; width: 170mm;
  }}
  @bottom-center {{
    content: "— " counter(page) " —";
    font-family: "DejaVu Sans", sans-serif; font-size: 7.5pt; color: {COCOA}; letter-spacing: 1pt;
  }}
}}
@page cover {{ margin: 0; @top-left {{ content: none; border: none; }} @bottom-center {{ content: none; }} }}

* {{ box-sizing: border-box; }}
html, body {{ margin: 0; padding: 0; }}
body {{
  font-family: "DejaVu Sans", "Liberation Sans", Arial, sans-serif;
  color: {INK}; font-size: 9.8pt; line-height: 1.62;
}}
.serif, h1, h2, .title, .name, .who {{
  font-family: "EB Garamond", "Cormorant Garamond", "DejaVu Serif", Georgia, serif; font-weight: normal;
}}

/* ---------- мраморный декор: прожилки и жемчуг ---------- */
.decor {{ position: fixed; top: -24mm; left: -20mm; width: 210mm; height: 297mm; z-index: -1; }}
.vein {{ position: absolute; height: 0.35mm; background: #cfc6c0; transform-origin: 0 0; }}
.pearl {{
  position: absolute; border-radius: 50%;
  background: radial-gradient(circle at 34% 30%, #ffffff 0%, #f6f2ee 30%, #e4dcd5 68%, #cfc4bb 100%);
}}
.glow {{
  position: absolute; border-radius: 50%;
  background: radial-gradient(circle, rgba(255,255,255,0.85) 0%, rgba(255,255,255,0) 70%);
}}

/* Фон на весь лист A4: fixed повторяется на каждой странице, сдвиг компенсирует поля @page */
.pagebg {{ position: fixed; top: -24mm; left: -20mm; width: 210mm; height: 297mm; z-index: -1; }}
.pagebg img {{ width: 210mm; height: 297mm; display: block; }}

/* ---------- обложка ---------- */
.cover {{
  page: cover; position: relative; width: 210mm; height: 297mm; overflow: hidden;
  background: #f2ede8 url("{COVER_BG}") no-repeat center / cover;
  page-break-after: always;
}}
.cover > div {{ position: absolute; }}
.cover-top {{
  top: 12mm; left: 14mm; right: 14mm; padding-bottom: 2mm; border-bottom: 0.4pt solid {TAUPE};
  font-size: 6.5pt; letter-spacing: 1.2pt; color: {COCOA};
}}
.shelf {{
  left: 0; right: 0; bottom: 0; height: 70mm;
  background: linear-gradient(180deg, #f4f0ec 0%, #e9e2dc 100%); border-top: 0.6pt solid #ddd3cb;
}}
.arch {{
  left: 14mm; top: 40mm; width: 82mm; height: 150mm; border-radius: 41mm 41mm 0 0;
  background: linear-gradient(180deg, #ffffff 0%, #f1ebe6 100%); border: 0.5pt solid #e1d7cf;
}}
.wheel-bg {{ left: 12mm; top: 54mm; width: 86mm; height: 86mm; border-radius: 50%;
  background: radial-gradient(circle, rgba(255,255,255,0.8) 0%, rgba(255,255,255,0.4) 58%, rgba(255,255,255,0) 72%); }}
.wheel {{ left: 20mm; top: 62mm; width: 70mm; height: 70mm; border-radius: 50%; border: 0.5pt solid {TAUPE}; }}
.wheel-in {{ left: 31mm; top: 73mm; width: 48mm; height: 48mm; border-radius: 50%; border: 0.4pt solid #cdbfb5; }}
.wheel-core {{ left: 43mm; top: 85mm; width: 24mm; height: 24mm; border-radius: 50%;
  background: radial-gradient(circle at 34% 30%, #ffffff 0%, #f3eee9 40%, #d9cfc6 100%); }}
.glyph {{ width: 8mm; text-align: center; font-family: "DejaVu Sans", sans-serif; font-size: 10pt; color: #9b867a; }}
.portrait {{ left: 0; top: 79.4mm; width: 117.5mm; height: 97mm; }}
.portrait img {{ width: 117.5mm; height: 97mm; display: block; }}
.arc-num {{ margin-top: 8mm; text-align: center; }}
.arc-num .n {{ font-family: "EB Garamond", "DejaVu Serif", serif; font-size: 40pt; color: {COCOA}; line-height: 1; }}
.arc-num .l {{ font-size: 6.5pt; letter-spacing: 1.6pt; color: {COCOA}; margin-top: 2mm; }}
.arc-num .a {{ font-family: "EB Garamond", "DejaVu Serif", serif; font-size: 13pt; color: {INK}; margin-top: 1mm; }}
.cover-text {{ left: 104mm; right: 12mm; top: 50mm; text-align: center; }}
.title {{ font-size: 40pt; line-height: 1.02; color: {INK}; letter-spacing: 0.5pt; }}
.subtitle {{ font-family: "EB Garamond", "DejaVu Serif", serif; font-size: 12pt; letter-spacing: 1.5pt;
  color: {COCOA}; margin-top: 4mm; text-transform: lowercase; }}
.rule {{ width: 46mm; height: 0.4pt; background: {TAUPE}; margin: 6mm auto; }}
.tags {{ font-size: 6.8pt; letter-spacing: 1.6pt; color: {COCOA}; line-height: 2; }}
.name {{ font-size: 22pt; color: {INK}; margin-top: 9mm; }}
.meta {{ font-size: 7.6pt; color: {COCOA}; margin-top: 3mm; line-height: 1.9; }}
.cover-foot {{ left: 0; right: 0; bottom: 12mm; text-align: center; font-size: 6.5pt; letter-spacing: 1.6pt; color: {COCOA}; }}

/* ---------- заголовки разделов ---------- */
.head {{ text-align: center; margin: 2mm 0 8mm 0; page-break-after: avoid; }}
.head.newpage {{ page-break-before: always; }}
.kicker {{ font-size: 7.4pt; font-weight: bold; letter-spacing: 1pt; color: {COCOA}; text-transform: uppercase; }}
h1, h2 {{ font-size: 27pt; line-height: 1.1; color: {INK}; margin: 0.5mm 0 0 0; }}
.orn {{ margin-top: 5mm; font-size: 9pt; color: #a58e80; }}
.orn span {{ display: inline-block; width: 26mm; height: 0.4pt; background: {TAUPE}; vertical-align: middle; margin: 0 4mm; }}

h3 {{ font-size: 7.8pt; font-weight: bold; letter-spacing: 0.6pt; color: {COCOA}; text-transform: uppercase;
  margin: 6mm 0 2.5mm 0; page-break-after: avoid; }}
p {{ margin: 0 0 3mm 0; text-align: left; hyphens: auto; }}
.lead {{ font-family: "EB Garamond", "DejaVu Serif", serif; font-size: 12.5pt; color: {COCOA};
  text-align: center; margin: 0 8mm 7mm; line-height: 1.45; }}

/* ---------- карточки кодов ---------- */
.codes {{ width: 100%; border-collapse: separate; border-spacing: 3.5mm; margin: 0 -3.5mm; }}
.code {{
  width: 50%; vertical-align: top; padding: 5mm 5mm 4mm; text-align: center;
  background: rgba(255,255,255,0.62); border: 0.4pt solid #ddd1c8;
}}
.code .k {{ font-size: 6.6pt; font-weight: bold; letter-spacing: 1.2pt; text-transform: uppercase; color: {COCOA}; }}
.code .v {{ font-family: "EB Garamond", "DejaVu Serif", serif; font-size: 17pt; color: {INK}; margin: 2mm 0 1mm; }}
.code .s {{ width: 14mm; height: 0.4pt; background: {TAUPE}; margin: 2mm auto; }}
.code .d {{ font-size: 8.3pt; color: #5a4c46; line-height: 1.5; }}
.code.wide {{ width: 100%; }}

/* ---------- таблица Соляра ---------- */
table.solar {{ width: 100%; border-collapse: collapse; margin: 1mm 0 4mm; page-break-inside: avoid;
  background: rgba(255,255,255,0.62); border: 0.4pt solid #ddd1c8; }}
table.solar td {{ padding: 2mm 3mm; border-bottom: 0.4pt solid #e6ddd6; vertical-align: top; font-size: 8.4pt; }}
table.solar tr:last-child td {{ border-bottom: none; }}
table.solar td.k {{ width: 30%; font-size: 6.8pt; font-weight: bold; letter-spacing: 0.8pt;
  text-transform: uppercase; color: {COCOA}; }}
table.solar td.v {{ width: 27%; font-family: "EB Garamond", "DejaVu Serif", serif; font-size: 11pt; color: {INK}; }}
table.solar td.d {{ color: #5a4c46; line-height: 1.45; }}

/* ---------- навигатор и списки ---------- */
.month {{
  margin: 0 0 2.6mm 0; padding: 2.6mm 4mm 2.4mm; background: rgba(255,255,255,0.6);
  border-left: 0.8pt solid #a58e80; page-break-inside: avoid;
}}
.month .m {{ font-size: 7.4pt; font-weight: bold; letter-spacing: 1pt; text-transform: uppercase; color: {COCOA}; }}
.month p {{ margin: 0.8mm 0 0 0; font-size: 9.2pt; }}
ul.tips {{ margin: 0 0 4mm 0; padding-left: 0; list-style: none; }}
ul.tips li {{ margin: 0 0 2.2mm 0; padding-left: 5mm; position: relative; }}
ul.tips li:before {{ content: "•"; color: {COCOA}; position: absolute; left: 0.5mm; }}
.note {{ margin-top: 8mm; font-size: 7.4pt; color: #8a776d; text-align: center; }}

/* ---------- сертификат ---------- */
.cert {{
  page: cover; position: relative; width: 210mm; height: 297mm; overflow: hidden; text-align: center;
  background: #f2ede8 url("{PAGE_BG}") no-repeat center / cover;
}}
.cert > div {{ position: absolute; }}
.frame {{ top: 12mm; left: 12mm; right: 12mm; bottom: 12mm; border: 0.5pt solid {TAUPE}; }}
.frame2 {{ top: 15mm; left: 15mm; right: 15mm; bottom: 15mm; border: 0.3pt solid #d8ccc3; }}
.cert-body {{ top: 34mm; left: 24mm; right: 24mm; }}
.cert .for {{ font-size: 7.4pt; font-weight: bold; color: {COCOA}; margin-top: 10mm; letter-spacing: 1.6pt; text-transform: uppercase; }}
.cert .who {{ font-size: 34pt; color: {INK}; margin: 2mm 0; }}
.cert .from {{ font-family: "EB Garamond", "DejaVu Serif", serif; font-size: 12pt; color: {COCOA}; }}
.cert .what {{ font-size: 9.6pt; color: {INK}; margin: 9mm 10mm 0; line-height: 1.75; }}
.cert .what b {{ font-family: "EB Garamond", "DejaVu Serif", serif; font-size: 13pt; font-weight: normal; color: {COCOA}; }}
.promo {{
  display: inline-block; margin: 11mm auto 4mm; padding: 4.5mm 11mm;
  border: 0.6pt solid #a58e80; background: rgba(255,255,255,0.7);
  font-family: "DejaVu Sans Mono", monospace; font-size: 20pt; color: {INK}; letter-spacing: 3pt;
}}
.how {{ font-size: 8.4pt; color: #5a4c46; margin: 6mm 12mm 0; line-height: 1.8; }}
.how b {{ color: {COCOA}; }}
"""


def _clean(text: str) -> str:
    text = _EMOJI_RE.sub("", text)
    return text.replace("**", "").replace("__", "").strip()


def _decor(seed: int, fixed: bool = True) -> str:
    """Мраморные прожилки, мягкие блики и жемчужные сферы (координаты страницы A4 в мм)."""
    rnd = random.Random(seed)
    parts: list[str] = []
    for _ in range(9):
        x, y = rnd.uniform(-20, 200), rnd.uniform(-10, 280)
        parts.append(
            f'<div class="vein" style="left:{x:.1f}mm;top:{y:.1f}mm;width:{rnd.uniform(40, 120):.0f}mm;'
            f'transform:rotate({rnd.uniform(15, 55):.0f}deg);opacity:{rnd.uniform(0.25, 0.55):.2f}"></div>'
        )
    parts.append('<div class="glow" style="left:120mm;top:-30mm;width:140mm;height:140mm"></div>')
    for left, top, size in [(168, 248, 30), (150, 268, 16), (186, 270, 20)]:
        parts.append(f'<div class="pearl" style="left:{left}mm;top:{top}mm;width:{size}mm;height:{size}mm;opacity:0.75"></div>')
    cls = "decor" if fixed else "decor-static"
    style = "" if fixed else ' style="position:absolute;top:0;left:0;width:210mm;height:297mm"'
    return f'<div class="{cls}"{style}>{"".join(parts)}</div>'


def _wheel() -> str:
    """Зодиакальный круг в арке обложки."""
    cx, cy, r = 55.0, 97.0, 29.5  # центр круга и радиус размещения знаков, мм
    out = ['<div class="wheel-bg"></div>', '<div class="wheel"></div>', '<div class="wheel-in"></div>', '<div class="wheel-core"></div>']
    for i, g in enumerate(ZODIAC_GLYPHS):
        a = math.radians(i * 30 - 90)
        x, y = cx + r * math.cos(a) - 4, cy + r * math.sin(a) - 2.6
        out.append(f'<div class="glyph" style="left:{x:.1f}mm;top:{y:.1f}mm">{g}\ufe0e</div>')
    return "".join(out)


def _head(kicker: str, title: str, newpage: bool = True, mark: str = "✦") -> str:
    cls = "head newpage" if newpage else "head"
    return (
        f'<div class="{cls}"><div class="kicker">{escape(kicker)}</div><h2>{escape(title)}</h2>'
        f'<div class="orn"><span></span>{mark}<span></span></div></div>'
    )


def _match_section(line: str) -> str | None:
    """Название раздела, если строка — заголовок. Строки без «#» считаются заголовком только при точном совпадении."""
    is_hash = line.lstrip().startswith("#")
    stripped = _HEADING_PREFIX_RE.sub("", line).strip(" :*").lower()
    if not stripped:
        return None
    for title in ALL_SECTIONS:
        t = title.lower()
        if stripped == t or (is_hash and (stripped.startswith(t[:12]) or t.startswith(stripped[:12]))):
            return title
    return stripped if is_hash else None


def report_text_to_html(text: str) -> str:
    """Превращает текст отчёта (заголовки «## …») в HTML: каждый раздел с новой страницы."""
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
            section_index += 1
            title = section if section in ALL_SECTIONS else _HEADING_PREFIX_RE.sub("", line).strip()
            html.append(_head(f"Глава {section_index}", title.capitalize() if title.islower() else title))
            continue
        m = _MONTH_RE.match(line)
        if m:
            flush_tips()
            html.append(
                f'<div class="month"><div class="m">{escape(m.group(1).capitalize())}</div>'
                f"<p>{escape(m.group(2).strip())}</p></div>"
            )
            continue
        h = _HOUSE_RE.match(line)
        if h:
            flush_tips()
            num = int(h.group(1))
            theme = (h.group(2) or HOUSE_THEMES.get(num, "")).strip()
            html.append(
                f'<div class="month"><div class="m">{num} дом Соляра · {escape(theme)}</div>'
                f"<p>{escape(h.group(3).strip())}</p></div>"
            )
            continue
        if line[:2] in ("- ", "• ", "* ", "– ", "— "):
            tips.append(escape(line[2:].strip()))
            continue
        flush_tips()
        # Короткая строка с двоеточием на конце: подзаголовок капителью
        if len(line) <= 60 and line.endswith(":"):
            html.append(f"<h3>{escape(line.rstrip(':'))}</h3>")
            continue
        html.append(f"<p>{escape(line)}</p>")
    flush_tips()
    return "\n".join(html)


def _code_cell(label: str, value: str, desc: str, wide: bool = False) -> str:
    cls = "code wide" if wide else "code"
    colspan = ' colspan="2"' if wide else ""
    return (
        f'<td class="{cls}"{colspan}><div class="k">{escape(label)}</div>'
        f'<div class="v">{escape(value)}</div><div class="s"></div><div class="d">{escape(desc)}</div></td>'
    )


def build_report_html(profile: dict[str, Any], tariff: str, report_text: str) -> str:
    name = profile.get("full_name") or "Твой прогноз"
    sign = profile.get("zodiac_sign") or ""
    element = element_of(sign)
    yn = profile["arcana_year"]
    year = ARCANA[yn]
    zodiac_symbol = ZODIAC_EMOJI.get(sign, "")
    title = TARIFF_TITLES.get(tariff, "Прогноз 2027") if tariff != "duo_2027" else TARIFF_TITLES["combo_2027"]
    seed = zlib.crc32(name.encode())

    meta = [f"ДАТА РОЖДЕНИЯ {escape(profile.get('birth_date') or '')}"]
    if profile.get("birth_time"):
        meta.append(f"ВРЕМЯ {escape(profile['birth_time'])}")
    if profile.get("birth_city"):
        meta.append(escape(profile["birth_city"]).upper())
    mode = {"matrix_2027": "matrix", "astro_2027": "astro"}.get(tariff, "combo")
    chart = profile.get("solar") if mode != "matrix" else None
    chart = chart if isinstance(chart, SolarChart) else None
    sign_line = (f"{zodiac_symbol} {escape(sign).upper()} · СТИХИЯ {escape(element).upper()}"
                 if sign and mode != "matrix" else "")
    if chart:
        sign_line += f"<br>СОЛЯР {escape(chart.moment_short()).upper()}"
        if chart.precise and chart.asc is not None:
            sign_line += f" · ASC {escape(fmt_deg(chart.asc)).upper()}"
    if mode == "astro" and chart:
        badge = (f'<div class="arc-num"><div class="n">{chart.focus_house}</div><div class="l">ГЛАВНЫЙ ДОМ ГОДА</div>'
                 f'<div class="a">{escape(HOUSE_THEMES[chart.focus_house])}</div></div>')
    elif mode == "astro":
        badge = (f'<div class="arc-num"><div class="n">{zodiac_symbol}</div><div class="l">ЗНАК ЗОДИАКА</div>'
                 f'<div class="a">{escape(sign)} · {escape(SIGN_RULER.get(sign, ""))}</div></div>')
    else:
        badge = (f'<div class="arc-num"><div class="n">{yn}</div><div class="l">АРКАН 2027 ГОДА</div>'
                 f'<div class="a">{escape(year["name"])}</div></div>')

    cover = f"""
<section class="cover">
  {f'<div class="portrait"><img src="{COVER_PORTRAIT}"></div>' if COVER_PORTRAIT else _wheel()}
  <div class="cover-top">КОД 2027  /  ПЕРСОНАЛЬНЫЙ ГАЙД</div>
  <div class="cover-text">
    <div class="title">Твой<br>2027</div>
    <div class="subtitle">{escape(title)}</div>
    <div class="rule"></div>
    <div class="tags">ДЕНЬГИ · ЛЮБОВЬ · РЕСУРС<br>12 МЕСЯЦЕВ</div>
    <div class="name">{escape(name)}</div>
    <div class="meta">{' · '.join(meta)}<br>{sign_line}</div>
    {badge}
  </div>
  <div class="cover-foot">СОЗДАНО {datetime.now().strftime('%d.%m.%Y')} · ТОЛЬКО ДЛЯ ТЕБЯ</div>
</section>"""

    astro_rows = [
        "<tr>" + _code_cell("Знак зодиака", f"{zodiac_symbol} {sign}", f"Солнечный знак: основа характера и вектора года.")
        + _code_cell("Стихия", element or "—", f"{ELEMENTS.get(element, '')}.") + "</tr>",
        "<tr>" + _code_cell("Планета-управитель", SIGN_RULER.get(sign, "—"), "Задаёт стиль действий и источник силы.")
        + _code_cell("Время и место рождения",
                     " · ".join(x for x in (profile.get("birth_time") or "время не указано",
                                            profile.get("birth_city") or "") if x),
                     "Уточняют асцендент и дома гороскопа.") + "</tr>",
        "<tr>" + (
            _code_cell(f"Соляр на {chart.guide} год · главная тема",
                       f"{HOUSE_THEMES[chart.focus_house]}",
                       f"Старт личного года: {chart.moment_short()}. {chart.focus_label}.", wide=True)
            if chart else
            _code_cell("Ключевой транзит 2027", "Юпитер · Сатурн", f"{key_transit(sign)}. {saturn_theme(sign)}.",
                       wide=True)
        ) + "</tr>",
    ]
    solar_block = ""
    if chart:
        trs = "".join(f'<tr><td class="k">{escape(k)}</td><td class="v">{escape(v)}</td><td class="d">{escape(d)}</td></tr>'
                      for k, v, d in solar_table(chart))
        caption = ("Карта построена на точный момент возвращения Солнца в точку вашего рождения."
                   if chart.precise else
                   "Точное время или город рождения не указаны, поэтому часть деталей (например, Асцендент) уточнить нельзя. "
                   "Главная тема года и помесячный прогноз всё равно рассчитаны.")
        solar_block = (f'<h3>Соляр на {chart.guide} год: ключевые показатели</h3><table class="solar">{trs}</table>'
                       f'<p class="note" style="margin-top:0">{escape(caption)}</p>')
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
    if mode == "astro" and chart:
        rows = astro_rows
        how = ("Соляр — карта момента, когда Солнце возвращается в точку твоего рождения: она описывает весь "
               "личный год. Асцендент Соляра задаёт тон года, дома показывают сферы жизни, планеты в них — "
               "события, а транзиты 2027 по домам Соляра подсказывают, когда и где действовать.")
        note = "Астрономический расчёт Соляра по эфемеридам NASA/JPL (DE440), тропический зодиак."
    elif mode == "astro":
        rows = astro_rows
        how = ("Солнечный знак и стихия описывают твою природу, планета-управитель — источник силы, "
               "а транзиты Юпитера и Сатурна, затмения и ретроградные периоды показывают, когда и где действовать.")
        note = "Астрологический расчёт по солнечному знаку и транзитам 2027 года."
    elif mode == "matrix":
        how = ("Аркан года задаёт главную тему, аркан финансов подсказывает, как растут деньги, "
               "аркан отношений раскрывает сценарий любви.")
        note = "Расчёт по системе 22 старших арканов: числа больше 22 сводятся к сумме цифр."
    else:
        rows = astro_rows + rows
        how = ("Сначала астрологический вектор: знак, стихия, Соляр и транзиты 2027 года. Затем арканы Матрицы "
               "судьбы: тема года, деньги и отношения. Там, где системы совпадают, главные события года.")
        note = ("Астрология по Соляру 2027 и транзитам года; Матрица по 22 старшим арканам." if chart else
                "Астрология по солнечному знаку и транзитам 2027; Матрица по 22 старшим арканам.")
    codes = f"""
<section>
  {_head("Карта года", "Твои коды 2027", newpage=False)}
  <p class="lead">Опорные точки твоего года. Возвращайся к этой странице,
  когда нужно быстро вспомнить свой курс.</p>
  <table class="codes">{''.join(rows)}</table>
  {solar_block}
  <h3>Как читать гайд</h3>
  <p>Этот прогноз составлен лично для тебя, {escape(name)}. Он не предсказывает судьбу,
  а показывает энергии и возможности 2027 года, на которые стоит опираться. {how}</p>
  <p class="note">{note}</p>
</section>"""

    body = f"""
<section>
  {report_text_to_html(report_text)}
  <p class="note">Прогноз носит информационно-развлекательный характер и не заменяет консультацию специалистов.</p>
</section>"""

    return f"""<!DOCTYPE html><html lang="ru"><head><meta charset="utf-8">
<title>Код 2027: {escape(name)}</title><style>{CSS}</style></head>
<body>{cover}{f'<div class="pagebg"><img src="{PAGE_BG}"></div>' if PAGE_BG else ''}{codes}{body}</body></html>"""


def build_certificate_html(friend_name: str, giver_name: str, promo_code: str, bot_username: str) -> str:
    link = f"t.me/{bot_username}?start=promo_{promo_code}" if bot_username else ""
    how_link = f"Открой ссылку <b>{escape(link)}</b><br>или " if link else ""
    return f"""<!DOCTYPE html><html lang="ru"><head><meta charset="utf-8">
<title>Подарочный сертификат</title><style>{CSS}</style></head><body>
<section class="cert">
  <div class="frame"></div><div class="frame2"></div>
  <div class="cert-body">
    <div class="kicker">Код 2027 · Астро и Матрица</div>
    <div class="title" style="font-size:34pt;margin-top:3mm">Подарочный сертификат</div>
    <div class="orn"><span></span>✦<span></span></div>
    <div class="for">для</div>
    <div class="who">{escape(friend_name)}</div>
    <div class="from">с любовью от {escape(giver_name)}</div>
    <div class="what">Персональный PDF-прогноз на 2027 год<br>
    <b>Комбо: Матрица судьбы + Астрология</b><br>
    любовь · деньги · карьера · здоровье · 12 месяцев</div>
    <div class="promo">{escape(promo_code)}</div>
    <div class="how">{how_link}найди в Telegram бота <b>@{escape(bot_username or 'бота')}</b>,
    нажми «У меня есть промокод» и введи код.<br>Сертификат действует до 31.12.2027.</div>
  </div>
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
