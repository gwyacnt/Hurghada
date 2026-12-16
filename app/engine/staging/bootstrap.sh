#!/bin/bash
# Standalone Strata Terminal 0.1.82 and signed AMD HIP engine installation.
# Usage: staging/bootstrap.sh [gyro|qwen4|both]. Does not fetch weights or start a model.
set -euo pipefail
umask 077
feed=${STRATA_FEED:-https://github.com/Niko1221/Strata/releases/download/v0.2.32}
case "$feed" in file://*) feed=${feed#file://} ;; esac
if [[ -d "$feed" ]]; then feed=$(cd -- "$feed" && pwd -P); fi
case "$feed" in https://*|/*) ;; *) echo "Use a signed HTTPS feed or local release directory." >&2; exit 2 ;; esac
choice=${1:-both}
case "$choice" in gyro|qwen4|both) ;; *) echo "Choose gyro, qwen4 or both." >&2; exit 2;; esac
cd -- "$(dirname -- "$0")/.."
[[ "$(uname -sm)" = "Linux x86_64" ]] || { echo "This bundle targets x86-64 Linux." >&2;exit 1; }
[[ -r /dev/kfd && -w /dev/kfd ]] || { echo "AMD /dev/kfd access is required." >&2; exit 1; }
ok=0
for node in /dev/dri/renderD*; do if [[ -r "$node" && -w "$node" ]]; then ok=1; fi; done
(( ok )) || { echo "AMD render-node access is required." >&2; exit 1; }
mkdir -p bin config cache logs runtime models state share/strata/terminal
exec 8>runtime/bootstrap.lock
flock -n 8 || { echo "Another engine setup is in progress." >&2; exit 1; }
[[ -x bin/strata ]] || { echo "The application is missing bin/strata." >&2; exit 1; }
root=share/strata/terminal/0.1.82
if [[ ! -x "$root/bin/strata" ]]; then
    file=strata-control-0.1.82-linux-x86_64.tar.gz
    if [[ "$feed" = /* ]]; then
        archive="$feed/$file"
    else
        archive="$PWD/cache/$file"
        if [[ ! -f "$archive" ]]; then
            curl -fsSL --proto '=https' --proto-redir '=https' --connect-timeout 15 --speed-limit 1 --speed-time 90 --retry 4 -C - -o "$archive.part" "${feed%/}/$file"
            mv -- "$archive.part" "$archive"
        fi
    fi
    echo "3a10b3950841a2cee7ac68306800225d0998bb2e80418929f0db58f047f2b3fa  $archive" | sha256sum --check -
    tmp=$(mktemp -d share/strata/terminal/.unpack.XXXXXXXX)
    trap 'rm -rf -- "$tmp"' EXIT
    tar -xzf "$archive" --no-same-owner -C "$tmp"
    [[ -x "$tmp/bin/strata" && ! -e "$root" ]]
    mv -T -- "$tmp" "$root"
    trap - EXIT
fi
# Strata verifies the signed feed and all engine binaries with its bundled keys.
./bin/strata update --check --no-engine --feed "$feed" --output json > logs/release-check.json
./bin/strata update --yes --want-engine --no-control --backend hip --feed "$feed"
./bin/strata components engine --full --output json > logs/engine-check.json
# A Qwen4 GGUF uses the q4_lite component, even when its executable is named strata.
# With an online feed, Strata's installer fetches the matching signed shape on demand.
if [[ "$choice" != gyro && "$feed" = /* ]]; then
    shopt -s nullglob
    packages=("$feed"/strata-q4-lite-0.1.81-linux-x86_64-hip-*.tar.gz)
    if (( ${#packages[@]} )); then
        variant=$(python3 -c 'import json;print(json.load(open("logs/engine-check.json"))["engine"]["variant"])')
        archive="$feed/strata-q4-lite-0.1.81-linux-x86_64-hip-$variant.tar.gz"
        [[ -s "$archive" ]] || { echo "Missing Qwen4 engine archive for $variant." >&2; exit 1; }
        if ! python3 -c 'import json,sys;sys.exit(not any(x["shape"]=="q4_lite" and x["usable"] for x in json.load(open("logs/engine-check.json")).get("shapes",[])))'; then
            ./bin/strata components install-file "$archive"
        fi
    fi
fi
./bin/strata components engine --full
