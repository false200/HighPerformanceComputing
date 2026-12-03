. "$PSScriptRoot\common.ps1"
Set-Location $Root
$gw = Get-Gateway
$master = if ($env:LATTICE_MASTER) { $env:LATTICE_MASTER } else { "${gw}:9100" }

if ($env:LATTICE_USER) {
  $name = $env:LATTICE_USER.Trim()
} else {
  $name = (Read-Host "Display name for Topology (e.g. abcd1)").Trim()
}
if (-not $name) { $name = "user" }
$env:LATTICE_USER = $name

$train = Join-Path $Root "examples\logistic_regression\train.py"
$csv = Join-Path $Root "examples\logistic_regression\data.csv"
Write-Host "Submitting userjob → $master as $name" -ForegroundColor Cyan
Invoke-LatticePython -m lattice.client --master $master --token $env:HPC_JOIN_TOKEN --name $name `
  --train $train --csv $csv --label label --chunks 4 --policy hybrid `
  --assist "Train logistic regression on exam data; finish soon."
