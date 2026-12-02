$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$env:PYTHONPATH = $Root
if (-not $env:HPC_JOIN_TOKEN) { $env:HPC_JOIN_TOKEN = "lattice-dev-token" }

function Invoke-LatticePython {
  param([Parameter(ValueFromRemainingArguments = $true)][string[]]$PyArgs)
  $py = Get-Command py -ErrorAction SilentlyContinue
  if ($py) {
    & py -3.11 @PyArgs
  } else {
    & python @PyArgs
  }
}

function Get-Gateway {
  $cfg = Join-Path $Root "config\aws_gateway_local.yaml"
  if (Test-Path $cfg) {
    $m = Select-String -Path $cfg -Pattern 'gateway_public_ip:\s*"?([^"\s]+)"?'
    if ($m) { return $m.Matches.Groups[1].Value }
  }
  return "127.0.0.1"
}
