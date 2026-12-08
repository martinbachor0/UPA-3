import json
import math
import re
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, localcontext
from fractions import Fraction
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent
DATA_DIR = SCRIPT_DIR / "data"
HISTORY_PATH = DATA_DIR / "air_quality.json"
STATIONS_PATH = DATA_DIR / "air_quality_stations.json"
COMPONENT_TYPES_PATH = DATA_DIR / "componenttypes.json"
METADATA_PATH = DATA_DIR / "download_metadata.json"

UPDATED_AT_SOURCE = (
    "https://gitlab.com/operator-ict/golemio/code/modules/"
    "air-quality-stations/-/releases/v1.0.4"
)
TIMESTAMP_PATTERN = re.compile(
    r"^(?P<base>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})"
    r"(?P<fraction>\.\d+)?(?P<zone>Z|[+-]\d{2}:\d{2})$"
)
UTC_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


class AnalysisError(Exception):
    pass


def read_json(path):
    try:
        with path.open("r", encoding="utf-8") as source:
            return json.load(source)
    except UnicodeDecodeError as error:
        raise AnalysisError(
            f"Súbor {path.name} nie je platný UTF-8 JSON."
        ) from error
    except OSError as error:
        raise AnalysisError(
            f"Nepodarilo sa otvoriť {path.name}: {error}"
        ) from error
    except json.JSONDecodeError as error:
        raise AnalysisError(
            f"Súbor {path.name} neobsahuje platný JSON "
            f"(riadok {error.lineno}, stĺpec {error.colno})."
        ) from error


def type_name(value):
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, dict):
        return "object"
    if isinstance(value, list):
        return "array"
    return type(value).__name__


def collect_types(value, path, result, depth=0):
    result[path][type_name(value)] += 1
    if depth >= 4:
        return
    if isinstance(value, dict):
        for key, child in value.items():
            collect_types(child, f"{path}.{key}", result, depth + 1)
    elif isinstance(value, list):
        for child in value[:5]:
            collect_types(child, path + "[]", result, depth + 1)


def summarize_types(records, root_name, limit=100):
    observed = defaultdict(Counter)
    for record in records[:limit]:
        collect_types(record, root_name, observed)
    return observed


def parse_timestamp(value):
    if not isinstance(value, str) or not value.strip():
        return None
    match = TIMESTAMP_PATTERN.fullmatch(value.strip())
    if match is None:
        return None
    zone = match.group("zone")
    if zone == "Z":
        zone = "+00:00"
    try:
        parsed = datetime.fromisoformat(match.group("base") + zone)
    except (OverflowError, ValueError):
        return None
    whole_seconds = int(
        (parsed.astimezone(timezone.utc) - UTC_EPOCH).total_seconds()
    )
    fraction_text = (match.group("fraction") or "")[1:]
    fractional_seconds = (
        Fraction(int(fraction_text), 10 ** len(fraction_text))
        if fraction_text
        else Fraction(0, 1)
    )
    return Fraction(whole_seconds, 1) + fractional_seconds, len(fraction_text)


def numeric_value(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    converted = float(value)
    if not math.isfinite(converted):
        return None
    return converted


def interval_key(value):
    if isinstance(value, bool) or value is None:
        return None
    if not isinstance(value, (str, int, float)):
        return None
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    if not number.is_finite() or number < 0:
        return None
    return number.normalize()


def summarize_series_gaps(series_timestamps):
    gap_counts = Counter()
    gap_values = []
    long_gap_series = 0
    series_with_gaps = 0
    series_details = []

    for series_key, observations in series_timestamps.items():
        ordered = sorted(observations)
        series_gaps = [
            after - before
            for before, after in zip(ordered, ordered[1:])
            if after > before
        ]
        if series_gaps:
            series_with_gaps += 1
            gap_values.extend(series_gaps)
            gap_counts.update(series_gaps)
            local_counts = Counter(series_gaps)
            typical_gap = local_counts.most_common(1)[0][0]
            long_gaps = [
                gap
                for gap in series_gaps
                if gap > typical_gap * Fraction(3, 2)
            ]
            if long_gaps:
                long_gap_series += 1
            series_details.append(
                {
                    "key": series_key,
                    "point_count": len(ordered),
                    "gap_count": len(series_gaps),
                    "typical_gap": typical_gap,
                    "minimum_gap": min(series_gaps),
                    "maximum_gap": max(series_gaps),
                    "median_gap": statistics.median(series_gaps),
                    "long_gap_count": len(long_gaps),
                }
            )

    if not gap_counts:
        return {
            "gap_counts": gap_counts,
            "gap_values": gap_values,
            "series_with_gaps": series_with_gaps,
            "long_gap_count": 0,
            "series_with_long_gaps": 0,
            "typical_gap": None,
            "series_details": series_details,
        }

    typical_gap = gap_counts.most_common(1)[0][0]
    threshold = typical_gap * Fraction(3, 2)
    long_gap_count = sum(
        count for gap, count in gap_counts.items() if gap > threshold
    )
    return {
        "gap_counts": gap_counts,
        "gap_values": gap_values,
        "series_with_gaps": series_with_gaps,
        "long_gap_count": long_gap_count,
        "series_with_long_gaps": long_gap_series,
        "typical_gap": typical_gap,
        "series_details": series_details,
    }


def fraction_text(value):
    with localcontext() as context:
        context.prec = max(
            30,
            len(str(abs(value.numerator))) + len(str(value.denominator)) + 4,
        )
        rendered = format(
            Decimal(value.numerator) / Decimal(value.denominator),
            "f",
        )
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    return rendered


def require_download_files():
    missing = [
        path.name
        for path in (
            HISTORY_PATH,
            STATIONS_PATH,
            COMPONENT_TYPES_PATH,
            METADATA_PATH,
        )
        if not path.is_file()
    ]
    if missing:
        raise AnalysisError(
            "Chýbajú vstupné súbory: "
            + ", ".join(missing)
            + ". Najprv nastavte GOLEMIO_API_KEY a spustite "
            "python -X utf8 .\\influxdb\\download_data.py."
        )

    metadata = read_json(METADATA_PATH)
    if not isinstance(metadata, dict) or metadata.get("complete") is not True:
        raise AnalysisError(
            "Metadáta nepotvrdzujú úplné stiahnutie; analýza sa nevykoná."
        )
    return metadata


def load_inputs(metadata):
    period = metadata.get("actual_period_utc")
    if (
        not isinstance(period, dict)
        or not isinstance(period.get("from"), str)
        or not isinstance(period.get("to"), str)
        or not isinstance(metadata.get("downloaded_at_utc"), str)
        or not isinstance(metadata.get("source_endpoints"), dict)
        or not isinstance(metadata.get("history_record_count"), int)
    ):
        raise AnalysisError(
            "Metadátam sťahovania chýba obdobie, zdroj, čas alebo počet "
            "záznamov; analýza sa nevykoná."
        )

    stations = read_json(STATIONS_PATH)
    component_types = read_json(COMPONENT_TYPES_PATH)
    history = read_json(HISTORY_PATH)

    if (
        not isinstance(stations, dict)
        or stations.get("type") != "FeatureCollection"
        or not isinstance(stations.get("features"), list)
    ):
        raise AnalysisError(
            "air_quality_stations.json nemá očakávanú GeoJSON "
            "FeatureCollection štruktúru."
        )
    if not isinstance(component_types, list):
        raise AnalysisError("componenttypes.json musí obsahovať JSON pole.")
    if not isinstance(history, list):
        raise AnalysisError("air_quality.json musí obsahovať JSON pole.")
    if len(history) != metadata.get("history_record_count"):
        raise AnalysisError(
            "Počet záznamov v air_quality.json nesúhlasí s metadátami; "
            "stiahnutie sa nepovažuje za úplné."
        )
    return stations, component_types, history


def analyze_measurements(history):
    missing = Counter()
    invalid = Counter()
    values_by_component = defaultdict(list)
    station_ids = set()
    air_quality_station_ids = set()
    index_station_ids = set()
    component_types = set()
    averaging_hours = Counter()
    valid_averaging_hours = set()
    point_key_counts = Counter()
    point_value_sets = defaultdict(set)
    series_timestamps = defaultdict(set)
    index_categories = Counter()
    index_key_counts = Counter()
    index_value_sets = defaultdict(set)
    index_series_timestamps = defaultdict(set)
    timestamp_instants = {}
    timestamp_precision = Counter()
    component_entries = 0

    for record in history:
        if not isinstance(record, dict):
            invalid["history_record_not_object"] += 1
            continue

        station_id = record.get("id")
        if not isinstance(station_id, (str, int)) or not str(station_id).strip():
            missing["station_id"] += 1
            station_id = None
        else:
            station_id = str(station_id)
            station_ids.add(station_id)

        updated_at = record.get("updated_at")
        parsed_timestamp = parse_timestamp(updated_at)
        if parsed_timestamp is None:
            if updated_at is None or updated_at == "":
                missing["updated_at"] += 1
            else:
                invalid["updated_at_not_timezone_aware_iso8601"] += 1
        else:
            timestamp, precision = parsed_timestamp
            timestamp_instants.setdefault(timestamp, updated_at)
            timestamp_precision[precision] += 1

        measurement = record.get("measurement")
        if not isinstance(measurement, dict):
            missing["measurement_object"] += 1
            continue

        index_value = measurement.get("AQ_hourly_index")
        if not isinstance(index_value, str) or not index_value.strip():
            if index_value is None or index_value == "":
                missing["measurement.AQ_hourly_index"] += 1
            else:
                invalid["measurement.AQ_hourly_index_not_category"] += 1
        else:
            index_value = index_value.strip()
            index_categories[index_value] += 1
            if station_id is not None and parsed_timestamp is not None:
                timestamp = parsed_timestamp[0]
                index_key = (station_id, timestamp)
                index_key_counts[index_key] += 1
                index_value_sets[index_key].add(index_value)
                index_series_timestamps[(station_id,)].add(timestamp)
                index_station_ids.add(station_id)

        components = measurement.get("components")
        if components is None:
            missing["measurement.components"] += 1
            continue
        if not isinstance(components, list):
            invalid["measurement.components_not_array"] += 1
            continue

        for component in components:
            component_entries += 1
            if not isinstance(component, dict):
                invalid["component_not_object"] += 1
                continue

            component_type = component.get("type")
            if not isinstance(component_type, str) or not component_type.strip():
                missing["component.type"] += 1
                component_type = None
            else:
                component_type = component_type.strip()
                component_types.add(component_type)

            averaged_time = component.get("averaged_time")
            if not isinstance(averaged_time, dict):
                missing["component.averaged_time"] += 1
                averaging_hours["(chýba)"] += 1
                averaged_hours = None
                value = None
            else:
                raw_hours = averaged_time.get("averaged_hours")
                averaged_hours = interval_key(raw_hours)
                if averaged_hours is None:
                    if raw_hours is None or raw_hours == "":
                        missing["component.averaged_hours"] += 1
                        averaging_hours["(chýba)"] += 1
                    else:
                        invalid["component.averaged_hours"] += 1
                        averaging_hours["(neplatné)"] += 1
                else:
                    averaging_hours[averaged_hours] += 1
                    valid_averaging_hours.add(averaged_hours)
                value = numeric_value(averaged_time.get("value"))
                if value is None:
                    raw_value = averaged_time.get("value")
                    if raw_value is None:
                        missing["component.value"] += 1
                    else:
                        invalid["component.value_not_finite_number"] += 1
                elif component_type is not None:
                    values_by_component[component_type].append(value)

            if (
                station_id is None
                or component_type is None
                or averaged_hours is None
                or parsed_timestamp is None
                or value is None
            ):
                continue

            timestamp = parsed_timestamp[0]
            series_key = (station_id, component_type, averaged_hours)
            point_key = series_key + (timestamp,)
            point_key_counts[point_key] += 1
            point_value_sets[point_key].add(Decimal(str(value)))
            series_timestamps[series_key].add(timestamp)
            air_quality_station_ids.add(station_id)

    gap_analysis = summarize_series_gaps(series_timestamps)
    index_gap_analysis = summarize_series_gaps(index_series_timestamps)
    duplicate_points = sum(count - 1 for count in point_key_counts.values())
    duplicate_index_points = sum(count - 1 for count in index_key_counts.values())
    conflicting_points = {
        key: values
        for key, values in point_value_sets.items()
        if len(values) > 1
    }
    conflicting_index_points = {
        key: values
        for key, values in index_value_sets.items()
        if len(values) > 1
    }

    return {
        "missing": missing,
        "invalid": invalid,
        "values_by_component": values_by_component,
        "station_ids": station_ids,
        "air_quality_station_ids": air_quality_station_ids,
        "index_station_ids": index_station_ids,
        "component_types": component_types,
        "averaging_hours": averaging_hours,
        "valid_averaging_hours": valid_averaging_hours,
        "component_entries": component_entries,
        "valid_air_quality_points": sum(point_key_counts.values()),
        "unique_air_quality_points": len(point_key_counts),
        "duplicate_points": duplicate_points,
        "conflicting_points": conflicting_points,
        "air_quality_series_timestamps": series_timestamps,
        "air_quality_gap_analysis": gap_analysis,
        "index_categories": index_categories,
        "valid_index_points": sum(index_key_counts.values()),
        "unique_index_points": len(index_key_counts),
        "duplicate_index_points": duplicate_index_points,
        "conflicting_index_points": conflicting_index_points,
        "index_series_timestamps": index_series_timestamps,
        "index_gap_analysis": index_gap_analysis,
        "timestamp_instants": timestamp_instants,
        "timestamp_precision": timestamp_precision,
    }


def file_record_count(path, payload):
    if path == HISTORY_PATH or path == COMPONENT_TYPES_PATH:
        return len(payload)
    if path == STATIONS_PATH:
        return len(payload.get("features", []))
    return 1


def print_file_summary(path, payload):
    print(
        f"{path.name}: {path.stat().st_size:,} bajtov; "
        f"záznamov/prvkov: {file_record_count(path, payload):,}; "
        f"vrchný JSON typ: {type_name(payload)}"
    )


def print_structure(title, records):
    print(f"\nŠtruktúra a typy – {title} (pozorovaných prvých 100 záznamov):")
    observed = summarize_types(records, title, limit=100)
    for path in sorted(observed):
        types = ", ".join(
            f"{name} ({count:,})"
            for name, count in sorted(observed[path].items())
        )
        print(f"  {path}: {types}")


def print_sample(title, value):
    print(f"\nUkážka skutočného záznamu – {title}:")
    print(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False))


def print_component_catalog(component_types):
    print("\nKatalóg meraných látok podľa metadát:")
    if not component_types:
        print("  Katalóg neobsahuje záznamy.")
        return
    for component in component_types:
        if not isinstance(component, dict):
            print(f"  Neplatný záznam katalógu: {type_name(component)}")
            continue
        print(
            f"  {component.get('component_code', '(bez kódu)')}: "
            f"{component.get('unit', '(bez jednotky)')}; "
            f"česky={component.get('description_cs', '(bez popisu)')}; "
            f"anglicky={component.get('description_en', '(bez popisu)')}"
        )


def print_statistics(analysis):
    print("\nŠtatistiky nameraných hodnôt podľa látky:")
    values_by_component = analysis["values_by_component"]
    if not values_by_component:
        print("  Nie sú dostupné žiadne platné číselné hodnoty látok.")
    for component_type in sorted(values_by_component):
        values = values_by_component[component_type]
        print(
            f"  {component_type}: n={len(values):,}, "
            f"min={min(values):g}, max={max(values):g}, "
            f"priemer={statistics.fmean(values):g}, "
            f"medián={statistics.median(values):g}"
        )


def print_gap_summary(label, series_count, result):
    print(f"\nČasové intervaly – {label}:")
    print(
        f"  Časové rady: {series_count:,}; rady s aspoň jednou medzerou: "
        f"{result['series_with_gaps']:,}; intervalov: "
        f"{len(result['gap_values']):,}"
    )
    if not result["gap_values"]:
        print("  Nedostatočný počet bodov na výpočet intervalov.")
        return

    common = result["gap_counts"].most_common(5)
    print(
        "  Najčastejšie intervaly: "
        + ", ".join(
            f"{fraction_text(gap)} s ({count:,})" for gap, count in common
        )
    )
    print(
        f"  Minimum={fraction_text(min(result['gap_values']))} s; "
        f"maximum={fraction_text(max(result['gap_values']))} s; "
        f"medián={fraction_text(statistics.median(result['gap_values']))} s."
    )
    if result["typical_gap"] is not None:
        print(
            "  Dlhšie medzery podľa prahu 1,5 × typický interval danej série: "
            f"{sum(item['long_gap_count'] for item in result['series_details']):,} "
            f"v {result['series_with_long_gaps']:,} časových radoch."
        )

    print("  Detail jednotlivých časových radov:")
    ordered_details = sorted(
        result["series_details"],
        key=lambda item: tuple(str(part) for part in item["key"]),
    )
    for item in ordered_details:
        key = item["key"]
        if len(key) == 3:
            identity = (
                f"station_id={key[0]}, component={key[1]}, "
                f"averaged_hours={key[2]}"
            )
        else:
            identity = f"station_id={key[0]}"
        print(
            f"    {identity}: body={item['point_count']:,}, "
            f"medzery={item['gap_count']:,}, "
            f"typický={fraction_text(item['typical_gap'])} s, "
            f"min={fraction_text(item['minimum_gap'])} s, "
            f"max={fraction_text(item['maximum_gap'])} s, "
            f"medián={fraction_text(item['median_gap'])} s, "
            f"dlhšie={item['long_gap_count']:,}"
        )


def print_gaps(analysis):
    timestamps = analysis["timestamp_instants"]
    print("\nČasové značky a frekvencia:")
    if timestamps:
        earliest = min(timestamps)
        latest = max(timestamps)
        print(f"  Najstaršia (pôvodný zápis): {timestamps[earliest]}")
        print(f"  Najnovšia (pôvodný zápis): {timestamps[latest]}")
        print(f"  Počet rôznych časových okamihov: {len(timestamps):,}")
        print(
            "  Počet číslic za desatinnou bodkou: "
            f"{dict(sorted(analysis['timestamp_precision'].items()))}"
        )
    else:
        print("  Nie sú dostupné platné časové značky updated_at.")

    print_gap_summary(
        "air_quality (látky)",
        len(analysis["air_quality_series_timestamps"]),
        analysis["air_quality_gap_analysis"],
    )
    print_gap_summary(
        "air_quality_index",
        len(analysis["index_series_timestamps"]),
        analysis["index_gap_analysis"],
    )


def print_influx_proposal(analysis):
    print("\nNávrh modelu InfluxDB:")
    print("  measurement: air_quality")
    print("  tags: station_id, component, averaged_hours (reťazec)")
    print("  field: value (číselná hodnota)")
    print("  timestamp: updated_at z historického záznamu (UTC)")
    print(
        "  Kardinality tagov: "
        f"station_id={len(analysis['air_quality_station_ids']):,}, "
        f"component={len(analysis['component_types']):,}, "
        f"averaged_hours={len(analysis['valid_averaging_hours']):,}"
    )
    print(
        f"  Počet časových radov: "
        f"{len(analysis['air_quality_series_timestamps']):,}; "
        f"očakávané unikátne body: "
        f"{analysis['unique_air_quality_points']:,}."
    )
    print(
        "  Kandidátny kľúč bodu: (station_id, component, averaged_hours, "
        "updated_at); platné vstupy="
        f"{analysis['valid_air_quality_points']:,}, duplicitné výskyty="
        f"{analysis['duplicate_points']:,}, konfliktné kľúče="
        f"{len(analysis['conflicting_points']):,}."
    )
    print(
        "\n  Samostatný measurement air_quality_index:"
        "\n    tag: station_id"
        "\n    field: index (reťazec kategórie AQ_hourly_index)"
        f"\n    kardinalita station_id="
        f"{len(analysis['index_station_ids']):,}"
        f"\n    platné vstupy={analysis['valid_index_points']:,}, "
        f"duplicitné výskyty={analysis['duplicate_index_points']:,}, "
        f"konfliktné kľúče="
        f"{len(analysis['conflicting_index_points']):,}, "
        f"očakávané unikátne body={analysis['unique_index_points']:,}."
    )
    print(
        "  Aktualizácie: oficiálna poznámka k histórii uvádza, že "
        "updated_at vyjadruje čas výpočtu indexu kvality ovzdušia "
        f"({UPDATED_AT_SOURCE})."
    )


def print_query_examples():
    print("\nNávrhy časových a agregačných dotazov Flux:")
    print(
        '  from(bucket: "air_quality")\n'
        '    |> range(start: -30d)\n'
        '    |> filter(fn: (r) => r._measurement == "air_quality" and '
        'r.station_id == "<station_id>" and r.component == "NO2")'
    )
    print(
        '  from(bucket: "air_quality")\n'
        '    |> range(start: -7d)\n'
        '    |> filter(fn: (r) => r._measurement == "air_quality" and '
        'r._field == "value")\n'
        '    |> group(columns: ["station_id", "component"])\n'
        '    |> aggregateWindow(every: 1h, fn: mean, createEmpty: false)'
    )
    print(
        '  from(bucket: "air_quality")\n'
        '    |> range(start: -30d)\n'
        '    |> filter(fn: (r) => r._measurement == "air_quality_index" and '
        'r.station_id == "<station_id>" and r._field == "index")\n'
        '    |> last()'
    )


def print_conflicts(title, conflicts, timestamp_instants, index_only=False):
    print(f"\nKonfliktné merania – {title}:")
    if not conflicts:
        print("  Nenašli sa.")
        return
    print(f"  Konfliktné unikátne kľúče: {len(conflicts):,}")
    for key, values in sorted(
        conflicts.items(),
        key=lambda item: tuple(str(part) for part in item[0]),
    )[:10]:
        if index_only:
            station_id, timestamp = key
            identity = (
                f"station_id={station_id}, "
                f"updated_at={timestamp_instants.get(timestamp, '(čas neznámy)')}"
            )
        else:
            station_id, component, hours, timestamp = key
            identity = (
                f"station_id={station_id}, component={component}, "
                f"averaged_hours={hours}, "
                f"updated_at={timestamp_instants.get(timestamp, '(čas neznámy)')}"
            )
        print(f"    {identity}; hodnoty={', '.join(sorted(map(str, values)))}")
    if len(conflicts) > 10:
        print(f"  Ďalších konfliktov vynechaných z ukážky: {len(conflicts) - 10:,}")


def main():
    try:
        metadata = require_download_files()
        stations_payload, component_types_metadata, history = load_inputs(metadata)
    except AnalysisError as error:
        print(f"Analýza sa nedá vykonať: {error}", file=sys.stderr)
        return 1

    station_features = stations_payload["features"]
    print("ANALÝZA DÁT KVALITY OVZDUŠIA GOLEMIO")
    print(f"Priečinok dát: {DATA_DIR.relative_to(SCRIPT_DIR)}")
    print(
        "Obdobie v metadátach: "
        f"{metadata['actual_period_utc']['from']} až "
        f"{metadata['actual_period_utc']['to']}"
    )
    print(f"Čas stiahnutia UTC: {metadata['downloaded_at_utc']}")
    print(
        f"Zdrojové endpointy: {', '.join(metadata['source_endpoints'].values())}"
    )

    for path, payload in (
        (STATIONS_PATH, stations_payload),
        (COMPONENT_TYPES_PATH, component_types_metadata),
        (HISTORY_PATH, history),
    ):
        print_file_summary(path, payload)

    print_structure("station.features[]", station_features)
    print_structure("componenttypes[]", component_types_metadata)
    print_structure("history[]", history)
    if station_features:
        print_sample("meracie stanice", station_features[0])
    if component_types_metadata:
        print_sample("typy meraných látok", component_types_metadata[0])
    if history:
        print_sample("historické meranie", history[0])

    analysis = analyze_measurements(history)
    print("\nPočty staníc a látok:")
    print(f"  Stanice v metadátach: {len(station_features):,}")
    print(f"  Stanice s historickým meraním: {len(analysis['station_ids']):,}")
    print(f"  Typy látok v metadátach: {len(component_types_metadata):,}")
    print(f"  Typy látok v meraniach: {len(analysis['component_types']):,}")
    print_component_catalog(component_types_metadata)
    print(
        "  Kódy látok v meraniach: "
        + (
            ", ".join(sorted(analysis["component_types"]))
            if analysis["component_types"]
            else "(žiadne)"
        )
    )
    print(
        "  Frekvencie AQ_hourly_index: "
        + (
            ", ".join(
                f"{category}={count:,}"
                for category, count in sorted(
                    analysis["index_categories"].items()
                )
            )
            if analysis["index_categories"]
            else "(žiadne)"
        )
    )
    print(f"  Zložky látok vo vstupoch: {analysis['component_entries']:,}")
    print(
        "  averaged_hours (kanonické intervaly): "
        + str(
            {
                str(interval): count
                for interval, count in sorted(
                    analysis["averaging_hours"].items(),
                    key=lambda item: str(item[0]),
                )
            }
        )
    )
    print(
        "  air_quality: platné vstupy="
        f"{analysis['valid_air_quality_points']:,}; "
        f"unikátne body={analysis['unique_air_quality_points']:,}; "
        f"duplicitné výskyty={analysis['duplicate_points']:,}"
    )
    print(
        "  air_quality_index: platné vstupy="
        f"{analysis['valid_index_points']:,}; "
        f"unikátne body={analysis['unique_index_points']:,}; "
        f"duplicitné výskyty={analysis['duplicate_index_points']:,}"
    )
    print_gaps(analysis)

    print("\nChýbajúce, neplatné a duplicitné hodnoty:")
    print(f"  Chýbajúce polia: {dict(analysis['missing']) or '(žiadne)'}")
    print(f"  Neplatné hodnoty: {dict(analysis['invalid']) or '(žiadne)'}")
    print(
        "  Duplikáty air_quality podľa kľúča "
        "(station_id, component, averaged_hours, updated_at): "
        f"{analysis['duplicate_points']:,}"
    )
    print(
        "  Duplikáty air_quality_index podľa kľúča "
        "(station_id, updated_at): "
        f"{analysis['duplicate_index_points']:,}"
    )
    print_conflicts(
        "air_quality",
        analysis["conflicting_points"],
        analysis["timestamp_instants"],
    )
    print_conflicts(
        "air_quality_index",
        analysis["conflicting_index_points"],
        analysis["timestamp_instants"],
        index_only=True,
    )
    print_statistics(analysis)
    print_influx_proposal(analysis)
    print_query_examples()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
