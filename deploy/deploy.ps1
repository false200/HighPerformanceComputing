# Lattice full AWS deploy: IAM, EIP, S3, ECR, sync + restart gateway.
param(
  [string]$Region = $(if ($env:HPC_REGION) { $env:HPC_REGION } else { "us-east-1" }),
  [string]$InstanceId = $(if ($env:HPC_INSTANCE_ID) { $env:HPC_INSTANCE_ID } else { "i-08a1861d65efccb7f" }),
  [string]$KeyName = $(if ($env:HPC_KEY_NAME) { $env:HPC_KEY_NAME } else { "" })
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

if (-not $env:HPC_JOIN_TOKEN) { $env:HPC_JOIN_TOKEN = "lattice-dev-token" }

Write-Host "=== Lattice deploy ===" -ForegroundColor Cyan
$Account = (aws sts get-caller-identity --query Account --output text).Trim()
$Bucket = "lattice-$Account-$Region"
$Repo = "lattice-engine"
$Role = "LatticeGatewayRole"
$Profile = "LatticeGatewayProfile"

Write-Host "Account=$Account Region=$Region Instance=$InstanceId Bucket=$Bucket"

# --- IAM ---
$roleExists = $true
try { aws iam get-role --role-name $Role | Out-Null } catch { $roleExists = $false }
if (-not $roleExists) {
  Write-Host "Creating IAM role $Role"
  aws iam create-role --role-name $Role --assume-role-policy-document "file://deploy/trust_policy.json" | Out-Null
  aws iam put-role-policy --role-name $Role --policy-name LatticeInline --policy-document "file://deploy/iam_policy.json" | Out-Null
  aws iam create-instance-profile --instance-profile-name $Profile | Out-Null
  aws iam add-role-to-instance-profile --instance-profile-name $Profile --role-name $Role | Out-Null
  Start-Sleep -Seconds 8
} else {
  aws iam put-role-policy --role-name $Role --policy-name LatticeInline --policy-document "file://deploy/iam_policy.json" | Out-Null
  $profExists = $true
  try { aws iam get-instance-profile --instance-profile-name $Profile | Out-Null } catch { $profExists = $false }
  if (-not $profExists) {
    aws iam create-instance-profile --instance-profile-name $Profile | Out-Null
    aws iam add-role-to-instance-profile --instance-profile-name $Profile --role-name $Role | Out-Null
    Start-Sleep -Seconds 8
  }
}

$assoc = aws ec2 describe-iam-instance-profile-associations --filters "Name=instance-id,Values=$InstanceId" --query "IamInstanceProfileAssociations[0].AssociationId" --output text --region $Region
if (-not $assoc -or $assoc -eq "None") {
  Write-Host "Attaching instance profile..."
  aws ec2 associate-iam-instance-profile --instance-id $InstanceId --iam-instance-profile Name=$Profile --region $Region | Out-Null
} else {
  Write-Host "Instance profile already associated ($assoc)"
}

# --- Elastic IP ---
$eip = aws ec2 describe-addresses --region $Region --filters "Name=instance-id,Values=$InstanceId" --query "Addresses[0].PublicIp" --output text
if (-not $eip -or $eip -eq "None") {
  $alloc = aws ec2 describe-addresses --region $Region --query "Addresses[?AssociationId==null].[AllocationId,PublicIp]" --output text
  if ($alloc) {
    $allocId = ($alloc -split "\s+")[0]
    $eip = ($alloc -split "\s+")[1]
    Write-Host "Associating existing EIP $eip"
    aws ec2 associate-address --instance-id $InstanceId --allocation-id $allocId --region $Region | Out-Null
  } else {
    Write-Host "Allocating new Elastic IP..."
    $created = aws ec2 allocate-address --domain vpc --region $Region --output json | ConvertFrom-Json
    $allocId = $created.AllocationId
    $eip = $created.PublicIp
    aws ec2 associate-address --instance-id $InstanceId --allocation-id $allocId --region $Region | Out-Null
  }
}
Write-Host "Elastic IP: $eip"

# --- S3 ---
$bucketExists = $true
try { aws s3api head-bucket --bucket $Bucket 2>$null } catch { $bucketExists = $false }
if (-not $bucketExists) {
  Write-Host "Creating S3 bucket $Bucket"
  if ($Region -eq "us-east-1") {
    aws s3api create-bucket --bucket $Bucket --region $Region | Out-Null
  } else {
    aws s3api create-bucket --bucket $Bucket --region $Region --create-bucket-configuration LocationConstraint=$Region | Out-Null
  }
}

# --- ECR ---
$repoExists = $true
try { aws ecr describe-repositories --repository-names $Repo --region $Region | Out-Null } catch { $repoExists = $false }
if (-not $repoExists) {
  aws ecr create-repository --repository-name $Repo --region $Region | Out-Null
}
$EcrUri = "$Account.dkr.ecr.$Region.amazonaws.com/$Repo"
Write-Host "ECR: $EcrUri"

$docker = Get-Command docker -ErrorAction SilentlyContinue
if ($docker) {
  aws ecr get-login-password --region $Region | docker login --username AWS --password-stdin "$Account.dkr.ecr.$Region.amazonaws.com"
  docker build -t "${Repo}:latest" -f deploy/Dockerfile .
  docker tag "${Repo}:latest" "${EcrUri}:latest"
  docker push "${EcrUri}:latest"
} else {
  Write-Host "Docker not found locally — image will be built on EC2 from git sync" -ForegroundColor Yellow
}

# --- Instance facts for config ---
$inst = aws ec2 describe-instances --instance-ids $InstanceId --region $Region --output json | ConvertFrom-Json
$sg = $inst.Reservations[0].Instances[0].SecurityGroups[0].GroupId
$subnet = $inst.Reservations[0].Instances[0].SubnetId
$ami = (aws ssm get-parameters --names /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64 --region $Region --query "Parameters[0].Value" --output text).Trim()

@"
gateway_public_ip: `"$eip`"
gateway_instance_id: `"$InstanceId`"
gateway_region: `"$Region`"
s3_bucket: `"$Bucket`"
ecr_uri: `"$EcrUri`"
security_group: `"$sg`"
subnet: `"$subnet`"
"@ | Set-Content -Path (Join-Path $Root "config\aws_gateway_local.yaml") -Encoding utf8

# Overlay AWS config used on the box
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
  key_name: `"$KeyName`"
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
$awsYaml | Set-Content -Path (Join-Path $Root "config\aws.yaml") -Encoding utf8

# Ensure SG ports
foreach ($port in 22,80,443,8080,9100,9101) {
  aws ec2 authorize-security-group-ingress --group-id $sg --protocol tcp --port $port --cidr 0.0.0.0/0 --region $Region 2>$null | Out-Null
}

# Sync code via SSM or SCP-ish: use git pull on instance through SSM
Write-Host "Syncing gateway via SSM..."
# Push repo first if possible
try {
  git add -A
  git status -sb
} catch {}

$commands = @(
  "set -e",
  "dnf -y install git gcc-c++ python3 python3-pip libgomp docker openmpi openmpi-devel caddy 2>/dev/null || yum -y install git gcc-c++ python3 python3-pip docker",
  "systemctl enable --now docker || true",
  "cd /opt",
  "if [ -d lattice/.git ]; then cd lattice && git fetch --all && git reset --hard origin/main; else rm -rf lattice; git clone https://github.com/false200/HighPerformanceComputing.git lattice; cd lattice; fi",
  "cd /opt/lattice",
  "python3 -m pip install -r requirements.txt",
  "mkdir -p bin data/logs",
  "g++ -O2 -std=c++17 -fopenmp -Wall native/omp_kernels.cpp -o bin/omp_kernels || true",
  "which mpic++ && mpic++ -O2 -std=c++17 -Wall native/mpi_kernels.cpp -o bin/mpi_kernels || true",
  "aws ecr get-login-password --region $Region | docker login --username AWS --password-stdin $Account.dkr.ecr.$Region.amazonaws.com || true",
  "docker pull ${EcrUri}:latest || true",
  "pkill -f 'lattice.coordinator' || true",
  "pkill -f 'lattice.console' || true",
  "export HPC_JOIN_TOKEN='$($env:HPC_JOIN_TOKEN)'",
  "export LATTICE_S3_BUCKET='$Bucket'",
  "export LATTICE_ADVERTISE_HOST='$eip'",
  "export PYTHONPATH=/opt/lattice",
  "nohup python3 -m lattice.coordinator --config config/aws.yaml > /var/log/lattice-coordinator.log 2>&1 &",
  "nohup python3 -m lattice.console --master 127.0.0.1:9100 --port 8080 --token `"$($env:HPC_JOIN_TOKEN)`" > /var/log/lattice-console.log 2>&1 &",
  "cat > /etc/caddy/Caddyfile <<EOF",
  "$eip.nip.io {",
  "  reverse_proxy 127.0.0.1:8080",
  "}",
  "EOF",
  "systemctl enable --now caddy || caddy run --config /etc/caddy/Caddyfile &",
  "sleep 2",
  "ss -lntp | head"
)

# Write commands to temp file for SSM
$param = @{
  commands = $commands
} | ConvertTo-Json -Compress
# SSM send-command with AWS CLI is awkward on Windows; use a here-string file
$ssmDoc = @"
{
  "commands": [
$(($commands | ForEach-Object { '    "' + ($_ -replace '\\','\\' -replace '"','\"') + '"' }) -join ",`n")
  ]
}
"@
$ssmPath = Join-Path $env:TEMP "lattice-ssm.json"
# Simpler: write a shell script and run via SSM
$remote = @"
#!/bin/bash
set -euo pipefail
dnf -y install git gcc-c++ python3 python3-pip libgomp docker 2>/dev/null || yum -y install git gcc-c++ python3 python3-pip docker
systemctl enable --now docker || true
cd /opt
if [ -d lattice/.git ]; then
  cd lattice && git fetch --all && git reset --hard origin/main
else
  rm -rf lattice
  git clone https://github.com/false200/HighPerformanceComputing.git lattice
  cd lattice
fi
cd /opt/lattice
# ensure aws.yaml present after clone — write from deploy payload
python3 -m pip install -r requirements.txt
mkdir -p bin data/logs
g++ -O2 -std=c++17 -fopenmp -Wall native/omp_kernels.cpp -o bin/omp_kernels || true
export HPC_JOIN_TOKEN='$($env:HPC_JOIN_TOKEN)'
export LATTICE_S3_BUCKET='$Bucket'
export LATTICE_ADVERTISE_HOST='$eip'
export PYTHONPATH=/opt/lattice
pkill -f 'lattice.coordinator' || true
pkill -f 'lattice.console' || true
# Write aws.yaml
cat > config/aws.yaml <<'YAML'
$awsYaml
YAML
nohup python3 -m lattice.coordinator --config config/aws.yaml > /var/log/lattice-coordinator.log 2>&1 &
nohup python3 -m lattice.console --master 127.0.0.1:9100 --port 8080 --token "`$HPC_JOIN_TOKEN" > /var/log/lattice-console.log 2>&1 &
if command -v caddy >/dev/null 2>&1; then
  mkdir -p /etc/caddy
  printf '%s\n' '$eip.nip.io {' '  reverse_proxy 127.0.0.1:8080' '}' > /etc/caddy/Caddyfile
  systemctl enable --now caddy || true
fi
sleep 2
tail -n 20 /var/log/lattice-coordinator.log || true
"@

# Prefer SCP with key if available
$key = Get-ChildItem (Join-Path $Root "key\*.pem") -ErrorAction SilentlyContinue | Select-Object -First 1
if ($key) {
  Write-Host "Uploading via SCP ($($key.Name))..."
  # Create tarball excluding heavy/irrelevant
  $tar = Join-Path $env:TEMP "lattice-sync.tgz"
  if (Get-Command tar -ErrorAction SilentlyContinue) {
    tar -czf $tar --exclude=.git --exclude=.pytest_cache --exclude=key --exclude=bin *.py lattice native config deploy examples scripts requirements.txt Host.bat Worker.bat User.bat DeployGateway.bat consent docs 2>$null
    # On Windows tar may need different excludes — sync directory with scp -r of essential dirs
  }
  $sshTarget = "ec2-user@$eip"
  $sshOpts = @("-i", $key.FullName, "-o", "StrictHostKeyChecking=no")
  # Ensure remote dir
  & ssh @sshOpts $sshTarget "sudo mkdir -p /opt/lattice && sudo chown ec2-user:ec2-user /opt/lattice"
  & scp @sshOpts -r lattice native config deploy examples scripts requirements.txt consent $sshTarget`:/opt/lattice/
  # Also copy docs README if present
  if (Test-Path README.md) { & scp @sshOpts README.md $sshTarget`:/opt/lattice/ }
  if (Test-Path docs) { & scp @sshOpts -r docs $sshTarget`:/opt/lattice/ }
  $remotePath = "/tmp/lattice-boot.sh"
  $remote | Set-Content -Path (Join-Path $env:TEMP "lattice-boot.sh") -Encoding utf8NoBOM
  # Fix aws yaml embedding - upload config/aws.yaml separately (already done)
  & scp @sshOpts (Join-Path $Root "config\aws.yaml") $sshTarget`:/opt/lattice/config/aws.yaml
  $boot = @"
#!/bin/bash
set -euo pipefail
cd /opt/lattice
sudo dnf -y install git gcc-c++ python3 python3-pip libgomp docker 2>/dev/null || sudo yum -y install git gcc-c++ python3 python3-pip docker
sudo systemctl enable --now docker || true
python3 -m pip install -r requirements.txt --user
mkdir -p bin data/logs
g++ -O2 -std=c++17 -fopenmp -Wall native/omp_kernels.cpp -o bin/omp_kernels || true
pkill -f 'lattice.coordinator' || true
pkill -f 'lattice.console' || true
export HPC_JOIN_TOKEN='$($env:HPC_JOIN_TOKEN)'
export LATTICE_S3_BUCKET='$Bucket'
export LATTICE_ADVERTISE_HOST='$eip'
export PYTHONPATH=/opt/lattice
export PATH=`$HOME/.local/bin:`$PATH
nohup python3 -m lattice.coordinator --config config/aws.yaml > /tmp/lattice-coordinator.log 2>&1 &
nohup python3 -m lattice.console --master 127.0.0.1:9100 --port 8080 --token "`$HPC_JOIN_TOKEN" > /tmp/lattice-console.log 2>&1 &
sleep 2
tail -n 30 /tmp/lattice-coordinator.log || true
curl -s http://127.0.0.1:8080/api/status | head -c 400 || true
"@
  $bootFile = Join-Path $env:TEMP "lattice-boot.sh"
  [System.IO.File]::WriteAllText($bootFile, ($boot -replace "`r`n", "`n"))
  & scp @sshOpts $bootFile $sshTarget`:/tmp/lattice-boot.sh
  & ssh @sshOpts $sshTarget "bash /tmp/lattice-boot.sh"
} else {
  Write-Host "No key/*.pem found — attempting SSM..." -ForegroundColor Yellow
  $bootFile = Join-Path $env:TEMP "lattice-boot.sh"
  [System.IO.File]::WriteAllText($bootFile, ($remote -replace "`r`n", "`n"))
  # Push aws.yaml content via git — user must push first
  Write-Host "Push code to GitHub, then SSM will clone. Running SSM..."
  $cmdId = aws ssm send-command `
    --instance-ids $InstanceId `
    --document-name "AWS-RunShellScript" `
    --parameters "commands=['bash -lc `"curl -sL https://raw.githubusercontent.com/false200/HighPerformanceComputing/main/deploy/userdata.sh | bash`"']" `
    --region $Region `
    --query "Command.CommandId" --output text
  Write-Host "SSM CommandId=$cmdId (may fail if agent missing)"
}

Write-Host ""
Write-Host "Deploy complete." -ForegroundColor Green
Write-Host "Console:  http://${eip}:8080"
Write-Host "HTTPS:    https://${eip}.nip.io  (if Caddy installed)"
Write-Host "Master:   ${eip}:9100"
Write-Host "S3:       s3://$Bucket"
Write-Host "ECR:      $EcrUri"
Write-Host "Set Worker/User to use gateway IP $eip (config/aws_gateway_local.yaml written)."
