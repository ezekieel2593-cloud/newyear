"""Платежи через официальный SDK ЮKassa.

SDK синхронный (requests), поэтому все вызовы уходят в отдельный поток через asyncio.to_thread.
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass

from yookassa import Configuration, Payment

log = logging.getLogger(__name__)


class PaymentError(Exception):
    pass


@dataclass(slots=True)
class CreatedPayment:
    payment_id: str
    confirmation_url: str


class PaymentService:
    def __init__(self, shop_id: str, secret_key: str, bot_username: str) -> None:
        self.enabled = bool(shop_id and secret_key)
        self.bot_username = bot_username
        if self.enabled:
            Configuration.configure(shop_id, secret_key)

    @property
    def return_url(self) -> str:
        return f"https://t.me/{self.bot_username}" if self.bot_username else "https://t.me"

    async def create(self, order_id: int, amount: int, description: str, user_id: int) -> CreatedPayment:
        if not self.enabled:
            raise PaymentError("ЮKassa не настроена (YOOKASSA_SHOP_ID / YOOKASSA_SECRET_KEY)")
        payload = {
            "amount": {"value": f"{amount:.2f}", "currency": "RUB"},
            "confirmation": {"type": "redirect", "return_url": self.return_url},
            "capture": True,
            "description": description[:128],
            "metadata": {"order_id": str(order_id), "user_id": str(user_id)},
        }
        try:
            payment = await asyncio.to_thread(Payment.create, payload, str(uuid.uuid4()))
        except Exception as e:  # noqa: BLE001
            log.exception("YooKassa Payment.create failed for order %s", order_id)
            raise PaymentError(str(e)) from e
        return CreatedPayment(payment_id=payment.id, confirmation_url=payment.confirmation.confirmation_url)

    async def get_status(self, payment_id: str) -> str | None:
        """pending / waiting_for_capture / succeeded / canceled, или None при ошибке сети."""
        if not self.enabled:
            return None
        try:
            payment = await asyncio.to_thread(Payment.find_one, payment_id)
        except Exception:  # noqa: BLE001
            log.warning("YooKassa Payment.find_one failed for %s", payment_id, exc_info=True)
            return None
        return payment.status
