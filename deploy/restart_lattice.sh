#!/bin/bash
set -e
cd /opt/lattice
T=JrLm1Dq0IuMcobOCsKBhtVlR8xE4fGTw
if [ -f /opt/lattice/key/join_token.txt ]; then
  T=$(tr -d '\r\n' < /opt/lattice/key/join_token.txt)
fi
pkill -f 'python3 -m lattice.coordinator' || true
pkill -f 'python3 -m lattice.console' || true
# Kill any leftover gateway SmokePeer (no longer started)
pkill -f 'python3 -m lattice.worker --master 127.0.0.1:9100 --kind campus --name SmokePeer' || true
sleep 2
nohup python3 -m lattice.coordinator --config config/aws.yaml > /tmp/lattice-coord.log 2>&1 &
sleep 1
nohup python3 -m lattice.console --master 127.0.0.1:9100 --port 8080 --token "$T" --region us-east-1 > /tmp/lattice-console.log 2>&1 &
sleep 3
ps aux | grep -E 'lattice[.](coordinator|console|worker)' | grep -v grep
curl -s -o /tmp/status.json http://127.0.0.1:8080/api/status || true
python3 -c 'import json;d=json.load(open("/tmp/status.json"));t=d.get("topology") or {};print("workers",[w.get("name") for w in t.get("workers") or []])' || true
