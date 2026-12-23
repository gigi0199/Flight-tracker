"""Command-line entry point for scheduled scans and price reports."""

from __future__ import annotations

import argparse
import csv
import logging
import sys
from datetime import date, datetime
from pathlib import Path

from config import Settings
from database import Database
from flight_tracker import FlightTracker


def export_observations_csv(rows: list[dict], csv_path: Path) -> None:
    columns = [
        "Data ricerca",
        "Partenza",
        "Ritorno",
        "Tratta",
        "Compagnia andata",
        "Compagnia ritorno",
        "Orario partenza",
        "Orario ritorno",
        "Prezzo (EUR)",
        "Link volo",
    ]
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file, delimiter=";")
        writer.writerow(columns)
        for row in rows:
            searched_at = datetime.fromisoformat(row["searched_at"]).strftime("%d/%m/%Y %H:%M:%S")
            departure = date.fromisoformat(row["departure_date"]).strftime("%d/%m/%Y")
            returning = date.fromisoformat(row["return_date"]).strftime("%d/%m/%Y")
            writer.writerow(
                [
                    searched_at,
                    departure,
                    returning,
                    f"{row['departure_id']} → {row['arrival_id']} → {row['departure_id']}",
                    row["departure_airline"],
                    row["return_airline"],
                    row["departure_time"],
                    row["return_time"],
                    f"{row['price_eur']:.2f}".replace(".", ","),
                    row["details_url"],
                ]
            )


def print_report(rows: list[dict], csv_path: str | None = None) -> None:
    if not rows:
        print("Nessuna rilevazione presente nel database.")
        return
    columns = [
        "departure_date", "return_date", "departure_id", "arrival_id",
        "departure_airline", "return_airline", "departure_time", "return_time", "price_eur", "details_url",
    ]
    if csv_path:
        with open(csv_path, "w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=columns)
            writer.writeheader()
            writer.writerows(rows)
        print(f"Report CSV scritto in {csv_path}")
        return

    print("Weekend più economici registrati (EUR):")
    for index, row in enumerate(rows, start=1):
        print(
            f"{index:>2}. {row['departure_date']} → {row['return_date']} "
            f"{row['departure_id']}–{row['arrival_id']} | {row['price_eur']:.2f} EUR | "
            f"{row['departure_airline']} / {row['return_airline']} | "
            f"{row['departure_time']} / {row['return_time']}"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Monitoraggio prezzi voli per weekend sabato-domenica.")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--report", action="store_true", help="mostra i 10 weekend più economici registrati")
    actions.add_argument("--csv", metavar="FILE", help="esporta i 10 weekend più economici in CSV")
    actions.add_argument(
        "--export-csv",
        nargs="?",
        const="",
        metavar="FILE",
        help="esporta lo storico completo in CSV (predefinito: data/flights.csv)",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        settings = Settings.from_env()
        database = Database(settings.database_path)
        if args.report or args.csv:
            print_report(database.cheapest_weekends(10), args.csv)
            return 0
        if args.export_csv is not None:
            csv_path = Path(args.export_csv) if args.export_csv else settings.database_path.parent / "flights.csv"
            rows = database.all_observations()
            export_observations_csv(rows, csv_path)
            print(f"Esportate {len(rows)} rilevazioni in {csv_path}")
            return 0
        FlightTracker(settings, database).scan()
        csv_path = settings.database_path.parent / "flights.csv"
        rows = database.all_observations()
        export_observations_csv(rows, csv_path)
        logging.info("CSV aggiornato: %s (%s rilevazioni)", csv_path, len(rows))
        return 0
    except (ValueError, OSError) as exc:
        logging.error("%s", exc)
        return 2
    except Exception:
        logging.exception("Esecuzione non riuscita.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
