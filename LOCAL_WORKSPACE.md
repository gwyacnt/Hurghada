# Working in Local AI

Run `./setup` in the checkout from your GNOME desktop session. [Hardware and disk requirements](README.md#install-on-debian-13) are unchanged for the supported GPU platform. The full model set now takes an estimated 247 GB of working space during a fresh install. Setup checks the user session, worker isolation, AMD graphics access, memory and storage before large downloads.

## Work across conversations

- In a project, open **+ → Project sources**. Add a note, files or a folder. Search by text or path. The file picker accepts up to 100 files at a time, each up to 32 MiB. Directory import skips hidden paths. Import saves a snapshot of up to 200,000 extracted characters per file. Reimport files when they change.
- Use **Remember this message** beside a message to save a decision. Outside projects, **+ → Personal memory** manages separate notes. The global instructions in **Settings → Memory** still apply across projects.
- Ask about the decision in another chat in that project. **Local sources** lists the passages supplied to the model. A matching message opens its source branch. A document entry opens its snapshot. The displayed line is the start of the selected excerpt.
- Use **Forget** to remove a saved source. Forgetting a pinned message excludes it from automatic recall across chats. The original conversation, source files and previous replies remain. Turn off recall of related user messages in **Settings → Memory** to use saved sources alone.
- The sidebar search jumps to a matching message on its branch. The composer saves text and valid attachment references on the PC, separately by branch and client. Give autosave a moment after typing. Temporary permissions, unsaved Canvas edits and region selections do not survive restart.

## Continue while a task runs

**Queue** sends a follow-up when the current request finishes. Same-branch follow-ups wait for the preceding reply. The PC runs one inference job at a time and stores up to 32 waiting requests. **Steer** redirects an active text answer at the next model step. It cannot rewind a command or change a running render.

**+ → Tasks** lists queued work, interrupted messages and saved replies. A dropped connection triggers polling again, without resending the request. After a backend restart, review paused prompts before resuming them. Check for changes on disk before retrying an interrupted command. Local desktop notifications use generic text for completion and review requests.

In **Settings → Workflows → New schedule**, choose a prompt, UTC time and weekdays. Save, review and enable it. Disable a schedule before editing or deleting it. Keep the PC awake and signed in. Missed runs are skipped. Scheduled replies use local chat without tools or web access.

## Research and local tools

**+ → Deep research** shows the proposed public search terms before a new search. Edit up to four lines, then choose **Start research**. While research is running, expand the plan and use **Change next searches** to replace the next pass. Changes cannot recall an already sent query. Open **Possible source disagreement** to compare conflicting quotations. An excerpt can support a statement without establishing the reliability of the publisher.

**Settings → Tools → Local connectors and browser** manages two separate desktop actions. Both require local tools and desktop access.

- Choose a folder reader or a trusted standalone Python MCP server using the standard library and stdio. Select the permitted tools, then choose **Save tools**. Start a prompt with `/mcp`. The connector runs without network access and gets a read-only view of its selected folder. Each tool call asks for permission, even with full desktop access.
- Start a prompt with `/browse` followed by a public HTTPS URL and your question. Approve pages individually. The reader can find text, expand details and follow links. It does not sign in, submit forms or run page scripts.

## Edit, compare and test

In an existing chat, open **Files** in the right panel.

| Tool | How to use it |
| --- | --- |
| Canvas | Choose **New document** or **Open in canvas** beside an answer. Edit Markdown, code, HTML, SVG, CSV or flowcharts. Preview, save versions, compare, load an earlier version, download or attach to chat. Save before closing. Previews are static. |
| Compare images | Select two available images and inspect them side by side. Use either version in the next message. Earlier images remain in the chat until deleted. |
| Code workspace | Enter the absolute path of a trusted Git repository and refresh. Review staged and unstaged hunks, send line feedback to chat, stage or unstage changes, discard an individual tracked hunk, apply a reviewed patch or run a test command. Create a separate branch and worktree for independent edits. Discarding a hunk permanently removes that change. |

## Talk to Local AI

Choose your microphone under **Settings → Dictation**. With an empty composer, open **+ → Voice conversation**. Speak, then pause. A live indicator shows microphone use and interim text. Local Whisper finishes the transcript before sending it. Local speech synthesis reads the finished reply in sentence chunks. The microphone stays off during playback. Press **Interrupt** or **Esc** while it speaks to resume listening, or **End voice** to exit. Voice turns use local text replies with tools and web disabled.

## How a turn runs

1. [Chat](app/chat.py) and the [task queue](app/tasks.py) bind the message to a branch and its access settings. [Workspace](app/workspace.py) supplies scoped, locally ranked excerpts within the context budget. It can select up to four sources, with related messages drawn from the 12 most recently updated other chats in a project.
2. The [planner](app/workflow_runner.py) and [router](app/auto_route.py) select installed capabilities under Auto. The [specialists](app/agent_team.py) share the local engine. The GPU can be handed from planning to rendering and back. Explicit choices still take precedence.
3. [Research](app/inquiry.py), coding tools or local media workers perform the selected steps. Drafts and tools have separate access checks. Public query planning happens before project excerpts are supplied. Privileged turns defer recalled reference text to a tool-free final pass.
4. The [reviewer](app/orchestrator.py) checks generated files and can revise an answer once using the observed tool results. The review has no permission to run commands. It may use the same local model. Research has separate [source checks](app/online_research.py). [Image review](app/media_review.py) compares framing and checks for excessive global color changes when a palette reference is identified. These checks can miss errors. The review does not certify identity or every frame of a video.
5. The app saves the reply and its references on the PC. A failed operation or incomplete check is visible in the activity or result details.

## Local data and network choices

Chat, inference, memory, voice processing, media and task storage use the PC. There is no hosted model or cloud sync. Files are private to the Linux account and are not encrypted by the app. A paired phone can access the same chat data over its authorized connection.

Setup downloads public packages and models. With web access on, public search terms, requested URLs and network addresses reach the relevant providers. Turn **Web off** before sensitive requests. Desktop shell commands can use the host's network independently, so use isolated mode for offline Python. Release checks and background source downloads in **Settings → Privacy** are separate and off by default. See [signed updates](SIGNED_UPDATES.md) for publisher trust, one-time installation and recovery. No signing key, external account, desktop elevation, phone pairing or power permission is granted by setup.
