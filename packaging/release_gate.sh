#!/bin/bash
# Synthetic by default. Never publishes, signs, or enables network/phone access.
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")/.."
mode=${1:---synthetic}
if [[ "$mode" != --synthetic && "$mode" != --hardware && "$mode" != --signoff ]]; then
    echo 'Usage: packaging/release_gate.sh [--synthetic | --hardware PREFIX | --signoff REPORT]' >&2
    exit 2
fi
revision=$(git rev-parse HEAD)
echo "Zawty release candidate $revision"
if [[ $mode == --signoff ]]; then
    [[ -z $(git status --porcelain) ]] || { echo 'A sign-off requires a clean release checkout.' >&2; exit 1; }
    for key in "commit=$revision" synthetic=pass fresh-install=pass chat=pass recovery=pass \
      microphone=pass phone-reconnect=pass notifications=pass images=pass video-audio=pass \
      benchmark-reviewed=pass; do
        grep -Fqx "$key" "${2:?Supply a private sign-off report}" || { echo "Missing: $key" >&2; exit 1; }
    done
    for field in operator evidence limitations; do
        grep -Eq "^$field=[^[:space:]].*" "$2" || { echo "Missing $field" >&2; exit 1; }
    done
    echo 'Manual checklist complete. Independently review its evidence before publishing.'
    exit 0
fi
prefix=${2:-"$HOME/.local/share/qwen-desk-kit"}
if [[ ! -d "$prefix/tools-venv" && -d "$prefix/LocalAI/tools-venv" ]]; then prefix="$prefix/LocalAI"; fi
[[ "$prefix" == /* && -d "$prefix/tools-venv" ]] || { echo 'Supply an absolute installed prefix with the verified offline document tools.' >&2; exit 1; }
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
(
    export HOME="$scratch"
    unset LOCALAI_ARCHIVE LOCALAI_OPENWEBUI
    ./setup --help >/dev/null
    bash -n setup
    bash -n .setup
    for script in app/*.js; do node --check "$script"; done
    (cd packaging && /usr/bin/python3 -B -m unittest discover -q)
    # Stage only the candidate manifest. Never pass the installed database,
    # credentials, preferences or home directory to the test process.
    (cd packaging && /usr/bin/python3 -B - "$scratch" <<'STAGE'
from pathlib import Path
import install,sys
install.stage(Path(sys.argv[1])/'app')
STAGE
    )
    cp -a -- "$prefix/tools-venv" "$scratch/app/"
    cp -a -- packaging "$scratch/"
    (cd "$scratch/app" && /usr/bin/python3 -B -m unittest discover -q)
    if [[ -x "$prefix/portrait-venv/bin/python" ]]; then
        (cd "$scratch/app" && "$prefix/portrait-venv/bin/python" -B -m unittest -q test_person_matte test_video_edit_worker)
    fi
)
if [[ "$mode" == --synthetic ]]; then
    echo 'Synthetic checks completed. Hardware tests and operator sign-off remain outstanding.'
    exit 0
fi
prefix=${2:?Supply the absolute lab installation path}
[[ "$prefix" == /* && -f "$prefix/.qwen-desk-kit" ]] || { echo 'Use an installed desktop.' >&2; exit 1; }
./setup --prefix "$prefix" --validate
/usr/bin/python3 -B "$prefix/benchmarks/continuity.py" qwen4-low --work "$scratch/results"
/usr/bin/python3 -B - "$scratch/results/qwen4-low-continuity.jsonl" <<'PY'
import json,sys
rows=[json.loads(line) for line in open(sys.argv[1])]
if len(rows)!=7 or any(r.get("error") for r in rows):
    raise SystemExit("Incomplete or errored history benchmark.")
print("Continuity",sum(r["passed"] for r in rows),"/",len(rows))
PY
echo 'Local benchmark finished. Review failed cases, physical devices, notification delivery and output quality before signing off.'
