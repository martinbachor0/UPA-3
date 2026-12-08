# Logická schéma InfluxDB

Databáza je InfluxDB OSS 2.7. Bucket `air_quality` patrí organizácii
`prague` a má neobmedzenú retenciu (`0s`). Nastavenie prvého spustenia
vykonáva Docker Compose; opakovateľný príkaz na vytvorenie alebo overenie
bucketu je `.\influxdb\schema.ps1`.

InfluxDB nevytvára measurementy príkazom `CREATE TABLE`. Ich logická
štruktúra vzniká pri zápise bodov podľa názvu measurementu, tagov a fieldov.

## Measurement `air_quality`

| Časť bodu | Názov | Typ | Význam |
|---|---|---|---|
| Measurement | `air_quality` | text | Historické merania látok |
| Tag | `station_id` | string | Identifikátor stanice z Golemio |
| Tag | `component` | string | Kód látky, napríklad `NO2` alebo `PM10` |
| Tag | `averaged_hours` | string | Normalizovaný interval priemerovania |
| Field | `value` | float | Nameraná koncentrácia |
| Timestamp | `updated_at` | UTC, nanosekundová presnosť InfluxDB | Čas aktualizácie/výpočtu zo zdroja, zachovaný z pôvodnej časovej značky |

Identita bodu je kombinácia measurementu, celej množiny tagov a timestampu.
Zmena hodnoty fieldu pri rovnakej identite prepíše daný field v existujúcom
bode. Zmena tagu alebo timestampu vytvorí inú identitu a nový bod; starý bod
sa automaticky neodstráni.

## Measurement `air_quality_index`

| Časť bodu | Názov | Typ | Význam |
|---|---|---|---|
| Measurement | `air_quality_index` | text | Kategória indexu kvality ovzdušia |
| Tag | `station_id` | string | Identifikátor stanice z Golemio |
| Field | `index` | string | Kategória `AQ_hourly_index`, napríklad `1A` |
| Timestamp | `updated_at` | UTC, nanosekundová presnosť InfluxDB | Čas aktualizácie/výpočtu zo zdroja |

Kategória indexu je field, nie tag: v tejto sade má nízku kardinalitu, ale
vyjadruje meranú hodnotu a môže sa spätne zmeniť pre rovnaký bod. Tagové
rozhranie zostáva identifikátor stanice.

## Príklady Line Protocol

Oba príklady vychádzajú zo skutočného záznamu stanice `AKOBA` z
`2026-11-01T01:50:01.027Z`. Časová značka je Unix epoch v nanosekundách a
zachováva pôvodné milisekundy.

```text
air_quality,station_id=AKOBA,component=NOx,averaged_hours=1 value=7.3 1793497801027000000
air_quality_index,station_id=AKOBA index="1A" 1793497801027000000
```

Pri zápise v Python importe sa používa oficiálny klient a synchronné dávky.
Číselné hodnoty sú posielané ako float, kategória indexu ako reťazcový field.

## Vytvorenie a kontrola bucketu

V koreňovom priečinku projektu:

```powershell
Copy-Item .\.env.example .\.env
# Upravte .env: nahraďte zástupné heslo a token vlastnými náhodnými hodnotami.
.\influxdb\schema.ps1
```

Skript používa príkazy `influx bucket list`, `influx bucket create` a
`influx bucket update` vo vnútri kontajnera. Je opakovateľný: existujúci
bucket zachová a nastaví mu neobmedzenú retenciu. Token sa vypisovať nebude.
`DOCKER_INFLUXDB_INIT_*` premenné sa použijú iba pri prvotnom nastavení
prázdneho persistentného volume.
