# SPDX-License-Identifier: AGPL-3.0-only
"""Regression checks using only synthetic requests and loopback sockets."""

import json
import unittest

from cot_strip import prepare_input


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
