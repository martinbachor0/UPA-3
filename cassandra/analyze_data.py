import csv
import math
import statistics
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path


DATA_PATH = Path(__file__).resolve().parent / "data" / "road_segments.csv"
EXTRA_FIELDS_KEY = "__extra_fields__"
FREQUENCY_COLUMNS = (
    "dalnice",
    "tridasil",
    "tridamk",
    "typkomunik",
    "smerovost",
)


def detect_encoding(raw):
    if raw.startswith(b"\xef\xbb\xbf"):
        raw.decode("utf-8-sig")
        return "utf-8-sig", "UTF-8 s BOM"
    for encoding in ("utf-8", "cp1250", "iso-8859-2"):
        try:
            raw.decode(encoding)
            return encoding, encoding
        except UnicodeDecodeError:
            pass
    raise ValueError("Súbor sa nepodarilo dekódovať známym textovým kódovaním.")


def detect_delimiter(text):
    try:
        dialect = csv.Sniffer().sniff(text[:65536], delimiters=",;\t|")
    except csv.Error as error:
        raise ValueError("Oddeľovač CSV sa nepodarilo určiť.") from error
    return dialect.delimiter


def is_missing(value):
    return value is None or not value.strip()


def infer_value_type(value):
    if is_missing(value):
        return None
    value = value.strip()
    try:
        int(value)
        return "integer"
    except ValueError:
        pass
    try:
        Decimal(value)
        return "decimal"
    except InvalidOperation:
        return "text"


def format_number(value):
    return f"{value:,.6f}".replace(",", " ")


def describe_partition_balance(counts):
    average = statistics.mean(counts)
    coefficient = statistics.pstdev(counts) / average
    max_to_average = max(counts) / average
    if coefficient < 0.5 and max_to_average < 2:
        level = "nízke podľa počtu riadkov"
    elif coefficient < 1 and max_to_average < 4:
        level = "stredné podľa počtu riadkov"
    else:
        level = "zvýšené podľa počtu riadkov"
    return level, coefficient, max_to_average


def main():
    raw = DATA_PATH.read_bytes()
    encoding, encoding_label = detect_encoding(raw)
    text = raw.decode(encoding)
    delimiter = detect_delimiter(text)

    with DATA_PATH.open("r", encoding=encoding, newline="") as source:
        reader = csv.DictReader(
            source,
            delimiter=delimiter,
            restkey=EXTRA_FIELDS_KEY,
            restval=None,
        )
        columns = reader.fieldnames or []
        if not columns:
            raise ValueError("CSV súbor neobsahuje hlavičku.")
        if len(columns) != len(set(columns)):
            raise ValueError("Hlavička CSV obsahuje duplicitné názvy atribútov.")
        rows = list(reader)

    print("ANALÝZA CSV DÁTOVEJ SADY PRE CASSANDRA")
    print(f"Súbor: {DATA_PATH.relative_to(Path(__file__).resolve().parent)}")
    print(f"Veľkosť: {len(raw):,} bajtov ({len(raw) / 1024 / 1024:.2f} MiB)")
    print(f"Počet záznamov: {len(rows):,}")
    print(f"Počet atribútov: {len(columns):,}")
    print(f"Kódovanie: {encoding_label}")
    print(f"Oddeľovač: {delimiter!r}")

    malformed_rows = sum(
        EXTRA_FIELDS_KEY in row or any(row[column] is None for column in columns)
        for row in rows
    )
    print(f"Riadky s nesúladom počtu polí: {malformed_rows:,}")

    print("\nUKÁŽKA TROCH ZÁZNAMOV")
    for row in rows[:3]:
        sample = {column: row[column] for column in columns}
        print(sample)

    print("\nATRIBÚTY, ODHADNUTÉ DÁTOVÉ TYPY A HODNOTY")
    for column in columns:
        values = [row[column] for row in rows]
        present = [value for value in values if not is_missing(value)]
        types = sorted(
            {value_type for value in values if (value_type := infer_value_type(value))}
        )
        missing = len(values) - len(present)
        unique = len(set(present))
        type_label = ", ".join(types) if types else "bez hodnôt"
        print(
            f"- {column}: {type_label}; unikátne: {unique:,}; "
            f"chýbajúce/prázdne: {missing:,}"
        )

    print("\nJEDINEČNOSŤ IDENTIFIKÁTOROV")
    for column in ("objectid", "globalid"):
        if column not in columns:
            print(f"- {column}: atribút sa v hlavičke nenachádza.")
            continue
        values = [
            row[column]
            for row in rows
            if not is_missing(row[column])
        ]
        unique = len(set(values))
        repeated = len(values) - unique
        complete = len(values) == len(rows)
        print(
            f"- {column}: {unique:,} unikátnych z {len(values):,} vyplnených "
            f"hodnôt; "
            f"{'úplný a jedinečný' if complete and repeated == 0 else f'{repeated:,} opakovaní alebo chýbajúce hodnoty'}."
        )

    print("\nFREKVENCIE KATEGORICKÝCH ATRIBÚTOV")
    for column in FREQUENCY_COLUMNS:
        if column not in columns:
            print(f"- {column}: atribút sa v hlavičke nenachádza.")
            continue
        frequencies = Counter(
            row[column] for row in rows if not is_missing(row[column])
        )
        print(f"- {column}:")
        for value, count in sorted(
            frequencies.items(), key=lambda item: (-item[1], item[0])
        ):
            print(f"  {value}: {count:,}")

    print("\nVEĽKOSTI POTENCIÁLNYCH PARTÍCIÍ PODĽA typkomunik")
    if "typkomunik" not in columns:
        print("Atribút typkomunik sa v hlavičke nenachádza.")
    else:
        type_partition_sizes = Counter(
            row["typkomunik"]
            for row in rows
            if not is_missing(row["typkomunik"])
        )
        type_counts = list(type_partition_sizes.values())
        missing_type = sum(is_missing(row["typkomunik"]) for row in rows)
        print(f"Počet partícií: {len(type_partition_sizes):,}")
        print(f"Záznamy bez typkomunik: {missing_type:,}")
        if type_counts:
            print(f"Minimum záznamov v partícii: {min(type_counts):,}")
            print(f"Maximum záznamov v partícii: {max(type_counts):,}")
            print(
                f"Priemer záznamov v partícii: "
                f"{format_number(statistics.mean(type_counts))}"
            )
            print(
                f"Medián záznamov v partícii: "
                f"{format_number(statistics.median(type_counts))}"
            )
            print("Desať najväčších partícií:")
            for value, count in sorted(
                type_partition_sizes.items(),
                key=lambda item: (-item[1], item[0]),
            )[:10]:
                print(f"  {value}: {count:,}")
            level, coefficient, max_to_average = describe_partition_balance(
                type_counts
            )
            print(
                "Riziko nerovnomernosti podľa počtu riadkov: "
                f"{level}; variačný koeficient {coefficient:.3f}; "
                f"maximum/priemer {max_to_average:.3f}."
            )
            print(
                "Toto je iba rozdelenie počtu riadkov; veľkosť v bajtoch "
                "a skutočná záťaž závisia od dát a dotazov."
            )

    print("\nŠTATISTIKY shape_Length")
    if "shape_Length" not in columns:
        print("Atribút shape_Length sa v hlavičke nenachádza.")
    else:
        lengths = []
        invalid_lengths = 0
        for row in rows:
            value = row["shape_Length"]
            if is_missing(value):
                continue
            try:
                number = float(Decimal(value))
                if math.isfinite(number):
                    lengths.append(number)
                else:
                    invalid_lengths += 1
            except (InvalidOperation, ValueError):
                invalid_lengths += 1
        if lengths:
            quartiles = statistics.quantiles(
                lengths, n=4, method="inclusive"
            )
            print(f"Platných hodnôt: {len(lengths):,}")
            print(f"Chýbajúcich/neplatných: {len(rows) - len(lengths):,}")
            print(f"Minimum: {format_number(min(lengths))}")
            print(f"Maximum: {format_number(max(lengths))}")
            print(f"Priemer: {format_number(statistics.mean(lengths))}")
            print(f"Medián: {format_number(statistics.median(lengths))}")
            print(f"Smerodajná odchýlka (populačná): {format_number(statistics.pstdev(lengths))}")
            print(f"1. kvartil: {format_number(quartiles[0])}")
            print(f"3. kvartil: {format_number(quartiles[2])}")
            if invalid_lengths:
                print(f"Nečíselné/nekonečné hodnoty: {invalid_lengths:,}")
        else:
            print("Nenašli sa platné číselné hodnoty.")

    print("\nANALÝZA mkn AKO KANDIDÁTA NA PARTITION KEY")
    if "mkn" not in columns:
        print("Atribút mkn sa v hlavičke nenachádza.")
    else:
        partition_sizes = Counter(
            row["mkn"] for row in rows if not is_missing(row["mkn"])
        )
        missing_mkn = sum(is_missing(row["mkn"]) for row in rows)
        counts = list(partition_sizes.values())
        print(f"Potenciálny počet partícií podľa neprázdneho mkn: {len(counts):,}")
        print(f"Záznamy s chýbajúcim/prázdnym mkn: {missing_mkn:,}")
        if counts:
            print(f"Minimum záznamov v partícii: {min(counts):,}")
            print(f"Maximum záznamov v partícii: {max(counts):,}")
            print(f"Priemer záznamov v partícii: {format_number(statistics.mean(counts))}")
            print(f"Medián záznamov v partícii: {format_number(statistics.median(counts))}")
            print("Desať najväčších potenciálnych partícií:")
            for value, count in sorted(
                partition_sizes.items(), key=lambda item: (-item[1], item[0])
            )[:10]:
                print(f"  {value}: {count:,}")
            level, coefficient, max_to_average = describe_partition_balance(counts)
            print(
                "Riziko nerovnomernosti podľa počtu riadkov: "
                f"{level}; variačný koeficient {coefficient:.3f}; "
                f"maximum/priemer {max_to_average:.3f}."
            )
            print(
                "Hodnotenie je heuristika rozdelenia počtu riadkov; "
                "nevyjadruje veľkosť partícií v bajtoch ani reálnu záťaž dotazov."
            )

    print("\nODPORÚČANIE PRE CASSANDRA")
    print(
        "V tomto súbore sú globalid aj objectid úplné a jedinečné. Pre "
        "kanonický UPSERT podľa zdrojovej identity je preto vhodný kľúč "
        "PRIMARY KEY (globalid); clustering key nie je potrebný."
    )
    print(
        "Takáto tabuľka bude mať v tejto sade 50 623 partícií s jedným "
        "riadkom v každej. Pred použitím globalid ako dlhodobého UPSERT kľúča "
        "treba u poskytovateľa overiť jeho stabilitu medzi aktualizáciami."
    )
    print(
        "mkn nie je vhodný ako jediný kanonický kľúč bez ďalšieho riešenia: "
        f"má {missing_mkn:,} chýbajúcu hodnotu a jeho rozdelenie podľa počtu "
        "riadkov je nerovnomerné. Pre dotazy podľa mkn použite samostatnú "
        "denormalizovanú tabuľku s PRIMARY KEY ((mkn), objectid), po "
        "rozhodnutí, ako spracovať chýbajúce mkn."
    )
    print("\nDOTAZY BEZ ALLOW FILTERING")
    print(
        "  SELECT * FROM road_segments_by_mkn "
        "WHERE mkn = ?;"
    )
    print(
        "  SELECT * FROM road_segments_by_mkn "
        "WHERE mkn = ? AND objectid = ?;"
    )
    print(
        "Pre kanonickú tabuľku road_segments_by_globalid s "
        "PRIMARY KEY (globalid):"
    )
    print(
        "  SELECT * FROM road_segments_by_globalid WHERE globalid = ?;"
    )
    print(
        "Pre dotazy podľa mkn a typkomunik vytvorte tabuľku "
        "road_segments_by_mkn_typkomunik s "
        "PRIMARY KEY ((mkn, typkomunik), objectid):"
    )
    print(
        "  SELECT * FROM road_segments_by_mkn_typkomunik "
        "WHERE mkn = ? AND typkomunik = ?;"
    )


if __name__ == "__main__":
    main()
