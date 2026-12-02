#!/usr/bin/env bash
set -euo pipefail
cd /opt/lattice
case "${1:-coordinator}" in
  coordinator)
    exec python3 -m lattice.coordinator --config "${LATTICE_CONFIG:-config/default.yaml}"
    ;;
  console)
    exec python3 -m lattice.console --master "${LATTICE_MASTER:-127.0.0.1:9100}" --port "${LATTICE_CONSOLE_PORT:-8080}" --token "${HPC_JOIN_TOKEN:-}"
    ;;
  worker)
    shift
    exec python3 -m lattice.worker "$@"
    ;;
  *)
    exec "$@"
    ;;
esac
