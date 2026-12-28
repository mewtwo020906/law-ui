"""Unit coverage for AI-06 provider failure classification."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from model_provider import ModelProvider, ProviderNotConfigured  # noqa: E402


class ProviderResponseHandler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        size = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(size)
        self.server.requests.append({
            "path": self.path,
            "headers": dict(self.headers),
            "payload": json.loads(raw.decode("utf-8")),
        })
        mode = self.server.mode
        if mode == "timeout":
            time.sleep(self.server.delay)
        if mode == "failure":
            body = json.dumps({"error": {"code": "rate_limit_exceeded", "message": "quota"}}).encode()
            self.send_response(429)
        elif mode == "malformed_json":
            body = b"{not-json"
            self.send_response(200)
        elif mode == "invalid_shape":
            body = json.dumps({"choices": []}).encode()
            self.send_response(200)
        else:
            body = json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode()
            self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionAbortedError):
            pass

    def log_message(self, *_args) -> None:
        return


class ProviderResponseServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(self, mode: str, delay: float = 0.0) -> None:
        super().__init__(("127.0.0.1", 0), ProviderResponseHandler)
        self.mode = mode
        self.delay = delay
        self.requests: list[dict] = []


class ModelProviderFailureTests(unittest.TestCase):
    def call_provider(self, mode: str, timeout: float = 1.0) -> tuple[ModelProvider, ProviderNotConfigured]:
        server = ProviderResponseServer(mode, delay=0.25)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            provider = ModelProvider(
                base_url=f"http://127.0.0.1:{server.server_port}",
                model="test-model", api_key="test-key", name="test-provider",
            )
            provider.timeout = timeout
            with self.assertRaises(ProviderNotConfigured) as raised:
                provider.chat([{"role": "user", "content": "hello"}])
            return provider, raised.exception
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_http_failure_is_classified(self) -> None:
        provider, error = self.call_provider("failure")
        self.assertTrue(provider.last_error)
        self.assertEqual(str(error), provider.last_error)
        self.assertNotIn("\u65e0\u6cd5\u8bc6\u522b", provider.last_error or "")
        self.assertNotIn("\u8d85\u65f6", provider.last_error or "")

    def test_timeout_is_classified_as_timeout(self) -> None:
        provider, error = self.call_provider("timeout", timeout=0.03)
        self.assertIn("\u8d85\u65f6", str(error))
        self.assertIn("\u8d85\u65f6", provider.last_error or "")

    def test_malformed_json_is_classified_as_response_format_error(self) -> None:
        provider, error = self.call_provider("malformed_json")
        self.assertIn("\u65e0\u6cd5\u8bc6\u522b", str(error))
        self.assertIn("\u65e0\u6cd5\u8bc6\u522b", provider.last_error or "")

    def test_invalid_choices_shape_is_classified_as_response_format_error(self) -> None:
        provider, error = self.call_provider("invalid_shape")
        self.assertIn("\u65e0\u6cd5\u8bc6\u522b", str(error))
        self.assertIn("\u65e0\u6cd5\u8bc6\u522b", provider.last_error or "")

    def test_openai_compatible_success_is_platform_neutral(self) -> None:
        """The same OpenAI-compatible request shape is used on Windows/macOS."""
        server = ProviderResponseServer("success")
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            provider = ModelProvider(
                # A trailing slash is common when the endpoint is copied from
                # a provider settings page.  It must not produce a double slash.
                base_url=f"http://127.0.0.1:{server.server_port}/v1/",
                model="cross-platform-model", api_key="compatibility-key",
                name="compatibility-provider",
            )
            self.assertTrue(provider.status()["configured"])
            self.assertEqual(provider.chat([
                {"role": "system", "content": "保持中文"},
                {"role": "user", "content": "Windows 与 macOS 使用同一流程"},
            ]), "ok")
            self.assertEqual(len(server.requests), 1)
            request_data = server.requests[0]
            self.assertEqual(request_data["path"], "/v1/chat/completions")
            self.assertEqual(request_data["headers"]["Authorization"], "Bearer compatibility-key")
            self.assertEqual(request_data["payload"]["model"], "cross-platform-model")
            self.assertFalse(request_data["payload"]["stream"])
            self.assertEqual(request_data["payload"]["messages"][1]["content"], "Windows 与 macOS 使用同一流程")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
