"""FernLens 多协议 AI 接口配置与调用模块（基于程序目录 api.json）。

特性：
- 配置文件自动创建并持久化在程序目录 `api.json`（不再读写环境变量）；
- 支持无限个接口配置（providers），每个接口可勾选/添加多个模型；
- 统一适配 4 种主流接口格式：
  1. openai-chat       (POST {base}/chat/completions)
  2. openai-responses  (POST {base}/responses)
  3. anthropic         (POST {base}/v1/messages)
  4. gemini            (POST {base}/models/{model}:generateContent)
"""
from __future__ import annotations

import base64
import json
import os
import re
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any

FORMAT_OPENAI_CHAT = "openai-chat"
FORMAT_OPENAI_RESPONSES = "openai-responses"
FORMAT_ANTHROPIC = "anthropic"
FORMAT_GEMINI = "gemini"

SUPPORTED_FORMATS = (
    FORMAT_OPENAI_CHAT,
    FORMAT_OPENAI_RESPONSES,
    FORMAT_ANTHROPIC,
    FORMAT_GEMINI,
)

_FORMAT_ALIASES = {
    "openai": FORMAT_OPENAI_CHAT,
    "openai_chat": FORMAT_OPENAI_CHAT,
    "openai-chat": FORMAT_OPENAI_CHAT,
    "chat": FORMAT_OPENAI_CHAT,
    "openai_responses": FORMAT_OPENAI_RESPONSES,
    "openai-responses": FORMAT_OPENAI_RESPONSES,
    "responses": FORMAT_OPENAI_RESPONSES,
    "anthropic": FORMAT_ANTHROPIC,
    "claude": FORMAT_ANTHROPIC,
    "gemini": FORMAT_GEMINI,
    "google": FORMAT_GEMINI,
}

_DEFAULT_NAMES = {
    FORMAT_OPENAI_CHAT: "OpenAI Chat",
    FORMAT_OPENAI_RESPONSES: "OpenAI Responses",
    FORMAT_ANTHROPIC: "Anthropic Claude",
    FORMAT_GEMINI: "Google Gemini",
}

DEFAULT_STRENGTH = 0.6
_IO_LOCK = threading.Lock()


def config_path() -> str:
    """返回 api.json 路径：打包版位于 exe 同级目录，源码运行位于项目根目录。"""
    if getattr(sys, "frozen", False):
        base_dir = os.path.dirname(os.path.abspath(sys.executable))
    else:
        base_dir = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base_dir, "api.json")


def normalize_format(fmt: Any) -> str:
    s = str(fmt or "").strip().lower()
    return _FORMAT_ALIASES.get(s, FORMAT_OPENAI_CHAT)


def default_config() -> dict:
    return {
        "version": 2,
        "active_llm": {"provider_id": "", "model": ""},
        "active_image": {"provider_id": "", "model": ""},
        "strength": DEFAULT_STRENGTH,
        "intent": "",
        "providers": [],
    }


def _dedupe_str_list(items: Any) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    if not isinstance(items, (list, tuple)):
        return out
    for item in items:
        s = str(item or "").strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def _clamp_strength(val: Any) -> float:
    try:
        n = float(val)
    except (TypeError, ValueError):
        return DEFAULT_STRENGTH
    if not (n == n):  # NaN
        return DEFAULT_STRENGTH
    return round(max(0.2, min(1.0, n)), 4)


def normalize_provider(raw: Any, fallback_idx: int = 1) -> dict | None:
    if not isinstance(raw, dict):
        return None
    fmt = normalize_format(raw.get("format"))
    pid = str(raw.get("id") or "").strip() or f"prov_{uuid.uuid4().hex[:8]}"
    name = str(raw.get("name") or "").strip() or f"{_DEFAULT_NAMES[fmt]} #{fallback_idx}"
    base_url = str(raw.get("base_url") or raw.get("baseUrl") or "").strip().rstrip("/")
    api_key = str(raw.get("api_key") or raw.get("apiKey") or "").strip()
    models = _dedupe_str_list(raw.get("models"))
    # 兼容单字段 model 写法
    single_model = str(raw.get("model") or "").strip()
    if single_model and single_model not in models:
        models.insert(0, single_model)
    available_models = _dedupe_str_list(
        raw.get("available_models") or raw.get("availableModels")
    )
    enabled = bool(raw.get("enabled", True))
    return {
        "id": pid,
        "name": name,
        "format": fmt,
        "base_url": base_url,
        "api_key": api_key,
        "models": models,
        "available_models": available_models,
        "enabled": enabled,
    }


def _normalize_ref(raw: Any, valid_ids: set[str]) -> dict:
    if not isinstance(raw, dict):
        return {"provider_id": "", "model": ""}
    pid = str(raw.get("provider_id") or raw.get("providerId") or "").strip()
    model = str(raw.get("model") or "").strip()
    if pid and pid not in valid_ids:
        return {"provider_id": "", "model": ""}
    return {"provider_id": pid, "model": model}


def normalize_config(raw: Any) -> dict:
    cfg = default_config()
    if not isinstance(raw, dict):
        return cfg

    raw_providers = raw.get("providers")
    providers: list[dict] = []
    seen_ids: set[str] = set()
    if isinstance(raw_providers, list):
        for i, item in enumerate(raw_providers, start=1):
            p = normalize_provider(item, i)
            if p is None:
                continue
            if p["id"] in seen_ids:
                p["id"] = f"{p['id']}_{uuid.uuid4().hex[:4]}"
            seen_ids.add(p["id"])
            providers.append(p)

    cfg["providers"] = providers
    cfg["active_llm"] = _normalize_ref(
        raw.get("active_llm") or raw.get("activeLlm"), seen_ids
    )
    cfg["active_image"] = _normalize_ref(
        raw.get("active_image") or raw.get("activeImage"), seen_ids
    )
    cfg["strength"] = _clamp_strength(raw.get("strength", DEFAULT_STRENGTH))
    cfg["intent"] = str(raw.get("intent") or "").strip()[:600]
    return cfg


def _write_json_atomic(path: str, data: dict) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = f"{path}.{uuid.uuid4().hex[:6]}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


def ensure_config_file(path: str | None = None) -> dict:
    """确保 api.json 存在；不存在则创建默认配置文件。"""
    target = path or config_path()
    with _IO_LOCK:
        if not os.path.isfile(target):
            cfg = default_config()
            _write_json_atomic(target, cfg)
            return cfg
        try:
            with open(target, "r", encoding="utf-8") as f:
                raw = json.load(f)
        except Exception:
            cfg = default_config()
            _write_json_atomic(target, cfg)
            return cfg
        return normalize_config(raw)


def load_config(path: str | None = None) -> dict:
    return ensure_config_file(path)


def save_config(data: dict, path: str | None = None) -> dict:
    target = path or config_path()
    cfg = normalize_config(data)
    with _IO_LOCK:
        _write_json_atomic(target, cfg)
    return cfg


def _provider_ready(p: dict) -> bool:
    return bool(p.get("enabled", True) and p.get("base_url") and p.get("api_key"))


def resolve_endpoint(
    cfg_override: dict | None = None,
    role: str = "llm",
    path: str | None = None,
) -> dict | None:
    """解析最终用于请求的接口与模型信息。

    返回 dict: {provider_id, name, format, base_url, api_key, model}，未配置返回 None。
    支持：
    1) cfg_override 含完整 {base_url, api_key, model, [format]}（直连覆盖/测试）；
    2) cfg_override 含 {provider_id, [model]}（按 api.json 指定接口与模型）；
    3) 否则从 api.json 读取 active_llm / active_image，若 active_llm 未指定则回退首个可用接口。
    """
    if isinstance(cfg_override, dict):
        base = str(cfg_override.get("base_url") or cfg_override.get("baseUrl") or "").strip().rstrip("/")
        key = str(cfg_override.get("api_key") or cfg_override.get("apiKey") or "").strip()
        model = str(cfg_override.get("model") or "").strip()
        fmt_raw = cfg_override.get("format")
        if base and key and model:
            return {
                "provider_id": str(cfg_override.get("provider_id") or cfg_override.get("providerId") or ""),
                "name": str(cfg_override.get("name") or ""),
                "format": normalize_format(fmt_raw),
                "base_url": base,
                "api_key": key,
                "model": model,
            }

    file_cfg = load_config(path)
    providers = {p["id"]: p for p in file_cfg["providers"]}

    ref_pid = ""
    ref_model = ""
    if isinstance(cfg_override, dict):
        ref_pid = str(cfg_override.get("provider_id") or cfg_override.get("providerId") or "").strip()
        ref_model = str(cfg_override.get("model") or "").strip()

    if not ref_pid:
        active_key = "active_image" if role == "image" else "active_llm"
        ref = file_cfg.get(active_key) or {}
        ref_pid = str(ref.get("provider_id") or "")
        if not ref_model:
            ref_model = str(ref.get("model") or "")

    if ref_pid and ref_pid in providers:
        p = providers[ref_pid]
        chosen_model = ref_model or (p["models"][0] if p["models"] else "")
        if _provider_ready(p) and chosen_model:
            return {
                "provider_id": p["id"],
                "name": p["name"],
                "format": p["format"],
                "base_url": p["base_url"],
                "api_key": p["api_key"],
                "model": chosen_model,
            }

    if role == "llm" and not ref_pid:
        for p in file_cfg["providers"]:
            if _provider_ready(p) and p["models"]:
                return {
                    "provider_id": p["id"],
                    "name": p["name"],
                    "format": p["format"],
                    "base_url": p["base_url"],
                    "api_key": p["api_key"],
                    "model": p["models"][0],
                }
    return None


def list_candidates(path: str | None = None) -> list[dict]:
    """返回 api.json 中所有已就绪的 (provider, model) 组合。"""
    file_cfg = load_config(path)
    out: list[dict] = []
    for p in file_cfg["providers"]:
        if not _provider_ready(p):
            continue
        for m in p["models"]:
            out.append({
                "provider_id": p["id"],
                "name": p["name"],
                "format": p["format"],
                "base_url": p["base_url"],
                "api_key": p["api_key"],
                "model": m,
            })
    return out


# ======================================================================
# URL 规范化与 HTTP 工具
# ======================================================================

def _openai_base(base_url: str) -> str:
    b = base_url.strip().rstrip("/")
    for suffix in ("/chat/completions", "/responses", "/images/edits", "/models"):
        if b.endswith(suffix):
            b = b[: -len(suffix)].rstrip("/")
    parsed = urllib.parse.urlparse(b)
    if not parsed.path or parsed.path == "/":
        return b + "/v1"
    return b


def _anthropic_base(base_url: str) -> str:
    b = base_url.strip().rstrip("/")
    for suffix in ("/messages", "/models"):
        if b.endswith(suffix):
            b = b[: -len(suffix)].rstrip("/")
    if not b.endswith("/v1"):
        parsed = urllib.parse.urlparse(b)
        if not parsed.path or parsed.path == "/" or not parsed.path.rstrip("/").endswith("/v1"):
            b = b + "/v1"
    return b


def _gemini_base(base_url: str) -> str:
    b = base_url.strip().rstrip("/")
    if b.endswith(":generateContent"):
        b = b.rsplit("/models/", 1)[0].rstrip("/")
    elif b.endswith("/models"):
        b = b[: -len("/models")].rstrip("/")
    parsed = urllib.parse.urlparse(b)
    if not parsed.path or parsed.path == "/":
        return b + "/v1beta"
    return b


def _clean_gemini_model(model: str) -> str:
    m = model.strip()
    return m[7:] if m.startswith("models/") else m


def _extract_http_error(exc: Exception) -> str:
    if hasattr(exc, "read"):
        try:
            raw = exc.read()
            text = raw.decode("utf-8", errors="replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
            try:
                body = json.loads(text)
            except Exception:
                return f"{exc}：{text[:300]}" if text.strip() else str(exc)
            if isinstance(body, list) and body:
                body = body[0]
            if isinstance(body, dict):
                err = body.get("error")
                if isinstance(err, dict) and err.get("message"):
                    return f"{exc}：{err['message']}"
                for k in ("detail", "message"):
                    if isinstance(body.get(k), str) and body[k]:
                        return f"{exc}：{body[k]}"
            return f"{exc}：{text[:300]}"
        except Exception:
            pass
    return str(exc)


def _http_json(
    url: str,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    payload: dict | None = None,
    timeout: int = 90,
) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req_headers = dict(headers or {})
    if payload is not None and "Content-Type" not in req_headers:
        req_headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=req_headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw.strip() else {}
    except Exception as exc:
        raise RuntimeError(_extract_http_error(exc)) from exc


# ======================================================================
# 1. 拉取模型列表（按接口格式分发）
# ======================================================================

def fetch_models(
    fmt: str,
    base_url: str,
    api_key: str,
    timeout: int = 12,
) -> list[str]:
    """根据接口格式获取可用模型列表。"""
    norm_fmt = normalize_format(fmt)
    key = api_key.strip()
    base = base_url.strip().rstrip("/")
    if not (base and key):
        raise ValueError("请填写 URL 与 API Key")

    if norm_fmt in (FORMAT_OPENAI_CHAT, FORMAT_OPENAI_RESPONSES):
        url = _openai_base(base) + "/models"
        data = _http_json(url, "GET", {"Authorization": f"Bearer {key}"}, timeout=timeout)
        ids = [str(m.get("id", "")).strip() for m in (data.get("data") or []) if isinstance(m, dict) and m.get("id")]
        return _dedupe_str_list(ids)

    if norm_fmt == FORMAT_ANTHROPIC:
        url = _anthropic_base(base) + "/models"
        headers = {
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
        }
        data = _http_json(url, "GET", headers, timeout=timeout)
        ids = [str(m.get("id", "")).strip() for m in (data.get("data") or []) if isinstance(m, dict) and m.get("id")]
        return _dedupe_str_list(ids)

    if norm_fmt == FORMAT_GEMINI:
        url = _gemini_base(base) + "/models"
        data = _http_json(url, "GET", {"x-goog-api-key": key}, timeout=timeout)
        ids: list[str] = []
        for m in (data.get("models") or []):
            if not isinstance(m, dict):
                continue
            name = str(m.get("name") or "").strip()
            if name:
                ids.append(_clean_gemini_model(name))
        return _dedupe_str_list(ids)

    raise ValueError(f"不支持的接口格式：{fmt}")


# ======================================================================
# 2. 多模态消息适配 & 对话调用（4 种协议统一入口）
# ======================================================================

_DATA_URL_RE = re.compile(r"^data:([^;,]+);base64,(.+)$", re.S)


def _parse_data_url(url: str) -> tuple[str, str] | None:
    m = _DATA_URL_RE.match(url.strip())
    if not m:
        return None
    return m.group(1).strip(), m.group(2).strip()


def _normalize_parts(content: Any) -> list[dict]:
    if isinstance(content, str):
        return [{"type": "text", "text": content}] if content else []
    if isinstance(content, list):
        parts: list[dict] = []
        for item in content:
            if not isinstance(item, dict):
                continue
            ptype = item.get("type")
            if ptype in ("text", "input_text", "output_text") and "text" in item:
                parts.append({"type": "text", "text": str(item["text"])})
            elif ptype == "image_url":
                iu = item.get("image_url")
                url = iu.get("url", "") if isinstance(iu, dict) else str(iu or "")
                if url:
                    parts.append({"type": "image_url", "url": str(url)})
            elif ptype == "input_image" and item.get("image_url"):
                parts.append({"type": "image_url", "url": str(item["image_url"])})
        return parts
    return []


def _split_system_and_turns(messages: list[dict]) -> tuple[str, list[dict]]:
    sys_texts: list[str] = []
    turns: list[dict] = []
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        role = str(msg.get("role") or "user").strip().lower()
        parts = _normalize_parts(msg.get("content"))
        if role == "system":
            for p in parts:
                if p["type"] == "text" and p["text"].strip():
                    sys_texts.append(p["text"])
        else:
            turns.append({"role": "assistant" if role == "assistant" else "user", "parts": parts})
    return "\n\n".join(sys_texts).strip(), turns


def _chat_openai_chat(
    ep: dict,
    messages: list[dict],
    timeout: int,
    max_tokens: int,
    temperature: float,
) -> str:
    url = _openai_base(ep["base_url"]) + "/chat/completions"
    body: dict[str, Any] = {
        "model": ep["model"],
        "messages": messages,
        "temperature": temperature,
        "stream": False,
    }
    if max_tokens > 0:
        body["max_tokens"] = max_tokens
    data = _http_json(
        url, "POST",
        {"Authorization": f"Bearer {ep['api_key']}", "Content-Type": "application/json"},
        body, timeout=timeout,
    )
    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError("OpenAI Chat 未返回 choices")
    content = choices[0].get("message", {}).get("content")
    if isinstance(content, list):
        return "".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
    return str(content or "")


def _chat_openai_responses(
    ep: dict,
    messages: list[dict],
    timeout: int,
    max_tokens: int,
    temperature: float,
) -> str:
    url = _openai_base(ep["base_url"]) + "/responses"
    instructions, turns = _split_system_and_turns(messages)
    input_items: list[dict] = []
    for t in turns:
        role = t["role"]
        c_list: list[dict] = []
        for p in t["parts"]:
            if p["type"] == "text":
                c_list.append({
                    "type": "output_text" if role == "assistant" else "input_text",
                    "text": p["text"],
                })
            elif p["type"] == "image_url" and role != "assistant":
                c_list.append({"type": "input_image", "image_url": p["url"]})
        if c_list:
            input_items.append({"role": role, "content": c_list})

    body: dict[str, Any] = {
        "model": ep["model"],
        "input": input_items,
        "temperature": temperature,
        "stream": False,
    }
    if instructions:
        body["instructions"] = instructions
    if max_tokens > 0:
        body["max_output_tokens"] = max_tokens

    headers = {"Authorization": f"Bearer {ep['api_key']}", "Content-Type": "application/json"}
    try:
        data = _http_json(url, "POST", headers, body, timeout=timeout)
    except RuntimeError as exc:
        # 推理模型（如 o3 / gpt-5）可能不支持 temperature 参数，降级重试一次
        if "temperature" in str(exc).lower():
            body.pop("temperature", None)
            data = _http_json(url, "POST", headers, body, timeout=timeout)
        else:
            raise

    if isinstance(data.get("output_text"), str) and data["output_text"].strip():
        return data["output_text"]

    chunks: list[str] = []
    for item in (data.get("output") or []):
        if not isinstance(item, dict):
            continue
        if item.get("type") == "output_text" and isinstance(item.get("text"), str):
            chunks.append(item["text"])
            continue
        for c in (item.get("content") or []):
            if isinstance(c, dict) and c.get("type") in ("output_text", "text") and c.get("text"):
                chunks.append(str(c["text"]))
    return "".join(chunks)


def _chat_anthropic(
    ep: dict,
    messages: list[dict],
    timeout: int,
    max_tokens: int,
    temperature: float,
) -> str:
    url = _anthropic_base(ep["base_url"]) + "/messages"
    system_prompt, turns = _split_system_and_turns(messages)
    anth_msgs: list[dict] = []
    for t in turns:
        blocks: list[dict] = []
        for p in t["parts"]:
            if p["type"] == "text":
                blocks.append({"type": "text", "text": p["text"]})
            elif p["type"] == "image_url":
                parsed = _parse_data_url(p["url"])
                if parsed:
                    mime, b64 = parsed
                    blocks.append({
                        "type": "image",
                        "source": {"type": "base64", "media_type": mime, "data": b64},
                    })
                else:
                    blocks.append({
                        "type": "image",
                        "source": {"type": "url", "url": p["url"]},
                    })
        if blocks:
            anth_msgs.append({"role": t["role"], "content": blocks})

    body: dict[str, Any] = {
        "model": ep["model"],
        "max_tokens": max_tokens if max_tokens > 0 else 2048,
        "temperature": temperature,
        "messages": anth_msgs,
    }
    if system_prompt:
        body["system"] = system_prompt

    headers = {
        "x-api-key": ep["api_key"],
        "anthropic-version": "2023-06-01",
        "Content-Type": "application/json",
    }
    data = _http_json(url, "POST", headers, body, timeout=timeout)
    chunks = [
        str(block.get("text", ""))
        for block in (data.get("content") or [])
        if isinstance(block, dict) and block.get("type") == "text"
    ]
    return "".join(chunks)


def _chat_gemini(
    ep: dict,
    messages: list[dict],
    timeout: int,
    max_tokens: int,
    temperature: float,
) -> str:
    model_id = _clean_gemini_model(ep["model"])
    url = f"{_gemini_base(ep['base_url'])}/models/{urllib.parse.quote(model_id, safe='')}:generateContent"
    system_prompt, turns = _split_system_and_turns(messages)

    contents: list[dict] = []
    for t in turns:
        g_role = "model" if t["role"] == "assistant" else "user"
        parts: list[dict] = []
        for p in t["parts"]:
            if p["type"] == "text":
                parts.append({"text": p["text"]})
            elif p["type"] == "image_url":
                parsed = _parse_data_url(p["url"])
                if parsed:
                    mime, b64 = parsed
                    parts.append({"inlineData": {"mimeType": mime, "data": b64}})
        if parts:
            contents.append({"role": g_role, "parts": parts})

    gen_cfg: dict[str, Any] = {"temperature": temperature}
    if max_tokens > 0:
        gen_cfg["maxOutputTokens"] = max_tokens

    body: dict[str, Any] = {
        "contents": contents,
        "generationConfig": gen_cfg,
    }
    if system_prompt:
        body["systemInstruction"] = {"parts": [{"text": system_prompt}]}

    data = _http_json(
        url, "POST",
        {"x-goog-api-key": ep["api_key"], "Content-Type": "application/json"},
        body, timeout=timeout,
    )
    candidates = data.get("candidates") or []
    if not candidates:
        fb = data.get("promptFeedback")
        raise RuntimeError(f"Gemini 未返回候选内容：{fb}" if fb else "Gemini 未返回候选内容")
    parts_out = candidates[0].get("content", {}).get("parts") or []
    chunks = [
        str(p.get("text", ""))
        for p in parts_out
        if isinstance(p, dict) and isinstance(p.get("text"), str) and not p.get("thought")
    ]
    return "".join(chunks)


def chat_completion(
    ep: dict,
    messages: list[dict],
    timeout: int = 90,
    max_tokens: int = 2048,
    temperature: float = 0.3,
) -> str:
    """统一多协议对话调用入口。"""
    fmt = normalize_format(ep.get("format"))
    if fmt == FORMAT_OPENAI_CHAT:
        return _chat_openai_chat(ep, messages, timeout, max_tokens, temperature)
    if fmt == FORMAT_OPENAI_RESPONSES:
        return _chat_openai_responses(ep, messages, timeout, max_tokens, temperature)
    if fmt == FORMAT_ANTHROPIC:
        return _chat_anthropic(ep, messages, timeout, max_tokens, temperature)
    if fmt == FORMAT_GEMINI:
        return _chat_gemini(ep, messages, timeout, max_tokens, temperature)
    raise ValueError(f"不支持的接口格式：{fmt}")


# ======================================================================
# 3. 图像编辑 / 图生图（OpenAI /images/edits + Gemini generateContent）
# ======================================================================

def _encode_multipart(fields: list[tuple[str, str]], files: list[tuple[str, str, str, bytes]]) -> tuple[bytes, str]:
    boundary = f"----FernLensBoundary{uuid.uuid4().hex}"
    chunks: list[bytes] = []
    for name, value in fields:
        chunks.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
            f"{value}\r\n".encode("utf-8")
        )
    for name, filename, mime, data in files:
        chunks.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
            f"Content-Type: {mime}\r\n\r\n".encode("utf-8")
        )
        chunks.append(data)
        chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def _openai_image_edit(
    ep: dict,
    prompt: str,
    image_bytes: bytes,
    mime_type: str,
    size: str = "",
    timeout: int = 120,
) -> tuple[bytes, str]:
    url = _openai_base(ep["base_url"]) + "/images/edits"
    ext = "jpg" if "jpeg" in mime_type else "png"

    def _attempt(with_response_format: bool) -> dict:
        fields = [
            ("model", ep["model"]),
            ("prompt", prompt),
            ("n", "1"),
        ]
        if size:
            fields.append(("size", size))
        if with_response_format:
            fields.append(("response_format", "b64_json"))
        body, ctype = _encode_multipart(fields, [("image", f"source.{ext}", mime_type, image_bytes)])
        req = urllib.request.Request(
            url, data=body, method="POST",
            headers={"Authorization": f"Bearer {ep['api_key']}", "Content-Type": ctype},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))

    try:
        raw = _attempt(True)
    except urllib.error.HTTPError as exc:
        if exc.code in (400, 422):
            try:
                raw = _attempt(False)
            except Exception as exc2:
                raise RuntimeError(_extract_http_error(exc2)) from exc2
        else:
            raise RuntimeError(_extract_http_error(exc)) from exc
    except Exception as exc:
        raise RuntimeError(_extract_http_error(exc)) from exc

    items = raw.get("data") or []
    if not items:
        raise RuntimeError("生图接口没有返回图像")
    item = items[0]
    if isinstance(item.get("b64_json"), str) and item["b64_json"]:
        b64 = item["b64_json"].split(",")[-1]
        return base64.b64decode(b64), "image/png"
    if isinstance(item.get("url"), str) and item["url"]:
        with urllib.request.urlopen(item["url"], timeout=timeout) as resp:
            ctype = resp.headers.get("Content-Type", "image/png").split(";")[0].strip() or "image/png"
            return resp.read(), ctype
    raise RuntimeError("生图接口返回格式不支持（缺少 b64_json / url）")


def _gemini_image_edit(
    ep: dict,
    prompt: str,
    image_bytes: bytes,
    mime_type: str,
    timeout: int = 120,
) -> tuple[bytes, str]:
    model_id = _clean_gemini_model(ep["model"])
    url = f"{_gemini_base(ep['base_url'])}/models/{urllib.parse.quote(model_id, safe='')}:generateContent"
    b64 = base64.b64encode(image_bytes).decode("ascii")
    body = {
        "contents": [{
            "role": "user",
            "parts": [
                {"inlineData": {"mimeType": mime_type, "data": b64}},
                {"text": prompt},
            ],
        }],
        "generationConfig": {"responseModalities": ["IMAGE", "TEXT"]},
    }
    headers = {"x-goog-api-key": ep["api_key"], "Content-Type": "application/json"}
    try:
        data = _http_json(url, "POST", headers, body, timeout=timeout)
    except RuntimeError as exc:
        if "responseModalities" in str(exc) or "modalities" in str(exc).lower():
            body.pop("generationConfig", None)
            data = _http_json(url, "POST", headers, body, timeout=timeout)
        else:
            raise

    for cand in (data.get("candidates") or []):
        for part in (cand.get("content", {}).get("parts") or []):
            if not isinstance(part, dict):
                continue
            inline = part.get("inlineData") or part.get("inline_data")
            if isinstance(inline, dict) and inline.get("data"):
                out_mime = str(inline.get("mimeType") or inline.get("mime_type") or "image/png")
                return base64.b64decode(inline["data"]), out_mime
    raise RuntimeError("Gemini 生图接口没有返回图像数据")


def image_edit(
    ep: dict,
    prompt: str,
    image_bytes: bytes,
    mime_type: str = "image/jpeg",
    size: str = "",
    timeout: int = 120,
) -> tuple[bytes, str]:
    """统一图生图/图像编辑调用，返回 (image_bytes, mime_type)。"""
    fmt = normalize_format(ep.get("format"))
    if fmt in (FORMAT_OPENAI_CHAT, FORMAT_OPENAI_RESPONSES):
        return _openai_image_edit(ep, prompt, image_bytes, mime_type, size=size, timeout=timeout)
    if fmt == FORMAT_GEMINI:
        return _gemini_image_edit(ep, prompt, image_bytes, mime_type, timeout=timeout)
    if fmt == FORMAT_ANTHROPIC:
        raise RuntimeError("Anthropic 接口暂不支持图生图，请在「AI 接口管理」中选择 OpenAI 或 Gemini 图像模型")
    raise ValueError(f"不支持的接口格式：{fmt}")
