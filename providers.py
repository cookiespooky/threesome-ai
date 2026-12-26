"""Optional text models served over a Chat Completions endpoint. No tool execution."""
import http.client
import json
import os
import queue
import re
import threading
from urllib.parse import urlsplit

from models import ModelError, Stopped, empty_usage

BUILTINS = {"claude": "Claude", "gpt": "GPT"}
IDENT = re.compile(r"[a-z][a-z0-9_-]{0,63}")
MODEL = re.compile(r"[\w.\[\]:/-]{1,160}")


def providers(path):
    if not path.is_file():
        return {}
    try:
        entries = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(entries, dict):
            raise ValueError
        for key, entry in entries.items():
            if not IDENT.fullmatch(key) or key in (*BUILTINS, "user", "constructor"):
                raise ValueError
            url = urlsplit(entry["url"])
            local = url.hostname in ("localhost", "127.0.0.1", "::1")
            if url.scheme != "https" and not (local and url.scheme == "http"):
                raise ValueError
            if not url.hostname or url.username is not None or url.query or url.fragment or not url.path:
                raise ValueError
            if url.port == 0 or not isinstance(entry["models"], list) or not entry["models"]:
                raise ValueError
            if any(not MODEL.fullmatch(name) for name in entry["models"]):
                raise ValueError
            if "keyEnv" in entry and not re.fullmatch(r"THREESOME_KEY_[A-Z0-9_]+", entry["keyEnv"]):
                raise ValueError
            if set(entry) - {"url", "models", "keyEnv"}:
                raise ValueError
        return entries
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ValueError("Invalid providers.json. Check the URL, models and keyEnv against the example.") from exc


def roster(rows, available=None):
    """Validate identities separately from providers. A missing provider must not hide an old chat."""
    if not isinstance(rows, list) or not rows:
        raise ValueError("Keep at least one participant.")
    result, ids, names = [], {"user", "constructor"}, {"user", "you"}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid participant.")
        ident, provider, name, model, effort = (
            row.get(k, "") for k in ("id", "provider", "name", "model", "effort")
        )
        if not all(isinstance(s, str) for s in (ident, provider, name, model, effort)):
            raise ValueError("Invalid participant fields.")
        name = name.strip()
        if not IDENT.fullmatch(ident) or ident in ids or not IDENT.fullmatch(provider):
            raise ValueError("Invalid or duplicate participant ID.")
        if ident in BUILTINS and ident != provider:
            raise ValueError("Add a new participant to change providers.")
        if not name or len(name) > 48 or not name.isprintable() or name.casefold() in names:
            raise ValueError("Give each participant a different name of up to 48 characters.")
        if provider in BUILTINS:
            if model and not re.fullmatch(r"[\w.][\w.\[\]:-]{0,159}", model):
                raise ValueError("Invalid CLI model.")
        elif not MODEL.fullmatch(model) or (available is not None and model not in available.get(provider, {}).get("models", [])):
            raise ValueError("Choose a model listed in providers.json.")
        if not re.fullmatch(r"[a-z0-9_-]{0,32}", effort):
            raise ValueError("Invalid effort.")
        result.append(dict(id=ident, provider=provider, name=name, model=model, effort=effort))
        ids.add(ident)
        names.add(name.casefold())
    return result


class ChatModel:
    """Stateless. Each request gets the transcript. New user input waits for the next turn."""

    session = None

    def __init__(self, config, system):
        self.config, self.system = config, system
        self.cancel = None

    def turn(self, parts, emit, model="", effort=""):
        events = queue.Queue()
        self.cancel = cancel = threading.Event()
        text = "\n\n".join(value for kind, value in parts if kind == "text")
        threading.Thread(target=self.request, args=(text, model, events, cancel), daemon=True).start()
        reply, usage = [], empty_usage()
        try:
            while not cancel.is_set():
                try:
                    item = events.get(timeout=0.2)
                except queue.Empty:
                    continue
                if isinstance(item, Exception):
                    raise item
                if item is None:
                    if not "".join(reply).strip():
                        raise ModelError("The provider returned no text.")
                    return ("".join(reply), usage), usage
                if isinstance(item, dict):
                    usage.update(item)
                else:
                    reply.append(item)
                    emit("text", item)
            raise Stopped(usage)
        finally:
            cancel.set()
            self.cancel = None

    def request(self, text, model, events, cancel):
        url = urlsplit(self.config["url"])
        client = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
        conn = client(url.hostname, url.port, timeout=180)
        headers = {"Content-Type": "application/json"}
        try:
            key = self.config.get("keyEnv")
            if key:
                if not os.environ.get(key):
                    raise ModelError(f"Set {key} before starting the server.")
                headers["Authorization"] = "Bearer " + os.environ[key]
            messages = [{"role": "system", "content": self.system}, {"role": "user", "content": text}]
            payload = json.dumps(dict(model=model, messages=messages, stream=True))
            conn.request("POST", url.path, payload, headers)
            response = conn.getresponse()
            if response.status != 200:
                raise ModelError(f"Provider returned HTTP {response.status}. Check the URL, model and credentials.")
            streaming = "text/event-stream" in response.getheader("Content-Type", "")
            for line in response if streaming else [response.read()]:
                if cancel.is_set():
                    return
                if streaming:
                    if not line.startswith(b"data:"):
                        continue
                    line = line[5:].strip()
                    if line == b"[DONE]":
                        break
                data = json.loads(line)
                if data.get("error"):
                    raise ModelError("The provider reported an error.")
                choices = data.get("choices")
                if choices:
                    piece = choices[0].get("delta" if streaming else "message") or {}
                    if isinstance(piece.get("content"), str):
                        events.put(piece["content"])
                usage = data.get("usage")
                if usage:
                    events.put(dict(input=int(usage.get("prompt_tokens") or 0),
                                    output=int(usage.get("completion_tokens") or 0)))
            events.put(None)
        except ModelError as exc:
            events.put(exc)
        except Exception:
            events.put(ModelError("Cannot read the provider response. Check the Chat Completions endpoint."))
        finally:
            conn.close()

    def steer(self, parts):
        return False

    def interrupt(self):
        cancel = self.cancel
        if cancel:
            cancel.set()

    close = interrupt
