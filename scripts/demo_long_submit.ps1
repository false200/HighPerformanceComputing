. "$PSScriptRoot\common.ps1"
Set-Location $Root
$gw = Get-Gateway
$master = if ($env:LATTICE_MASTER) { $env:LATTICE_MASTER } else { "${gw}:9100" }
$name = if ($env:LATTICE_USER) { $env:LATTICE_USER } else { "demo-user" }
# 4 shards x 35s ≈ 2+ minutes on a single campus worker
$chunks = if ($env:LATTICE_DEMO_CHUNKS) { [int]$env:LATTICE_DEMO_CHUNKS } else { 4 }
$duration = if ($env:LATTICE_DEMO_DURATION) { [double]$env:LATTICE_DEMO_DURATION } else { 35 }
$train = Join-Path $Root "examples\demo_long_job\train.py"
$csv = Join-Path $Root "examples\demo_long_job\data.csv"
Write-Host "Submitting ~$([int]($chunks * $duration))s demo job → $master ($chunks shards x ${duration}s)" -ForegroundColor Cyan
Invoke-LatticePython -m lattice.client --master $master --token $env:HPC_JOIN_TOKEN --name $name `
  --train $train --csv $csv --label label --chunks $chunks --policy campus_only `
  --duration $duration --deadline 600 --timeout 500 `
  --assist "Long demo job for Topology traffic; keep campus workers busy."
