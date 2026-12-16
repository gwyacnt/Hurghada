#!/bin/bash
# Keep the client alias and context consistent with the server on this machine.
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")"
runtime=$PWD/llama-vulkan
model=$PWD/models/gemma4-12b/gemma-4-12B-it-uncensored-BF16.gguf
projection=$PWD/models/gemma4-12b/mmproj-BF16.gguf
[[ -x "$runtime/llama-server" && -s "$model" && -s "$projection" ]] || exit 1
[[ ${1:-} != --check ]] || exit 0
[[ $# == 0 && -r ../data/engine.key && -s ../data/engine.key ]] || exit 2
export LD_LIBRARY_PATH="$runtime"
layers=${LOCALAI_GEMMA_LAYERS:-25}
[[ "$layers" =~ ^[0-9]{1,2}$ ]] || exit 3
exec "$runtime/llama-server" --offline --no-webui --log-disable --host 127.0.0.1 --port 18766 \
    --api-key-file "$PWD/../data/engine.key" --alias gemma-4-12b-it-uncensored-bf16 \
    --model "$model" --mmproj "$projection" --no-mmproj-offload --ctx-size 16384 --parallel 1 --threads 6 \
    --batch-size 2048 --ubatch-size 1152 --image-max-tokens 1120 \
    --device Vulkan0 --n-gpu-layers "$layers" --fit off --flash-attn on --jinja \
    --metrics --slots --no-context-shift --reasoning-format auto --reasoning-budget 2048 \
    --chat-template-kwargs '{"enable_thinking":false}'
