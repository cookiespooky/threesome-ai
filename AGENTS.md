# Threesome with models

A local chat with a configurable list of AI participants. Use `AI-SETUP.md` for installation help.
Python standard library and plain JavaScript, no build. Code, interface and documents are in English.
The models answer in the user's language.

- `models.py` implements `turn`, `steer` and `interrupt` for both CLIs. Each Claude participant has a separate
  session. Codex shares one app server with a separate thread for each participant in each chat.
- `providers.py` validates participant lists and implements stateless text requests to configured endpoints.
  Keep URLs and credentials on the server. Never pass provider keys to the CLIs or return them in errors.
- `chat.py`: sessions on disk, the talk, the prompts, token totals. `App` holds the chats, `Room` is one chat, `Hub`
  sends events to the pages.
- `media.py`: what each model gets of an attachment.
- `server.py`: HTTP, server-sent events, uploads. `web/`: the page.
- `data/`: private chats. Never commit or publish it, never put it on a screenshot.

Run `python3 -m unittest` for offline tests. Before a commit run `python3 check.py`. It checks the public file list
and runs tests in a clean copy. Add new public files to `check.py`. Optional private expressions live in
`~/.config/threesome/private-words`, one regular expression per line. Only publish on the owner's word.
After a CLI update, test a real message and a mid-turn addition with the user's agreement.

Rules that must hold:

- Every new chat starts read-only. Only explicit Auto edits in that chat grants wider file access.
  Keep the Claude tool list and the Codex thread profile in sync with this choice. Never reuse model sessions
  across a permission change or store write access in global defaults.
- Group chat allows silent passes and has a turn limit. Only joint answers use verdicts and summaries.
- The server listens on 127.0.0.1 and refuses foreign `Host` and `Origin`.
- Use participant IDs for sessions, messages and totals. Use provider IDs for model lists and account limits.
  Resumed sessions receive only unseen messages from others. See `seen` and `skip` in `Room.memory`.
- Lock order: `Room.lock`, then the lock of the model's link, then `Hub.lock`. Never call `emit` under the link's lock.
