# Hurghada companion for Android

This app opens an existing Hurghada workspace over an authenticated HTTPS connection. Chats and inference stay on the paired PC. Android 10 or later and an up-to-date Android System WebView are required. The app does not bundle a model, a VPN or a wake relay.

## Pair a PC

1. Connect the phone and PC to your private Tailscale network. Verify that the PC gateway is available, then transfer the PC-generated private pairing file to the phone using a trusted method.
2. Install the signed APK and open **Hurghada**. Choose **Open pairing file** or **Paste pairing details**. Check the addresses in the confirmation before saving.
3. Remove any extra copies of the pairing file. It grants access to the workspace. The saved copy is encrypted with Android Keystore and app backup is disabled. To revoke access to a lost phone, rotate the token on the PC.
4. Choose **Connect** when the computer is on. **Wake PC and connect** sends a wake request only after the first connection attempt cannot reach the PC. An authentication or certificate error blocks wake. **Disconnect** leaves the pairing saved. **Forget this PC** removes the local encrypted key.

The app presents the PC's responsive chat UI, including its theme controls. The Android file picker grants access to selected uploads and lets you choose where downloads go. Allow microphone access only if you want to dictate. An external link opens in the browser after confirmation.

## Wake and power behavior

The PC needs wired Ethernet and supported, configured Wake-on-LAN in its firmware, NIC driver and power state. Wake packets do not cross a routed Tailscale tunnel automatically. On the same LAN, connect the phone to Wi-Fi and configure the Ethernet MAC and LAN broadcast address. Away from that LAN, configure an authenticated, always-on relay located on the PC's LAN. When relay settings are present the app uses that relay.

After an explicit wake, the app polls the PC for up to three minutes. The PC validates wake ownership and controls shutdown. The status bar shows **20 min idle shutdown** only when the PC reports that policy active. The app never sends a direct power-off command. A foreground touch can send an activity signal at most once per 15 seconds. The phone does not run a background keepalive.

## Private pairing format

The PC exports a JSON object. Never bundle a real pairing file or signing key with these sources.

| Field | Purpose |
| --- | --- |
| `url` | HTTPS origin with a private IPv4 address, Tailscale IP or fully qualified Tailscale DNS name. Include the port when required. |
| `token` | Random bearer credential for one PC gateway, at least 20 URL-safe characters. |
| `cert_sha256` | Optional hexadecimal SHA-256 digest of the DER leaf certificate. Required for self-signed TLS. |
| `mac` and `broadcast` | Ethernet MAC and IPv4 broadcast destination for direct Wi-Fi wake. |
| `relay_url`, `relay_token`, `relay_cert_sha256` | Optional HTTPS relay origin, independent bearer credential and optional leaf fingerprint. |

Certificates must be current and identify the paired host through a subject alternative name. Without a fingerprint, Android's system trust store is used. Pair again if a pinned certificate changes.

The gateway accepts a bearer-authenticated JSON `POST /mobile/session` with `wake_id`, `wake_time` in Unix seconds and `relay_receipt`. Normal connections send empty strings and zero. The response sets an HttpOnly `localai_mobile` cookie and returns a JSON `auto_shutdown` boolean. The optional relay accepts a bearer-authenticated `POST /wake` with the wake ID and time and returns a signed `receipt`. Activity uses a session-authenticated `POST /mobile/activity`.

A per-launch adapter listens only on the phone's IPv4 loopback interface. Its random HttpOnly session cookie, strict Host and Origin checks, restricted routes, and fixed upstream keep remote credentials out of page JavaScript. Only local loopback traffic uses HTTP. All PC and relay requests use HTTPS without redirects. There is no JavaScript-to-native interface. The WebView cannot access arbitrary local files or load remote subresources.

## Rebuild and verify

Use Bash, JDK 21, Android SDK Platform 36 and Build Tools 36.0.0. The build is offline and requires no Gradle or third-party application libraries. Supply your own private signing material outside the source directory. Use the same key for future updates and keep an encrypted backup.

```sh
export JAVA_HOME=/path/to/jdk
export ANDROID_HOME=/path/to/android-sdk
export KEYSTORE=/private/path/release.p12
export KEYSTORE_PASSWORD_FILE=/private/path/keystore-password
export KEY_ALIAS=localai
./build.sh /path/to/Hurghada.apk
```

The build verifies APK signatures and ZIP alignment. To run the packet and origin tests with a JDK, use a temporary output directory.

```sh
classes="$(mktemp -d)"
"$JAVA_HOME/bin/javac" --release 11 -d "$classes" src/org/localai/companion/{Transport,Loopback}.java tests/TransportTest.java
"$JAVA_HOME/bin/java" -cp "$classes" org.localai.companion.TransportTest
```

The manifest requests Internet access for the PC and relay, network state for direct Wi-Fi wake, audio routing for WebView calls, and optional runtime microphone access. There is no storage, camera, contact, location or background service permission.
