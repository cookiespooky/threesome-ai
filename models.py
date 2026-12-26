"""Claude and GPT behind one interface, through the CLIs the user is already signed in to.

Claude: a `claude -p` process with streaming JSON in both directions, one per participant per chat.
GPT: one `codex app-server` process for all chats, one thread per participant per chat.
Both accept a message in the middle of a turn. File access is read-only unless enabled for this chat.
"""
import base64, collections, glob, json, os, queue, shutil, signal, subprocess, threading, time, uuid
from datetime import datetime
from pathlib import Path

SILENCE = 900  # seconds without a single event before a turn is given up
IMAGE_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
}
EDITORS = (".vscode", ".vscode-insiders", ".cursor", ".windsurf")


class ModelError(RuntimeError):
    pass


def empty_usage():
    return {"input": 0, "cached": 0, "output": 0, "reasoning": 0}


class Stopped(Exception):
    """The turn was interrupted; carries what the model spent before that."""

    def __init__(self, usage=None):
        super().__init__("stopped")
        self.usage = usage or empty_usage()


def binary(who):
    """An explicit path, then PATH, then the copy bundled with an editor extension."""
    name = {"claude": "claude", "gpt": "codex"}[who]
    found = os.environ.get("THREESOME_" + name.upper()) or shutil.which(name)
    if found:
        return found
    pattern = {
        "claude": "anthropic.claude-code-*/resources/native-binary/claude*",
        "gpt": "openai.chatgpt-*/bin/*/codex*",
    }[who]
    paths = [
        path
        for editor in EDITORS
        for path in glob.glob(str(Path.home() / editor / "extensions" / pattern))
        if Path(path).name in (name, name + ".exe")
    ]
    if not paths:
        title = {"claude": "Claude Code", "gpt": "Codex"}[who]
        raise ModelError(
            f"{title} was not found. Install the {name} program or the {title} extension for VS Code."
        )
    return max(paths, key=os.path.getmtime)


def child_env():
    """Subscriptions, not API keys; and the proxy from Claude's settings when started from Finder."""
    drop = ("CLAUDE", "ANTHROPIC", "OPENAI", "THREESOME_KEY_")
    env = {k: v for k, v in os.environ.items() if not k.startswith(drop)}
    try:
        text = (Path.home() / ".claude/settings.json").read_text(encoding="utf-8")
        saved = json.loads(text).get("env", {})
        for key in ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY"):
            if key in saved:
                env.setdefault(key, saved[key])
    except (OSError, ValueError, AttributeError):
        pass
    return env


class Process:
    """A child that speaks one JSON object per line."""

    def __init__(self, cmd, cwd, on_event, on_exit):
        self.noise = collections.deque(maxlen=20)
        self.write_lock = threading.Lock()
        self.proc = subprocess.Popen(
            cmd,
            cwd=str(cwd),
            env=child_env(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            start_new_session=True,
        )
        threading.Thread(target=self._read, args=(on_event, on_exit), daemon=True).start()

    def _read(self, on_event, on_exit):
        for line in self.proc.stdout:
            try:
                event = json.loads(line)
            except ValueError:
                if line.strip():
                    self.noise.append(line.strip())
                continue
            if isinstance(event, dict):
                on_event(event)
        self.proc.wait()
        on_exit()
        for pipe in (self.proc.stdout, self.proc.stdin):
            try:
                pipe.close()
            except OSError:
                pass

    def write(self, data):
        try:
            with self.write_lock:
                self.proc.stdin.write(json.dumps(data, ensure_ascii=False) + "\n")
                self.proc.stdin.flush()
        except (OSError, ValueError) as exc:
            raise ModelError("The model's program has closed. " + self.tail()) from exc

    def alive(self):
        return self.proc.poll() is None

    def tail(self):
        return " ".join(self.noise)[-500:]

    def close(self):
        try:
            os.killpg(self.proc.pid, signal.SIGTERM)
        except AttributeError:  # Windows
            self.proc.terminate()
        except (ProcessLookupError, PermissionError):
            pass


# ---------------------------------------------------------------- Claude


class Claude:
    """One conversation. `parts` is everywhere a list of ("text", str), ("image", path), ("audio", path)."""

    TOOLS = "Read,WebSearch,WebFetch"

    def __init__(self, cwd, system="", session=None, keep=True, *, auto_edit=False):
        self.cwd, self.system, self.session, self.keep = cwd, system, session, keep
        self.auto_edit = auto_edit
        self.lock = threading.RLock()
        self.child = self.setup = None
        self.events = queue.Queue()
        self.waiters = {}
        self.pending = set()  # messages written to the CLI and not yet taken by the model
        self.open = self.stopping = False
        self.streamed = {}
        self.used = time.time()

    def _start(self, model, effort):
        if self.child and self.child.alive() and self.setup == (model, effort):
            return
        self.close()
        cmd = [binary("claude"), "-p", "--restricted", "--safe-mode", "--strict-mcp-config"]
        tools = self.TOOLS
        if self.auto_edit:
            tools += ",Glob,Grep,Edit,Write,NotebookEdit"
            cmd += ["--permission-mode", "acceptEdits", "--add-dir", Path(self.cwd).resolve().anchor]
        cmd += ["--tools", tools, "--allowedTools", "WebSearch,WebFetch"]
        cmd += ["--permission-prompts", "none", "--thinking-display", "summarized"]
        cmd += ["--input-format", "stream-json", "--output-format", "stream-json"]
        cmd += ["--include-partial-messages", "--replay-user-messages", "--verbose"]
        if model:
            cmd += ["--model", model]
        if effort:
            cmd += ["--effort", effort]
        if self.system:
            cmd += ["--system-prompt", self.system]
        if not self.keep:
            cmd += ["--no-session-persistence"]
        elif self.session:
            cmd += ["--resume", self.session]
        else:
            self.session = str(uuid.uuid4())
            cmd += ["--session-id", self.session]
        self.events = events = queue.Queue()
        self.child = Process(
            cmd, self.cwd, lambda e: self._event(e, events), lambda: events.put(None)
        )
        self.setup = (model, effort)

    def _event(self, event, events):
        if event.get("type") != "control_response":
            return events.put(event)
        answer = event.get("response", {})
        waiter = self.waiters.pop(answer.get("request_id"), None)
        if waiter:
            waiter.put(answer.get("response") or {})

    def control(self, subtype, timeout=60):
        """A question to the CLI itself. Costs no tokens."""
        ident, waiter = uuid.uuid4().hex, queue.Queue()
        self.waiters[ident] = waiter
        request = {"type": "control_request", "request_id": ident, "request": {"subtype": subtype}}
        try:
            self.child.write(request)
            return waiter.get(timeout=timeout)
        except queue.Empty:
            raise ModelError("Claude Code did not answer a service request.")
        finally:
            self.waiters.pop(ident, None)

    def _write(self, parts):
        content = []
        for kind, value in parts:
            if kind == "text":
                content.append({"type": "text", "text": value})
            elif kind == "image":
                source = {
                    "type": "base64",
                    "media_type": IMAGE_TYPES[Path(value).suffix.lower()],
                    "data": base64.b64encode(Path(value).read_bytes()).decode(),
                }
                content.append({"type": "image", "source": source})
        ident = str(uuid.uuid4())
        message = {"role": "user", "content": content}
        self.pending.add(ident)
        self.child.write({"type": "user", "uuid": ident, "message": message})

    def turn(self, parts, emit, model="", effort=""):
        """Returns the last answer with its usage, and the usage of the whole turn.

        An addition that came too late for an answer gets one of its own; the earlier ones go out as events."""
        with self.lock:
            self.stopping = False
            self._start(model, effort)
            while not self.events.empty():
                self.events.get_nowait()
            self.pending.clear()
            self.streamed = {}
            self._write(parts)
            self.open = True
            child = self.child
        usage = empty_usage()
        try:
            while True:
                try:
                    event = self.events.get(timeout=SILENCE)
                except queue.Empty:
                    self.close()
                    raise ModelError(f"Claude has been silent for {SILENCE // 60} minutes.")
                if event is None:
                    if self.stopping:
                        raise Stopped(usage)
                    raise ModelError("Claude Code has closed. " + child.tail())
                if event.get("type") == "result":
                    answer, last = self._result(event, usage)
                    if last:
                        return answer, usage
                    emit("answer", answer)  # the CLI goes on with the addition by itself
                elif not event.get("parent_tool_use_id"):
                    self._progress(event, emit)
        finally:
            with self.lock:
                self.open = False
                self.used = time.time()

    def _result(self, event, usage):
        """One finished answer, and whether nothing is left for the model to read."""
        spent = event.get("usage") or {}
        if not spent.get("output_tokens"):  # an interrupted answer: only what the stream has told
            spent = self.streamed
        self.streamed = {}
        cached = spent.get("cache_read_input_tokens", 0)
        fresh = spent.get("input_tokens", 0) + spent.get("cache_creation_input_tokens", 0)
        details = spent.get("output_tokens_details") or {}
        own = {
            "input": cached + fresh,
            "cached": cached,
            "output": spent.get("output_tokens", 0),
            "reasoning": details.get("thinking_tokens", 0),
        }
        for key, value in own.items():
            usage[key] += value
        with self.lock:
            if self.stopping:
                raise Stopped(usage)
            text = event.get("result") or ""
            if event.get("is_error") or not text.strip():
                errors = "; ".join(map(str, event.get("errors") or []))
                raise ModelError((text or errors or str(event.get("subtype")))[-600:])
            self.open = bool(self.pending)
            return (text, own), not self.open

    def _progress(self, event, emit):
        kind = event.get("type")
        if kind == "stream_event":
            inner = event["event"]
            delta = inner.get("delta") or {}
            told = (inner.get("message") or {}).get("usage") or inner.get("usage")
            if told:
                self.streamed = {**self.streamed, **{k: v for k, v in told.items() if v}}
            block = inner.get("content_block") or {}
            if block.get("type") == "tool_use":
                emit("demote", None)  # words before a tool call are thinking aloud, not the answer
            elif delta.get("type") == "text_delta":
                emit("text", delta["text"])
            elif delta.get("type") == "thinking_delta" and delta.get("thinking"):
                emit("think", delta["thinking"])
        elif kind == "user" and event.get("isReplay"):
            self.pending.discard(event.get("uuid"))
        elif kind == "command_lifecycle" and event.get("state") == "started":
            self.pending.discard(event.get("command_uuid"))
        elif kind == "system" and event.get("subtype") == "thinking_tokens":
            emit("tokens", event.get("estimated_tokens", 0))
        elif kind == "assistant":
            for block in event.get("message", {}).get("content", []):
                if block.get("type") == "tool_use":
                    given = block.get("input") or {}
                    names = {"Read": "read", "WebSearch": "search", "WebFetch": "fetch",
                             "Edit": "edit", "Write": "edit", "NotebookEdit": "edit"}
                    detail = given.get("query") or given.get("url")
                    detail = detail or Path(given.get("file_path", "")).name
                    emit("step", (names.get(block.get("name"), "tool"), detail))
        elif kind == "rate_limit_event":
            windows = (event.get("rate_limit_info") or {}).get("unifiedWindows") or {}
            rows = [
                {
                    "minutes": minutes,
                    "used": round(windows[name].get("utilization", 0) * 100, 1),
                    "resets": windows[name].get("resetsAt"),
                }
                for name, minutes in CLAUDE_WINDOWS
                if windows.get(name)
            ]
            if rows:
                emit("limits", rows)

    def steer(self, parts):
        with self.lock:
            if not self.open or self.stopping:
                return False
            try:
                self._write(parts)
            except ModelError:
                return False
            return True

    def interrupt(self):
        with self.lock:
            if not self.open or self.stopping:
                return
            self.stopping = True
            child = self.child
        request = {"subtype": "interrupt"}
        try:
            child.write(
                {"type": "control_request", "request_id": uuid.uuid4().hex, "request": request}
            )
        except ModelError:
            pass

        def make_sure():
            time.sleep(4)
            if self.open and self.stopping and self.child is child:
                child.close()

        threading.Thread(target=make_sure, daemon=True).start()

    def close(self):
        if self.child:
            self.child.close()
            self.child = None


CLAUDE_WINDOWS = (("five_hour", 300), ("seven_day", 10080))


def claude_account(cwd):
    """Models and remaining limits, asked from the CLI without a model call."""
    probe = Claude(cwd, keep=False)
    probe._start("", "")
    try:
        ready = probe.control("initialize")
        usage = probe.control("get_usage")
    finally:
        probe.close()
    models, default = [], ""
    for row in ready.get("models") or []:
        ident = row.get("resolvedModel") or row["value"]
        if row["value"] == "default":
            default = ident
        elif ident not in [m["id"] for m in models]:
            efforts = row.get("supportedEffortLevels") or []
            models.append(
                {"id": ident, "name": row.get("displayName", ident), "efforts": efforts}
            )
    windows, limits = usage.get("rate_limits") or {}, []
    for name, minutes in CLAUDE_WINDOWS:
        row = windows.get(name)
        if row:
            used = row.get("utilization_precise")
            used = row.get("utilization") if used is None else used
            limits.append(
                {"minutes": minutes, "used": used or 0, "resets": epoch(row.get("resets_at"))}
            )
    return {
        "models": models,
        "default": default,
        "limits": limits,
        "plan": usage.get("subscription_type") or "",
    }


def epoch(text):
    try:
        return int(datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp())
    except (ValueError, AttributeError):
        return None


# ---------------------------------------------------------------- GPT


class CodexServer:
    """The shared `codex app-server`. It is started again when it has died."""

    # Each thread selects its profile. Account probes always use the read-only default.
    CONFIG = [
        'default_permissions="threesome"',
        'permissions.threesome.filesystem={":minimal"="read",":workspace_roots"={"."="read"}}',
        'permissions.auto_edit.filesystem={":root"="write"}',
        'approval_policy="never"',
        "mcp_servers={}",
    ]
    OFF = (
        "apps",
        "plugins",
        "multi_agent",
        "goals",
        "image_generation",
        "browser_use",
        "in_app_browser",
    )

    def __init__(self, cwd, on_limits):
        self.cwd, self.on_limits = cwd, on_limits
        self.lock = threading.RLock()
        self.child, self.generation, self.number = None, 0, 0
        self.waiters, self.threads = {}, {}

    def ensure(self):
        with self.lock:
            if self.child and self.child.alive():
                return
            cmd = [binary("gpt"), "app-server"]
            for line in self.CONFIG:
                cmd += ["-c", line]
            for name in self.OFF:
                cmd += ["--disable", name]
            self.generation += 1
            self.child = Process(cmd, self.cwd, self._event, self._gone)
            client = {"name": "threesome", "title": "Threesome", "version": "1.0"}
            self._ask("initialize", {"clientInfo": client}, 60)
            self.child.write({"method": "initialized"})

    def _gone(self):
        for waiter in list(self.waiters.values()) + list(self.threads.values()):
            waiter.put(None)

    def _event(self, event):
        if "method" not in event:
            waiter = self.waiters.pop(event.get("id"), None)
            if waiter:
                waiter.put(event)
        elif "id" in event:  # the CLI asks for an approval or input: nobody here gives one
            error = {"code": -32601, "message": "not supported"}
            self.child.write({"id": event["id"], "error": error})
        elif event["method"] == "account/rateLimits/updated":
            self.on_limits(codex_limits(event["params"]["rateLimits"]))
        else:
            target = self.threads.get((event.get("params") or {}).get("threadId"))
            if target:
                target.put(event)

    def _ask(self, method, params, timeout):
        with self.lock:
            self.number += 1
            ident, waiter = self.number, queue.Queue()
            self.waiters[ident] = waiter
        try:
            self.child.write({"id": ident, "method": method, "params": params})
            answer = waiter.get(timeout=timeout)
        except queue.Empty:
            raise ModelError("Codex did not answer the request " + method)
        finally:
            self.waiters.pop(ident, None)
        if answer is None:
            raise ModelError("Codex has closed. " + self.child.tail())
        if "error" in answer:
            raise ModelError(str(answer["error"].get("message", answer["error"]))[-600:])
        return answer.get("result") or {}

    def ask(self, method, params=None, timeout=60):
        self.ensure()
        return self._ask(method, params, timeout)

    def close(self):
        if self.child:
            self.child.close()


def codex_limits(snapshot):
    return [
        {
            "minutes": row.get("windowDurationMins"),
            "used": row.get("usedPercent", 0),
            "resets": row.get("resetsAt"),
        }
        for row in (snapshot.get("primary"), snapshot.get("secondary"))
        if row
    ]


def gpt_account(server):
    listed = [r for r in server.ask("model/list", {}).get("data") or [] if not r.get("hidden")]
    models = []
    for row in listed:
        efforts = [e["reasoningEffort"] for e in row.get("supportedReasoningEfforts") or []]
        models.append(
            {
                "id": row["model"],
                "name": row.get("displayName", row["model"]),
                "efforts": [e for e in efforts if e not in ("ultra", "persistent")],
                "audio": "audio" in (row.get("inputModalities") or []),
            }
        )
    default = next((r["model"] for r in listed if r.get("isDefault")), "")
    snapshot = server.ask("account/rateLimits/read").get("rateLimits") or {}
    return {
        "models": models,
        "default": default or (models[0]["id"] if models else ""),
        "limits": codex_limits(snapshot),
        "plan": snapshot.get("planType") or "",
    }


class Gpt:
    def __init__(self, server, cwd, system="", session=None, *, auto_edit=False):
        self.server, self.cwd, self.system, self.session = server, cwd, system, session
        self.auto_edit = auto_edit
        self.lock = threading.RLock()
        self.events, self.loaded, self.running = queue.Queue(), 0, None
        self.open = self.stopping = False
        self.used = time.time()

    def _thread(self, model):
        self.server.ensure()
        if self.session and self.loaded == self.server.generation:
            return
        params = {
            "model": model or None,
            "cwd": str(self.cwd),
            "approvalPolicy": "never",
            "config": {"default_permissions": "auto_edit" if self.auto_edit else "threesome"},
            "developerInstructions": self.system,
        }
        if self.session:
            again = {**params, "threadId": self.session, "excludeTurns": True}
            self.server.ask("thread/resume", again)
        else:
            self.session = self.server.ask("thread/start", params)["thread"]["id"]
        self.loaded = self.server.generation
        self.server.threads[self.session] = self.events

    @staticmethod
    def _input(parts):
        shape = {
            "text": lambda v: {"type": "text", "text": v, "text_elements": []},
            "image": lambda v: {"type": "localImage", "path": str(v)},
            "audio": lambda v: {"type": "localAudio", "path": str(v)},
        }
        return [shape[kind](value) for kind, value in parts]

    def turn(self, parts, emit, model="", effort=""):
        with self.lock:
            self.stopping = False
            self._thread(model)
            while not self.events.empty():
                self.events.get_nowait()
            params = {
                "threadId": self.session,
                "input": self._input(parts),
                "summary": "detailed",
            }
            if model:
                params["model"] = model
            if effort:
                params["effort"] = effort
            self.running = self.server.ask("turn/start", params)["turn"]["id"]
            self.open = True
        usage, finals, aside = empty_usage(), [], set()
        try:
            while True:
                try:
                    event = self.events.get(timeout=SILENCE)
                except queue.Empty:
                    self.interrupt()
                    raise ModelError(f"GPT has been silent for {SILENCE // 60} minutes.")
                if event is None:
                    if self.stopping:
                        raise Stopped(usage)
                    raise ModelError("Codex has closed. " + self.server.child.tail())
                data = event["params"]
                if event["method"] == "thread/tokenUsage/updated":
                    last = data["tokenUsage"]["last"]
                    usage["input"] += last.get("inputTokens", 0)
                    usage["cached"] += last.get("cachedInputTokens", 0)
                    usage["output"] += last.get("outputTokens", 0)
                    usage["reasoning"] += last.get("reasoningOutputTokens", 0)
                elif event["method"] == "turn/completed":
                    if data["turn"]["id"] == self.running:
                        return self._result(data["turn"], usage, finals)
                else:
                    self._progress(event["method"], data, emit, finals, aside)
        finally:
            with self.lock:
                self.open = False
                self.used = time.time()

    def _result(self, turn, usage, finals):
        with self.lock:
            self.open = False
        if turn.get("status") == "interrupted" or self.stopping:
            raise Stopped(usage)
        if turn.get("status") == "failed" or not finals:
            failure = turn.get("error") or {}
            raise ModelError(str(failure.get("message") or "GPT returned an empty answer.")[-600:])
        return ("\n\n".join(finals), usage), usage

    @staticmethod
    def _progress(method, data, emit, finals, aside):
        """`aside` holds the messages GPT writes between its tool calls: thinking aloud, not the answer."""
        item = data.get("item") or {}
        kind = item.get("type")
        if method == "item/agentMessage/delta":
            emit("think" if data["itemId"] in aside else "text", data["delta"])
        elif method == "item/reasoning/summaryTextDelta":
            emit("think", data["delta"])
        elif method == "item/reasoning/summaryPartAdded":
            emit("think", "\n\n")
        elif method == "item/started":
            if kind == "agentMessage" and item.get("phase") == "commentary":
                aside.add(item["id"])
            elif kind == "agentMessage" and finals:
                emit("text", "\n\n")
            elif kind == "commandExecution":
                emit("step", ("command", ""))
            elif kind == "fileChange":
                for change in item.get("changes") or [{}]:
                    emit("step", ("edit", change.get("path", "")))
            elif kind == "webSearch":
                emit("step", ("search", item.get("query", "")))
        elif method == "item/completed":
            if kind == "agentMessage" and item["id"] not in aside:
                if item.get("text", "").strip():
                    finals.append(item["text"])
            elif kind == "agentMessage" or (kind == "reasoning" and item.get("summary")):
                emit("think", "\n\n")
            elif kind == "webSearch" and item.get("query"):
                emit("step", ("search", item["query"]))

    def steer(self, parts):
        with self.lock:
            if not self.open or self.stopping:
                return False
            params = {
                "threadId": self.session,
                "expectedTurnId": self.running,
                "input": self._input(parts),
            }
            try:
                self.server.ask("turn/steer", params, 15)
            except ModelError:  # the turn has just ended: the message goes with the next prompt
                return False
            return True

    def interrupt(self):
        with self.lock:
            if not self.open or self.stopping:
                return
            self.stopping = True
        try:
            params = {"threadId": self.session, "turnId": self.running}
            self.server.ask("turn/interrupt", params, 15)
        except ModelError:
            self.events.put(None)

    def close(self):
        if self.session and self.server.threads.get(self.session) is self.events:
            self.server.threads.pop(self.session, None)
