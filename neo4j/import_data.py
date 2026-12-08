import argparse
import csv
import hashlib
import json
import math
import os
import sys
import uuid
from collections import defaultdict
from pathlib import Path

from neo4j import GraphDatabase
from neo4j.exceptions import Neo4jError


SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_DATA_DIR = SCRIPT_DIR / "data" / "PID_GTFS"
SOURCE_TAG = "pid_gtfs"
REQUIRED_FILES = (
    "stops.txt",
    "routes.txt",
    "route_stops.txt",
    "trips.txt",
    "transfers.txt",
    "stop_times.txt",
)
EXTRA_FIELDS_KEY = "__extra_fields__"
STOP_REQUIRED = {"stop_id"}
ROUTE_REQUIRED = {"route_id"}
TRIP_REQUIRED = {"route_id", "trip_id", "direction_id"}
ROUTE_STOP_REQUIRED = {"route_id", "direction_id", "stop_id", "stop_sequence"}
TRANSFER_REQUIRED = {"from_stop_id", "to_stop_id", "transfer_type"}
STOP_TIME_REQUIRED = {"trip_id", "stop_id", "stop_sequence"}
STOP_INTEGER_FIELDS = {
    "location_type",
    "wheelchair_boarding",
    "asw_node_id",
    "asw_stop_id",
    "zone_region_type",
}
STOP_FLOAT_FIELDS = {"stop_lat", "stop_lon"}
ROUTE_INTEGER_FIELDS = {
    "route_type",
    "is_night",
    "is_regional",
    "is_substitute_transport",
}
RELATIONSHIP_TYPES = ("SERVES", "NEXT_STOP", "TRANSFER")


class InputValidationError(Exception):
    pass


class ImportRunError(Exception):
    pass


def canonical_key(parts):
    return json.dumps(
        list(parts),
        ensure_ascii=False,
        separators=(",", ":"),
    )


def content_hash(properties):
    encoded = json.dumps(
        properties,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def optional_text(value):
    if value is None or not value.strip():
        return None
    return value


def optional_integer(value, field, path, line_number):
    text = optional_text(value)
    if text is None:
        return None
    try:
        return int(text)
    except ValueError as error:
        raise InputValidationError(
            f"{path.name}:{line_number}: atribút {field} nie je celé číslo."
        ) from error


def optional_float(value, field, path, line_number):
    text = optional_text(value)
    if text is None:
        return None
    try:
        number = float(text)
    except ValueError as error:
        raise InputValidationError(
            f"{path.name}:{line_number}: atribút {field} nie je desatinné číslo."
        ) from error
    if not math.isfinite(number):
        raise InputValidationError(
            f"{path.name}:{line_number}: atribút {field} musí byť konečné číslo."
        )
    return number


def parse_properties(row, columns, path, line_number, integer_fields, float_fields):
    properties = {}
    for field in columns:
        value = row.get(field)
        if field in integer_fields:
            properties[field] = optional_integer(value, field, path, line_number)
        elif field in float_fields:
            properties[field] = optional_float(value, field, path, line_number)
        else:
            properties[field] = optional_text(value)
    return properties


def iter_csv(path, required_columns):
    try:
        source = path.open("r", encoding="utf-8-sig", newline="")
    except OSError as error:
        raise InputValidationError(f"Nepodarilo sa otvoriť {path}: {error}") from error

    with source:
        reader = csv.DictReader(
            source,
            restkey=EXTRA_FIELDS_KEY,
            restval=None,
            strict=True,
        )
        columns = reader.fieldnames or []
        if not columns:
            raise InputValidationError(f"{path.name}: chýba hlavička CSV.")
        if len(columns) != len(set(columns)):
            raise InputValidationError(f"{path.name}: hlavička obsahuje duplicitné stĺpce.")
        missing_columns = required_columns - set(columns)
        if missing_columns:
            raise InputValidationError(
                f"{path.name}: chýbajú povinné stĺpce "
                + ", ".join(sorted(missing_columns))
                + "."
            )

        for line_number, row in enumerate(reader, start=2):
            if EXTRA_FIELDS_KEY in row or any(row.get(column) is None for column in columns):
                raise InputValidationError(
                    f"{path.name}:{line_number}: počet hodnôt nezodpovedá hlavičke."
                )
            yield line_number, columns, row


def require_id(value, field, path, line_number):
    identifier = optional_text(value)
    if identifier is None:
        raise InputValidationError(
            f"{path.name}:{line_number}: povinný identifikátor {field} je prázdny."
        )
    return identifier


def load_nodes(data_dir):
    errors = []
    stops = []
    stop_ids = set()
    stop_path = data_dir / "stops.txt"

    for line_number, columns, row in iter_csv(stop_path, STOP_REQUIRED):
        stop_id = require_id(row["stop_id"], "stop_id", stop_path, line_number)
        if stop_id in stop_ids:
            errors.append(f"{stop_path.name}:{line_number}: duplicitný stop_id {stop_id}.")
            continue
        stop_ids.add(stop_id)
        properties = parse_properties(
            row,
            columns,
            stop_path,
            line_number,
            STOP_INTEGER_FIELDS,
            STOP_FLOAT_FIELDS,
        )
        stops.append(
            {
                "key": stop_id,
                "properties": properties,
                "content_hash": content_hash(properties),
            }
        )

    routes = []
    route_ids = set()
    route_path = data_dir / "routes.txt"
    for line_number, columns, row in iter_csv(route_path, ROUTE_REQUIRED):
        route_id = require_id(row["route_id"], "route_id", route_path, line_number)
        if route_id in route_ids:
            errors.append(
                f"{route_path.name}:{line_number}: duplicitný route_id {route_id}."
            )
            continue
        route_ids.add(route_id)
        properties = parse_properties(
            row,
            columns,
            route_path,
            line_number,
            ROUTE_INTEGER_FIELDS,
            set(),
        )
        routes.append(
            {
                "key": route_id,
                "properties": properties,
                "content_hash": content_hash(properties),
            }
        )

    if errors:
        raise InputValidationError("\n".join(errors[:20]))
    return stops, stop_ids, routes, route_ids


def load_trips(data_dir, route_ids):
    trips = {}
    path = data_dir / "trips.txt"
    for line_number, _, row in iter_csv(path, TRIP_REQUIRED):
        trip_id = require_id(row["trip_id"], "trip_id", path, line_number)
        route_id = require_id(row["route_id"], "route_id", path, line_number)
        if trip_id in trips:
            raise InputValidationError(
                f"{path.name}:{line_number}: duplicitný trip_id {trip_id}."
            )
        if route_id not in route_ids:
            raise InputValidationError(
                f"{path.name}:{line_number}: route_id {route_id} neexistuje v routes.txt."
            )
        direction = optional_integer(
            row["direction_id"],
            "direction_id",
            path,
            line_number,
        )
        if direction is None:
            raise InputValidationError(
                f"{path.name}:{line_number}: direction_id je povinný."
            )
        trips[trip_id] = (route_id, direction)
    return trips


def validate_route_stops(data_dir, route_ids, stop_ids):
    path = data_dir / "route_stops.txt"
    rows = 0
    for line_number, _, row in iter_csv(path, ROUTE_STOP_REQUIRED):
        rows += 1
        route_id = require_id(row["route_id"], "route_id", path, line_number)
        stop_id = require_id(row["stop_id"], "stop_id", path, line_number)
        require_id(row["direction_id"], "direction_id", path, line_number)
        try:
            int(row["stop_sequence"])
        except ValueError as error:
            raise InputValidationError(
                f"{path.name}:{line_number}: stop_sequence nie je celé číslo."
            ) from error
        if route_id not in route_ids:
            raise InputValidationError(
                f"{path.name}:{line_number}: neznámy route_id {route_id}."
            )
        if stop_id not in stop_ids:
            raise InputValidationError(
                f"{path.name}:{line_number}: neznámy stop_id {stop_id}."
            )
    return rows


def load_transfers(data_dir, stop_ids, trips):
    path = data_dir / "transfers.txt"
    transfer_rules = {}
    rows = 0
    trip_specific = 0
    prohibited = 0

    for line_number, _, row in iter_csv(path, TRANSFER_REQUIRED):
        rows += 1
        from_stop = require_id(row["from_stop_id"], "from_stop_id", path, line_number)
        to_stop = require_id(row["to_stop_id"], "to_stop_id", path, line_number)
        if from_stop not in stop_ids or to_stop not in stop_ids:
            raise InputValidationError(
                f"{path.name}:{line_number}: prestup odkazuje na neznámu zastávku."
            )
        transfer_type = optional_integer(
            row["transfer_type"],
            "transfer_type",
            path,
            line_number,
        )
        if transfer_type is None:
            raise InputValidationError(
                f"{path.name}:{line_number}: transfer_type je povinný."
            )

        from_trip = optional_text(row.get("from_trip_id"))
        to_trip = optional_text(row.get("to_trip_id"))
        for field, trip_id in (
            ("from_trip_id", from_trip),
            ("to_trip_id", to_trip),
        ):
            if trip_id is not None and trip_id not in trips:
                raise InputValidationError(
                    f"{path.name}:{line_number}: {field} {trip_id} "
                    "neexistuje v trips.txt."
                )
        if from_trip is not None or to_trip is not None:
            trip_specific += 1
            continue
        if transfer_type == 3:
            prohibited += 1
            continue

        properties = {
            "transfer_type": transfer_type,
            "min_transfer_time": optional_integer(
                row.get("min_transfer_time"),
                "min_transfer_time",
                path,
                line_number,
            ),
            "max_waiting_time": optional_integer(
                row.get("max_waiting_time"),
                "max_waiting_time",
                path,
                line_number,
            ),
        }
        logical_key = (from_stop, to_stop, transfer_type)
        previous = transfer_rules.get(logical_key)
        if previous is not None and previous["properties"] != properties:
            raise InputValidationError(
                f"{path.name}:{line_number}: konfliktné všeobecné prestupové "
                f"pravidlá pre {logical_key}."
            )
        transfer_rules[logical_key] = {
            "from_id": from_stop,
            "to_id": to_stop,
            "edge_key": canonical_key(logical_key),
            "properties": properties,
            "content_hash": content_hash(properties),
        }

    return {
        "rows": rows,
        "trip_specific": trip_specific,
        "prohibited": prohibited,
        "rules": list(transfer_rules.values()),
    }


def load_stop_times(data_dir, stop_ids, trips):
    path = data_dir / "stop_times.txt"
    required = STOP_TIME_REQUIRED
    services = defaultdict(set)
    edges = defaultdict(int)
    seen_trips = set()
    completed_trips = set()
    row_count = 0
    trip_groups = 0
    edge_observations = 0
    current_trip = None
    previous_stop = None
    previous_sequence = None

    for line_number, _, row in iter_csv(path, required):
        row_count += 1
        trip_id = require_id(row["trip_id"], "trip_id", path, line_number)
        stop_id = require_id(row["stop_id"], "stop_id", path, line_number)
        if trip_id not in trips:
            raise InputValidationError(
                f"{path.name}:{line_number}: trip_id {trip_id} "
                "neexistuje v trips.txt."
            )
        if stop_id not in stop_ids:
            raise InputValidationError(
                f"{path.name}:{line_number}: stop_id {stop_id} "
                "neexistuje v stops.txt."
            )
        try:
            sequence = int(row["stop_sequence"])
        except ValueError as error:
            raise InputValidationError(
                f"{path.name}:{line_number}: stop_sequence nie je celé číslo."
            ) from error

        if trip_id != current_trip:
            if current_trip is not None:
                completed_trips.add(current_trip)
            if trip_id in completed_trips:
                raise InputValidationError(
                    f"{path.name}:{line_number}: trip_id {trip_id} sa po "
                    "ukončení skupiny znovu objavil; poradie nemožno bezpečne "
                    "použiť na odvodenie NEXT_STOP."
                )
            current_trip = trip_id
            previous_stop = None
            previous_sequence = None
            trip_groups += 1

        if previous_sequence is not None and sequence <= previous_sequence:
            raise InputValidationError(
                f"{path.name}:{line_number}: stop_sequence pre trip_id "
                f"{trip_id} nie je striktne rastúce."
            )

        route_id, direction_id = trips[trip_id]
        services[(route_id, stop_id)].add(direction_id)
        if previous_stop is not None:
            logical_key = (route_id, direction_id, previous_stop, stop_id)
            edges[logical_key] += 1
            edge_observations += 1

        seen_trips.add(trip_id)
        previous_stop = stop_id
        previous_sequence = sequence

    missing_trip_ids = set(trips) - seen_trips
    if missing_trip_ids:
        sample = ", ".join(sorted(missing_trip_ids)[:5])
        raise InputValidationError(
            f"{len(missing_trip_ids):,} trip_id z trips.txt nemá záznam "
            f"v stop_times.txt (napr. {sample})."
        )

    service_rows = []
    for (route_id, stop_id), directions in services.items():
        properties = {"directions": sorted(directions)}
        logical_key = (route_id, stop_id)
        service_rows.append(
            {
                "from_id": route_id,
                "to_id": stop_id,
                "edge_key": canonical_key(logical_key),
                "properties": properties,
                "content_hash": content_hash(properties),
            }
        )

    next_stop_rows = []
    for (route_id, direction_id, from_stop, to_stop), occurrences in edges.items():
        properties = {
            "route_id": route_id,
            "direction_id": direction_id,
            "trip_occurrences": occurrences,
        }
        logical_key = (route_id, direction_id, from_stop, to_stop)
        next_stop_rows.append(
            {
                "from_id": from_stop,
                "to_id": to_stop,
                "edge_key": canonical_key(logical_key),
                "properties": properties,
                "content_hash": content_hash(properties),
            }
        )

    return {
        "rows": row_count,
        "trip_groups": trip_groups,
        "edge_observations": edge_observations,
        "services": service_rows,
        "next_stops": next_stop_rows,
    }


def prepare_input(data_dir):
    missing_files = [
        filename for filename in REQUIRED_FILES if not (data_dir / filename).is_file()
    ]
    if missing_files:
        raise InputValidationError(
            "Chýbajú súbory distribúcie: " + ", ".join(missing_files) + "."
        )

    stops, stop_ids, routes, route_ids = load_nodes(data_dir)
    for stop in stops:
        parent = stop["properties"].get("parent_station")
        if parent is not None and parent not in stop_ids:
            raise InputValidationError(
                f"stops.txt: parent_station {parent} neexistuje v stops.txt."
            )
    trips = load_trips(data_dir, route_ids)
    route_stop_rows = validate_route_stops(data_dir, route_ids, stop_ids)
    transfers = load_transfers(data_dir, stop_ids, trips)
    stop_times = load_stop_times(data_dir, stop_ids, trips)
    return {
        "stops": stops,
        "routes": routes,
        "trips": trips,
        "route_stop_rows": route_stop_rows,
        "transfers": transfers,
        "stop_times": stop_times,
    }


NODE_UPSERT_QUERIES = {
    "Stop": """
UNWIND $rows AS row
MERGE (n:Stop {stop_id: row.key})
ON CREATE SET n._gtfs_created_snapshot = $snapshot
WITH n, row,
     n._gtfs_created_snapshot = $snapshot AS created,
     (n._gtfs_content_hash IS NULL OR n._gtfs_content_hash <> row.content_hash) AS changed
SET n += row.properties,
    n._gtfs_source = $source,
    n._gtfs_snapshot = $snapshot,
    n._gtfs_content_hash = row.content_hash
RETURN count(*) AS processed,
       sum(CASE WHEN created THEN 1 ELSE 0 END) AS created,
       sum(CASE WHEN NOT created AND changed THEN 1 ELSE 0 END) AS updated,
       sum(CASE WHEN NOT created AND NOT changed THEN 1 ELSE 0 END) AS unchanged
""",
    "Route": """
UNWIND $rows AS row
MERGE (n:Route {route_id: row.key})
ON CREATE SET n._gtfs_created_snapshot = $snapshot
WITH n, row,
     n._gtfs_created_snapshot = $snapshot AS created,
     (n._gtfs_content_hash IS NULL OR n._gtfs_content_hash <> row.content_hash) AS changed
SET n += row.properties,
    n._gtfs_source = $source,
    n._gtfs_snapshot = $snapshot,
    n._gtfs_content_hash = row.content_hash
RETURN count(*) AS processed,
       sum(CASE WHEN created THEN 1 ELSE 0 END) AS created,
       sum(CASE WHEN NOT created AND changed THEN 1 ELSE 0 END) AS updated,
       sum(CASE WHEN NOT created AND NOT changed THEN 1 ELSE 0 END) AS unchanged
""",
}


RELATIONSHIP_UPSERT_QUERIES = {
    "SERVES": """
UNWIND $rows AS row
MATCH (a:Route {route_id: row.from_id})
MATCH (b:Stop {stop_id: row.to_id})
MERGE (a)-[r:SERVES {edge_key: row.edge_key}]->(b)
ON CREATE SET r._gtfs_created_snapshot = $snapshot
WITH r, row,
     r._gtfs_created_snapshot = $snapshot AS created,
     (r._gtfs_content_hash IS NULL OR r._gtfs_content_hash <> row.content_hash) AS changed
SET r += row.properties,
    r._gtfs_source = $source,
    r._gtfs_snapshot = $snapshot,
    r._gtfs_content_hash = row.content_hash
RETURN count(*) AS processed,
       sum(CASE WHEN created THEN 1 ELSE 0 END) AS created,
       sum(CASE WHEN NOT created AND changed THEN 1 ELSE 0 END) AS updated,
       sum(CASE WHEN NOT created AND NOT changed THEN 1 ELSE 0 END) AS unchanged
""",
    "NEXT_STOP": """
UNWIND $rows AS row
MATCH (a:Stop {stop_id: row.from_id})
MATCH (b:Stop {stop_id: row.to_id})
MERGE (a)-[r:NEXT_STOP {edge_key: row.edge_key}]->(b)
ON CREATE SET r._gtfs_created_snapshot = $snapshot
WITH r, row,
     r._gtfs_created_snapshot = $snapshot AS created,
     (r._gtfs_content_hash IS NULL OR r._gtfs_content_hash <> row.content_hash) AS changed
SET r += row.properties,
    r._gtfs_source = $source,
    r._gtfs_snapshot = $snapshot,
    r._gtfs_content_hash = row.content_hash
RETURN count(*) AS processed,
       sum(CASE WHEN created THEN 1 ELSE 0 END) AS created,
       sum(CASE WHEN NOT created AND changed THEN 1 ELSE 0 END) AS updated,
       sum(CASE WHEN NOT created AND NOT changed THEN 1 ELSE 0 END) AS unchanged
""",
    "TRANSFER": """
UNWIND $rows AS row
MATCH (a:Stop {stop_id: row.from_id})
MATCH (b:Stop {stop_id: row.to_id})
MERGE (a)-[r:TRANSFER {edge_key: row.edge_key}]->(b)
ON CREATE SET r._gtfs_created_snapshot = $snapshot
WITH r, row,
     r._gtfs_created_snapshot = $snapshot AS created,
     (r._gtfs_content_hash IS NULL OR r._gtfs_content_hash <> row.content_hash) AS changed
SET r += row.properties,
    r._gtfs_source = $source,
    r._gtfs_snapshot = $snapshot,
    r._gtfs_content_hash = row.content_hash
RETURN count(*) AS processed,
       sum(CASE WHEN created THEN 1 ELSE 0 END) AS created,
       sum(CASE WHEN NOT created AND changed THEN 1 ELSE 0 END) AS updated,
       sum(CASE WHEN NOT created AND NOT changed THEN 1 ELSE 0 END) AS unchanged
""",
}


def write_batch(tx, query, rows, snapshot):
    record = tx.run(
        query,
        rows=rows,
        snapshot=snapshot,
        source=SOURCE_TAG,
    ).single()
    if record is None:
        raise ImportRunError("Cypher dávka nevrátila počítadlá.")
    return {
        name: record[name] or 0
        for name in ("processed", "created", "updated", "unchanged")
    }


def apply_batches(session, label, query, rows, batch_size, snapshot, stats):
    stats[label] = {
        "processed": 0,
        "created": 0,
        "updated": 0,
        "unchanged": 0,
        "errors": 0,
    }
    for offset in range(0, len(rows), batch_size):
        batch = rows[offset : offset + batch_size]
        result = session.execute_write(write_batch, query, batch, snapshot)
        if result["processed"] != len(batch):
            stats[label]["errors"] += len(batch) - result["processed"]
            raise ImportRunError(
                f"{label}: databáza spracovala {result['processed']} "
                f"z {len(batch)} objektov v dávke."
            )
        for name in ("processed", "created", "updated", "unchanged"):
            stats[label][name] += result[name]
    return stats[label]


def read_single(session, query, **parameters):
    record = session.run(query, **parameters).single()
    if record is None:
        raise ImportRunError("Kontrolný Cypher dotaz nevrátil výsledok.")
    return record[0]


def verify_snapshot(session, expected, snapshot):
    node_counts = {
        "Stop": read_single(
            session,
            "MATCH (n:Stop) WHERE n._gtfs_source = $source "
            "AND n._gtfs_snapshot = $snapshot RETURN count(n)",
            source=SOURCE_TAG,
            snapshot=snapshot,
        ),
        "Route": read_single(
            session,
            "MATCH (n:Route) WHERE n._gtfs_source = $source "
            "AND n._gtfs_snapshot = $snapshot RETURN count(n)",
            source=SOURCE_TAG,
            snapshot=snapshot,
        ),
    }
    relationship_counts = {}
    for relationship in RELATIONSHIP_TYPES:
        relationship_counts[relationship] = read_single(
            session,
            f"MATCH ()-[r:{relationship}]->() "
            "WHERE r._gtfs_source = $source AND r._gtfs_snapshot = $snapshot "
            "RETURN count(r)",
            source=SOURCE_TAG,
            snapshot=snapshot,
        )

    expected_nodes = {
        "Stop": expected["stops"],
        "Route": expected["routes"],
    }
    expected_relationships = {
        "SERVES": expected["serves"],
        "NEXT_STOP": expected["next_stops"],
        "TRANSFER": expected["transfers"],
    }
    if node_counts != expected_nodes or relationship_counts != expected_relationships:
        raise ImportRunError(
            "Počty objektov aktuálneho snapshotu nesúhlasia s validovaným "
            f"vstupom. Uzly: {node_counts}, očakávané: {expected_nodes}; "
            f"vzťahy: {relationship_counts}, očakávané: "
            f"{expected_relationships}. Čistenie sa nevykoná."
        )


def delete_stale_relationships(session, relationship, snapshot, batch_size):
    query = f"""
MATCH ()-[r:{relationship}]->()
WHERE r._gtfs_source = $source
  AND (r._gtfs_snapshot IS NULL OR r._gtfs_snapshot <> $snapshot)
WITH r
LIMIT $limit
DELETE r
RETURN count(*) AS deleted
"""
    deleted = 0
    while True:
        count = read_single(
            session,
            query,
            source=SOURCE_TAG,
            snapshot=snapshot,
            limit=batch_size,
        )
        deleted += count
        if count < batch_size:
            return deleted


def delete_stale_nodes(session, label, snapshot, batch_size):
    query = f"""
MATCH (n:{label})
WHERE n._gtfs_source = $source
  AND (n._gtfs_snapshot IS NULL OR n._gtfs_snapshot <> $snapshot)
  AND NOT (n)--()
WITH n
LIMIT $limit
DELETE n
RETURN count(*) AS deleted
"""
    deleted = 0
    while True:
        count = read_single(
            session,
            query,
            source=SOURCE_TAG,
            snapshot=snapshot,
            limit=batch_size,
        )
        deleted += count
        if count < batch_size:
            return deleted


def count_stale_nodes(session, label, snapshot):
    return read_single(
        session,
        f"MATCH (n:{label}) WHERE n._gtfs_source = $source "
        "AND (n._gtfs_snapshot IS NULL OR n._gtfs_snapshot <> $snapshot) "
        "RETURN count(n)",
        source=SOURCE_TAG,
        snapshot=snapshot,
    )


def final_counts(session):
    counts = {
        "Stop": read_single(session, "MATCH (n:Stop) RETURN count(n)"),
        "Route": read_single(session, "MATCH (n:Route) RETURN count(n)"),
    }
    for relationship in RELATIONSHIP_TYPES:
        counts[relationship] = read_single(
            session,
            f"MATCH ()-[r:{relationship}]->() RETURN count(r)",
        )
    return counts


def print_stats(stats, expected, deleted, stale_nodes_left):
    print("\nVÝSLEDKY IMPORTU")
    print(
        f"Vstupné záznamy: Stop={expected['stops']:,}, "
        f"Route={expected['routes']:,}, trips={expected['trips']:,}, "
        f"route_stops skontrolovaných={expected['route_stop_rows']:,}, "
        f"stop_times={expected['stop_time_rows']:,}, "
        f"všeobecné prestupy={expected['transfers']:,}."
    )
    print(
        f"stop_times: {expected['trip_groups']:,} spojových skupín, "
        f"{expected['edge_observations']:,} po sebe idúcich dvojíc; "
        "poradie skupín aj stop_sequence bolo overené."
    )
    print(
        f"Vyhodnotené transfers: {expected['trip_specific']:,} "
        "trip-špecifických vynechaných, "
        f"{expected['prohibited']:,} zakázaných vynechaných."
    )
    for name in ("Stop", "Route", "SERVES", "NEXT_STOP", "TRANSFER"):
        counts = stats.get(
            name,
            {
                "processed": 0,
                "created": 0,
                "updated": 0,
                "unchanged": 0,
                "errors": 0,
            },
        )
        print(
            f"{name}: spracované {counts['processed']:,}, "
            f"vytvorené {counts['created']:,}, "
            f"aktualizované {counts['updated']:,}, "
            f"nezmenené {counts['unchanged']:,}, "
            f"chybné {counts['errors']:,}."
        )
    print("Odstránené zastarané vzťahy:")
    for name in RELATIONSHIP_TYPES:
        print(f"  {name}: {deleted[name]:,}")
    print(
        f"Odstránené osirelé uzly: Stop={deleted['Stop']:,}, "
        f"Route={deleted['Route']:,}; uzly s neimportovanými väzbami "
        f"ponechané: Stop={stale_nodes_left['Stop']:,}, "
        f"Route={stale_nodes_left['Route']:,}."
    )


def parse_arguments():
    parser = argparse.ArgumentParser(
        description="Importuje úplnú distribúciu GTFS PID do Neo4j."
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=DEFAULT_DATA_DIR,
        help=(
            "Priečinok jednej úplnej distribúcie GTFS; relatívna cesta sa "
            "vyhodnotí vzhľadom na priečinok skriptu."
        ),
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=1000,
        help="Počet objektov v jednej parametrizovanej UNWIND dávke.",
    )
    arguments = parser.parse_args()
    data_dir = arguments.data_dir
    if not data_dir.is_absolute():
        data_dir = SCRIPT_DIR / data_dir
    if not 1 <= arguments.batch_size <= 10000:
        parser.error("--batch-size musí byť v rozsahu 1 až 10000.")
    return data_dir.resolve(), arguments.batch_size


def parse_authentication():
    authentication = os.environ.get("NEO4J_AUTH", "neo4j/upa-local-test")
    if "/" not in authentication:
        raise ImportRunError(
            "NEO4J_AUTH musí mať tvar používateľ/heslo, napríklad "
            "neo4j/moje-lokalne-heslo."
        )
    user, password = authentication.split("/", 1)
    if not user or not password:
        raise ImportRunError("NEO4J_AUTH musí obsahovať používateľa aj heslo.")
    return user, password


def main():
    data_dir, batch_size = parse_arguments()
    snapshot = uuid.uuid4().hex

    try:
        source = prepare_input(data_dir)
    except (InputValidationError, OSError, csv.Error, ValueError) as error:
        print(f"Chyba validácie vstupov: {error}", file=sys.stderr)
        print(
            "Do databázy sa nezapisovalo a čistenie neaktuálnych dát "
            "sa nevykonalo.",
            file=sys.stderr,
        )
        return 1

    expected = {
        "stops": len(source["stops"]),
        "routes": len(source["routes"]),
        "trips": len(source["trips"]),
        "route_stop_rows": source["route_stop_rows"],
        "stop_time_rows": source["stop_times"]["rows"],
        "trip_groups": source["stop_times"]["trip_groups"],
        "edge_observations": source["stop_times"]["edge_observations"],
        "serves": len(source["stop_times"]["services"]),
        "next_stops": len(source["stop_times"]["next_stops"]),
        "transfers": len(source["transfers"]["rules"]),
        "trip_specific": source["transfers"]["trip_specific"],
        "prohibited": source["transfers"]["prohibited"],
    }
    stats = {}
    deleted = {name: 0 for name in (*RELATIONSHIP_TYPES, "Stop", "Route")}
    stale_nodes_left = {"Stop": 0, "Route": 0}
    driver = None

    try:
        uri = os.environ.get("NEO4J_URI", "bolt://127.0.0.1:7687")
        user, password = parse_authentication()
        database = os.environ.get("NEO4J_DATABASE", "neo4j")
        driver = GraphDatabase.driver(uri, auth=(user, password))
        driver.verify_connectivity()

        with driver.session(database=database) as session:
            apply_batches(
                session,
                "Stop",
                NODE_UPSERT_QUERIES["Stop"],
                source["stops"],
                batch_size,
                snapshot,
                stats,
            )
            apply_batches(
                session,
                "Route",
                NODE_UPSERT_QUERIES["Route"],
                source["routes"],
                batch_size,
                snapshot,
                stats,
            )
            apply_batches(
                session,
                "SERVES",
                RELATIONSHIP_UPSERT_QUERIES["SERVES"],
                source["stop_times"]["services"],
                batch_size,
                snapshot,
                stats,
            )
            apply_batches(
                session,
                "NEXT_STOP",
                RELATIONSHIP_UPSERT_QUERIES["NEXT_STOP"],
                source["stop_times"]["next_stops"],
                batch_size,
                snapshot,
                stats,
            )
            apply_batches(
                session,
                "TRANSFER",
                RELATIONSHIP_UPSERT_QUERIES["TRANSFER"],
                source["transfers"]["rules"],
                batch_size,
                snapshot,
                stats,
            )

            verify_snapshot(session, expected, snapshot)

            for relationship in RELATIONSHIP_TYPES:
                deleted[relationship] = delete_stale_relationships(
                    session,
                    relationship,
                    snapshot,
                    batch_size,
                )
            for label in ("Stop", "Route"):
                deleted[label] = delete_stale_nodes(
                    session,
                    label,
                    snapshot,
                    batch_size,
                )
                stale_nodes_left[label] = count_stale_nodes(
                    session,
                    label,
                    snapshot,
                )

            counts = final_counts(session)
            expected_final = {
                "Stop": expected["stops"],
                "Route": expected["routes"],
                "SERVES": expected["serves"],
                "NEXT_STOP": expected["next_stops"],
                "TRANSFER": expected["transfers"],
            }
            if counts != expected_final:
                raise ImportRunError(
                    f"Konečné počty v databáze {counts} nezodpovedajú "
                    f"validovanému vstupu {expected_final}."
                )
    except (Neo4jError, OSError, ImportRunError, ValueError) as error:
        print(f"Chyba importu: {error}", file=sys.stderr)
        print(
            "Pri chybe spracovania sa čistenie nespúšťa. Ak zlyhala už "
            "samotná dávková fáza čistenia, jej predchádzajúce dávky môžu "
            "byť dokončené; ďalší úplný import stav zosúladí.",
            file=sys.stderr,
        )
        if stats:
            print_stats(stats, expected, deleted, stale_nodes_left)
        return 1
    finally:
        if driver is not None:
            driver.close()

    print_stats(stats, expected, deleted, stale_nodes_left)
    print(
        "Konečné počty: "
        + ", ".join(f"{name}={count:,}" for name, count in counts.items())
        + "."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
