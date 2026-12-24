"""A stand-in for the hosted model, so that plumbing is tested without spending any real request.

.venv/Scripts/python.exe tests/fake_model.py 8099       then: LLM_BASE_URL=http://127.0.0.1:8099/v1  LLM_API_KEY=x  LLM_MODEL=fake
It answers a user message with one search and a tool result with a short text.
"""
from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class FakeModel:
    def __init__(self, port: int = 0, remaining: int | None = None):
        self.requests, self.remaining = 0, remaining
        self.answers: list[int] = []   # HTTP codes for the next requests; 200 when empty
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def reply(self, code: int, body: dict, **headers):
                data = json.dumps(body).encode()
                self.send_response(code)
                for k, v in {"content-type": "application/json", "content-length": str(len(data)), **headers}.items():
                    self.send_header(k.replace("_", "-"), v)
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self.reply(200, {"data": []})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["content-length"])))
                fake.requests += 1
                extra = {}
                if fake.remaining is not None:
                    fake.remaining -= 1
                    extra["x_ratelimit_remaining_requests"] = str(fake.remaining)
                code = fake.answers.pop(0) if fake.answers else 200
                if code != 200:
                    return self.reply(code, {"error": {"message": "refused", "type": "x"}}, retry_after="0", **extra)
                last = body["messages"][-1]
                if last["role"] == "user" and body.get("tools"):
                    message = {"role": "assistant", "content": None, "tool_calls": [{"id": f"c{fake.requests}", "type": "function", "function": {
                        "name": "program_search", "arguments": json.dumps({"country": "Germany", "limit": 3})}}]}
                else:
                    message = {"role": "assistant", "content": "Please check the results above."}
                self.reply(200, {"id": "x", "object": "chat.completion", "created": 0, "model": body["model"], "choices": [
                    {"index": 0, "message": message, "finish_reason": "stop"}], "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12}}, **extra)
        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


if __name__ == "__main__":
    fake = FakeModel(int(sys.argv[1]) if len(sys.argv) > 1 else 8099)
    print("fake model at", fake.url, flush=True)
    threading.Event().wait()
