#!/bin/bash
set -euo pipefail
REGION=us-east-1
ACCOUNT=431071856957
REPO=lattice-engine
ECR_URI="$ACCOUNT.dkr.ecr.$REGION.amazonaws.com/$REPO"
cd /opt/lattice
echo "Building $ECR_URI:latest from /opt/lattice ..."
sudo docker build -t "${REPO}:latest" -f deploy/Dockerfile .
sudo docker tag "${REPO}:latest" "${ECR_URI}:latest"
aws ecr get-login-password --region "$REGION" | sudo docker login --username AWS --password-stdin "$ACCOUNT.dkr.ecr.$REGION.amazonaws.com"
sudo docker push "${ECR_URI}:latest"
echo PUSHED
aws ecr describe-images --repository-name "$REPO" --region "$REGION" \
  --query "sort_by(imageDetails,& imagePushedAt)[-1].{tags:imageTags,pushed:imagePushedAt,digest:imageDigest,size:imageSizeInBytes}" \
  --output json
