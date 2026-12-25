#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Chain-of-Thought Stripping · Local adapter for the Responses API."""

import argparse
import http.client
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
from urllib.request import HTTPErrorProcessor, Request, build_opener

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


# Transport framing belongs to each HTTP connection. Codex routing headers
# and repeated end-to-end headers must survive the round trip.
HOP_HEADERS = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "proxy-connection", "te", "trailer", "transfer-encoding", "upgrade",
    "content-length", "host",
}


def end_to_end(headers):
    excluded = HOP_HEADERS.copy()
    for connection in headers.get_all("Connection", []):
        excluded.update(name.strip().lower() for name in connection.split(","))
    for name, value in headers.items():
        if name.lower() not in excluded:
            yield name, value


class ReturnStatus(HTTPErrorProcessor):
    """Deliver errors and redirects directly to the original client."""

    def http_response(self, request, response):
        return response

    https_response = http_response


class RelayServer(ThreadingHTTPServer):
    def __init__(self, port: int, upstream: str):
        self.upstream = upstream.rstrip("/")
        super().__init__(("127.0.0.1", port), RelayHandler)


class RelayHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        self.forward(None)

    def do_POST(self):
        lengths = self.headers.get_all("Content-Length", [])
        if self.headers.get("Transfer-Encoding") or len(lengths) > 1:
            self.send_error(400, "Expected a single Content-Length")
            return
        value = lengths[0] if lengths else "0"
        if not value.isascii() or not value.isdecimal() or len(value) > 19:
            self.send_error(400, "Invalid Content-Length")
            return
        length = int(value)
        if length > 128 * 1024 * 1024:
            self.send_error(413, "Request exceeds 128 MiB")
            return
        body = self.rfile.read(length)
        if len(body) != length:
            self.close_connection = True
            return
        removed = 0
        if self.headers.get("Content-Encoding", "identity").lower() == "identity":
            body, removed = prepare_input(self.path, body)
        self.forward(body, removed)

    def forward(self, payload, removed=0):
        if not self.path.startswith("/"):
            self.send_error(400, "Expected an origin-form request target")
            return

        headers = dict(end_to_end(self.headers))
        request = Request(
            self.server.upstream + self.path,
            data=payload,
            headers=headers,
            method=self.command,
        )
        request.add_header("Accept-Encoding", "identity")
        timeout = 600 if self.command == "POST" else 60
        try:
            response = build_opener(ReturnStatus()).open(request, timeout=timeout)
        except (OSError, http.client.HTTPException, ValueError):
            self.send_error(502, "Upstream connection failed")
            return

        with response:
            self.send_response_only(response.status)
            for name, value in end_to_end(response.headers):
                self.send_header(name, value)
            if response.status in (204, 304):
                self.end_headers()
                return
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            self.stream_body(response)

    def stream_body(self, response):
        try:
            while chunk := response.read1(64 * 1024):
                size = f"{len(chunk):x}\r\n".encode("ascii")
                self.wfile.write(size + chunk + b"\r\n")
            self.wfile.write(b"0\r\n\r\n")
        except (OSError, http.client.HTTPException):
            # Once the status has gone out, a truncated stream must stay incomplete.
            self.close_connection = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("port", nargs="?", type=int, default=os.getenv("PORT", "18081"))
    parser.add_argument("upstream", nargs="?", default=os.getenv("UPSTREAM"),
                        help="gateway URL before /v1 (or set UPSTREAM)")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")
    if not args.upstream:
        parser.error("provide an upstream URL or set UPSTREAM")
    try:
        url = urlsplit(args.upstream)
        port = url.port or (443 if url.scheme == "https" else 80)
    except ValueError:
        parser.error("invalid upstream URL")
    if url.scheme not in ("http", "https") or not url.hostname or url.username is not None:
        parser.error("use an HTTP(S) URL without embedded credentials")
    if url.query or url.fragment:
        parser.error("the upstream URL cannot include a query or fragment")
    if url.hostname in ("localhost", "127.0.0.1") and port == args.port:
        parser.error("the upstream cannot be the local listener")

    try:
        with RelayServer(args.port, args.upstream) as server:
            print(f"Chain-of-Thought Stripping listening at http://127.0.0.1:{args.port}/v1", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except OSError as error:
        parser.exit(1, f"Cannot start Chain-of-Thought Stripping: {error}\n")


if __name__ == "__main__":
    main()
