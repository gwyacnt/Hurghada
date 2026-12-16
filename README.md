# Qwen Desk Kit

Run a local Qwen chat workspace from a single GNOME launcher. This project connects Strata, existing open-source tools, private conversation imports and a small Android companion. It does not host your chats. The desktop entry is named **Local AI**. This independent project is unaffiliated with OpenAI, the LocalAI inference project or the upstream authors.

## Install on Debian 13

This preview targets Debian 13 x86-64, GNOME, systemd user services, Python 3.13 and an AMD GPU supported by Strata HIP. The tested host used a Radeon RX 9070 XT with 16 GB of VRAM, a Ryzen 5 7600X and 32 GB of RAM. Use an ordinary desktop account with access to the AMD render and compute devices. Close any other large model before setup.

```sh
git clone https://github.com/gwyacnt/qwen-desk-kit.git
cd qwen-desk-kit
./setup
```

Open **Local AI** in GNOME. The first launch loads Qwen4 35B A3B with High reasoning by default. Change it in **Settings and tools > Model > Qwen4 reasoning**. Off, Low and High are available. The response footer shows native input and output tokens including tool loops, when reported by the engine. Use `gtk-launch org.localai.Workspace` to open the app from a terminal.

The setup command checks Debian packages and GPU permissions, installs the signed Strata runtime, runs its launch planner and downloads the selected weights and CPU vision projector. It also builds Whisper, prepares local speech and OCR, installs a private Python tool environment and downloads SD Turbo for images. It tests the tools before registering the launcher. Allow time for large downloads. Run the same command to reuse verified files after an interruption.

### Choose a model for each mode

The switch below the message box selects **Normal** or **Unrestricted**. Set both choices under **Settings and tools → Model**, then select **Apply models**. An active reply must finish before switching. Your desktop and paired phone share one inference service. The mode controls the chat model only. Access to commands, web research, microphone input and SD Turbo image generation has separate controls. Individual models can still decline requests. There is no built-in video renderer.

Select the **bar chart** beside the model name for the loaded model, context window, last measured draft, conversation token totals, GPU and system RAM, and speed when available. The context meter is per request. Total tokens can exceed one window because of repeated calls, tools and review passes. Older replies may lack counters. The model service and hardware figures include other activity.

To add [TrevorJS Gemma 4 12B](https://huggingface.co/TrevorJS/gemma-4-12B-it-uncensored) to the default Qwen install, use this command on a supported PC after reviewing the [upstream terms](CREDITS.md).

```sh
./setup --with-gemma
```

This optional path downloads the original 23.92 GB BF16 checkpoint and verifies the checksum. It prepares the language model and projector locally with the pinned llama.cpp converter. It compares all 11,959,730,224 source values before removing the redundant download. Allow **55 GB extra free space** during setup and approximately 24 GB afterward. Close other models first. The default launcher uses Vulkan device 0 with a CPU/GPU split, one slot and a 16,384-token window. The 16 GB AMD GPU and 32 GB RAM configuration is the tested target. Select the add-on only after setup completes. Model files, credentials, private evaluation inputs and third-party binaries are excluded from this repository.

**Optional profiles on another drive.** The model picker also recognizes preconfigured Qwen4 IQ4 and Inkling 2 Mini runtimes. The installer does not fetch these experimental profiles. If you have prepared one with Strata, keep its launcher at `bin/strata` and its matching private run plan under `config/iq4-run.json` or `config/inkling-run.json` within the runtime directory. The plan must use the model name in the corresponding client profile, localhost on port 18766, one slot and a 16,384-token context. Use only a trusted runtime you own with directory mode 0700. Link its directory at `engine/config/iq4-runtime` or `engine/config/inkling-runtime` inside the installation. Keep the drive mounted while selected. Switch back to a model on your system drive before unmounting. IQ4 uses the Qwen4 effort setting. Inkling uses medium effort. See [measurements and limitations](BENCHMARKS.md).

**Storage and terms.** Allow about 70 GB free for Qwen4, 110 GB for Gyro-S or 165 GB for both, plus space for your own data. The installer stores both downloaded weights and Strata’s separate prepared model files. The planner’s download number alone understates disk use. Review [the upstream terms](CREDITS.md), particularly [SD Turbo's model terms](https://huggingface.co/stabilityai/sd-turbo/blob/main/LICENSE.md). Use `--skip-images` to omit that download. Setup asks via apt for missing Debian packages and uses your account for the rest. Never run the whole installer with sudo. Launch through GNOME so the service supplies its per-installation key. Do not start a parallel server using the standalone scripts generated by Strata.

| Command | Result |
| --- | --- |
| `./setup --check` | Read-only prerequisite and device checks. |
| `./setup --model both --plan` | Install the signed runtimes and print download and memory plans. No chat weights or launcher. Use a fresh prefix for a separate trial. |
| `./setup --model qwen4` | Qwen4 35B A3B UD-IQ3_XXS, about 29.6 GB downloaded and 44 GiB installed with vision and prepared files. |
| `./setup --model gyro` | Qwen3.8 Flash Next Gyro-S, about 59.4 GB downloaded and 81 GiB installed with vision and prepared files. |
| `./setup --model both --phone --import-codex --import-zip /path/to/export.zip` | Install both profiles, import the selected histories and start interactive Android pairing. |
| `./setup --skip-images --skip-voice` | Omit image generation and speech recognition. Text, document creation, OCR and read-aloud stay available. |
| `./setup --model llama` | Reuse an existing LM Studio Vulkan 2.23.1 backend, Qwen3.6 27B Q4_K_M and matching BF16 projector at the exact paths in [fallback.sh](app/fallback.sh). No LM Studio download. |

Use `./setup --help` for additional options. You can set `--prefix` to a separate private, space-free installation path. The default is `$HOME/.local/share/qwen-desk-kit`. Commands below assume that directory. The source checkout stays separate from personal data. Setup preserves unrelated launchers and services.

## Continue your work

- **ChatGPT**. Open **Chat history > Import ZIP or JSON**. Use a genuine account export, including split conversation JSON. The app preserves local replies and branches on repeat imports. A title alone contains no recoverable conversation text. A desktop projection can include only recent turns or clipped text. Import the original export to restore whatever is present in it.
- **Codex**. Run `cd "$HOME/.local/share/qwen-desk-kit"` and then `python3 sync_history.py --codex` to preview. Add `--apply` to import. The importer supports compatible local `state_*.sqlite` and `thread_history_*.sqlite` indexes. It reads direct user and assistant messages, dates, archive flags and project links where available. It excludes hidden reasoning, tool internals and subagents. Keep original project directories and attachments. A conversation import does not reproduce an executable session.
- **Open WebUI**. From the installation directory run `python3 importer.py --openwebui /path/to/webui.db` on a local database you control. Keep the original data folder. Linked files must be inside an allowed upload path.
- **Files and memory**. Add selected files in the composer. Create projects and save instructions in Settings. For longer conversations, the app keeps the full imported branch in SQLite and selects recent messages plus matching earlier passages within a finite context. The reply footer indicates shortened context. Optional legacy archive and timer support requires a compatible archive and explicit selection. External schedules are never activated automatically.

## Dictation

Desktop capture uses the audio service in your signed-in session. It works with PulseAudio or PipeWire’s PulseAudio compatibility service (`pipewire-pulse`). Setup installs Debian’s `pulseaudio-utils` for input selection (`pactl`) and recording (`parec`). It includes local Whisper Base transcription by default. Use `./setup --skip-voice` to omit Whisper and keep the microphone test and read-aloud.

1. Open **Settings and tools → Dictation**, or click the arrow beside the microphone. Choose **System default** or a specific **Microphone**. If that input disconnects, reconnect it or choose another and click **Refresh inputs**.
2. Click **Test microphone** and speak. Watch the level meter for up to 10 seconds. The test discards the audio without transcribing it. If the meter stays flat, check the mute switch and system input volume.
3. Choose **Spoken language** or **Automatic detection**, set a **Recording limit** of 30 seconds to 3 minutes, then click **Save dictation settings**.
4. Click the microphone or press **Ctrl+Shift+D** to start. Click the checkmark or use the shortcut again to finish. Press **Esc** while recording to discard. The recording ends automatically at the limit. Review the transcript in the draft before sending it.

The app keeps audio in memory and transcribes it on the PC. The [paired Android companion](PHONE.md) uses the phone’s microphone and sends the recording to the PC over the private connection. The phone has separate language and duration settings and cannot select or activate a desktop input.

## Explanations, source links and diagrams

Qwen4 now defaults to **High** reasoning. The model can use up to 4,096 reasoning tokens within an 8,192-token completion. The app checks long prompts against the running engine’s token counter and makes room for a reply. This can leave older turns out of the model input. The original conversation stays in your local database. Choose **Low** or **Off** in Model settings to reduce reasoning time.

- **Web on** is the default. The local model decides whether a request needs research or a clarification. Local calculations and writing can stay on the PC. A question with both a desktop inspection and a public research request can use both, provided desktop access and local tools are enabled.
- **Research** breaks a question into facts to check. The planner tries to preserve exact names, check each side of a comparison and search for exceptions. It can run up to three passes for a simple question or five for a complex one. On sparse results it can try up to two shorter searches per pass, using words from the public queries. The reader can open public HTTPS pages and extract text from PDFs up to 4 MB in the isolated document worker. A search result and a verified page are labeled separately.
- **High reasoning** gives the planner and source reviewer separate thinking budgets. For each requirement, the app checks that a supporting excerpt actually occurs in a page it opened. A match confirms the text is present. The model still has to judge whether that text supports the claim. The final review checks the exact request, calculations and citations. On longer general or research answers with sources, an optional final check can trim one unrelated closing paragraph. It can only return an existing prefix of the reply. These extra calls take time and can still miss a fact or draw a wrong conclusion.
- **Inspect the evidence** by opening a numbered citation or **Search and excerpts** under the answer. The saved record includes search terms, time, pages and passages. A search snippet has a different label from a page the app opened. Weak or incomplete evidence is flagged. Using the same model to check its own work cannot guarantee correctness. Timings depend on the question and the available evidence.
- **Web auto** favors short factual lookups. **Web off** stops automatic internet requests. The globe under the message box controls this preference across chats. The standalone search panel is always an explicit request to send your query.
- **Choose search providers** by editing the installed copy of [search_providers.json](app/search_providers.json). It is an ordered list of public HTTPS endpoints with HTML, JSON or RSS format settings. A fresh setup includes DuckDuckGo, FreeSerp’s web index, Mwmbl and Bing RSS. Only the public search phrases are sent to those providers. To pace a provider, use the optional string field `interval_ms` in its configuration. An upgrade keeps your provider list. Compare it with the linked file to opt into any new provider. Remove entries you do not want or use an empty array to disable these providers. The app reads this file for each search. Updates preserve your installed configuration. A user-supplied link can still be fetched with Web on. Use Web off to disable all automatic lookups.

- **Research the web** lets you submit an exact query even with automatic research off. Choose **Add results to draft** to attach search snippets. Prior replies keep their saved source snapshots. Retrying or continuing a reply does not perform a new search. Send a new message for a fresh lookup.
- Choose **Tools > Diagrams** for a process explanation. Or ask for a diagram in normal chat. A fenced `flow` block with a chain such as `Client -> Router -> Server` becomes an accessible local SVG. Unsupported diagrams stay as code. No script, remote image or arbitrary SVG from the model is executed.
- The desktop uses platform fonts by default. If you have permission to use OpenAI Sans, put your own WOFF2 files in the private installation’s `data/fonts` directory. Start with `OpenAISans-Regular.woff2`. Optional faces are Light, Medium, Semibold and Bold, with an optional Italic suffix on all five weights. The package does not include or download font files.
- **Continue answer** finishes a cut-off reply on a separate branch without rerunning tools. **New answer** regenerates from the original question with the selected settings. Review command examples before use, particularly any proposal to change administrator permissions.

## Privacy and control

Chat and inference listen on authenticated IPv4 loopback ports 18765 and 18766. The optional [phone gateway](PHONE.md) uses pinned HTTPS on the PC's Tailscale address at port 18767. Never publish your data directory, phone pairing file, relay profile, logs, API keys or signing materials. Local file permissions protect data from other ordinary accounts. Use disk encryption and private backups for protection at rest.

Isolated Python and file preview workers use Bubblewrap and seccomp with no network. The desktop can extract text, recognize English, Dutch and Arabic scans, run Python, and create PDF, DOCX, XLSX and PPTX files. SD Turbo pauses the language model and restores it afterward. Automatic research uses the current question and can reuse the previous public search phrase for follow-ups. It does not send files, chat transcripts or saved memory to search providers. Query text can include words or names you typed. The default search services are DuckDuckGo, Mwmbl and Bing. Any configured provider may receive the search terms. An immediate reply to a clarification can use the earlier public request. A named public project can lead to a direct documentation check. The model sees only the retrieved text as evidence. Those services and visited sites see the PC’s public network address. No paid search key is required. Search can be unavailable or rate-limited. Turn **Web off** to keep automatic requests local.

Automatic research skips host-only questions, new attachments, image generation and scheduled runs. While answering from web evidence, the model has no desktop command tools. The PC fetches public links, related references and selected source images. An opened page can still be outdated or misleading. No account login is used. Page fetching rejects private network destinations and validates every redirect. These checks reduce risk. Treat web content and commands as untrusted.

### Desktop access

Click the access label below the message box or open **Settings and tools → Desktop**. Pick **This chat** for a single conversation or **Desktop default** for new and existing chats without their own setting. Select a level and apply it. **Use desktop default** removes a chat’s override. Access persists until you change it, including across app restarts. Fresh installations start in **Isolated** mode. A draft choice applies when the first message is sent. The chat takes its title from that message, with local summarization for long requests. An unsent access choice expires if the app is closed.

| Level | What runs on your desktop |
| --- | --- |
| **Isolated** | Python runs in a disposable offline worker with only selected inputs. The worker’s temporary filesystem does not represent the installed disks. |
| **Review commands** | The assistant can read live hardware measurements. Review shell commands and Python scripts before running them as your signed-in Linux user. |
| **Full access** | Confirm your choice once locally. Shell commands and Python run with your Linux user’s permissions, filesystem and network access. The app does not ask again for each command or impose a 30-minute expiry. |

Enable local tools in **Tools** for chat requests. In either direct mode, ask about your PC’s hardware and expand **System readings** under the answer. The overview reads Linux CPU, memory, graphics, board, storage and filesystem information. Where firmware exposes it, the memory report distinguishes slot occupancy, configured transfer rate and stored memory profiles. It omits module serial numbers. A stored profile does not prove that the profile is active. Some hardware details depend on the drivers and firmware data available. The **Open Python** panel follows the same access level.

**Full access** can change or delete files, use credentials, launch applications and send requests online. Use it with trusted instructions and content. Restrict its scope by choosing **This chat**. Turn it off by selecting **Isolated** or choose **Review commands**. Changing the default leaves explicit overrides intact. Linux permissions still apply. The administrator tool uses GNOME Terminal for sudo authentication. Never type passwords into chat. The desktop does not install passwordless sudo rules. Screen capture uses the operating system picker. Web research runs separately from desktop tools. Phones and scheduled workflows cannot issue host commands.

## Performance

On the test PC, Qwen4 Low passed 32 of 33 cases at a 2.29-second median, compared with 33 of 33 and 6.86 seconds through the GPT-6.1 Sol medium CLI. The latter includes network and fresh client startup time. The two Strata profiles and runtime occupy about 129 GiB. Qwen4 uses direct SSD reads on this 32 GB host. Strata recommends more host memory for speed. See the [comparison and reproduction steps](BENCHMARKS.md). Results describe one desktop and a small, single-run test set. Different models, tools, cooling and workloads can change the outcome.

## Maintenance and removal

Close the app and let running work finish before updating. For an upgrade, remove the old integration first, check out the reviewed version, and repeat setup with the same options. Retain the private data directory, which includes the live SQLite database. Make a consistent backup with the SQLite backup API before moving data. Do not rely on copying only the database while the service is running.

```sh
cd "$HOME/.local/share/qwen-desk-kit"
python3 integration.py check
python3 integration.py remove
# To put the launcher and user services back later
python3 integration.py restore
```

Removal verifies ownership, stops the matching services and removes the matching launcher. It keeps chats, models and assets. Optional system-level power services, the relay and any installed system packages have their own lifecycle. See [phone removal](PHONE.md#removal). This kit has no time limit and makes no subscription changes.

[Upstream projects and credits](CREDITS.md) · [Android source and build](app/android/README.md)
