# Výsledky analýzy a praktických testov Apache Cassandra

## Prostredie a konfigurácia

- Dátový súbor: `cassandra/data/road_segments.csv`; veľkosť **5 709 130 bajtov (5,44 MiB)**.
- Cassandra: **5.0.9**, spustená cez obraz `cassandra:5.0`.
- Datacenter: `dc1`; keyspace `prague` používa `NetworkTopologyStrategy` s replikačným faktorom `1` pre `dc1`.
- Služba bola zdravá a port bol publikovaný iba na `127.0.0.1:9042`.
- `docker compose config --quiet` skončil úspešne.
- Testovanie prebehlo na **jednom lokálnom databázovom uzle**. Distribuované vlastnosti neboli prakticky testované. Stabilita `globalid` medzi budúcimi distribúciami dát zatiaľ nie je potvrdená.

## Analýza zdrojového CSV

Analýza bola spustená nad pôvodným CSV. Súbor nebol upravený.

- **50 623** záznamov, **11** atribútov.
- Kódovanie **UTF-8 s BOM**, oddeľovač čiarka.
- **0** riadkov s nesúladom počtu polí.
- `objectid` a `globalid` sú úplné a jedinečné.
- Jedinou chýbajúcou/prázdnou hodnotou je `mkn` v jednom riadku.
- Číselné polia boli v CSV textovo uložené; `shape_Length` obsahuje desatinné hodnoty.

| Atribút | Typ odvodený z hodnôt CSV | Unikátne neprázdne hodnoty | Chýbajúce/prázdne |
|---|---:|---:|---:|
| `objectid` | celé číslo | 50 623 | 0 |
| `usek_naz` | text | 29 269 | 0 |
| `dalnice` | celé číslo | 2 | 0 |
| `tridasil` | celé číslo | 4 | 0 |
| `tridamk` | celé číslo | 5 | 0 |
| `typkomunik` | celé číslo | 46 | 0 |
| `globalid` | text | 50 623 | 0 |
| `id_poskyt` | celé číslo | 1 | 0 |
| `mkn` | text | 12 724 | 1 |
| `smerovost` | celé číslo | 4 | 0 |
| `shape_Length` | desatinné číslo | 50 623 | 0 |

Prvé tri záznamy, ako ich načítal analyzátor:

```text
{'objectid': '218849', 'usek_naz': 'Na Zlíchově-Podolské nábřeží', 'dalnice': '0', 'tridasil': '0', 'tridamk': '0', 'typkomunik': '14', 'globalid': '{9DF26152-3CA0-4FA2-B124-EC1C18A5CA27}', 'id_poskyt': '38', 'mkn': 'NN7781', 'smerovost': '0', 'shape_Length': '669.847562387029'}
{'objectid': '218850', 'usek_naz': 'Podolské nábřeží-Podolské nábřeží', 'dalnice': '0', 'tridasil': '0', 'tridamk': '0', 'typkomunik': '21', 'globalid': '{F5F85478-E131-4BE8-BC11-0D202D4CDC56}', 'id_poskyt': '38', 'mkn': 'NN7781', 'smerovost': '0', 'shape_Length': '22.230778851075'}
{'objectid': '218851', 'usek_naz': 'pokračování-pokračování', 'dalnice': '0', 'tridasil': '0', 'tridamk': '0', 'typkomunik': '8', 'globalid': '{452680CC-CE9C-4058-99CA-BE361B83F805}', 'id_poskyt': '38', 'mkn': 'NN7780', 'smerovost': '0', 'shape_Length': '233.793942150191'}
```

### Frekvencie kategórií

| Atribút | Hodnota: počet |
|---|---|
| `dalnice` | `0`: 50 272; `1`: 351 |
| `tridasil` | `0`: 50 002; `2`: 351; `3`: 171; `1`: 99 |
| `tridamk` | `3`: 22 600; `0`: 13 801; `2`: 6 062; `1`: 5 407; `4`: 2 753 |
| `smerovost` | `0`: 35 011; `1`: 7 124; `2`: 5 688; `3`: 2 800 |

Frekvencie `typkomunik`:

| Hodnota | Počet | Hodnota | Počet |
|---:|---:|---:|---:|
| 3 | 26 630 | 1 | 6 805 |
| 19 | 2 416 | 0 | 2 130 |
| 5 | 1 390 | 33 | 1 157 |
| 8 | 780 | 11 | 706 |
| 39 | 621 | 42 | 545 |
| 13 | 540 | 32 | 525 |
| 21 | 511 | 44 | 507 |
| 4 | 480 | 9 | 470 |
| 34 | 458 | 31 | 405 |
| 22 | 376 | 15 | 336 |
| 27 | 319 | 40 | 318 |
| 2 | 255 | 30 | 252 |
| 10 | 215 | 28 | 199 |
| 26 | 193 | 20 | 160 |
| 43 | 153 | 35 | 134 |
| 17 | 114 | 12 | 111 |
| 37 | 104 | 14 | 51 |
| 23 | 48 | 6 | 45 |
| 36 | 39 | 18 | 24 |
| 38 | 23 | 45 | 21 |
| 46 | 21 | 16 | 20 |
| 29 | 8 | 7 | 5 |
| 25 | 2 | 24 | 1 |

Analýza neobsahovala referenčný číselník, preto číselným kódom kategórií nepriraďuje neoverené významy.

### Dĺžky a potenciálne partície

Štatistiky `shape_Length` (50 623 platných hodnôt):

- minimum **2,857170**, maximum **9 138,637721**;
- priemer **153,681828**, medián **100,092401**;
- populačná smerodajná odchýlka **233,985941**;
- prvý kvartil **48,981844**, tretí kvartil **176,727890**.

Rozdelenie podľa neprázdneho `mkn`: **12 724** potenciálnych partícií, minimum 1, maximum 124 záznamov, priemer 3,978466 a medián 2. Najväčšie skupiny boli: `Pražský okruh` 124, `NN4588` 119, `NN4142` 110, `NN4619` 110, `NN4638` 105, `Malešický park` 100, `NN4569` 94, `Plzeňská` 91, `Průmyslová` 82 a `Strakonická` 80. Jeden záznam s chýbajúcim `mkn` sa preto do tabuľky s `mkn` ako partition key nezapisuje.

Rozdelenie podľa `typkomunik`: **46** potenciálnych partícií, minimum 1, maximum 26 630, priemer 1 100,5 a medián 253,5 záznamu. Desať najväčších: `3`: 26 630; `1`: 6 805; `19`: 2 416; `0`: 2 130; `5`: 1 390; `33`: 1 157; `8`: 780; `11`: 706; `39`: 621; `42`: 545. Variačný koeficient je 3,590 a pomer maximum/priemer 24,198, čo predstavuje zvýšené riziko nerovnomernosti podľa počtu riadkov. Veľkosť partícií v bajtoch ani reálna záťaž neboli merané.

## Schéma a kľúče

Všetkých 11 pôvodných atribútov je zachovaných v `segments_by_id`. Typy v CQL sú `int` pre `objectid`, `dalnice`, `tridasil`, `tridamk`, `typkomunik`, `id_poskyt` a `smerovost`; `text` pre `globalid`, `usek_naz` a `mkn`; a `double` pre normalizovaný názov `shape_length` (zdrojový názov je `shape_Length`). `globalid` je text, pretože jeho skutočné hodnoty obsahujú zložené zátvorky.

Vytvorené prístupové kľúče:

- `segments_by_id`: partition key `globalid`.
- `segments_by_mkn`: partition key `mkn`, clustering key `globalid`.
- `segments_by_type`: partition key `typkomunik`, clustering keys `shape_length DESC`, `globalid ASC`.

Neboli vytvorené sekundárne indexy; dotazy používajú partition a clustering keys. `mkn` bez hodnoty zostáva v kanonickej tabuľke ako `null`, ale nevytvára záznam v `segments_by_mkn`. Veľká partícia `typkomunik = 3` (26 630 riadkov) je ponechaná, aby sa zachoval požadovaný priamy dotaz podľa typu; pri väčšej záťaži je potrebné túto voľbu znovu posúdiť.

## Použité príkazy

Príkazy boli spúšťané z koreňa projektu vo Windows PowerShelli:

```powershell
docker compose up -d --wait cassandra
docker compose exec -T cassandra cqlsh -f /workspace/cassandra/schema.cql
.\.venv\Scripts\python.exe -X utf8 .\cassandra\analyze_data.py
.\.venv\Scripts\python.exe -X utf8 .\cassandra\import_data.py
docker compose exec -T cassandra cqlsh -f /workspace/cassandra/queries.cql
docker compose exec -T cassandra cqlsh -e "SELECT count(*) FROM prague.segments_by_id;"
docker compose exec -T cassandra cqlsh -e "SELECT count(*) FROM prague.segments_by_mkn;"
docker compose exec -T cassandra cqlsh -e "SELECT count(*) FROM prague.segments_by_type;"
docker compose exec -T cassandra cqlsh -e "SELECT data_center, release_version FROM system.local;"
docker compose exec -T cassandra cqlsh -e "SELECT replication FROM system_schema.keyspaces WHERE keyspace_name = 'prague';"
docker compose config --quiet
```

Počiatočný sériový pokus bol zastavený pre pomalý postup, keď boli v každej tabuľke po **6 850** riadkov. Po úprave na obmedzený súbežný import následný import spracoval všetkých 50 623 riadkov: **43 773 nových**, **6 850 nezmenených**, 0 zmenených a 0 chybných. Ďalšie úplné importy skončili s **50 623 nezmenenými** záznamami, 0 novými, 0 zmenenými a 0 chybnými.

## Výsledky testov importéra

Testovacie zmeny boli vykonané cez dočasné jednoradové CSV odvodené od zdroja. Pôvodný CSV sa nemenil.

| Test | Výsledok |
|---|---|
| Úplný prvý úspešný priechod po obnove importéra | 50 623 spracovaných; 43 773 nových; 6 850 nezmenených; 0 zmenených; 0 chybných |
| Opakovaný import celej sady | 50 623 nezmenených; 0 nových, zmenených alebo chybných |
| Aktualizácia `usek_naz`, `mkn`, `typkomunik` a `shape_Length` na testovacom zázname | 1 zmenený, 0 chybných; nový kľúč `NN7780` / typ `8` / dĺžka `800.25` existoval a staré kľúče `NN7781` / typ `14` / dĺžka `669.847562387029` už záznam nevracali |
| Obnovenie pôvodného testovacieho záznamu zo zdroja | 1 zmenený, 0 chybných |
| Prechod chýbajúceho `mkn` na `NN7781` a späť | každý import: 1 zmenený, 0 chybných; projekcia sa pri vyplnení objavila a po návrate na chýbajúcu hodnotu sa odstránila; kanonické `mkn` bolo `null` |
| Obnova po simulovanom prerušení | po ručnom odstránení riadka z oboch projekcií import oznámil 1 nezmenený; oba chýbajúce riadky sa znovu objavili |
| Neplatná hodnota `typkomunik = nie-cislo` | 1 spracovaný, 1 chybný, 0 nových/zmenených/nezmenených; import skončil návratovým kódom 1 |
| Záverečný úplný import po obnove testovacieho stavu | 50 623 nezmenených; 0 nových, zmenených alebo chybných |

Obnova projekcií nie je transakčná naprieč tabuľkami. Importér načíta starý kanonický záznam, odstráni staré kľúče projekcií pri zmene, zapíše kanonický záznam a následne vykoná UPSERT platných aktuálnych projekcií. Opakované spracovanie zdroja tak doplní chýbajúce aktuálne riadky. Mechanizmus nie je okamžitou transakčnou obnovou a neodstraňuje ľubovoľné historické siroty, ktoré nevznikli týmto importérom.

## Počty po všetkých testoch

Záverečný úplný import potvrdil:

| Tabuľka | Počet riadkov |
|---|---:|
| `segments_by_id` | **50 623** |
| `segments_by_mkn` | **50 622** |
| `segments_by_type` | **50 623** |

Varovanie `Aggregation query used without partition key` pri `COUNT(*)` je výstup Cassandra pri celotabuľkovom súčte; počty boli použité na jednorazové školské overenie, nie ako odporúčaný produkčný dotaz.

## Výsledky dotazov

Všetky príkazy z `cassandra/queries.cql` boli vykonané cez `cqlsh`; nepoužívajú `ALLOW FILTERING`.

1. `globalid = '{9DF26152-3CA0-4FA2-B124-EC1C18A5CA27}'` vrátil **1** záznam: `objectid=218849`, `mkn=NN7781`, `typkomunik=14`, `shape_length=669.84756`.
2. `mkn = 'NN7781'` vrátil **2** záznamy: globalid končiace `...CA27` (objectid 218849, dĺžka 669.84756) a `...DC56` (objectid 218850, dĺžka 22.23078).
3. Päť najdlhších pre `typkomunik = 3`:

| Poradie | `objectid` | `globalid` | `shape_length` |
|---:|---:|---|---:|
| 1 | 254730 | `{B4EBEB78-E82B-48D0-85CC-FEFEC1473CA5}` | 2997.51058 |
| 2 | 259296 | `{6757D43A-696E-48BC-865C-5AD954848E24}` | 2513.98394 |
| 3 | 232709 | `{8D9EC4CB-AF25-4451-90BE-B8E8CBF4CE5E}` | 2396.172 |
| 4 | 259158 | `{E2EB9DEA-CFDE-4947-B8DF-18ABE89E7643}` | 2123.2643 |
| 5 | 259335 | `{1222BF95-A884-42CE-B6F7-84919CC1561C}` | 2050.15454 |

4. Rozsah `100 <= shape_length < 500` pre `typkomunik = 3` s `LIMIT 10` vrátil 10 riadkov:

| `objectid` | `globalid` | `shape_length` |
|---:|---|---:|
| 253341 | `{A40CC6ED-3623-45EE-A0BC-626A4F0A863F}` | 499.8952 |
| 254570 | `{1945AD2F-22E6-4862-BD42-42149F7232FF}` | 499.46194 |
| 248806 | `{9B6BD42F-2536-4606-A4F0-C309675C5341}` | 499.1564 |
| 249190 | `{5ECD47B9-577E-4371-9EF5-E661CE76C812}` | 498.74744 |
| 233344 | `{8CC970A4-259F-4842-A539-B7D14B6DA929}` | 498.73373 |
| 243590 | `{847188F6-44A9-478C-8BFE-2241F0EBDF24}` | 498.54173 |
| 250650 | `{02DEEE76-19DD-415F-8CAF-6515D3A81821}` | 498.23061 |
| 241690 | `{AFD2D4C7-EE96-4D3D-A283-3085122FB730}` | 497.86769 |
| 260075 | `{951F0B20-1AD4-4509-B3F8-B7333400FAC3}` | 497.18418 |
| 252834 | `{56606E6C-2A1B-4EE5-892B-BC56AB545A14}` | 496.69886 |

Partition key určuje partíciu pre každý z týchto dotazov. Clustering keys umožňujú načítať identifikátor v rámci `mkn`, alebo zoradené a rozsahovo obmedzené hodnoty dĺžky v rámci `typkomunik`.

## Obmedzenia a stav dát

Databáza bola overená ako **jeden lokálny uzol**, nie ako distribuovaný klaster. Replikácia, zlyhanie uzla, konzistencia medzi uzlami a správanie pri distribuovanom zápise neboli testované. Stabilita `globalid` medzi aktualizáciami dát od poskytovateľa nie je potvrdená. Testovacie CSV boli odstránené; pôvodné `cassandra/data/road_segments.csv` zostalo nezmenené.
