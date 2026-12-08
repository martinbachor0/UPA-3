$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "load_env.ps1")

$cliPrefix = @(
    "compose", "exec", "-T", "influxdb", "influx"
)

$authenticationArgs = @(
    "--host", "http://localhost:8086",
    "--token", $env:INFLUXDB_TOKEN
)
$organizationArgs = @("--org", $env:INFLUXDB_ORG)
$listArgs = $cliPrefix + @("bucket", "list") +
    $authenticationArgs + $organizationArgs
$listing = & docker @listArgs
if ($LASTEXITCODE -ne 0) {
    throw "Nepodarilo sa načítať zoznam bucketov cez Influx CLI."
}

$bucketPattern = "^\s*(?<id>[0-9a-fA-F]{16})\s+" +
    [regex]::Escape($env:INFLUXDB_BUCKET) + "(?:\s|$)"
$bucketLine = $listing | Where-Object { $_ -match $bucketPattern } |
    Select-Object -First 1

if (-not $bucketLine) {
    $createArgs = $cliPrefix + @(
        "bucket", "create",
        "--name", $env:INFLUXDB_BUCKET,
        "--retention", "0s"
    ) + $authenticationArgs + $organizationArgs
    & docker @createArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Vytvorenie bucketu zlyhalo."
    }

    $listing = & docker @listArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Nepodarilo sa overiť vytvorený bucket."
    }
    $bucketLine = $listing | Where-Object { $_ -match $bucketPattern } |
        Select-Object -First 1
}

if (-not $bucketLine -or $bucketLine -notmatch $bucketPattern) {
    throw "Bucket $($env:INFLUXDB_BUCKET) sa v zozname nenašiel."
}
$bucketId = [regex]::Match($bucketLine, $bucketPattern).Groups["id"].Value

$updateArgs = $cliPrefix + @(
    "bucket", "update",
    "--id", $bucketId,
    "--retention", "0s"
) + $authenticationArgs
& docker @updateArgs
if ($LASTEXITCODE -ne 0) {
    throw "Nastavenie neobmedzenej retencie zlyhalo."
}

$listing = & docker @listArgs
if ($LASTEXITCODE -ne 0) {
    throw "Nepodarilo sa načítať finálny zoznam bucketov."
}
$bucketLine = $listing | Where-Object { $_ -match $bucketPattern } |
    Select-Object -First 1
if (-not $bucketLine) {
    throw "Bucket po aktualizácii nebol nájdený."
}
Write-Output "Bucket $($env:INFLUXDB_BUCKET) v organizácii $($env:INFLUXDB_ORG) je pripravený s neobmedzenou retenciou."
