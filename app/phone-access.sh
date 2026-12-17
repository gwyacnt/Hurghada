#!/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"

show_notes() {
    cat <<'HELP'
Hurghada phone access

Run this script in your own terminal. It offers separate, optional admin steps
for the firmware wake check and the guarded shutdown service. Use --headless
to configure the guard after pairing, or repeat it after changing relay settings.

A pre-login user service requires the workspace and home directory to be
available before login. A locked, separately encrypted home can prevent this.
User lingering keeps that account's enabled user services running after logout.

The root helper accepts only the enrolled local-ai.service user through a Unix
socket. A matching root-confirmed LAN boot or signed relay request must arrive
near boot. No action is taken on ordinary startup, a local login, a shutdown
inhibitor, failure of a safety check or a lost desktop-app heartbeat. Twenty
minutes of inactivity must pass. Do not start the helper on an ordinary boot.

For a separate relay, prepare its profile first, then enroll the guard. Use the
root-only /etc/local-ai-power/relay.json for the relay installation instead of
the earlier unprivileged export. Transfer it directly through a trusted admin
channel. Keep it private and do not save it to the desktop account. Re-enrolling
rotates this key. Update the relay again after each enrollment.

Run with --remove-headless to stop and remove the guard and its private config.
The firmware-only check can be removed separately with --remove-wake-check.
Removal does not disable pre-existing user services or lingering. To undo those
changes only if setup enabled them for you, use these commands in your account:
  systemctl --user disable local-ai.service
  sudo loginctl disable-linger "$(id -u)"
HELP
}

firmware_setup() {
    sudo /usr/bin/install -d -o root -g root -m 755 /usr/local/lib/local-ai
    sudo /usr/bin/install -m 644 -o root -g root wake-proof.py /usr/local/lib/local-ai/wake-proof.py
    sudo /usr/bin/install -m 644 -o root -g root local-ai-wake-proof.service /etc/systemd/system/local-ai-wake-proof.service
    sudo /usr/bin/systemctl daemon-reload
    sudo /usr/bin/systemctl enable local-ai-wake-proof.service
}

headless_setup() {
    [[ -s data/phone/pairing.json ]] || { echo 'Pair this PC first.' >&2; exit 1; }
    show_notes
    printf '\nCurrent user service and linger state\n'
    /usr/bin/systemctl --user is-enabled local-ai.service || true
    /usr/bin/loginctl show-user "$(id -u)" -p Linger
    read -rp 'Install or update the restricted root guard, enable the user service and allow lingering? [y/N] ' choice
    [[ "$choice" == y || "$choice" == Y ]] || return 0
    sudo -v
    firmware_setup
    sudo /usr/bin/install -m 644 -o root -g root headless_power.py /usr/local/lib/local-ai/headless_power.py
    sudo /usr/bin/install -m 644 -o root -g root local-ai-headless-power.service /etc/systemd/system/local-ai-headless-power.service
    # Neither the chat token nor arbitrary file paths are passed to root.
    /usr/bin/python3 -B mobile.py --headless-profile |
        sudo /usr/bin/python3 -I -S -B /usr/local/lib/local-ai/headless_power.py --enroll
    sudo /usr/bin/systemctl daemon-reload
    # Enable for the next boot. Never arm this running session.
    sudo /usr/bin/systemctl enable local-ai-headless-power.service
    /usr/bin/systemctl --user enable --now local-ai.service
    if [[ "$(/usr/bin/loginctl show-user "$(id -u)" -p Linger --value)" != yes ]]; then
        sudo /usr/bin/loginctl enable-linger "$(id -u)"
    fi
    echo 'The guard will check for a verified wake on the next boot.'
}

case "${1:-}" in
    --help|-h) show_notes; exit 0 ;;
    --headless) headless_setup; exit 0 ;;
    --remove-headless)
        read -rp 'Remove the guarded shutdown service and its root-only relay configuration? [y/N] ' choice
        [[ "$choice" == y || "$choice" == Y ]] || exit 0
        sudo /usr/bin/systemctl disable --now local-ai-headless-power.service
        sudo /usr/bin/rm -f /etc/systemd/system/local-ai-headless-power.service /usr/local/lib/local-ai/headless_power.py \
             /etc/local-ai-power/guard.json /etc/local-ai-power/relay.json
        sudo /usr/bin/systemctl daemon-reload
        echo 'Guard removed. The read-only firmware check, user service and linger settings are unchanged.'
        exit 0 ;;
    --remove-wake-check)
        read -rp 'Remove the read-only LAN wake check? [y/N] ' choice
        [[ "$choice" == y || "$choice" == Y ]] || exit 0
        sudo /usr/bin/systemctl disable --now local-ai-wake-proof.service
        sudo /usr/bin/rm -f /etc/systemd/system/local-ai-wake-proof.service /usr/local/lib/local-ai/wake-proof.py
        sudo /usr/bin/systemctl daemon-reload
        exit 0 ;;
    '') ;;
    *) show_notes; exit 2 ;;
esac
printf '%s\n' 'Hurghada needs your existing Tailscale connection.' 'This will reconnect without resetting your preferences or enabling public access.' 'Authenticate only in this system terminal.'
read -rp 'Press Enter to connect, or Ctrl+C to cancel. '
if ! tailscale up --timeout=12s; then
  if tailscale debug prefs 2>/dev/null | /usr/bin/python3 -c 'import json,sys; p=json.load(sys.stdin);sys.exit(0 if p.get("CorpDNS") is False else 1)'; then
     sudo tailscale up --accept-dns=false --timeout=20s
  else
     sudo tailscale up --timeout=20s
  fi
fi
/usr/bin/python3 -B mobile.py
printf '%s\n' 'Return to Settings → Phone to save the pairing file.'
read -rp 'Review optional headless startup and guarded shutdown? [y/N] ' choice
if [[ "$choice" == y || "$choice" == Y ]]; then
    headless_setup
else
    read -rp 'Optional read-only firmware wake check for direct Wi-Fi wake? [y/N] ' choice
    if [[ "$choice" == y || "$choice" == Y ]]; then firmware_setup; fi
fi
read -rp 'Press Enter to close. '
