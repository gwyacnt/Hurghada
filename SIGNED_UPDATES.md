# Signed app updates

Normal installation and upgrades use `./setup`. The desktop can also install a compatible, signed code release on the next backend start. This is optional and off by default. A download alone never authorizes an installation.

**Upgrading from Hurghada** requires running `./setup` from the [Zawty checkout](https://github.com/gwyacnt/Zawty). The older updater does not follow repository redirects. Version 0.6.0 changes the launcher, app manifest and update bootstrap. The optional code-only updater applies to compatible releases after this migration.

## Trust a publisher

Only trust a publisher whose code you would run as your Linux user. The full `./setup` installer copies `packaging/publisher.pem` to a new installation when no key is present. It never replaces an existing publisher key. A downloaded update ZIP cannot choose its own key.

The SHA-256 fingerprint of this release's raw Ed25519 public key is
`b41640a5f90222c075689a308be9f0dc1217aac7639aa6cc64f3011ea9c9524a`.
Check it independently with the publisher before enabling updates. To provision a different key, obtain the publisher's **public** PEM through a trusted channel and complete any pending recovery before changing the file.

Set `APP` to your installed app directory, the one containing `.qwen-desk-kit`. Run these commands as the desktop user, replacing the example paths.

```bash
APP=/path/to/installed/app
install -d -m 700 "$APP/data/updates"
install -m 600 /path/to/verified-public-key.pem "$APP/data/updates/publisher.pem"
```

Open **Settings → Privacy → App updates**, check for a release and download its source ZIP. Compare the displayed fingerprint with the publisher's. It is the SHA-256 digest of the 32 raw Ed25519 public key bytes, in hexadecimal.

For unattended compatible updates, select all three checkboxes and save preferences. This pins the displayed key fingerprint. The desktop checks public GitHub release information daily while open, downloads the new release and schedules it only after verification. Installation waits for the next backend start and never interrupts a running chat. A changed key or failed installation blocks automatic approval. Turning off automatic installation cancels pending automatic approval. Manual approvals are separate.

For one release, choose **Verify and install on next service start**. This approves one specific release, archive digest and publisher key. You can cancel before the next start. After saving work and finishing any active tasks, restart the backend to apply the update.

```bash
systemctl --user restart local-ai.service
```

You can also let the next normal service start apply it. The startup check is offline. Leaving web release checks and automatic downloads disabled keeps those network requests off. To stop trusting the publisher, cancel pending installation, ensure recovery has completed and remove the public key from the updates directory.

## What changes

The updater verifies the whole ZIP against the staged digest, checks archive structure and version, and verifies the signed file inventory. It checks the hashes of the installed base code and accepts only a newer version. Only existing top-level Python, HTML, JS and CSS application files are eligible. The server bootstrap, installer, updater policy, integration scripts, units, user settings, chat database and model files stay in place. A release needing new dependencies or a different app manifest requires a reviewed `./setup` upgrade.

The installer records old file contents in `data/updates/rollback.pending` before replacing any code. An interrupted write restores the previous set on startup. A successful update leaves a backup in `data/updates/backup-vX.Y.Z`, named for the previous release. Recovery checks the signed hashes again. If recovery cannot verify the backup or trusted key, the backend stops before importing application code. Preserve the journal and restore the verified publisher key before retrying. Review the user service log with `journalctl --user -u local-ai.service`.

The first boot of changed code runs as a trial. The journal stays open through app imports, database initialization and three consecutive loopback readiness probes over six seconds. A crash, failed probe or 120-second startup deadline leaves recovery to the next service launch. The shipped systemd user unit restarts on failure. A manually stopped service recovers at its next start. An installation error requires manual review before further automatic approvals. If an incompatible update cannot be authorized, upgrade with a reviewed `./setup` checkout.

Recovery covers installed code only. It cannot undo database migrations, changes by external tools, or regressions first seen after the readiness checks. Back up data before upgrades. See [installation and recovery](INSTALLATION.md).

## Publish a compatible release

Keep the private signing key offline, outside both source checkouts and every installation. The publisher helper accepts an existing unencrypted Ed25519 PEM private key owned by the publisher with permissions 0600. It never creates a key. Run it in a trusted, clean Git checkout containing the final code and documentation, with Python's Debian `python3-cryptography` package available.

1. Check out the exact preceding release in a separate directory.
2. Keep the application manifest, non-code payload, packaging files, bootstrap and integration scripts unchanged. Bump `VERSION` in `app/updates.py`, test and commit all release changes.
3. Produce the detached signature, commit only that file, then tag and publish the exact tree. Any subsequent change to a signed file requires signing again.

```bash
python3 -B packaging/sign_update.py --base /path/to/previous-checkout --key /private/publisher.pem
git add packaging/update.ed25519.json
git commit -m "Sign app update"
```

The signature covers a canonical JSON payload containing the base version, new version, prior application code hashes and SHA-256 hashes of all tracked files except the signature envelope itself. The public release tag must equal `VERSION`. Share the corresponding public key and fingerprint separately. Keep the previous publisher key available to users until all interrupted upgrades can be recovered.
