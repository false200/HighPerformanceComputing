. "$PSScriptRoot\common.ps1"
Set-Location $Root
Write-Host "Lattice HOST — coordinator + console" -ForegroundColor Cyan
Invoke-LatticePython -m pip install -r requirements.txt -q
New-Item -ItemType Directory -Force -Path bin, data\logs, data\checkpoints, data\results | Out-Null
$gpp = Get-Command g++ -ErrorAction SilentlyContinue
if ($gpp) {
  & g++ -O2 -std=c++17 -fopenmp -Wall native\omp_kernels.cpp -o bin\omp_kernels.exe
}
$cfg = Join-Path $Root "config\default.yaml"
$py = (Get-Command py -ErrorAction SilentlyContinue)
if ($py) {
  Start-Process -FilePath "py" -ArgumentList @("-3.11","-m","lattice.coordinator","--config",$cfg) -WorkingDirectory $Root
  Start-Sleep -Seconds 1
  Start-Process -FilePath "py" -ArgumentList @("-3.11","-m","lattice.console","--master","127.0.0.1:9100","--port","8080","--token",$env:HPC_JOIN_TOKEN) -WorkingDirectory $Root
} else {
  Start-Process -FilePath "python" -ArgumentList @("-m","lattice.coordinator","--config",$cfg) -WorkingDirectory $Root
  Start-Sleep -Seconds 1
  Start-Process -FilePath "python" -ArgumentList @("-m","lattice.console","--master","127.0.0.1:9100","--port","8080","--token",$env:HPC_JOIN_TOKEN) -WorkingDirectory $Root
}
Write-Host "Coordinator :9100  Console http://127.0.0.1:8080"
Write-Host "Token=$env:HPC_JOIN_TOKEN"
