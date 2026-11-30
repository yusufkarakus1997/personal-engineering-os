#!/usr/bin/env python3
"""Deterministic stand-in for Ollama used by the browser E2E tests.

Translation = "[TR] " + subtitle text (common English words get an "ı" suffix),
after an artificial delay so timing bugs (stale responses after seek / lecture
change) become visible.

Control endpoint (test only): POST /__control {"delay_ms": int, "mode": "ok"|"refuse"|"500"}
"""
from __future__ import annotations

import json
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STATE = {"delay_ms": 150, "mode": "ok", "chat_calls": 0, "texts": {}, "log": [], "following_calls": 0}
# Same word list as backend.textutil._EN_COMMON: appending "ı" makes the fake
# output pass the backend's "was it really translated?" validation.
COMMON = re.compile(r"\b(?:the|and|is|are|we|you|this|that|to|of|in|it|what|with|for|going|let's|will|can|have)\b", re.I)


def fake_translate(text: str) -> str:
    return "[TR] " + COMMON.sub(lambda m: m.group(0) + "ı", text)


LOCK = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # quiet
        pass

    def _json(self, status, obj):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/version":
            return self._json(200, {"version": "fake"})
        if self.path == "/api/tags":
            return self._json(200, {"models": [{"name": "qwen3:8b", "size": 5 << 30, "details": {}}]})
        if self.path == "/api/ps":
            return self._json(200, {"models": [{"name": "qwen3:8b", "size": 5 << 30, "size_vram": 5 << 30,
                                                "context_length": 4096}]})
        if self.path == "/__state":
            return self._json(200, STATE)
        return self._json(404, {"error": "not found"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        payload = json.loads(self.rfile.read(length) or b"{}")
        if self.path == "/__control":
            with LOCK:
                STATE.update({k: v for k, v in payload.items() if k in ("delay_ms", "mode")})
                if payload.get("reset_counts"):
                    STATE["texts"] = {}
                    STATE["log"] = []
                    STATE["following_calls"] = 0
            return self._json(200, STATE)
        if self.path != "/api/chat":
            return self._json(404, {"error": "not found"})
        mode = STATE["mode"]
        if mode == "refuse":
            self.close_connection = True
            self.connection.shutdown(2)
            return
        if mode == "500":
            return self._json(500, {"error": "simulated failure"})
        with LOCK:
            STATE["chat_calls"] += 1
        time.sleep(STATE["delay_ms"] / 1000)
        user = payload["messages"][-1]["content"]
        system = payload["messages"][0]["content"] if payload["messages"][0]["role"] == "system" else ""
        if "study notes" in system:  # v0.4 lecture notes
            lines = re.findall(r"\[s=([0-9.]+)\] (.*)", user)
            content = json.dumps({
                "key_points": [{"text": "Nokta: " + txt[:50], "quote": txt[:80], "t": float(t)} for t, txt in lines[:2]],
                "concepts": [], "formulas": [], "algorithms": [], "code": [],
                "terms": [{"en": "node", "tr": "node", "t": float(t)} for t, txt in lines if "node" in txt.lower()][:1],
                "objectives": [{"text": "Dersi anlamak", "quote": lines[0][1][:80], "t": float(lines[0][0])}] if lines else [],
                "prerequisites": [], "explanations": [{"topic": "Arka plan", "text": "Model açıklaması (test)."}],
            })
            return self._json(200, {"model": payload.get("model"), "message": {"role": "assistant", "content": content}, "done": True})
        if system.startswith("You write a short quiz"):  # v0.7 quiz grounded in the first transcript lines
            lines = re.findall(r"\[s=([0-9.]+)\] (.*)", user)
            items = []
            for t, txt in lines[:2]:
                words = txt.split()
                if len(words) >= 5:
                    items.append({"type": "mcq", "question": "Derste ne söylendi?", "options": ["A şıkkı", "B şıkkı", "C şıkkı", "D şıkkı"],
                                  "answer_index": 0, "quote": " ".join(words[:8]), "t": float(t), "explanation": "Test."})
            if lines:
                items.append({"type": "open", "question": "Kendi cümlelerinle özetle.", "model_answer": "Örnek cevap.",
                              "quote": " ".join(lines[0][1].split()[:8]), "t": float(lines[0][0])})
            content = json.dumps({"items": items})
            return self._json(200, {"model": payload.get("model"), "message": {"role": "assistant", "content": content}, "done": True})
        if system.startswith("Turn the learner's question"):  # v0.6 knowledge: keywords
            content = json.dumps({"keywords": ["publisher", "node"]})
            return self._json(200, {"model": payload.get("model"), "message": {"role": "assistant", "content": content}, "done": True})
        if system.startswith("You answer a learner's question"):  # v0.6 knowledge: cite passage 1
            n = len(re.findall(r'<passage n="', user))
            content = json.dumps({"course_answer": "Derste publisher node yazılıyor [1]." if n else "", "citations": [1] if n else [],
                                  "insufficient": not n, "general_knowledge": ""})
            return self._json(200, {"model": payload.get("model"), "message": {"role": "assistant", "content": content}, "done": True})
        if system.startswith("You verify Turkish note items"):  # v0.4.1 entailment check: everything supported
            ids = re.findall(r'<item id="(\d+)">', user)
            content = json.dumps({"results": [{"id": int(i), "verdict": "supported"} for i in ids]})
            return self._json(200, {"model": payload.get("model"), "message": {"role": "assistant", "content": content}, "done": True})
        if system.startswith("Combine the given Turkish"):
            return self._json(200, {"model": payload.get("model"), "message": {"role": "assistant", "content": json.dumps({"summary": "Birleşik özet."})}, "done": True})
        if payload.get("format"):
            items = json.loads(user.split("<items>\n")[1].split("\n</items>")[0])
            content = json.dumps({"translations": [{"id": i["id"], "tr": fake_translate(i["en"])} for i in items]})
        else:
            m = re.search(r"<subtitle>(.*)</subtitle>", user, re.S)
            src = m.group(1) if m else "OK"
            # Warm-up calls (num_predict <= 8, backend uses a fixed sentence)
            # are not translations and must not count as duplicates.
            warmup = (payload.get("options") or {}).get("num_predict", 999) <= 8
            with LOCK:  # how many times each text reached the "model"
                if "<following>\n" in user:
                    STATE["following_calls"] += 1
                if not warmup:
                    STATE["texts"][src] = STATE["texts"].get(src, 0) + 1
                STATE["log"] = (STATE["log"] + [[round(time.time(), 3), ("warmup: " if warmup else "") + src]])[-200:]
            content = fake_translate(src)
        return self._json(200, {"model": payload.get("model"), "message": {"role": "assistant", "content": content},
                                "done": True, "total_duration": 1, "eval_count": 5, "eval_duration": 1_000_000})


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 17844
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.daemon_threads = True
    print(f"fake ollama on 127.0.0.1:{port}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
