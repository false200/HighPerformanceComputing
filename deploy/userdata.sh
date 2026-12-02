#!/bin/bash
# Gateway bootstrap (AL2023). Expects IAM role with S3/ECR/CW/Bedrock.
set -euo pipefail
REGION="${AWS_REGION:-us-east-1}"
ACCOUNT="$(aws sts get-caller-identity --query Account --output text)"
BUCKET="lattice-${ACCOUNT}-${REGION}"
TOKEN="${HPC_JOIN_TOKEN:-lattice-dev-token}"
EIP="$(curl -s http://169.254.169.254/latest/meta-data/public-ipv4 || true)"

dnf -y install git gcc-c++ python3 python3-pip libgomp docker || yum -y install git gcc-c++ python3 python3-pip docker
systemctl enable --now docker || true

cd /opt
rm -rf lattice
git clone https://github.com/false200/HighPerformanceComputing.git lattice
cd lattice
python3 -m pip install -r requirements.txt
mkdir -p bin data/logs
g++ -O2 -std=c++17 -fopenmp -Wall native/omp_kernels.cpp -o bin/omp_kernels || true

export HPC_JOIN_TOKEN="$TOKEN"
export LATTICE_S3_BUCKET="$BUCKET"
export LATTICE_ADVERTISE_HOST="$EIP"
export PYTHONPATH=/opt/lattice

CFG=config/aws.yaml
if [ ! -f "$CFG" ]; then CFG=config/default.yaml; fi
pkill -f lattice.coordinator || true
pkill -f lattice.console || true
nohup python3 -m lattice.coordinator --config "$CFG" >/var/log/lattice-coordinator.log 2>&1 &
nohup python3 -m lattice.console --master 127.0.0.1:9100 --port 8080 --token "$TOKEN" >/var/log/lattice-console.log 2>&1 &
