"""Конфигурация бота: читает переменные окружения (.env) и валидирует их через pydantic."""
from __future__ import annotations

import os
from functools import lru_cache

from dotenv import load_dotenv
from pydantic import BaseModel, Field, field_validator

load_dotenv()


class Settings(BaseModel):
    bot_token: str = Field(min_length=1)
    admin_id: int = 0

    llm_api_key: str = ""
    llm_base_url: str = "https://openrouter.ai/api/v1"
    llm_model: str = "deepseek/deepseek-chat"

    payment_token: str = ""

    price_single: int = 390
    price_combo: int = 590
    price_duo: int = 890

    db_path: str = "data/bot.db"

    @field_validator("llm_base_url")
    @classmethod
    def _strip_slash(cls, v: str) -> str:
        return v.rstrip("/") or "https://openrouter.ai/api/v1"

    @property
    def llm_enabled(self) -> bool:
        return bool(self.llm_api_key.strip())


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


@lru_cache
def get_settings() -> Settings:
    return Settings(
        bot_token=_env("BOT_TOKEN"),
        admin_id=int(_env("ADMIN_ID", "0") or 0),
        llm_api_key=_env("LLM_API_KEY"),
        llm_base_url=_env("LLM_BASE_URL", "https://openrouter.ai/api/v1"),
        llm_model=_env("LLM_MODEL", "deepseek/deepseek-chat"),
        payment_token=_env("PAYMENT_TOKEN"),
        price_single=int(_env("PRICE_SINGLE", "390") or 390),
        price_combo=int(_env("PRICE_COMBO", "590") or 590),
        price_duo=int(_env("PRICE_DUO", "890") or 890),
        db_path=_env("DB_PATH", "data/bot.db"),
    )
