# Neo4j – GTFS PID

Táto časť projektu vytvára v Neo4j zjednodušený orientovaný graf liniek a
zastávok PID. Uzly `Trip` ani jednotlivé časy spojov sa neukladajú.

## Vstupné dáta

Import očakáva v `neo4j/data/PID_GTFS/` jednu úplnú a vzájomne konzistentnú
GTFS distribúciu so súbormi:

- `stops.txt`
- `routes.txt`
- `route_stops.txt`
- `trips.txt`
- `transfers.txt`
- `stop_times.txt`

Súbory sú CSV s oddeľovačom čiarka. Importér číta UTF-8 aj UTF-8 s BOM.
Súbor `stop_times.txt` je v `.gitignore`, pretože je veľký; treba ho získať
samostatne pre lokálny import.

### Obnovenie chýbajúceho `stop_times.txt`

Oficiálny aktuálny archív PID je dostupný na
[`https://data.pid.cz/PID_GTFS.zip`](https://data.pid.cz/PID_GTFS.zip).
Archív sa môže priebežne meniť. Ak nemáte pôvodný archív, z ktorého pochádzajú
ostatné lokálne súbory, nepoužívajte z nového archívu iba `stop_times.txt`:
nahraďte všetkých šesť vstupných súborov naraz, aby nevznikla zmiešaná
distribúcia.

Nasledujúce príkazy stiahnu archív do dočasného priečinka a skopírujú všetkých
šesť súborov z jeho spoločného adresára:

```powershell
$zipPath = Join-Path $env:TEMP 'PID_GTFS.zip'
$extractPath = Join-Path $env:TEMP 'PID_GTFS'
Invoke-WebRequest -Uri 'https://data.pid.cz/PID_GTFS.zip' -OutFile $zipPath
Expand-Archive -LiteralPath $zipPath -DestinationPath $extractPath -Force

$gtfsRoot = (Get-ChildItem -LiteralPath $extractPath -Filter 'stops.txt' -File -Recurse | Select-Object -First 1).DirectoryName
if (-not $gtfsRoot) { throw 'Archív neobsahuje stops.txt.' }
$gtfsFiles = @('stops.txt', 'routes.txt', 'route_stops.txt', 'trips.txt', 'transfers.txt', 'stop_times.txt')
foreach ($file in $gtfsFiles) {
    $source = Join-Path $gtfsRoot $file
    if (-not (Test-Path -LiteralPath $source -PathType Leaf)) { throw "V archíve chýba $file." }
    Copy-Item -LiteralPath $source -Destination (Join-Path '.\neo4j\data\PID_GTFS' $file) -Force
}
```

Ak máte pôvodný archív tej istej distribúcie ako ostatné dáta, možno z neho
obnoviť iba chýbajúci súbor. Overte, že archív aj zvyšné vstupy majú rovnakú
verziu pred exportom.

## Spustenie na Windows PowerShelli

Príkazy spúšťajte z koreňového priečinka repozitára. Východiskové lokálne
prihlasovacie údaje sú určené iba na testovanie; pred spustením možno nastaviť
vlastné prihlasovacie údaje cez `NEO4J_AUTH`.

```powershell
if (-not $env:NEO4J_AUTH) { $env:NEO4J_AUTH = 'neo4j/upa-local-test' }
$neo4jUser, $neo4jPassword = $env:NEO4J_AUTH -split '/', 2

python -m pip install -r .\requirements.txt
docker compose up -d neo4j
docker compose ps neo4j

docker compose exec -T neo4j cypher-shell -u $neo4jUser -p $neo4jPassword -f /workspace/neo4j/schema.cypher
python -X utf8 .\neo4j\analyze_data.py
python -X utf8 .\neo4j\import_data.py
docker compose exec -T neo4j cypher-shell -u $neo4jUser -p $neo4jPassword -f /workspace/neo4j/queries.cypher
```

Importér používa oficiálny Python driver Neo4j, parametrizované dotazy a
dávkové `UNWIND`. Pred zápisom validuje všetky súbory a referencie. Súbor
`stop_times.txt` spracúva po riadkoch a overuje súvislé skupiny `trip_id` aj
striktne rastúce `stop_sequence`. `NEXT_STOP` a `SERVES` odvodzuje výhradne zo
skutočných záznamov spojov v `stop_times.txt`. Z `transfers.txt` importuje
iba všeobecné, nezakázané pravidlá bez trip ID.

Opakovaný import je idempotentný. Importér označuje uzly a vzťahy identifikátorom
snapshotu; zastarané vzťahy maže po úspešnom spracovaní a overení všetkých
očakávaných počtov. Pri neplatných vstupoch sa databázový zápis ani čistenie
nespustí. Pri chybe uprostred dávkového čistenia už môžu byť niektoré staré
vzťahy odstránené; ďalší úplný import snapshot zosúladí. Zaniknuté uzly
`Stop` a `Route` odstráni iba vtedy, keď po odstránení starých importovaných
vzťahov nemajú žiadnu väzbu. Uzly s neimportovanými väzbami ponechá.

Na testovanie zmien vstupov použite samostatnú dočasnú kópiu. Nikdy neupravujte
pôvodné súbory:

```powershell
$testDir = Join-Path $env:TEMP ('UPA-3-neo4j-test-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $testDir | Out-Null
Copy-Item -Path .\neo4j\data\PID_GTFS\*.txt -Destination $testDir

# Upravujte iba kópiu a nasmerujte importér na ňu.
python -X utf8 .\neo4j\import_data.py --data-dir $testDir

# Po teste obnovte databázu pôvodnou úplnou distribúciou.
python -X utf8 .\neo4j\import_data.py
Remove-Item -LiteralPath $testDir -Recurse -Force
```

## Model a obmedzenia

- `Stop` má jedinečný `stop_id` a zdrojové atribúty zo `stops.txt`.
- `Route` má jedinečný `route_id` a zdrojové atribúty z `routes.txt`.
- `SERVES` spája linku so zastávkou, ktorú obslúžili jej spoje.
- `NEXT_STOP` je orientovaná susednosť zastávok na konkrétnej linke a v smere;
  atribút `trip_occurrences` udáva počet pozorovaní na spojoch.
- `TRANSFER` reprezentuje iba všeobecné povolené pravidlo bez väzby na konkrétny
  spoj.

Trvalé identifikátory vzťahov sú deterministické `edge_key` hodnoty odvodené
z logických kľúčov, nie interné Neo4j ID. Model neukladá kompletné cestovné
poriadky, nezohľadňuje časovú dostupnosť spojov a neimplementuje prestupy
viazané na konkrétne spoje. `shortestPath` preto znamená iba najkratšiu
topologickú cestu podľa počtu hrán, nie garantované spojenie ani časovo
najrýchlejšiu trasu.

Podrobné príkazy a výsledky vykonaných testov sú v
[TEST_RESULTS.md](./TEST_RESULTS.md).
