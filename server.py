#!/usr/bin/env python3
"""Threesome with models: a local chat with one or more AI participants.

Python's standard library only. Listens on this computer and nowhere else.
"""
import http.client, json, os, queue, re, socket, sys, threading, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

import media
from chat import App

HERE = Path(__file__).resolve().parent
PORT = int(os.environ.get("THREESOME_PORT", "8833"))
DATA = Path(os.environ.get("THREESOME_DATA", HERE / "data")).resolve()
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/participants.js": ("participants.js", "text/javascript; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/claude.svg": ("claude.svg", "image/svg+xml"),
    "/gpt.svg": ("gpt.svg", "image/svg+xml"),
}
PAGE_POLICY = "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'"


class Refused(Exception):
    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    app = None  # set by serve()

    def log_message(self, *args):
        pass

    # ---- plumbing

    def send(self, code, body, kind="application/json; charset=utf-8", **headers):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.common(**headers)
        self.wfile.write(data)

    def common(self, **headers):
        fixed = {
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": PAGE_POLICY,
        }
        for name, value in {**fixed, **{k.replace("_", "-"): v for k, v in headers.items()}}.items():
            self.send_header(name, value)
        self.end_headers()

    def check(self):
        """Refuse other sites: DNS rebinding through Host, cross-site requests through Origin."""
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        if self.headers.get("Host") not in hosts or (origin and origin.split("//")[-1] not in hosts):
            raise Refused(403, "The request came from another site.")

    def room(self, ident):
        with self.app.lock:
            room = self.app.rooms.get(ident or "")
        if not room:
            raise Refused(404, "There is no such chat.")
        return room

    def guarded(self, work):
        try:
            self.check()
            work()
        except Refused as exc:
            self.close_connection = True  # the body may be unread
            self.send(exc.code, {"error": str(exc)})
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    # ---- reading

    def do_GET(self):
        self.guarded(self.get)

    def get(self):
        url = urlsplit(self.path)
        if url.path in STATIC:
            name, kind = STATIC[url.path]
            return self.send(200, (HERE / "web" / name).read_bytes(), kind)
        if url.path == "/api/about":
            return self.send(200, {"app": "threesome"})
        if url.path == "/api/state":
            self.app.refresh()
            return self.send(
                200,
                {
                    "sessions": self.app.listing(),
                    "accounts": self.app.accounts,
                    "settings": self.app.defaults,
                },
            )
        if url.path == "/api/events":
            return self.events()
        found = re.fullmatch(r"/api/session/([\w-]+)", url.path)
        if found:
            return self.send(200, self.room(found[1]).snapshot())
        found = re.fullmatch(r"/files/([\w-]+)/([^/]+)", url.path)
        if found:
            return self.file(self.room(found[1]), unquote(found[2]))
        raise Refused(404, "There is no such page.")

    def events(self):
        client = self.app.hub.join()
        try:
            self.close_connection = True
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.common(Connection="close")
            self.wfile.write(b": hello\n\n")
            while not client.closed:
                try:
                    lines = [client.get(timeout=15)]
                    while not client.empty() and len(lines) < 200:
                        lines.append(client.get_nowait())
                    data = "".join(f"data: {line}\n\n" for line in lines)
                except queue.Empty:
                    data = ": still here\n\n"  # also finds out that the page is gone
                self.wfile.write(data.encode())
                self.wfile.flush()
        finally:
            self.app.hub.leave(client)

    def file(self, room, name):
        if not room.has(name):
            raise Refused(404, "There is no such file.")
        path, kind = room.files / name, media.mime(name)
        size = path.stat().st_size
        start, end, code = 0, size - 1, 200
        wanted = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
        if wanted and int(wanted[1]) < size:  # players seek in sound and video
            start, code = int(wanted[1]), 206
            end = min(int(wanted[2] or end), end)
        self.send_response(code)
        self.send_header("Content-Type", kind or "application/octet-stream")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Accept-Ranges", "bytes")
        if code == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        if not kind:
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(name))
        self.common(Content_Security_Policy="default-src 'none'; sandbox")
        with path.open("rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                block = f.read(min(left, 1 << 20))
                if not block:
                    break
                self.wfile.write(block)
                left -= len(block)

    # ---- acting

    def do_POST(self):
        self.guarded(self.post)

    def post(self):
        url = urlsplit(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        if url.path == "/api/upload":
            return self.upload(parse_qs(url.query), length)
        if self.headers.get("Content-Type") != "application/json" or length > 5_000_000:
            raise Refused(400, "Bad request.")
        try:
            data = json.loads(self.rfile.read(length))
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise Refused(400, "Bad request.")
        app, ident = self.app, data.get("session")
        if url.path in ("/api/send", "/api/retry"):
            retry = url.path == "/api/retry"
            text, files = str(data.get("text") or "").strip(), data.get("files")
            files = files if isinstance(files, list) else []
            if not retry and not text and not files:
                raise Refused(400, "The message is empty.")
            room = self.room(ident) if ident or retry else app.create()
            with room.lock:
                if not room.messages and not retry:
                    # An upload may have created this draft before the user chose the settings.
                    try:
                        room.configure(data)
                    except ValueError as exc:
                        raise Refused(400, str(exc))
                if room.meta["settings"]["autoEdit"] != (data.get("autoEdit") is True):
                    raise Refused(409, "File access changed in another tab. Check the setting and send again.")
                if "participants" in data and data["participants"] != room.meta["settings"]["participants"]:
                    raise Refused(409, "Participants changed. Check the list and send again.")
                if retry:
                    room.start()
                else:
                    room.send(text, files)
            return self.send(200, {"session": room.id})
        if url.path == "/api/settings":
            try:
                settings = self.room(ident).configure(data) if ident else None
                defaults = app.set_defaults(data)
            except ValueError as exc:
                raise Refused(409, str(exc))
            return self.send(200, {"settings": settings or defaults, "defaults": defaults})
        actions = {
            "/api/stop": lambda: self.room(ident).stop(),
            "/api/rename": lambda: self.room(ident).rename(str(data.get("title") or "")),
            "/api/delete": lambda: app.delete(self.room(ident).id),
        }
        if url.path not in actions:
            raise Refused(404, "There is no such action.")
        actions[url.path]()
        self.send(200, {"ok": True})

    def upload(self, query, length):
        # A custom header cannot be sent by another site without the browser asking first.
        if self.headers.get("X-Threesome") != "1":
            raise Refused(403, "The request came from another site.")
        if not 0 < length <= media.MAX_FILE:
            raise Refused(413, "The file is empty or larger than 200 MB.")
        ident = query.get("session", [""])[0]
        room = self.room(ident) if ident else self.app.create()
        with room.lock:
            name = media.safe_name(query.get("name", ["file"])[0], room.files)
            path = room.files / name
            path.touch()
        left = length
        with path.open("wb") as f:
            while left:
                block = self.rfile.read(min(left, 1 << 20))
                if not block:
                    break
                f.write(block)
                left -= len(block)
        if left:
            path.unlink()
            raise Refused(400, "The file did not arrive whole.")
        media.prepare(path)
        self.send(200, {"session": room.id, "file": media.describe(path)})


def serve(port, data):
    app = App(data)
    server = ThreadingHTTPServer(("127.0.0.1", port), type("Bound", (Handler,), {"app": app}))
    server.daemon_threads = True
    return server, app


def occupant(port):
    """Who answers on this port: "" for nobody, "threesome" for this program, "other" for another one.

    Binding alone does not tell: macOS lets 127.0.0.1 be taken over from a program that listens on all addresses."""
    try:
        socket.create_connection(("127.0.0.1", port), timeout=2).close()
    except OSError:
        return ""
    link = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        link.request("GET", "/api/about")
        return "threesome" if json.loads(link.getresponse().read()).get("app") == "threesome" else "other"
    except (OSError, ValueError, AttributeError, http.client.HTTPException):
        return "other"
    finally:
        link.close()


def main():
    found = occupant(PORT)
    if found == "threesome":
        print(f"Already running: http://127.0.0.1:{PORT}")
        if "--open" in sys.argv:
            webbrowser.open(f"http://127.0.0.1:{PORT}")
        return
    if found:
        sys.exit(f"Port {PORT} is taken by another program. Choose another one: THREESOME_PORT={PORT + 1} python3 server.py --open")
    server, app = serve(PORT, DATA)
    address = f"http://127.0.0.1:{server.server_address[1]}"
    print(address, flush=True)
    app.refresh()
    if "--open" in sys.argv:
        threading.Timer(0.5, webbrowser.open, [address]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.close()


if __name__ == "__main__":
    main()
