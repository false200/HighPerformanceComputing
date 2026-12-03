. "$PSScriptRoot\common.ps1"
Set-Location $Root
$gw = Get-Gateway
$master = if ($env:LATTICE_MASTER) { $env:LATTICE_MASTER } else { "${gw}:9100" }

Write-Host ""
Write-Host "Lattice USER — submit files to campus workers via the gateway" -ForegroundColor Cyan
Write-Host "Gateway: $master"
Write-Host ""

if ($env:LATTICE_USER) { $name = $env:LATTICE_USER.Trim() } else { $name = (Read-Host "Display name for Topology").Trim() }
if (-not $name) { $name = "user" }
$env:LATTICE_USER = $name

$jobIn = (Read-Host "Path to Python job file (.py)").Trim().Trim('"')
$dataIn = (Read-Host "Path to data file (.csv)").Trim().Trim('"')
if (-not $jobIn) { throw "Python job file path is required." }
if (-not $dataIn) { throw "Data file path is required." }
if (-not (Test-Path -LiteralPath $jobIn)) { throw "Python job file not found: $jobIn" }
if (-not (Test-Path -LiteralPath $dataIn)) { throw "Data file not found: $dataIn" }

$label = (Read-Host "Label column (if CSV has one) [Enter = label]").Trim()
if (-not $label) { $label = "label" }
$chunksIn = (Read-Host "Chunks / shards [Enter = 2]").Trim()
$chunks = if ($chunksIn) { [int]$chunksIn } else { 2 }
$policyIn = (Read-Host "Policy campus_only|hybrid|cloud_only [Enter = campus_only]").Trim()
$policy = if ($policyIn) { $policyIn } else { "campus_only" }

$epochs = if ($env:LATTICE_EPOCHS) { [int]$env:LATTICE_EPOCHS } else { 500 }
$memMb = if ($env:LATTICE_MEM_MB) { [int]$env:LATTICE_MEM_MB } else { 1024 }
$expand = if ($env:LATTICE_EXPAND) { [int]$env:LATTICE_EXPAND } else { 64 }
$duration = if ($env:LATTICE_MIN_SECONDS) { [double]$env:LATTICE_MIN_SECONDS } else { 60 }

Write-Host ""
Write-Host "Heavy burn for Task Manager (~${duration}s+ per shard, ~${memMb}MB RAM target):" -ForegroundColor Yellow
Write-Host "  job=$jobIn  data=$dataIn  chunks=$chunks  epochs=$epochs"
Write-Host "Open Task Manager on the WORKER PC now."
Write-Host ""

Invoke-LatticePython -m lattice.client --master $master --token $env:HPC_JOIN_TOKEN --name $name `
  --job $jobIn --data $dataIn --label $label --chunks $chunks `
  --epochs $epochs --mem-mb $memMb --expand $expand --duration $duration `
  --policy $policy --deadline 1200 --timeout 1200 --prefer-gpu
