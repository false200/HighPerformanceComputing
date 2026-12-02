. "$PSScriptRoot\common.ps1"
Set-Location $Root
$gw = Get-Gateway
$master = if ($env:LATTICE_MASTER) { $env:LATTICE_MASTER } else { "${gw}:9100" }
$name = if ($args.Count -gt 0) { $args[0] } else { $env:COMPUTERNAME }
Write-Host "Joining Lattice worker → $master as $name" -ForegroundColor Cyan
Invoke-LatticePython -m lattice.worker --master $master --kind campus --name $name --token $env:HPC_JOIN_TOKEN --auto-consent
