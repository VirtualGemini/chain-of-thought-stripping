#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Chain-of-Thought Stripping · Local adapter for the Responses API."""

import json
from urllib.parse import urlsplit

CHECKPOINT_TYPES = ("compaction", "compaction_summary", "context_compaction")


def prepare_input(path: str, payload: bytes) -> tuple[bytes, int]:
    """Remove references that only the original upstream can resolve."""
    route = urlsplit(path).path.rstrip("/")
    if not route.endswith(("/responses", "/responses/compact")):
        return payload, 0

    try:
        request = json.loads(payload)
    except (ValueError, RecursionError):
        return payload, 0
    if not isinstance(request, dict):
        return payload, 0

    removed = int("previous_response_id" in request)
    request.pop("previous_response_id", None)
    history = request.get("input")
    if isinstance(history, list):
        for item in history:
            if not isinstance(item, dict):
                continue
            # A checkpoint carries the conversation itself, including its sealed payload.
            if item.get("type") in CHECKPOINT_TYPES:
                continue
            for field in tuple(item):
                if field == "id" or field.startswith("encrypted"):
                    del item[field]
                    removed += 1

    if not removed:
        return payload, 0
    return json.dumps(request, ensure_ascii=False, separators=(",", ":")).encode(
        "utf-8", errors="backslashreplace"
    ), removed
