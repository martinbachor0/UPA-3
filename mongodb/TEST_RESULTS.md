# Výsledky testovania MongoDB

## Rozsah a prostredie

Testovanie prebehlo 8. 12. 2026 na jednom lokálnom databázovom serveri
MongoDB spustenom cez Docker Compose. Nešlo o distribuovaný klaster ani
o testovanie replikácie či odolnosti voči výpadku uzlov.

- Obraz: `mongo:8.0`
- Verzia servera: **8.0.38**
- Docker Engine: **29.10.1**
- Docker Compose: **v5.8.1**
- Prístup MongoDB: `127.0.0.1:27017`
- Databáza a kolekcia: `prague.public_spaces`
- Persistentný volume: `zadanie3_mongodb_data`
- Python: **3.11.2** vo virtuálnom prostredí
- PyMongo: **4.20.2**

Stabilita `globalid` medzi aktualizáciami zdrojového GeoJSON-u zatiaľ nebola
overená. Jeho jedinečnosť bola overená iba v testovanej kópii dátovej sady.

## Analýza pôvodného GeoJSON-u

Súbor `mongodb/data/public_spaces.geojson` nebol upravený.

- Veľkosť: **410 257 bajtov** (**400.64 KiB**).
- Počet prvkov: **1 696**.
- Koreňová štruktúra: `FeatureCollection`; názov vrstvy:
  `fsv_cur_rv_vybavenostvpp_b_fsv_cur_rv_vybavenostvpp_`.
- CRS uvedené v súbore: `urn:ogc:def:crs:OGC:1.3:CRS84`; poradie súradníc
  je zemepisná dĺžka, zemepisná šírka.
- Všetkých **1 696** geometrií je `Point` s dvoma súradnicami.
- Rozsah X/dĺžky: **14.264484949 až 14.684308014**.
- Rozsah Y/šírky: **49.945333996 až 50.168921592**.
- Všetky záznamy majú rovnakú sadu atribútov a konzistentné typy; nechýbajú
  atribúty ani hodnoty `null`. V `properties` sa nenašli vnorené štruktúry.

| Atribút | Zistený typ | Unikátne hodnoty | Frekvencie / jedinečnosť |
|---|---|---:|---|
| `objectid` | integer | 1 696 | Jedinečný v sade |
| `globalid` | string | 1 696 | Jedinečný v sade |
| `id_poskyt` | integer | 1 | `43`: 1 696 záznamov |
| `typ_uap` | string | 2 | `11_02`: 385; `11_03`: 1 311 |

Názvy `objectid`, `globalid`, `id_poskyt` a `typ_uap` samy osebe
nepreukazujú úplný význam ani stabilitu hodnôt. Pre `_id` bol zvolený
`globalid`, pretože je v tejto sade prítomný v každom zázname a je jedinečný.
Stabilitu medzi aktualizáciami musí potvrdiť poskytovateľ dát.

Príklad prvého prvku v zdrojovom súbore:

```json
{
  "type": "Feature",
  "properties": {
    "objectid": 5075,
    "id_poskyt": 43,
    "typ_uap": "11_03",
    "globalid": "{7FC6E67C-D2A9-48CB-A2FC-9684316B6B9A}"
  },
  "geometry": {
    "type": "Point",
    "coordinates": [14.391620748000037, 49.945333996000045]
  }
}
```

## Reprodukčné príkazy

Príkazy boli spúšťané v PowerShelli z koreňového priečinka projektu:

```powershell
docker compose up -d --wait mongodb
docker compose exec -T mongodb mongosh --quiet --file /workspace/mongodb/schema.js
.\.venv\Scripts\python.exe -m pip install -r .\requirements.txt
.\.venv\Scripts\python.exe .\mongodb\import_data.py
docker compose exec -T mongodb mongosh --quiet --eval "db.getSiblingDB('prague').public_spaces.countDocuments()"
.\.venv\Scripts\python.exe .\mongodb\import_data.py
docker compose exec -T mongodb mongosh --quiet --eval "db.getSiblingDB('prague').public_spaces.countDocuments()"
docker compose exec -T mongodb mongosh --quiet --file /workspace/mongodb/queries.js
docker compose config --quiet
docker compose port mongodb 27017
```

Opakované použitie `schema.js` prebehlo aj po doplnení validácie; príkaz
skončil úspešne a existujúca kolekcia zostala zachovaná.

### Test obnovenia zmeneného dokumentu

Testovacia zmena sa vykonala iba v databáze; pôvodný GeoJSON sa nemenil.
Identifikátor sa načítal z prvého prvku súboru a atribút `typ_uap` sa dočasne
nastavil na `__testovacia_zmena__`:

```powershell
$feature = (Get-Content .\mongodb\data\public_spaces.geojson -Raw | ConvertFrom-Json).features[0]
$testId = $feature.properties.globalid
$expectedType = $feature.properties.typ_uap
$change = "db.getSiblingDB('prague').public_spaces.updateOne({_id: '$testId'}, {`$set: {'properties.typ_uap': '__testovacia_zmena__'}})"
docker compose exec -T mongodb mongosh --quiet --eval $change
.\.venv\Scripts\python.exe .\mongodb\import_data.py
$verify = "const c = db.getSiblingDB('prague').public_spaces; print(JSON.stringify({pocet: c.countDocuments(), typUap: c.findOne({_id: '$testId'}).properties.typ_uap}))"
$resultJson = docker compose exec -T mongodb mongosh --quiet --eval $verify
$result = ($resultJson -join "`n") | ConvertFrom-Json
$result
if ($result.pocet -ne 1696 -or $result.typUap -ne $expectedType) {
    throw "Opakovaný import neobnovil očakávaný dokument."
}
```

## Výsledky importu a kontroly počtu

| Beh | Vložených | Aktualizovaných | Nezmenených | Chybných | Počet dokumentov |
|---|---:|---:|---:|---:|---:|
| Prvý import | 1 696 | 0 | 0 | 0 | 1 696 |
| Druhý import | 0 | 0 | 1 696 | 0 | 1 696 |
| Import po testovacej zmene | 0 | 1 | 1 695 | 0 | 1 696 |
| Záverečný opakovaný import | 0 | 0 | 1 696 | 0 | 1 696 |

Po testovacej zmene import vrátil `typ_uap` na pôvodnú hodnotu `11_03`.
Počet dokumentov zostal **1 696**; nevznikli duplicity.

## Databázové indexy

Overený výstup `getIndexes()`:

```text
["_id_", "geometry_2dsphere", "properties_typ_uap_1"]
```

- `_id_` — automatický jedinečný index nad `_id` (hodnota `globalid`).
- `geometry_2dsphere` — index `{ geometry: "2dsphere" }`.
- `properties_typ_uap_1` — index `{ "properties.typ_uap": 1 }`.

Validácia kolekcie vyžaduje `_id`, `properties` a `geometry`, povinné
atribúty, geometriu typu `Point` s dvoma číselnými súradnicami a rovnosť
`_id` s `properties.globalid`.

## Dotazy a geografické výsledky

Dotazy boli spustené príkazom:

```powershell
docker compose exec -T mongodb mongosh --quiet --file /workspace/mongodb/queries.js
```

### Počet dokumentov a kategórie

- Celkový počet dokumentov: **1 696**.
- `typ_uap = 11_02`: **385**.
- `typ_uap = 11_03`: **1 311**.

### `$near` do 1 000 metrov

Použitý bod: `[14.42076, 50.08804]`; maximálna vzdialenosť: **1 000 m**.
Nájdených bolo **15 objektov** v poradí od najbližšieho:

| Poradie | `_id` (`globalid`) | `typ_uap` |
|---:|---|---|
| 1 | `{21C94B02-EE06-4D2D-9477-B2B1938BA4B5}` | `11_02` |
| 2 | `{E227F75A-5210-431D-88B4-86C40548A681}` | `11_03` |
| 3 | `{F5DC24C6-4C30-402D-BED3-4CF90ECF19C9}` | `11_03` |
| 4 | `{64FE753E-3E73-48A2-9302-F5482322BA8B}` | `11_03` |
| 5 | `{CA64DAAC-B137-4EA5-A6B8-1216C64598FD}` | `11_02` |
| 6 | `{6F219B19-5F07-4EE8-B821-2343BDFFC032}` | `11_03` |
| 7 | `{8BB6D6AB-387D-40FC-BFC9-07F5C4757311}` | `11_03` |
| 8 | `{7D7CCDD0-AFDF-4590-8CAE-52A080A8E108}` | `11_03` |
| 9 | `{FF04396A-E74A-40D4-BE02-062724D2A80C}` | `11_03` |
| 10 | `{D2CA23D1-A23B-4B01-8575-347637288EA8}` | `11_03` |
| 11 | `{36AC8E05-9EDE-4D6E-B2F8-ECEE0BD9C77B}` | `11_03` |
| 12 | `{7F62E474-C76C-4150-9CED-B6D62258143D}` | `11_03` |
| 13 | `{5F81A0CB-ED8A-4BDD-9647-8C3F13541C0D}` | `11_03` |
| 14 | `{E305A030-352C-40CD-8DE7-E5536AAB9160}` | `11_02` |
| 15 | `{8D4FA563-03F3-4387-B182-193F9F0EBCF6}` | `11_03` |

### Päť najbližších výsledkov `$geoNear`

Vzdialenosť je v metroch (`distanceMeters`):

| Poradie | `_id` (`globalid`) | `typ_uap` | Vzdialenosť |
|---:|---|---|---:|
| 1 | `{21C94B02-EE06-4D2D-9477-B2B1938BA4B5}` | `11_02` | 494.3683341721292 m |
| 2 | `{E227F75A-5210-431D-88B4-86C40548A681}` | `11_03` | 502.2314755291586 m |
| 3 | `{F5DC24C6-4C30-402D-BED3-4CF90ECF19C9}` | `11_03` | 537.9974220533619 m |
| 4 | `{64FE753E-3E73-48A2-9302-F5482322BA8B}` | `11_03` | 539.1176211338253 m |
| 5 | `{CA64DAAC-B137-4EA5-A6B8-1216C64598FD}` | `11_02` | 653.1818279021021 m |

### `explain("executionStats")`

Výstup vysvetlenia `$near` dotazu s limitom 1 000 m:

```json
{
  "stage": "GEO_NEAR_2DSPHERE",
  "indexName": "geometry_2dsphere",
  "keyPattern": {
    "geometry": "2dsphere"
  },
  "nReturned": 15,
  "totalKeysExamined": 36,
  "totalDocsExamined": 21
}
```

Plán teda použil geografický index `geometry_2dsphere`.

## Poznámky k vykonaniu

Pri prvých ručných kontrolách počtu sa v PowerShelli nesprávne escapovali
úvodzovky pre `mongosh`; príkaz skončil chybou `ReferenceError: prague is not
defined`. Nešlo o chybu MongoDB ani o neúspešný databázový test. Po úprave
príkazu na podobu uvedenú vyššie vrátil `countDocuments()` očakávaných **1 696**.
