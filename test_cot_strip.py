# SPDX-License-Identifier: AGPL-3.0-only
"""Regression checks using only synthetic requests and loopback sockets."""

import http.client
import json
import os
import socket
import struct
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from cot_strip import RelayServer, prepare_input


class ReplayTests(unittest.TestCase):
    def test_mixed_history_preserves_checkpoints_and_tool_arguments(self):
        checkpoints = [
            {"type": kind, "id": "cmp_1", "encrypted_content": "sealed"}
            for kind in ("compaction", "compaction_summary", "context_compaction")
        ]
        call = {"type": "function_call", "call_id": "call_1", "arguments": '{"id":12}'}
        request = {
            "previous_response_id": "resp_1",
            "input": [
                {"type": "reasoning", "id": "rs_1", "encrypted_content": "hidden", "summary": []},
                *checkpoints,
                dict(call, id="fc_1"),
                {"type": "function_call_output", "call_id": "call_1", "output": "完成"},
            ],
            "metadata": {"id": "keep"},
        }
        for path in ("/v1/responses?trace=1", "/v1/responses/compact"):
            with self.subTest(path=path):
                raw, removed = prepare_input(path, json.dumps(request).encode())
                result = json.loads(raw)
                self.assertEqual(removed, 4)
                self.assertNotIn("previous_response_id", result)
                self.assertEqual(result["metadata"], request["metadata"])
                self.assertEqual(result["input"], [
                    {"type": "reasoning", "summary": []},
                    *checkpoints,
                    call,
                    request["input"][-1],
                ])
                self.assertEqual(prepare_input(path, raw), (raw, 0))

    def test_passthrough_keeps_original_bytes(self):
        for path, body in [
            ("/v1/responses", b' { "input": "hello" } '),
            ("/v1/responses", b'invalid json'),
            ("/v1/responses", b'["hello"]'),
            ("/v1/responses/count", b'{"input":[{"id":"keep"}]}'),
            ("/v1/chat/completions", b'{"previous_response_id":"keep"}'),
        ]:
            with self.subTest(path=path, body=body):
                self.assertEqual(prepare_input(path, body), (body, 0))


class Gateway(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        if self.path == "/truncated":
            self.send_response(200)
            self.send_header("Content-Length", "50")
            self.end_headers()
            self.wfile.write(b"partial")
            return
        authenticated = self.headers.get("Authorization") == "Bearer local-test"
        self.send_response(200 if authenticated else 401)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"data":[]}' if authenticated else b'{"error":"denied"}')

    def do_POST(self):
        self.server.received = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.auth = self.headers.get("Authorization")
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("x-codex-turn-state", "routing-token")
        self.send_header("Connection", "close, x-local-only")
        self.send_header("x-local-only", "private")
        self.end_headers()
        self.wfile.write(b"data: first\n\n")
        self.server.release.wait(5)
        self.wfile.write(b"data: last\n\n")


class ForwardingTests(unittest.TestCase):
    def setUp(self):
        local = patch.dict(os.environ, {"no_proxy": "*"})
        local.start()
        self.addCleanup(local.stop)
        self.gateway = ThreadingHTTPServer(("127.0.0.1", 0), Gateway)
        self.gateway.release = threading.Event()
        self.proxy = RelayServer(0, f"http://127.0.0.1:{self.gateway.server_port}")
        for server in (self.gateway, self.proxy):
            thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
            thread.start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
        self.client = http.client.HTTPConnection("127.0.0.1", self.proxy.server_port, timeout=2)
        self.addCleanup(self.client.close)
        self.addCleanup(self.gateway.release.set)

    def test_model_list_and_unauthorized_body(self):
        with self.assertLogs("cot_strip", "INFO") as logs:
            for key, status in [("local-test", 200), ("local-test", 200), ("invalid", 401), ("", 401)]:
                headers = {"Authorization": f"Bearer {key}"} if key else {}
                self.client.request("GET", "/v1/models?example=secret", headers=headers)
                response = self.client.getresponse()
                self.assertEqual(response.status, status)
                self.assertEqual(json.load(response), {"data": []} if status == 200 else {"error": "denied"})
        tags = [line.rsplit("auth=", 1)[1] for line in logs.output]
        self.assertEqual(tags[0], tags[1])
        self.assertNotEqual(tags[0], tags[2])
        self.assertEqual(tags[-1], "missing")
        self.assertNotIn("local-test", str(logs.output))
        self.assertNotIn("secret", str(logs.output))

    def test_early_eof_does_not_look_like_a_complete_response(self):
        with self.assertLogs("cot_strip", "WARNING") as logs:
            self.client.request("GET", "/truncated")
            response = self.client.getresponse()
            with self.assertRaises(http.client.IncompleteRead):
                response.read()
        self.assertIn("43 bytes missing", logs.output[0])

    def test_keep_alive_reset_closes_only_the_client_connection(self):
        finished = threading.Event()
        shutdown = self.proxy.shutdown_request

        def finish(request):
            shutdown(request)
            finished.set()

        with patch.object(self.proxy, "shutdown_request", finish), \
                patch.object(self.proxy, "handle_error") as unhandled:
            with socket.create_connection(self.proxy.server_address, timeout=2) as conn:
                conn.sendall(b"GET /v1/models HTTP/1.1\r\nHost: localhost\r\n\r\n")
                with http.client.HTTPResponse(conn) as response:
                    response.begin()
                    self.assertEqual(response.status, 401)
                    response.read()
                # Force an RST while the proxy waits for another request line.
                conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            self.assertTrue(finished.wait(2))
            unhandled.assert_not_called()

        self.client.request("GET", "/v1/models", headers={"Authorization": "Bearer local-test"})
        self.assertEqual(json.load(self.client.getresponse()), {"data": []})

    def test_upstream_reset_after_headers_is_reported_as_an_incomplete_stream(self):
        with patch.object(http.client.HTTPResponse, "read1", side_effect=ConnectionResetError), \
                self.assertLogs("cot_strip", "WARNING") as logs:
            self.client.request("GET", "/v1/models?example=secret")
            response = self.client.getresponse()
            with self.assertRaises(http.client.IncompleteRead):
                response.read()
        self.assertIn("Upstream stream interrupted (ConnectionResetError)", logs.output[0])
        self.assertNotIn("secret", str(logs.output))

    def test_first_event_arrives_before_the_gateway_finishes(self):
        body = b'{"input":[{"type":"reasoning","id":"rs","encrypted_content":"old"}]}'
        self.client.request("POST", "/v1/responses", body, {"Authorization": "Bearer local-test"})
        response = self.client.getresponse()
        self.assertEqual(self.gateway.received, {"input": [{"type": "reasoning"}]})
        self.assertEqual(self.gateway.auth, "Bearer local-test")
        self.assertEqual(response.getheader("x-codex-turn-state"), "routing-token")
        self.assertIsNone(response.getheader("x-local-only"))
        self.assertEqual(response.readline(), b"data: first\n")
        self.gateway.release.set()
        self.assertEqual(response.read(), b"\ndata: last\n\n")
