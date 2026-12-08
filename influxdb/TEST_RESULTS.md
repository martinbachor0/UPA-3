# Výsledky praktických testov InfluxDB

Testy prebehli 8. decembra 2026 proti jednému lokálnemu serveru InfluxDB
OSS `v2.7.12`, spustenému z obrazu `influxdb:2.7`. Nešlo o distribuovaný
klaster. Token a heslo boli náhodne vygenerované do ignorovaného lokálneho
`.env`; ich hodnoty nie sú súčasťou tohto súboru ani Gitu.
Použitý oficiálny Python klient bol `influxdb-client 1.50.0`.

## Spustenie a schéma

Použité príkazy z koreňového priečinka projektu:

```powershell
docker compose config --quiet
docker compose up -d --wait influxdb
docker compose ps influxdb
. .\influxdb\load_env.ps1
.\influxdb\schema.ps1
.\.venv\Scripts\python.exe -m pip install -r .\requirements.txt
.\.venv\Scripts\python.exe -X utf8 .\influxdb\import_data.py
.\.venv\Scripts\python.exe -X utf8 .\influxdb\test_import.py
docker compose exec -T influxdb influx query `
  --host http://localhost:8086 `
  --org $env:INFLUXDB_ORG `
  --token $env:INFLUXDB_TOKEN `
  --file /workspace/influxdb/queries.flux
git diff --check
```

`docker compose config --quiet` a `git diff --check` uspeli. Spustená bola iba
služba `influxdb`; healthcheck ju označil ako healthy. Port bol publikovaný
na `127.0.0.1:8086`. Vytvorené volumes sú `zadanie3_influxdb_data` a
`zadanie3_influxdb_config`. Organizácia `prague` a bucket `air_quality` boli
overené Influx CLI; bucket má neobmedzenú retenciu (`infinite`, `0s`).
`schema.ps1` možno spustiť opakovane.

## Import a UPSERT

Prvý import existujúcej úplnej sady:

| Výsledok | Počet |
|---|---:|
| Vstupné historické záznamy | 9 252 |
| Spracované kandidátne body | 42 862 |
| Platné body | 42 862 |
| Chybné body | 0 |
| Serverom potvrdené body | 42 862 |
| Chyby zápisu | 0 |

Po importe databáza obsahovala presne **33 610** bodov `air_quality` a
**9 252** bodov `air_quality_index`. Integračný test zopakoval celý import;
počty ostali nezmenené.

Test prepísania použil prvý skutočný záznam: pre stanicu `AKOBA` sa hodnota
`NOx` na rovnakej identite dočasne zmenila z `7.3` na `1007.3` a kategória
indexu z `1A` na `1B`. Obe zmeny boli overené dotazom; počty bodov sa
nezmenili. Následný import pôvodného JSON obnovil obe hodnoty.

Inkrementálny test pridal jeden dočasný historický záznam s jednou zložkou.
Po importe sa počty zvýšili na **33 611** a **9 253**. Test potom importoval
znovu pôvodnú sadu, odstránil iba dva body testovacej stanice v presnom
časovom intervale a overil pôvodnú hodnotu i kategóriu. Finálny stav sa
vrátil na **33 610** a **9 252** bodov.

## Flux dotazy a porovnanie s Pythonom

Všetkých sedem pomenovaných dotazov v `queries.flux` prešlo cez oficiálny
Python klient. Rovnaký súbor následne úspešne vykonal aj Influx CLI.

| Dotaz / kontrola | Skutočný výsledok |
|---|---|
| Počet bodov za november 2026 | `air_quality=33 610`, `air_quality_index=9 252` |
| História NO2 na `AKOBA` | 679 bodov; od `2026-11-01T01:50:01.027Z` do `2026-11-30T23:50:01.580Z` |
| Denný priemer PM10 na `AKOBA` | 30 denných okien; 1. november `10.326086956521738`, 30. november `20.31666666666667` |
| Maximum PM10 v novembri | `167.4` na stanici `APRUA`, `2026-11-25T07:50:01.096Z` |
| Priemery NO2 podľa stanice | 11 staníc; všetkých 11 priemerov sa zhodovalo s nezávislým výpočtom |
| Posledné merania na `AKOBA` | NO2 `14.0`, NOx `14.7`, O3 `36.7`, PM10 `18.7` |
| Frekvencie indexových kategórií | `0=131`, `1A=5 658`, `1B=3 026`, `2A=403`, `2B=25`, `3A=9` |

Denné priemery PM10 za všetkých 30 dní a priemery NO2 za všetkých 11
staníc boli porovnané s výpočtom v Pythone nad pôvodným JSON; hodnoty sa
zhodovali s toleranciou `1e-10`.

Priemerné koncentrácie NO2 podľa stanice:

| Stanica | Priemer NO2 |
|---|---:|
| ABREA | 18.77882352941176 |
| ACHOA | 15.201900584795325 |
| AKALA | 23.11520467836258 |
| AKOBA | 16.35434462444772 |
| ALEGA | 33.536123348017625 |
| ALIBA | 15.766910688140552 |
| APRUA | 22.26359649122807 |
| AREPA | 25.260441176470593 |
| ARIEA | 20.019788519637455 |
| AVRSA | 22.82225519287834 |
| AVYNA | 25.439264705882355 |

Posledné merania na stanici `AKOBA`:

| Látka | Hodnota | Čas UTC |
|---|---:|---|
| NO2 | 14.0 | `2026-11-30T23:50:01.580Z` |
| NOx | 14.7 | `2026-11-30T23:50:01.580Z` |
| O3 | 36.7 | `2026-11-30T22:50:07.699Z` |
| PM10 | 18.7 | `2026-11-30T23:50:01.580Z` |

Maximum PM10, posledné hodnoty látok, frekvencie indexu a počty bodov boli
tiež porovnané s pôvodnými JSON. Dotaz denného okna označuje čas začiatku
dňa (`timeSrc: "_start"`).

## Obmedzenia

`updated_at` je podľa dokumentácie zdrojového modulu čas aktualizácie alebo
výpočtu indexu; nemusí byť presným fyzickým časom odberu merania. InfluxDB
UPSERT je idempotentný iba pre nezmenenú identitu bodu: measurement, množinu
tagov a timestamp. Spätná zmena zdrojového tagu alebo času vytvorí novú
identitu a starý bod zostane, kým sa cielene neodstráni. Stabilita týchto
identifikátorov medzi rôznymi distribúciami Golemio nebola potvrdená.

Retencia je neobmedzená; InfluxDB spravuje kompresiu a kompakciu automaticky.
`aggregateWindow` počíta zhrnutia pri čítaní a samo osebe nevytvára trvalé
downsampled dáta.
