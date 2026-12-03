. "$PSScriptRoot\common.ps1"
Set-Location $Root
$gw = Get-Gateway
$master = if ($env:LATTICE_MASTER) { $env:LATTICE_MASTER } else { "${gw}:9100" }

# Display name = Topology label + consent-pool donor link
if ($env:LATTICE_ACCOUNT_USER) {
  $name = $env:LATTICE_ACCOUNT_USER.Trim()
} elseif ($args.Count -gt 0 -and $args[0]) {
  $name = [string]$args[0]
} else {
  $name = (Read-Host "Display name for Topology / consent pool (e.g. donor1)").Trim()
}
if (-not $name) { $name = $env:COMPUTERNAME }
$env:LATTICE_ACCOUNT_USER = $name

Write-Host "Joining Lattice worker → $master as $name" -ForegroundColor Cyan
Write-Host "You will be asked how much CPU / RAM / GPU to donate (up to what this PC has)." -ForegroundColor Yellow
$extra = @()
if ($env:LATTICE_AUTO_CONSENT -eq "1") { $extra += "--auto-consent" }
Invoke-LatticePython -m lattice.worker --master $master --kind campus --name $name --token $env:HPC_JOIN_TOKEN @extra
