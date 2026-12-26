# Set up Threesome with models

Use this guide when someone wants help installing the chat. Speak their language. Use the English button names
shown on the page. If you have terminal access, check the machine yourself and do the steps you can. Otherwise
give one step at a time and wait for the result. Never ask for passwords, tokens, cookies or sign-in codes in chat.

## 1. Find the project

Find the folder containing `server.py`, `web/` and `README.md`. If the user downloaded a ZIP, extract it first.
Use a writable folder. Keep existing chats and provider settings when updating. Do not copy a fresh `data/` over
an existing one. Check whether `THREESOME_DATA` points elsewhere.

Check `python3 --version` or `py -3 --version` on Windows. Use Python 3.9 or newer. No pip or npm installation
is needed. For an offline check, run `python3 -m unittest` in the project folder. Use the working Python command
throughout this guide.

## 2. Choose connections

Ask which models the user wants and whether any conversation must stay on the computer. For private local use,
choose only a trusted local endpoint and remove all cloud participants before the first message.

- For Claude, check for Claude Code. For GPT, check for Codex. The app searches PATH and supported editor
  extensions. To check discovery without a model call, run
  `python3 -c "from models import binary; print(binary('claude'))"` or replace `claude` with `gpt`.
  If a program is elsewhere, set `THREESOME_CLAUDE` or `THREESOME_CODEX` to its executable path before starting.
  Ask the user to sign in directly in that program if necessary. Only install programs they plan to use.
- For a local or hosted Chat Completions service, get the full endpoint URL and exact model IDs from the user or
  their installed server. Keep credentials out of the URL. Explain what data will reach that provider and whether
  the user expects usage charges. Do not download models or start paid requests without their agreement.

## 3. Configure optional HTTP models

Skip this section for a CLI-only setup. Create the private data directory if necessary. Merge the required entries
from [providers.example.json](providers.example.json) into `providers.json` inside that directory. The default path
is `data/providers.json`. Preserve existing providers. Remove sample placeholders from entries you add.

Choose a unique lowercase ID such as `local` or `cloud`. The IDs `claude` and `gpt` are reserved. Each entry has
a full Chat Completions URL and a nonempty `models` list. Use HTTPS outside loopback. Never send a secret to a
service other than its intended provider. If authentication is required, use `keyEnv` with a name beginning with
`THREESOME_KEY_`. The user sets the value privately in the environment of the server process. Do not print it.
No .env file is loaded automatically. HTTP models receive text and cannot edit files.

## 4. Start and select participants

Run `python3 server.py --open` in the project folder or double-click `start.command` on macOS. Use the terminal
where the variables are set when relying on environment settings. The default page is <http://127.0.0.1:8833>.
Keep the loopback binding. If another application owns the port, choose a free one with `THREESOME_PORT`.
After changes to providers, restart the server and reload the page. Check for active conversations first.

1. Open **Models** and remove unused participants with the × button. One participant is enough.
2. Choose **Add model** for each additional participant. Pick a provider, model and thinking effort when available.
   Use different names, even when comparing two configurations of one model. Choose **Save participants**.
3. Use **Group chat** for independent replies or **Joint answer** for review and a shared conclusion. Explain
   that each participant can use one or more model calls. The list also becomes the default for new chats.
4. Keep **Read only** unless the user explicitly requests **Auto edits** for this chat. Explain that Claude Code
   and Codex can then access files outside the project without confirmation and Codex can run commands.
   Selecting a new provider in an existing chat shares prior context with it.

## 5. Verify

Confirm the page shows the chosen participants. The sidebar reports only Claude Code and Codex subscriptions.
An unused CLI may show an error without affecting other providers. If the user wants a live check, use a new
read-only chat and a harmless prompt such as "Suggest a short name for a garden club." Verify the authors and
that Stop works. A silent pass in Group chat is normal.

For an error, ask for the short message with personal details removed. Check the provider ID, selected model,
endpoint path, credentials in the launching environment and program versions. Never paste the full environment
or private session files. A missing provider can be restored in the configuration or removed in **Models**.
Finish by telling the user how to reopen the app, where chats are stored and how to stop the server.
