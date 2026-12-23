import csv
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

from config import Settings
from database import Database
from flight_tracker import FlightTracker, normalize_one_way, normalize_round_trip, weekend_pairs
from main import export_observations_csv


def settings(**overrides):
    values = dict(
        serpapi_key="test-key",
        departure_id="BRI",
        arrival_id="MIL",
        months_ahead=1,
        excluded_dates=frozenset(),
        excluded_months=frozenset(),
        max_price_eur=150,
        search_mode="round_trip",
        stops="any",
        outbound_before=None,
        return_after=None,
        request_interval_seconds=0,
        request_timeout_seconds=1,
        database_path=Path(":memory:"),
        telegram_bot_token=None,
        telegram_chat_id=None,
    )
    values.update(overrides)
    return Settings(**values)


class WeekendGenerationTests(unittest.TestCase):
    def test_only_saturday_sunday_pairs_and_exclusions(self):
        pairs = weekend_pairs(
            1,
            frozenset({"2025-01-19"}),
            frozenset({"2025-02"}),
            today=date(2025, 1, 15),
        )
        self.assertEqual(pairs, [(date(2025, 1, 25), date(2025, 1, 26))])

    def test_round_trip_parser_requires_both_legs(self):
        result = normalize_round_trip(
            {"best_flights": [{"price": 99, "flights": [{"airline": "Test"}]}]},
            date(2025, 1, 18),
            date(2025, 1, 19),
            "BRI",
            "MIL",
        )
        self.assertEqual(result, [])

    def test_round_trip_parser_reads_serpapi_airport_times(self):
        payload = {
            "best_flights": [{
                "price": 84.5,
                "flights": [{
                    "airline": "Air One",
                    "departure_airport": {"time": "2025-01-18 07:25"},
                }],
                "return_flights": [{
                    "airline": "Air Two",
                    "departure_airport": {"time": "2025-01-19 20:10"},
                }],
            }]
        }
        flights = normalize_round_trip(
            payload, date(2025, 1, 18), date(2025, 1, 19), "BRI", "MIL"
        )
        self.assertEqual(flights[0]["departure_time"], "07:25")
        self.assertEqual(flights[0]["return_time"], "20:10")
        self.assertEqual(flights[0]["price_eur"], 84.5)

    def test_one_way_parser_selects_cheapest_option_within_time_window(self):
        payload = {
            "best_flights": [
                {"price": 30, "flights": [{
                    "airline": "Late", "departure_airport": {"time": "2025-01-18 09:00"}
                }]},
                {"price": 45, "flights": [{
                    "airline": "Early", "departure_airport": {"time": "2025-01-18 06:00"}
                }]},
            ]
        }
        flight = normalize_one_way(
            payload, date(2025, 1, 18), False, outbound_before="08:00"
        )
        self.assertEqual(flight["airline"], "Early")

    def test_round_trip_mode_uses_departure_token_for_return_leg(self):
        tracker = FlightTracker(settings(search_mode="round_trip"), Database(Path(":memory:")))
        tracker._search = Mock(side_effect=[
            {"best_flights": [{
                "price": 40,
                "type": "One way",
                "departure_token": "token",
                "flights": [{
                    "airline": "Outbound",
                    "departure_airport": {"time": "2025-01-18 07:00"},
                }],
            }]},
            {"best_flights": [{
                "price": 20,
                "flights": [{
                    "airline": "Return",
                    "departure_airport": {"time": "2025-01-19 20:00"},
                }],
            }]},
        ])
        flights = tracker.find_flights(date(2025, 1, 18), date(2025, 1, 19))
        self.assertEqual(flights[0]["price_eur"], 60)
        self.assertEqual(flights[0]["return_airline"], "Return")


class AlertTests(unittest.TestCase):
    def test_only_records_alert_after_successful_notification(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Database(Path(directory) / "test.sqlite3")
            tracker = FlightTracker(
                settings(telegram_bot_token="token", telegram_chat_id="chat"),
                db,
            )
            flight = {
                "departure_date": "2025-01-18",
                "return_date": "2025-01-19",
                "departure_airline": "A",
                "return_airline": "B",
                "departure_time": "08:00",
                "return_time": "19:00",
                "price_eur": 99,
                "details_url": "https://example.test/flight",
            }
            tracker.find_flights = Mock(return_value=[flight])
            with patch("flight_tracker.weekend_pairs", return_value=[(date(2025, 1, 18), date(2025, 1, 19))]):
                with patch("flight_tracker.send_telegram_alert", side_effect=RuntimeError("Telegram down")):
                    with self.assertRaises(RuntimeError):
                        tracker.scan(date(2025, 1, 1))
            self.assertIsNone(db.latest_notified_price("BRI", "MIL", "2025-01-18", "2025-01-19"))


class CsvExportTests(unittest.TestCase):
    def test_exports_excel_friendly_csv_from_observation_history(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Database(Path(directory) / "tracker.sqlite3")
            db.save_observation(
                {
                    "departure_date": "2025-01-18",
                    "return_date": "2025-01-19",
                    "departure_airline": "Compagnia A",
                    "return_airline": "Compagnia B",
                    "departure_time": "08:15",
                    "return_time": "19:30",
                    "price_eur": 99.5,
                    "details_url": "https://example.test/flight",
                },
                "BRI",
                "MIL",
            )
            csv_path = Path(directory) / "report.csv"
            export_observations_csv(db.all_observations(), csv_path)

            with csv_path.open(encoding="utf-8-sig", newline="") as file:
                rows = list(csv.reader(file, delimiter=";"))

            self.assertEqual(rows[0][0], "Data ricerca")
            self.assertEqual(rows[0][-1], "Link volo")
            self.assertEqual(rows[1][1:3], ["18/01/2025", "19/01/2025"])
            self.assertEqual(rows[1][8], "99,50")
            self.assertEqual(rows[1][9], "https://example.test/flight")


if __name__ == "__main__":
    unittest.main()
