# MongoDB – UPA Zadanie 3

Táto časť používa MongoDB 8.0, kolekciu `prague.public_spaces` a súbor
`data/public_spaces.geojson`. MongoDB počúva iba na localhoste; jej databázové
údaje sa ukladajú do pomenovaného Docker volume.

## Spustenie a príprava

Príkazy spúšťajte v PowerShelli z koreňového priečinka projektu:

```powershell
docker compose up -d --wait mongodb
docker compose ps
docker compose exec -T mongodb mongosh --quiet --file /workspace/mongodb/schema.js
```

Vytvorte alebo použite virtuálne prostredie a nainštalujte závislosť:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\requirements.txt
```

Ak už `.venv` existuje, príkaz na jeho vytvorenie možno preskočiť.

## Import a overenie opakovateľnosti

Prvý import vloží záznamy; ďalší import nahradí dokumenty s rovnakým `_id`
a nevytvorí duplicity:

```powershell
.\.venv\Scripts\python.exe .\mongodb\import_data.py
docker compose exec -T mongodb mongosh --quiet --eval "db.getSiblingDB('prague').public_spaces.countDocuments()"
.\.venv\Scripts\python.exe .\mongodb\import_data.py
docker compose exec -T mongodb mongosh --quiet --eval "db.getSiblingDB('prague').public_spaces.countDocuments()"
```

Po oboch importoch má počet dokumentov byť `1696`. Importér vypíše počet
vložených, aktualizovaných, nezmenených a chybných záznamov.

Nasledujúci test zmení v databáze atribút prvého záznamu, spustí import znova
a overí počet dokumentov aj obnovenú pôvodnú hodnotu. Zdrojový GeoJSON nemení:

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

## Dotazy a geografický index

Skript vypíše celkový počet, počty podľa `typ_uap`, výsledky okolia do
1 000 metrov, päť najbližších objektov s odstupom v metroch a plán dotazu:

```powershell
docker compose exec -T mongodb mongosh --quiet --file /workspace/mongodb/queries.js
```

V pláne geografického dotazu skontrolujte `GEO_NEAR_2DSPHERE` a názov indexu
`geometry_2dsphere`.

## Zastavenie

Zastavenie kontajnera ponechá pomenovaný volume zachovaný:

```powershell
docker compose down
```

Na odstránenie databázových dát je potrebné explicitne odstrániť aj volume:

```powershell
docker compose down --volumes
```
