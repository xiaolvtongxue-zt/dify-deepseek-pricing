"""Exercise a trusted unpacked Dify build through /invoke and a loopback model."""

import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import requests

HOST = "127.0.0.1"
FLASH = "deepseek-flash"
PRO = "deepseek-v4-pro"
MODELS = [FLASH, "deepseek-v4-flash", "deepseek-v4-flash-vision-exp", PRO]
TIME = int(datetime.fromisoformat("2026-12-17T10:05+08:00").timestamp())


class Endpoint(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        assert self.path == "/v1/chat/completions"
        assert b"price_" not in raw and b"_pricing_start" not in raw
        data = json.loads(raw)
        assert self.headers.get("Authorization") == "Bearer mock-key"
        usage = {
            "prompt_tokens": 1000,
            "completion_tokens": 100,
            "total_tokens": 1100,
            "prompt_cache_hit_tokens": 800,
            "prompt_cache_miss_tokens": 200,
            "completion_tokens_details": {"reasoning_tokens": 30},
        }
        stream = data.get("stream", False)
        body = {
            "id": "mock",
            "model": data["model"],
            "created": TIME,
            "object": "chat.completion.chunk" if stream else "chat.completion",
        }
        self.send_response(200)
        self.send_header(
            "Content-Type", "text/event-stream; charset=utf-8" if stream else "application/json"
        )
        self.end_headers()
        message = {"content": "OK", "role": "assistant"}
        if stream:
            for obj in [
                {"choices": [{"index": 0, "delta": message, "finish_reason": None}]},
                {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}], "usage": usage},
            ]:
                self.wfile.write(("data: " + json.dumps({**body, **obj}) + "\n\n").encode())
            self.wfile.write(b"data: [DONE]\n\n")
        else:
            choice = {"index": 0, "message": message, "finish_reason": "stop"}
            self.wfile.write(json.dumps({**body, "choices": [choice], "usage": usage}).encode())


def exercise(url, endpoint):
    def invoke(action, model=FLASH, currency="RMB", mode="official", **params):
        credentials = {
            "endpoint_url": endpoint,
            "api_key": "mock-key",
            "price_currency": currency,
            "price_mode": mode,
            "price_refresh": "offline",
        }
        data = dict(
            type="model",
            model_type="llm",
            model=model,
            provider="deepseek_pricing",
            credentials=credentials,
            action=action,
            user_id="fixture",
            **params,
        )
        request = {"event": "request", "session_id": str(uuid.uuid4()), "data": data}
        response = requests.post(url + "/invoke", json=request, timeout=15)
        response.raise_for_status()
        events = [json.loads(line)["data"] for line in response.text.splitlines() if line.strip()]
        assert events and events[-1]["type"] == "end", events
        assert all(e["type"] == "stream" for e in events[:-1]), events
        return [e["data"] for e in events[:-1]]

    assert invoke("validate_provider_credentials")[0]["result"] is True
    for model in MODELS:
        schema = invoke("get_ai_model_schemas", model)[0]["model_schema"]
        assert schema["model"] == model and schema["parameter_rules"]
    print("SDK validated mock credentials and all four models")
    cases = [
        (FLASH, False, "RMB", "official", "0.001232"),
        (FLASH, True, "RMB", "official", "0.001232"),
        (PRO, False, "USD", "official", "0.0006952"),
        (PRO, True, "RMB", "official", "0.00474"),
        (MODELS[1], True, "USD", "official", "0.0001848"),
        (MODELS[2], False, "RMB", "official", "0.001232"),
        (FLASH, True, "RMB", "auto", "0"),
        (FLASH, False, "RMB", "disabled", "0"),
    ]

    def run_case(case):
        model, stream, currency, mode, total = case
        reply = invoke(
            "invoke_llm",
            model,
            currency,
            mode,
            prompt_messages=[{"role": "user", "content": "Hi"}],
            model_parameters={"thinking": False},
            stream=stream,
            tools=None,
            stop=None,
        )
        assert "".join(c["delta"]["message"]["content"] or "" for c in reply) == "OK"
        bills = [c["delta"]["usage"] for c in reply if c["delta"].get("usage")]
        assert len(bills) == 1 and bills[0]["total_tokens"] == 1100, bills
        assert Decimal(bills[0]["total_price"]) == Decimal(total), bills
        assert Decimal(bills[0]["prompt_price"]) + Decimal(bills[0]["completion_price"]) == Decimal(
            total
        )
        if total != "0":
            assert bills[0]["currency"] == currency

    for case in cases:
        run_case(case)
        print(*case)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(run_case, cases * 2))
    print("16 mixed-mode calls completed at concurrency 4.")


def run(directory: Path):
    os.environ["NO_PROXY"] = HOST
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
    url = f"http://{HOST}:{port}"
    with ThreadingHTTPServer((HOST, 0), Endpoint) as server, tempfile.TemporaryFile() as output:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        env = dict(
            os.environ, INSTALL_METHOD="serverless", SERVERLESS_HOST=HOST, SERVERLESS_PORT=str(port)
        )
        env.pop("PYTHONPATH", None)
        proc = subprocess.Popen(
            [sys.executable, "-B", "-u", "-m", "main"],
            cwd=directory,
            env=env,
            stdout=output,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            for _ in range(300):
                if proc.poll() is not None:
                    output.seek(0)
                    raise RuntimeError(output.read().decode(errors="replace")[-2000:])
                try:
                    if requests.get(url + "/health", timeout=1).ok:
                        break
                except requests.ConnectionError:
                    time.sleep(0.1)
            else:
                raise TimeoutError("SDK startup")
            exercise(url, f"http://{HOST}:{server.server_port}/v1")
        finally:
            if proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=10)
            server.shutdown()
        output.seek(0)
        logs = output.read()
        assert b"mock-key" not in logs
        records = []
        for line in logs.decode(errors="replace").splitlines():
            if line.startswith("{") and "deepseek_pricing " in line:
                message = json.loads(line)["data"]["message"]
                if message.startswith("deepseek_pricing {"):
                    records.append(json.loads(message.removeprefix("deepseek_pricing ")))
        assert Counter(r["status"] for r in records) == {
            "priced": 18,
            "custom_endpoint": 3,
            "disabled": 3,
        }, records
        assert all(
            r["hit"] == 800 and r["miss"] == 200 and r["window"] == "peak"
            for r in records
            if r["status"] == "priced"
        )
        print("SDK emitted 24 matching pricing records and did not log the synthetic credential.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    run(parser.parse_args().directory)
