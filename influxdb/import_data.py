import argparse
import json
import math
import os
import re
import sys
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from influxdb_client import InfluxDBClient, Point, WritePrecision
from influxdb_client.client.write_api import SYNCHRONOUS
from influxdb_client.rest import ApiException
from influxdb_client.client.exceptions import InfluxDBError


SCRIPT_DIR = Path(__file__).resolve().parent
DATA_DIR = SCRIPT_DIR / "data"
DEFAULT_INPUT = DATA_DIR / "air_quality.json"
METADATA_PATH = DATA_DIR / "download_metadata.json"
UTC_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
TIMESTAMP_PATTERN = re.compile(
    r"^(?P<base>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})"
    r"(?P<fraction>\.\d+)?(?P<zone>Z|[+-]\d{2}:\d{2})$"
)


class ImportDataError(Exception):
    pass


def read_json(path):
    try:
        with path.open("r", encoding="utf-8") as source:
            return json.load(source)
    except OSError as error:
        raise ImportDataError(
            f"Nepodarilo sa otvoriť {path}: {error}"
        ) from error
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ImportDataError(
            f"Súbor {path} nie je platný UTF-8 JSON."
        ) from error


def resolve_input_path(value):
    if value is None:
        return DEFAULT_INPUT
    path = Path(value)
    return path.resolve() if path.is_absolute() else (SCRIPT_DIR / path).resolve()


def validate_download_metadata(input_path, record_count):
    metadata = read_json(METADATA_PATH)
    if not isinstance(metadata, dict) or metadata.get("complete") is not True:
        raise ImportDataError(
            "Metadáta nepotvrdzujú úplné stiahnutie; import sa nezačne."
        )
    if input_path == DEFAULT_INPUT.resolve():
        expected = metadata.get("history_record_count")
        if not isinstance(expected, int) or expected != record_count:
            raise ImportDataError(
                "Počet záznamov nesúhlasí s metadátami sťahovania; "
                "import sa nezačne."
            )


def parse_timestamp_ns(value):
    if not isinstance(value, str):
        raise ValueError("updated_at musí byť časová značka ISO 8601.")
    match = TIMESTAMP_PATTERN.fullmatch(value.strip())
    if match is None:
        raise ValueError("updated_at nemá podporovaný tvar ISO 8601 s pásmom.")

    fraction_text = (match.group("fraction") or "")[1:]
    if len(fraction_text) > 9:
        raise ValueError(
            "updated_at má presnosť vyššiu než nanosekundy InfluxDB."
        )
    zone = match.group("zone")
    if zone == "Z":
        zone = "+00:00"
    try:
        base = datetime.fromisoformat(match.group("base") + zone)
    except ValueError as error:
        raise ValueError("updated_at obsahuje neplatný dátum alebo čas.") from error

    delta = base.astimezone(timezone.utc) - UTC_EPOCH
    whole_seconds = delta.days * 86400 + delta.seconds
    fractional_ns = int(fraction_text.ljust(9, "0")) if fraction_text else 0
    return whole_seconds * 1_000_000_000 + fractional_ns


def normalize_averaged_hours(value):
    if isinstance(value, bool) or value is None:
        raise ValueError("averaged_hours musí byť nezáporné číslo alebo reťazec.")
    if not isinstance(value, (str, int, float)):
        raise ValueError("averaged_hours má nepodporovaný dátový typ.")
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as error:
        raise ValueError("averaged_hours nie je platné číslo.") from error
    if not number.is_finite() or number < 0:
        raise ValueError("averaged_hours musí byť konečné a nezáporné.")
    normalized = str(number.normalize())
    return "0" if normalized in ("-0", "0") else normalized


def normalize_station_id(value):
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError("Identifikátor stanice musí byť neprázdny reťazec.")
    station_id = str(value).strip()
    if not station_id:
        raise ValueError("Identifikátor stanice nesmie byť prázdny.")
    return station_id


def normalize_category(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("AQ_hourly_index musí byť neprázdna kategória.")
    return value.strip()


def normalize_component(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("type látky musí byť neprázdny reťazec.")
    return value.strip()


def normalize_value(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("Nameraná hodnota musí byť číslo.")
    converted = float(value)
    if not math.isfinite(converted):
        raise ValueError("Nameraná hodnota musí byť konečné číslo.")
    return converted


def make_index_point(station_id, timestamp_ns, category):
    return (
        Point("air_quality_index")
        .tag("station_id", station_id)
        .field("index", category)
        .time(timestamp_ns, WritePrecision.NS)
    )


def make_air_quality_point(
    station_id,
    component,
    averaged_hours,
    timestamp_ns,
    value,
):
    return (
        Point("air_quality")
        .tag("station_id", station_id)
        .tag("component", component)
        .tag("averaged_hours", averaged_hours)
        .field("value", value)
        .time(timestamp_ns, WritePrecision.NS)
    )


def build_points(input_path):
    history = read_json(input_path)
    if not isinstance(history, list):
        raise ImportDataError("Historický súbor musí obsahovať JSON pole.")
    validate_download_metadata(input_path, len(history))

    points = []
    errors = []
    processed_points = 0

    for record_number, record in enumerate(history, start=1):
        if not isinstance(record, dict):
            processed_points += 1
            errors.append(
                f"záznam {record_number}: položka nie je JSON objekt"
            )
            continue

        try:
            station_id = normalize_station_id(record.get("id"))
        except ValueError as error:
            station_id = None
            station_error = str(error)
        else:
            station_error = None

        try:
            timestamp_ns = parse_timestamp_ns(record.get("updated_at"))
        except ValueError as error:
            timestamp_ns = None
            timestamp_error = str(error)
        else:
            timestamp_error = None

        measurement = record.get("measurement")
        if not isinstance(measurement, dict):
            processed_points += 1
            errors.append(
                f"záznam {record_number}: measurement nie je JSON objekt"
            )
            continue

        processed_points += 1
        try:
            if station_error:
                raise ValueError(station_error)
            if timestamp_error:
                raise ValueError(timestamp_error)
            category = normalize_category(measurement.get("AQ_hourly_index"))
            points.append(make_index_point(station_id, timestamp_ns, category))
        except ValueError as error:
            errors.append(f"záznam {record_number}, index: {error}")

        components = measurement.get("components")
        if not isinstance(components, list):
            errors.append(
                f"záznam {record_number}: measurement.components nie je pole"
            )
            continue

        for component_number, component in enumerate(components, start=1):
            processed_points += 1
            try:
                if station_error:
                    raise ValueError(station_error)
                if timestamp_error:
                    raise ValueError(timestamp_error)
                if not isinstance(component, dict):
                    raise ValueError("zložka látky nie je JSON objekt")
                component_type = normalize_component(component.get("type"))
                averaged_time = component.get("averaged_time")
                if not isinstance(averaged_time, dict):
                    raise ValueError("averaged_time nie je JSON objekt")
                averaged_hours = normalize_averaged_hours(
                    averaged_time.get("averaged_hours")
                )
                value = normalize_value(averaged_time.get("value"))
                points.append(
                    make_air_quality_point(
                        station_id,
                        component_type,
                        averaged_hours,
                        timestamp_ns,
                        value,
                    )
                )
            except ValueError as error:
                errors.append(
                    f"záznam {record_number}, zložka {component_number}: {error}"
                )

    return history, points, processed_points, errors


def require_configuration():
    names = (
        "INFLUXDB_URL",
        "INFLUXDB_ORG",
        "INFLUXDB_BUCKET",
        "INFLUXDB_TOKEN",
    )
    configuration = {name: os.environ.get(name, "").strip() for name in names}
    missing = [name for name, value in configuration.items() if not value]
    if missing:
        raise ImportDataError(
            "Chýbajú premenné prostredia: " + ", ".join(missing)
        )
    return configuration


def write_points(points, configuration, batch_size):
    client = InfluxDBClient(
        url=configuration["INFLUXDB_URL"],
        token=configuration["INFLUXDB_TOKEN"],
        org=configuration["INFLUXDB_ORG"],
        timeout=30_000,
        enable_gzip=True,
    )
    written_points = 0
    failed_points = 0
    write_api = None
    try:
        if not client.ping():
            raise ImportDataError("InfluxDB neodpovedá na požiadavku ping.")
        bucket = client.buckets_api().find_bucket_by_name(
            configuration["INFLUXDB_BUCKET"]
        )
        if bucket is None:
            raise ImportDataError(
                f"Kolekcia bucket {configuration['INFLUXDB_BUCKET']} neexistuje; "
                "najprv spustite schema.ps1."
            )
        write_api = client.write_api(write_options=SYNCHRONOUS)
        for start in range(0, len(points), batch_size):
            batch = points[start : start + batch_size]
            try:
                write_api.write(
                    bucket=configuration["INFLUXDB_BUCKET"],
                    org=configuration["INFLUXDB_ORG"],
                    record=batch,
                )
            except (ApiException, InfluxDBError) as error:
                failed_points += len(batch)
                print(
                    f"Chyba zápisu dávky {start // batch_size + 1}: {error}",
                    file=sys.stderr,
                )
            else:
                written_points += len(batch)
    finally:
        if write_api is not None:
            write_api.close()
        client.close()
    return written_points, failed_points


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Importuje a validuje existujúce merania Golemio do InfluxDB."
    )
    parser.add_argument(
        "--input",
        type=Path,
        help=(
            "Voliteľný JSON vstup; relatívna cesta sa vyhodnotí "
            "vzhľadom na priečinok influxdb."
        ),
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=int(os.environ.get("INFLUXDB_BATCH_SIZE", "1000")),
        help="Počet bodov v jednej synchronnej dávke (predvolené 1000).",
    )
    args = parser.parse_args(argv)
    if args.batch_size < 1:
        parser.error("--batch-size musí byť kladné celé číslo.")

    try:
        input_path = resolve_input_path(args.input)
        history, points, processed_points, errors = build_points(input_path)
        print(f"Vstupné záznamy: {len(history):,}")
        print(f"Spracované kandidátne body: {processed_points:,}")
        print(f"Platné body pripravené na zápis: {len(points):,}")
        print(f"Chybné body: {len(errors):,}")
        for error in errors[:10]:
            print(f"  - {error}", file=sys.stderr)
        if errors:
            print(
                "Zápis sa nezačal, pretože vstup obsahuje neplatné údaje.",
                file=sys.stderr,
            )
            return 1

        configuration = require_configuration()
        written_points, failed_points = write_points(
            points,
            configuration,
            args.batch_size,
        )
        print(f"Úspešne potvrdené body: {written_points:,}")
        print(f"Body s chybou zápisu: {failed_points:,}")
        return 1 if failed_points else 0
    except (ImportDataError, OSError, ApiException, InfluxDBError) as error:
        print(f"Import sa nedokončil: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
