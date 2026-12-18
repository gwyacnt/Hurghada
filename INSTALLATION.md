# Install and maintain Zawty

Run `./setup` from a trusted checkout as the signed-in desktop user. The supported workstation runs Debian 13 x86-64 on a Ryzen 5 7600X, 32 GB RAM and a Radeon RX 9070 XT with 16 GB VRAM. Keep around 247 GB free for the full initial installation. The setup command can install missing Debian packages through apt. You may need to authorize apt, sign back in for device group changes or free storage. Internet is required for dependencies, models and the Android package. No hosted inference account is needed.

The installer maintains the existing private directory, service names and desktop ID so upgrades keep local data and launcher associations. The default directory is `~/.local/share/qwen-desk-kit`. A recognized older `LocalAI` subdirectory is reused. Keep using the same `--prefix /path/to/Zawty` on subsequent runs if you chose a custom destination. Never install inside the checkout.

**Upgrading from Hurghada or Local AI** requires a [Zawty checkout](https://github.com/gwyacnt/Zawty) and a normal `./setup` run. Close the app and finish pending updates first. Keep your existing installation directory, including its original name. The installer updates matching launchers and services in place and preserves local chats, settings, model files and compatible backups. Install the newly signed Zawty APK over the previous companion to keep your saved pairing.

| Command | Use |
| --- | --- |
| `./setup --check` | Read-only checks of packages, device access and session prerequisites |
| `./setup --wizard` | Choose full or Qwen4 chat with voice, then choose a local destination |
| `./setup --repair` | Repeat setup and repair the default components |
| `./setup --repair app` | Reinstall managed code and the desktop integration |
| `./setup --repair tools` | Reinstall pinned Python tools and OCR packages |
| `./setup --repair images` | Check the image runtime and replace missing or damaged image weights |
| `./setup --repair video` | Check video support and recover media weights |
| `./setup --repair voice` | Rebuild Whisper and verify its speech model |
| `./setup --repair chat` | Re-run the Qwen4 preparer, preserving verified linked weights |
| `./setup --repair gemma` | Run the pinned Gemma installer |
| `./setup --repair phone` | Re-fetch the verified Zawty APK without pairing a phone |
| `./setup --repair dependencies` | Install missing Debian dependencies and run system checks |
| `./setup --validate` | Exercise actual local generation on an installed desktop |

The installer estimates progress from the sizes of completed model groups. Download tools display per-transfer progress. The overall ETA is approximate, especially on reruns with cached models or during conversion. The wizard recommends the full set from 28 GiB detected RAM and 15 GiB AMD VRAM. With less available memory, a fresh default install omits auxiliary chat, image and video weights. This heuristic does not extend hardware support. Choose an explicit profile with `--wizard` to override. The drive list includes writable local Linux mounts with adequate space and executable file support. The installer never partitions, formats or migrates a drive.

The installer preserves unrecognized services, modified launchers, external weight links and existing publisher keys. Repair stops when it cannot verify a linked weight. Repair of a damaged regular file in a media model group keeps a separate copy with a `.damaged-…` suffix. Inspect that copy and delete it manually only when satisfied. See [signed updates](SIGNED_UPDATES.md) for the optional automatic code-update policy.

## Back up and restore locally

Close the desktop, let all tasks finish and disable active schedules before a restore. Complete any pending update or recovery and remove any staged release ZIP. Keep backups on a private local Linux filesystem that supports hard links. Use a new filename outside the installation. Backups are **unencrypted**.

```bash
systemctl --user stop local-ai.service
./setup --backup "$HOME/Zawty-backup.zip"
systemctl --user start local-ai.service
```

Restores preserve indexed document snapshots. Link project folders again to permit background refresh.

On an already installed destination, restore only an archive you created and trust. The inventory detects damage. It cannot authenticate the person who made the backup.

```bash
systemctl --user stop local-ai.service
./setup --restore "$HOME/Zawty-backup.zip"
systemctl --user start local-ai.service
```

The snapshot includes the SQLite database with committed WAL data, chat history and branches, preferences, project and canvas records, generated files, uploads, imported media, local schedule definitions, fonts and configured search providers. Indexed files in supported external import archives are copied when available. External worktrees, arbitrary filesystem references, missing originals, browser state, code, dependencies, models, machine credentials and update keys are outside the archive. A new machine needs a regular setup first.

Restore verifies paths, duplicates, hashes, database integrity and space before replacement. Managed database paths are adjusted to the destination. Previous files remain in a private `before-restore-…` directory under the destination. Keep the original ZIP and previous files until verification finishes. If power fails during replacement, leave the service stopped and inspect these copies before resuming. Local connector grants, desktop approvals and update preferences are cleared, tasks are paused and schedule activation requires review. Machine-specific keys on the destination stay in place.

## Release verification

Run the following on a clean checkout of the exact candidate. Keep logs and sign-offs outside the repository. No script publishes a release or enrolls a phone.

* `packaging/release_gate.sh --synthetic` runs installer tests, JS syntax checks, app tests, isolated backup and restore, and a signed fixture with failed startup and unstable readiness. It stages the candidate manifest under a temporary home and copies only the installed offline document tools. Pass an absolute lab prefix after `--synthetic` for a non-default installation. It does not measure output quality or run inference.
* `packaging/clean_install.sh --install-on-clean-host` is for a fresh supported Debian 13 lab account. It refuses to overwrite an existing desktop installation. It runs the default installer, prerequisite checks and the hardware gate. Provision a real test machine or a clean OS first. The script does not reset a machine.
* `packaging/release_gate.sh --hardware /absolute/install/path` also works on an idle installed lab account. Use the normal Qwen4 selection with English dictation. The validation run imports a synthetic conversation, checks context recall, read-aloud, transcription of the bundled or locally synthesized audio sample, image decoding and variation, five-second LTX video and audio stream decoding, model recovery and fixture cleanup. It then prints the local Qwen4 continuity benchmark. No hosted benchmark runs. Review failures and compare with the prior recorded results. The script does not judge likeness, clip quality, speech quality or timing by eye or ear.

Before release, record the observed results below. Test a physical microphone, interrupted phone connection and reconnect, and actual desktop notification delivery. Inspect the visual and audio outputs on the workstation in a separate manual session. Include an image follow-up after changing the active branch and a request that leaves unrelated regions unchanged. Record the device, OS, logs and any skipped or failed checks. Leave unverified items pending.

```text
commit=<full candidate SHA>
operator=<reviewer>
evidence=<private local log location>
limitations=<remaining risks or none observed>
synthetic=pending
fresh-install=pending
chat=pending
recovery=pending
microphone=pending
phone-reconnect=pending
notifications=pending
images=pending
video-audio=pending
benchmark-reviewed=pending
```

Replace each pending item with `pass` only after observing it. Run `packaging/release_gate.sh --signoff /private/path/to/report` before publication. This checks the recorded revision, required fields and explicit human attestations. It does not verify the contents of the cited evidence.
