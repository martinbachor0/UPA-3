import csv
import statistics
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent
DATA_DIR = SCRIPT_DIR / "data" / "PID_GTFS"
EXTRA_FIELDS_KEY = "__extra_fields__"
FILE_NAMES = (
    "stops.txt",
    "routes.txt",
    "route_stops.txt",
    "trips.txt",
    "transfers.txt",
    "stop_times.txt",
)


def is_missing(value):
    return value is None or not value.strip()


def infer_type(value):
    value = value.strip()
    try:
        int(value)
        return "celé číslo"
    except ValueError:
        pass
    try:
        Decimal(value)
        return "desatinné číslo"
    except InvalidOperation:
        return "text"


def iter_rows(path):
    with path.open("r", encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(
            source,
            restkey=EXTRA_FIELDS_KEY,
            restval=None,
        )
        if not reader.fieldnames:
            raise ValueError(f"Súbor {path.name} nemá hlavičku.")
        if len(reader.fieldnames) != len(set(reader.fieldnames)):
            raise ValueError(f"Súbor {path.name} má duplicitné názvy stĺpcov.")
        for row in reader:
            yield row


def analyze_file(path):
    columns = None
    records = 0
    missing = Counter()
    types = defaultdict(set)
    examples = []
    malformed_rows = 0

    with path.open("r", encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(
            source,
            restkey=EXTRA_FIELDS_KEY,
            restval=None,
        )
        columns = reader.fieldnames or []
        if not columns:
            raise ValueError(f"Súbor {path.name} nemá hlavičku.")
        if len(columns) != len(set(columns)):
            raise ValueError(f"Súbor {path.name} má duplicitné názvy stĺpcov.")

        for row in reader:
            records += 1
            if len(examples) < 2:
                examples.append({column: row.get(column) for column in columns})
            if EXTRA_FIELDS_KEY in row or any(row.get(column) is None for column in columns):
                malformed_rows += 1
            for column in columns:
                value = row.get(column)
                if is_missing(value):
                    missing[column] += 1
                else:
                    types[column].add(infer_type(value))

    return {
        "name": path.name,
        "size": path.stat().st_size,
        "records": records,
        "columns": columns,
        "missing": missing,
        "types": types,
        "examples": examples,
        "malformed_rows": malformed_rows,
    }


def print_file_analyses(analyses):
    print("ANALÝZA GTFS DÁTOVEJ SADY PRE NEO4J")
    print(f"Priečinok dát: {DATA_DIR.relative_to(SCRIPT_DIR)}")

    for analysis in analyses:
        print(f"\n{analysis['name']}")
        print(
            f"Veľkosť: {analysis['size']:,} bajtov "
            f"({analysis['size'] / 1024 / 1024:.2f} MiB)"
        )
        print(f"Záznamov: {analysis['records']:,}")
        print(f"Atribútov: {len(analysis['columns']):,}")
        print(f"Riadkov s nesúladom počtu hodnôt: {analysis['malformed_rows']:,}")
        print("Atribúty, odvodené typy a chýbajúce hodnoty:")
        for column in analysis["columns"]:
            value_types = sorted(analysis["types"][column])
            type_label = ", ".join(value_types) if value_types else "bez hodnôt"
            print(
                f"  {column}: {type_label}; "
                f"chýbajúce/prázdne: {analysis['missing'][column]:,}"
            )
        print("Ukážky:")
        for example in analysis["examples"]:
            print(f"  {example}")


def load_stops():
    stop_ids = set()
    location_types = Counter()
    parent_children = Counter()
    asw_groups = Counter()
    parent_values = set()
    asw_values = set()
    missing_parent = 0
    missing_asw = 0
    duplicate_ids = 0

    for row in iter_rows(DATA_DIR / "stops.txt"):
        stop_id = row.get("stop_id")
        if is_missing(stop_id):
            continue
        if stop_id in stop_ids:
            duplicate_ids += 1
        stop_ids.add(stop_id)

        location_type = row.get("location_type")
        location_types["(chýba)" if is_missing(location_type) else location_type] += 1

        parent = row.get("parent_station")
        if is_missing(parent):
            missing_parent += 1
        else:
            parent_values.add(parent)
            parent_children[parent] += 1

        asw_node_id = row.get("asw_node_id")
        if is_missing(asw_node_id):
            missing_asw += 1
        else:
            asw_values.add(asw_node_id)
            asw_groups[asw_node_id] += 1

    return {
        "ids": stop_ids,
        "location_types": location_types,
        "parent_children": parent_children,
        "asw_groups": asw_groups,
        "parent_values": parent_values,
        "asw_values": asw_values,
        "missing_parent": missing_parent,
        "missing_asw": missing_asw,
        "duplicates": duplicate_ids,
    }


def load_routes():
    route_ids = set()
    route_types = Counter()
    duplicate_ids = 0
    for row in iter_rows(DATA_DIR / "routes.txt"):
        route_id = row.get("route_id")
        if is_missing(route_id):
            continue
        if route_id in route_ids:
            duplicate_ids += 1
        route_ids.add(route_id)
        route_type = row.get("route_type")
        route_types["(chýba)" if is_missing(route_type) else route_type] += 1
    return {
        "ids": route_ids,
        "types": route_types,
        "duplicates": duplicate_ids,
    }


def load_trips():
    trips = {}
    duplicate_ids = 0
    for row in iter_rows(DATA_DIR / "trips.txt"):
        trip_id = row.get("trip_id")
        if is_missing(trip_id):
            continue
        if trip_id in trips:
            duplicate_ids += 1
            continue
        trips[trip_id] = (
            row.get("route_id"),
            row.get("direction_id"),
        )
    return {
        "by_id": trips,
        "duplicates": duplicate_ids,
    }


def load_route_stops(stop_ids, route_ids):
    grouped = defaultdict(list)
    direction_counts = Counter()
    route_counts = Counter()
    route_reference_errors = 0
    stop_reference_errors = 0
    invalid_sequences = 0
    duplicate_rows = 0
    valid_has_stop_rows = 0
    sequence_counts = Counter()
    seen_rows = set()

    for row in iter_rows(DATA_DIR / "route_stops.txt"):
        route_id = row.get("route_id")
        direction_id = row.get("direction_id")
        stop_id = row.get("stop_id")
        sequence = row.get("stop_sequence")
        direction_counts["(chýba)" if is_missing(direction_id) else direction_id] += 1
        route_counts["(chýba)" if is_missing(route_id) else route_id] += 1

        if route_id not in route_ids:
            route_reference_errors += 1
        if stop_id not in stop_ids:
            stop_reference_errors += 1

        try:
            sequence_number = int(sequence)
        except (TypeError, ValueError):
            invalid_sequences += 1
            continue
        sequence_counts[sequence_number] += 1

        if (
            is_missing(route_id)
            or is_missing(direction_id)
            or is_missing(stop_id)
            or route_id not in route_ids
            or stop_id not in stop_ids
        ):
            continue
        valid_has_stop_rows += 1
        row_key = (route_id, direction_id, sequence_number, stop_id)
        if row_key in seen_rows:
            duplicate_rows += 1
        seen_rows.add(row_key)
        grouped[(route_id, direction_id)].append((sequence_number, stop_id))

    edges = set()
    adjacent_occurrences = 0
    duplicate_sequence_groups = 0
    non_contiguous_groups = 0
    group_sizes = []
    largest_groups = []

    for group_key, stops in grouped.items():
        stops.sort()
        group_sizes.append(len(stops))
        sequences = [sequence for sequence, _ in stops]
        if len(sequences) != len(set(sequences)):
            duplicate_sequence_groups += 1
        if sequences and sequences != list(range(sequences[0], sequences[-1] + 1)):
            non_contiguous_groups += 1
        largest_groups.append((group_key, len(stops)))
        for index in range(len(stops) - 1):
            from_stop = stops[index][1]
            to_stop = stops[index + 1][1]
            edges.add((group_key[0], group_key[1], from_stop, to_stop))
            adjacent_occurrences += 1

    largest_groups.sort(key=lambda item: (-item[1], item[0]))
    return {
        "groups": grouped,
        "edges": edges,
        "rows": sum(route_counts.values()),
        "direction_counts": direction_counts,
        "route_counts": route_counts,
        "sequence_counts": sequence_counts,
        "route_reference_errors": route_reference_errors,
        "stop_reference_errors": stop_reference_errors,
        "valid_has_stop_rows": valid_has_stop_rows,
        "invalid_sequences": invalid_sequences,
        "duplicate_rows": duplicate_rows,
        "duplicate_sequence_groups": duplicate_sequence_groups,
        "non_contiguous_groups": non_contiguous_groups,
        "group_sizes": group_sizes,
        "largest_groups": largest_groups[:10],
        "adjacent_occurrences": adjacent_occurrences,
    }


def analyze_transfers(stop_ids, trips):
    transfer_types = Counter()
    general = 0
    trip_specific = 0
    both_trip_ids = 0
    from_trip_only = 0
    to_trip_only = 0
    invalid_stop_references = 0
    invalid_trip_references = 0
    valid_rows = 0
    signatures = set()
    duplicate_rows = 0
    seen = set()

    for row in iter_rows(DATA_DIR / "transfers.txt"):
        transfer_type = row.get("transfer_type")
        transfer_types["(chýba)" if is_missing(transfer_type) else transfer_type] += 1

        from_stop = row.get("from_stop_id")
        to_stop = row.get("to_stop_id")
        from_trip = row.get("from_trip_id")
        to_trip = row.get("to_trip_id")
        if from_stop not in stop_ids or to_stop not in stop_ids:
            invalid_stop_references += 1
        else:
            valid_rows += 1

        if not is_missing(from_trip) and from_trip not in trips:
            invalid_trip_references += 1
        if not is_missing(to_trip) and to_trip not in trips:
            invalid_trip_references += 1

        has_from_trip = not is_missing(from_trip)
        has_to_trip = not is_missing(to_trip)
        if has_from_trip or has_to_trip:
            trip_specific += 1
            if has_from_trip and has_to_trip:
                both_trip_ids += 1
            elif has_from_trip:
                from_trip_only += 1
            else:
                to_trip_only += 1
        else:
            general += 1

        signature = (
            from_stop,
            to_stop,
            transfer_type,
            row.get("min_transfer_time"),
            from_trip,
            to_trip,
            row.get("max_waiting_time"),
        )
        if signature in seen:
            duplicate_rows += 1
        seen.add(signature)
        if from_stop in stop_ids and to_stop in stop_ids:
            signatures.add(signature)

    return {
        "types": transfer_types,
        "general": general,
        "trip_specific": trip_specific,
        "both_trip_ids": both_trip_ids,
        "from_trip_only": from_trip_only,
        "to_trip_only": to_trip_only,
        "invalid_stop_references": invalid_stop_references,
        "invalid_trip_references": invalid_trip_references,
        "valid_rows": valid_rows,
        "unique_valid_transfers": len(signatures),
        "duplicate_rows": duplicate_rows,
    }


def analyze_stop_times(stop_ids, trips, route_edges):
    actual_edges = set()
    row_count = 0
    adjacent_occurrences = 0
    trip_groups = 0
    invalid_stop_references = 0
    invalid_trip_references = 0
    repeated_trip_groups = 0
    non_increasing_sequences = 0
    completed_trips = set()
    current_trip = None
    previous_stop = None
    previous_sequence = None
    ordering_valid = True

    for row in iter_rows(DATA_DIR / "stop_times.txt"):
        row_count += 1
        trip_id = row.get("trip_id")
        stop_id = row.get("stop_id")
        try:
            sequence = int(row.get("stop_sequence"))
        except (TypeError, ValueError):
            sequence = None
            ordering_valid = False

        if stop_id not in stop_ids:
            invalid_stop_references += 1
        trip_info = trips.get(trip_id)
        if trip_info is None:
            invalid_trip_references += 1

        if trip_id != current_trip:
            if current_trip is not None:
                completed_trips.add(current_trip)
            if trip_id in completed_trips:
                repeated_trip_groups += 1
                ordering_valid = False
            current_trip = trip_id
            previous_stop = None
            previous_sequence = None
            trip_groups += 1

        if (
            sequence is not None
            and previous_sequence is not None
            and sequence <= previous_sequence
        ):
            non_increasing_sequences += 1
            ordering_valid = False

        if previous_stop is not None:
            adjacent_occurrences += 1
            if (
                trip_info is not None
                and previous_stop in stop_ids
                and stop_id in stop_ids
            ):
                edge = (trip_info[0], trip_info[1], previous_stop, stop_id)
                actual_edges.add(edge)

        previous_stop = stop_id
        previous_sequence = sequence

    if current_trip is not None:
        completed_trips.add(current_trip)

    if ordering_valid:
        matching = route_edges & actual_edges
        route_only = route_edges - actual_edges
        actual_only = actual_edges - route_edges
    else:
        matching = set()
        route_only = set()
        actual_only = set()

    return {
        "rows": row_count,
        "trip_groups": trip_groups,
        "adjacent_occurrences": adjacent_occurrences,
        "unique_edges": actual_edges,
        "invalid_stop_references": invalid_stop_references,
        "invalid_trip_references": invalid_trip_references,
        "repeated_trip_groups": repeated_trip_groups,
        "non_increasing_sequences": non_increasing_sequences,
        "ordering_valid": ordering_valid,
        "matching_edges": matching,
        "route_only_edges": route_only,
        "actual_only_edges": actual_only,
    }


def print_counter(title, counts):
    print(title)
    for value, count in sorted(counts.items(), key=lambda item: item[0]):
        print(f"  {value}: {count:,}")


def print_group_analysis(title, groups, missing_count, value_label):
    sizes = list(groups.values())
    print(f"{title}:")
    print(f"  Vyplnené záznamy: {sum(sizes):,}")
    print(f"  Chýbajúce záznamy: {missing_count:,}")
    print(f"  Počet rôznych {value_label}: {len(groups):,}")
    if not sizes:
        return
    print(
        f"  Záznamov v skupine: minimum {min(sizes):,}, "
        f"maximum {max(sizes):,}, priemer {statistics.mean(sizes):.2f}, "
        f"medián {statistics.median(sizes):.2f}"
    )
    print(
        f"  Skupín s viac než jedným záznamom: "
        f"{sum(size > 1 for size in sizes):,}"
    )
    print("  Desať najväčších skupín:")
    for value, count in sorted(groups.items(), key=lambda item: (-item[1], item[0]))[:10]:
        print(f"    {value}: {count:,}")


def print_relationship_integrity(stops, routes, trips, route_stops, transfers, stop_times):
    print("\nJEDINEČNOSŤ IDENTIFIKÁTOROV A REFERENČNÁ INTEGRITA")
    print(
        f"- stops.stop_id: {len(stops['ids']):,} jedinečných; "
        f"{stops['duplicates']:,} duplicitných riadkov."
    )
    print(
        f"- routes.route_id: {len(routes['ids']):,} jedinečných; "
        f"{routes['duplicates']:,} duplicitných riadkov."
    )
    print(
        f"- trips.trip_id: {len(trips['by_id']):,} jedinečných; "
        f"{trips['duplicates']:,} duplicitných riadkov."
    )
    trips_route_errors = sum(
        1 for route_id, _ in trips["by_id"].values() if route_id not in routes["ids"]
    )
    print(f"- trips.route_id bez zodpovedajúcej routes.route_id: {trips_route_errors:,}")
    print(
        f"- route_stops.route_id bez routes.route_id: "
        f"{route_stops['route_reference_errors']:,}; "
        f"route_stops.stop_id bez stops.stop_id: "
        f"{route_stops['stop_reference_errors']:,}."
    )
    print(
        f"- stop_times.trip_id bez trips.trip_id: "
        f"{stop_times['invalid_trip_references']:,}; "
        f"stop_times.stop_id bez stops.stop_id: "
        f"{stop_times['invalid_stop_references']:,}."
    )
    print(
        f"- transfers s neznámou from/to zastávkou: "
        f"{transfers['invalid_stop_references']:,}; "
        f"neznáme referencie trip ID: {transfers['invalid_trip_references']:,}."
    )

    invalid_parents = sum(
        count
        for parent, count in stops["parent_children"].items()
        if parent not in stops["ids"]
    )
    print(
        f"- stops.parent_station odkazujúce na neznámy stop_id: "
        f"{invalid_parents:,}."
    )


def print_stops_analysis(stops):
    print("\nZASTÁVKY A ICH ZOSKUPOVANIE")
    print_counter("Rozdelenie podľa location_type:", stops["location_types"])
    print_group_analysis(
        "parent_station",
        stops["parent_children"],
        stops["missing_parent"],
        "parent_station",
    )
    print_group_analysis(
        "asw_node_id",
        stops["asw_groups"],
        stops["missing_asw"],
        "asw_node_id",
    )
    shared_parents = sum(count > 1 for count in stops["parent_children"].values())
    shared_asw_nodes = sum(count > 1 for count in stops["asw_groups"].values())
    print(
        "Posúdenie: parent_station je vhodné použiť na explicitné "
        "hierarchické zoskupenie tam, kde je vyplnené. asw_node_id možno "
        "zachovať ako externý identifikátor/skupinový atribút; pred jeho "
        "použitím ako uzla treba overiť význam číselníka."
    )
    print(
        f"Skupín s viacerými zastávkami: parent_station={shared_parents:,}, "
        f"asw_node_id={shared_asw_nodes:,}."
    )


def print_route_analysis(routes, route_stops):
    print("\nLINKY A ROUTE_STOPS")
    print_counter("Rozdelenie liniek podľa route_type:", routes["types"])
    print(f"Riadkov route_stops: {route_stops['rows']:,}")
    route_sizes = list(route_stops["route_counts"].values())
    print(f"Rôznych route_id v route_stops: {len(route_sizes):,}")
    if route_sizes:
        print(
            f"Zastávok na linku: minimum {min(route_sizes):,}, "
            f"maximum {max(route_sizes):,}, priemer {statistics.mean(route_sizes):.2f}, "
            f"medián {statistics.median(route_sizes):.2f}."
        )
        print("Desať liniek s najviac riadkami:")
        for route_id, count in sorted(
            route_stops["route_counts"].items(),
            key=lambda item: (-item[1], item[0]),
        )[:10]:
            print(f"  {route_id}: {count:,}")
    print(f"Rôznych dvojíc route_id/direction_id: {len(route_stops['groups']):,}")
    print_counter("Počet riadkov podľa direction_id:", route_stops["direction_counts"])
    if route_stops["sequence_counts"]:
        sequence_values = route_stops["sequence_counts"]
        print(
            f"stop_sequence: {len(sequence_values):,} rôznych pozícií "
            f"v rozsahu {min(sequence_values):,} až {max(sequence_values):,}."
        )
        print_counter("Počet výskytov jednotlivých stop_sequence:", sequence_values)
    if route_stops["group_sizes"]:
        sizes = route_stops["group_sizes"]
        print(
            f"Zastávok na dvojicu linka/smer: minimum {min(sizes):,}, "
            f"maximum {max(sizes):,}, priemer {statistics.mean(sizes):.2f}, "
            f"medián {statistics.median(sizes):.2f}."
        )
    print(
        f"Duplicitné riadky: {route_stops['duplicate_rows']:,}; "
        f"dvojice s duplicitným stop_sequence: "
        f"{route_stops['duplicate_sequence_groups']:,}; "
        f"dvojice s medzerami v stop_sequence: "
        f"{route_stops['non_contiguous_groups']:,}; "
        f"nečíselné stop_sequence: {route_stops['invalid_sequences']:,}."
    )
    print("Desať najdlhších dvojíc route_id/direction_id:")
    for (route_id, direction_id), count in route_stops["largest_groups"]:
        print(f"  {route_id}, smer {direction_id}: {count:,} zastávok")
    print(
        f"Potenciálne orientované NEXT_STOP vzťahy: "
        f"{route_stops['adjacent_occurrences']:,} susedných výskytov, "
        f"{len(route_stops['edges']):,} jedinečných "
        "(route_id, direction_id, from_stop, to_stop)."
    )


def print_transfers_analysis(transfers):
    print("\nPRESTUPY")
    print(f"Riadkov transfers: {sum(transfers['types'].values()):,}")
    print_counter("Rozdelenie podľa transfer_type:", transfers["types"])
    print(
        f"Všeobecné prestupy bez trip ID: {transfers['general']:,}; "
        f"prestupy s aspoň jedným trip ID: {transfers['trip_specific']:,} "
        f"(obe trip ID: {transfers['both_trip_ids']:,}, "
        f"iba from_trip_id: {transfers['from_trip_only']:,}, "
        f"iba to_trip_id: {transfers['to_trip_only']:,})."
    )
    print(
        f"Platné jedinečné prestupové záznamy: "
        f"{transfers['unique_valid_transfers']:,}; "
        f"duplicitné riadky podľa všetkých polí: "
        f"{transfers['duplicate_rows']:,}."
    )


def print_stop_times_comparison(route_stops, stop_times):
    print("\nSTOP_TIMES A POROVNANIE NEXT_STOP")
    print(
        "stop_times sa spracúva po riadkoch vo viacerých priechodoch; "
        "celý súbor sa nenačítava do pamäte. Pri porovnaní sa uchováva "
        "identita dokončených spojov a množina rôznych susedných hrán."
    )
    print(f"Riadkov stop_times: {stop_times['rows']:,}")
    print(f"Skupín spojov podľa súvislých trip_id: {stop_times['trip_groups']:,}")
    print(
        f"Susedných zastávok naprieč spojmi: "
        f"{stop_times['adjacent_occurrences']:,}; "
        f"jedinečných orientovaných hrán s route/smer: "
        f"{len(stop_times['unique_edges']):,}."
    )
    print(
        f"Vrátenie trip_id po jeho ukončenej skupine: "
        f"{stop_times['repeated_trip_groups']:,}; "
        f"neprísne rastúce stop_sequence v rámci spoja: "
        f"{stop_times['non_increasing_sequences']:,}."
    )
    if not stop_times["ordering_valid"]:
        print(
            "Porovnanie množín hrán nebolo vykonané: stop_times nie je "
            "v usporiadaní vhodnom na jednoprchodové zoskupovanie."
        )
        return

    total_route_edges = len(route_stops["edges"])
    total_actual_edges = len(stop_times["unique_edges"])
    matched = len(stop_times["matching_edges"])
    route_only = len(stop_times["route_only_edges"])
    actual_only = len(stop_times["actual_only_edges"])
    print(
        f"Presná zhoda route_stops a stop_times: {matched:,} hrán; "
        f"iba v route_stops: {route_only:,}; iba v stop_times: {actual_only:,}."
    )
    if total_route_edges:
        print(
            f"Pokrytie hrán route_stops podľa stop_times: "
            f"{matched / total_route_edges:.2%}."
        )
    if total_actual_edges:
        print(
            f"Pokrytie jedinečných hrán stop_times podľa route_stops: "
            f"{matched / total_actual_edges:.2%}."
        )
    print(
        "route_stops umožňuje vytvoriť zjednodušenú topológiu poradia "
        "zastávok podľa linky a smeru bez ukladania spojov a časov. "
        "stop_times navyše zachytáva konkrétne obslúžené dvojice zastávok "
        "na spojoch; obsahuje aj časy, nástup/výstup, headsign a ďalšie "
        "atribúty jazdy. Preto route_stops nie je náhradou cestovného "
        "poriadku ani dôkazom, že každá susednosť nastane na každom spoji."
    )


def print_graph_recommendation(stops, routes, route_stops, transfers):
    parent_links = sum(
        count
        for parent, count in stops["parent_children"].items()
        if parent in stops["ids"]
    )
    node_count = len(stops["ids"]) + len(routes["ids"])
    relationship_counts = {
        "HAS_STOP": route_stops["valid_has_stop_rows"],
        "NEXT_STOP": len(route_stops["edges"]),
        "TRANSFER": transfers["unique_valid_transfers"],
        "PARENT_STATION": parent_links,
    }
    relationship_count = sum(relationship_counts.values())

    print("\nODPORÚČANÝ JEDNODUCHÝ GRAFOVÝ MODEL")
    print("- Uzol Stop s unikátnym stop_id; ponechať názov, polohu, location_type, parent_station a asw_node_id ako vlastnosti.")
    print("- Uzol Route s unikátnym route_id a vlastnosťami linky z routes.txt.")
    print(
        "- (Route)-[:HAS_STOP {direction_id, stop_sequence}]->(Stop) "
        "z route_stops.txt."
    )
    print(
        "- (Stop)-[:NEXT_STOP {route_id, direction_id}]->(Stop) "
        "pre jedinečné orientované susednosti route_stops."
    )
    print(
        "- (Stop)-[:PARENT_STATION]->(Stop) pre platné parent_station; "
        "nepovažovať zdieľané asw_node_id automaticky za parent."
    )
    print(
        "- (Stop)-[:TRANSFER {transfer_type, min_transfer_time, "
        "max_waiting_time, from_trip_id, to_trip_id}]->(Stop); prázdne "
        "trip ID znamenajú všeobecný prestup, vyplnené ID obmedzujú ho "
        "na konkrétny spoj."
    )
    print(
        "Odporúčané identifikátory vzťahov pre MERGE: HAS_STOP = "
        "(route_id, direction_id, stop_sequence); NEXT_STOP = "
        "(route_id, direction_id, from_stop_id, to_stop_id); TRANSFER = "
        "zložený kľúč zo všetkých polí transfers.txt."
    )
    print(
        f"Odhad uzlov bez Trip/StopTime: {node_count:,} "
        f"({len(stops['ids']):,} Stop + {len(routes['ids']):,} Route)."
    )
    print("Odhad vzťahov pri zahrnutí platných zdrojových záznamov:")
    for relationship, count in relationship_counts.items():
        print(f"  {relationship}: {count:,}")
    print(f"  Spolu: {relationship_count:,}")
    print(
        "Odhad používa po jednom HAS_STOP na route_stops riadok, po jednom "
        "NEXT_STOP na jedinečnú route/smer susednosť a po jednom TRANSFER "
        "na jedinečný platný prestupový záznam. Graf zámerne neobsahuje "
        "uzly Trip ani StopTime, takže neuchováva kompletný cestovný poriadok."
    )

    print("\nPRAKTICKÉ CYPHER DOTAZY")
    print(
        """MATCH (r:Route {route_id: $route_id})-[s:HAS_STOP]->(st:Stop)
WHERE s.direction_id = $direction_id
RETURN st.stop_id, st.stop_name, s.stop_sequence
ORDER BY s.stop_sequence;"""
    )
    print(
        """MATCH p=(a:Stop {stop_id: $start_stop_id})-[:NEXT_STOP*1..10]->(b:Stop)
WHERE all(rel IN relationships(p)
          WHERE rel.route_id = $route_id
            AND rel.direction_id = $direction_id)
RETURN [n IN nodes(p) | n.stop_id] AS stops;"""
    )
    print(
        """MATCH (a:Stop {stop_id: $from_stop_id})-[t:TRANSFER]->(b:Stop)
WHERE t.from_trip_id IS NULL AND t.to_trip_id IS NULL
RETURN b.stop_id, t.transfer_type, t.min_transfer_time;"""
    )
    print(
        """MATCH (child:Stop)-[:PARENT_STATION]->(parent:Stop)
WHERE parent.stop_id = $parent_stop_id
RETURN child.stop_id, child.stop_name;"""
    )


def main():
    missing_files = [
        name for name in FILE_NAMES if not (DATA_DIR / name).is_file()
    ]
    if missing_files:
        raise FileNotFoundError(
            "V priečinku dát chýbajú súbory: " + ", ".join(missing_files)
        )

    analyses = [analyze_file(DATA_DIR / name) for name in FILE_NAMES]
    print_file_analyses(analyses)

    stops = load_stops()
    routes = load_routes()
    trips = load_trips()
    route_stops = load_route_stops(stops["ids"], routes["ids"])
    transfers = analyze_transfers(stops["ids"], trips["by_id"])
    stop_times = analyze_stop_times(
        stops["ids"],
        trips["by_id"],
        route_stops["edges"],
    )

    print_relationship_integrity(
        stops,
        routes,
        trips,
        route_stops,
        transfers,
        stop_times,
    )
    print_stops_analysis(stops)
    print_route_analysis(routes, route_stops)
    print_transfers_analysis(transfers)
    print_stop_times_comparison(route_stops, stop_times)
    print_graph_recommendation(stops, routes, route_stops, transfers)


if __name__ == "__main__":
    main()
