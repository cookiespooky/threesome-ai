"""Offline tests: stand-ins speak the protocols of both CLIs, no model is called. Run: python3 -m unittest -v"""
import http.client, http.server, json, os, shutil, socket, stat, sys, tempfile, threading, time, unittest
from pathlib import Path

import media
import server as web

# One stand-in for both programs. It takes the next scripted reply of its model from script.json:
# {"text", "think", "delay", "error", "late"}; everything it receives goes to calls.jsonl.
FAKE = '''#!%s
import json, os, queue, sys, threading, time
here = os.path.dirname(os.path.abspath(__file__))
me = "gpt" if "app-server" in sys.argv else "claude"
lock = threading.Lock()
def out(o):
    with lock: sys.stdout.write(json.dumps(o) + "\\n"); sys.stdout.flush()
def log(kind, data):
    with open(here + "/calls.jsonl", "a") as f: f.write(json.dumps([me, kind, data]) + "\\n")
def script():
    path = here + "/script.json"
    data = json.load(open(path))
    reply = data[me].pop(0) if data[me] else {"text": "[[AGREE]]"}
    json.dump(data, open(path, "w"))
    return reply
def words(parts): return "\\n".join(p.get("text") or "<" + p["type"] + ">" for p in parts)
stop, steered = threading.Event(), queue.Queue()
def play(think, text, done):
    r = script(); stop.clear()
    if r.get("think"): think(r["think"])
    body = r.get("text", "")
    text(body[: len(body) // 2])
    if stop.wait(r.get("delay", 0)): return done("stopped", "")
    if r.get("error"): return done("error", r["error"])
    if not steered.empty() and not r.get("late"):
        while not steered.empty(): steered.get()
    text(body[len(body) // 2 :]); done("ok", body)
def claude():
    log("start", sys.argv[1:])
    if "--resume" in sys.argv and os.path.exists(here + "/lost"):
        os.remove(here + "/lost"); print("No conversation found"); sys.exit(1)
    inbox = queue.Queue(); busy = threading.Event()
    def delta(kind, key):
        return lambda v: out({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": kind, key: v}}})
    def done(state, body):
        out({"type": "result", "is_error": state == "error", "result": body, "usage": {"input_tokens": 10, "cache_read_input_tokens": 90, "output_tokens": 7}})
    def work():
        while True:
            m = inbox.get(); busy.set()
            out({"type": "user", "isReplay": True, "uuid": m["uuid"]})
            play(delta("thinking_delta", "thinking"), delta("text_delta", "text"), done)
            busy.clear()
            while not steered.empty(): inbox.put(steered.get())
    threading.Thread(target=work, daemon=True).start()
    for line in sys.stdin:
        m = json.loads(line)
        if m["type"] == "user":
            log("steer" if busy.is_set() else "prompt", words(m["message"]["content"]))
            if busy.is_set():
                late = os.path.exists(here + "/late")
                steered.put(m)
                if not late: out({"type": "command_lifecycle", "state": "started", "command_uuid": m["uuid"]})
            else: inbox.put(m)
        elif m["request"]["subtype"] == "interrupt": stop.set()
        else:
            answers = {"initialize": {"models": [{"value": "default", "resolvedModel": "c-1"}, {"value": "c", "resolvedModel": "c-1", "displayName": "C One", "supportedEffortLevels": ["low"]}]},
                "get_usage": {"subscription_type": "pro", "rate_limits": {"five_hour": {"utilization": 5, "resets_at": "2030-01-01T00:00:00Z"}}}}
            out({"type": "control_response", "response": {"request_id": m["request_id"], "response": answers[m["request"]["subtype"]]}})
def gpt():
    log("start", sys.argv[1:]); n = threads = 0
    def note(method, **p): out({"method": method, "params": {"threadId": thread, **p}})
    for line in sys.stdin:
        m = json.loads(line); p = m.get("params") or {}; result = {}
        if "id" not in m: continue
        if m["method"] in ("thread/start", "thread/resume"): log("thread", p)
        if m["method"] == "thread/start":
            threads += 1
            result = {"thread": {"id": "t" + str(threads)}}
        thread = p.get("threadId")
        if m["method"] == "model/list": result = {"data": [{"model": "g-1", "displayName": "G One", "isDefault": True, "inputModalities": ["text", "audio"]}]}
        if m["method"] == "account/rateLimits/read": result = {"rateLimits": {"primary": {"usedPercent": 30, "windowDurationMins": 10080}}}
        if m["method"] == "turn/interrupt": stop.set()
        if m["method"] == "turn/steer": log("steer", words(p["input"])); steered.put(1)
        if m["method"] == "turn/start":
            n += 1; turn = "u%%d" %% n; log("prompt", words(p["input"])); result = {"turn": {"id": turn}}
            def done(state, body, turn=turn):
                note("item/completed", item={"type": "agentMessage", "id": "a", "text": body})
                note("thread/tokenUsage/updated", tokenUsage={"last": {"inputTokens": 50, "cachedInputTokens": 20, "outputTokens": 5, "reasoningOutputTokens": 2}})
                status = {"ok": "completed", "stopped": "interrupted", "error": "failed"}[state]
                note("turn/completed", turn={"id": turn, "status": status, "error": {"message": body}})
            out({"id": m["id"], "result": result})
            threading.Thread(target=play, args=(lambda v: note("item/reasoning/summaryTextDelta", delta=v), lambda v: note("item/agentMessage/delta", itemId="a", delta=v), done)).start()
            continue
        out({"id": m["id"], "result": result})
gpt() if me == "gpt" else claude()
''' % sys.executable


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        for name in ("claude", "codex"):
            path = self.dir / name
            path.write_text(FAKE)
            path.chmod(path.stat().st_mode | stat.S_IXUSR)
            os.environ["THREESOME_" + name.upper()] = str(path)
        self.start()

    def start(self):
        self.server, self.app = web.serve(0, self.dir / "data")
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def halt(self):
        self.server.shutdown()
        self.server.server_close()
        self.app.close()

    def tearDown(self):
        self.halt()
        shutil.rmtree(self.dir, ignore_errors=True)

    def script(self, claude=(), gpt=()):
        reply = lambda r: r if isinstance(r, dict) else {"text": r}
        data = {"claude": [reply(r) for r in claude], "gpt": [reply(r) for r in gpt]}
        (self.dir / "script.json").write_text(json.dumps(data))

    def calls(self, who, kind="prompt"):
        path = self.dir / "calls.jsonl"
        rows = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
        return [data for w, k, data in rows if (w, k) == (who, kind)]

    def http(self, method, path, body=None, headers=None):
        link = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        base = {"Content-Type": "application/json"} if isinstance(body, dict) else {}
        data = json.dumps(body) if isinstance(body, dict) else body
        link.request(method, path, data, {**base, **(headers or {})})
        answer = link.getresponse()
        raw = answer.read()
        link.close()
        return answer.status, json.loads(raw) if "json" in answer.getheader("Content-Type") else raw

    def send(self, text, session=None, files=(), **settings):
        body = {"session": session, "text": text, "files": list(files), **settings}
        code, data = self.http("POST", "/api/send", body)
        self.assertEqual(code, 200, data)
        return self.app.rooms[data["session"]]

    def until(self, check, text="condition"):
        end = time.time() + 15
        while not check():
            self.assertLess(time.time(), end, "timed out: " + text)
            time.sleep(0.02)

    def idle(self, room):
        self.until(lambda: not room.busy, "the talk ends")

    def writing(self, room, who):
        self.until(lambda: room.live and room.live["who"] == who and room.live["text"], who + " writes")

    def tape(self, room):
        return [(m["who"], m.get("kind"), m["text"]) for m in room.messages]


class Talk(Case):
    def test_accepted_at_once_needs_no_summary(self):
        self.script(["four"], ["[[AGREE]]"])
        room = self.send("2+2?")
        self.idle(room)
        self.assertEqual(self.tape(room), [("user", None, "2+2?"), ("claude", "first", "four"), ("gpt", "talk", "")])
        self.assertTrue(room.messages[1]["final"])
        self.assertEqual(room.messages[2]["verdict"], "agree")
        self.assertEqual(room.messages[1]["usage"], {"input": 100, "cached": 90, "output": 7, "reasoning": 0})
        self.assertEqual(room.meta["usage"]["gpt"], {"input": 50, "cached": 20, "output": 5, "reasoning": 2, "turns": 1})
        self.assertIn("four", self.calls("gpt")[0])

    def test_dispute_ends_with_a_summary(self):
        self.script(["five", "[[AGREE]]"], ["No, four\n[[CONTINUE]]", "Four."])
        room = self.send("2+2?")
        self.idle(room)
        self.assertEqual([k for _, k, _ in self.tape(room)], [None, "first", "talk", "talk", "summary"])
        self.assertEqual(room.messages[2]["text"], "No, four")
        self.assertNotIn("five", self.calls("claude")[1])  # its own words are not sent back
        self.assertIn("you both agree", self.calls("gpt")[1])

    def test_turn_limit(self):
        self.http("POST", "/api/settings", {"turns": 2})
        self.script(["a", "sum"], ["b [[CONTINUE]]"])
        room = self.send("?")
        self.idle(room)
        self.assertEqual(room.messages[-1]["kind"], "summary")
        self.assertIn("without full agreement", self.calls("claude")[-1])

    def test_next_question_starts_with_the_other_model(self):
        self.script(["a"], ["[[AGREE]]", "b"])
        room = self.send("one")
        self.idle(room)
        self.send("two", room.id)
        self.idle(room)
        self.assertEqual([m["who"] for m in room.messages], ["user", "claude", "gpt", "user", "gpt", "claude"])


class Group(Case):
    def test_free_replies_and_silent_turn(self):
        self.script(["red", "green"], ["blue", "[[PASS]]"])
        room = self.send("colours?", mode="group")
        self.idle(room)
        self.assertEqual(self.tape(room), [
            ("user", None, "colours?"), ("claude", "group", "red"),
            ("gpt", "group", "blue"), ("claude", "group", "green"),
        ])
        self.assertIn("red", self.calls("gpt")[0])
        self.assertIn("blue", self.calls("claude")[1])
        self.assertIn("green", self.calls("gpt")[1])
        self.assertNotIn("### Claude", self.calls("claude")[1])
        self.assertNotIn("[[AGREE]]", self.calls("gpt")[0])
        self.assertEqual(room.meta["usage"]["gpt"]["turns"], 2)
        self.assertFalse(any("final" in m or "verdict" in m for m in room.messages))

    def test_passes_do_not_restart_the_chat(self):
        self.script(["[[PASS]]"], ["[[PASS]]"])
        room = self.send("wait", mode="group")
        self.idle(room)
        self.assertEqual(self.tape(room), [("user", None, "wait")])
        self.assertEqual(len(self.calls("gpt")), 1)
        self.assertEqual(len(self.calls("claude")), 1)
        self.script(["[[PASS]]"], ["ready"])
        self.send("now", room.id)
        self.idle(room)
        self.assertEqual(self.tape(room)[-1], ("gpt", "group", "ready"))

    def test_limit_and_switch_back_to_joint(self):
        self.script(["first"], ["second"])
        room = self.send("start", mode="group", turns=2)
        self.idle(room)
        self.assertEqual([m.get("kind") for m in room.messages], [None, "group", "group"])
        self.http("POST", "/api/settings", {"session": room.id, "mode": "joint"})
        self.script(["[[AGREE]]"], ["done"])
        self.send("finish", room.id)
        self.idle(room)
        self.assertTrue(room.messages[-2]["final"])
        self.assertIn("second", self.calls("claude")[-1])

    def test_cut_in_on_last_turn(self):
        self.script(["one", "three"], [{"text": "[[PASS]]", "delay": 0.6}, "[[PASS]]"])
        room = self.send("start", mode="group", turns=2)
        self.writing(room, "gpt")
        for change in ({"mode": "joint"}, {"autoEdit": True}):
            self.assertEqual(self.http("POST", "/api/settings", {"session": room.id, **change})[0], 409)
        self.send("more please", room.id)
        self.idle(room)
        self.assertIn("more please", self.calls("gpt", "steer")[0])
        self.assertIn("more please", self.calls("claude")[1])
        self.assertNotIn("more please", self.calls("gpt")[1])
        self.assertEqual(room.messages[-1]["text"], "three")


class Interjection(Case):
    def test_reaches_the_working_model_and_then_the_other(self):
        self.script([{"text": "answer", "delay": 1}], ["[[AGREE]]"])
        room = self.send("question")
        self.writing(room, "claude")
        self.send("in euros", room.id)
        self.idle(room)
        self.assertEqual(len(self.calls("claude", "steer")), 1)
        self.assertIn("in euros", self.calls("claude", "steer")[0])
        self.assertIn("in euros", self.calls("gpt")[0])
        self.assertTrue(room.messages[1]["added"])
        self.send("next", room.id)
        self.idle(room)
        self.assertNotIn("in euros", self.calls("claude")[-1])

    def test_gpt_is_steered_too(self):
        self.script(["answer"], [{"text": "wait [[CONTINUE]]", "delay": 1}])
        room = self.send("question")
        self.writing(room, "gpt")
        self.send("shorter", room.id)
        self.idle(room)
        self.assertIn("shorter", self.calls("gpt", "steer")[0])
        self.assertIn("shorter", self.calls("claude")[1])

    def test_too_late_for_the_answer_gives_a_second_one(self):
        (self.dir / "late").touch()
        self.script([{"text": "first", "delay": 1, "late": True}, "changed", "sum"], ["[[AGREE]]"])
        room = self.send("question")
        self.writing(room, "claude")
        self.send("more", room.id)
        self.idle(room)
        self.assertEqual([t for w, k, t in self.tape(room) if k == "first"], ["first", "changed"])
        self.assertEqual(room.messages[-1]["kind"], "summary")
        self.assertTrue(all(m["usage"]["input"] in (50, 100) for m in room.messages if m["who"] != "user"))
        self.assertEqual(room.meta["usage"]["claude"]["input"], 300)

    def test_during_the_summary_reopens_the_talk(self):
        self.script(["a", "[[AGREE]]", "ok [[CONTINUE]]"], ["b [[CONTINUE]]", {"text": "draft", "delay": 5}, "c [[CONTINUE]]", "[[AGREE]]"])
        room = self.send("question")
        self.until(lambda: room.live and room.live["kind"] == "summary" and room.live["text"])
        self.send("wait", room.id)
        self.idle(room)
        kinds = [m.get("kind") for m in room.messages]
        self.assertEqual(kinds.count("summary"), 1)
        self.assertEqual(kinds[-1], "summary")
        self.assertNotIn("draft", [m["text"] for m in room.messages])


class Trouble(Case):
    def test_stop_keeps_what_was_written(self):
        for who in ("claude", "gpt"):
            with self.subTest(who):
                self.script([{"text": "long answer", "delay": 9}], [{"text": "long answer", "delay": 9}])
                room = self.send("question")
                room.meta["starter"] = who
                self.writing(room, room.live["who"] if room.live else "claude")
                self.http("POST", "/api/stop", {"session": room.id})
                self.idle(room)
                self.assertTrue(room.messages[-1]["stopped"])
                self.assertEqual(room.error, "")
                self.script(["ok"], ["ok"])
                self.send("go on", room.id)
                self.idle(room)
                self.assertGreater(len(room.messages), 3)

    def test_stop_right_after_send(self):
        self.script([{"text": "x", "delay": 9}])
        room = self.send("question")
        self.http("POST", "/api/stop", {"session": room.id})
        self.idle(room)

    def test_error_is_shown_and_retried(self):
        self.script([{"error": "limit reached"}, "fine"], ["[[AGREE]]"])
        room = self.send("question")
        self.idle(room)
        self.assertIn("limit reached", room.error)
        room.meta["starter"] = "claude"
        self.http("POST", "/api/retry", {"session": room.id})
        self.idle(room)
        self.assertEqual(room.error, "")
        self.assertEqual(sum(m["who"] == "user" for m in room.messages), 1)

    def test_restart_and_lost_session(self):
        self.script(["a"], ["[[AGREE]]"])
        room = self.send("remember me")
        self.idle(room)
        session = room.meta["cli"]["claude"]["id"]
        self.halt()
        self.start()
        room = self.app.rooms[room.id]
        self.assertEqual(len(room.messages), 3)
        room.meta["starter"] = "claude"
        (self.dir / "lost").touch()
        self.script(["b"], ["[[AGREE]]"])
        self.send("next", room.id)
        self.idle(room)
        self.assertEqual(room.error, "")
        self.assertIn(session, self.calls("claude", "start")[-2])  # tried to resume
        self.assertIn("remember me", self.calls("claude")[-1])  # then sent the whole chat


class Web(Case):
    def upload(self, name, body, session=""):
        return self.http("POST", f"/api/upload?session={session}&name={name}", body, {"X-Threesome": "1"})

    def test_files(self):
        code, data = self.upload("..%2F..%2Fnote.md", b"the secret word is plum")
        self.assertEqual((code, data["file"]["name"]), (200, "note.md"))
        self.assertEqual(self.upload("note.md", b"x", data["session"])[1]["file"]["name"], "note-2.md")
        self.upload("tone.mp3", b"not really sound", data["session"])
        self.script(["a"], ["[[AGREE]]"])
        room = self.send("", data["session"], ["note.md", "tone.mp3", "../session.json"])
        self.idle(room)
        self.assertEqual([f["name"] for f in room.messages[0]["files"]], ["note.md", "tone.mp3"])
        for who in ("claude", "gpt"):
            self.assertIn("the secret word is plum", self.calls(who)[0])
        self.assertIn("cannot hear", self.calls("claude")[0])
        self.assertEqual(self.http("GET", f"/files/{room.id}/note.md"), (200, b"the secret word is plum"))
        self.assertEqual(self.http("GET", f"/files/{room.id}/..%2Fsession.json")[0], 404)
        self.assertEqual(self.http("GET", f"/files/{room.id}/note.md", headers={"Range": "bytes=4-9"}), (206, b"secret"))

    def test_other_sites_are_refused(self):
        body = {"text": "x"}
        self.assertEqual(self.http("POST", "/api/send", body, {"Origin": "http://evil.test"})[0], 403)
        self.assertEqual(self.http("GET", "/api/state", headers={"Host": "evil.test"})[0], 403)
        self.assertEqual(self.http("POST", "/api/upload?name=a.txt", b"x")[0], 403)
        self.assertEqual(self.http("POST", "/api/send", b"text=x", {"Content-Type": "text/plain"})[0], 400)
        self.assertEqual(self.app.rooms, {})

    def test_port_owner_is_recognised(self):
        self.assertEqual(web.occupant(self.port), "threesome")
        with socket.socket() as other:
            other.bind(("127.0.0.1", 0))
            free = other.getsockname()[1]
        self.assertEqual(web.occupant(free), "")
        stranger = http.server.HTTPServer(("", 0), http.server.BaseHTTPRequestHandler)
        threading.Thread(target=stranger.serve_forever, daemon=True).start()
        self.assertEqual(web.occupant(stranger.server_address[1]), "other")
        stranger.shutdown()
        stranger.server_close()

    def test_accounts_rename_delete(self):
        self.http("GET", "/api/state")
        self.until(lambda: all(a.get("checked") for a in self.app.accounts.values()), "limits")
        self.assertEqual(self.app.accounts["claude"]["limits"][0]["used"], 5)
        self.assertEqual(self.app.accounts["gpt"]["limits"][0]["minutes"], 10080)
        self.assertEqual(self.app.accounts["gpt"]["default"], "g-1")
        self.script(["a"], ["[[AGREE]]"])
        room = self.send("a question")
        self.idle(room)
        self.http("POST", "/api/rename", {"session": room.id, "title": "New name"})
        self.assertEqual(self.http("GET", "/api/state")[1]["sessions"][0]["title"], "New name")
        self.http("POST", "/api/delete", {"session": room.id})
        self.assertEqual(self.http("GET", "/api/state")[1]["sessions"], [])
        self.assertTrue((self.dir / "data/trash" / room.id / "messages.jsonl").is_file())

    def test_models_are_locked_in_the_chat_folder(self):
        self.script(["a"], ["[[AGREE]]"])
        self.idle(self.send("?"))
        claude, gpt = " ".join(self.calls("claude", "start")[-1]), " ".join(self.calls("gpt", "start")[-1])
        for flag in ("--restricted", "--safe-mode", "--tools Read,WebSearch,WebFetch"):
            self.assertIn(flag, claude)
        for flag in ('default_permissions="threesome"', "--disable apps", 'approval_policy="never"'):
            self.assertIn(flag, gpt)
        self.assertNotIn("--add-dir", self.calls("claude", "start")[-1])
        self.assertEqual(self.calls("gpt", "thread")[-1]["config"]["default_permissions"], "threesome")

    def test_auto_edits_per_chat_and_draft(self):
        _, draft = self.upload("sample.md", b"example")
        self.script(["first"], ["second"])
        room = self.send("read", draft["session"], ["sample.md"], mode="group", turns=2, autoEdit=True)
        self.idle(room)
        self.assertEqual(room.messages[-1]["kind"], "group")
        args = self.calls("claude", "start")[-1]
        self.assertEqual(args[args.index("--permission-mode") + 1], "acceptEdits")
        self.assertIn("Edit,Write", args[args.index("--tools") + 1])
        self.assertEqual(args[args.index("--add-dir") + 1], self.dir.anchor)
        self.assertEqual(self.calls("gpt", "thread")[-1]["config"]["default_permissions"], "auto_edit")
        self.assertIn('permissions.auto_edit.filesystem={":root"="write"}', self.calls("gpt", "start")[0])
        self.assertFalse(self.app.defaults["autoEdit"])
        for path in ("/api/send", "/api/retry"):
            self.assertEqual(self.http("POST", path, {"session": room.id, "text": "stale"})[0], 409)
        self.halt()
        self.start()
        room = self.app.rooms[room.id]
        self.assertTrue(room.snapshot()["settings"]["autoEdit"])
        self.script(["again"], ["yes"])
        self.send("resume", room.id, autoEdit=True)
        self.idle(room)
        resumed = self.calls("gpt", "thread")[-1]
        self.assertIn("threadId", resumed)
        self.assertEqual(resumed["config"]["default_permissions"], "auto_edit")
        self.http("POST", "/api/settings", {"session": room.id, "autoEdit": False})
        self.assertFalse(room.links)
        self.assertFalse(room.meta["cli"])
        self.script(["reply"], ["[[PASS]]"])
        self.send("read only", room.id)
        self.idle(room)
        self.assertNotIn("--resume", self.calls("claude", "start")[-1])
        self.assertNotIn("--add-dir", self.calls("claude", "start")[-1])
        fresh = self.calls("gpt", "thread")[-1]
        self.assertNotIn("threadId", fresh)
        self.assertEqual(fresh["config"]["default_permissions"], "threesome")
        self.assertIn("first", self.calls("gpt")[-1])

    def test_legacy_and_invalid_settings(self):
        room = self.app.create()
        room.add("user", "old")
        self.http("POST", "/api/settings", {"mode": "group", "autoEdit": True})
        self.assertFalse(self.app.defaults["autoEdit"])
        self.halt()
        for key in ("mode", "autoEdit"):
            del room.meta["settings"][key]
        room.save()
        self.start()
        self.assertEqual(self.app.defaults["mode"], "group")
        old = self.app.rooms[room.id]
        settings = old.configure({"mode": "invalid", "autoEdit": "true"})
        self.assertFalse(settings["autoEdit"])
        self.assertEqual(settings["mode"], "joint")


class Names(unittest.TestCase):
    def test_safe_name(self):
        with tempfile.TemporaryDirectory() as folder:
            for given, wanted in (("../a b.txt", "a b.txt"), (".env", "env"), ("c:\\x\\y.pdf", "y.pdf"), ("", "file")):
                self.assertEqual(media.safe_name(given, Path(folder)), wanted)


if __name__ == "__main__":
    unittest.main()
