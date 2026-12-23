"""SQLite persistence for price observations and successfully sent alerts."""

from __future__ import annotations

import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator


class Database:
    def __init__(self, path: Path):
        self.path = path
        self._use_uri = str(path) == ":memory:"
        self._database = (
            f"file:flight_tracker_{uuid.uuid4().hex}?mode=memory&cache=shared"
            if self._use_uri
            else str(path)
        )
        self._keepalive = (
            sqlite3.connect(self._database, uri=True, timeout=30)
            if self._use_uri
            else None
        )
        if not self._use_uri:
            path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self._database, timeout=30, uri=self._use_uri)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        finally:
            connection.close()

    def initialize(self) -> None:
        with self._connection() as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS observations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    searched_at TEXT NOT NULL,
                    departure_date TEXT NOT NULL,
                    return_date TEXT NOT NULL,
                    departure_airline TEXT NOT NULL,
                    return_airline TEXT NOT NULL,
                    departure_time TEXT NOT NULL,
                    return_time TEXT NOT NULL,
                    price_eur REAL NOT NULL,
                    details_url TEXT NOT NULL,
                    departure_id TEXT NOT NULL,
                    arrival_id TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_observations_route_dates
                    ON observations(departure_id, arrival_id, departure_date, return_date);
                CREATE TABLE IF NOT EXISTS alerts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    departure_id TEXT NOT NULL,
                    arrival_id TEXT NOT NULL,
                    departure_date TEXT NOT NULL,
                    return_date TEXT NOT NULL,
                    price_eur REAL NOT NULL,
                    sent_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_alerts_route_dates
                    ON alerts(departure_id, arrival_id, departure_date, return_date, sent_at);
                """
            )

    def save_observation(self, flight: dict, departure_id: str, arrival_id: str) -> int:
        with self._connection() as connection:
            cursor = connection.execute(
                """
                INSERT INTO observations (
                    searched_at, departure_date, return_date, departure_airline,
                    return_airline, departure_time, return_time, price_eur,
                    details_url, departure_id, arrival_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    datetime.now().astimezone().isoformat(timespec="seconds"),
                    flight["departure_date"],
                    flight["return_date"],
                    flight["departure_airline"],
                    flight["return_airline"],
                    flight["departure_time"],
                    flight["return_time"],
                    flight["price_eur"],
                    flight["details_url"],
                    departure_id,
                    arrival_id,
                ),
            )
            return int(cursor.lastrowid)

    def latest_notified_price(
        self, departure_id: str, arrival_id: str, departure_date: str, return_date: str
    ) -> float | None:
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT price_eur FROM alerts
                WHERE departure_id = ? AND arrival_id = ?
                  AND departure_date = ? AND return_date = ?
                ORDER BY sent_at DESC, id DESC LIMIT 1
                """,
                (departure_id, arrival_id, departure_date, return_date),
            ).fetchone()
            return float(row["price_eur"]) if row else None

    def record_alert(
        self, departure_id: str, arrival_id: str, departure_date: str, return_date: str, price: float
    ) -> None:
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO alerts (
                    departure_id, arrival_id, departure_date, return_date, price_eur, sent_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    departure_id,
                    arrival_id,
                    departure_date,
                    return_date,
                    price,
                    datetime.now().astimezone().isoformat(timespec="seconds"),
                ),
            )

    def cheapest_weekends(self, limit: int = 10) -> list[dict]:
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT o.departure_date, o.return_date, o.departure_id, o.arrival_id,
                       o.departure_airline, o.return_airline, o.departure_time,
                       o.return_time, o.price_eur, o.details_url
                FROM observations AS o
                WHERE o.id = (
                    SELECT candidate.id
                    FROM observations AS candidate
                    WHERE candidate.departure_date = o.departure_date
                      AND candidate.return_date = o.return_date
                      AND candidate.departure_id = o.departure_id
                      AND candidate.arrival_id = o.arrival_id
                    ORDER BY candidate.price_eur ASC, candidate.searched_at DESC
                    LIMIT 1
                )
                ORDER BY o.price_eur ASC, o.departure_date ASC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(row) for row in rows]

    def all_observations(self) -> list[dict]:
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT searched_at, departure_date, return_date, departure_id, arrival_id,
                       departure_airline, return_airline, departure_time, return_time,
                       price_eur, details_url
                FROM observations
                ORDER BY departure_date, return_date, price_eur, searched_at DESC
                """
            ).fetchall()
            return [dict(row) for row in rows]
