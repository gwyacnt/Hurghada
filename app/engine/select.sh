#!/bin/bash
# Keep the client profile and the inference service on the same model.
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")"
service=local-ai-engine.service
available() {
    case "$1" in
      llama) [[ -s llama.json && -x llama-start.sh && -x ../fallback.sh ]] && ../fallback.sh --check ;;
      gemma) [[ -s gemma.json && -x gemma-start.sh ]] && ./gemma-start.sh --check ;;
      gyro|qwen4) [[ -s "$1.json" && -x strata-start.sh && -s "config/$1-run.json" ]] ;;
      iq4|inkling) [[ -s "$1.json" && -x strata-start.sh && -x "config/$1-runtime/bin/strata" && -s "config/$1-runtime/config/$1-run.json" ]] ;;
      *) return 1 ;;
    esac
}
if [[ ${1:-} = --list ]]; then
    for id in llama gyro qwen4 iq4 inkling gemma; do
        if available "$id"; then printf '%s\n' "$id"; fi
    done
    exit 0
fi
restart=1
if [[ ${1:-} = --no-restart ]]; then restart=0; shift; fi
if [[ $# != 1 ]] || ! available "${1:-}"; then
    echo "Choose an installed model from select.sh --list." >&2
    exit 2
fi
exec 8>runtime/select.lock
flock -w 40 8 || { echo "Another model switch is in progress." >&2; exit 3; }
target="$1.json"
previous=$(readlink config.json || true)
if [[ "$previous" = "$target" ]]; then exit 0; fi
if [[ -f config.json && ! -L config.json ]]; then
    echo "Unexpected regular config.json. Keeping the existing configuration." >&2
    exit 4
fi
replace_link() {
    ln -s -- "$1" "runtime/.config-link-$$"
    mv -Tf -- "runtime/.config-link-$$" config.json
}
active=0
if (( restart )) && systemctl --user is-active --quiet "$service"; then active=1; fi
replace_link "$target"
if (( active )); then
    if ! systemctl --user restart "$service"; then
        if [[ -n "$previous" ]]; then
            replace_link "$previous"
            systemctl --user start "$service" || true
        fi
        exit 5
    fi
fi
