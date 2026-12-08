#!/usr/bin/env python3
"""Check Codex-LB session affinity through Pi's real loader and a loopback server."""

import base64
import hashlib
import http.server
import json
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pi_test_support import isolated_environment, require_pi

ROOT = Path(__file__).resolve().parents[1]
EXTENSION = ROOT / "home-manager/modules/ai/pi-base/extensions/codex-lb-session.ts"
PROBE = ROOT / "tests/pi-codex-cache/probe.ts"


class ResponsesFixture(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_args):
        pass

    def events(self, *, tools=False):
        message = {
            "id": "msg_fixture",
            "type": "message",
            "role": "assistant",
            "content": [{"type": "output_text", "text": "fixture done", "annotations": []}],
            "status": "completed",
        }
        output = [message]
        if tools:
            output = [
                {
                    "id": "rs_fixture",
                    "type": "reasoning",
                    "summary": [],
                    "encrypted_content": "fixture-encrypted-reasoning",
                },
                {
                    "id": "fc_fixture",
                    "type": "function_call",
                    "call_id": "call_fixture",
                    "name": "fixture_tool",
                    "arguments": '{"value":1}',
                    "status": "completed",
                },
            ]
        response = {
            "id": "resp_fixture",
            "object": "response",
            "status": "completed",
            "output": output,
            "usage": {"input_tokens": 10, "output_tokens": 2, "total_tokens": 12},
        }
        events = [{"type": "response.created", "response": {**response, "output": []}}]
        for index, item in enumerate(output):
            events += [
                {"type": "response.output_item.added", "output_index": index, "item": item},
                {"type": "response.output_item.done", "output_index": index, "item": item},
            ]
        return events + [{"type": "response.completed", "response": response}]

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append(
            (self.path, {k.lower(): v for k, v in self.headers.items()}, body)
        )
        raw = "".join("data: " + json.dumps(event) + "\n\n" for event in self.events()).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def send_frame(self, text):
        raw = text.encode()
        length = len(raw)
        prefix = bytes([0x81, length]) if length < 126 else b"\x81\x7e" + struct.pack("!H", length)
        self.wfile.write(prefix + raw)

    def read_frame(self):
        frame = self.rfile.read(2)
        if len(frame) != 2:
            return None
        length = frame[1] & 127
        if length == 126:
            length = struct.unpack("!H", self.rfile.read(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", self.rfile.read(8))[0]
        if length > 1048576:
            raise ValueError("Oversized synthetic fixture")
        mask = self.rfile.read(4) if frame[1] & 128 else b"\0" * 4
        raw = self.rfile.read(length)
        return json.loads(bytes(value ^ mask[i % 4] for i, value in enumerate(raw)))

    def do_GET(self):
        # These local-only barriers let the probe verify cleanup before its
        # process exits; they never forward a provider request or credentials.
        if self.path.endswith("/fixture-closed") or self.path.endswith("/fixture-ready"):
            closed = self.path.endswith("/fixture-closed")
            ready = (self.server.closed if closed else self.server.started).wait(1)
            raw = json.dumps({"ready": ready, "close_frame": self.server.closed_frame}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        headers = {k.lower(): v for k, v in self.headers.items()}
        self.server.started.set()
        if self.server.mode == "handshake-stall":
            self.server.requests.append((self.path, headers, {}))
            self.connection.settimeout(3)
            self.rfile.read(1)
            self.server.closed.set()
            self.close_connection = True
            return
        if self.server.mode in ("reject", "redirect"):
            self.server.requests.append((self.path, headers, {}))
            self.send_response(503 if self.server.mode == "reject" else 302)
            self.send_header(
                "Location", getattr(self.server, "redirect", self.server.base + "/redirect-target")
            )
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        accept = base64.b64encode(
            hashlib.sha1(
                (
                    self.headers["Sec-WebSocket-Key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
                ).encode()
            ).digest()
        ).decode()
        self.send_response(101)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept)
        self.end_headers()
        if self.server.mode == "tools":
            self.connection.settimeout(3)
            for turn in range(2):
                body = self.read_frame()
                self.server.requests.append((self.path, headers, body))
                for event in self.events(tools=turn == 0):
                    self.send_frame(json.dumps(event))
            self.wfile.write(b"\x88\x00")
            self.close_connection = True
            return
        body = self.read_frame()
        if body is None:
            return
        self.server.requests.append((self.path, headers, body))
        if self.server.mode == "malformed":
            self.send_frame("not JSON")
        elif self.server.mode == "policy":
            self.send_frame(
                json.dumps(
                    {
                        "type": "error",
                        "error": {"code": "cyber_policy", "message": "Synthetic policy refusal"},
                    }
                )
            )
        elif self.server.mode == "hook-stall":
            self.send_frame(json.dumps(self.events()[0]))
        elif self.server.mode not in ("close", "stall"):
            for event in self.events():
                self.send_frame(json.dumps(event))
        if self.server.mode in ("stall", "hook-stall"):
            self.connection.settimeout(3)
            frame = self.rfile.read(2)
            self.server.closed_frame = len(frame) == 2 and frame[0] & 15 == 8
            self.server.closed.set()
        else:
            self.wfile.write(b"\x88\x00")
        self.close_connection = True


class ResponsesTests(unittest.TestCase):
    provider = "codex-lb"

    def setUp(self):
        self.pi = require_pi()
        temporary = tempfile.TemporaryDirectory(prefix="pi-codex-cache-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.agent = self.root / "agent"
        self.agent.mkdir()
        (self.agent / "settings.json").write_text(
            json.dumps({"retry": {"enabled": False}, "compaction": {"enabled": False}})
        )
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), ResponsesFixture)
        self.server.requests = []
        self.server.mode = "normal"
        self.server.closed = threading.Event()
        self.server.started = threading.Event()
        self.server.closed_frame = False
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_port}/v1"
        self.server.base = self.base
        providers = {}
        for name in ("codex-lb", "unrelated"):
            providers[name] = {
                "baseUrl": self.base,
                "api": "openai-responses",
                "apiKey": f"PRIVATE_FIXTURE_KEY_{name}",
                "headers": {"X-Fixture-Provider": name},
                "models": [
                    {
                        "id": "fixture",
                        "name": "Fixture model",
                        "reasoning": True,
                        "input": ["text"],
                        "contextWindow": 123456,
                        "maxTokens": 100,
                    }
                ],
            }
        (self.agent / "models.json").write_text(json.dumps({"providers": providers}))
        self.env = dict(
            isolated_environment(),
            PI_CODING_AGENT_DIR=str(self.agent),
            PI_CACHE_CASE=str(self.root / "case.json"),
        )

    def run_fixture(self, *, fix=True, probe=PROBE, **case):
        case.setdefault("provider", self.provider)
        (self.root / "case.json").write_text(json.dumps(case))
        args = [
            self.pi,
            "--offline",
            "--no-extensions",
            "--no-context-files",
            "--no-skills",
            "--no-prompt-templates",
            "--no-session",
            "--model",
            "unrelated/fixture",
            "-e",
            str(probe),
        ]
        if fix:
            args += ["-e", str(EXTENSION)]
        result = subprocess.run(
            args + ["--mode", "json", "--print", "Run the local cache fixture"],
            cwd=self.root,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("Failed to load extension", result.stderr)
        self.assertNotIn("Extension error", result.stderr)
        events = [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]
        self.assertFalse(any(e.get("type") == "extension_error" for e in events), events)
        self.assertTrue(self.server.requests, result.stdout + result.stderr)
        return [r for r in self.server.requests if r[1].get("x-fixture-probe") == "1"]


class CodexCache(ResponsesTests):
    def test_restricted_child_launch_and_resume_keep_transport_affinity(self):
        plan_file = self.root / "child-plans.json"
        subagents = (
            ROOT
            / "home-manager/modules/ai/pi-base/extensions/interactive-subagents/pi-extension/subagents"
        )
        self.run_fixture(
            fix=False,
            probe=ROOT / "tests/pi-codex-cache/child-launch.ts",
            subagentsDir=str(subagents),
            planFile=str(plan_file),
            model=f"{self.provider}/fixture",
        )
        plans = json.loads(plan_file.read_text())
        for plan in plans:
            self.assertIn("--no-extensions", plan["parts"])
            self.assertEqual(plan["loadout"]["toolAllowlist"], "read,ask_question")
            self.server.requests.clear()
            result = subprocess.run(
                [
                    "bash",
                    "-c",
                    " ".join(plan["parts"])
                    + " --offline --no-context-files --no-skills --no-prompt-templates --mode json --print",
                ],
                cwd=self.root,
                env=self.env,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("Extension error", result.stderr)
            self.assertEqual(len(self.server.requests), 1, result.stderr)
            _, headers, body = self.server.requests[0]
            self.assertEqual(headers.get("session-id"), body["prompt_cache_key"])
            self.assertEqual(
                {tool["name"] for tool in body["tools"]},
                {"read", "ask_question"},
                "Transport support must not widen a restricted child's tools",
            )

    def test_pi_sends_hyphenated_affinity_header_without_the_extension(self):
        # Pi 1.8 replaced the proxy-incompatible `session_id` with `session-id`.
        _, headers, body = self.run_fixture(fix=False)[0]
        self.assertEqual(headers["session-id"], body["prompt_cache_key"])
        self.assertNotIn("session_id", headers)

    def test_keeps_each_request_identity_without_changing_auth_or_payload(self):
        requests = self.run_fixture(sessionIds=["first-session", "second-session"])
        self.assertEqual(len(requests), 2)
        for (path, headers, body), sid in zip(requests, ["first-session", "second-session"]):
            self.assertEqual(path, "/v1/responses")
            self.assertEqual(headers["session-id"], sid)
            self.assertNotIn("session_id", headers)
            self.assertEqual(body["prompt_cache_key"], sid)
            self.assertEqual(
                headers["authorization"], f"Bearer PRIVATE_FIXTURE_KEY_{self.provider}"
            )
            self.assertEqual(headers["x-fixture-provider"], self.provider)
            self.assertEqual(body["model"], "fixture")
            self.assertEqual(body["reasoning"]["effort"], "low")
            self.assertEqual(body["input"][-1]["content"][0]["text"], "Synthetic fixture")

    def test_unrelated_provider_is_unchanged(self):
        _, headers, body = self.run_fixture(provider="unrelated")[0]
        self.server.requests.clear()
        _, native_headers, native_body = self.run_fixture(provider="unrelated", fix=False)[0]
        self.assertEqual(headers.get("session-id"), native_headers.get("session-id"))
        self.assertEqual(body["prompt_cache_key"], native_body["prompt_cache_key"])
        self.assertEqual(headers.get("session-id"), body["prompt_cache_key"])

    def test_explicit_alias_or_null_opt_out_is_preserved_case_insensitively(self):
        for value in ("explicit-session", None):
            with self.subTest(value=value):
                self.server.requests.clear()
                _, headers, _ = self.run_fixture(headers={"SeSsIoN-Id": value})[0]
                if value is None:
                    self.assertNotIn("session-id", headers)
                else:
                    self.assertEqual(headers["session-id"], value)

    def test_no_session_or_disabled_caching_does_not_invent_affinity(self):
        for case in ({"sessionIds": [None]}, {"cacheRetention": "none"}):
            with self.subTest(case=case):
                self.server.requests.clear()
                _, headers, body = self.run_fixture(**case)[0]
                self.assertNotIn("session-id", headers)
                self.assertNotIn("prompt_cache_key", body)


if __name__ == "__main__":
    unittest.main(verbosity=2)
