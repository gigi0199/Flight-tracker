"""Environment-backed configuration for the flight price tracker."""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _optional_float(value: str | None) -> float | None:
    if value is None or not value.strip():
        return None
    try:
        parsed = float(value)
    except ValueError as exc:
        raise ValueError("MAX_PRICE_EUR deve essere un importo numerico.") from exc
    if not math.isfinite(parsed) or parsed < 0:
        raise ValueError("MAX_PRICE_EUR deve essere finito e non negativo.")
    return parsed


def _csv_set(value: str) -> frozenset[str]:
    return frozenset(item.strip() for item in value.split(",") if item.strip())


@dataclass(frozen=True)
class Settings:
    serpapi_key: str
    departure_id: str
    arrival_id: str
    months_ahead: int
    excluded_dates: frozenset[str]
    excluded_months: frozenset[str]
    max_price_eur: float | None
    search_mode: str
    stops: str
    outbound_before: str | None
    return_after: str | None
    request_interval_seconds: float
    request_timeout_seconds: float
    database_path: Path
    telegram_bot_token: str | None
    telegram_chat_id: str | None
    currency: str = "EUR"
    language: str = "it"
    country: str = "it"

    @classmethod
    def from_env(cls) -> "Settings":
        months = int(os.getenv("MONTHS_AHEAD", "6"))
        if not 1 <= months <= 24:
            raise ValueError("MONTHS_AHEAD deve essere compreso tra 1 e 24.")

        excluded_dates = _csv_set(os.getenv("EXCLUDED_DATES", ""))
        excluded_months = _csv_set(os.getenv("EXCLUDED_MONTHS", ""))
        try:
            for value in excluded_dates:
                if len(value) != 10 or date.fromisoformat(value).isoformat() != value:
                    raise ValueError
            for value in excluded_months:
                if len(value) != 7 or date.fromisoformat(value + "-01").strftime("%Y-%m") != value:
                    raise ValueError
        except ValueError as exc:
            raise ValueError("EXCLUDED_DATES usa YYYY-MM-DD e EXCLUDED_MONTHS usa YYYY-MM.") from exc

        mode = os.getenv("SEARCH_MODE", "combine_one_way").strip().lower()
        if mode not in {"round_trip", "combine_one_way"}:
            raise ValueError("SEARCH_MODE deve essere round_trip o combine_one_way.")

        stops = os.getenv("STOPS", "any").strip().lower()
        if stops not in {"any", "direct", "1", "2", "3"}:
            raise ValueError("STOPS deve essere any, direct, 1, 2 oppure 3.")

        interval = float(os.getenv("REQUEST_INTERVAL_SECONDS", "1.0"))
        timeout = float(os.getenv("REQUEST_TIMEOUT_SECONDS", "30"))
        if interval < 0 or timeout <= 0:
            raise ValueError("Intervallo e timeout devono essere positivi.")

        outbound_before = os.getenv("OUTBOUND_BEFORE", "").strip() or None
        return_after = os.getenv("RETURN_AFTER", "").strip() or None
        for label, value in (("OUTBOUND_BEFORE", outbound_before), ("RETURN_AFTER", return_after)):
            if value is not None:
                try:
                    hour, minute = (int(part) for part in value.split(":"))
                    if not (0 <= hour <= 23 and 0 <= minute <= 59):
                        raise ValueError
                except ValueError as exc:
                    raise ValueError(f"{label} deve avere formato HH:MM.") from exc

        telegram_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip() or None
        telegram_chat = os.getenv("TELEGRAM_CHAT_ID", "").strip() or None
        if bool(telegram_token) != bool(telegram_chat):
            raise ValueError("Impostare entrambi TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID.")

        return cls(
            serpapi_key=os.getenv("SERPAPI_KEY", "").strip(),
            departure_id=os.getenv("DEPARTURE_ID", "BRI").strip().upper(),
            arrival_id=os.getenv("ARRIVAL_ID", "MIL").strip().upper(),
            months_ahead=months,
            excluded_dates=excluded_dates,
            excluded_months=excluded_months,
            max_price_eur=_optional_float(os.getenv("MAX_PRICE_EUR", "150")),
            search_mode=mode,
            stops=stops,
            outbound_before=outbound_before,
            return_after=return_after,
            request_interval_seconds=interval,
            request_timeout_seconds=timeout,
            database_path=Path(os.getenv("DATABASE_PATH", "data/flights.sqlite3")),
            telegram_bot_token=telegram_token,
            telegram_chat_id=telegram_chat,
        )

    def validate_for_scan(self) -> None:
        if not self.serpapi_key:
            raise ValueError("SERPAPI_KEY è obbligatoria per avviare una ricerca.")
        if not self.departure_id or not self.arrival_id:
            raise ValueError("DEPARTURE_ID e ARRIVAL_ID non possono essere vuoti.")
