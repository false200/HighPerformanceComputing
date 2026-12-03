$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$env:PYTHONPATH = $Root

function Get-Gateway {
  $cfg = Join-Path $Root "config\aws_gateway_local.yaml"
  if (Test-Path $cfg) {
    $m = Select-String -Path $cfg -Pattern 'gateway_public_ip:\s*"?([^"\s]+)"?'
    if ($m) { return $m.Matches.Groups[1].Value }
  }
  # Live Elastic IP for the course gateway
  return "18.206.37.57"
}

function Invoke-LatticePython {
  param([Parameter(ValueFromRemainingArguments = $true)][string[]]$PyArgs)
  $py = Get-Command py -ErrorAction SilentlyContinue
  if ($py) {
    & py -3.11 @PyArgs
  } else {
    & python @PyArgs
  }
}

# Auto-load join token from key file (or keep an already-set env value)
$tokenFile = Join-Path $Root "key\join_token.txt"
if (-not $env:HPC_JOIN_TOKEN -or $env:HPC_JOIN_TOKEN -eq "lattice-dev-token") {
  if (Test-Path $tokenFile) {
    $env:HPC_JOIN_TOKEN = (Get-Content $tokenFile -Raw).Trim()
  }
}
if (-not $env:HPC_JOIN_TOKEN) {
  $env:HPC_JOIN_TOKEN = "JrLm1Dq0IuMcobOCsKBhtVlR8xE4fGTw"
}

# Default AWS gateway master if not set
if (-not $env:LATTICE_MASTER) {
  $env:LATTICE_MASTER = "$(Get-Gateway):9100"
}
