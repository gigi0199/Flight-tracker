"""Weekend date generation, SerpApi access and price/alert orchestration."""

from __future__ import annotations

import calendar
import logging
import time
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import quote

import requests

from config import Settings
from database import Database
from notifier import send_telegram_alert

logger = logging.getLogger(__name__)
SERPAPI_URL = "https://serpapi.com/search"


def add_months(day: date, months: int) -> date:
    month_index = day.month - 1 + months
    year = day.year + month_index // 12
    month = month_index % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def weekend_pairs(
    months_ahead: int,
    excluded_dates: frozenset[str] = frozenset(),
    excluded_months: frozenset[str] = frozenset(),
    today: date | None = None,
) -> list[tuple[date, date]]:
    start = today or date.today()
    end = add_months(start, months_ahead)
    saturday = start + timedelta(days=(5 - start.weekday()) % 7)
    pairs = []
    while saturday < end:
        sunday = saturday + timedelta(days=1)
        if (
            saturday.isoformat() not in excluded_dates
            and sunday.isoformat() not in excluded_dates
            and saturday.strftime("%Y-%m") not in excluded_months
            and sunday.strftime("%Y-%m") not in excluded_months
        ):
            pairs.append((saturday, sunday))
        saturday += timedelta(days=7)
    return pairs


def _time_minutes(value: str) -> int:
    hour, minute = (int(part) for part in value.split(":"))
    return hour * 60 + minute


def _matches_time_constraints(flight: dict, settings: Settings) -> bool:
    departure = flight["departure_time"]
    returning = flight["return_time"]
    if settings.outbound_before and departure:
        if _time_minutes(departure) > _time_minutes(settings.outbound_before):
            return False
    if settings.return_after and returning:
        if _time_minutes(returning) < _time_minutes(settings.return_after):
            return False
    return True


def _clock_time(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).strftime("%H:%M")
    except ValueError:
        return value[-5:] if len(value) >= 5 and ":" in value else ""


def _flight_date(flight: dict) -> str:
    value = flight.get("departure_date")
    if isinstance(value, str):
        return value[:10]
    airport = flight.get("departure_airport")
    timestamp = airport.get("time") if isinstance(airport, dict) else None
    return timestamp[:10] if isinstance(timestamp, str) else ""


def _departure_time(flight: dict) -> str:
    airport = flight.get("departure_airport")
    airport_time = airport.get("time") if isinstance(airport, dict) else None
    return _clock_time(flight.get("departure_time") or airport_time)


def _flights_from_option(
    option: dict, outbound_day: str, return_day: str
) -> tuple[dict | None, dict | None]:
    outbound = option.get("flights")
    returning = option.get("return_flights")
    if not isinstance(outbound, list):
        outbound = []
    if not isinstance(returning, list):
        returning = []

    # Alcune risposte SerpApi espongono entrambe le tratte in un unico array.
    if not returning:
        outbound = [flight for flight in outbound if _flight_date(flight) == outbound_day]
        returning = [
            flight for flight in option.get("flights", [])
            if _flight_date(flight) == return_day
        ]
    return (outbound[0] if outbound else None, returning[0] if returning else None)


def _airline(flight: dict) -> str:
    return str(flight.get("airline") or flight.get("airline_name") or "Compagnia non indicata")


def _price(option: dict) -> float | None:
    value = option.get("price")
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _options(payload: dict) -> list[dict]:
    result = []
    for key in ("best_flights", "other_flights"):
        options = payload.get(key)
        if isinstance(options, list):
            result.extend(option for option in options if isinstance(option, dict))
    return result


def normalize_round_trip(
    payload: dict, outbound_date: date, return_date: date, departure_id: str, arrival_id: str
) -> list[dict]:
    normalized = []
    for option in _options(payload):
        outbound, returning = _flights_from_option(
            option, outbound_date.isoformat(), return_date.isoformat()
        )
        price = _price(option)
        if not outbound or not returning or price is None:
            continue
        normalized.append(
            {
                "departure_date": outbound_date.isoformat(),
                "return_date": return_date.isoformat(),
                "departure_airline": _airline(outbound),
                "return_airline": _airline(returning),
                "departure_time": _departure_time(outbound),
                "return_time": _departure_time(returning),
                "price_eur": price,
                "details_url": option.get("link") or _google_flights_url(departure_id, arrival_id, outbound_date, return_date),
            }
        )
    return normalized


def normalize_one_way(
    payload: dict,
    flight_date: date,
    is_return: bool,
    outbound_before: str | None = None,
    return_after: str | None = None,
) -> dict | None:
    options = _options(payload)
    candidates = []
    for option in options:
        flights = option.get("flights")
        price = _price(option)
        if not isinstance(flights, list) or not flights or price is None:
            continue
        flight = flights[0]
        candidate = {
            "date": flight_date.isoformat(),
            "airline": _airline(flight),
            "time": _departure_time(flight),
            "price_eur": price,
            "link": option.get("link", ""),
        }
        if candidate["time"] and outbound_before and not is_return:
            if _time_minutes(candidate["time"]) > _time_minutes(outbound_before):
                continue
        if candidate["time"] and return_after and is_return:
            if _time_minutes(candidate["time"]) < _time_minutes(return_after):
                continue
        candidates.append(candidate)
    return min(candidates, key=lambda candidate: candidate["price_eur"]) if candidates else None


def _google_flights_url(departure_id: str, arrival_id: str, outbound: date, returning: date) -> str:
    return (
        "https://www.google.com/travel/flights?"
        f"q={quote(f'Flights from {departure_id} to {arrival_id} on {outbound.isoformat()}')}"
        f"&return={returning.isoformat()}"
    )


class FlightTracker:
    def __init__(self, settings: Settings, database: Database, session: requests.Session | None = None):
        self.settings = settings
        self.database = database
        self.session = session or requests.Session()
        self._last_request_at = 0.0

    def _search(self, params: dict) -> dict:
        elapsed = time.monotonic() - self._last_request_at
        delay = self.settings.request_interval_seconds - elapsed
        if delay > 0:
            time.sleep(delay)
        params = {**params, "api_key": self.settings.serpapi_key, "engine": "google_flights"}
        response = self.session.get(SERPAPI_URL, params=params, timeout=self.settings.request_timeout_seconds)
        self._last_request_at = time.monotonic()
        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After")
            wait_seconds = min(float(retry_after), 60) if retry_after and retry_after.isdigit() else 30
            logger.warning("Rate limit SerpApi: attesa di %s secondi prima di riprovare.", wait_seconds)
            time.sleep(wait_seconds)
            response = self.session.get(SERPAPI_URL, params=params, timeout=self.settings.request_timeout_seconds)
            self._last_request_at = time.monotonic()
        response.raise_for_status()
        payload = response.json()
        if payload.get("error"):
            raise RuntimeError(f"Errore SerpApi: {payload['error']}")
        return payload

    def _base_params(self, origin: str, destination: str, flight_date: date) -> dict:
        params = {
            "departure_id": origin,
            "arrival_id": destination,
            "outbound_date": flight_date.isoformat(),
            "currency": self.settings.currency,
            "hl": self.settings.language,
            "gl": self.settings.country,
        }
        if self.settings.stops != "any":
            params["stops"] = "1" if self.settings.stops == "direct" else self.settings.stops
        return params

    def find_flights(self, outbound: date, returning: date) -> list[dict]:
        if self.settings.search_mode == "round_trip":
            params = self._base_params(self.settings.departure_id, self.settings.arrival_id, outbound)
            params.update({"return_date": returning.isoformat(), "type": "1"})
            payload = self._search(params)
            flights = normalize_round_trip(
                payload, outbound, returning, self.settings.departure_id, self.settings.arrival_id
            )
            if not flights:
                options = _options(payload)
                token_options = [
                    option for option in options
                    if option.get("departure_token") and _price(option) is not None
                ]
                selected = min(
                    token_options,
                    key=lambda option: _price(option) or float("inf"),
                    default=None,
                )
                if selected:
                    return_payload = self._search(
                        {
                            "departure_token": selected["departure_token"],
                            "currency": self.settings.currency,
                            "hl": self.settings.language,
                            "gl": self.settings.country,
                        }
                    )
                    return_options = _options(return_payload)
                    return_option = next(
                        (
                            option for option in return_options
                            if isinstance(option, dict) and isinstance(option.get("flights"), list)
                            and option["flights"]
                        ),
                        None,
                    )
                    if return_option:
                        outbound_segments = selected.get("flights") or []
                        return_segments = return_option.get("flights") or []
                        outbound_segment = outbound_segments[0] if outbound_segments else None
                        return_segment = return_segments[0] if return_segments else None
                        if outbound_segment and return_segment:
                            outbound_price = _price(selected)
                            return_price = _price(return_option)
                            total_price = outbound_price
                            if str(selected.get("type", "")).lower() != "round trip" and return_price is not None:
                                total_price += return_price
                            flights = [{
                                "departure_date": outbound.isoformat(),
                                "return_date": returning.isoformat(),
                                "departure_airline": _airline(outbound_segment),
                                "return_airline": _airline(return_segment),
                                "departure_time": _departure_time(outbound_segment),
                                "return_time": _departure_time(return_segment),
                                "price_eur": total_price,
                                "details_url": selected.get("link") or _google_flights_url(
                                    self.settings.departure_id, self.settings.arrival_id, outbound, returning
                                ),
                            }]
            return [flight for flight in flights if _matches_time_constraints(flight, self.settings)]

        outbound_data = self._search(
            {**self._base_params(self.settings.departure_id, self.settings.arrival_id, outbound), "type": "2"}
        )
        return_data = self._search(
            {**self._base_params(self.settings.arrival_id, self.settings.departure_id, returning), "type": "2"}
        )
        first = normalize_one_way(
            outbound_data, outbound, False, outbound_before=self.settings.outbound_before
        )
        second = normalize_one_way(
            return_data, returning, True, return_after=self.settings.return_after
        )
        if first is None or second is None:
            return []

        combined = [
            {
                "departure_date": outbound.isoformat(),
                "return_date": returning.isoformat(),
                "departure_airline": first["airline"],
                "return_airline": second["airline"],
                "departure_time": first["time"],
                "return_time": second["time"],
                "price_eur": first["price_eur"] + second["price_eur"],
                "details_url": first["link"] or second["link"]
                or _google_flights_url(self.settings.departure_id, self.settings.arrival_id, outbound, returning),
            }
        ]
        return [flight for flight in combined if _matches_time_constraints(flight, self.settings)]

    def scan(self, today: date | None = None) -> int:
        self.settings.validate_for_scan()
        pairs = weekend_pairs(
            self.settings.months_ahead,
            self.settings.excluded_dates,
            self.settings.excluded_months,
            today,
        )
        alerts_sent = 0
        for outbound, returning in pairs:
            try:
                flights = self.find_flights(outbound, returning)
            except (requests.RequestException, RuntimeError) as exc:
                logger.error("Ricerca fallita per %s/%s: %s", outbound, returning, exc)
                continue
            for flight in flights:
                self.database.save_observation(flight, self.settings.departure_id, self.settings.arrival_id)
            if not flights:
                continue

            # Una sola notifica per weekend e scansione: usa la tariffa più bassa trovata.
            flight = min(flights, key=lambda item: item["price_eur"])
            price = flight["price_eur"]
            if self.settings.max_price_eur is not None and price > self.settings.max_price_eur:
                continue
            previous = self.database.latest_notified_price(
                self.settings.departure_id, self.settings.arrival_id, outbound.isoformat(), returning.isoformat()
            )
            if previous is not None and price >= previous:
                continue
            if not self.settings.telegram_bot_token or not self.settings.telegram_chat_id:
                logger.warning("Prezzo sotto soglia, ma Telegram non è configurato: alert non inviato.")
                continue
            send_telegram_alert(
                self.settings.telegram_bot_token,
                self.settings.telegram_chat_id,
                flight,
                self.settings.departure_id,
                self.settings.arrival_id,
                previous,
                self.settings.request_timeout_seconds,
            )
            self.database.record_alert(
                self.settings.departure_id,
                self.settings.arrival_id,
                outbound.isoformat(),
                returning.isoformat(),
                price,
            )
            alerts_sent += 1
        logger.info("Ricerca completata: %s weekend esaminati, %s alert inviati.", len(pairs), alerts_sent)
        return alerts_sent
