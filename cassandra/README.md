# Apache Cassandra – UPA Zadanie 3

Zaznamenané výsledky analýzy a praktických testov sú v
[TEST_RESULTS.md](./TEST_RESULTS.md).

## Spustenie na Windows PowerShelli

Príkazy spúšťajte z koreňového priečinka projektu. Spustí sa iba služba
Cassandra; existujúca MongoDB konfigurácia zostáva nezmenená.

```powershell
docker compose up -d --wait cassandra
docker compose ps cassandra
docker compose exec -T cassandra cqlsh -e "SELECT data_center, release_version FROM system.local;"
docker compose exec -T cassandra cqlsh -f /workspace/cassandra/schema.cql
.\.venv\Scripts\python.exe -m pip install -r .\requirements.txt
.\.venv\Scripts\python.exe .\cassandra\import_data.py
```

Compose používa Cassandra 5.0, lokálny DC `dc1`, replikačný faktor 1 a
pomenovaný volume `cassandra_data`. Pamäť je obmedzená na 2 GiB s heapom 1 GiB
a young generation 256 MiB. Port `9042` je publikovaný iba na
`127.0.0.1`.

Súbor `shape_Length` zo zdrojového CSV je v CQL normalizovaný na
`shape_length`; jeho hodnoty a ostatné atribúty sa kopírujú do denormalizovaných
tabuliek. Prázdne `mkn` sa v CQL ukladá ako `null` v kanonickej tabuľke
`segments_by_id`, ale nevytvára riadok v `segments_by_mkn`, kde je `mkn`
partition key.

## Kontrola počtov

```powershell
docker compose exec -T cassandra cqlsh -e "SELECT count(*) FROM prague.segments_by_id;"
docker compose exec -T cassandra cqlsh -e "SELECT count(*) FROM prague.segments_by_mkn;"
docker compose exec -T cassandra cqlsh -e "SELECT count(*) FROM prague.segments_by_type;"
```

Pri pôvodnej sade sa očakáva 50 623 riadkov v `segments_by_id`, 50 622
v `segments_by_mkn` a 50 623 v `segments_by_type` (všetky riadky majú platné
`typkomunik` aj `shape_Length`).

Opakovaný import je inkrementálny a nemení počet riadkov:

```powershell
.\.venv\Scripts\python.exe .\cassandra\import_data.py
```

## Test aktualizácií bez zmeny pôvodného CSV

Importér prijíma voliteľný `--input`; relatívna cesta sa vyhodnotí vzhľadom
na priečinok `cassandra`. Nasledujúci príklad pripraví dočasnú jednoradovú
kópiu prvého záznamu, zmení bežný atribút a všetky tri kľúče denormalizovaných
projekcií. Pôvodný CSV sa iba číta.

```powershell
$testId = '{9DF26152-3CA0-4FA2-B124-EC1C18A5CA27}'
$testRow = Import-Csv .\cassandra\data\road_segments.csv |
    Where-Object { $_.globalid -eq $testId } |
    Select-Object -First 1
$testRow.usek_naz = $testRow.usek_naz + ' [test]'
$testRow.mkn = 'NN7780'
$testRow.typkomunik = '8'
$testRow.shape_Length = '800.25'
$testRow | Export-Csv .\cassandra\_test_record.csv -NoTypeInformation -Encoding utf8
.\.venv\Scripts\python.exe .\cassandra\import_data.py --input _test_record.csv
```

Overte nový riadok a neprítomnosť pôvodných kľúčov:

```powershell
docker compose exec -T cassandra cqlsh -e "SELECT mkn, typkomunik, shape_length, usek_naz FROM prague.segments_by_id WHERE globalid = '$testId';"
docker compose exec -T cassandra cqlsh -e "SELECT globalid FROM prague.segments_by_mkn WHERE mkn = 'NN7781' AND globalid = '$testId';"
docker compose exec -T cassandra cqlsh -e "SELECT globalid FROM prague.segments_by_type WHERE typkomunik = 14 AND shape_length = 669.847562387029 AND globalid = '$testId';"
```

Na obnovenie pôvodného riadka vygenerujte druhú jednoradovú kópiu bez zmien
a importujte ju:

```powershell
$originalRow = Import-Csv .\cassandra\data\road_segments.csv |
    Where-Object { $_.globalid -eq $testId } |
    Select-Object -First 1
$originalRow | Export-Csv .\cassandra\_restore_record.csv -NoTypeInformation -Encoding utf8
.\.venv\Scripts\python.exe .\cassandra\import_data.py --input _restore_record.csv
```

Prechod `mkn` z chýbajúcej na neprázdnu hodnotu a späť možno overiť na
jedinom zdrojovom riadku s prázdnym `mkn`:

```powershell
$missingRow = Import-Csv .\cassandra\data\road_segments.csv |
    Where-Object { [string]::IsNullOrWhiteSpace($_.mkn) } |
    Select-Object -First 1
$missingId = $missingRow.globalid
$missingRow.mkn = 'NN7781'
$missingRow | Export-Csv .\cassandra\_mkn_filled.csv -NoTypeInformation -Encoding utf8
.\.venv\Scripts\python.exe .\cassandra\import_data.py --input _mkn_filled.csv
docker compose exec -T cassandra cqlsh -e "SELECT mkn FROM prague.segments_by_id WHERE globalid = '$missingId';"
docker compose exec -T cassandra cqlsh -e "SELECT globalid FROM prague.segments_by_mkn WHERE mkn = 'NN7781' AND globalid = '$missingId';"
$missingRow.mkn = ''
$missingRow | Export-Csv .\cassandra\_mkn_empty.csv -NoTypeInformation -Encoding utf8
.\.venv\Scripts\python.exe .\cassandra\import_data.py --input _mkn_empty.csv
docker compose exec -T cassandra cqlsh -e "SELECT mkn FROM prague.segments_by_id WHERE globalid = '$missingId';"
docker compose exec -T cassandra cqlsh -e "SELECT globalid FROM prague.segments_by_mkn WHERE mkn = 'NN7781' AND globalid = '$missingId';"
```

Po testoch aktualizácií znova importujte pôvodný celý súbor, aby sa obnovil
stav všetkých tabuliek:

```powershell
.\.venv\Scripts\python.exe .\cassandra\import_data.py
Remove-Item -LiteralPath .\cassandra\_test_record.csv, .\cassandra\_restore_record.csv, .\cassandra\_mkn_filled.csv, .\cassandra\_mkn_empty.csv
```

## Obnova po prerušení zápisu

Kanonická tabuľka `segments_by_id` je zdrojom predchádzajúcich kľúčových
hodnôt. Pri zmene `mkn`, `typkomunik` alebo `shape_length` importér najprv
odstráni starú reprezentáciu z príslušnej projekcie, potom zapíše kanonický
riadok a nakoniec vykoná UPSERT aktuálnych projekcií. Pri ďalšom importe
opätovne načíta každý `globalid` a vždy UPSERT-ne jeho aktuálne platné
projekcie. Ak sa beh preruší medzi samostatnými príkazmi, ďalší beh vie
pokračovať podľa kanonickej tabuľky a obnoviť chýbajúce aktuálne riadky.

Cassandra neposkytuje transakciu naprieč týmito tromi tabuľkami. Obnova preto
nie je okamžitá a vyžaduje opätovné spracovanie zdrojových záznamov. Tento
mechanizmus neodstraňuje ľubovoľné historické riadky, ktoré vznikli mimo
importéra alebo ktorých `globalid` už nie je v zdrojovom súbore; nerobí
plošné mazanie.

Nasledujúce príkazy simulujú prerušenie po odstránení starých projekcií, ale
pred aktualizáciou kanonického riadka. Opakované spracovanie pôvodného riadka
má chýbajúce projekcie doplniť:

```powershell
docker compose exec -T cassandra cqlsh -e "DELETE FROM prague.segments_by_mkn WHERE mkn = 'NN7781' AND globalid = '$testId';"
docker compose exec -T cassandra cqlsh -e "DELETE FROM prague.segments_by_type WHERE typkomunik = 14 AND shape_length = 669.847562387029 AND globalid = '$testId';"
.\.venv\Scripts\python.exe .\cassandra\import_data.py --input _restore_record.csv
docker compose exec -T cassandra cqlsh -e "SELECT globalid FROM prague.segments_by_mkn WHERE mkn = 'NN7781' AND globalid = '$testId';"
docker compose exec -T cassandra cqlsh -e "SELECT globalid FROM prague.segments_by_type WHERE typkomunik = 14 AND shape_length = 669.847562387029 AND globalid = '$testId';"
```

## Praktické dotazy

```powershell
docker compose exec -T cassandra cqlsh -f /workspace/cassandra/queries.cql
```

`segments_by_id` sa číta cez partition key `globalid`. `segments_by_mkn`
umožňuje výber celej skupiny cez partition key `mkn` a konkrétneho riadka
cez `mkn` spolu s clustering key `globalid`. `segments_by_type` rozdeľuje
riadky podľa `typkomunik` a triedi ich v partícii podľa `shape_length`
zostupne, potom podľa `globalid`; tým podporuje top-N aj rozsahové dotazy bez
`ALLOW FILTERING`.

V dátach je rozdelenie podľa `typkomunik` výrazne nerovnomerné: typ `3` tvorí
26 630 riadkov z 50 623. Táto schéma zachováva požadované efektívne dotazy
podľa typu a najväčšia partícia má v tejto sade 26 630 riadkov. Pri vyššej
záťaži treba sledovať veľkosť partície a jej vyťaženie; rozdelenie do bucketov
by vyžadovalo zlúčiť výsledky z viacerých partícií pri hľadaní globálne
najdlhších úsekov.

Testovanie je na jednom lokálnom uzle. Distribuované vlastnosti, replikácia
a stabilita `globalid` medzi budúcimi distribúciami neboli prakticky overené.

## Zastavenie služby

Zastaví sa iba Cassandra; MongoDB ani ostatné služby sa tým nezastavujú:

```powershell
docker compose stop cassandra
```
