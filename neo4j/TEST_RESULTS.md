# Výsledky testovania Neo4j

Výsledky v tomto súbore pochádzajú zo skutočnej analýzy lokálnych GTFS súborov
a z behov na lokálnom Neo4j serveri. Záznam nepredstavuje test distribuovaného
klastra.

## Prostredie a príkazy

- Docker image: `neo4j:5.26-community`.
- Server podľa `dbms.components()`: Neo4j Kernel `5.26.34`, Community.
- Jeden lokálny databázový server; distribuované vlastnosti neboli prakticky
  testované.
- Docker Compose služba `neo4j` bola spustená samostatne a hlásila stav
  `healthy`. Porty boli dostupné iba na `127.0.0.1:7474` a
  `127.0.0.1:7687`.
- Testovacie autentifikačné údaje: `neo4j/upa-local-test`.

Použité hlavné príkazy v PowerShelli z koreňa repozitára:

```powershell
docker compose config --quiet
docker compose up -d neo4j
docker compose ps neo4j
docker compose exec -T neo4j cypher-shell -u neo4j -p upa-local-test -f /workspace/neo4j/schema.cypher
python -X utf8 -B .\neo4j\analyze_data.py
python -X utf8 -B .\neo4j\import_data.py
docker compose exec -T neo4j cypher-shell -u neo4j -p upa-local-test -f /workspace/neo4j/queries.cypher
```

`docker compose config --quiet` skončil úspešne. Importy boli spustené cez
oficiálny Python driver Neo4j 5.28.8. Súbory boli čítané ako UTF-8 s podporou
BOM; všetkých šesť overených súborov v tejto distribúcii malo oddeľovač čiarka
a nemalo UTF-8 BOM.

## Analýza vstupnej distribúcie

| Súbor | Veľkosť v bajtoch | Záznamy | Atribúty |
|---|---:|---:|---:|
| `stops.txt` | 1 425 876 | 20 001 | 14 |
| `routes.txt` | 90 278 | 872 | 11 |
| `route_stops.txt` | 692 610 | 36 762 | 4 |
| `trips.txt` | 6 770 965 | 91 558 | 13 |
| `transfers.txt` | 882 820 | 16 051 | 7 |
| `stop_times.txt` | 125 359 472 | 1 892 062 | 13 |

`stop_times.txt` má približne 119,55 MiB. Analýza aj import ho spracovali
riadkovo, nie načítaním celého súboru do pamäte. Všetky kontrolované riadky
zodpovedali hlavičkám.

Identifikátory `stop_id`, `route_id` a `trip_id` boli úplné a jedinečné:
20 001, 872 a 91 558 unikátnych hodnôt, bez duplicitných riadkov. Kontrola
referencií medzi `trips`, `routes`, `route_stops`, `stops`, `transfers` a
`stop_times` našla nula neznámych identifikátorov. Poradie 91 558 skupín spojov
v `stop_times.txt` bolo súvislé a `stop_sequence` v každom spoji striktne
rastúce; porušení nebolo.

Pozorované chýbajúce hodnoty zahŕňali:

- `stops.txt`: 629 prázdnych `stop_name`, 17 778 `parent_station`,
  1 085 `asw_node_id` a všetkých 20 001 hodnôt `stop_url`.
- `routes.txt`: 3 prázdne `route_long_name` a 24 `route_url`.
- `trips.txt`: 82 469 `trip_short_name`, 84 449 `block_id`,
  72 `sub_agency_id` a 55 458 `headsign_icons`.
- `transfers.txt`: 16 001 prázdnych `min_transfer_time`; všetkých 50
  všeobecných pravidiel malo prázdne trip ID.
- `stop_times.txt`: 1 884 510 `stop_headsign`, 1 607 452 `stop_icons` a
  1 891 516 `headsign_icons`.

Číselné atribúty zahŕňajú napríklad súradnice `stop_lat`/`stop_lon`,
`location_type`, `route_type`, `direction_id`, `stop_sequence` a
`transfer_type`; časové GTFS polia zostávajú textové. Niektoré identifikátory
alebo kódy majú v dátach zmiešané číselné a textové tvary, preto sa
neinterpretujú automaticky ako čísla.

Rozdelenie zastávok podľa `location_type`: `0` – 18 525, `1` – 260,
`2` – 338, `3` – 629, `4` – 249. Rozdelenie liniek podľa `route_type`:
`0` – 39, `1` – 3, `2` – 97, `3` – 725, `4` – 2, `7` – 1, `11` – 5.

`parent_station` bolo vyplnené v 2 223 riadkoch a obsahovalo 382 rôznych
hodnôt; veľkosť skupín mala minimum 1, maximum 81, priemer 5,82 a medián 3.
`asw_node_id` bolo vyplnené v 18 916 riadkoch a malo 8 015 rôznych hodnôt;
veľkosti skupín: minimum 1, maximum 47, priemer 2,36 a medián 2. Ide o
užitočný doplnkový identifikátor skupiny, nie o preukázanú náhradu
`parent_station`.

`route_stops.txt` obsahovalo 1 693 dvojíc linka/smer, bez duplicitných riadkov
ani chybných `stop_sequence`; najviac zastávok v riadkoch mala linka L908
(152). Z jeho poradia vychádzalo 35 069 susedných výskytov a 35 068
jedinečných logických hrán. Porovnanie s `stop_times.txt` našlo 34 371
spoločných hrán, 697 iba v `route_stops.txt` a 10 236 iba v `stop_times.txt`.
Preto import používa na `NEXT_STOP` výhradne `stop_times.txt`.

`transfers.txt` obsahovalo 16 001 pravidiel s trip ID a 50 všeobecných
pravidiel. V tejto distribúcii neboli záznamy `transfer_type=3`. Importuje sa
50 všeobecných pravidiel; trip-špecifické pravidlá sa zámerne vynechávajú.

Očakávaný graf podľa skutočne importovaných zdrojov: 20 873 uzlov
(20 001 `Stop`, 872 `Route`) a 84 827 vzťahov (40 170 `SERVES`, 44 607
`NEXT_STOP`, 50 `TRANSFER`). Graf zámerne neobsahuje uzly spojov ani jednotlivé
časy zastávok.

## Schéma a indexy

Schéma sa aplikovala zo súboru `schema.cypher`. Overené obmedzenia:

- `stop_stop_id_unique`: unikátny `Stop.stop_id`.
- `route_route_id_unique`: unikátny `Route.route_id`.

Overený používateľský index `stop_name_index` bol typu RANGE, nad
`Stop.stop_name`, v stave `ONLINE`. Neo4j zároveň uvádzal automatické lookup
indexy a indexy vlastnené unikátnymi obmedzeniami.

Vzťahy používajú deterministický `edge_key` odvodený z logického kľúča:
`SERVES` z `(route_id, stop_id)`, `NEXT_STOP` z
`(route_id, direction_id, from_stop_id, to_stop_id)` a `TRANSFER` z
`(from_stop_id, to_stop_id, transfer_type)`. Importér nepoužíva interné Neo4j
ID ako trvalú identitu.

## Importy a kontrola idempotencie

Prvý import vytvoril:

| Typ | Vytvorené |
|---|---:|
| `Stop` | 20 001 |
| `Route` | 872 |
| `SERVES` | 40 170 |
| `NEXT_STOP` | 44 607 |
| `TRANSFER` | 50 |

Chybné záznamy: 0. Po opakovanom importe zostali počty rovnaké; vytvorené
objekty: 0, aktualizované: 0, nezmenené: 20 001 `Stop`, 872 `Route`,
40 170 `SERVES`, 44 607 `NEXT_STOP` a 50 `TRANSFER`.

Záverečný import po obnovení testovacej topológie a import z predvoleného
adresára potvrdili opäť presne tieto počty. Posledný import hlásil 0 vytvorených,
0 aktualizovaných, 0 chybných a všetky objekty nezmenené.

Nezávislá kontrola databázy po obnovení:

| Typ | Počet | Rôzne logické kľúče | Duplicity |
|---|---:|---:|---:|
| `Stop` | 20 001 | 20 001 `stop_id` | 0 |
| `Route` | 872 | 872 `route_id` | 0 |
| `SERVES` | 40 170 | 40 170 `edge_key` | 0 |
| `NEXT_STOP` | 44 607 | 44 607 `edge_key` | 0 |
| `TRANSFER` | 50 | 50 `edge_key` | 0 |

## Testy aktualizácií a zmeny topológie

Testovacie zmeny sa vykonali na dočasnej kópii GTFS dát, nie na pôvodných
súboroch:

1. Zmenil sa názov zastávky `U1Z1P` z `Boletická` na testovaciu hodnotu.
   Import obnovil názov zo zdroja a vykázal 1 aktualizovaný uzol; pôvodná
   hodnota bola následne potvrdená.
2. Pre všeobecný prestup `U142Z301 -> U142Z301` sa dočasne zmenil
   `min_transfer_time` z 240 na 241. Import vykázal 1 aktualizovaný vzťah.
   Po obnovení vstupu mal vzťah pôvodnú hodnotu 240.
3. V dočasnej kópii `stop_times.txt` sa v spoji `991_11439_260207` na
   `stop_sequence=2` zmenila zastávka z `U953Z101P` na `U1Z1P`. Import vytvoril
   2 nové a odstránil 2 zastarané `NEXT_STOP` vzťahy. Overilo sa, že testovacia
   hrana z `U1071Z102P` do `U1Z1P` už po obnovení neexistuje a pôvodná hrana
   z `U1071Z102P` do `U953Z101P` existuje.

Po obnovení pôvodného `stop_times.txt` import vytvoril 2 pôvodné susednosti,
odstránil 2 testovacie susednosti a vrátil počty na 44 607 `NEXT_STOP`,
40 170 `SERVES` a 50 `TRANSFER`. Pôvodný adresár `neo4j/data/PID_GTFS` nebol
zmenený.

## Dotazy a plán vykonania

Všetky dotazy v `queries.cypher` sa spustili bez chyby:

- `U1Z1P` sa našla ako „Boletická“ so súradnicami `50.132732, 14.513702`.
- Zastávku `U953Z102P` obsluhuje linka `L991` („A“; „Nemocnice Motol -
  Petřiny - Skalka - Depo Hostivař“).
- Nasledujúca zastávka na `L991`, smer `0`, je `U713Z102P` („Strašnická“);
  hrana mala 374 pozorovaných výskytov.
- Linky `L21` a `L4` mali 183 spoločných zastávok.
- Všeobecné prestupové pravidlá sa našli; dotaz s limitom vrátil 20 riadkov,
  celkový počet `TRANSFER` bol 50.
- Najkratšia orientovaná topologická cesta medzi `U953Z102P` a `U713Z102P`
  bola `[U953Z102P, U713Z102P]`, dĺžky jednej hrany.

Kontrola `EXPLAIN` cez driver potvrdila:

- vyhľadanie podľa `Stop.stop_name` používa `NodeIndexSeek` nad
  `stop_name_index`;
- vyhľadanie `Route.route_id` používa `NodeUniqueIndexSeek` a ďalej
  `Expand(All)` pre prechod `SERVES`.

Ide o plán databázového dotazu; výsledok `shortestPath` je iba topologický,
nie časovo najrýchlejšie ani garantované dopravné spojenie.

## Obmedzenia

Testovanie prebehlo na jednom lokálnom databázovom serveri, nie na
distribuovanom klastri. Replikácia, správanie pri výpadku uzla a ďalšie
distribuované vlastnosti neboli prakticky testované. Stabilita GTFS
identifikátorov medzi rôznymi distribúciami zatiaľ nie je potvrdená.

Aktuálna alebo novšia distribúcia PID môže mať iný obsah; pri jej použití treba
vymeniť všetkých šesť vstupných súborov naraz. Graf neobsahuje kompletné
cestovné poriadky, nezohľadňuje časovú dostupnosť spojov a neimportuje
prestupy viazané na konkrétne spoje.
