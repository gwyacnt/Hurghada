# Android, Tailscale and wake setup

The Android companion opens your existing workspace on your PC. It does not keep a second chat database or perform inference on the phone. Pair only a device and person you trust with your full history, projects, shared memory and files.

## Start with the PC on

1. Desktop setup saves the signed APK under `android/LocalAI.apk`. To pair, run `./setup --phone` on Debian. It verifies the [signed Android APK](https://github.com/gwyacnt/qwen-desk-kit/releases/download/v0.2.0/LocalAI.apk) and, when needed, offers to install the [official Tailscale Debian package](https://pkgs.tailscale.com/stable/#debian-trixie). For an existing installation, use **Settings and tools > Phone > Connect Tailscale**. Complete the local terminal prompts. First-time Tailscale sign-in may open a browser. Keep the PC service and phone on the same private tailnet.
2. On Android 10 or later, install Tailscale and sign in. Restrict tailnet access to devices you trust. Allow the phone to reach TCP 18767 on the PC and, if used, TCP 18768 on the relay. Do not forward these ports through your router.
3. Install Local AI from the APK. Its SHA-256 is `a03e83353ad2d3f50d0924f1db1343382eb5ef84c21342b032e6c223a946b359`. See [Android source, permissions and build](app/android/README.md).
4. When Phone settings show that the private gateway is ready, choose **Save private pairing file**. Transfer that file privately to the phone. In Local AI, choose **Open pairing file**, review the addresses, save and select **Connect**. Delete extra copies. The saved pairing is encrypted using Android Keystore.
5. Check that the sidebar loads and send a short prompt. Upload a test file and save a reply. This verifies the active PC connection separately from wake and shutdown.

A self-signed certificate is pinned to the PC's Tailscale IPv4 address. If that address changes or the certificate expires, replace the pairing key and repeat pairing. The setup expects an active physical network interface with an IPv4 broadcast address for wake. For wired wake, verify the chosen Ethernet interface and broadcast address before relying on it.

## Chat from your phone

Tap **+** to attach files, switch modes or open dictation settings. Use the phone microphone to dictate into the draft. The PC handles speech recognition. Choose **Auto** beside the microphone to [select a model](README.md#choose-a-model). Changing the active profile also affects the desktop.

Tap the current operation to follow progress, or **Worked for…** to inspect a completed run. The right sidebar groups **Outputs** and **Sources** under **Files**. When prompt **Review** is enabled, check the proposed wording above the message box before generating.

Use attachments for local images. Desktop access changes, host commands and their approval cards are available only on the PC. The phone’s Python panel uses an isolated worker.

## Wake on the same LAN

Enable Wake-on-LAN in the PC firmware and the wired NIC's power settings. Check that Ethernet stays powered after shutdown. Choose **Wake PC and connect** while attached to the same Wi-Fi network. The app first attempts a normal connection. An authentication or TLS error stops the operation. Only an unreachable PC causes a wake attempt. The phone retries the secure connection for up to three minutes.

## Wake from another network

An off PC cannot receive Tailscale connections. An always-on Linux device on the PC's LAN, reachable through Tailscale, must broadcast the Ethernet wake packet. Keep its credentials off public storage.

1. Install Tailscale and Python 3 on the relay. Note its Tailscale IPv4 address. On the PC, from the installation directory, run `python3 wake_relay.py prepare RELAY_TAILSCALE_IPV4` with that address. This creates a separate TLS identity and wake token. The relay never receives the PC's chat credential.
2. If using guarded shutdown, enroll it **after** preparing the relay. Use the resulting privileged export at `/etc/local-ai-power/relay.json` in place of the earlier unprivileged copy. Transfer it directly through a trusted administrator channel to the relay account. Never expose it to the desktop account. Without guarded shutdown, use the PC's `data/phone/relay/relay.json`.
3. Transfer the reviewed `wake_relay.py` and the selected private configuration to the relay. Run `python3 wake_relay.py install /private/path/relay.json` on that device. The relay uses a systemd user service. Keep that user service running when logged out if appropriate for the device. Verify `systemctl --user status local-ai-wake.service`. Remove any unnecessary transfer copies.
4. Save the updated phone pairing file on the PC and import it again on Android. Repeat after changing addresses, enrollment or credentials. Test from cellular data only after the awake-PC connection succeeds.

## Optional guarded shutdown

Choose **Set up guarded shutdown** on the PC, or run `./phone-access.sh --headless` from the installation directory. Read the changes before authorizing them with sudo. The helper is installed for a subsequent boot. It enables the workspace user service and checks whether lingering is needed before login. A separately encrypted home that cannot open at boot can prevent pre-login use.

A narrowly scoped system service accepts a local Unix socket connection from the enrolled user and the workspace service. It verifies a fresh wake near boot with firmware LAN evidence or a signed relay receipt. It requires a continuous heartbeat and 20 minutes without activity. Phone touches, chat work and recognized jobs reset the timer. Interactive logins, shutdown inhibitors, lost heartbeats and failed checks disarm it. Normal boots and ordinary connections do not start a timer. The phone has no direct shutdown command.

Confirm **20 min idle shutdown** on the phone before relying on this. Firmware wake reporting varies. A relay receipt records a recent packet, not electrical proof of why the PC powered on. Use a supervised first test with no unsaved work. The release was tested with an emulator and simulated wake evidence. No physical power cycle was part of the release test.

## Removal

- **Lost phone**. Turn off phone access or replace the pairing key on the desktop, remove the device from Tailscale and clear the pairing where possible. If a separate relay is running, stop it immediately or rotate its credentials. Revoke its wake token independently. Then prepare the relay again, repeat guarded enrollment if used, replace the relay configuration and pair trusted phones again.
- **PC guard**. In the installation directory run `./phone-access.sh --remove-headless` and `./phone-access.sh --remove-wake-check`. Both require local confirmation. Disable lingering only if this setup enabled it and no other user service depends on it. Use `sudo loginctl disable-linger "$(id -u)"` in that case.
- **Relay**. On the relay disable its dedicated service with `systemctl --user disable --now local-ai-wake.service`, then remove its dedicated unit and private profile if no longer needed. Run `systemctl --user daemon-reload`.
- **Desktop**. Follow [the main removal instructions](README.md#maintenance-and-removal). The app does not uninstall a shared VPN, Debian packages or other applications.
