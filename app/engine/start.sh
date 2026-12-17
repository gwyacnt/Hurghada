#!/bin/bash
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")"
if [[ ! -s ../data/engine.key ]]; then
    echo "Missing local API credential" >&2
    exit 1
fi
# Only a live, exclusively locked turn can lease the reasoning engine.
# A leftover file after a crash must never select a model by itself.
if [[ -f runtime/auto-qwen4 ]]; then
    flock -n -E 75 runtime/auto-qwen4 true || {
        if [[ $? == 75 ]]; then exec ./strata-start.sh qwen4; fi
    }
fi
case "$(readlink config.json || true)" in
    gemma.json) exec ./gemma-start.sh ;;
    llama.json) exec ./llama-start.sh ;;
    iq4.json) exec ./strata-start.sh iq4 ;;
    inkling.json) exec ./strata-start.sh inkling ;;
    gyro.json) exec ./strata-start.sh gyro ;;
    qwen4.json) exec ./strata-start.sh qwen4 ;;
    *) echo "Choose an installed engine with select.sh" >&2; exit 1 ;;
esac
