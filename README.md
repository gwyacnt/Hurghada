<img align="left" src="app/logo.svg" width="72" alt="Golden jackal on midnight blue">

# Zawty

Run chat, research, image editing, video generation, video editing and dictation from one GNOME app. Both modes can plan a request, consult local specialists and pass an edited image into a video renderer. You can choose chat, image and video models independently and review the render prompts before generation.

[Install, repair or restore](INSTALLATION.md) · [Workspace features](LOCAL_WORKSPACE.md) · [Phone companion](PHONE.md) · [Signed updates](SIGNED_UPDATES.md)

## Install on Debian 13

This release targets **Debian 13 x86-64 on GNOME**, a systemd user session and an AMD GPU supported by Strata HIP and Mesa Vulkan. The test PC has a Radeon RX 9070 XT with 16 GB of VRAM, a Ryzen 5 7600X and 32 GB of RAM. Allow **247 GB free** for a fresh default install including temporary conversion files. Close other large models first.

**Before downloading**, review the [model sources and terms](CREDITS.md#media-model-terms). Setup fetches both modes by default. The portrait models include weights limited to noncommercial research. Klein 9B has noncommercial terms and the publisher of the modified LTX checkpoint lists its license as unknown. To leave out the image and video models, run `bash setup --skip-images --skip-video`.

Open a terminal in the repository checkout. Run one command as your desktop user.

```sh
./setup
```

For a [source ZIP](https://github.com/gwyacnt/Zawty/archive/refs/heads/main.zip), extract it and use `bash setup` if the ZIP extractor removed executable permissions. The `./.setup` alias runs the same installer. Setup brings in Python if missing, checks the GPU and installs missing Debian packages through apt. It downloads the signed Strata engine, weights, encoders, image and video runtime, Whisper and the document tools. It checks H.264 and 48 kHz AAC encoding with a short synthetic clip, checks for GStreamer playback components, runs tests and registers the launcher. No separate model downloads, API keys, Python environment, Ollama or LM Studio are needed for the default install. Use the same command after an interrupted download.

You need an internet connection during setup and administrator access for missing system packages. Debian may ask for your password and confirmation. A user without access to the GPU devices may need an administrator to grant access and a fresh login. Setup leaves accounts and device permissions alone. Keep your models, credentials and chat databases outside the source checkout.

Open **Zawty** in GNOME or run `gtk-launch org.localai.Workspace`. Click **+** in the message box to switch between **Normal** and **Unrestricted**. The PC runs one chat model at a time for the desktop and paired phone. These are the profile defaults on a fresh install.

| Mode | Chat · 16,384 tokens | Images and edits | Video · 10 seconds with sound |
| --- | --- | --- | --- |
| Normal | Qwen4 35B A3B IQ3 at High effort, Strata HIP | FLUX.2 Klein 4B and automatic two-photo portrait edits | LTX-2.3 Distilled 1.1 |
| Unrestricted | [TrevorJS Gemma 4 12B](https://huggingface.co/TrevorJS/gemma-4-12B-it-uncensored) BF16, CPU and Vulkan | FLUX.2 Klein 9B with a modified text encoder | LTX-2.3 Uncensored v1.4 |

Change chat assignments in **Settings and tools → Model → Apply models**. To mix and match media models, open **Settings and tools → Media**, select **Normal** or **Unrestricted**, choose the image model, video model, duration and sound, then select **Save media defaults**. Both modes can use any compatible installed renderer. Setup also includes FastWan for silent clips, SD Turbo as a fallback for square text-to-image requests, Whisper Base, FFmpeg, FFprobe, OCR, document tools, speech synthesis and desktop capture.

Web search and local tools are on by default. Local media rendering needs no online service. Switching models preserves the current web, microphone and desktop settings. Each chat model can decline requests. Desktop access has its own controls. Setup saves the verified [Android companion](PHONE.md) in the installation’s `android` directory. Account imports, phone pairing and system shutdown permissions are separate user choices. The installer cannot copy another installation’s personal settings, fonts, keys or conversations.

Select the **bar chart** in the header to inspect context use, token counts, speed, VRAM and RAM. The Gemma installer converts the original BF16 checkpoint on the CPU and compares all 11,959,730,224 source values before removing the redundant download. Its conversion needs up to 55 GB of the space estimate above.

## Work locally

Open **+** for project sources, tasks, deep research and voice. Open the **Files** tab in a chat’s right panel for Canvas, image comparison and the coding workspace. See the [local workspace guide](LOCAL_WORKSPACE.md) for examples, data boundaries, recovery and the [signed update process](SIGNED_UPDATES.md).

The default install includes Omni Turbo and Wan A14B. Leave them out with `--skip-omni-turbo` and `--skip-source-models`. You can use chat, project search, coding, voice and media with **Web off**. Public searches and browser reads need a connection. Daily update checks and background source downloads are separate opt-ins.

## Choose a model

**Auto** is selected when you open the app. In Normal mode, Auto uses Qwen4 when installed for planning, checking and most answers. Qwen4 uses High effort by default and Low for straightforward writing. In Unrestricted mode, the chat model you chose for that profile also plans the request, checks media and handles follow-ups. Auto can still choose an image editor and video renderer. Temporary model switches can take time and leave your profile settings intact.

Click **Auto** beside the microphone to choose a model manually. This turns off automatic engine selection. Select **Auto** again to restore it. Set manual Qwen4 effort in **Settings and tools → Model**. The **+** menu also holds tools, desktop access, web search, delegation and dictation settings.

For a simple two-photo face transfer in Normal mode, Auto selects the [portrait editor](app/portrait.py). For other visual requests, [automatic routing](app/auto_route.py) prefers installed Omni Turbo for multiple images or requested lettering. Other images normally use the mode’s Klein editor. Video choices depend on the mode, duration, sound and available models. Use the explicit creation controls to pick a particular renderer.

## Work in the composer

Press **Ctrl+/** to see available shortcuts or **Ctrl+K** to search commands and chats. Type **/** on an empty line to browse available commands. Shortcuts depend on the open chat, device and installed features.

| Action | Keys |
| --- | --- |
| Recall earlier prompts on this branch | ↑ at the beginning of the draft |
| Move forward to your unsent text | ↓ at the end of a recalled prompt |
| Accept a suggestion for editing | Tab on desktop, Space or tap on mobile |
| Dismiss a suggestion | Esc |
| Paste text or an image | Ctrl+V |
| Undo and redo draft text | Ctrl+Z and Ctrl+Shift+Z or Ctrl+Y |
| Send, add a line or force a text reply | Enter, Shift+Enter or Ctrl+Enter |
| Attach files or toggle dictation | Ctrl+O or Ctrl+Shift+D |
| Search this chat or start a new one | Ctrl+F or Ctrl+N |
| Browse chats | Ctrl+Page Up or Ctrl+Page Down |
| Select the model or reasoning effort when available | Alt+M or Ctrl+Shift+M |

**Settings and tools → Composer → Show predictions** controls local follow-up suggestions. After a successful turn the local chat model can suggest a question using short excerpts from that exchange. The reply is saved first. Accepting a prediction leaves it in the composer for review. Some turns have no useful prediction. In a permission card, focus the intended button and press Enter to activate it. Escape declines the current request.

The interaction design draws on OpenAI’s [desktop shortcuts](https://learn.chatgpt.com/docs/reference/commands), [slash commands](https://learn.chatgpt.com/docs/reference/slash-commands) and [composer predictions](https://help.openai.com/en/articles/20001601-composer-predictions). The local equivalents work independently of a ChatGPT account.

For unsourced science and data answers in Normal Auto, the app can flag an inconsistent two-number calculation and request one correction without tools. Ambiguous formats, code, incompatible units and compound equations are skipped. This check covers arithmetic only.

## Send a multi-step request

Send one message in either **Normal** or **Unrestricted**. For example, attach a photo of a desk and a photo of a lamp, then ask “Place the lamp from the second picture on the desk in the first. Then animate the result for five seconds with sound. Keep the camera still and let the lamp flicker.”

1. The planner proposes a plan and, for a new conversation, a title. The app validates the steps against its available actions. Your model and access settings determine what can actually run.
2. Click the current operation to see steps, model names and elapsed time. After completion, expand **Worked for…** to review them. The same progress view is available on the phone.
3. The app can research a subject or retrieve a public photo before editing. The editor and video renderer run separately so the chat model can check the still before animation. An uncertain visual match stops the request before video rendering.
4. The finished files appear above the reply. If a later step fails, **Try again** can reuse a verified photo or image. With no new attachment, a follow-up edit uses the latest result on the current chat branch. To borrow a detail from an original, refer to its original number, for example “Use the colors from Image 2.” Expand the activity list to see which pictures the editor used.

For follow-ups, the planner gets a short excerpt of the preceding exchange on this branch. Ask to animate the new photo separately to start over. You can also ask to repeat just the movement with a new subject. If animation fails after the scene has passed review, you can ask to finish the animation.

### Edit an existing video

In **Normal** or **Unrestricted**, start with a clip in the chat or attach an MP4. Attach one new portrait or supply its desktop path. For example, “Have the person from this photo join on the right. Keep the existing motion and audio.” Without a side preference, the editor looks for space beside the original subject. Use a clear photo of one person, ideally with framing and lighting close to those of the clip. You can follow up on the result again.

Zawty renders movement for the added person separately with the mode’s LTX model. It separates the person from the background, tracks camera motion and places them behind existing foreground subjects on each original frame. For other visual changes, an edited guide frame supplies the change and optical flow carries it across the moving source. Changing the motion itself or asking for a new animation starts a new render and can change the soundtrack.

The original file stays intact. A full-clip edit writes a new H.264 video, checks timing and frame count, copies any AAC soundtrack and compares its audio packets with the source. A silent clip stays silent. The expanded activity shows the editor, frames processed, sound check and any visual review. The visual review samples frames and can miss artifacts.

**Limits.** Use one continuous shot of up to 20 seconds, constant 1–60 fps H.264 MP4, up to 1920 × 1080 or the portrait equivalent, with optional AAC of the same length. Use upright footage without a rotation tag. Leave at least 2 GiB free. Crowded shots, rapid camera moves, occlusions or major changes in pose can cause rough edges, drifting edits or a rejected result. When the added animation ends in an unexpected fade or cut, the editor can retime the usable part of that layer to fit. If the new animation briefly loses the face, the editor holds only the added person steady for up to a quarter second at 24 fps and reports the affected frame count. A longer loss stops the edit. The added person moves independently. Interactions, lip sync, exact likeness and matching shadows are not guaranteed. Default `./setup` includes the video editor. It needs both the image and video components.

The [local planner](app/turn_context.py) follows the [conversation history pattern](https://developers.openai.com/api/docs/guides/conversation-state) and uses [checkpoints on the current thread](https://docs.langchain.com/oss/javascript/langgraph/persistence) to resume work. Zawty uses its own SQLite database and local files for both. The planner selects an action. The app resolves the file IDs and checks permissions.

For a clear edit mismatch, Auto can try up to two corrections, switching compatible editors when possible. A repeated finding stops the loop. Explicit renders, manual model selection, prompt **Review** and retries skip this extra attempt. Inspect the result yourself. A model can miss visual errors, and the sampled preview frames alone cannot establish motion quality or verify sound.

On the desktop you can paste absolute image paths or local file URLs directly into a message. Put each path on its own line or in quotes. Enable **Allow local tools** and choose **Review commands** or **Full access**. Review mode asks before copying. The app makes private copies in the chat and leaves the originals untouched. Uploaded images come first, then paths in reading order. If the file was never copied, **Try again** on the failed reply can request a fresh import approval, including in Full access. To change the path, send a new message. In Isolated mode or on the phone, use attachments. If an older reply printed a tool request, choose **Review original request**, check the text and send it again. The app preserves the original message in the database and never runs a printed tool call.

## Create and edit media

Click an image to open the dark viewer. Use **Fit**, the mouse wheel, a pinch gesture or **+** and **−** to zoom. Drag to pan. Press **1** for actual size, **0** for Fit or **Page Up / Page Down** to browse the conversation’s images. Open **Image** for details or press **E** to select an area. Press **Esc** to leave a menu, selection or viewer.

### Transfer a face between two photographs

In **Normal → Auto**, attach two photos you have permission to edit, with one clear face in each. Say which photo supplies the face and which scene to keep. For example, “Use the face from the first photo in the second photo.” The default uses the reference’s lower-face expression and keeps the destination’s framing, pose and gaze as closely as possible. To retain the destination expression too, say “Keep the smile from the second photo.”

The app uses HyperSwap 1b for the face region, LivePortrait for expression and BiSeNet to match lip color where the outline is clear. The worker runs on the CPU to keep the chat model resident. It writes a full-size PNG, checks for a face and compares it with both inputs. Facial vectors exist only in the worker process. These checks can miss artifacts. Look closely at fine detail, teeth and expression. For multiple people, crop to one face first. Low-resolution faces and extreme angles can fail.

Manual renderer selections, enhanced or reviewed prompts, changes to the scene and other types of edits use the general image models. Setup installs the [portrait assets](app/portrait_assets.py) and [isolated runtime](packaging/portrait-requirements.lock) with the other image models. See [model terms](CREDITS.md#media-model-terms).

### Combine references

You can attach up to eight files in one message, including up to four images for an edit. Refer to the numbered thumbnails in upload order. Name the destination picture and what to take from each reference. For example, “Move the lamp from Image 1 into Image 2. Keep the room in Image 2.” The app can put the destination first for the editor while keeping the original numbers in chat. Use one image for a video or a selected-area edit. You can also refer to the latest local picture on the current chat branch.

To choose a renderer yourself, start with **+ → Create image** or **+ → Create video** before attaching a picture. Choose the renderer, duration or sound below the message box and select **Use for this draft**. **Use defaults** restores the mode’s settings. For GPU rendering, the chat model pauses to free GPU memory and restarts afterward. You can follow progress or stop a render in chat.

To discuss a prompt without triggering a render, choose **+ → Send as chat** in an ordinary draft or press **Ctrl + Enter**.

### Find an existing photo

With web access on, ask for a photo of a named public subject in a regular chat message. The app searches Wikidata for the subject, checks the corresponding Commons file and shows one image above its source link and credit. It sends the name to the lookup service and keeps the image with the conversation. If it cannot match the name confidently, it asks for clarification. If you request a capture year, the app checks the photo metadata and reports when it cannot verify a matching image. Search coverage depends on the subject and the available metadata. Retrieved photos stay out of **Creations**. Generated images and clips appear there even when the reply also contains the source photo.

### Optional image generation and editing

**Qwen Image 2.1 Omni Turbo** generates an image from text or edits one to four uploaded images using an eight-step adapter. The [Qwen Research License](https://huggingface.co/Qwen/Qwen-Image-2.1/blob/main/LICENSE) limits use to noncommercial research and evaluation unless you obtain a separate license. Review the [component terms](CREDITS.md#media-model-terms) before downloading.

Omni Turbo is included in `./setup`. Setup keeps your current model choices. To try it once, choose **+ → Create image**, attach your reference images if editing, click the renderer below the message box, select Omni Turbo and choose **Use for this draft**. To save it for a profile, open **Settings and tools → Media**. Choose **Image model** for new images or **Image to image** for edits, then **Save media defaults**.

For a combined edit, name each subject and give its image number. Specify which details to keep and where each subject belongs. Check the result for omissions, duplicates and changes in framing. A selected-area edit takes one reference.

### Optional image-to-video model

**Wan 2.2 A14B I2V** uses an uploaded image as the first frame of a silent video lasting about five seconds. Choose LTX for longer clips or generated audio.

Review the [model terms](CREDITS.md#media-model-terms), then run `./setup`. In **Settings and tools → Media**, choose a profile, set **Image to video** to Wan 2.2 A14B and choose **Save media defaults**. Attach one image and describe the motion in chat. Your text-only model choices stay the same.

### Choose how to handle prompts

In **Settings and tools → Media**, choose **Prompt mode** for Normal or Unrestricted, then select **Save media defaults**. This applies to new images, edits, videos and animations, including requests recognized from an ordinary message. For one request, choose **Create image** or **Create video**, click the prompt setting below the composer and choose **Use for this draft**.

- **Original** skips the optional rewrite. For combined edits and multi-step requests, the planner still separates instructions for each stage and aligns the image numbers with the renderer’s input order. This is the default.
- **Enhanced** asks the active local chat model to refine the wording and renders immediately. The model may change details. If it cannot produce a valid draft, the app stops.
- **Review** shows both versions above the message box. Edit the suggestion and select **Generate**, choose **Use original** to render your own words immediately, or select **Cancel**. The app waits up to 15 minutes without rendering and holds the current task slot. If the rewrite fails, you can still edit and approve the original. Retrying a reviewed request requires fresh approval.

The rewriter receives the message and media settings, including whether there is a reference or selection. It has no access to the source image, earlier messages, web search or desktop tools. Your message stays in chat. Expand **Enhanced prompt used** or **Reviewed prompt used** below a result to inspect and copy the wording sent to the renderer.

### Create an image or clip

- **New image** — describe the subject and framing. Choose square, portrait or landscape. For edits, **Match input** follows the proportions of the reference picture.
- **Edit an image** — attach, paste or drop a PNG, JPEG, WebP or GIF and describe the change. To use a specific earlier result, choose **Add to draft** on the picture or in **Creations**. To limit a change, open the picture, drag a rectangle and choose **Use selection**. The app blends the changed area back into the original and preserves the pixels outside it. To guide an edit without restricting its boundaries, tap the location and choose **Use point**.
- **New video** — describe the scene, movement and sounds you want. Both LTX models offer 5, 10, 15 or 20 seconds. In ordinary chat, the model can infer the nearest supported duration and whether you want sound. In **Create video**, set these controls directly. Choose **Generated sound** to create the soundtrack with the scene, or **Silent** to omit the audio track. Sound generation uses no microphone. The app checks for missing or silent audio and mismatched track lengths. It cannot guarantee accurate dialogue or that sounds match the action.
- **Animate an image** — describe what should move in the picture and ask for a clip. Include the desired duration, framing and sound in your message. The first frame conditions the video model. Choose a matching shape to minimize center cropping. An animated GIF supplies its first frame only.
- **Creations** — view previously generated images and clips, return to their source chats, save a copy or reuse a prompt. Retries keep the original render settings and create a new branch. Older v0.2.0 video retries still use FastWan.
- **Ask about a recording** — attach an audio or video file to a regular message. The app samples up to two still frames and transcribes up to the first three minutes of speech from one new recording. It reports what it used. It cannot establish continuous motion between those samples. Command tools are unavailable while the model reads a recording. You can give commands in the next message.
- **Take a screenshot** — in the desktop attachment menu, choose the area in the system dialog. The capture stays in your draft until you send it.

| MP4 renderer | Frame rate | Landscape | Portrait | Square | Audio |
| --- | ---: | --- | --- | --- | --- |
| Both LTX-2.3 variants | 24 fps | 512 × 288 | 288 × 512 | 384 × 384 | 48 kHz AAC or silent |
| FastWan 2.2 5B or Wan 2.2 A14B I2V | 16 fps | 832 × 480 | 480 × 832 | 640 × 640 | Silent only, 81 frames (about 5 seconds) |

Longer clips use more memory and time. Keep at least 2 GiB free on the app drive for LTX rendering. Each reference image can be up to 40 megapixels. The upload limit is 128 MiB per file. Outputs stay in the private `data/generated` directory. Only authenticated clients can retrieve them. A mobile client uses the PC for rendering.

## Setup options and storage

**Optional profiles on another drive.** The model picker also recognizes preconfigured Qwen4 IQ4 and Inkling 2 Mini runtimes. The installer does not fetch these experimental profiles. If you have prepared one with Strata, keep its launcher at `bin/strata` and its matching private run plan under `config/iq4-run.json` or `config/inkling-run.json` within the runtime directory. The plan must use the model name in the corresponding client profile, localhost on port 18766, one slot and a 16,384-token context. Use only a trusted runtime you own with directory mode 0700. Link its directory at `engine/config/iq4-runtime` or `engine/config/inkling-runtime` inside the installation. Keep the drive mounted while selected. Switch back to a model on your system drive before unmounting. IQ4 uses the Qwen4 effort setting. Inkling uses medium effort. See [measurements and limitations](BENCHMARKS.md).

The **247 GB** estimate combines 70 GB for the Qwen4 base install, 55 GB for Gemma setup, 9 GB for Klein 4B, 12 GB for Klein 9B, 2 GB for portrait editing, 13 GB for Omni Turbo, 18 GB for FastWan, 20 GB for Wan A14B and 48 GB for both LTX sets. It includes temporary files. Actual download and final disk sizes differ. Gyro-S alone or together with Qwen4 changes the base estimate to 110 or 165 GB, respectively.

Setup verifies existing media weights against the sizes and SHA-256 hashes for [Klein 4B and FastWan](app/video_assets.py) and [Klein 9B, LTX, Omni Turbo and Wan A14B](app/studio_assets.py). Individual weight files may be symlinks to another drive. Keep the model directories themselves private and local to the installation. Mount the drive before setup or rendering. If setup finds a broken link or a mismatched file, it stops so you can check the original.

| Command | Result |
| --- | --- |
| `./setup --check` | Read-only prerequisite and device checks. |
| `./setup --model both --plan` | Install the signed runtimes and print download and memory plans. No chat weights or launcher. Use a fresh prefix for a separate trial. |
| `./setup --model qwen4` | Qwen4 35B A3B UD-IQ3_XXS, about 29.6 GB downloaded and 44 GiB installed with vision and prepared files. |
| `./setup --model gyro` | Qwen3.8 Flash Next Gyro-S, about 59.4 GB downloaded and 81 GiB installed with vision and prepared files. |
| `./setup --model both --phone --import-codex --import-zip /path/to/export.zip` | Install both profiles, import the selected histories and start interactive Android pairing. |
| `./setup --skip-gemma` | Skip the second chat model on a smaller install. |
| `./setup --skip-omni-turbo` | Omit Qwen Image 2.1 Omni Turbo (234 GB total). Ignored with `--skip-images`. |
| `./setup --skip-source-models` | Omit Wan 2.2 A14B I2V (227 GB total). Ignored with `--skip-video`. |
| `./setup --skip-images` | Omit both Klein models, portrait editing, Omni Turbo and SD Turbo. Video still installs the shared renderer. |
| `./setup --skip-video` | Omit both LTX models, FastWan, Wan A14B and the playback plugins. Keep FFmpeg and FFprobe for attachment analysis. |
| `./setup --skip-voice` | Skip Whisper. Keep document tools, OCR and read-aloud. |
| `./setup --model llama` | Reuse an existing LM Studio Vulkan 2.23.1 backend, Qwen3.6 27B Q4_K_M and matching BF16 projector at the exact paths in [fallback.sh](app/fallback.sh). No LM Studio download. |

Use `./setup --help` for additional options. You can set `--prefix` to a separate private, space-free installation path. The default is `$HOME/.local/share/qwen-desk-kit`. Commands below assume that directory. The source checkout stays separate from personal data. Repeating setup without `--model` keeps a recognized existing chat model selection. Skip options leave already installed weights in place.

## Continue your work

- **ChatGPT**. Open **Chat history > Import ZIP or JSON**. Use a genuine account export, including split conversation JSON. The app preserves local replies and branches on repeat imports. A title alone contains no recoverable conversation text. A desktop projection can include only recent turns or clipped text. Import the original export to restore whatever is present in it.
- **Codex**. Run `cd "$HOME/.local/share/qwen-desk-kit"` and then `python3 sync_history.py --codex` to preview. Add `--apply` to import. The importer supports compatible local `state_*.sqlite` and `thread_history_*.sqlite` indexes. It reads direct user and assistant messages, dates, archive flags and project links where available. It excludes hidden reasoning, tool internals and subagents. Keep original project directories and attachments. A conversation import does not reproduce an executable session.
- **Open WebUI**. From the installation directory run `python3 importer.py --openwebui /path/to/webui.db` on a local database you control. Keep the original data folder. Linked files must be inside an allowed upload path.
- **Files and memory**. Add selected files in the composer. Create projects and save instructions in Settings. For longer conversations, the app keeps the full imported branch in SQLite and selects recent messages plus matching earlier passages within a finite context. The reply footer indicates shortened context. Optional legacy archive and timer support requires a compatible archive and explicit selection. External schedules are never activated automatically.

## Manage chats

New chats briefly show a provisional label. The active local model summarizes the first request in its original language, including short questions and image or video prompts. Only the first message text is used for naming. The title appears in the sidebar and chat header. If the model is unavailable, the provisional label stays. Renaming a chat takes precedence over automatic naming. Follow-ups, retries, imports and scheduled runs keep their existing titles.

Hover over a chat and select **…**, right-click it, or tap **…** on a phone. Choose **Pin chat** to keep it above projects, **Archive chat** to set it aside or **Delete chat** to remove it. Deletion requires confirmation and removes all local branches. It also removes the chat’s private images, videos, thumbnails, uploaded files, generated documents and imported attachment copies from disk. Files shared with another chat or the library are kept. If removal fails, the app reports it and retries at service startup. Original exports remain intact. Reimporting an export can restore its original messages, but cannot recover deleted local replies.

For a **Titles only** entry, open it and choose **Remove title**. This only removes a placeholder from the local list.

A spinner marks work in progress. A blue dot marks a new reply until it appears in a focused chat. These markers and pins are shared with paired devices.

Open the right sidebar to find **Outputs** and **Sources** for the current branch under **Files**. **Overview** has a conversation outline. **Activity** shows steps, timing and model-reported token counts when available. Choose **Show thinking** for expanded live activity. This displays public operations without exposing private reasoning. Older messages may have limited statistics.

## Dictation

Desktop capture uses the audio service in your signed-in session. It works with PulseAudio or PipeWire’s PulseAudio compatibility service (`pipewire-pulse`). Setup installs Debian’s `pulseaudio-utils` for input selection (`pactl`) and recording (`parec`). It includes local Whisper Base transcription by default. Use `./setup --skip-voice` to omit Whisper and keep the microphone test and read-aloud.

1. Open **+ → Dictation settings** or **Settings and tools → Dictation**. Choose **System default** or a specific **Microphone**. If that input disconnects, reconnect it or choose another and click **Refresh inputs**.
2. Click **Test microphone** and speak. Watch the level meter for up to 10 seconds. The test discards the audio without transcribing it. If the meter stays flat, check the mute switch and system input volume.
3. Choose **Spoken language** or **Automatic detection**, set a **Recording limit** of 30 seconds to 3 minutes, then click **Save dictation settings**.
4. Click the microphone or press **Ctrl+Shift+D** to start. Click the checkmark or use the shortcut again to finish. Press **Esc** while recording to discard. The recording ends automatically at the limit. Review the transcript in the draft before sending it.

The app keeps audio in memory and transcribes it on the PC. The [paired Android companion](PHONE.md) uses the phone’s microphone and sends the recording to the PC over the private connection. The phone has separate language and duration settings and cannot select or activate a desktop input.

## Delegate a question

Choose **+ → Auto agents** or **Settings and tools → Tools → Agent delegation**. The choice applies across chats. **Auto agents** lets the local planner select up to three specialties across research, software, systems, data analysis, writing, design, science and independent review. A single specialty guides the main answer. For multiple specialties, each gets a separate pass. **Agents on** requests independent checks on eligible turns, including short questions. **Agents off** keeps the main assistant and the normal routing of media requests.

For example, when comparing two proposals, the planner can ask the **Analyst** to check the totals and the **Reviewer** to look for missing assumptions. They use the same local model one at a time, with separate contexts. With tools enabled, each may request one read-only lookup in supplied text, attachment previews or already retrieved sources. The Analyst and Data analyst can use that request for arithmetic. Workers cannot browse, run commands, open other files or change desktop permissions. The main assistant handles any authorized actions and combines the findings into one reply.

Expand **Worked for…** and the agent report beneath a reply to see roles, status, tool counts and available token totals. Extra passes take time and can repeat the same mistake. If a check fails, the main assistant can continue. Direct renders, recording previews, continued answers and scheduled workflows skip delegation.

## Explanations, source links and diagrams

Qwen4 now defaults to **High** reasoning. The model can use up to 4,096 reasoning tokens within an 8,192-token completion. The app checks long prompts against the running engine’s token counter and makes room for a reply. This can leave older turns out of the model input. The original conversation stays in your local database. When you choose Qwen4 manually, use **Low** or **Off** in Model settings to reduce reasoning time.

- **Web on** is the default. The local model decides whether a request needs research or a clarification. Local calculations and writing can stay on the PC. A question with both a desktop inspection and a public research request can use both, provided desktop access and local tools are enabled.
- **Research** breaks a question into facts to check. The planner tries to preserve exact names, check each side of a comparison and search for exceptions. Standard searches can run three or five passes. Complex requests with publication dates and high reasoning can use up to eight, and deep research can use up to nine. For decisions, the planner can search for concrete options, measurements and risks separately. The answer should distinguish expert claims from the model’s own conditional assessment. When comparing an attachment against public sources, review the proposed batch of up to four searches. The file stays local and you can choose to use files only. On sparse results it can try up to two shorter searches per pass, using words from the public queries. The reader can open public HTTPS pages and extract text from PDFs up to 4 MB in the isolated document worker. A search result and a verified page are labeled separately.
- **High reasoning** gives the planner and source reviewer separate thinking budgets. For each requirement, the app checks that a supporting excerpt actually occurs in a page it opened. A match confirms the text is present. The model still has to judge whether that text supports the claim. The final review checks the exact request, calculations and citations. On longer general or research answers with sources, an optional final check can trim one unrelated closing paragraph. It can only return an existing prefix of the reply. These extra calls take time and can still miss a fact or draw a wrong conclusion.
- **Inspect the evidence** by opening a numbered citation or **Search and excerpts** under the answer. The saved record includes search terms, time, pages and passages. A search snippet has a different label from a page the app opened. Weak or incomplete evidence is flagged. Using the same model to check its own work cannot guarantee correctness. Timings depend on the question and the available evidence.
- **Web auto** favors short factual lookups. **Web off** stops automatic internet requests. Use **+ → Web on** to change the preference across chats. The standalone search panel is always an explicit request to send your query.
- **Choose search providers** by editing the installed copy of [search_providers.json](app/search_providers.json). It is an ordered list of public HTTPS endpoints with HTML, JSON or RSS format settings. A fresh setup includes DuckDuckGo, FreeSerp’s web index, Mwmbl and Bing RSS. For date-limited searches, the app also checks Bing News RSS and sends the requested date range to providers configured to filter by publication date. Index dates help rank leads. Only publication dates verified on the opened page qualify an article for a strict window. To pace a provider, use the optional string field `interval_ms` in its configuration. Setup refreshes the previous unedited default list. It keeps customized lists. Compare yours with the linked file to opt into new providers or date filters. Remove entries you do not want or use an empty array to disable these providers. The app reads this file for each search. A user-supplied link can still be fetched with Web on. Use Web off to disable all automatic lookups.

- **Research the web** lets you submit an exact query even with automatic research off. Choose **Add results to draft** to attach search snippets. Prior replies keep their saved sources. A visual workflow may repeat a lookup if its source was unavailable.
- **Regenerate** under a public research answer runs a fresh search when web access is enabled. It uses the selected conversation branch and keeps requested publication dates. For example, “Find studies written in the past two months” can refine the preceding search. If the search fails, the app does not search local files for a substitute. With Web off, it can reuse the selected answer’s saved evidence. Manually attached results, private follow-up instructions added while a task was running, and research involving uploaded files do not authorize a new public search on retry.
- Choose **+ → Tools and skills → Diagrams** for a process explanation. Or ask for a diagram in normal chat. A fenced `flow` block with a chain such as `Client -> Router -> Server` becomes an accessible local SVG. Unsupported diagrams stay as code. No script, remote image or arbitrary SVG from the model is executed.
- The desktop uses platform fonts by default. If you have permission to use OpenAI Sans, put your own WOFF2 files in the private installation’s `data/fonts` directory. Start with `OpenAISans-Regular.woff2`. Optional faces are Light, Medium, Semibold and Bold, with an optional Italic suffix on all five weights. The package does not include or download font files.
- **Continue answer** finishes a cut-off reply on a separate branch without rerunning tools. **Generate another answer** on your message retries the original question with the current settings. Review command examples before use, particularly any proposal to change administrator permissions.

## Privacy and control

Chat and inference listen on authenticated IPv4 loopback ports 18765 and 18766. The optional [phone gateway](PHONE.md) uses pinned HTTPS on the PC's Tailscale address at port 18767. Never publish your data directory, phone pairing file, relay profile, logs, API keys or signing materials. Local file permissions protect data from other ordinary accounts. Use disk encryption and private backups for protection at rest.

Isolated Python and file preview workers use Bubblewrap and seccomp with no network. The desktop can extract text, recognize English, Dutch and Arabic scans, run Python, and create PDF, DOCX, XLSX and PPTX files. Image and video rendering pause the language model and restore it afterward. Automatic research uses the current question and can reuse earlier public search phrases from the selected branch. A local classification step can identify the kind of answer you asked for and select relevant phrases by number. It does not send files, chat transcripts or saved memory to search providers. Query text can include words or names you typed. The default search services are DuckDuckGo, FreeSerp, Mwmbl and Bing. Any configured provider may receive the search terms. An immediate reply to a clarification can use the earlier public request. A named public project can lead to a direct documentation check. The model sees only the retrieved text as evidence. Those services and visited sites see the PC’s public network address. No paid search key is required. Search can be unavailable or rate-limited. Turn **Web off** to keep automatic requests local.

Ordinary automatic research skips host-only questions and direct image and video generation. Schedules use the permissions chosen at setup. New attachments require a reviewed batch of queries before a public search. A visual workflow can include a separate photo or research step with Web enabled. That step receives a public subject or phrase from the current request. Local reference images stay on the PC. While answering from web evidence, the model has no desktop command tools. The PC fetches public links, related references and selected source images. An opened page can still be outdated or misleading. No account login is used. Page fetching rejects private network destinations and validates every redirect. These checks reduce risk. Treat web content and commands as untrusted.

### Desktop access

Choose **+** and click the current access level, or open **Settings and tools → Desktop**. Pick **This chat** for a single conversation or **Desktop default** for new and existing chats without their own setting. Select a level and apply it. **Use desktop default** removes a chat’s override. Access persists until you change it, including across app restarts. Fresh installations start in **Isolated** mode. A draft choice applies when the first message is sent. An unsent access choice expires if the app is closed.

| Level | What runs on your desktop |
| --- | --- |
| **Isolated** | Python runs in a disposable offline worker with only selected inputs. The worker’s temporary filesystem does not represent the installed disks. |
| **Review commands** | The assistant can read live hardware measurements. Approve image imports and review commands or Python scripts before they run as your signed-in Linux user. |
| **Full access** | Confirm your choice once locally. Explicit local image references can be copied into the conversation. Shell commands and Python run with your Linux user’s permissions, filesystem and network access. The app does not ask again for each command or impose a 30-minute expiry. |

Review cards appear above the message box for desktop actions. Corrective passes after an outcome check require approval for new desktop commands even in Full access. Read the file list, command or script before approving. Click **Deny** to decline. The app shows a running command only in its active chat. For **Full access** and **Open Python**, the panel temporarily closes so you can review above the message box. Press **Esc** to decline and return to the panel. Approved script output appears in the Python editor. Switching chats cancels a pending manual review. Desktop reviews expire after two minutes. Linux password prompts and the screen picker remain in the operating system.

Enable local tools in **+ → Tools and skills** for chat requests. In either direct mode, ask about your PC’s hardware and expand **System readings** under the answer. The overview reads Linux CPU, memory, graphics, board, storage and filesystem information. Where firmware exposes it, the memory report distinguishes slot occupancy, configured transfer rate and stored memory profiles. It omits module serial numbers. A stored profile does not prove that the profile is active. Some hardware details depend on the drivers and firmware data available. The **Open Python** panel follows the same access level.

**Full access** can change or delete files, use credentials, launch applications and send requests online. Use it with trusted instructions and content. Restrict its scope by choosing **This chat**. Turn it off by selecting **Isolated** or choose **Review commands**. Changing the default leaves explicit overrides intact. Linux permissions still apply. The administrator tool uses GNOME Terminal for sudo authentication. Never type passwords into chat. The desktop does not install passwordless sudo rules. Screen capture uses the operating system picker. Web research runs separately from desktop tools. Phones and scheduled workflows cannot issue host commands.

## Workflow measurements

For version 0.6.0, the desktop test started with a five-second clip of a fictional adult turning his head, with one additional portrait supplied by path in the next message. Both profiles ran local intake, animated the added person separately and reviewed the resulting video. After an early run showed a fade on the added person, the final compositor replayed the same generated layers with end-of-shot checks enabled. Neither test clip nor the portraits are distributed with the app.

| Measure on this shot | Normal | Unrestricted |
|---|---:|---:|
| Original frame timestamps retained at 24 fps | 120 of 120 | 120 of 120 |
| AAC packets with matching data, timestamps and duration | 236 of 236 | 236 of 236 |
| Frames with two faces detected | 120 of 120 | 120 of 120 |
| Correlation of frame-to-frame brightness changes around the original person | 0.9994 | 0.9996 |

The comparison used a fixed crop around the original person in the 512 × 288 video. Each sample measured the mean absolute difference between consecutive grayscale frames. The correlation describes that motion signal on this shot. It cannot establish likeness, interaction quality or performance on other footage.

In an earlier opening-frame experiment before version 0.6.0, the starting clip showed a steaming cup of coffee. The next message supplied a local photo of a flower and asked to include it on the table. Gemma planned and checked the result, Omni Turbo combined the photo with the opening frame, and LTX Open rendered the new video. The run took 348 seconds including review. The output was a 384 × 384 MP4 with 120 frames and five seconds of audio. The flower and cup were visible at the start, middle and end. This test checks composition and continuity. It does not measure facial likeness.

The following timings predate automatic engine selection and corrective edits. On the test PC, a two-image request used absolute desktop paths to combine a cup and a flower into a single image. Both modes placed the flower to the right of the cup. Each run included local planning, rendering, restoring the chat model and reviewing the output thumbnail.

| Configuration | Time to saved reply | Image |
| --- | ---: | --- |
| Normal with Qwen4 and Klein 4B | 88.7 s | 1024 × 1024 |
| Unrestricted with Gemma and Omni Turbo | 152.3 s | 1152 × 768 |

Two separate Normal runs tested passing a finished edit directly to LTX. Recoloring a cup and animating the result took 172.1 seconds. Retrieving a dated public photo, editing it and animating it took 158.4 seconds. Both videos decoded to 120 frames with five seconds of audio. These two timings were recorded before the optional visual review was added. Each measurement is one run at the stated settings. Different image sizes, model load times and web availability affect the results.

## Historical checks for v0.5.0

On the supported AMD workstation, the local Qwen4 model passed all seven [synthetic history tasks](app/benchmarks/continuity.py) at low effort. The median time was 7.9 seconds. Total usage was 29,092 input and 2,865 output tokens. The suite asks two chat, two work and three programming questions with corrections and irrelevant messages. This small sample measures recall under those conditions. It cannot establish general model quality.

In a separate `./setup --validate` run, the chat recall turn took 4.0 seconds, a generated still took 67.1 seconds and a five-second LTX clip with sound took 76.1 seconds. Checks covered decoding, stream presence, local speech synthesis, recorded audio transcription and model restart. These are individual turn times on an existing installation. They exclude the waits between turns and say nothing about artistic quality.

## Local measurements · v0.3.0

Single runs on Debian 13 with a Ryzen 5 7600X, 32 GB RAM and a Radeon RX 9070 XT 16 GB. Each cell gives **seconds until saved / peak whole-system VRAM** sampled during rendering. The app pauses the chat model and reloads it after the result is available. These timings exclude the reload. Background activity, drivers and random seeds affect results.

| Sample | Normal | Unrestricted |
| --- | ---: | ---: |
| Generate a clock image | 16.3 s / 9.8 GiB | 24.9 s / 9.7 GiB |
| Recolor the same uploaded clock | 38.9 s / 7.4 GiB | 61.5 s / 10.6 GiB |
| Poster lettering | 16.3 s / 9.8 GiB | 24.4 s / 10.1 GiB |
| Object placement | 15.4 s / 9.8 GiB | 24.4 s / 10.1 GiB |
| 10 seconds from text, with audio | 134.2 s / 13.1 GiB | 133.4 s / 13.4 GiB |
| 10 seconds from one image, with audio | 215.2 s / 13.1 GiB | 208.6 s / 13.0 GiB |
| 20 seconds from text, with audio | 256.2 s / 13.5 GiB | 239.9 s / 12.5 GiB |

The source image was identical between the two editing runs and between the two animation runs. Both models spelled the poster text correctly. The larger one duplicated a graphic element. Both changed more than the requested part of the clock. Use reference images for visual details that need to be accurate, and check speech before sharing a clip.

The paired videos use 512 × 288 pixels, 24 fps and 48 kHz stereo AAC. The 10- and 20-second outputs decoded to 240 and 480 frames. The 15-second portrait trial produced 360 frames and correctly omitted audio when requested. A separate FastWan run took 125.1 seconds to save 81 silent frames at 832 × 480. Compare these as different output formats.

On a whole-order arithmetic task, Qwen completed a direct answer in 38.5 seconds and an Auto agents run in 53.6 seconds. Gemma took 571.8 seconds with Auto agents. Both delegated runs planned, checked two assignments and synthesized the right total. This checks delegation and overhead on one example. It does not measure a general accuracy gain.

### Omni Turbo measurements

These six runs used the same PC, the Q5_K_M model, the eight-step adapter and original prompts. Each output was 1024 × 1024. The app sent the 512 × 512 reference photos in upload order. Times include loading the image model and saving the result in an isolated chat database. The chat engine was already paused.

| Input | Time | Visual check |
| --- | ---: | --- |
| Text only | 55.6 s | Generated the requested red teapot with white polka dots. |
| One image | 71.8 s | Recolored a cup and kept the latte art recognizable. |
| Two images | 93.2 s | Added the second photo’s flower to the right of the cup. |
| Three images | 241.1 s | Arranged all three objects in order but cropped the controller. |
| Four images, positions by number | 310.1 s | Repeated the cup and omitted the controller. |
| Four images, subjects named and numbered | 306.2 s | Placed each object correctly but invented button details. |

The two four-image runs used different random seeds. These examples show what can go wrong with multiple references. They do not establish a success rate or isolate the effect of wording.

## Historical performance · v0.2.0

The measurements below predate v0.3.0. They cover the earlier chat workflow, Klein 4B and silent FastWan clips. They do not measure delegation, Klein 9B or either LTX renderer.

Qwen4 High passed 32 of 33 matched tasks at a median of 3.18 seconds on the test PC. Gemma passed 23 at 17.76 seconds. GPT-6.1 Sol Medium passed 33 at 6.86 seconds, including CLI startup and networking. These small samples do not predict the accuracy of new answers. See [benchmark details](BENCHMARKS.md).

### Local media in v0.2.0

Each cell records one request on the test PC, from pressing Send until the result was saved. Both chat profiles used FLUX.2 Klein 4B for still images and FastWan for video. Each column used different scenes and shapes. Timings include routing and freeing GPU memory.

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
