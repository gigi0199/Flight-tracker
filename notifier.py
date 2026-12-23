"""Telegram alert delivery."""

from __future__ import annotations

import logging
from datetime import datetime

import requests

logger = logging.getLogger(__name__)


def _escape_markdown(value: str) -> str:
    for character in ("_", "*", "`", "["):
        value = value.replace(character, f"\\{character}")
    return value


def format_alert(flight: dict, departure_id: str, arrival_id: str, previous_price: float | None) -> str:
    change = (
        f"Variazione dall'ultimo alert: {flight['price_eur'] - previous_price:+.2f} EUR"
        if previous_price is not None
        else "Prima rilevazione sotto soglia"
    )
    url = flight["details_url"].replace("(", "\\(").replace(")", "\\)")
    return (
        f"*Nuovo prezzo volo: {flight['price_eur']:.2f} EUR*\n"
        f"*Tratta:* {_escape_markdown(departure_id)} → {_escape_markdown(arrival_id)} → {_escape_markdown(departure_id)}\n"
        f"*Date:* {flight['departure_date']} → {flight['return_date']}\n"
        f"*Partenza:* {flight['departure_time']} · {_escape_markdown(flight['departure_airline'])}\n"
        f"*Ritorno:* {flight['return_time']} · {_escape_markdown(flight['return_airline'])}\n"
        f"*{change}*\n"
        f"[Apri i dettagli del volo]({url})"
    )


def send_telegram_alert(
    token: str,
    chat_id: str,
    flight: dict,
    departure_id: str,
    arrival_id: str,
    previous_price: float | None,
    timeout: float = 20,
) -> None:
    response = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data={
            "chat_id": chat_id,
            "text": format_alert(flight, departure_id, arrival_id, previous_price),
            "parse_mode": "Markdown",
            "disable_web_page_preview": True,
        },
        timeout=timeout,
    )
    response.raise_for_status()
    result = response.json()
    if not result.get("ok"):
        raise RuntimeError(f"Telegram ha rifiutato il messaggio: {result}")
    logger.info("Alert Telegram inviato per %s → %s il %s", departure_id, arrival_id, flight["departure_date"])
