"""Offline participant, migration and HTTP adapter tests."""
import http.server
import json
import os
import threading
from unittest.mock import patch

from test_chat import Case


def person(i, provider="claude", model=""):
    return dict(id=f"p{i}", name=f"Member {i}", provider=provider, model=model, effort="medium")


class Participants(Case):
    def test_one_model(self):
        self.script(["hello"])
        room = self.send("hi", participants=[person(1)])
        self.idle(room)
        self.assertEqual(self.tape(room)[1:], [("p1", "solo", "hello")])
        self.assertFalse(self.calls("gpt", "prompt"))

    def test_large_claude_group_resumes_cold_sessions(self):
        members = [person(i) for i in range(4)]
        self.script(["first", "second", "third", "fourth", "[[PASS]]", "[[PASS]]", "[[PASS]]"])
        room = self.send("go", participants=members, turns=8, mode="group")
        self.idle(room)
        self.assertFalse(room.error)
        self.assertEqual(len(room.messages), 5)
        self.assertLessEqual(sum(link.child is not None for link in room.links.values()), 2)
        resumed = self.calls("claude", "start")[4]
        self.assertEqual(resumed[resumed.index("--resume") + 1], room.meta["cli"]["p0"]["id"])
        self.assertIn("fourth", self.calls("claude")[4])
        self.assertNotIn("### Member 0", self.calls("claude")[4])

    def test_many_models_and_no_early_approval(self):
        members = [person(i, "gpt") for i in range(12)]
        self.script(gpt=["proposal"] + ["[[AGREE]]"] * 11)
        room = self.send("go", participants=members, turns=2)
        self.idle(room)
        self.assertFalse(room.error)
        self.assertEqual(len(room.messages), 13)
        self.assertTrue(room.messages[1]["final"])
        self.assertEqual(len({entry["id"] for entry in room.meta["cli"].values()}), 12)
        self.assertEqual(len(room.meta["usage"]), 12)
        self.assertIn("### Member 0", self.calls("gpt")[-1])
        self.assertIn("You are Member 11", self.calls("gpt")[-1])

    def test_objection_resets_consensus(self):
        members = [person(1), person(2, "gpt"), person(3)]
        self.script(["A", "B [[CONTINUE]]", "[[AGREE]]", "Summary"], ["[[AGREE]]", "[[AGREE]]"])
        room = self.send("start", participants=members)
        self.idle(room)
        self.assertFalse(room.error)
        self.assertEqual([m["who"] for m in room.messages[1:]], ["p1", "p2", "p3", "p1", "p2", "p3"])
        self.assertEqual(room.messages[-1]["kind"], "summary")
        self.assertFalse(room.messages[1].get("final"))

    def test_group_pass_then_rejoin(self):
        members = [person(1), person(2, "gpt"), person(3, "gpt")]
        self.script(["[[PASS]]", "response"], ["[[PASS]]", "question", "[[PASS]]", "[[PASS]]"])
        room = self.send("start", participants=members, mode="group")
        self.idle(room)
        self.assertFalse(room.error)
        self.assertEqual(self.tape(room)[1:], [("p3", "group", "question"), ("p1", "group", "response")])
        self.assertIn("question", self.calls("claude")[1])
        self.assertIn("response", self.calls("gpt")[-1])
        self.assertEqual(room.meta["starter"], "p2")
        self.assertNotIn("start", self.calls("claude")[1])

    def test_change_list_preserves_history_and_resets_sessions(self):
        self.script(["old"], ["[[AGREE]]"])
        room = self.send("first question")
        self.idle(room)
        old = room.meta["settings"]["participants"]
        members = [person(3)]
        code, result = self.http("POST", "/api/settings", dict(session=room.id, participants=members))
        self.assertEqual(code, 200)
        self.assertEqual(result["defaults"]["participants"], members)
        self.assertFalse(room.links)
        self.assertFalse(room.meta["cli"])
        self.assertEqual(self.http("POST", "/api/send", dict(session=room.id, text="stale", participants=old))[0], 409)
        self.script(["new"])
        self.send("next", room.id)
        self.idle(room)
        self.assertIn("### Claude", self.calls("claude")[-1])
        self.assertIn("first question", self.calls("claude")[-1])
        self.halt()
        self.start()
        self.assertEqual(self.app.rooms[room.id].messages[-1]["name"], "Member 3")
        self.assertEqual(self.app.defaults["participants"], members)

    def test_invalid_rosters(self):
        for rows in ([], None, [person(1), person(1)], [person(1), dict(person(2), name="member 1")],
                     [dict(person(1), id="user")], [person(1, "unknown", "abc")], [person(1, "gpt", "-x y")]):
            code, info = self.http("POST", "/api/settings", {"participants": rows})
            self.assertIn(code, (400, 409), info)
        self.assertEqual(len(self.app.defaults["participants"]), 2)

    def test_legacy_chat_keeps_original_models(self):
        room = self.app.create()
        room.add("user", "start")
        self.halt()
        room.meta["settings"] = {"claude": {"model": "c1", "effort": "low"}, "gpt": {"model": "g1"}}
        room.save()
        self.start()
        rows = self.app.rooms[room.id].meta["settings"]["participants"]
        self.assertEqual([p["model"] for p in rows], ["c1", "g1"])
        self.assertEqual(rows[0]["effort"], "low")


class Endpoint(Case):
    def setUp(self):
        super().setUp()
        self.halt()
        self.calls_api = []
        calls = self.calls_api

        class EndpointHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                calls.append((self.headers.get("Authorization"), req))
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for text in ("hello", " world"):
                    packet = {"choices": [{"delta": {"content": text}}]}
                    self.wfile.write(b"data: " + json.dumps(packet).encode() + b"\n\n")
                self.wfile.write(b'data: {"choices":[],"usage":{"prompt_tokens":7,"completion_tokens":2}}\n\ndata: [DONE]\n\n')
        host = http.server.ThreadingHTTPServer(("127.0.0.1", 0), EndpointHandler)
        threading.Thread(target=host.serve_forever, daemon=True).start()
        self.addCleanup(host.server_close)
        self.addCleanup(host.shutdown)
        config = {"local": dict(url=f"http://127.0.0.1:{host.server_port}/v1/chat/completions",
                                models=["test/one"], keyEnv="THREESOME_KEY_TEST")}
        (self.dir / "data/providers.json").write_text(json.dumps(config))
        self.start()

    def test_chat_completions(self):
        with patch.dict(os.environ, THREESOME_KEY_TEST="fake-value"):
            rows = [person(1, "local", "test/one"), person(2)]
            self.script(["[[PASS]]"])
            room = self.send("start", participants=rows, mode="group", autoEdit=True)
            self.idle(room)
            self.assertFalse(room.error)
            header, req = self.calls_api[0]
            self.assertEqual(header, "Bearer fake-value")
            self.assertEqual(req["model"], "test/one")
            self.assertIn("cannot use tools", req["messages"][0]["content"])
            self.assertIn("hello world", self.calls("claude")[0])
            self.assertEqual(room.meta["usage"]["p1"]["input"], 7)
            state = json.dumps(self.http("GET", "/api/state")[1])
            for private in ("fake-value", "keyEnv", "127.0.0.1"):
                self.assertNotIn(private, state + json.dumps(room.snapshot()))

    def test_missing_key_fails_before_network(self):
        with patch.dict(os.environ, THREESOME_KEY_TEST=""):
            room = self.send("hello", participants=[person(1, "local", "test/one")])
            self.idle(room)
            self.assertIn("THREESOME_KEY_TEST", room.error)
            self.assertFalse(self.calls_api)
