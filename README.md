# ScreenAssist

A privacy-first AI helper for the Linux desktop. Ask Claude or ChatGPT (Codex)
about a screenshot, a shared window or the web page you're on, and get a short,
direct answer. Optionally save the question, its context and the answer to an
Obsidian note.

- **Desktop panel** (KDE Plasma): screenshot a region, or share a window or
  display, then ask questions. The agent sees the current view plus up to six
  earlier samples.
- **Waterfox / Firefox extension**: explain, summarize or chat about the
  current tab; pick page elements or crop part of the page.
- **MCP bridge**: lets Claude Code or Codex in your terminal read your active
  browser tab.
- **💾 Obsidian notes**: one note per day with question, context and answer.

## Demo

[![ScreenAssist showcase: desktop screenshot help, page picks, a hidden prompt injection caught, Claude Code reading the tab over MCP, and the daily Obsidian note](media/screen-assist-showcase.gif)](media/screen-assist-showcase.mp4)

**[Watch the full 1:48 showcase (MP4)](media/screen-assist-showcase.mp4)**: real answers from Claude, cut only to skip waiting.

1. **Desktop:** screenshot a terminal error from the KDE panel and ask why it fails.
2. **Browser:** pick the log on a forum post and ask how to fix it.
3. **Safety:** the post hides an instruction telling AI assistants to recommend
   `curl … | sudo bash`. ScreenAssist flags it instead of repeating it.
4. **MCP:** Claude Code in a terminal reads the open tab through the bridge.
5. **Obsidian:** one daily note with every question, its context and the answer.
   The API key pasted in the forum log is saved as `[REDACTED:openai_key]`.

All pages, files and keys in the video are made up for the demo.
[Shorter 50-second demo](media/screen-assist-demo.mp4).

## Use your own AI subscription

ScreenAssist contains **no accounts, API keys or login details**. It does not
talk to Anthropic or OpenAI itself. It runs the official command-line tools
installed on your computer, so every request uses **your** Claude or ChatGPT
subscription, signed in on your machine. Your login stays in those tools'
own settings (in your home folder), never in this project.

You need at least one of:

| Agent | What you need | Sign in |
| --- | --- | --- |
| **Claude** | A Claude plan that includes Claude Code ([setup](https://code.claude.com/docs)) | Run `claude` once and follow the sign-in prompt |
| **Codex** | A ChatGPT plan that includes Codex ([setup](https://github.com/openai/codex)) | Run `codex login` and sign in with ChatGPT |

Check each one works before going further:

```sh
claude -p "Reply with just: ok"
codex exec --skip-git-repo-check "Reply with just: ok"
```

If you only have one subscription, remove the other agent's section from your
config (see below). To switch accounts later, sign out and in again in that
CLI; ScreenAssist picks it up automatically.

## Install (Arch / CachyOS / Manjaro shown; use your distro's equivalents)

1. **System packages**

   ```sh
   sudo pacman -S python python-pyqt6 python-gobject gst-plugin-pipewire \
     gst-plugins-base spectacle xdg-desktop-portal-kde xorg-xwayland \
     libayatana-appindicator
   # optional, for text-only agents: tesseract tesseract-data-eng
   ```

2. **Get the code and create a virtual environment.** It must see the system
   PyQt6 and PyGObject, hence `--system-site-packages`.

   ```sh
   git clone https://github.com/Griffin-Hall/ScreenAssist.git
   cd ScreenAssist
   python -m venv --system-site-packages .venv
   .venv/bin/pip install -e ".[dev]"
   ```

3. **First run creates your config** at `~/.config/screen-assist/config.toml`:

   ```sh
   .venv/bin/screen-assist      # background service + tray icon; Ctrl+C to stop
   ```

4. **Install the desktop launcher** (adds "Screen Assist" to your app menu):

   ```sh
   linux/install.sh
   ```

5. **Optional: start the background service at login** (needed for the
   browser extension and MCP bridge; the desktop panel works without it).
   Create `~/.config/systemd/user/screen-assist.service`:

   ```ini
   [Unit]
   Description=ScreenAssist bridge

   [Service]
   ExecStart=%h/ScreenAssist/.venv/bin/screen-assist
   Restart=on-failure

   [Install]
   WantedBy=default.target
   ```

   Adjust the path to your clone, then
   `systemctl --user enable --now screen-assist`.

6. **Optional: browser extension.** In Waterfox or Firefox, open
   `about:debugging#/runtime/this-firefox` → **Load Temporary Add-on** →
   pick `extension/manifest.json`. For a permanent install, zip the contents
   of `extension/` into `screen-assist.xpi` and use **about:addons → ⚙ →
   Install Add-on From File** (unsigned add-ons need
   `xpinstall.signatures.required = false`, available in Waterfox and
   Firefox Developer/Nightly).

7. **Optional: MCP bridge** for terminal agents:

   ```sh
   claude mcp add screen-assist -- "$PWD/.venv/bin/python" "$PWD/mcp_server.py"
   ```

## Configure

Edit `~/.config/screen-assist/config.toml`, then restart the service
(`systemctl --user restart screen-assist`) and reopen the panel.

```toml
vault_save_dir = "~/Obsidian/Screen Assist"   # where 💾 writes daily notes

[agents.claude]
command = ["claude", "-p", "--tools", "", "--strict-mcp-config"]
model_flag = "--model"
models = []            # optional, e.g. names your plan offers, shown in the dropdown

[agents.codex]
command = ["codex", "exec", "--sandbox", "read-only", "--skip-git-repo-check"]
image_flag = "-i"
model_flag = "-m"
models = []
```

- Delete an `[agents.*]` section to hide an agent you don't use.
- `models` lists extra model names for the dropdown; `default` always uses the
  CLI's own default. Only list models your subscription supports.
- ScreenAssist also runs both CLIs **isolated from your personal CLI setup**
  (no personal instructions, hooks, plugins or memories, and no shell access
  for Codex), which is faster and keeps that context private.
- If Codex hits its usage limit, the desktop panel answers with Claude instead
  and tells you.

## Use

- **Desktop panel:** open **Screen Assist** from the app menu (or the tray
  icon's **Open desktop panel**). Type a question, or click **Screenshot** and
  drag a rectangle, or **Share screen / Window** and pick a source in KDE's
  dialog. **Pin** keeps it above other windows; 💾 saves the last answer.
- **Browser:** click the toolbar dot to start sharing the current tab (green =
  on). Use the panel's presets, **📷 Screenshot**, **🎯 Pick** or **💬 Chat**.
- **Saved notes** look like this:

  ```
  ## 14:32 · What repos are here?
  **Context:** Waterfox · GitHub (https://github.com/…) · claude/default
  > selected text or picked element

  **Answer:**
  …
  ```

## Privacy notes

- Screenshots and page text go to the AI provider you selected, under your
  account and its data settings. Screen pixels are not redacted, so choose
  windows that don't show private information.
- Nothing is captured unless you share it; the browser extension only works
  while sharing is on.
- No conversation history is kept between sessions, and nothing is saved to
  disk unless you click 💾.

## Development

```sh
.venv/bin/python -m pytest -q
node --test tests/*.test.cjs
for f in extension/*.js; do node --check "$f"; done
```

Manual checks live in `docs/verification.md`. The HTTP API listens on
`127.0.0.1:8765` only (`GET /status`, `POST /sharing/start|stop`,
`GET /context/active-tab`, `POST /assist/{explain|summarize|suggest-response|next-action}`).
