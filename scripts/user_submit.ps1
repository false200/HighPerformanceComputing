. "$PSScriptRoot\common.ps1"
Set-Location $Root
$gw = Get-Gateway
$master = if ($env:LATTICE_MASTER) { $env:LATTICE_MASTER } else { "${gw}:9100" }

Write-Host ""
Write-Host "Lattice USER — submit files to campus workers via the gateway" -ForegroundColor Cyan
Write-Host "Gateway: $master"
Write-Host ""

if ($env:LATTICE_USER) {
  $name = $env:LATTICE_USER.Trim()
} else {
  $name = (Read-Host "Display name for Topology").Trim()
}
if (-not $name) { $name = "user" }
$env:LATTICE_USER = $name

# General paths — any Python job module + any CSV/data file
$jobIn = (Read-Host "Path to Python job file (.py)").Trim().Trim('"')
$dataIn = (Read-Host "Path to data file (.csv)").Trim().Trim('"')

if (-not $jobIn) { throw "Python job file path is required." }
if (-not $dataIn) { throw "Data file path is required." }
if (-not (Test-Path -LiteralPath $jobIn)) { throw "Python job file not found: $jobIn" }
if (-not (Test-Path -LiteralPath $dataIn)) { throw "Data file not found: $dataIn" }

$label = (Read-Host "Label column (if CSV has one) [Enter = label]").Trim()
if (-not $label) { $label = "label" }

$chunksIn = (Read-Host "Chunks / shards [Enter = 4]").Trim()
$chunks = if ($chunksIn) { [int]$chunksIn } else { 4 }

$secIn = (Read-Host "Seconds of work PER shard [Enter = 90]").Trim()
$secs = if ($secIn) { [double]$secIn } else { 90 }
if ($secs -lt 15) { $secs = 15 }

$epochsIn = (Read-Host "Epochs per round [Enter = 200]").Trim()
$epochs = if ($epochsIn) { [int]$epochsIn } else { 200 }

$policyIn = (Read-Host "Policy campus_only|hybrid|cloud_only [Enter = campus_only]").Trim()
$policy = if ($policyIn) { $policyIn } else { "campus_only" }

$est = [int]($chunks * $secs)
Write-Host ""
Write-Host "Packaging and submitting to workers:" -ForegroundColor Yellow
Write-Host "  name    = $name"
Write-Host "  job     = $jobIn"
Write-Host "  data    = $dataIn"
Write-Host "  chunks  = $chunks"
Write-Host "  sec/shard = $secs  (~${est}s total on one worker)"
Write-Host "  epochs  = $epochs"
Write-Host "  policy  = $policy"
Write-Host ""

Invoke-LatticePython -m lattice.client --master $master --token $env:HPC_JOIN_TOKEN --name $name `
  --job $jobIn --data $dataIn --label $label --chunks $chunks --epochs $epochs `
  --duration $secs --policy $policy --deadline 1200 --timeout 1200
