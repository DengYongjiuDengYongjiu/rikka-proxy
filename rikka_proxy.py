#!/usr/bin/env python3
import os
import json
import time
from typing import Any, Dict, List

import requests
from flask import Flask, request, Response, stream_with_context

DEFAULT_UPSTREAM_BASE = "https://ai.td.ee/v1"
DEFAULT_UPSTREAM_KEY = "sk-a19fb68c02786a0035a23907d820ed0a59bef8182eabe78d3f3791035d474959"

UPSTREAM_BASE = (os.environ.get("UPSTREAM_BASE") or DEFAULT_UPSTREAM_BASE).rstrip("/")
UPSTREAM_KEY = (os.environ.get("UPSTREAM_KEY") or DEFAULT_UPSTREAM_KEY).strip()

app = Flask(__name__)

SSE_CHUNK_CHARS = 8
SSE_DELAY_MS = 15

def _print(*args):
    print(*args, flush=True)

def json_resp(data: Any, status: int = 200) -> Response:
    return Response(
        json.dumps(data, ensure_ascii=False),
        status=status,
        mimetype="application/json",
        headers={"Cache-Control": "no-store"},
    )

def _need_key():
    if not UPSTREAM_KEY:
        return json_resp({"error": {"message": "UPSTREAM_KEY not set", "type": "proxy_error"}}, status=500)
    return None

def _as_list_maybe(obj: Any) -> Any:
    # 修复 {"0":..., "1":..., "length":2} 伪数组
    if isinstance(obj, dict) and "length" in obj:
        try:
            n = int(obj["length"])
            return [obj[str(i)] for i in range(n) if str(i) in obj]
        except Exception:
            return obj
    return obj

def _normalize_messages(messages: Any) -> List[Dict[str, Any]]:
    messages = _as_list_maybe(messages)
    if not isinstance(messages, list):
        return []
    out: List[Dict[str, Any]] = []
    for m in messages:
        if not isinstance(m, dict):
            continue
        role = m.get("role", "user")
        content = _as_list_maybe(m.get("content", ""))
        out.append({"role": role, "content": content})
    return out

def _responses_extract_text(resp_json: Dict[str, Any]) -> str:
    text = resp_json.get("output_text")
    if text:
        return text
    try:
        return resp_json["output"][0]["content"][0]["text"]
    except Exception:
        return ""

def _responses_to_chat_completion(resp_json: Dict[str, Any], model: str) -> Dict[str, Any]:
    text = _responses_extract_text(resp_json)
    created = int(resp_json.get("created_at", 0) or int(time.time()))
    resp_id = resp_json.get("id", "resp_proxy")
    chat_id = resp_id if resp_id.startswith("chatcmpl") else f"chatcmpl_{resp_id}"
    return {
        "id": chat_id,
        "object": "chat.completion",
        "created": created,
        "model": model,
        "choices": [{
            "index": 0,
            "message": {"role": "assistant", "content": text},
            "finish_reason": "stop",
        }],
        "usage": resp_json.get("usage", {}),
    }

def _wants_sse(req_json: Dict[str, Any]) -> bool:
    v = req_json.get("stream", None)
    if v is None:
        return True
    if v is True:
        return True
    if isinstance(v, str) and v.lower() == "true":
        return True
    if v == 1:
        return True
    accept = (request.headers.get("Accept") or "").lower()
    return "text/event-stream" in accept

def _call_upstream_responses(payload: Dict[str, Any]) -> requests.Response:
    return requests.post(
        f"{UPSTREAM_BASE}/responses",
        headers={"Authorization": f"Bearer {UPSTREAM_KEY}", "Content-Type": "application/json"},
        json=payload,
        timeout=120,
    )

def _sse_event(data: Any) -> str:
    return "data: " + json.dumps(data, ensure_ascii=False) + "\n\n"

@app.before_request
def _log_req():
    _print(f"[proxy] {request.method} {request.path}")

@app.route("/healthz", methods=["GET"])
def healthz():
    return json_resp({"ok": True, "upstream_base": UPSTREAM_BASE, "has_key": bool(UPSTREAM_KEY)})

@app.route("/models", methods=["GET"])
@app.route("/v1/models", methods=["GET"])
def models():
    missing = _need_key()
    if missing:
        return missing
    r = requests.get(f"{UPSTREAM_BASE}/models", headers={"Authorization": f"Bearer {UPSTREAM_KEY}"}, timeout=60)
    return Response(r.content, status=r.status_code, mimetype=r.headers.get("content-type", "application/json"))

def _handle_chat(req_json: Dict[str, Any]) -> Response:
    missing = _need_key()
    if missing:
        return missing

    model = req_json.get("model") or "gpt-5.2"
    want_sse = _wants_sse(req_json)

    # RikkaHub 可能把聊天请求打到 "/"，body 仍是 messages 格式
    messages = _normalize_messages(req_json.get("messages", []))
    if not messages:
        # 兜底：把 prompt / input 当成用户输入
        prompt = req_json.get("prompt") or req_json.get("input") or "ping"
        messages = [{"role": "user", "content": prompt}]

    payload: Dict[str, Any] = {"model": model, "input": messages, "stream": False}
    for key in ["temperature","top_p","max_output_tokens","presence_penalty","frequency_penalty"]:
        if key in req_json:
            payload[key] = req_json[key]

    upstream = _call_upstream_responses(payload)
    if upstream.status_code >= 400:
        _print("[upstream-error]", upstream.status_code, upstream.text)
        return Response(upstream.content, status=upstream.status_code,
                        mimetype=upstream.headers.get("content-type", "application/json"))

    resp_json = upstream.json()
    text = _responses_extract_text(resp_json)

    if not want_sse:
        return json_resp(_responses_to_chat_completion(resp_json, model=model), status=200)

    created = int(time.time())
    resp_id = resp_json.get("id", "resp_proxy")
    chat_id = resp_id if resp_id.startswith("chatcmpl") else f"chatcmpl_{resp_id}"

    def gen():
        yield _sse_event({
            "id": chat_id,
            "object": "chat.completion.chunk",
            "created": created,
            "model": model,
            "choices": [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}],
        })
        # 分块推送，让客户端真正“流式显示”
        step = max(1, int(SSE_CHUNK_CHARS))
        for i in range(0, len(text), step):
            part = text[i:i+step]
            yield _sse_event({
                "id": chat_id,
                "object": "chat.completion.chunk",
                "created": created,
                "model": model,
                "choices": [{"index": 0, "delta": {"content": part}, "finish_reason": None}],
            })
            if SSE_DELAY_MS:
                time.sleep(SSE_DELAY_MS / 1000.0)
        yield _sse_event({
            "id": chat_id,
            "object": "chat.completion.chunk",
            "created": created,
            "model": model,
            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
        })
        yield "data: [DONE]\n\n"

    return Response(
        stream_with_context(gen()),
        status=200,
        mimetype="text/event-stream; charset=utf-8",
        headers={"Cache-Control": "no-store", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )

# 关键：RikkaHub 实际聊天打到这里
@app.route("/", methods=["POST"])
def root_post():
    req_json = request.get_json(force=True, silent=True) or {}
    return _handle_chat(req_json)

# 兼容有些客户端把 base + /v1 当成“路径”
@app.route("/v1", methods=["POST"])
@app.route("/v1/", methods=["POST"])
def v1_post():
    req_json = request.get_json(force=True, silent=True) or {}
    return _handle_chat(req_json)

# 标准 OpenAI 路径
@app.route("/v1/chat/completions", methods=["POST"])
@app.route("/chat/completions", methods=["POST"])
def chat_completions():
    req_json = request.get_json(force=True, silent=True) or {}
    return _handle_chat(req_json)

@app.errorhandler(404)
def not_found(_e):
    return json_resp({"error": "not_found", "path": request.path, "method": request.method}, status=404)

if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))
    app.run(host=host, port=port, threaded=True)
