#!/usr/bin/env bash
# Launch QwenDive-Gateway v5.0 (0 MiB GPU CPU Gateway on :8151 HTTPS/WSS)
# Usage:
#   QWENDIVE_TOKEN=your-secret ./server/scripts/start_gateway.sh [PORT] [HOST]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

if [ -f "${REPO_ROOT}/.env" ]; then
  # Match the vLLM launcher's precedence for an explicit model override.
  model_override="${QWENDIVE_VLLM_MODEL:-}"
  set -a
  # shellcheck disable=SC1091
  source "${REPO_ROOT}/.env"
  set +a
  if [[ -n "$model_override" ]]; then
    export QWENDIVE_VLLM_MODEL="$model_override"
  fi
fi

PORT="${1:-8151}"
HOST="${2:-0.0.0.0}"
CERT_DIR="${QWENDIVE_CERT_DIR:-${REPO_ROOT}/certs}"
UVICORN_BIN="${UVICORN_BIN:-uvicorn}"

export PYTHONPATH="${REPO_ROOT}:${PYTHONPATH:-}"
export CUDA_VISIBLE_DEVICES=""
export QWENDIVE_CPU_GATEWAY="${QWENDIVE_CPU_GATEWAY:-1}"

if [ ! -f "${CERT_DIR}/server.key" ] || [ ! -f "${CERT_DIR}/server.crt" ]; then
  echo "[QwenDive] TLS certificate not found in ${CERT_DIR}. Generating self-signed cert..."
  "${SCRIPT_DIR}/generate_self_signed_cert.sh" "${CERT_DIR}"
fi

exec "${UVICORN_BIN}" server.gateway:app \
  --host "${HOST}" --port "${PORT}" \
  --ssl-keyfile "${CERT_DIR}/server.key" \
  --ssl-certfile "${CERT_DIR}/server.crt" \
  --ws-max-size 16777216 \
  --ws-per-message-deflate false
