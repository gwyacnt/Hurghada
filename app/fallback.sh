#!/bin/bash
set -eu
cd "$(dirname "$0")"
backend="$HOME/.lmstudio/extensions/backends/llama.cpp-linux-x86_64-vulkan-avx2-2.23.1"
model="$HOME/.lmstudio/models/lmstudio-community/Qwen3.6-27B-GGUF"
if [ "${1:-}" = --check ]; then
  test -x "$backend/llama-server" && test -s "$model/Qwen3.6-27B-Q4_K_M.gguf" && test -s "$model/mmproj-Qwen3.6-27B-BF16.gguf"
  exit $?
fi
export LD_LIBRARY_PATH="$backend"
exec "$backend/llama-server" --model "$model/Qwen3.6-27B-Q4_K_M.gguf" --mmproj "$model/mmproj-Qwen3.6-27B-BF16.gguf" --no-mmproj-offload --device Vulkan0 --n-gpu-layers 46 --fit off --flash-attn on --ctx-size 16384 --parallel 1 --threads 6 --alias qwen-local --port 18766 --host 127.0.0.1 --no-ui --api-key-file data/engine.key --jinja --reasoning off --chat-template-kwargs '{"enable_thinking":false}' --log-disable
