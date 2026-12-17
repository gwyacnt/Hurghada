# Working in Hurghada

Run `./setup` in the checkout from your GNOME desktop session. [Hardware and disk requirements](README.md#install-on-debian-13) are unchanged for the supported GPU platform. The full model set now takes an estimated 247 GB of working space during a fresh install. Setup checks the user session, worker isolation, AMD graphics access, memory and storage before large downloads.

## Work across conversations

- In a project, open **+ → Project sources**. Add a note, files or a folder. Search by text or path. The file picker accepts up to 100 files at a time, each up to 32 MiB. Directory import skips hidden paths. Import saves a snapshot of up to 200,000 extracted characters per file. Reimport files when they change.
- Use **Remember this message** beside a message to save a decision. Outside projects, **+ → Personal memory** manages separate notes. The global instructions in **Settings → Memory** still apply across projects.
- Ask about the decision in another chat in that project. **Local sources** lists the passages supplied to the model. A matching message opens its source branch. A document entry opens its snapshot. The displayed line is the start of the selected excerpt.
- Use **Forget** to remove a saved source. Forgetting a pinned message excludes it from automatic recall across chats. The original conversation, source files and previous replies remain. Turn off recall of related user messages in **Settings → Memory** to use saved sources alone.
- The sidebar search jumps to a matching message on its branch. The composer saves text and valid attachment references on the PC, separately by branch and client. Give autosave a moment after typing. You can choose among up to ten matching messages per conversation. Drafts preserve a valid image selection. Temporary permissions expire.

**Link folder** adds a local directory with an approval card. Visible text and code files refresh on desktop project access or **Sync now**. Each link indexes up to 250 files and 12 MB, with a 500 KB limit per file. Disconnect to remove its snapshots. Never link a directory containing secrets. A backup restores snapshots only. Link the original directory again to resume syncing.

**Remember preferences and decisions** is off by default. When enabled for a scope, the local model may save a short verbatim excerpt of a typed message to that scope. Review or forget saved excerpts in the same panel. Relevant hardware requests refresh the system measurements when desktop access permits it.

## Continue while a task runs

**Queue** sends a follow-up when the current request finishes. Same-branch follow-ups wait for the preceding reply. The PC runs one inference job at a time and stores up to 32 waiting requests. **Steer** redirects an active text answer at the next model step. It cannot rewind a command or change a running render.

**+ → Tasks** shows both desktop and paired phone jobs. Each device can steer tool-free answers. For work with desktop access, send directions from the desktop. Waiting drafts stay on the originating client’s list with a status shown on the other client. Manage pending requests from the device that submitted them. Closing the desktop revokes approvals. Queued isolated work can still run without desktop permissions.

After a disconnect, polling resumes without resending the request. A backend restart pauses queued prompts. Choose **Resume** after reviewing the saved options. Interrupted turns with saved research or tool observations offer **Finish from saved evidence**. This creates a text answer without repeating any searches or commands. An action interrupted before its outcome was recorded may have changed something on disk. Check before retrying. Media, connectors and unsaved files need manual review. Local desktop notifications use generic text for completion and review requests.

In **Settings → Workflows → New schedule**, choose a prompt, weekdays, time and time zone. The suggested time zone comes from the desktop. Local text is the default. You can opt into the clock, offline Python and document creation, or allow public web searches. Search terms go online. Schedules cannot issue desktop commands. Save, review and enable the schedule. Disable it before editing or deleting. Keep the PC awake and signed in. Missed times are skipped. A repeated hour during a clock change runs at most once.

## Research and local tools

**+ → Deep research** shows the proposed public search terms before a new search. Edit up to four lines, then choose **Start research**. While research is running, expand the plan and use **Change next searches** to replace the next pass. Changes cannot recall an already sent query. Open **Possible source disagreement** to compare conflicting quotations. An excerpt can support a statement without establishing the reliability of the publisher.

**Settings → Tools → Local connectors and browser** requires local tools and desktop access. Name a connector, review its source, select the tools you trust and choose **Save tools**. Start your question with `/mcp`. Every call requires approval, even with full desktop access. Check the target and arguments before approving a write.

| Source | Available actions |
| --- | --- |
| Folder reader or standalone Python MCP server | Read a snapshot of a chosen folder. The server runs offline, uses Python’s standard library and communicates over stdio. |
| Maildir or EML folder | Search plain-text excerpts from up to 100 recent messages. Save an unsent draft as a new `.eml` file. No mail is sent. |
| Local ICS calendar | Read events or write a new `.ics` event file. Event creation uses UTC. Recurring dates are listed without expanding every occurrence. |
| SQLite database | List ordinary tables and inspect up to 25 rows at a time. Access is read-only. |
| Home Assistant | Enter a private LAN IP with trusted HTTPS or use loopback HTTP. Supply the absolute path to a token file owned by you with permissions `600`. Keep the token out of chat. Read a named entity or change a named light and check the returned state. |

For a public page, use `/browse` followed by a public HTTPS URL and your question. Approve pages individually. This reader can find text, expand details and follow links. It does not sign in, submit forms or run page scripts.

For interactive sites, enter the URL and choose **Open interactive browser**. Sign in and operate forms yourself. Select text or choose **Review text for chat** to preview visible page text. Remove private information before approving the transfer. Add your question after the one-time `/page` code and send it in the same chat within ten minutes. That answer uses the reviewed excerpt with tools disabled. The private WebKit window keeps its own temporary cookies and closes after 15 minutes. Only text you approve transfers from the browser. The saved reply may quote that text.

For a private file comparison, choose **Deep research**, attach the document and describe the public facts to check. Review the proposed public phrases. The search uses that single batch. Select **Use files only** to keep the request offline. The local model receives the extracts and public evidence together.

## Edit, compare and test

In an existing chat, open **Files** in the right panel.

| Tool | How to use it |
| --- | --- |
| Canvas | Choose **New document** or **Open in canvas** beside an answer. Edit Markdown, code, HTML, SVG, CSV or flowcharts. Compare saved revisions or restore a previous version. The editor autosaves changes. Test interactive HTML, CSS and JavaScript with offline clicks, scrolling and text input. External resources are unavailable. |
| Compare images | Select two available images and inspect them side by side. Use either version in the next message. Use **+ → Image history** to follow branches or open the conversation at an earlier result. |
| Code workspace | Enter the absolute path of a trusted Git repository and refresh. Review staged and unstaged hunks, send line feedback to chat, stage or unstage changes, discard an individual tracked hunk, apply a reviewed patch or run a test command. Create a separate branch and worktree for independent edits. Discarding a hunk permanently removes that change. Browse the file tree, switch branches and review detected test commands. Live diffs and an approved plain-text terminal require full access. |

The spreadsheet editor supports arithmetic, SUM, AVERAGE, COUNT, MAX and MIN. XLSX exports contain the calculated values. Edit and export slides, or use the image editor to crop, rotate, mirror, adjust lighting, draw, outline and cover areas. Export edits as PNG.

## Talk to Hurghada

Choose your microphone under **Settings → Dictation**. With an empty composer, open **+ → Voice conversation**. Speak, then pause. A live indicator shows microphone use and interim text. Local Whisper finishes the transcript before sending it. Plain-text answers can begin playing in complete sentences during generation. The saved reply can include corrections. Press **Interrupt** or **Esc** during playback to speak again, or **End voice** to exit.

On the desktop, turn on **Hands-free** to interrupt by speaking during a reply. This keeps the microphone active. Wear headphones to reduce speaker echo. The setting lasts for this conversation. Select **Review tools** to review each transcript before allowing offline Python, document creation or the clock for that turn. Voice turns cannot authorize public searches or desktop commands.

## How a turn runs

1. [Chat](app/chat.py) and the [task queue](app/tasks.py) bind the message to a branch and its access settings. [Workspace](app/workspace.py) supplies scoped, locally ranked excerpts within the context budget. The local model can expand concepts for retrieval. Results include up to eight excerpts, scanning as many as 200 recent messages per active branch from 64 other project chats.
2. The [planner](app/workflow_runner.py) and [router](app/auto_route.py) select installed capabilities under Auto. The [specialists](app/agent_team.py) share the local engine. The GPU can be handed from planning to rendering and back. Explicit choices still take precedence.
3. [Research](app/inquiry.py), coding tools or local media workers perform the selected steps. Drafts and tools have separate access checks. Public query planning happens before project excerpts are supplied. Privileged turns defer recalled reference text to a tool-free final pass.
4. The [outcome checks](app/goal_loop.py) can split a complex task into six deliverables, compare the draft with tool results and document excerpts, and return incomplete work to the executor up to twice. Corrections require review for host commands even in Full access. Review results are saved in the reply. A separate [reviewer](app/orchestrator.py) can revise the response. The review has no permission to run commands. It may use the same local model. Research has separate [source checks](app/online_research.py). [Image review](app/media_review.py) compares framing and checks for excessive global and localized color changes when a palette reference is identified. These checks can miss errors. The review does not certify identity or every frame of a video.
5. The app saves the reply and its references on the PC. A failed operation or incomplete check is visible in the activity or result details.

## Local data and network choices

Chat, inference, memory, voice processing, media and task storage use the PC. There is no hosted model or cloud sync. Files are private to the Linux account and are not encrypted by the app. A paired phone can access the same chat data over its authorized connection.

Setup downloads public packages and models. With web access on, public search terms, requested URLs and network addresses reach the relevant providers. Turn **Web off** before sensitive requests. Desktop shell commands can use the host's network independently, so use isolated mode for offline Python. Release checks and background source downloads in **Settings → Privacy** are separate and off by default. See [signed updates](SIGNED_UPDATES.md) for publisher trust, one-time installation and recovery. Setup installs the public verification key on new machines. Account authentication, desktop elevation, phone pairing and power management remain personal choices.
