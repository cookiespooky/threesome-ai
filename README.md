# Threesome with models

A local web chat where you and several AI models share a conversation. Start with Claude and GPT, invite other
models, or talk to just one. Let them discuss a question and write a joint answer, or let each speak for itself.

Runs on Python 3.9 or newer with the standard library. No build step. The app has been tested on macOS.

## Start

1. Download the source and unpack it into a writable folder.
2. Choose at least one connection. Claude Code and Codex use their existing sign-ins. Their VS Code extensions can
   supply the command-line programs. You can also use a [Chat Completions endpoint](#other-models) without either CLI.
3. Double-click `start.command` on macOS or run `python3 server.py --open` from the project folder.
4. Open **Models** in the message box. Remove any participants you do not have access to. Pick a model and thinking
   effort where available, then choose **Save participants**.

The page listens on this computer at <http://127.0.0.1:8833>. To stop the server, press Ctrl+C in its terminal.
After updating the files, restart the server and reload any open tabs.

For guided setup, give your assistant [AI-SETUP.md](AI-SETUP.md) and this request.

> Help me set up Threesome with models on this computer. Follow AI-SETUP.md in my language. Check what I already
> have, help me choose participants and verify the setup without sending private data.

## Participants

Use **Models → Add model** as often as you like. Give each participant a different name. You can compare several
models from one provider or run the same model with different thinking settings. Each Claude Code or Codex
participant has its own session. Provider limits are shared.

New chats start with the last list you saved. Existing chats keep their own participants. Changing the list starts
fresh model sessions with the chat history. Earlier replies keep their authors. Adding a provider to an existing
chat will share prior messages and supported attachments with it on its next turn.

## Conversation

Choose a mode and turn limit next to **Models**. Each new question rotates who starts.

- **Joint answer** starts with a proposal. If every other participant accepts it on the first round, that answer
  stands. An objection restarts the vote. After a debate, one model summarizes the result and any disagreement.
- **Group chat** lets anyone reply to you or to another participant. Models take turns so they can read each
  preceding reply. A model can pass silently. The conversation pauses when everyone is done or reaches the limit.
- **Solo** appears when only one model is present. It answers directly.

The turn limit always allows at least one turn per participant. Each turn, including a pass, uses a model call.
A summary takes one additional call. More participants can increase latency, memory use and provider charges.

Write while a model is working to add context. Claude Code and Codex can take a message mid-turn. An HTTP model
receives it on its next turn. Adding a message during a joint summary reopens the discussion. **Stop** interrupts
the chat. A remote server may still finish a request it has received.

## Other models

For a local model server or cloud provider with an OpenAI-compatible Chat Completions API, create
`data/providers.json` in the project folder. Use [providers.example.json](providers.example.json) as a template.
Keep only the entries you need. For example, with a local server you might use

```json
{
  "local": {
    "url": "http://127.0.0.1:11434/v1/chat/completions",
    "models": ["your-local-model"]
  }
}
```

Replace the model ID and URL with the ones your server accepts. Use a short lowercase provider ID starting with
a letter. Use HTTPS for remote servers. Plain HTTP is allowed on loopback only. If the service needs a bearer
token, add a field such as `"keyEnv": "THREESOME_KEY_CLOUD"`. Set that environment variable privately and launch
the app from the same terminal. Keep the key itself out of JSON.

Restart the app, open **Models**, add a participant and choose the provider and model. These connections are
text-only. They receive the recent transcript with each request and have no access to local tools. The app
requests streaming responses and also accepts a single JSON completion. Token counts depend on the response.

## File access

Each new chat starts in **Read only**. Claude Code can read files in the chat's attachment folder. Codex can also
read basic system files. Both can search the web.

**Auto edits** allows Claude Code and Codex to read and change files outside the chat without confirmation.
Codex can run local commands. Access extends beyond the project to files your account can reach. Claude Code
retains restrictions on sensitive files such as Git configuration. Use this only with trusted content.

Give the full path to edit an original file. Uploading puts a copy in the chat. File access is saved per chat.
Wait for the models to finish or press **Stop** before changing it. Changing access starts fresh model sessions.
Switching back to **Read only** leaves earlier edits in place.

## History, files and usage

- Double-click a chat to rename it. Deleted chats move to `data/trash/`.
- Expand a reply to see progress details and the model's summary of its thinking when available.
- Attach, paste or drop files. The CLI models can receive text, PDFs, Office documents, images and eight frames
  from a video. Audio support depends on the selected Codex model. HTTP models receive extractable text only.
- The header shows token use per participant. Cached tokens count as input. Stopped replies may have incomplete
  counts. The sidebar shows subscription limits reported by Claude Code and Codex.

Optional tools include `ffmpeg` for video and audio and `pdftotext` for PDFs. macOS can also extract PDF text and
convert Office documents and HEIC photos using system tools.

## Privacy and configuration

Chat history and attachments are stored in plain files under `data/`. Each selected service receives the messages
and attachments it supports. Files read with tools can also enter the conversation. The CLIs keep their own local
history. The app disables connectors, plugins and MCP servers for its CLI sessions.

| Environment variable | Purpose |
| --- | --- |
| `THREESOME_PORT` | Local port, default 8833 |
| `THREESOME_DATA` | Private folder for chats and providers, default `data/` |
| `THREESOME_CLAUDE`, `THREESOME_CODEX` | Paths to the CLI programs |
| `THREESOME_KEY_*` | Optional bearer tokens referenced by provider entries |

Keep any custom data folder outside the source tree. Never upload your working folder or paste chat logs into
public issues. Use invented examples when reporting a problem.

## Development

Run `python3 -m unittest` for offline tests with simulated providers. Run `python3 check.py` for the public file
checks and tests in a clean temporary folder. With Node installed this also checks JavaScript syntax.
`python3 check.py --pack` builds `dist/threesome.zip` from the same list of files.

## License

The code and documentation are available under the [MIT License](LICENSE). Claude and GPT names and logos belong
to their respective owners. This independent project is unaffiliated with Anthropic and OpenAI.
