. "$PSScriptRoot\common.ps1"
Set-Location $Root
$gw = Get-Gateway
$master = if ($env:LATTICE_MASTER) { $env:LATTICE_MASTER } else { "${gw}:9100" }

Write-Host ""
Write-Host "Lattice USER — package a Python trainer + dataset and run it on campus workers" -ForegroundColor Cyan
Write-Host "Gateway: $master"
Write-Host ""

if ($env:LATTICE_USER) {
  $name = $env:LATTICE_USER.Trim()
} else {
  $name = (Read-Host "Display name for Topology (e.g. divy)").Trim()
}
if (-not $name) { $name = "user" }
$env:LATTICE_USER = $name

$defaultTrain = Join-Path $Root "examples\ml_load\train.py"
$defaultCsv = Join-Path $Root "examples\ml_load\data.csv"

$trainIn = (Read-Host "Path to train.py  [Enter = heavy ML demo]").Trim().Trim('"')
$csvIn = (Read-Host "Path to dataset.csv [Enter = heavy ML demo]").Trim().Trim('"')
$train = if ($trainIn) { $trainIn } else { $defaultTrain }
$csv = if ($csvIn) { $csvIn } else { $defaultCsv }

if (-not (Test-Path -LiteralPath $train)) { throw "train.py not found: $train" }
if (-not (Test-Path -LiteralPath $csv)) { throw "dataset not found: $csv" }

$label = (Read-Host "Label column name [Enter = label]").Trim()
if (-not $label) { $label = "label" }

$chunksIn = (Read-Host "Chunks / shards [Enter = 4]").Trim()
$chunks = if ($chunksIn) { [int]$chunksIn } else { 4 }

$epochsIn = (Read-Host "Epochs per shard (higher = more CPU) [Enter = 120]").Trim()
$epochs = if ($epochsIn) { [int]$epochsIn } else { 120 }

$policyIn = (Read-Host "Policy campus_only|hybrid|cloud_only [Enter = campus_only]").Trim()
$policy = if ($policyIn) { $policyIn } else { "campus_only" }

Write-Host ""
Write-Host "Uploading to engine and scheduling:" -ForegroundColor Yellow
Write-Host "  name    = $name"
Write-Host "  train   = $train"
Write-Host "  data    = $csv"
Write-Host "  label   = $label"
Write-Host "  chunks  = $chunks"
Write-Host "  epochs  = $epochs"
Write-Host "  policy  = $policy"
Write-Host "Watch Task Manager on the worker PC for CPU / memory (GPU if torch+CUDA)."
Write-Host ""

Invoke-LatticePython -m lattice.client --master $master --token $env:HPC_JOIN_TOKEN --name $name `
  --train $train --csv $csv --label $label --chunks $chunks --epochs $epochs `
  --policy $policy --deadline 900 --timeout 900 `
  --assist "Heavy ML userjob for Topology demo; prefer campus workers."
