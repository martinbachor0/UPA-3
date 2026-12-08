import json
import math
import os
import sys
from collections import Counter
from pathlib import Path

from pymongo import MongoClient
from pymongo.errors import ServerSelectionTimeoutError


SCRIPT_DIR = Path(__file__).resolve().parent
DATA_PATH = SCRIPT_DIR / "data" / "public_spaces.geojson"
MONGODB_URI = os.environ.get("MONGODB_URI", "mongodb://127.0.0.1:27017")
DATABASE_NAME = "prague"
COLLECTION_NAME = "public_spaces"
REQUIRED_PROPERTIES = ("objectid", "id_poskyt", "typ_uap", "globalid")


def validate_feature(feature):
    if not isinstance(feature, dict):
        raise ValueError("záznam nie je objekt")
    if feature.get("type") != "Feature":
        raise ValueError("typ záznamu nie je Feature")

    properties = feature.get("properties")
    if not isinstance(properties, dict):
        raise ValueError("properties chýba alebo nie je objekt")
    for name in REQUIRED_PROPERTIES:
        if name not in properties or properties[name] is None:
            raise ValueError(f"chýba povinný atribút properties.{name}")

    if type(properties["objectid"]) is not int:
        raise ValueError("properties.objectid musí byť celé číslo")
    if type(properties["id_poskyt"]) is not int:
        raise ValueError("properties.id_poskyt musí byť celé číslo")
    if not isinstance(properties["typ_uap"], str) or not properties["typ_uap"]:
        raise ValueError("properties.typ_uap musí byť neprázdny reťazec")
    globalid = properties["globalid"]
    if not isinstance(globalid, str) or not globalid.strip():
        raise ValueError("properties.globalid musí byť neprázdny reťazec")

    geometry = feature.get("geometry")
    if not isinstance(geometry, dict) or geometry.get("type") != "Point":
        raise ValueError("geometry musí byť GeoJSON Point")
    coordinates = geometry.get("coordinates")
    if not isinstance(coordinates, list) or len(coordinates) != 2:
        raise ValueError("Point musí obsahovať presne dve súradnice CRS84")
    if any(
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        for value in coordinates
    ):
        raise ValueError("súradnice musia byť konečné čísla")
    longitude, latitude = coordinates
    if not -180 <= longitude <= 180 or not -90 <= latitude <= 90:
        raise ValueError("súradnice sú mimo rozsahu CRS84")

    return {
        "_id": globalid,
        "properties": properties,
        "geometry": geometry,
    }


def load_features():
    with DATA_PATH.open("r", encoding="utf-8") as source:
        data = json.load(source)
    if not isinstance(data, dict) or data.get("type") != "FeatureCollection":
        raise ValueError("vstupný GeoJSON musí byť FeatureCollection")
    crs = data.get("crs")
    crs_properties = crs.get("properties") if isinstance(crs, dict) else None
    crs_name = (
        crs_properties.get("name")
        if isinstance(crs_properties, dict)
        else None
    )
    if not isinstance(crs_name, str) or "CRS84" not in crs_name.upper():
        raise ValueError("vstupný GeoJSON neuvádza očakávaný CRS84")
    features = data.get("features")
    if not isinstance(features, list):
        raise ValueError("FeatureCollection neobsahuje pole features")
    return features


def main():
    features = load_features()
    counts = Counter()
    seen_globalids = set()
    seen_objectids = set()

    client = MongoClient(MONGODB_URI, serverSelectionTimeoutMS=5000)
    try:
        client.admin.command("ping")
    except ServerSelectionTimeoutError as error:
        client.close()
        raise SystemExit(
            "MongoDB nie je dostupná. Spustite ju príkazom "
            "'docker compose up -d --wait mongodb'."
        ) from error

    collection = client[DATABASE_NAME][COLLECTION_NAME]
    for position, feature in enumerate(features, start=1):
        try:
            document = validate_feature(feature)
        except ValueError as error:
            counts["chybných"] += 1
            print(f"Chybný záznam #{position}: {error}", file=sys.stderr)
            continue

        globalid = document["_id"]
        objectid = document["properties"]["objectid"]
        if globalid in seen_globalids:
            counts["chybných"] += 1
            print(
                f"Chybný záznam #{position}: duplicitný globalid {globalid!r}",
                file=sys.stderr,
            )
            continue
        if objectid in seen_objectids:
            counts["chybných"] += 1
            print(
                f"Chybný záznam #{position}: duplicitný objectid {objectid!r}",
                file=sys.stderr,
            )
            continue
        seen_globalids.add(globalid)
        seen_objectids.add(objectid)

        result = collection.replace_one(
            {"_id": globalid},
            document,
            upsert=True,
        )
        if result.upserted_id is not None:
            counts["vložených"] += 1
        elif result.modified_count:
            counts["aktualizovaných"] += 1
        else:
            counts["nezmenených"] += 1

    client.close()
    print(f"Vložených: {counts['vložených']}")
    print(f"Aktualizovaných: {counts['aktualizovaných']}")
    print(f"Nezmenených: {counts['nezmenených']}")
    print(f"Chybných: {counts['chybných']}")
    return 1 if counts["chybných"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
