# Lattice gateway deploy (us-east-1).
# Requires: AWS CLI, key/hpc-gateway.pem, Docker optional for ECR push.
param(
  [string]$Region = $(if ($env:HPC_REGION) { $env:HPC_REGION } else { "us-east-1" }),
  [string]$InstanceId = $(if ($env:HPC_INSTANCE_ID) { $env:HPC_INSTANCE_ID } else { "i-08a1861d65efccb7f" })
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

if (-not $env:HPC_JOIN_TOKEN) {
  $tokenFile = Join-Path $Root "key\join_token.txt"
  if (Test-Path $tokenFile) {
    $env:HPC_JOIN_TOKEN = (Get-Content $tokenFile -Raw).Trim()
  } else {
    $env:HPC_JOIN_TOKEN = "lattice-dev-token"
  }
}

$Account = (aws sts get-caller-identity --query Account --output text).Trim()
$Bucket = "lattice-$Account-$Region"
$Repo = "lattice-engine"
$Role = "LatticeGatewayRole"
$Profile = "LatticeGatewayProfile"
$EcrUri = "$Account.dkr.ecr.$Region.amazonaws.com/$Repo"

Write-Host "Lattice deploy  account=$Account  instance=$InstanceId  bucket=$Bucket"

# IAM
aws iam get-role --role-name $Role 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
  aws iam create-role --role-name $Role --assume-role-policy-document "file://deploy/trust_policy.json" | Out-Null
}
aws iam put-role-policy --role-name $Role --policy-name LatticeInline --policy-document "file://deploy/iam_policy.json" | Out-Null
aws iam get-instance-profile --instance-profile-name $Profile 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
  aws iam create-instance-profile --instance-profile-name $Profile | Out-Null
  aws iam add-role-to-instance-profile --instance-profile-name $Profile --role-name $Role | Out-Null
  Start-Sleep -Seconds 12
}
$assoc = aws ec2 describe-iam-instance-profile-associations --region $Region `
  --filters "Name=instance-id,Values=$InstanceId" `
  --query "IamInstanceProfileAssociations[0].AssociationId" --output text
if (-not $assoc -or $assoc -eq "None") {
  aws ec2 associate-iam-instance-profile --region $Region --instance-id $InstanceId `
    --iam-instance-profile "Name=$Profile" | Out-Null
}

# Elastic IP (EC2/VPC feature)
$eip = aws ec2 describe-addresses --region $Region --filters "Name=instance-id,Values=$InstanceId" `
  --query "Addresses[0].PublicIp" --output text
if (-not $eip -or $eip -eq "None") {
  $created = aws ec2 allocate-address --domain vpc --region $Region --output json | ConvertFrom-Json
  aws ec2 associate-address --region $Region --instance-id $InstanceId --allocation-id $created.AllocationId | Out-Null
  $eip = $created.PublicIp
}
Write-Host "Elastic IP: $eip"

# S3 + ECR
aws s3api head-bucket --bucket $Bucket 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
  aws s3api create-bucket --bucket $Bucket --region $Region | Out-Null
}
aws ecr describe-repositories --repository-names $Repo --region $Region 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
  aws ecr create-repository --repository-name $Repo --region $Region | Out-Null
}

$inst = aws ec2 describe-instances --instance-ids $InstanceId --region $Region --output json | ConvertFrom-Json
$sg = $inst.Reservations[0].Instances[0].SecurityGroups[0].GroupId
$subnet = $inst.Reservations[0].Instances[0].SubnetId
$ami = (aws ssm get-parameters --names /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64 `
  --region $Region --query "Parameters[0].Value" --output text).Trim()

@"
gateway_public_ip: `"$eip`"
gateway_instance_id: `"$InstanceId`"
gateway_region: `"$Region`"
s3_bucket: `"$Bucket`"
ecr_uri: `"$EcrUri`"
security_group: `"$sg`"
subnet: `"$subnet`"
"@ | Set-Content (Join-Path $Root "config\aws_gateway_local.yaml") -Encoding utf8

$awsYaml = @"
master:
  host: `"0.0.0.0`"
  port: 9100
  dashboard_port: 8080
  advertise_host: `"$eip`"
auth:
  require_token: true
  join_token: null
scheduling:
  heartbeat_interval_sec: 2.0
  heartbeat_timeout_sec: 8.0
  max_cloud_vms: 2
  cloud_idle_timeout_sec: 45.0
  default_deadline_sec: 300.0
  max_retries: 3
  max_running_jobs: 8
  peer_first: true
  reclaim_rate_threshold: 0.3
owner_qos:
  default_cpu_cap_threads: 0
  idle_only: false
storage:
  backend: `"s3`"
  local_root: `"data`"
  s3_bucket: `"$Bucket`"
  s3_prefix: `"lattice/`"
  s3_region: `"$Region`"
aws:
  region: `"$Region`"
  instance_id: `"$InstanceId`"
  ecr_repo: `"$Repo`"
  ecr_tag: `"latest`"
  mpi_instance_type: `"t3.small`"
  mpi_ami: `"$ami`"
  security_group: `"$sg`"
  subnet: `"$subnet`"
  key_name: `"`"
cloudwatch:
  enabled: true
  namespace: `"Lattice`"
  log_group: `"/lattice/gateway`"
bedrock:
  enabled: true
  region: `"$Region`"
  model_id: `"amazon.nova-lite-v1:0`"
workloads:
  heat2d: { grid: 128, steps: 40, tiles: 16 }
  batch: { arrays: 32, length: 100000 }
  irregular: { tasks: 24, max_work: 50000 }
  mpi_heat: { grid: 64, steps: 20 }
  mpi_matmul: { n: 256 }
logging:
  dir: `"data/logs`"
"@
[System.IO.File]::WriteAllText((Join-Path $Root "config\aws.yaml"), ($awsYaml -replace "`r`n", "`n"))

if (Get-Command docker -ErrorAction SilentlyContinue) {
  aws ecr get-login-password --region $Region | docker login --username AWS --password-stdin "$Account.dkr.ecr.$Region.amazonaws.com"
  docker build -t "${Repo}:latest" -f deploy/Dockerfile .
  docker tag "${Repo}:latest" "${EcrUri}:latest"
  docker push "${EcrUri}:latest"
}

$key = Get-ChildItem (Join-Path $Root "key\*.pem") | Select-Object -First 1
if (-not $key) { throw "Missing key/*.pem for SCP sync" }
icacls $key.FullName /inheritance:r | Out-Null
icacls $key.FullName /grant:r "${env:USERNAME}:R" | Out-Null
$ssh = @("-i", $key.FullName, "-o", "StrictHostKeyChecking=no")
$target = "ec2-user@$eip"

ssh @ssh $target "sudo mkdir -p /opt/lattice && sudo chown -R ec2-user:ec2-user /opt/lattice"
scp @ssh -r lattice native config deploy examples scripts requirements.txt consent docs README.md "${target}:/opt/lattice/"

$boot = @"
#!/bin/bash
set -euo pipefail
cd /opt/lattice
sudo dnf -y install gcc-c++ python3 python3-pip libgomp docker 2>/dev/null || true
python3 -m pip install -r requirements.txt --user
mkdir -p bin data/logs
g++ -O2 -std=c++17 -fopenmp -Wall native/omp_kernels.cpp -o bin/omp_kernels || true
pkill -f 'python3 -m lattice' || true
sleep 1
export HPC_JOIN_TOKEN='$($env:HPC_JOIN_TOKEN)'
export PYTHONPATH=/opt/lattice
export PATH=`$HOME/.local/bin:`$PATH
export AWS_REGION=$Region
nohup python3 -m lattice.coordinator --config config/aws.yaml >/tmp/lattice-coordinator.log 2>&1 &
nohup python3 -m lattice.console --master 127.0.0.1:9100 --port 8080 --token "`$HPC_JOIN_TOKEN" --region $Region >/tmp/lattice-console.log 2>&1 &
sleep 2
curl -s http://127.0.0.1:8080/api/status | head -c 200
echo
"@
$bootFile = Join-Path $env:TEMP "lattice-boot.sh"
[System.IO.File]::WriteAllText($bootFile, ($boot -replace "`r`n", "`n"))
scp @ssh $bootFile "${target}:/tmp/lattice-boot.sh"
ssh @ssh $target "bash /tmp/lattice-boot.sh"

Write-Host ""
Write-Host "Console  http://${eip}:8080"
Write-Host "Master   ${eip}:9100"
Write-Host "S3       s3://$Bucket"
Write-Host "ECR      $EcrUri"
Write-Host "Dashboard https://${Region}.console.aws.amazon.com/cloudwatch/home?region=${Region}#dashboards:name=Lattice"
