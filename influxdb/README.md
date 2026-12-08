# InfluxDB – UPA Zadanie 3

Implementácia používa InfluxDB OSS 2.7 a existujúce historické dáta AMS ČHMÚ
z Golemio API. Analýza skutočných vstupov a výsledné počty sú v
[ANALYSIS_RESULTS.md](./ANALYSIS_RESULTS.md).
Skutočné výsledky kontajnera a praktických testov sú v
[TEST_RESULTS.md](./TEST_RESULTS.md).

## Zdroj a časové údaje

Vstupné súbory sú v `influxdb/data/`. História obsahuje 9 252 záznamov za
obdobie `2026-11-01T00:00:00Z` až `2026-12-01T00:00:00Z`; všetky súbory
staníc, látok, histórie a metadát musia patriť k rovnakej distribúcii.
Importér lokálne súbory používa priamo a API nevolá.

Golemio API používa hlavičku `X-Access-Token`. Kľúč sa má poskytovať iba
premennou prostredia `GOLEMIO_API_KEY`; nikdy ho nevkladajte do zdrojových
súborov, výstupu ani Gitu. Existujúci `download_data.py` momentálne sťahuje
pevne nastavené obdobie v novembri 2026. Pre inú prekrývajúcu sa časť obdobia
upravte v ňom konštanty `REQUESTED_FROM` a `REQUESTED_TO`, nastavte kľúč v
PowerShelli a spustite:

```powershell
$secureKey = Read-Host "Golemio API kľúč" -AsSecureString
$keyPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureKey)
try {
    $env:GOLEMIO_API_KEY = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($keyPointer)
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($keyPointer)
    $secureKey.Dispose()
}
.\.venv\Scripts\python.exe -X utf8 .\influxdb\download_data.py
Remove-Item Env:\GOLEMIO_API_KEY
```

Sťahovač nahrádza lokálne súbory dát najnovším úplným stiahnutím. Pred
sťahovaním iného obdobia preto zálohujte súbory, ak ich ešte potrebujete.
Po úspešnom stiahnutí znovu spustite importér. Opakované alebo prekrývajúce
sa obdobia používajú identickú identitu bodov a sú idempotentné, ak zdrojové
tagy a časové značky nezmenili.

Zdrojové `updated_at` vyjadruje čas aktualizácie/výpočtu indexu podľa
dokumentácie Golemio; nemusí byť presným fyzickým časom odberu merania.
Import zachováva jeho pôvodnú časovú hodnotu a presnosť. InfluxDB ukladá čas
ako UTC timestamp s nanosekundovou presnosťou; vstupné značky s
milisekundovou presnosťou sa prevádzajú presne bez zaokrúhľovania.

## Konfigurácia a spustenie

Používajte PowerShell v koreňovom priečinku projektu. Predvolený `.env` sa
nesleduje v Gite. Príklad má prázdne polia pre heslo a token:

```powershell
if (-not (Test-Path .\.env)) { Copy-Item .\.env.example .\.env }
notepad .\.env
. .\influxdb\load_env.ps1
docker compose config --quiet
docker compose up -d --wait influxdb
docker compose ps influxdb
docker compose exec -T influxdb influx version
.\influxdb\schema.ps1
```

V `.env` nastavte vlastné dlhé náhodné heslo a API token; ich hodnoty
nevypisujte ani nevkladajte do terminálu ako literály. Port `8086` je
publikovaný iba na `127.0.0.1`. Príkaz spúšťa iba službu `influxdb`.
Organizácia je `prague`, bucket `air_quality`; retencia je neobmedzená.
Služba používa persistentné volumes `influxdb_data` a `influxdb_config`.
Po prvom inicializačnom nastavení sa `DOCKER_INFLUXDB_INIT_*` premenné
neaplikujú na existujúci volume.

`schema.ps1` bezpečne načíta `.env`, potom pomocou Influx CLI vytvorí bucket,
ak chýba, nastaví retenciu na `0s` a overí jeho existenciu. Logická schéma a
Line Protocol ukážky sú v [schema.md](./schema.md). V InfluxDB 2.x nevznikajú
measurementy cez klasické `CREATE TABLE`; ich polia sa objavia pri prvom
zápise bodov.

## Import a opakovateľné testovanie

Po načítaní prostredia v PowerShelli:

```powershell
.\.venv\Scripts\python.exe -m pip install -r .\requirements.txt
.\.venv\Scripts\python.exe -X utf8 .\influxdb\import_data.py
```

Importér najprv skontroluje celý vstup a až potom zapisuje synchronné dávky.
Pri chybných bodoch sa zápis nezačne. InfluxDB potvrdzuje úspech na úrovni
dávky; skript preto uvádza spracované, platné, potvrdené a chybné body a
nerozlišuje vložené od aktualizovaných.

Nasledujúci integračný test kontroluje prvý a opakovaný import, prepísanie
číselnej hodnoty aj indexovej kategórie, inkrementálny bod, Flux dotazy a
porovnanie vybraných agregácií s nezávislým výpočtom z JSON. Dočasné vstupy
vznikajú mimo zdrojových súborov; test obnoví pôvodné body a zmaže iba svoje
presne ohraničené testovacie body:

```powershell
.\.venv\Scripts\python.exe -X utf8 .\influxdb\test_import.py
```

Samotný import možno bezpečne opakovať:

```powershell
.\.venv\Scripts\python.exe -X utf8 .\influxdb\import_data.py
```

UPSERT identifikuje bod kombináciou measurementu, tagov a timestampu.
Zmena fieldu pri rovnakej identite prepíše existujúci field. Zmena tagu
alebo timestampu vytvorí inú identitu a nový bod; starý bod sa automaticky
neodstráni. Pri spätnej korekcii zdrojových tagov alebo času je potrebné
starú identitu odstrániť samostatným presným delete dotazom až po overení
opravených údajov.

## Praktické dotazy

Pripravený súbor obsahuje sedem pomenovaných Flux výsledkov a pevný interval
meraní, takže je reprodukovateľný aj neskôr:

```powershell
docker compose exec -T influxdb influx query `
  --host http://localhost:8086 `
  --org $env:INFLUXDB_ORG `
  --token $env:INFLUXDB_TOKEN `
  --file /workspace/influxdb/queries.flux
```

Dotazy používajú časový rozsah na obmedzenie skenovania, tagy
`station_id`/`component`/`averaged_hours` na výber konkrétneho radu a
`aggregateWindow(every: 1d, fn: mean)` na denné priemery. Pri agregáciách
sa filtruje látka aj interval, aby sa nemiešali rôzne veličiny alebo obdobia
priemerovania. Index kvality zostáva samostatnou kategóriou typu string.

InfluxDB 2.7 používa TSM a kompakciu s automatickou kompresiou dát; pre
jednotlivý bucket sa nevyžaduje samostatný prepínač kompresie. Retencia
`0s` uchováva dáta až do explicitného odstránenia. `aggregateWindow` počíta
agregácie pri čítaní; trvalé downsampled rady by vyžadovali samostatnú
InfluxDB task a v tomto projekte sa nevytvárajú.

Testy prebiehajú na jednom lokálnom serveri. Distribuované vlastnosti
InfluxDB ani stabilita identity bodov medzi rôznymi distribúciami Golemio
neboli prakticky overované.
