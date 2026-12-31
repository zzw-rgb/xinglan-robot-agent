#!/usr/bin/env bash
# Launch Qwen4-35B-A3B-FP8 Multimodal VLM Server with vLLM (TP=2, FP8 KV Cache, Prefix Caching)
# Usage:
#   MODEL_PATH=/path/to/Qwen4-35B-A3B-FP8 ./server/scripts/serve_qwen4_vlm.sh [GPU_IDS] [PORT] [TP_SIZE] [MAX_LEN]
# Example:
#   MODEL_PATH=/models/Qwen4-35B-A3B-FP8 ./server/scripts/serve_qwen4_vlm.sh 0,1 8145 2 32768
set -euo pipefail

# Honor the same served model name as the gateway, with explicit overrides first.
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
if [[ -z "${QWENDIVE_VLLM_MODEL:-}" && -f "${REPO_ROOT}/.env" ]]; then
  QWENDIVE_VLLM_MODEL="$(source "${REPO_ROOT}/.env" && printf '%s' "${QWENDIVE_VLLM_MODEL:-}")"
fi

GPU_IDS="${1:-0,1}"
PORT="${2:-8145}"
TP_SIZE="${3:-2}"
MAX_LEN="${4:-32768}"
MODEL_PATH="${MODEL_PATH:-Qwen/Qwen4-35B-A3B-FP8}"
SERVED_NAME="${QWENDIVE_VLLM_MODEL:-Qwen4-35B-A3B-FP8}"
VLLM_BIN="${VLLM_BIN:-vllm}"

export CUDA_DEVICE_ORDER=PCI_BUS_ID
export CUDA_VISIBLE_DEVICES="${GPU_IDS}"
export NCCL_IB_DISABLE="${NCCL_IB_DISABLE:-1}"

exec "${VLLM_BIN}" serve "${MODEL_PATH}" \
  --served-model-name "${SERVED_NAME}" \
  --host 127.0.0.1 \
  --port "${PORT}" \
  --tensor-parallel-size "${TP_SIZE}" \
  --trust-remote-code \
  --enable-prefix-caching \
  --kv-cache-dtype fp8 \
  --attention-config.indexer_kv_dtype fp8 \
  --limit-mm-per-prompt '{"image": 6, "video": 0}' \
  --gpu-memory-utilization 0.90 \
  --max-model-len "${MAX_LEN}"
