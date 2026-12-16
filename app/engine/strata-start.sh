#!/bin/bash
# Keep Strata in the foreground. All data and model preparation are local to this install.
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")"
case "${1:-}" in gyro|qwen4|iq4|inkling) id=$1 ;; *) echo "Choose an installed Strata profile." >&2; exit 2 ;; esac
shift
args=()
if [[ $# = 1 && "$1" = --plan ]]; then args=(--plan --output json); elif [[ $# != 0 ]]; then exit 2; fi
runtime=$PWD
if [[ $id == iq4 || $id == inkling ]]; then
    runtime=$(readlink -e "config/$id-runtime") || { echo "Model drive unavailable." >&2; exit 3; }
    if [[ ! -O "$runtime" || ! -O "$runtime/bin/strata" || ! -O "$runtime/config/$id-run.json" ]] ||
       (( (8#$(stat -c '%a' "$runtime") & 077) != 0 )); then
        echo "External model runtime must be private and user-owned." >&2
        exit 3
    fi
fi
[[ -s "$runtime/config/$id-run.json" && -r ../data/engine.key ]] || { echo "Missing model configuration or local API credential." >&2; exit 3; }
STRATA_API_KEY=$(<../data/engine.key)
[[ ${#STRATA_API_KEY} -ge 32 && "$STRATA_API_KEY" =~ ^[a-zA-Z0-9._~-]+$ ]] || { echo "Local API credential is missing or malformed." >&2; exit 4; }
export STRATA_API_KEY STRATA_NO_ACQUIRE=1 HIP_VISIBLE_DEVICES="${STRATA_TRIAL_GPU:-0}"
cd -- "$runtime"
exec ./bin/strata serve --config "$runtime/config/$id-run.json" --host 127.0.0.1 --port 18766 --offline --shutdown-timeout 15 "${args[@]}"
