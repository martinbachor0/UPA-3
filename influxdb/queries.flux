// Počty bodov v oboch measurementoch za zachytené obdobie.
from(bucket: "air_quality")
    |> range(start: 2026-11-01T00:00:00Z, stop: 2026-12-01T00:00:00Z)
    |> filter(fn: (r) => r._measurement == "air_quality" or r._measurement == "air_quality_index")
    |> group(columns: ["_measurement"])
    |> count()
    |> yield(name: "pocet_bodov")

// História NO2 na stanici AKOBA; látka aj interval sú explicitne filtrované.
from(bucket: "air_quality")
    |> range(start: 2026-11-01T00:00:00Z, stop: 2026-12-01T00:00:00Z)
    |> filter(fn: (r) => r._measurement == "air_quality" and r._field == "value")
    |> filter(fn: (r) => r.station_id == "AKOBA" and r.component == "NO2" and r.averaged_hours == "1")
    |> keep(columns: ["_time", "_value", "station_id", "component", "averaged_hours"])
    |> yield(name: "historia_no2_akoba")

// Denný priemer PM10 pre AKOBA; tagy látky a intervalu sa nemiešajú.
from(bucket: "air_quality")
    |> range(start: 2026-11-01T00:00:00Z, stop: 2026-12-01T00:00:00Z)
    |> filter(fn: (r) => r._measurement == "air_quality" and r._field == "value")
    |> filter(fn: (r) => r.station_id == "AKOBA" and r.component == "PM10" and r.averaged_hours == "1")
    |> aggregateWindow(every: 1d, fn: mean, createEmpty: false, timeSrc: "_start")
    |> yield(name: "denny_priemer_pm10_akoba")

// Maximum PM10 v celom novembri 2026 na všetkých staniciach.
from(bucket: "air_quality")
    |> range(start: 2026-11-01T00:00:00Z, stop: 2026-12-01T00:00:00Z)
    |> filter(fn: (r) => r._measurement == "air_quality" and r._field == "value")
    |> filter(fn: (r) => r.component == "PM10" and r.averaged_hours == "1")
    |> group(columns: [])
    |> max()
    |> yield(name: "maximum_pm10_november")

// Priemerné NO2 podľa stanice; komponent a interval ostávajú pevné.
from(bucket: "air_quality")
    |> range(start: 2026-11-01T00:00:00Z, stop: 2026-12-01T00:00:00Z)
    |> filter(fn: (r) => r._measurement == "air_quality" and r._field == "value")
    |> filter(fn: (r) => r.component == "NO2" and r.averaged_hours == "1")
    |> group(columns: ["station_id"])
    |> mean()
    |> sort(columns: ["_value"], desc: true)
    |> yield(name: "priemerne_no2_podla_stanice")

// Posledné dostupné meranie každej látky pre AKOBA.
from(bucket: "air_quality")
    |> range(start: 2026-11-01T00:00:00Z, stop: 2026-12-01T00:00:00Z)
    |> filter(fn: (r) => r._measurement == "air_quality" and r._field == "value")
    |> filter(fn: (r) => r.station_id == "AKOBA" and r.averaged_hours == "1")
    |> group(columns: ["station_id", "component", "averaged_hours"])
    |> last()
    |> yield(name: "posledne_merania_akoba")

// Frekvencie kategórií indexu kvality ovzdušia.
from(bucket: "air_quality")
    |> range(start: 2026-11-01T00:00:00Z, stop: 2026-12-01T00:00:00Z)
    |> filter(fn: (r) => r._measurement == "air_quality_index" and r._field == "index")
    |> map(fn: (r) => ({r with category: r._value, row_count: 1}))
    |> group(columns: ["category"])
    |> sum(column: "row_count")
    |> keep(columns: ["category", "row_count"])
    |> yield(name: "frekvencie_indexu")
