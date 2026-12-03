. "$PSScriptRoot\common.ps1"
Set-Location $Root
$gw = Get-Gateway
$master = if ($env:LATTICE_MASTER) { $env:LATTICE_MASTER } else { "${gw}:9100" }
$name = if ($args.Count -gt 0) { $args[0] } else { $env:COMPUTERNAME }
Write-Host "Joining Lattice worker → $master as $name" -ForegroundColor Cyan
Write-Host "You will be asked how much CPU / RAM / GPU to donate (up to what this PC has)." -ForegroundColor Yellow
# Interactive consent + resource caps. Use --auto-consent only for unattended lab VMs.
$extra = @()
if ($env:LATTICE_AUTO_CONSENT -eq "1") { $extra += "--auto-consent" }
Invoke-LatticePython -m lattice.worker --master $master --kind campus --name $name --token $env:HPC_JOIN_TOKEN @extra
