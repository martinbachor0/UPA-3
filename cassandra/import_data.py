import argparse
import csv
import math
import os
import sys
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

from cassandra import ConsistencyLevel
from cassandra.cluster import (
    EXEC_PROFILE_DEFAULT,
    Cluster,
    ExecutionProfile,
    NoHostAvailable,
)
from cassandra.policies import DCAwareRoundRobinPolicy, TokenAwarePolicy


SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_DATA_PATH = SCRIPT_DIR / "data" / "road_segments.csv"
EXTRA_FIELDS_KEY = "__extra_fields__"
SOURCE_COLUMNS = (
    "objectid",
    "usek_naz",
    "dalnice",
    "tridasil",
    "tridamk",
    "typkomunik",
    "globalid",
    "id_poskyt",
    "mkn",
    "smerovost",
    "shape_Length",
)
INTEGER_COLUMNS = (
    "objectid",
    "dalnice",
    "tridasil",
    "tridamk",
    "typkomunik",
    "id_poskyt",
    "smerovost",
)
CANONICAL_COLUMNS = (
    "globalid",
    "objectid",
    "usek_naz",
    "dalnice",
    "tridasil",
    "tridamk",
    "typkomunik",
    "id_poskyt",
    "mkn",
    "smerovost",
    "shape_length",
)
MKN_COLUMNS = (
    "mkn",
    "globalid",
    "objectid",
    "usek_naz",
    "dalnice",
    "tridasil",
    "tridamk",
    "typkomunik",
    "id_poskyt",
    "smerovost",
    "shape_length",
)
TYPE_COLUMNS = (
    "typkomunik",
    "shape_length",
    "globalid",
    "objectid",
    "usek_naz",
    "dalnice",
    "tridasil",
    "tridamk",
    "id_poskyt",
    "mkn",
    "smerovost",
)


def parse_optional_text(value):
    if value is None or not value.strip():
        return None
    return value


def parse_optional_integer(value, column):
    if value is None or not value.strip():
        return None
    try:
        number = int(value.strip())
    except ValueError as error:
        raise ValueError(f"{column} nie je celé číslo") from error
    if not -(2**31) <= number < 2**31:
        raise ValueError(f"{column} je mimo rozsahu CQL int")
    return number


def parse_optional_double(value, column):
    if value is None or not value.strip():
        return None
    try:
        number = float(value.strip())
    except ValueError as error:
        raise ValueError(f"{column} nie je desatinné číslo") from error
    if not math.isfinite(number):
        raise ValueError(f"{column} musí byť konečné číslo")
    return number


def validate_row(row):
    if EXTRA_FIELDS_KEY in row:
        raise ValueError("riadok obsahuje viac hodnôt než hlavička")
    if any(row[column] is None for column in SOURCE_COLUMNS):
        raise ValueError("riadok má menej hodnôt než hlavička")

    globalid = parse_optional_text(row["globalid"])
    if globalid is None:
        raise ValueError("globalid nesmie byť prázdny")

    record = {
        "globalid": globalid,
        "objectid": parse_optional_integer(row["objectid"], "objectid"),
        "usek_naz": parse_optional_text(row["usek_naz"]),
        "dalnice": parse_optional_integer(row["dalnice"], "dalnice"),
        "tridasil": parse_optional_integer(row["tridasil"], "tridasil"),
        "tridamk": parse_optional_integer(row["tridamk"], "tridamk"),
        "typkomunik": parse_optional_integer(row["typkomunik"], "typkomunik"),
        "id_poskyt": parse_optional_integer(row["id_poskyt"], "id_poskyt"),
        "mkn": parse_optional_text(row["mkn"]),
        "smerovost": parse_optional_integer(row["smerovost"], "smerovost"),
        "shape_length": parse_optional_double(
            row["shape_Length"], "shape_Length"
        ),
    }
    if record["objectid"] is None:
        raise ValueError("objectid nesmie byť prázdny")
    return record


def prepare_statements(session):
    def insert_statement(table, columns):
        column_list = ", ".join(columns)
        placeholders = ", ".join("?" for _ in columns)
        return session.prepare(
            f"INSERT INTO prague.{table} ({column_list}) "
            f"VALUES ({placeholders})"
        )

    return {
        "select_by_id": session.prepare(
            "SELECT "
            + ", ".join(CANONICAL_COLUMNS)
            + " FROM prague.segments_by_id WHERE globalid = ?"
        ),
        "insert_by_id": insert_statement("segments_by_id", CANONICAL_COLUMNS),
        "insert_by_mkn": insert_statement("segments_by_mkn", MKN_COLUMNS),
        "insert_by_type": insert_statement("segments_by_type", TYPE_COLUMNS),
        "delete_by_mkn": session.prepare(
            "DELETE FROM prague.segments_by_mkn "
            "WHERE mkn = ? AND globalid = ?"
        ),
        "delete_by_type": session.prepare(
            "DELETE FROM prague.segments_by_type "
            "WHERE typkomunik = ? AND shape_length = ? AND globalid = ?"
        ),
    }


def execute_prepared(session, statement, values):
    bound = statement.bind(values)
    bound.consistency_level = ConsistencyLevel.ONE
    return session.execute(bound)


def same_record(existing, record):
    return all(
        getattr(existing, column) == record[column]
        for column in CANONICAL_COLUMNS
    )


def reconcile_record(session, statements, record):
    existing = execute_prepared(
        session,
        statements["select_by_id"],
        (record["globalid"],),
    ).one()

    if existing is None:
        status = "new"
    elif same_record(existing, record):
        status = "unchanged"
    else:
        status = "changed"

    if existing is not None:
        old_mkn = existing.mkn
        if old_mkn is not None and old_mkn != record["mkn"]:
            execute_prepared(
                session,
                statements["delete_by_mkn"],
                (old_mkn, record["globalid"]),
            )

        old_type_key = (existing.typkomunik, existing.shape_length)
        new_type_key = (record["typkomunik"], record["shape_length"])
        if (
            existing.typkomunik is not None
            and existing.shape_length is not None
            and old_type_key != new_type_key
        ):
            execute_prepared(
                session,
                statements["delete_by_type"],
                (
                    existing.typkomunik,
                    existing.shape_length,
                    record["globalid"],
                ),
            )

    if status != "unchanged":
        execute_prepared(
            session,
            statements["insert_by_id"],
            tuple(record[column] for column in CANONICAL_COLUMNS),
        )

    if record["mkn"] is not None:
        execute_prepared(
            session,
            statements["insert_by_mkn"],
            tuple(record[column] for column in MKN_COLUMNS),
        )
    if record["typkomunik"] is not None and record["shape_length"] is not None:
        execute_prepared(
            session,
            statements["insert_by_type"],
            tuple(record[column] for column in TYPE_COLUMNS),
        )
    return status


def input_path_from_arguments():
    parser = argparse.ArgumentParser(
        description="Importuje CSV do denormalizovaných tabuliek Cassandra."
    )
    parser.add_argument(
        "--input",
        type=Path,
        help=(
            "Vstupné CSV; relatívna cesta sa vyhodnotí vzhľadom na priečinok "
            "tohto skriptu."
        ),
    )
    arguments = parser.parse_args()
    if arguments.input is None:
        return DEFAULT_DATA_PATH
    if arguments.input.is_absolute():
        return arguments.input
    return SCRIPT_DIR / arguments.input


def main():
    data_path = input_path_from_arguments()
    host = os.environ.get("CASSANDRA_HOST", "127.0.0.1")
    port = int(os.environ.get("CASSANDRA_PORT", "9042"))
    workers = max(1, int(os.environ.get("CASSANDRA_IMPORT_WORKERS", "16")))
    counters = {"new": 0, "changed": 0, "unchanged": 0, "invalid": 0}
    seen_globalids = set()
    seen_objectids = set()
    processed = 0

    cluster = Cluster(
        contact_points=[host],
        port=port,
        execution_profiles={
            EXEC_PROFILE_DEFAULT: ExecutionProfile(
                load_balancing_policy=TokenAwarePolicy(
                    DCAwareRoundRobinPolicy(local_dc="dc1")
                ),
                consistency_level=ConsistencyLevel.ONE,
            )
        },
    )
    try:
        session = cluster.connect()
    except NoHostAvailable as error:
        cluster.shutdown()
        raise SystemExit(
            "Cassandra nie je dostupná. Spustite ju príkazom "
            "'docker compose up -d --wait cassandra'."
        ) from error

    executor = ThreadPoolExecutor(max_workers=workers)
    try:
        statements = prepare_statements(session)
        pending = set()
        completed = 0
        with data_path.open("r", encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(
                source,
                restkey=EXTRA_FIELDS_KEY,
                restval=None,
            )
            headers = reader.fieldnames or []
            if len(headers) != len(set(headers)):
                raise ValueError("CSV hlavička obsahuje duplicitné atribúty.")
            if set(headers) != set(SOURCE_COLUMNS):
                raise ValueError(
                    "CSV hlavička nezodpovedá očakávaným 11 atribútom."
                )

            for line_number, row in enumerate(reader, start=2):
                processed += 1
                try:
                    record = validate_row(row)
                    if record["globalid"] in seen_globalids:
                        raise ValueError("globalid sa v tomto vstupe opakuje")
                    if record["objectid"] in seen_objectids:
                        raise ValueError("objectid sa v tomto vstupe opakuje")
                except ValueError as error:
                    counters["invalid"] += 1
                    print(
                        f"Chybný riadok {line_number}: {error}",
                        file=sys.stderr,
                    )
                    continue

                seen_globalids.add(record["globalid"])
                seen_objectids.add(record["objectid"])
                pending.add(
                    executor.submit(
                        reconcile_record,
                        session,
                        statements,
                        record,
                    )
                )
                if len(pending) >= workers * 4:
                    finished, pending = wait(
                        pending,
                        return_when=FIRST_COMPLETED,
                    )
                    for future in finished:
                        counters[future.result()] += 1
                    completed += len(finished)

                if processed % 5000 == 0:
                    print(
                        f"Načítaných {processed:,}; dokončených {completed:,}.",
                        flush=True,
                    )

        while pending:
            finished, pending = wait(
                pending,
                return_when=FIRST_COMPLETED,
            )
            for future in finished:
                counters[future.result()] += 1
            completed += len(finished)
    finally:
        executor.shutdown(wait=True)
        cluster.shutdown()

    print(f"Spracovaných riadkov: {processed:,}")
    print(f"Nových: {counters['new']:,}")
    print(f"Zmenených: {counters['changed']:,}")
    print(f"Nezmenených: {counters['unchanged']:,}")
    print(f"Chybných: {counters['invalid']:,}")
    return 1 if counters["invalid"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
