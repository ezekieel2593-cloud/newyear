"""Конфигурация бота: читает переменные окружения (.env) и валидирует их через pydantic."""
from __future__ import annotations

import os
from functools import lru_cache

from dotenv import load_dotenv
from pydantic import BaseModel, Field, field_validator

load_dotenv()


class Settings(BaseModel):
    bot_token: str = Field(min_length=1)
    bot_username: str = ""
    admin_id: int = 0

    llm_api_key: str = ""
    llm_base_url: str = "https://openrouter.ai/api/v1"
    llm_model: str = "deepseek/deepseek-chat"

    payment_token: str = ""
    yookassa_shop_id: str = ""
    yookassa_secret_key: str = ""

    price_single: int = 390
    price_combo: int = 590
    price_duo: int = 890
    price_gift: int = 590

    db_path: str = "data/bot.db"
    pdf_dir: str = "data/pdfs"

    @field_validator("llm_base_url")
    @classmethod
    def _strip_slash(cls, v: str) -> str:
        return v.rstrip("/") or "https://openrouter.ai/api/v1"

    @field_validator("bot_username")
    @classmethod
    def _strip_at(cls, v: str) -> str:
        return v.lstrip("@")

    @property
    def llm_enabled(self) -> bool:
        return bool(self.llm_api_key.strip())

    @property
    def yookassa_enabled(self) -> bool:
        return bool(self.yookassa_shop_id and self.yookassa_secret_key)


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _int(name: str, default: int) -> int:
    return int(_env(name, str(default)) or default)


@lru_cache
def get_settings() -> Settings:
    return Settings(
        bot_token=_env("BOT_TOKEN"),
        bot_username=_env("BOT_USERNAME"),
        admin_id=_int("ADMIN_ID", 0),
        llm_api_key=_env("LLM_API_KEY"),
        llm_base_url=_env("LLM_BASE_URL", "https://openrouter.ai/api/v1"),
        llm_model=_env("LLM_MODEL", "deepseek/deepseek-chat"),
        payment_token=_env("PAYMENT_TOKEN"),
        yookassa_shop_id=_env("YOOKASSA_SHOP_ID"),
        yookassa_secret_key=_env("YOOKASSA_SECRET_KEY"),
        price_single=_int("PRICE_SINGLE", 390),
        price_combo=_int("PRICE_COMBO", 590),
        price_duo=_int("PRICE_DUO", 890),
        price_gift=_int("PRICE_GIFT", 590),
        db_path=_env("DB_PATH", "data/bot.db"),
        pdf_dir=_env("PDF_DIR", "data/pdfs"),
    )
