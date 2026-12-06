FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# Системные библиотеки для WeasyPrint и шрифты с кириллицей
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libpango-1.0-0 \
        libpangocairo-1.0-0 \
        libpangoft2-1.0-0 \
        libharfbuzz0b \
        libgdk-pixbuf-2.0-0 \
        libffi-dev \
        shared-mime-info \
        fonts-dejavu-core \
        fonts-ebgaramond \
        fontconfig \
    && fc-cache -f \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
# libephemeris, timezonefinder и прочие ставятся готовыми wheel (manylinux): компилятор не нужен.
# Прогрев: проверяем, что эфемериды и база часовых поясов работают офлайн уже на этапе сборки.
RUN pip install -r requirements.txt \
    && python -c "import libephemeris as e; e.set_network_policy('sealed'); \
jd = e.julday(2027, 1, 1, 0.0); print('Sun 2027-01-01:', round(e.calc_ut(jd, e.SUN)[0][0], 3)); \
from timezonefinder import TimezoneFinder; print('TZ Moscow:', TimezoneFinder().timezone_at(lng=37.62, lat=55.76))"

COPY bot ./bot

RUN mkdir -p /app/data/pdfs

CMD ["python", "-m", "bot.main"]
