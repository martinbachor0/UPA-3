import json
import math
from collections import Counter
from pathlib import Path


DATA_PATH = Path(__file__).resolve().parent / "data" / "public_spaces.geojson"
MAX_CATEGORY_VALUES = 20


def json_type(value):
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
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def value_key(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def collect_coordinates(value, coordinates):
    if not isinstance(value, list):
        return
    if value and all(
        isinstance(item, (int, float)) and not isinstance(item, bool)
        for item in value
    ):
        if len(value) >= 2 and all(math.isfinite(item) for item in value[:2]):
            coordinates.append(value)
        return
    for item in value:
        collect_coordinates(item, coordinates)


def nested_paths(value, prefix=""):
    paths = []
    if isinstance(value, dict):
        for key, child in value.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            paths.append((path, child))
            paths.extend(nested_paths(child, path))
    elif isinstance(value, list):
        for child in value:
            paths.extend(nested_paths(child, prefix + "[]"))
    return paths


def display_value(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def describe_meaning(name):
    known_names = {
        "objectid": "Pole s názvom ObjectID; konkrétny pôvod a garanciu identifikátora súbor nepotvrdzuje.",
        "globalid": "Pole s názvom GlobalID; význam a stabilitu garantovanú zdrojom súbor nepotvrdzuje.",
        "id_poskyt": "Pole pomenované ako ID poskytovateľa; čo presne identifikuje, nie je doložené.",
        "typ_uap": "Pole pomenované ako typ UAP; význam skratky a kódov bez slovníka nie je doložený.",
    }
    return known_names.get(name.lower(), "Význam sa zo samotného názvu a hodnôt nedá spoľahlivo určiť.")


def main():
    file_size = DATA_PATH.stat().st_size
    with DATA_PATH.open("r", encoding="utf-8") as source:
        data = json.load(source)

    features = data.get("features", []) if isinstance(data, dict) else []
    properties = [
        feature.get("properties")
        for feature in features
        if isinstance(feature, dict) and isinstance(feature.get("properties"), dict)
    ]
    property_names = sorted({key for item in properties for key in item})

    print("ANALÝZA GEOJSON DÁTOVEJ SÚBORU")
    print(f"Súbor: {DATA_PATH.relative_to(Path(__file__).resolve().parent)}")
    print(f"Veľkosť: {file_size:,} bajtov ({file_size / 1024:.2f} KiB)")
    print(f"Počet záznamov (features): {len(features):,}")
    print()

    print("ŠTRUKTÚRA A SÚRADNICOVÝ SYSTÉM")
    print(f"Typ koreňového objektu: {json_type(data)}")
    if isinstance(data, dict):
        print(f"Kľúče koreňového objektu: {', '.join(data.keys())}")
        print(f"GeoJSON type: {data.get('type', 'neuvedený')}")
        print(f"Názov vrstvy (name): {data.get('name', 'neuvedený')}")
    crs = data.get("crs") if isinstance(data, dict) else None
    if isinstance(crs, dict):
        crs_properties = crs.get("properties")
        crs_name = (
            crs_properties.get("name")
            if isinstance(crs_properties, dict)
            else None
        )
        print(f"CRS v súbore: {crs_name or 'neuvedený'}")
        if crs_name and "CRS84" in crs_name.upper():
            print("Poradie súradníc podľa CRS84: zemepisná dĺžka, zemepisná šírka.")
    else:
        print("CRS v súbore: neuvedený")
    print()

    print("PRÍKLAD KOMPLETNÉHO ZÁZNAMU")
    if features:
        print(json.dumps(features[0], ensure_ascii=False, indent=2))
    else:
        print("Súbor neobsahuje žiadny záznam.")
    print()

    print("ATRIBÚTY (properties)")
    print(
        "Frekvencie sú vypísané pre atribúty s najviac "
        f"{MAX_CATEGORY_VALUES} unikátnymi nenulovými hodnotami."
    )
    if not property_names:
        print("Nenašli sa žiadne atribúty.")
    for name in property_names:
        values = [item[name] for item in properties if name in item]
        types = ", ".join(sorted({json_type(value) for value in values}))
        absent = sum(name not in item for item in properties)
        nulls = sum(name in item and item[name] is None for item in properties)
        unique = len({value_key(value) for value in values if value is not None})
        print(f"- {name}: typ(y) {types or 'žiadne'}; {describe_meaning(name)}")
        print(
            f"  Unikátne nenulové hodnoty: {unique:,}; "
            f"chýbajúci atribút: {absent:,}; null: {nulls:,}"
        )
        if unique <= MAX_CATEGORY_VALUES:
            frequencies = Counter(
                value_key(value) for value in values if value is not None
            )
            labels = {}
            for value in values:
                if value is not None:
                    labels[value_key(value)] = display_value(value)
            if frequencies:
                print("  Frekvencie hodnôt:")
                for key, count in sorted(
                    frequencies.items(), key=lambda pair: (-pair[1], pair[0])
                ):
                    print(f"    {labels[key]}: {count:,}")
    print()

    print("JEDINEČNOSŤ IDENTIFIKÁTOROV")
    for name in ("objectid", "globalid"):
        values = [item[name] for item in properties if name in item and item[name] is not None]
        unique_count = len({value_key(value) for value in values})
        duplicates = len(values) - unique_count
        print(
            f"- {name}: {unique_count:,} unikátnych z {len(values):,} "
            f"nenulových hodnôt; "
            f"{'jedinečný' if duplicates == 0 and values else f'{duplicates:,} duplicitných výskytov'}"
        )
    print()

    print("GEOMETRIE A ROZSAH SÚRADNÍC")
    geometry_types = Counter()
    coordinate_values = []
    coordinate_dimensions = Counter()
    missing_geometry = 0
    for feature in features:
        geometry = feature.get("geometry") if isinstance(feature, dict) else None
        if not isinstance(geometry, dict):
            missing_geometry += 1
            continue
        geometry_types[geometry.get("type", "neuvedený")] += 1
        coordinates = []
        collect_coordinates(geometry.get("coordinates"), coordinates)
        coordinate_values.extend(coordinates)
        coordinate_dimensions.update(len(point) for point in coordinates)
    if geometry_types:
        for geometry_type, count in sorted(geometry_types.items()):
            print(f"- {geometry_type}: {count:,}")
    else:
        print("- Žiadna geometria.")
    print(f"Chýbajúca alebo neobjektová geometria: {missing_geometry:,}")
    if coordinate_values:
        print(
            "Rozsah prvej súradnice (X/dĺžka): "
            f"{min(point[0] for point in coordinate_values):.12g} až "
            f"{max(point[0] for point in coordinate_values):.12g}"
        )
        print(
            "Rozsah druhej súradnice (Y/šírka): "
            f"{min(point[1] for point in coordinate_values):.12g} až "
            f"{max(point[1] for point in coordinate_values):.12g}"
        )
        print(
            "Počet súradníc podľa dimenzie: "
            + ", ".join(
                f"{dimensions}D: {count:,}"
                for dimensions, count in sorted(coordinate_dimensions.items())
            )
        )
    else:
        print("Nenašli sa platné číselné dvojice súradníc.")
    print()

    print("VNORENÉ ŠTRUKTÚRY A NEKONZISTENCIE")
    nested = Counter()
    for item in properties:
        for path, value in nested_paths(item):
            if "." in path or "[]" in path:
                nested[(path, json_type(value))] += 1
    if nested:
        for (path, value_type), count in sorted(nested.items()):
            print(f"- Vnorené pole {path} ({value_type}): {count:,} výskytov")
    else:
        print("- Vo vlastnostiach sa nenašli vnorené objekty ani polia.")

    property_key_sets = Counter(tuple(sorted(item.keys())) for item in properties)
    if len(property_key_sets) <= 1:
        print("- Sady atribútov properties sú medzi záznamami zhodné.")
    else:
        print(f"- Zistené varianty sád atribútov: {len(property_key_sets)}")
        for keys, count in property_key_sets.most_common():
            print(f"  {count:,} záznamov: {', '.join(keys)}")
    type_variations = []
    for name in property_names:
        types = sorted(
            {json_type(item[name]) for item in properties if name in item}
        )
        if len(types) > 1:
            type_variations.append((name, types))
    if type_variations:
        print("- Atribúty s rozdielnymi typmi:")
        for name, types in type_variations:
            print(f"  {name}: {', '.join(types)}")
    else:
        print("- Pri jednotlivých atribútoch sa nezistili rozdielne JSON typy.")
    print()

    print("ODPORÚČANIE PRE UPSERT V MONGODB")
    globalid_values = [
        item["globalid"]
        for item in properties
        if item.get("globalid") is not None
    ]
    globalid_unique = len({value_key(value) for value in globalid_values})
    if globalid_values and globalid_unique == len(globalid_values) == len(features):
        print(
            "Použiť globalid ako zdrojový kľúč UPSERT-u (napr. unikátny index "
            "a filter podľa globalid): v tomto súbore je prítomný v každom "
            "zázname a jeho hodnoty sú jedinečné. Stabilitu medzi aktualizáciami "
            "však treba potvrdiť u poskytovateľa dát."
        )
    elif properties and all(
        item.get("objectid") is not None for item in properties
    ):
        print(
            "globalid nespĺňa v tomto súbore podmienky úplnej jedinečnosti "
            "a pokrytia; zvážte objectid iba po overení jeho stability "
            "medzi aktualizáciami zdroja."
        )
    else:
        print(
            "Zo samotného súboru nemožno potvrdiť úplný stabilný kľúč. "
            "Pred UPSERT-om treba overiť jedinečnosť a stabilitu identifikátora "
            "u poskytovateľa dát."
        )


if __name__ == "__main__":
    main()
