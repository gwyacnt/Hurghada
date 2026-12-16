# Qwen Desk Kit

Run local chat, research, image editing, video generation and dictation from one GNOME app. Qwen Desk Kit installs existing open-source runtimes and models and connects them to a private desktop workspace. See [credits and model terms](CREDITS.md) before installing.

## Install on Debian 13

This release targets **Debian 13 x86-64 on GNOME**, a systemd user session and an AMD GPU supported by Strata HIP and Mesa Vulkan. The test PC has a Radeon RX 9070 XT with 16 GB of VRAM, a Ryzen 5 7600X and 32 GB of RAM. Allow **152 GB free** for a fresh default install and temporary conversion files. Close other large models first.

[Download the source ZIP](https://github.com/gwyacnt/qwen-desk-kit/archive/refs/heads/main.zip), extract it and open a terminal in the extracted folder. Run one command as your desktop user.

```sh
bash setup
```

With a Git checkout, `./setup` and `./.setup` run the same installer. Setup brings in Python if missing, checks the GPU and installs missing Debian packages through apt. It downloads the signed Strata engine, weights, encoders, image and video runtime, Whisper and the document tools. It also checks playback, runs tests and registers the launcher. No separate model downloads, API keys, Python environment, Ollama or LM Studio are needed for the default install. Use the same command after an interrupted download.

You need an internet connection during setup and administrator access for missing system packages. Debian may ask for your password and confirmation. A user without access to the GPU devices may need an administrator to grant access and a fresh login. Setup leaves accounts and device permissions alone. Keep your models, credentials and chat databases outside the source checkout.

Open **Local AI** in GNOME or run `gtk-launch org.localai.Workspace`. The app uses one resident chat model across all chats and the paired phone. Switch below the composer. Change the two assignments in **Settings and tools → Model → Apply models**.

| Default | Installed by the normal setup command |
| --- | --- |
| Normal | Qwen4 35B A3B IQ3 at High effort, Strata HIP, 16,384 tokens |
| Unrestricted | [TrevorJS Gemma 4 12B](https://huggingface.co/TrevorJS/gemma-4-12B-it-uncensored) BF16, CPU and Vulkan, 16,384 tokens |
| Images in both modes | FLUX.2 Klein 4B and its reference-image editor. SD Turbo is a compatibility fallback for text-only creation. |
| Videos in both modes | FastWan 2.2 5B, Wan VAE, UMT5 and local H.264 playback |
| Inputs and tools | Whisper Base, FFmpeg and FFprobe, OCR, document tools, speech synthesis and screen capture through the desktop portal |

Web search and local tools are on by default. Local media rendering needs no online service. Switching models preserves the current web, microphone and desktop settings. Each chat model can decline requests. Desktop access has its own controls. Setup saves the verified [Android companion](PHONE.md) in the installation’s `android` directory. Account imports, phone pairing and system shutdown permissions are separate user choices. The installer cannot copy another installation’s personal settings, fonts, keys or conversations.

Select the **bar chart** next to the model for context, branch totals, speed, VRAM and RAM. Change Qwen4 reasoning between Off, Low and High in Model settings. The Gemma installer converts the original BF16 checkpoint on the CPU and compares all 11,959,730,224 source values before removing the redundant download. Its conversion needs up to 55 GB of the space estimate above.

## Create and edit media

Ask for a picture or clip in a normal message. The active local model distinguishes requests to render something from questions about media. If it misunderstands, use **+ → Create image** or **+ → Create video** for a direct render. The buttons work without a separate chat-model prompt. To discuss a prompt without triggering a render, type it in an ordinary draft and choose **+ → Send as chat** or press **Ctrl + Enter**. Progress and Stop appear in the chat. Large renders briefly unload the active model to free GPU memory and then restart it.

- **New image** — describe the subject and framing. Choose Auto, square, portrait or landscape.
- **Edit an image** — attach, paste or drop a PNG, JPEG, WebP or GIF and describe the change. Use **Edit image** on a prior result to keep working from it. Open the image and drag a rectangle to edit only that area. The app blends the changed area back into the original and preserves the pixels outside it. A single click adds a location to the prompt and lets the model change the whole image.
- **New video** — describe a scene and movement. A render creates 81 frames at 16 fps, about five seconds of silent MP4. Landscape is 832 × 480, portrait is 480 × 832 and square is 640 × 640.
- **Animate an image** — attach one picture or choose **Animate image** on a previous result. The first frame conditions the video model. Choose a matching shape to minimize center cropping. An animated GIF supplies its first frame only.
- **Creations** — view previously generated images and clips, return to their source chats, save a copy or reuse a prompt. Originals stay intact and retries create a new branch.
- **Ask about a recording** — attach an audio or video file to a regular message. The app samples up to two still frames and transcribes up to the first three minutes of speech from one new recording. It reports what it used. It cannot establish continuous motion between those samples. Command tools are unavailable while the model reads a recording. You can give commands in the next message.
- **Take a screenshot** — in the desktop attachment menu, choose the area in the system dialog. The capture stays in your draft until you send it.

Generation accepts one reference picture up to 40 megapixels. The upload limit is 128 MiB per file. Outputs stay in the private `data/generated` directory. Only authenticated clients can retrieve them. A mobile client uses the PC for rendering. The source models and hashes are listed in [the asset manifest](app/video_assets.py).

**Optional profiles on another drive.** The model picker also recognizes preconfigured Qwen4 IQ4 and Inkling 2 Mini runtimes. The installer does not fetch these experimental profiles. If you have prepared one with Strata, keep its launcher at `bin/strata` and its matching private run plan under `config/iq4-run.json` or `config/inkling-run.json` within the runtime directory. The plan must use the model name in the corresponding client profile, localhost on port 18766, one slot and a 16,384-token context. Use only a trusted runtime you own with directory mode 0700. Link its directory at `engine/config/iq4-runtime` or `engine/config/inkling-runtime` inside the installation. Keep the drive mounted while selected. Switch back to a model on your system drive before unmounting. IQ4 uses the Qwen4 effort setting. Inkling uses medium effort. See [measurements and limitations](BENCHMARKS.md).

**Storage and terms.** Qwen4, Gyro-S and both together have base estimates of 70, 110 and 165 GB. The complete default adds about 55 GB for Gemma setup, 9 GB for FLUX and 18 GB for FastWan. The base estimate includes room for SD Turbo, tools and Strata’s prepared files. Review [the upstream terms](CREDITS.md), including [SD Turbo’s model terms](https://huggingface.co/stabilityai/sd-turbo/blob/main/LICENSE.md). Run setup as your desktop user. Launch from GNOME so the service supplies its per-installation key.

| Command | Result |
| --- | --- |
| `./setup --check` | Read-only prerequisite and device checks. |
| `./setup --model both --plan` | Install the signed runtimes and print download and memory plans. No chat weights or launcher. Use a fresh prefix for a separate trial. |
| `./setup --model qwen4` | Qwen4 35B A3B UD-IQ3_XXS, about 29.6 GB downloaded and 44 GiB installed with vision and prepared files. |
| `./setup --model gyro` | Qwen3.8 Flash Next Gyro-S, about 59.4 GB downloaded and 81 GiB installed with vision and prepared files. |
| `./setup --model both --phone --import-codex --import-zip /path/to/export.zip` | Install both profiles, import the selected histories and start interactive Android pairing. |
| `./setup --skip-gemma` | Skip the second chat model on a smaller install. |
| `./setup --skip-images` | Skip both image model downloads. The shared renderer is installed when video is enabled. |
| `./setup --skip-video` | Skip video model downloads. Keep FFmpeg for attachment analysis. |
| `./setup --skip-voice` | Skip Whisper. Keep document tools, OCR and read-aloud. |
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

Isolated Python and file preview workers use Bubblewrap and seccomp with no network. The desktop can extract text, recognize English, Dutch and Arabic scans, run Python, and create PDF, DOCX, XLSX and PPTX files. Image and video rendering pause the language model and restore it afterward. Automatic research uses the current question and can reuse the previous public search phrase for follow-ups. It does not send files, chat transcripts or saved memory to search providers. Query text can include words or names you typed. The default search services are DuckDuckGo, Mwmbl and Bing. Any configured provider may receive the search terms. An immediate reply to a clarification can use the earlier public request. A named public project can lead to a direct documentation check. The model sees only the retrieved text as evidence. Those services and visited sites see the PC’s public network address. No paid search key is required. Search can be unavailable or rate-limited. Turn **Web off** to keep automatic requests local.

Automatic research skips host-only questions, new attachments, image and video generation and scheduled runs. While answering from web evidence, the model has no desktop command tools. The PC fetches public links, related references and selected source images. An opened page can still be outdated or misleading. No account login is used. Page fetching rejects private network destinations and validates every redirect. These checks reduce risk. Treat web content and commands as untrusted.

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

Qwen4 High passed 32 of 33 matched tasks at a median of 3.18 seconds on the test PC. Gemma passed 23 at 17.76 seconds. GPT-6.1 Sol Medium passed 33 at 6.86 seconds, including CLI startup and networking. These small samples do not predict the accuracy of new answers. See [benchmark details](BENCHMARKS.md).

### Local media

One request per cell on the test PC, from pressing Send until the result was saved. Both chat profiles use FLUX.2 Klein for still images and FastWan for video. Each column used different scenes and shapes. Timings include routing and freeing GPU memory.

| Task | Normal | Unrestricted |
| --- | ---: | ---: |
| New image | 29 s | 19 s |
| Image edit | 39 s | 41 s |
| Text to video | 122 s | 129 s |
| Image to video | 176 s | 128 s |

The chat engine took another 11–31 seconds to become ready. All four silent clips decoded to 81 distinct frames at 16 fps. These checks cover generation, playback and seeking. A model can still miss a requested detail or shift colors when animating a photo.

## Maintenance and removal

Close the app and let running work finish before updating. For an upgrade, check out the reviewed version and repeat setup. Matching launcher and service files are reused. Setup stops if it encounters conflicting integration files. Retain the private data directory, which includes the live SQLite database. Make a consistent backup with the SQLite backup API before moving data. Do not rely on copying only the database while the service is running.

```sh
cd "$HOME/.local/share/qwen-desk-kit"
python3 integration.py check
python3 integration.py remove
# To put the launcher and user services back later
python3 integration.py restore
```

Removal verifies ownership, stops the matching services and removes the matching launcher. It keeps chats, models and assets. Optional system-level power services, the relay and any installed system packages have their own lifecycle. See [phone removal](PHONE.md#removal). This kit has no time limit and makes no subscription changes.

[Upstream projects and credits](CREDITS.md) · [Android source and build](app/android/README.md)
