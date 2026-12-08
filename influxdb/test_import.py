import json
import math
import os
import subprocess
import sys
import tempfile
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from influxdb_client import InfluxDBClient
from influxdb_client.rest import ApiException
from influxdb_client.client.exceptions import InfluxDBError

import import_data


SCRIPT_DIR = Path(__file__).resolve().parent
HISTORY_PATH = SCRIPT_DIR / "data" / "air_quality.json"
QUERIES_PATH = SCRIPT_DIR / "queries.flux"
PERIOD_START = "2026-11-01T00:00:00Z"
PERIOD_STOP = "2026-12-01T00:00:00Z"


class TestError(Exception):
    pass


def load_configuration():
    names = (
        "INFLUXDB_URL",
        "INFLUXDB_ORG",
        "INFLUXDB_BUCKET",
        "INFLUXDB_TOKEN",
    )
    configuration = {name: os.environ.get(name, "").strip() for name in names}
    missing = [name for name, value in configuration.items() if not value]
    if missing:
        raise TestError(
            "Chýbajú premenné prostredia: " + ", ".join(missing)
        )
    return configuration


def run_import(input_path=None):
    command = [
        sys.executable,
        "-X",
        "utf8",
        "-B",
        str(SCRIPT_DIR / "import_data.py"),
    ]
    if input_path is not None:
        command.extend(["--input", str(input_path)])
    subprocess.run(command, cwd=SCRIPT_DIR.parent, check=True)


def measurement_counts(query_api, configuration):
    query = f'''
from(bucket: "{configuration["INFLUXDB_BUCKET"]}")
    |> range(start: {PERIOD_START}, stop: {PERIOD_STOP})
    |> filter(fn: (r) => r._measurement == "air_quality" or r._measurement == "air_quality_index")
    |> group(columns: ["_measurement"])
    |> count()
'''
    counts = {"air_quality": 0, "air_quality_index": 0}
    for table in query_api.query(query, org=configuration["INFLUXDB_ORG"]):
        for record in table.records:
            counts[record.values["_measurement"]] += int(record.get_value())
    return counts


def write_json(path, records):
    with path.open("w", encoding="utf-8", newline="\n") as output:
        json.dump(
            records,
            output,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        )
        output.write("\n")


def query_point(query_api, configuration, measurement, field, tags, timestamp_ns):
    filters = [
        f'r._measurement == {json.dumps(measurement)}',
        f'r._field == {json.dumps(field)}',
    ]
    filters.extend(
        f'r.{tag} == {json.dumps(value, ensure_ascii=False)}'
        for tag, value in tags.items()
    )
    query = f'''
from(bucket: "{configuration["INFLUXDB_BUCKET"]}")
    |> range(start: {PERIOD_START}, stop: {PERIOD_STOP})
    |> filter(fn: (r) => {" and ".join(filters)})
'''
    matches = []
    for table in query_api.query(query, org=configuration["INFLUXDB_ORG"]):
        for record in table.records:
            record_time = record.get_time().astimezone(timezone.utc)
            delta = record_time - import_data.UTC_EPOCH
            record_ns = (
                delta.days * 86400 * 1_000_000_000
                + delta.seconds * 1_000_000_000
                + delta.microseconds * 1_000
            )
            if record_ns == timestamp_ns:
                matches.append(record.get_value())
    if len(matches) != 1:
        raise TestError(
            f"Očakával sa jeden bod {measurement} pre zadanú identitu, "
            f"nájdených: {len(matches)}."
        )
    return matches[0]


def result_records(query_api, configuration):
    script = QUERIES_PATH.read_text(encoding="utf-8")
    records = defaultdict(list)
    for table in query_api.query(script, org=configuration["INFLUXDB_ORG"]):
        for record in table.records:
            records[record.values.get("result", "")].append(record)
    return records


def python_expectations(history):
    pm10_by_day = defaultdict(list)
    no2_by_station = defaultdict(list)
    all_pm10 = []
    latest_by_component = {}
    index_categories = Counter()

    for record in history:
        station_id = str(record["id"])
        timestamp_ns = import_data.parse_timestamp_ns(record["updated_at"])
        timestamp = datetime.fromisoformat(
            record["updated_at"].replace("Z", "+00:00")
        ).astimezone(timezone.utc)
        measurement = record["measurement"]
        index_categories[measurement["AQ_hourly_index"]] += 1

        for component in measurement["components"]:
            component_type = component["type"]
            averaging_hours = import_data.normalize_averaged_hours(
                component["averaged_time"]["averaged_hours"]
            )
            if averaging_hours != "1":
                continue
            value = float(component["averaged_time"]["value"])
            if component_type == "PM10":
                all_pm10.append(value)
                if station_id == "AKOBA":
                    pm10_by_day[timestamp.date().isoformat()].append(value)
            if component_type == "NO2":
                no2_by_station[station_id].append(value)
            if station_id == "AKOBA":
                identity = (station_id, component_type, averaging_hours)
                previous = latest_by_component.get(identity)
                if previous is None or timestamp_ns > previous[0]:
                    latest_by_component[identity] = (timestamp_ns, value)

    return {
        "pm10_by_day": {
            day: sum(values) / len(values) for day, values in pm10_by_day.items()
        },
        "no2_by_station": {
            station: sum(values) / len(values)
            for station, values in no2_by_station.items()
        },
        "max_pm10": max(all_pm10),
        "latest_by_component": latest_by_component,
        "index_categories": index_categories,
    }


def verify_flux_queries(query_api, configuration, history):
    results = result_records(query_api, configuration)
    expected_names = {
        "pocet_bodov",
        "historia_no2_akoba",
        "denny_priemer_pm10_akoba",
        "maximum_pm10_november",
        "priemerne_no2_podla_stanice",
        "posledne_merania_akoba",
        "frekvencie_indexu",
    }
    if not expected_names.issubset(results):
        raise TestError(
            "Niektorý Flux dotaz nevrátil pomenovaný výsledok: "
            + ", ".join(sorted(expected_names - set(results)))
        )

    counts = {
        record.values["_measurement"]: int(record.get_value())
        for record in results["pocet_bodov"]
    }
    if counts != {"air_quality": 33610, "air_quality_index": 9252}:
        raise TestError(f"Flux dotaz počtov vrátil neočakávané hodnoty: {counts}")

    expected = python_expectations(history)
    daily_actual = {
        record.get_time().astimezone(timezone.utc).date().isoformat():
        float(record.get_value())
        for record in results["denny_priemer_pm10_akoba"]
    }
    if daily_actual.keys() != expected["pm10_by_day"].keys():
        raise TestError("Počet denných priemerov PM10 nesúhlasí s výpočtom v Pythone.")
    for day, value in expected["pm10_by_day"].items():
        if not math.isclose(daily_actual[day], value, rel_tol=1e-10, abs_tol=1e-10):
            raise TestError(f"Denný priemer PM10 pre {day} sa nezhoduje.")

    no2_actual = {
        record.values["station_id"]: float(record.get_value())
        for record in results["priemerne_no2_podla_stanice"]
    }
    if no2_actual.keys() != expected["no2_by_station"].keys():
        raise TestError("Množina staníc s NO2 nesúhlasí s výpočtom v Pythone.")
    for station, value in expected["no2_by_station"].items():
        if not math.isclose(no2_actual[station], value, rel_tol=1e-10, abs_tol=1e-10):
            raise TestError(f"Priemer NO2 pre stanicu {station} sa nezhoduje.")

    maximums = [float(record.get_value()) for record in results["maximum_pm10_november"]]
    if maximums != [expected["max_pm10"]]:
        raise TestError("Maximum PM10 nesúhlasí s nezávislým výpočtom v Pythone.")

    latest_actual = {
        (
            record.values["station_id"],
            record.values["component"],
            record.values["averaged_hours"],
        ): (record.get_time(), float(record.get_value()))
        for record in results["posledne_merania_akoba"]
    }
    for identity, (timestamp_ns, value) in expected["latest_by_component"].items():
        actual_time, actual_value = latest_actual[identity]
        delta = actual_time.astimezone(timezone.utc) - import_data.UTC_EPOCH
        actual_ns = (
            delta.days * 86400 * 1_000_000_000
            + delta.seconds * 1_000_000_000
            + delta.microseconds * 1_000
        )
        if actual_ns != timestamp_ns or actual_value != value:
            raise TestError(f"Posledné meranie pre {identity} sa nezhoduje.")
    if latest_actual.keys() != expected["latest_by_component"].keys():
        raise TestError("Množina látok v dotaze posledných meraní nesúhlasí.")

    category_actual = {
        record.values["category"]: int(record.values["row_count"])
        for record in results["frekvencie_indexu"]
    }
    if category_actual != dict(expected["index_categories"]):
        raise TestError("Frekvencie kategórií indexu sa nezhodujú.")

    return {
        "query_names": len(expected_names),
        "daily_pm10_days": len(daily_actual),
        "no2_stations": len(no2_actual),
        "max_pm10": expected["max_pm10"],
        "index_categories": dict(expected["index_categories"]),
    }


def delete_test_points(delete_api, configuration, station_id, timestamp):
    start = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    stop = datetime(2026, 12, 1, tzinfo=timezone.utc)
    predicates = (
        f'_measurement="air_quality" AND station_id="{station_id}"',
        f'_measurement="air_quality_index" AND station_id="{station_id}"',
    )
    for predicate in predicates:
        delete_api.delete(
            start=start,
            stop=stop,
            predicate=predicate,
            bucket=configuration["INFLUXDB_BUCKET"],
            org=configuration["INFLUXDB_ORG"],
        )


def main():
    configuration = load_configuration()
    history = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
    if not isinstance(history, list) or len(history) != 9252:
        raise TestError("Pôvodný historický súbor nemá očakávaných 9 252 záznamov.")
    initial_points = import_data.build_points(HISTORY_PATH)[1]
    if len(initial_points) != 42862:
        raise TestError(
            f"Zdroj vytvára {len(initial_points)} bodov namiesto očakávaných 42 862."
        )

    client = InfluxDBClient(
        url=configuration["INFLUXDB_URL"],
        token=configuration["INFLUXDB_TOKEN"],
        org=configuration["INFLUXDB_ORG"],
        timeout=30_000,
    )
    query_api = client.query_api()
    delete_api = client.delete_api()
    test_station = "UPA_TEST_" + uuid.uuid4().hex[:12].upper()
    test_timestamp = "2026-11-30T23:59:59.999Z"
    test_record = history[0]
    component = test_record["measurement"]["components"][0]
    original_value = float(component["averaged_time"]["value"])
    original_category = test_record["measurement"]["AQ_hourly_index"]
    timestamp_ns = import_data.parse_timestamp_ns(test_record["updated_at"])
    station_id = str(test_record["id"])
    component_type = component["type"]
    averaged_hours = import_data.normalize_averaged_hours(
        component["averaged_time"]["averaged_hours"]
    )

    try:
        run_import()
        first_counts = measurement_counts(query_api, configuration)
        if first_counts != {"air_quality": 33610, "air_quality_index": 9252}:
            raise TestError(f"Prvý import vrátil počty {first_counts}.")
        print(f"Prvý import: {first_counts}")

        run_import()
        second_counts = measurement_counts(query_api, configuration)
        if second_counts != first_counts:
            raise TestError(f"Opakovaný import zmenil počty na {second_counts}.")
        print(f"Opakovaný import: {second_counts}")

        query_results = verify_flux_queries(query_api, configuration, history)
        print(f"Flux dotazy a porovnanie s Pythonom: {query_results}")

        changed_value = original_value + 1000.0
        changed_category = "1B" if original_category != "1B" else "1A"

        modified_history = json.loads(json.dumps(history))
        modified_history[0]["measurement"]["components"][0]["averaged_time"][
            "value"
        ] = changed_value
        modified_history[0]["measurement"]["AQ_hourly_index"] = changed_category

        with tempfile.TemporaryDirectory(prefix="upa-influx-test-") as directory:
            modified_path = Path(directory) / "modified.json"
            write_json(modified_path, modified_history)
            run_import(modified_path)
            if measurement_counts(query_api, configuration) != first_counts:
                raise TestError("Zmena existujúcich bodov vytvorila duplicity.")
            actual_value = query_point(
                query_api,
                configuration,
                "air_quality",
                "value",
                {
                    "station_id": station_id,
                    "component": component_type,
                    "averaged_hours": averaged_hours,
                },
                timestamp_ns,
            )
            actual_category = query_point(
                query_api,
                configuration,
                "air_quality_index",
                "index",
                {"station_id": station_id},
                timestamp_ns,
            )
            if actual_value != changed_value or actual_category != changed_category:
                raise TestError("UPSERT existujúceho bodu neprepísal hodnoty.")
            print(
                "UPSERT existujúceho bodu: hodnota a kategória boli prepísané "
                "bez zmeny počtov."
            )

            incremental_history = json.loads(json.dumps(history))
            incremental_history.append(
                {
                    "id": test_station,
                    "updated_at": test_timestamp,
                    "measurement": {
                        "AQ_hourly_index": "1A",
                        "components": [
                            {
                                "type": "NO2",
                                "averaged_time": {
                                    "averaged_hours": "1",
                                    "value": 12.345,
                                },
                            }
                        ],
                    },
                }
            )
            incremental_path = Path(directory) / "incremental.json"
            write_json(incremental_path, incremental_history)
            run_import(incremental_path)
            incremental_counts = measurement_counts(query_api, configuration)
            expected_incremental_counts = {
                "air_quality": 33611,
                "air_quality_index": 9253,
            }
            if incremental_counts != expected_incremental_counts:
                raise TestError(
                    f"Inkrementálny import vrátil počty {incremental_counts}."
                )
            print(f"Inkrementálny import: {incremental_counts}")
    finally:
        try:
            try:
                run_import()
            finally:
                delete_test_points(
                    delete_api,
                    configuration,
                    test_station,
                    test_timestamp,
                )
                final_counts = measurement_counts(query_api, configuration)
                if final_counts != {
                    "air_quality": 33610,
                    "air_quality_index": 9252,
                }:
                    raise TestError(
                        "Obnova po testovaní nevrátila pôvodné počty: "
                        f"{final_counts}."
                    )
                restored_value = query_point(
                    query_api,
                    configuration,
                    "air_quality",
                    "value",
                    {
                        "station_id": station_id,
                        "component": component_type,
                        "averaged_hours": averaged_hours,
                    },
                    timestamp_ns,
                )
                restored_category = query_point(
                    query_api,
                    configuration,
                    "air_quality_index",
                    "index",
                    {"station_id": station_id},
                    timestamp_ns,
                )
                if (
                    restored_value != original_value
                    or restored_category != original_category
                ):
                    raise TestError("Pôvodné hodnoty bodov sa po teste neobnovili.")
                print(f"Obnovený pôvodný stav: {final_counts}")
        finally:
            client.close()

    print("Všetky integračné testy prešli.")


if __name__ == "__main__":
    try:
        main()
    except (TestError, ApiException, InfluxDBError, OSError, subprocess.CalledProcessError) as error:
        print(f"Testovanie zlyhalo: {error}", file=sys.stderr)
        raise SystemExit(1)
