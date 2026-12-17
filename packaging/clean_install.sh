#!/bin/bash
# This opt-in test installs Hurghada on the lab account. It never resets an existing installation.
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")/.."
if [[ $# != 1 || $1 != --install-on-clean-host ]]; then
    echo 'Usage on a fresh Debian 13 AMD lab workstation: packaging/clean_install.sh --install-on-clean-host' >&2
    exit 2
fi
for path in "$HOME/.local/share/qwen-desk-kit" "$HOME/.local/share/applications/org.localai.Workspace.desktop" \
        "$HOME/.config/systemd/user/local-ai.service" "$HOME/.config/systemd/user/local-ai-engine.service"; do
    if [[ -e "$path" || -L "$path" ]]; then echo "Existing installation found. Keeping $path." >&2; exit 1; fi
done
if [[ -n $(git status --porcelain) ]]; then echo 'Use a clean release checkout.' >&2; exit 1; fi
echo "Testing $(git rev-parse HEAD) on $(uname -m)"
./setup
./setup --check
packaging/release_gate.sh --hardware "$HOME/.local/share/qwen-desk-kit"
