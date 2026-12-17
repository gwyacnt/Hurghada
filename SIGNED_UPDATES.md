# Signed app updates

Normal installation and upgrades use `./setup`. The desktop can also install a compatible, signed code release on the next backend start. This is optional and off by default. A download alone never authorizes an installation.

## Trust a publisher

Only trust a publisher whose code you would run as your Linux user. Obtain their Ed25519 **public** key in PEM format through a channel you trust. Confirm the fingerprint separately with the publisher. A source ZIP cannot supply its own trusted key.

Set `APP` to your installed app directory, the one containing `.qwen-desk-kit`. Run these commands as the desktop user, replacing the example paths.

```bash
APP=/path/to/installed/app
install -d -m 700 "$APP/data/updates"
install -m 600 /path/to/verified-public-key.pem "$APP/data/updates/publisher.pem"
```

Open **Settings → Privacy → App updates**, check for a release and download its source ZIP. Compare the displayed fingerprint with the publisher's. It is the SHA-256 digest of the 32 raw Ed25519 public key bytes, in hexadecimal.

Choose **Verify and install on next service start**. This approves one specific release, archive digest and publisher key. You can cancel before the next start. After saving work and finishing any active tasks, restart the backend to apply the update.

```bash
systemctl --user restart local-ai.service
```

You can also let the next normal service start apply it. The startup check is offline. Leaving web release checks and automatic downloads disabled keeps those network requests off. To stop trusting the publisher, cancel pending installation, ensure recovery has completed and remove the public key from the updates directory.

## What changes

The updater verifies the whole ZIP against the staged digest, checks archive structure and version, and verifies the signed file inventory. It checks the hashes of the installed base code and accepts only a newer version. Only existing top-level Python, HTML, JS and CSS application files are eligible. The server bootstrap, installer, updater policy, integration scripts, units, user settings, chat database and model files stay in place. A release needing new dependencies or a different app manifest requires a reviewed `./setup` upgrade.

The installer records old file contents in `data/updates/rollback.pending` before replacing any code. An interrupted write restores the previous set on startup. A successful update leaves a backup in `data/updates/backup-vX.Y.Z`, named for the previous release. Recovery checks the signed hashes again. If recovery cannot verify the backup or trusted key, the backend stops before importing application code. Preserve the journal and restore the verified publisher key before retrying. Review the user service log with `journalctl --user -u local-ai.service`.

Rollback covers interrupted installation and write failures. A release that installs successfully but later fails at runtime needs a manual recovery from a known-good checkout.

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
