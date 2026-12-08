# Výsledky analýzy dát kvality ovzdušia

Analýza bola spustená nad existujúcimi JSON súbormi v `influxdb/data/`.
Súbory neboli znovu sťahované ani upravované. Obdobie v metadátach je
`2026-11-01T00:00:00Z` až `2026-12-01T00:00:00Z`; čas zaznamenaného
stiahnutia je `2026-12-08T19:16:34Z`.

Použitý príkaz:

```powershell
python -X utf8 .\influxdb\analyze_data.py
```

## Súbory a štruktúra

| Súbor | Veľkosť | Záznamy/prvky | Vrchný JSON typ |
|---|---:|---:|---|
| `air_quality.json` | 3 254 209 bajtov | 9 252 | pole |
| `air_quality_stations.json` | 18 626 bajtov | 17 staníc | GeoJSON objekt |
| `componenttypes.json` | 1 227 bajtov | 8 | pole |

Historické záznamy majú štruktúru `id`, `measurement` a `updated_at`.
`measurement.components` obsahuje zložky s `type` a
`averaged_time.averaged_hours`/`value`; `measurement.AQ_hourly_index` je
kategória. Všetkých 9 252 historických záznamov malo `updated_at` ako
reťazec s tromi číslicami zlomkovej časti, teda s presnosťou na milisekundy.
Analýza zachovala pôvodné reťazce časových značiek a pri porovnávaní a výpočte
medzier pracovala s ich presnou zlomkovou hodnotou, nie so zaokrúhlením na
sekundy.

Ukážka prvého historického záznamu:

```json
{
  "id": "AKOBA",
  "measurement": {
    "AQ_hourly_index": "1A",
    "components": [
      {"averaged_time": {"averaged_hours": "1", "value": 7.3}, "type": "NOx"},
      {"averaged_time": {"averaged_hours": "1", "value": 6.5}, "type": "NO2"},
      {"averaged_time": {"averaged_hours": "1", "value": 42.5}, "type": "O3"},
      {"averaged_time": {"averaged_hours": "1", "value": 18.9}, "type": "PM10"}
    ]
  },
  "updated_at": "2026-11-01T01:50:01.027Z"
}
```

V metadátach je 17 staníc, z toho historické merania obsahujú 13. Katalóg
obsahuje 8 kódov; v novembri sa v meraniach vyskytlo 7 látok:
`CO`, `NO2`, `NOx`, `O3`, `PM10`, `PM2_5`, `SO2`. Katalógový kód `O3_Model`
sa v tomto historickom období v meraniach nevyskytol. Všetkých 33 610 hodnôt
`averaged_hours` bolo v zdroji reťazcom `"1"`. Skript podporuje aj číselné
reprezentácie a normalizuje ekvivalentné hodnoty, napríklad `"1"`, `1` a
`1.0`, na rovnaký interval.

Frekvencie kategórií `AQ_hourly_index`:

| Kategória | Počet |
|---|---:|
| `0` | 131 |
| `1A` | 5 658 |
| `1B` | 3 026 |
| `2A` | 403 |
| `2B` | 25 |
| `3A` | 9 |

## Platnosť, identita bodov a konflikty

| Meranie | Vstupy | Platné body | Unikátne kľúče | Duplicitné výskyty | Konfliktné kľúče |
|---|---:|---:|---:|---:|---:|
| `air_quality` | 33 610 zložiek | 33 610 | 33 610 | 0 | 0 |
| `air_quality_index` | 9 252 indexov | 9 252 | 9 252 | 0 | 0 |

Pri `air_quality` bol kľúč
`(station_id, component, averaged_hours, updated_at)`. Pri
`air_quality_index` bol kľúč `(station_id, updated_at)`. Všetky kontrolované
identifikačné polia, kategórie a číselné hodnoty boli platné; analýza
nezistila chýbajúce ani neplatné hodnoty. Nenašli sa ani rozdielne namerané
hodnoty s rovnakým kľúčom.

Najstaršia časová značka v pôvodnom zápise je
`2026-11-01T01:50:01.027Z`, najnovšia
`2026-11-30T23:50:01.580Z`. V dátach je 715 rôznych časových okamihov.
Historické `updated_at` v tomto endpointovom kontexte označuje čas výpočtu
indexu kvality ovzdušia; význam potvrdzuje
[poznámka k vydaniu modulu Golemio air-quality-stations v1.0.4](https://gitlab.com/operator-ict/golemio/code/modules/air-quality-stations/-/releases/v1.0.4).

## Počty časových radov a medzery

Pre intervaly sa použili zoradené, unikátne časové značky v každom rade.
Počet medzier je preto počet po sebe idúcich intervalov medzi unikátnymi
časmi daného radu. „Dlhšia medzera“ tu znamená interval väčší než 1,5-násobok
typického intervalu príslušného radu; je to štatistický príznak, nie tvrdenie
o príčine chýbajúceho merania.

### `air_quality`

- 49 radov; tag kardinality: `station_id` 13, `component` 7,
  `averaged_hours` 1.
- 33 610 bodov a 33 561 intervalov.
- Najčastejšie intervaly: 3 599,667 s (146), 3 601,668 s (140),
  3 600,18 s (98), 3 601,523 s (97), 3 600,661 s (97).
- Minimum 3 583,162 s, medián 3 600,044 s, maximum 230 401,863 s.
- 1 172 dlhších medzier naprieč 49 radmi.

| Stanica | Látka | Priemerovanie (h) | Body | Medzery | Typický interval (s) | Min (s) | Max (s) | Medián (s) | Dlhšie |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| ABREA | NO2 | 1 | 680 | 679 | 3601,668 | 3583,162 | 14399,465 | 3600,081 | 36 |
| ABREA | NOx | 1 | 680 | 679 | 3601,668 | 3583,162 | 14399,465 | 3600,081 | 36 |
| ABREA | PM10 | 1 | 712 | 711 | 3601,668 | 3583,162 | 10800,286 | 3599,975 | 5 |
| ACHOA | NO2 | 1 | 684 | 683 | 3599,667 | 3583,162 | 10799,669 | 3600,058 | 33 |
| ACHOA | NOx | 1 | 684 | 683 | 3599,667 | 3583,162 | 10799,669 | 3600,058 | 33 |
| ACHOA | PM10 | 1 | 715 | 714 | 3601,668 | 3583,162 | 10799,669 | 3599,9645 | 3 |
| AKALA | NO2 | 1 | 684 | 683 | 3599,667 | 3583,162 | 10799,669 | 3600,02 | 34 |
| AKALA | NOx | 1 | 684 | 683 | 3599,667 | 3583,162 | 10799,669 | 3600,02 | 34 |
| AKALA | PM10 | 1 | 715 | 714 | 3601,668 | 3583,162 | 10799,669 | 3599,9645 | 3 |
| AKOBA | NO2 | 1 | 679 | 678 | 3601,668 | 3583,162 | 21599,829 | 3600,057 | 35 |
| AKOBA | NOx | 1 | 679 | 678 | 3601,668 | 3583,162 | 21599,829 | 3600,057 | 35 |
| AKOBA | O3 | 1 | 674 | 673 | 3601,668 | 3583,162 | 36003,857 | 3600,124 | 33 |
| AKOBA | PM10 | 1 | 714 | 713 | 3601,668 | 3583,162 | 10799,669 | 3599,967 | 4 |
| ALEGA | CO | 1 | 681 | 680 | 3601,668 | 3583,162 | 10799,669 | 3600,0605 | 37 |
| ALEGA | NO2 | 1 | 681 | 680 | 3601,668 | 3583,162 | 10799,669 | 3600,0605 | 37 |
| ALEGA | NOx | 1 | 681 | 680 | 3601,668 | 3583,162 | 10799,669 | 3600,0605 | 37 |
| ALEGA | PM10 | 1 | 710 | 709 | 3601,668 | 3583,162 | 10802,137 | 3599,978 | 7 |
| ALEGA | PM2_5 | 1 | 710 | 709 | 3601,668 | 3583,162 | 10802,137 | 3599,978 | 7 |
| ALIBA | CO | 1 | 683 | 682 | 3601,668 | 3583,162 | 10799,669 | 3600,0505 | 34 |
| ALIBA | NO2 | 1 | 683 | 682 | 3601,668 | 3583,162 | 10799,669 | 3600,0505 | 34 |
| ALIBA | NOx | 1 | 683 | 682 | 3601,668 | 3583,162 | 10799,669 | 3600,0505 | 34 |
| ALIBA | O3 | 1 | 654 | 653 | 3601,668 | 3583,162 | 93600,467 | 3600,142 | 31 |
| ALIBA | PM10 | 1 | 715 | 714 | 3601,668 | 3583,162 | 10799,669 | 3599,9645 | 3 |
| ALIBA | PM2_5 | 1 | 715 | 714 | 3601,668 | 3583,162 | 10799,669 | 3599,9645 | 3 |
| ALIBA | SO2 | 1 | 623 | 622 | 3601,668 | 3583,162 | 230401,863 | 3600,073 | 32 |
| APRUA | NO2 | 1 | 684 | 683 | 3599,667 | 3583,162 | 10799,669 | 3600,02 | 34 |
| APRUA | NOx | 1 | 684 | 683 | 3599,667 | 3583,162 | 10799,669 | 3600,02 | 34 |
| APRUA | PM10 | 1 | 715 | 714 | 3601,668 | 3583,162 | 10799,669 | 3599,9645 | 3 |
| AREPA | NO2 | 1 | 680 | 679 | 3601,668 | 3583,162 | 17998,898 | 3600,089 | 35 |
| AREPA | NOx | 1 | 680 | 679 | 3601,668 | 3583,162 | 17998,898 | 3600,089 | 35 |
| AREPA | PM10 | 1 | 714 | 713 | 3601,668 | 3583,162 | 10799,669 | 3599,967 | 4 |
| ARIEA | NO2 | 1 | 662 | 661 | 3601,668 | 3583,162 | 71999,601 | 3600,046 | 35 |
| ARIEA | NOx | 1 | 662 | 661 | 3601,668 | 3583,162 | 71999,601 | 3600,046 | 35 |
| ARIEA | O3 | 1 | 665 | 664 | 3599,667 | 3583,162 | 75600,839 | 3600,0505 | 34 |
| ARIEA | PM10 | 1 | 695 | 694 | 3601,668 | 3583,162 | 71999,601 | 3599,9645 | 5 |
| ARIEA | PM2_5 | 1 | 695 | 694 | 3601,668 | 3583,162 | 71999,601 | 3599,9645 | 5 |
| ARIEA | SO2 | 1 | 663 | 662 | 3601,668 | 3583,162 | 71999,601 | 3600,0505 | 36 |
| ASTOA | O3 | 1 | 681 | 680 | 3601,668 | 3583,162 | 32397,858 | 3600,1155 | 30 |
| ASTOA | PM10 | 1 | 715 | 714 | 3601,668 | 3583,162 | 10799,669 | 3599,9645 | 3 |
| ASTOA | PM2_5 | 1 | 715 | 714 | 3601,668 | 3583,162 | 10799,669 | 3599,9645 | 3 |
| ASUCA | O3 | 1 | 684 | 683 | 3601,668 | 3583,162 | 10799,669 | 3600,063 | 34 |
| ASUCA | PM10 | 1 | 604 | 603 | 3601,668 | 3589,696 | 10799,669 | 3599,978 | 3 |
| AVRSA | NO2 | 1 | 674 | 673 | 3601,668 | 3583,162 | 28800,313 | 3600,076 | 36 |
| AVRSA | NOx | 1 | 674 | 673 | 3601,668 | 3583,162 | 28800,313 | 3600,076 | 36 |
| AVRSA | PM10 | 1 | 709 | 708 | 3601,668 | 3583,162 | 21598,458 | 3599,9765 | 5 |
| AVYNA | NO2 | 1 | 680 | 679 | 3601,668 | 3583,162 | 18001,21 | 3600,07 | 35 |
| AVYNA | NOx | 1 | 680 | 679 | 3601,668 | 3583,162 | 18001,21 | 3600,07 | 35 |
| AVYNA | O3 | 1 | 680 | 679 | 3601,668 | 3583,162 | 14403,094 | 3600,063 | 33 |
| AVYNA | PM10 | 1 | 712 | 711 | 3601,668 | 3583,162 | 14403,094 | 3599,967 | 4 |

### `air_quality_index`

- 13 radov, tag kardinality `station_id` 13.
- 9 252 bodov a 9 239 intervalov.
- Najčastejšie intervaly: 3 601,668 s (39), 3 599,667 s (39),
  3 600,544 s (26), 3 597,297 s (26), 3 599,944 s (26).
- Minimum 3 583,162 s, medián 3 599,967 s, maximum 71 999,601 s.
- 57 dlhších medzier naprieč 13 radmi.

| Stanica | Body | Medzery | Typický interval (s) | Min (s) | Max (s) | Medián (s) | Dlhšie |
|---|---:|---:|---:|---:|---:|---:|---:|
| ABREA | 712 | 711 | 3601,668 | 3583,162 | 10800,286 | 3599,975 | 5 |
| ACHOA | 715 | 714 | 3601,668 | 3583,162 | 10799,669 | 3599,9645 | 3 |
| AKALA | 715 | 714 | 3601,668 | 3583,162 | 10799,669 | 3599,9645 | 3 |
| AKOBA | 714 | 713 | 3601,668 | 3583,162 | 10799,669 | 3599,967 | 4 |
| ALEGA | 712 | 711 | 3601,668 | 3583,162 | 10799,669 | 3599,975 | 6 |
| ALIBA | 715 | 714 | 3601,668 | 3583,162 | 10799,669 | 3599,9645 | 3 |
| APRUA | 715 | 714 | 3601,668 | 3583,162 | 10799,669 | 3599,9645 | 3 |
| AREPA | 714 | 713 | 3601,668 | 3583,162 | 10799,669 | 3599,967 | 4 |
| ARIEA | 695 | 694 | 3601,668 | 3583,162 | 71999,601 | 3599,9645 | 5 |
| ASTOA | 715 | 714 | 3601,668 | 3583,162 | 10799,669 | 3599,9645 | 3 |
| ASUCA | 709 | 708 | 3601,668 | 3583,162 | 10799,669 | 3599,978 | 9 |
| AVRSA | 709 | 708 | 3601,668 | 3583,162 | 21598,458 | 3599,9765 | 5 |
| AVYNA | 712 | 711 | 3601,668 | 3583,162 | 14403,094 | 3599,967 | 4 |

## Štatistiky hodnôt látok

| Látka | Počet | Minimum | Maximum | Priemer | Medián |
|---|---:|---:|---:|---:|---:|
| CO | 1 364 | 319 | 1 139 | 541,518 | 501 |
| NO2 | 7 471 | 1 | 93,7 | 21,6878 | 19,1 |
| NOx | 7 471 | 1 | 387 | 37,5616 | 24,9 |
| O3 | 4 038 | 1 | 512,7 | 34,9034 | 34,7 |
| PM10 | 9 145 | 1 | 167,4 | 19,7191 | 17 |
| PM2_5 | 2 835 | 1 | 61,9 | 14,4653 | 12 |
| SO2 | 1 286 | 1,3 | 181,4 | 4,75117 | 4,5 |

Katalóg látok uvádza pre všetky uvedené merania jednotku µg/m³.

## Odporúčaný InfluxDB model a očakávané body

### Measurement `air_quality`

- Tags: `station_id`, `component`, `averaged_hours` (v InfluxDB ako textové tagy).
- Field: `value` (číselná nameraná hodnota).
- Timestamp: pôvodný `updated_at`.
- Pozorované kardinality tagov: `station_id=13`, `component=7`,
  `averaged_hours=1`.
- 49 časových radov a **33 610 očakávaných unikátnych bodov**.

### Measurement `air_quality_index`

- Tag: `station_id`.
- Field: `index` ako reťazec kategórie `AQ_hourly_index`.
- Timestamp: pôvodný `updated_at`.
- Kardinalita tagu `station_id=13`.
- **9 252 očakávaných unikátnych bodov**.

Oba návrhy zachovávajú existujúce časové značky na milisekundovú presnosť.
Oddelený measurement pre index ponecháva kategórie ako `1A` a `2B` textovými
field hodnotami a nepredstiera, že ide o číselnú škálu.
