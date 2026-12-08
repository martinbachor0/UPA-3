import hashlib
import json
import os
import random
import socket
import sys
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


SCRIPT_DIR = Path(__file__).resolve().parent
DATA_DIR = SCRIPT_DIR / "data"

BASE_URL = "https://api.golemio.cz/v2/airqualitystations"
STATIONS_ENDPOINT = BASE_URL
COMPONENT_TYPES_ENDPOINT = BASE_URL + "/componenttypes"
HISTORY_ENDPOINT = BASE_URL + "/history"

REQUESTED_FROM = "2026-11-01T00:00:00Z"
REQUESTED_TO = "2026-12-01T00:00:00Z"
PAGE_SIZE = 10000
MAX_RETRIES = 5
MAX_PAGES = 1000
MAX_RECORDS = 5000000
MAX_FALLBACK_WEEKS = 52
REQUEST_INTERVAL_SECONDS = 0.5
REQUEST_TIMEOUT_SECONDS = 30
TRANSIENT_STATUSES = {429, 500, 502, 503, 504}


class DownloadError(Exception):
    pass


class GolemioRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        target = urlsplit(new_url)
        if target.scheme != "https" or target.hostname != "api.golemio.cz":
            return None
        return super().redirect_request(
            request,
            response,
            code,
            message,
            headers,
            new_url,
        )


def utc_text(value):
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace(
        "+00:00", "Z"
    )


def retry_after_seconds(value):
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(value)
        except (TypeError, ValueError, OverflowError):
            return None
        if retry_at.tzinfo is None:
            retry_at = retry_at.replace(tzinfo=timezone.utc)
        return max(0.0, (retry_at - datetime.now(timezone.utc)).total_seconds())


class GolemioClient:
    def __init__(self, token):
        self._token = token
        self._last_request = 0.0
        self._opener = build_opener(GolemioRedirectHandler())

    def _wait_for_rate_limit(self):
        elapsed = time.monotonic() - self._last_request
        delay = REQUEST_INTERVAL_SECONDS - elapsed
        if delay > 0:
            time.sleep(delay)
        self._last_request = time.monotonic()

    def get_json(self, endpoint, params=None):
        query = urlencode(params or {})
        url = endpoint + (("?" + query) if query else "")
        request = Request(
            url,
            headers={
                "Accept": "application/json",
                "X-Access-Token": self._token,
            },
            method="GET",
        )
        endpoint_path = urlsplit(endpoint).path

        for attempt in range(MAX_RETRIES):
            self._wait_for_rate_limit()
            try:
                with self._opener.open(
                    request,
                    timeout=REQUEST_TIMEOUT_SECONDS,
                ) as response:
                    body = response.read()
                try:
                    return json.loads(body.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as error:
                    raise DownloadError(
                        f"Endpoint {endpoint_path} nevrátil platný JSON."
                    ) from error
            except HTTPError as error:
                if error.code in (401, 403):
                    raise DownloadError(
                        f"Autentifikácia alebo oprávnenie zlyhalo "
                        f"(HTTP {error.code}) na {endpoint_path}."
                    ) from None
                if error.code not in TRANSIENT_STATUSES:
                    raise DownloadError(
                        f"Endpoint {endpoint_path} vrátil HTTP {error.code}."
                    ) from None
                if attempt + 1 == MAX_RETRIES:
                    raise DownloadError(
                        f"Dočasná chyba HTTP {error.code} na {endpoint_path}; "
                        f"počet pokusov {MAX_RETRIES} bol vyčerpaný."
                    ) from None
                server_delay = retry_after_seconds(error.headers.get("Retry-After"))
                delay = max(
                    server_delay or 0.0,
                    min(30.0, (2**attempt) + random.uniform(0.0, 0.5)),
                )
                time.sleep(delay)
            except (URLError, TimeoutError, socket.timeout):
                if attempt + 1 == MAX_RETRIES:
                    raise DownloadError(
                        f"Sieťová chyba alebo timeout na {endpoint_path}; "
                        f"počet pokusov {MAX_RETRIES} bol vyčerpaný."
                    ) from None
                time.sleep(min(30.0, (2**attempt) + random.uniform(0.0, 0.5)))

        raise DownloadError(f"Požiadavka na {endpoint_path} sa nedokončila.")


def require_feature_collection(payload, endpoint):
    if (
        not isinstance(payload, dict)
        or payload.get("type") != "FeatureCollection"
        or not isinstance(payload.get("features"), list)
    ):
        raise DownloadError(
            f"Neočakávaná štruktúra odpovede z {urlsplit(endpoint).path}; "
            "očakával sa GeoJSON FeatureCollection s poľom features."
        )
    return payload


def page_fingerprint(records):
    encoded = json.dumps(
        records,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def fetch_stations(client):
    offset = 0
    features = []
    seen_pages = set()
    pages = 0
    envelope = None

    while True:
        if pages >= MAX_PAGES:
            raise DownloadError("Stránkovanie staníc prekročilo bezpečný limit.")
        payload = require_feature_collection(
            client.get_json(
                STATIONS_ENDPOINT,
                {"limit": PAGE_SIZE, "offset": offset},
            ),
            STATIONS_ENDPOINT,
        )
        if envelope is None:
            envelope = {key: value for key, value in payload.items() if key != "features"}
        page = payload["features"]
        if not page:
            break
        fingerprint = page_fingerprint(page)
        if fingerprint in seen_pages:
            raise DownloadError(
                f"Stránkovanie staníc zopakovalo stránku pri offsete {offset}."
            )
        seen_pages.add(fingerprint)
        features.extend(page)
        pages += 1
        if len(features) > MAX_RECORDS:
            raise DownloadError("Počet staníc prekročil bezpečný limit.")
        if len(page) < PAGE_SIZE:
            break
        offset += len(page)

    if envelope is None:
        raise DownloadError("Odpoveď so stanicami neobsahovala GeoJSON.")
    envelope["features"] = features
    return envelope, len(features), pages


def probe_history(client, start, end):
    payload = client.get_json(
        HISTORY_ENDPOINT,
        {"from": start, "to": end, "limit": 1, "offset": 0},
    )
    if not isinstance(payload, list):
        raise DownloadError(
            "Neočakávaná štruktúra histórie; endpoint má podľa OpenAPI "
            "vracať JSON pole záznamov."
        )
    return bool(payload)


def find_available_period(client):
    now = datetime.now(timezone.utc)
    for week_index in range(MAX_FALLBACK_WEEKS):
        end = now - timedelta(weeks=week_index)
        start = end - timedelta(days=7)
        start_text = utc_text(start)
        end_text = utc_text(end)
        if probe_history(client, start_text, end_text):
            return start_text, end_text
    raise DownloadError(
        "V požadovanom období neboli nájdené merania a v posledných "
        f"{MAX_FALLBACK_WEEKS} týždňových oknách sa nenašlo dostupné obdobie."
    )


def download_history(client, start, end, destination):
    temporary_path = destination.with_name(destination.name + ".tmp")
    offset = 0
    records_written = 0
    pages = 0
    seen_pages = set()

    try:
        with temporary_path.open("w", encoding="utf-8", newline="\n") as output:
            output.write("[")
            while True:
                if pages >= MAX_PAGES:
                    raise DownloadError(
                        "Stránkovanie histórie prekročilo bezpečný limit."
                    )
                page = client.get_json(
                    HISTORY_ENDPOINT,
                    {
                        "from": start,
                        "to": end,
                        "limit": PAGE_SIZE,
                        "offset": offset,
                    },
                )
                if not isinstance(page, list):
                    raise DownloadError(
                        "Odpoveď histórie nemá očakávaný tvar JSON poľa."
                    )
                if not page:
                    break
                if any(not isinstance(record, dict) for record in page):
                    raise DownloadError(
                        "Historická odpoveď obsahuje záznam, ktorý nie je JSON "
                        "objekt; výsledok sa neuloží ako úplný."
                    )
                fingerprint = page_fingerprint(page)
                if fingerprint in seen_pages:
                    raise DownloadError(
                        f"Stránkovanie histórie zopakovalo stránku "
                        f"pri offsete {offset}."
                    )
                seen_pages.add(fingerprint)

                for record in page:
                    if records_written:
                        output.write(",")
                    json.dump(
                        record,
                        output,
                        ensure_ascii=False,
                        separators=(",", ":"),
                        allow_nan=False,
                    )
                    records_written += 1
                    if records_written > MAX_RECORDS:
                        raise DownloadError(
                            "Počet historických záznamov prekročil "
                            "bezpečný limit."
                        )
                pages += 1
                if len(page) < PAGE_SIZE:
                    break
                offset += len(page)
            output.write("]\n")

        if records_written == 0:
            raise DownloadError(
                "Po úspešnej skúšobnej požiadavke stránkovanie nevrátilo "
                "žiadne historické záznamy."
            )
        os.replace(temporary_path, destination)
    finally:
        temporary_path.unlink(missing_ok=True)

    return records_written, pages


def write_json_atomic(path, payload):
    temporary_path = path.with_name(path.name + ".tmp")
    try:
        with temporary_path.open("w", encoding="utf-8", newline="\n") as output:
            json.dump(payload, output, ensure_ascii=False, indent=2, allow_nan=False)
            output.write("\n")
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)


def main():
    token = os.environ.get("GOLEMIO_API_KEY")
    if not token:
        print(
            "Chyba: v prostredí procesu nie je nastavená premenná "
            "GOLEMIO_API_KEY. Kľúč sa nezobrazuje ani neukladá.",
            file=sys.stderr,
        )
        return 2

    client = GolemioClient(token)
    try:
        stations, station_count, station_pages = fetch_stations(client)
        print(
            "Autentifikácia potvrdená endpointom staníc; "
            "odpoveď má GeoJSON FeatureCollection."
        )
        component_types = client.get_json(COMPONENT_TYPES_ENDPOINT)
        if not isinstance(component_types, list):
            raise DownloadError(
                "Neočakávaná štruktúra typov látok; očakávalo sa JSON pole."
            )
        print("Odpoveď typov látok má JSON pole.")

        DATA_DIR.mkdir(parents=True, exist_ok=True)
        write_json_atomic(
            DATA_DIR / "download_metadata.json",
            {
                "complete": False,
                "download_started_at_utc": utc_text(datetime.now(timezone.utc)),
                "requested_period_utc": {
                    "from": REQUESTED_FROM,
                    "to": REQUESTED_TO,
                },
                "source_endpoints": {
                    "stations": STATIONS_ENDPOINT,
                    "component_types": COMPONENT_TYPES_ENDPOINT,
                    "history": HISTORY_ENDPOINT,
                },
            },
        )
        write_json_atomic(DATA_DIR / "air_quality_stations.json", stations)
        write_json_atomic(DATA_DIR / "componenttypes.json", component_types)

        actual_from = REQUESTED_FROM
        actual_to = REQUESTED_TO
        fallback_used = False
        requested_period_has_data = probe_history(
            client,
            REQUESTED_FROM,
            REQUESTED_TO,
        )
        print("Odpoveď histórie má JSON pole.")
        if not requested_period_has_data:
            print(
                "V novembri 2026 sa nenašli merania; hľadám dostupné "
                "týždňové obdobie v posledných 52 týždňoch."
            )
            actual_from, actual_to = find_available_period(client)
            fallback_used = True

        history_path = DATA_DIR / "air_quality.json"
        record_count, history_pages = download_history(
            client,
            actual_from,
            actual_to,
            history_path,
        )
        downloaded_at = utc_text(datetime.now(timezone.utc))
        metadata = {
            "complete": True,
            "downloaded_at_utc": downloaded_at,
            "requested_period_utc": {
                "from": REQUESTED_FROM,
                "to": REQUESTED_TO,
            },
            "actual_period_utc": {
                "from": actual_from,
                "to": actual_to,
            },
            "fallback_used": fallback_used,
            "source_endpoints": {
                "stations": STATIONS_ENDPOINT,
                "component_types": COMPONENT_TYPES_ENDPOINT,
                "history": HISTORY_ENDPOINT,
            },
            "station_count": station_count,
            "component_type_count": len(component_types),
            "history_record_count": record_count,
            "pagination": {
                "limit": PAGE_SIZE,
                "station_pages": station_pages,
                "history_pages": history_pages,
            },
        }
        write_json_atomic(DATA_DIR / "download_metadata.json", metadata)
    except (DownloadError, OSError, ValueError) as error:
        print(f"Stiahnutie nebolo dokončené: {error}", file=sys.stderr)
        return 1
    finally:
        client._token = ""

    print("Stiahnutie dokončené.")
    print(f"Stanice: {station_count:,}")
    print(f"Typy meraných látok: {len(component_types):,}")
    print(f"Historické záznamy: {record_count:,}")
    print(f"Obdobie: {actual_from} až {actual_to}")
    print(f"Záložné obdobie použité: {'áno' if fallback_used else 'nie'}")
    print(f"Čas stiahnutia UTC: {downloaded_at}")
    print(f"Výstup: {DATA_DIR.relative_to(SCRIPT_DIR)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
