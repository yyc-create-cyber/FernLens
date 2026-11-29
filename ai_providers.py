"""FernLens 多协议 AI 接口配置与调用模块（基于程序目录 api.json）。

特性：
- 配置文件自动创建并持久化在程序目录 `api.json`（不再读写环境变量）；
- 支持无限个接口配置（providers），区分语言模型（llm）与生图模型（image），每个接口可勾选/添加多个模型并独立配置模型参数；
- 统一适配多种主流接口格式：
  1. openai-chat       (POST {base}/chat/completions)
  2. openai-responses  (POST {base}/responses)
  3. anthropic         (POST {base}/v1/messages)
  4. gemini            (POST {base}/models/{model}:generateContent)
  5. openai-image      (POST {base}/images/edits)
  6. volcengine-image  (POST {base}/images/generations — 字节跳动火山方舟 SeedEdit / Seedream)
  7. dashscope-image   (POST {base}/services/aigc/... — 阿里云百炼 通义千问 / 通义万相)
"""
from __future__ import annotations

import base64
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any

FORMAT_OPENAI_CHAT = "openai-chat"
FORMAT_OPENAI_RESPONSES = "openai-responses"
FORMAT_ANTHROPIC = "anthropic"
FORMAT_GEMINI = "gemini"
FORMAT_OPENAI_IMAGE = "openai-image"
FORMAT_VOLCENGINE_IMAGE = "volcengine-image"
FORMAT_DASHSCOPE_IMAGE = "dashscope-image"

SUPPORTED_FORMATS = (
    FORMAT_OPENAI_CHAT,
    FORMAT_OPENAI_RESPONSES,
    FORMAT_ANTHROPIC,
    FORMAT_GEMINI,
    FORMAT_OPENAI_IMAGE,
    FORMAT_VOLCENGINE_IMAGE,
    FORMAT_DASHSCOPE_IMAGE,
)

KIND_LLM = "llm"
KIND_IMAGE = "image"
KIND_BOTH = "both"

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
    "openai-image": FORMAT_OPENAI_IMAGE,
    "openai_image": FORMAT_OPENAI_IMAGE,
    "images": FORMAT_OPENAI_IMAGE,
    "dalle": FORMAT_OPENAI_IMAGE,
    "volcengine-image": FORMAT_VOLCENGINE_IMAGE,
    "volcengine_image": FORMAT_VOLCENGINE_IMAGE,
    "volcengine": FORMAT_VOLCENGINE_IMAGE,
    "bytedance": FORMAT_VOLCENGINE_IMAGE,
    "ark": FORMAT_VOLCENGINE_IMAGE,
    "seedream": FORMAT_VOLCENGINE_IMAGE,
    "seededit": FORMAT_VOLCENGINE_IMAGE,
    "dashscope-image": FORMAT_DASHSCOPE_IMAGE,
    "dashscope_image": FORMAT_DASHSCOPE_IMAGE,
    "dashscope": FORMAT_DASHSCOPE_IMAGE,
    "qwen-image": FORMAT_DASHSCOPE_IMAGE,
    "wanx": FORMAT_DASHSCOPE_IMAGE,
}

_DEFAULT_NAMES = {
    FORMAT_OPENAI_CHAT: "OpenAI Chat",
    FORMAT_OPENAI_RESPONSES: "OpenAI Responses",
    FORMAT_ANTHROPIC: "Anthropic Claude",
    FORMAT_GEMINI: "Google Gemini",
    FORMAT_OPENAI_IMAGE: "OpenAI Images",
    FORMAT_VOLCENGINE_IMAGE: "字节跳动 · 火山方舟",
    FORMAT_DASHSCOPE_IMAGE: "通义千问 · 百炼生图",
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


def normalize_kind(kind: Any) -> str:
    s = str(kind or "").strip().lower()
    if s in ("llm", "chat", "text", "language"):
        return KIND_LLM
    if s in ("image", "img", "image-gen", "image_gen"):
        return KIND_IMAGE
    return KIND_BOTH


THINKING_EFFORTS = ("", "off", "low", "medium", "high", "max")
_THINKING_EFFORT_ALIASES = {
    "auto": "",
    "default": "",
    "none": "off",
    "disabled": "off",
    "off": "off",
    "minimal": "low",
    "low": "low",
    "medium": "medium",
    "mid": "medium",
    "high": "high",
    "max": "max",
    "xhigh": "max",
}
_THINKING_DEFAULT_BUDGETS = {
    "low": 1024,
    "medium": 4096,
    "high": 10240,
    "max": 24576,
}


def normalize_thinking_effort(val: Any) -> str:
    s = str(val or "").strip().lower()
    return _THINKING_EFFORT_ALIASES.get(s, "")


def normalize_settings(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    # LLM settings
    temp = raw.get("temperature")
    if temp is not None and temp != "":
        try:
            v = float(temp)
            if v == v:
                out["temperature"] = round(max(0.0, min(2.0, v)), 3)
        except (TypeError, ValueError):
            pass
    max_tok = raw.get("max_tokens") if raw.get("max_tokens") is not None else raw.get("maxTokens")
    if max_tok is not None and max_tok != "":
        try:
            v = int(float(max_tok))
            if v > 0:
                out["max_tokens"] = max(64, min(128000, v))
        except (TypeError, ValueError):
            pass
    top_p = raw.get("top_p") if raw.get("top_p") is not None else raw.get("topP")
    if top_p is not None and top_p != "":
        try:
            v = float(top_p)
            if v == v:
                out["top_p"] = round(max(0.0, min(1.0, v)), 3)
        except (TypeError, ValueError):
            pass
    timeout = raw.get("timeout")
    if timeout is not None and timeout != "":
        try:
            v = int(float(timeout))
            if v > 0:
                out["timeout"] = max(10, min(600, v))
        except (TypeError, ValueError):
            pass
    thinking_effort = normalize_thinking_effort(
        raw.get("thinking_effort") if raw.get("thinking_effort") is not None else raw.get("thinkingEffort")
    )
    if thinking_effort:
        out["thinking_effort"] = thinking_effort
    thinking_budget = (
        raw.get("thinking_budget") if raw.get("thinking_budget") is not None else raw.get("thinkingBudget")
    )
    if thinking_budget is not None and thinking_budget != "":
        try:
            v = int(float(thinking_budget))
            if v >= 0:
                out["thinking_budget"] = max(0, min(65536, v))
        except (TypeError, ValueError):
            pass
    sys_prompt = str(raw.get("system_prompt") or raw.get("systemPrompt") or "").strip()[:1000]
    if sys_prompt:
        out["system_prompt"] = sys_prompt
    # Image settings
    size = str(raw.get("size") or "").strip()[:40]
    if size:
        out["size"] = size
    quality = str(raw.get("quality") or "").strip()[:32]
    if quality:
        out["quality"] = quality
    aspect_ratio = str(raw.get("aspect_ratio") or raw.get("aspectRatio") or "").strip()[:20]
    if aspect_ratio:
        out["aspect_ratio"] = aspect_ratio
    output_format = str(raw.get("output_format") or raw.get("outputFormat") or "").strip().lower()[:16]
    if output_format in ("png", "jpeg", "jpg", "webp"):
        out["output_format"] = "jpeg" if output_format == "jpg" else output_format
    return out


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
    kind = normalize_kind(raw.get("kind"))
    preset = str(raw.get("preset") or "").strip()[:64]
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
    settings = normalize_settings(raw.get("settings"))
    return {
        "id": pid,
        "name": name,
        "kind": kind,
        "preset": preset,
        "format": fmt,
        "base_url": base_url,
        "api_key": api_key,
        "models": models,
        "available_models": available_models,
        "enabled": enabled,
        "settings": settings,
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


def _provider_to_endpoint(p: dict, model: str) -> dict:
    return {
        "provider_id": p["id"],
        "name": p["name"],
        "kind": p.get("kind", KIND_BOTH),
        "preset": p.get("preset", ""),
        "format": p["format"],
        "base_url": p["base_url"],
        "api_key": p["api_key"],
        "model": model,
        "settings": dict(p.get("settings") or {}),
    }


def resolve_endpoint(
    cfg_override: dict | None = None,
    role: str = "llm",
    path: str | None = None,
) -> dict | None:
    """解析最终用于请求的接口与模型信息。

    返回 dict: {provider_id, name, kind, preset, format, base_url, api_key, model, settings}，未配置返回 None。
    支持：
    1) cfg_override 含完整 {base_url, api_key, model, [format]}（直连覆盖/测试）；
    2) cfg_override 含 {provider_id, [model]}（按 api.json 指定接口与模型）；
    3) 否则从 api.json 读取 active_llm / active_image，若未指定则按角色回退首个可用接口。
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
                "kind": normalize_kind(cfg_override.get("kind")),
                "preset": str(cfg_override.get("preset") or ""),
                "format": normalize_format(fmt_raw),
                "base_url": base,
                "api_key": key,
                "model": model,
                "settings": normalize_settings(cfg_override.get("settings")),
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
            return _provider_to_endpoint(p, chosen_model)

    if role == "llm" and not ref_pid:
        for p in file_cfg["providers"]:
            if p.get("kind", KIND_BOTH) in (KIND_LLM, KIND_BOTH) and _provider_ready(p) and p["models"]:
                return _provider_to_endpoint(p, p["models"][0])
    elif role == "image" and not ref_pid:
        for p in file_cfg["providers"]:
            if p.get("kind") == KIND_IMAGE and _provider_ready(p) and p["models"]:
                return _provider_to_endpoint(p, p["models"][0])
    return None


def list_candidates(path: str | None = None, role: str | None = None) -> list[dict]:
    """返回 api.json 中所有已就绪的 (provider, model) 组合。"""
    file_cfg = load_config(path)
    out: list[dict] = []
    for p in file_cfg["providers"]:
        if not _provider_ready(p):
            continue
        kind = p.get("kind", KIND_BOTH)
        if role == "llm" and kind == KIND_IMAGE:
            continue
        if role == "image" and kind == KIND_LLM:
            continue
        for m in p["models"]:
            out.append(_provider_to_endpoint(p, m))
    return out


# ======================================================================
# URL 规范化与 HTTP 工具
# ======================================================================

def _openai_base(base_url: str) -> str:
    b = base_url.strip().rstrip("/")
    for suffix in ("/chat/completions", "/responses", "/images/edits", "/images/generations", "/models"):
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


def _dashscope_base(base_url: str) -> str:
    b = base_url.strip().rstrip("/")
    for suffix in (
        "/services/aigc/multimodal-generation/generation",
        "/services/aigc/image2image/image-synthesis",
        "/services/aigc/text2image/image-synthesis",
        "/compatible-mode/v1/models",
        "/compatible-mode/v1",
    ):
        if b.endswith(suffix):
            b = b[: -len(suffix)].rstrip("/")
    parsed = urllib.parse.urlparse(b)
    if not parsed.path or parsed.path == "/":
        return b + "/api/v1"
    return b


def _dashscope_models_url(base_url: str) -> str:
    b = base_url.strip().rstrip("/")
    parsed = urllib.parse.urlparse(b)
    if parsed.scheme and parsed.netloc and "dashscope" in parsed.netloc.lower():
        return f"{parsed.scheme}://{parsed.netloc}/compatible-mode/v1/models"
    return _openai_base(b) + "/models"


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

    if norm_fmt in (
        FORMAT_OPENAI_CHAT,
        FORMAT_OPENAI_RESPONSES,
        FORMAT_OPENAI_IMAGE,
        FORMAT_VOLCENGINE_IMAGE,
    ):
        url = _openai_base(base) + "/models"
        data = _http_json(url, "GET", {"Authorization": f"Bearer {key}"}, timeout=timeout)
        ids = [str(m.get("id", "")).strip() for m in (data.get("data") or []) if isinstance(m, dict) and m.get("id")]
        return _dedupe_str_list(ids)

    if norm_fmt == FORMAT_DASHSCOPE_IMAGE:
        url = _dashscope_models_url(base)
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


def _resolve_thinking_budget(effort: str, budget: int | None) -> int | None:
    if effort == "off":
        return 0
    if budget is not None and budget > 0:
        return max(256, min(65536, int(budget)))
    if effort in _THINKING_DEFAULT_BUDGETS:
        return _THINKING_DEFAULT_BUDGETS[effort]
    return None


def _chat_openai_chat(
    ep: dict,
    messages: list[dict],
    timeout: int,
    max_tokens: int,
    temperature: float,
    top_p: float | None = None,
    thinking_effort: str = "",
    thinking_budget: int | None = None,
) -> tuple[str, str]:
    url = _openai_base(ep["base_url"]) + "/chat/completions"
    body: dict[str, Any] = {
        "model": ep["model"],
        "messages": messages,
        "temperature": temperature,
        "stream": False,
    }
    if max_tokens > 0:
        body["max_tokens"] = max_tokens
    if top_p is not None:
        body["top_p"] = top_p

    if thinking_effort == "off":
        body["reasoning_effort"] = "none"
    elif thinking_effort in ("low", "medium", "high", "max"):
        body["reasoning_effort"] = "high" if thinking_effort == "max" else thinking_effort

    headers = {"Authorization": f"Bearer {ep['api_key']}", "Content-Type": "application/json"}
    try:
        data = _http_json(url, "POST", headers, body, timeout=timeout)
    except RuntimeError as exc:
        err_low = str(exc).lower()
        retried = False
        if "reasoning_effort" in body and any(k in err_low for k in ("reasoning", "thinking", "unsupported", "unknown", "invalid")):
            body.pop("reasoning_effort", None)
            retried = True
        if any(k in err_low for k in ("temperature", "top_p")):
            body.pop("temperature", None)
            body.pop("top_p", None)
            retried = True
        if retried:
            data = _http_json(url, "POST", headers, body, timeout=timeout)
        else:
            raise

    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError("OpenAI Chat 未返回 choices")
    msg = choices[0].get("message") or {}
    thinking = str(msg.get("reasoning_content") or msg.get("reasoning") or "").strip()
    content = msg.get("content")
    if isinstance(content, list):
        text = "".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
    else:
        text = str(content or "")
    return text, thinking


def _chat_openai_responses(
    ep: dict,
    messages: list[dict],
    timeout: int,
    max_tokens: int,
    temperature: float,
    top_p: float | None = None,
    thinking_effort: str = "",
    thinking_budget: int | None = None,
) -> tuple[str, str]:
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
    if top_p is not None:
        body["top_p"] = top_p

    if thinking_effort == "off":
        body["reasoning"] = {"effort": "minimal"}
    elif thinking_effort in ("low", "medium", "high", "max"):
        body["reasoning"] = {"effort": "high" if thinking_effort == "max" else thinking_effort}

    headers = {"Authorization": f"Bearer {ep['api_key']}", "Content-Type": "application/json"}
    try:
        data = _http_json(url, "POST", headers, body, timeout=timeout)
    except RuntimeError as exc:
        err_low = str(exc).lower()
        retried = False
        if "temperature" in err_low or "top_p" in err_low:
            body.pop("temperature", None)
            body.pop("top_p", None)
            retried = True
        if "reasoning" in body and any(k in err_low for k in ("reasoning", "effort", "unsupported")):
            body.pop("reasoning", None)
            retried = True
        if retried:
            data = _http_json(url, "POST", headers, body, timeout=timeout)
        else:
            raise

    think_chunks: list[str] = []
    chunks: list[str] = []
    for item in (data.get("output") or []):
        if not isinstance(item, dict):
            continue
        itype = item.get("type")
        if itype == "reasoning":
            for s_item in (item.get("summary") or []):
                if isinstance(s_item, dict) and isinstance(s_item.get("text"), str):
                    think_chunks.append(s_item["text"])
            continue
        if itype == "output_text" and isinstance(item.get("text"), str):
            chunks.append(item["text"])
            continue
        for c in (item.get("content") or []):
            if isinstance(c, dict) and c.get("type") in ("output_text", "text") and c.get("text"):
                chunks.append(str(c["text"]))

    if isinstance(data.get("output_text"), str) and data["output_text"].strip():
        return data["output_text"], "\n".join(think_chunks).strip()
    return "".join(chunks), "\n".join(think_chunks).strip()


def _chat_anthropic(
    ep: dict,
    messages: list[dict],
    timeout: int,
    max_tokens: int,
    temperature: float,
    top_p: float | None = None,
    thinking_effort: str = "",
    thinking_budget: int | None = None,
) -> tuple[str, str]:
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

    eff_max = max_tokens if max_tokens > 0 else 2048
    body: dict[str, Any] = {
        "model": ep["model"],
        "max_tokens": eff_max,
        "temperature": temperature,
        "messages": anth_msgs,
    }
    if top_p is not None:
        body["top_p"] = top_p
    if system_prompt:
        body["system"] = system_prompt

    budget = _resolve_thinking_budget(thinking_effort, thinking_budget)
    if thinking_effort == "off":
        body["thinking"] = {"type": "disabled"}
    elif budget is not None and budget > 0:
        anth_budget = max(1024, budget)
        body["thinking"] = {"type": "enabled", "budget_tokens": anth_budget}
        body["max_tokens"] = max(eff_max, anth_budget + 1024)
        body.pop("temperature", None)
        body.pop("top_p", None)

    headers = {
        "x-api-key": ep["api_key"],
        "anthropic-version": "2023-06-01",
        "Content-Type": "application/json",
    }
    try:
        data = _http_json(url, "POST", headers, body, timeout=timeout)
    except RuntimeError as exc:
        err_low = str(exc).lower()
        if "thinking" in body and "thinking" in err_low:
            body.pop("thinking", None)
            body["temperature"] = temperature
            body["max_tokens"] = eff_max
            data = _http_json(url, "POST", headers, body, timeout=timeout)
        elif top_p is not None and "temperature" in err_low and "top_p" in err_low:
            body.pop("top_p", None)
            data = _http_json(url, "POST", headers, body, timeout=timeout)
        else:
            raise
    chunks = [
        str(block.get("text", ""))
        for block in (data.get("content") or [])
        if isinstance(block, dict) and block.get("type") == "text"
    ]
    think_chunks = [
        str(block.get("thinking", ""))
        for block in (data.get("content") or [])
        if isinstance(block, dict) and block.get("type") == "thinking" and block.get("thinking")
    ]
    return "".join(chunks), "\n".join(think_chunks).strip()


def _chat_gemini(
    ep: dict,
    messages: list[dict],
    timeout: int,
    max_tokens: int,
    temperature: float,
    top_p: float | None = None,
    thinking_effort: str = "",
    thinking_budget: int | None = None,
) -> tuple[str, str]:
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
    if top_p is not None:
        gen_cfg["topP"] = top_p

    budget = _resolve_thinking_budget(thinking_effort, thinking_budget)
    if thinking_effort == "off":
        gen_cfg["thinkingConfig"] = {"thinkingBudget": 0}
    elif budget is not None and budget > 0:
        gen_cfg["thinkingConfig"] = {"thinkingBudget": budget}
        if max_tokens > 0:
            gen_cfg["maxOutputTokens"] = max(max_tokens, budget + 1024)

    body: dict[str, Any] = {
        "contents": contents,
        "generationConfig": gen_cfg,
    }
    if system_prompt:
        body["systemInstruction"] = {"parts": [{"text": system_prompt}]}

    headers = {"x-goog-api-key": ep["api_key"], "Content-Type": "application/json"}
    try:
        data = _http_json(url, "POST", headers, body, timeout=timeout)
    except RuntimeError as exc:
        err_low = str(exc).lower()
        if "thinkingConfig" in gen_cfg and any(k in err_low for k in ("thinking", "budget", "unknown name")):
            gen_cfg.pop("thinkingConfig", None)
            data = _http_json(url, "POST", headers, body, timeout=timeout)
        else:
            raise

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
    think_chunks = [
        str(p.get("text", ""))
        for p in parts_out
        if isinstance(p, dict) and isinstance(p.get("text"), str) and p.get("thought")
    ]
    return "".join(chunks), "\n".join(think_chunks).strip()


def chat_completion_detailed(
    ep: dict,
    messages: list[dict],
    timeout: int = 90,
    max_tokens: int = 2048,
    temperature: float = 0.3,
    thinking_effort: str | None = None,
    thinking_budget: int | None = None,
) -> tuple[str, str]:
    """统一多协议对话调用入口，返回 (text, thinking_text)，支持自定义思考深度。"""
    s = ep.get("settings") if isinstance(ep.get("settings"), dict) else {}
    eff_timeout = int(s["timeout"]) if s.get("timeout") else timeout
    eff_max_tokens = int(s["max_tokens"]) if s.get("max_tokens") else max_tokens
    eff_temp = float(s["temperature"]) if s.get("temperature") is not None else temperature
    eff_top_p = float(s["top_p"]) if s.get("top_p") is not None else None
    extra_sys = str(s.get("system_prompt") or "").strip()

    eff_thinking = (
        normalize_thinking_effort(thinking_effort)
        if thinking_effort is not None and str(thinking_effort).strip() != ""
        else normalize_thinking_effort(s.get("thinking_effort"))
    )
    eff_budget: int | None
    if thinking_budget is not None:
        eff_budget = max(0, min(65536, int(thinking_budget)))
    elif s.get("thinking_budget") is not None:
        eff_budget = max(0, min(65536, int(s["thinking_budget"])))
    else:
        eff_budget = None

    # 深度思考时适当放宽超时下限，避免长推理被过早中断
    if eff_thinking in ("high", "max") and eff_timeout < 150:
        eff_timeout = 150

    eff_messages = list(messages)
    if extra_sys:
        eff_messages = [{"role": "system", "content": extra_sys}] + eff_messages

    fmt = normalize_format(ep.get("format"))
    if fmt == FORMAT_OPENAI_CHAT:
        return _chat_openai_chat(
            ep, eff_messages, eff_timeout, eff_max_tokens, eff_temp, eff_top_p, eff_thinking, eff_budget,
        )
    if fmt == FORMAT_OPENAI_RESPONSES:
        return _chat_openai_responses(
            ep, eff_messages, eff_timeout, eff_max_tokens, eff_temp, eff_top_p, eff_thinking, eff_budget,
        )
    if fmt == FORMAT_ANTHROPIC:
        return _chat_anthropic(
            ep, eff_messages, eff_timeout, eff_max_tokens, eff_temp, eff_top_p, eff_thinking, eff_budget,
        )
    if fmt == FORMAT_GEMINI:
        return _chat_gemini(
            ep, eff_messages, eff_timeout, eff_max_tokens, eff_temp, eff_top_p, eff_thinking, eff_budget,
        )
    raise ValueError(f"不支持的对话接口格式：{fmt}")


def chat_completion(
    ep: dict,
    messages: list[dict],
    timeout: int = 90,
    max_tokens: int = 2048,
    temperature: float = 0.3,
    thinking_effort: str | None = None,
    thinking_budget: int | None = None,
) -> str:
    """统一多协议对话调用入口（仅返回正文文本）。"""
    text, _ = chat_completion_detailed(
        ep, messages,
        timeout=timeout, max_tokens=max_tokens, temperature=temperature,
        thinking_effort=thinking_effort, thinking_budget=thinking_budget,
    )
    return text


# ======================================================================
# 3. 图像编辑 / 图生图（OpenAI / Gemini / 火山方舟 / 通义百炼 / 兼容格式）
# ======================================================================

def _download_image_url(url: str, timeout: int = 120) -> tuple[bytes, str]:
    parsed = _parse_data_url(url)
    if parsed:
        mime, b64 = parsed
        return base64.b64decode(b64), mime
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        ctype = resp.headers.get("Content-Type", "image/png").split(";")[0].strip() or "image/png"
        return resp.read(), ctype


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
    quality: str = "",
    output_format: str = "",
    timeout: int = 120,
) -> tuple[bytes, str]:
    url = _openai_base(ep["base_url"]) + "/images/edits"
    ext = "jpg" if "jpeg" in mime_type else "png"

    def _attempt(with_extra: bool) -> dict:
        fields = [
            ("model", ep["model"]),
            ("prompt", prompt),
            ("n", "1"),
        ]
        if size:
            fields.append(("size", size))
        if with_extra:
            if quality:
                fields.append(("quality", quality))
            if output_format:
                fields.append(("output_format", output_format))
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
    out_mime = f"image/{output_format}" if output_format else "image/png"
    if isinstance(item.get("b64_json"), str) and item["b64_json"]:
        b64 = item["b64_json"].split(",")[-1]
        return base64.b64decode(b64), out_mime
    if isinstance(item.get("url"), str) and item["url"]:
        return _download_image_url(item["url"], timeout=timeout)
    raise RuntimeError("生图接口返回格式不支持（缺少 b64_json / url）")


def _openai_chat_image_edit(
    ep: dict,
    prompt: str,
    image_bytes: bytes,
    mime_type: str,
    aspect_ratio: str = "",
    timeout: int = 120,
) -> tuple[bytes, str]:
    """OpenRouter / OpenAI Chat 多模态生图格式（modalities: ['image', 'text']）。"""
    url = _openai_base(ep["base_url"]) + "/chat/completions"
    data_url = f"data:{mime_type};base64,{base64.b64encode(image_bytes).decode('ascii')}"
    body: dict[str, Any] = {
        "model": ep["model"],
        "modalities": ["image", "text"],
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": data_url}},
            ],
        }],
    }
    if aspect_ratio:
        body["image_config"] = {"aspect_ratio": aspect_ratio}
    headers = {"Authorization": f"Bearer {ep['api_key']}", "Content-Type": "application/json"}
    try:
        data = _http_json(url, "POST", headers, body, timeout=timeout)
    except RuntimeError as exc:
        if aspect_ratio and "image_config" in str(exc).lower():
            body.pop("image_config", None)
            data = _http_json(url, "POST", headers, body, timeout=timeout)
        else:
            raise
    choices = data.get("choices") or []
    if choices:
        msg = choices[0].get("message") or {}
        for img in (msg.get("images") or []):
            if isinstance(img, dict):
                iu = img.get("image_url")
                u = iu.get("url", "") if isinstance(iu, dict) else str(iu or "")
                if u:
                    return _download_image_url(u, timeout=timeout)
        content = msg.get("content")
        if isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") == "image_url":
                    iu = part.get("image_url")
                    u = iu.get("url", "") if isinstance(iu, dict) else str(iu or "")
                    if u:
                        return _download_image_url(u, timeout=timeout)
        elif isinstance(content, str):
            m = re.search(r"(data:image/[^;]+;base64,[A-Za-z0-9+/=]+)", content)
            if m:
                return _download_image_url(m.group(1), timeout=timeout)
    raise RuntimeError("Chat 生图接口没有返回图像数据")


def _gemini_image_edit(
    ep: dict,
    prompt: str,
    image_bytes: bytes,
    mime_type: str,
    aspect_ratio: str = "",
    timeout: int = 120,
) -> tuple[bytes, str]:
    model_id = _clean_gemini_model(ep["model"])
    url = f"{_gemini_base(ep['base_url'])}/models/{urllib.parse.quote(model_id, safe='')}:generateContent"
    b64 = base64.b64encode(image_bytes).decode("ascii")
    gen_cfg: dict[str, Any] = {"responseModalities": ["IMAGE", "TEXT"]}
    if aspect_ratio:
        gen_cfg["imageConfig"] = {"aspectRatio": aspect_ratio}
    body: dict[str, Any] = {
        "contents": [{
            "role": "user",
            "parts": [
                {"inlineData": {"mimeType": mime_type, "data": b64}},
                {"text": prompt},
            ],
        }],
        "generationConfig": gen_cfg,
    }
    headers = {"x-goog-api-key": ep["api_key"], "Content-Type": "application/json"}
    try:
        data = _http_json(url, "POST", headers, body, timeout=timeout)
    except RuntimeError as exc:
        err_low = str(exc).lower()
        if "imageconfig" in err_low or "aspectratio" in err_low:
            gen_cfg.pop("imageConfig", None)
            data = _http_json(url, "POST", headers, body, timeout=timeout)
        elif "responsemodalities" in err_low or "modalities" in err_low:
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


def _volcengine_image_edit(
    ep: dict,
    prompt: str,
    image_bytes: bytes,
    mime_type: str,
    size: str = "",
    timeout: int = 120,
) -> tuple[bytes, str]:
    """字节跳动火山方舟 SeedEdit / Seedream 图像编辑与生成。"""
    url = _openai_base(ep["base_url"]) + "/images/generations"
    data_url = f"data:{mime_type};base64,{base64.b64encode(image_bytes).decode('ascii')}"
    body: dict[str, Any] = {
        "model": ep["model"],
        "prompt": prompt,
        "image": data_url,
        "response_format": "b64_json",
        "watermark": False,
    }
    if size:
        body["size"] = size
    headers = {"Authorization": f"Bearer {ep['api_key']}", "Content-Type": "application/json"}
    try:
        raw = _http_json(url, "POST", headers, body, timeout=timeout)
    except RuntimeError as exc:
        if "watermark" in str(exc).lower() or "response_format" in str(exc).lower():
            body.pop("watermark", None)
            body.pop("response_format", None)
            raw = _http_json(url, "POST", headers, body, timeout=timeout)
        else:
            raise
    items = raw.get("data") or []
    if not items:
        raise RuntimeError("字节跳动火山方舟接口没有返回图像")
    item = items[0]
    if isinstance(item.get("b64_json"), str) and item["b64_json"]:
        b64 = item["b64_json"].split(",")[-1]
        return base64.b64decode(b64), "image/png"
    if isinstance(item.get("url"), str) and item["url"]:
        return _download_image_url(item["url"], timeout=timeout)
    raise RuntimeError("字节跳动火山方舟返回格式不支持（缺少 b64_json / url）")


def _dashscope_extract_image(data: dict, timeout: int) -> tuple[bytes, str] | None:
    output = data.get("output") if isinstance(data.get("output"), dict) else {}
    # 1. multimodal-generation (qwen-image-edit)
    for choice in (output.get("choices") or []):
        msg = choice.get("message") if isinstance(choice, dict) else None
        if not isinstance(msg, dict):
            continue
        for part in (msg.get("content") or []):
            if isinstance(part, dict) and isinstance(part.get("image"), str) and part["image"]:
                return _download_image_url(part["image"], timeout=timeout)
    # 2. image-synthesis (wanx / wan)
    for res in (output.get("results") or []):
        if isinstance(res, dict) and isinstance(res.get("url"), str) and res["url"]:
            return _download_image_url(res["url"], timeout=timeout)
    return None


def _dashscope_image_edit(
    ep: dict,
    prompt: str,
    image_bytes: bytes,
    mime_type: str,
    size: str = "",
    timeout: int = 120,
) -> tuple[bytes, str]:
    """阿里云百炼 通义千问 (Qwen-Image-Edit) / 通义万相 (Wanx) 原生图生图接口。"""
    base = _dashscope_base(ep["base_url"])
    data_url = f"data:{mime_type};base64,{base64.b64encode(image_bytes).decode('ascii')}"
    model = ep["model"].strip()
    headers = {"Authorization": f"Bearer {ep['api_key']}", "Content-Type": "application/json"}
    params: dict[str, Any] = {"watermark": False}
    if size:
        params["size"] = size.replace("x", "*")

    if model.lower().startswith("wan"):
        url = f"{base}/services/aigc/image2image/image-synthesis"
        headers["X-DashScope-Async"] = "enable"
        body: dict[str, Any] = {
            "model": model,
            "input": {
                "function": "description_edit",
                "prompt": prompt,
                "base_image_url": data_url,
            },
            "parameters": {**params, "n": 1},
        }
    else:
        url = f"{base}/services/aigc/multimodal-generation/generation"
        body = {
            "model": model,
            "input": {
                "messages": [{
                    "role": "user",
                    "content": [
                        {"image": data_url},
                        {"text": prompt},
                    ],
                }],
            },
            "parameters": params,
        }

    data = _http_json(url, "POST", headers, body, timeout=timeout)
    immediate = _dashscope_extract_image(data, timeout)
    if immediate is not None:
        return immediate

    task_id = str((data.get("output") or {}).get("task_id") or "").strip()
    if task_id:
        poll_url = f"{base}/tasks/{urllib.parse.quote(task_id, safe='')}"
        deadline = time.monotonic() + max(30, timeout)
        while time.monotonic() < deadline:
            time.sleep(2.0)
            poll = _http_json(poll_url, "GET", {"Authorization": f"Bearer {ep['api_key']}"}, timeout=30)
            status = str((poll.get("output") or {}).get("task_status") or "").upper()
            if status == "SUCCEEDED":
                img = _dashscope_extract_image(poll, timeout)
                if img is not None:
                    return img
                break
            if status in ("FAILED", "CANCELED"):
                msg = (poll.get("output") or {}).get("message") or poll.get("message") or status
                raise RuntimeError(f"通义百炼生图任务失败：{msg}")
    raise RuntimeError("通义百炼生图接口没有返回图像数据")


def _anthropic_image_edit(
    ep: dict,
    prompt: str,
    image_bytes: bytes,
    mime_type: str,
    timeout: int = 120,
) -> tuple[bytes, str]:
    """Anthropic Messages 兼容接口（支持返回图像块的代理/中转网关）。"""
    url = _anthropic_base(ep["base_url"]) + "/messages"
    b64 = base64.b64encode(image_bytes).decode("ascii")
    body: dict[str, Any] = {
        "model": ep["model"],
        "max_tokens": 2048,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "image", "source": {"type": "base64", "media_type": mime_type, "data": b64}},
                {"type": "text", "text": prompt},
            ],
        }],
    }
    headers = {
        "x-api-key": ep["api_key"],
        "anthropic-version": "2023-06-01",
        "Content-Type": "application/json",
    }
    data = _http_json(url, "POST", headers, body, timeout=timeout)
    for block in (data.get("content") or []):
        if not isinstance(block, dict):
            continue
        if block.get("type") == "image" and isinstance(block.get("source"), dict):
            src = block["source"]
            if src.get("data"):
                return base64.b64decode(src["data"]), str(src.get("media_type") or "image/png")
            if src.get("url"):
                return _download_image_url(str(src["url"]), timeout=timeout)
        if block.get("type") == "text" and isinstance(block.get("text"), str):
            m = re.search(r"(data:image/[^;]+;base64,[A-Za-z0-9+/=]+)", block["text"])
            if m:
                return _download_image_url(m.group(1), timeout=timeout)
    raise RuntimeError(
        "Anthropic 接口未返回图像块（官方 Claude API 仅返回文本；请改用支持生图的 OpenAI / Gemini / 字节跳动 / 通义千问接口或兼容生图中转）"
    )


def image_edit(
    ep: dict,
    prompt: str,
    image_bytes: bytes,
    mime_type: str = "image/jpeg",
    size: str = "",
    timeout: int = 120,
) -> tuple[bytes, str]:
    """统一图生图/图像编辑调用，返回 (image_bytes, mime_type)。"""
    s = ep.get("settings") if isinstance(ep.get("settings"), dict) else {}
    eff_size = size or str(s.get("size") or "")
    eff_quality = str(s.get("quality") or "")
    eff_aspect = str(s.get("aspect_ratio") or "")
    eff_output_format = str(s.get("output_format") or "")
    eff_timeout = int(s["timeout"]) if s.get("timeout") else timeout

    fmt = normalize_format(ep.get("format"))
    if fmt == FORMAT_OPENAI_IMAGE:
        return _openai_image_edit(
            ep, prompt, image_bytes, mime_type,
            size=eff_size, quality=eff_quality, output_format=eff_output_format, timeout=eff_timeout,
        )
    if fmt in (FORMAT_OPENAI_CHAT, FORMAT_OPENAI_RESPONSES):
        if ep.get("preset") == "openrouter-img" or "openrouter.ai" in str(ep.get("base_url") or "").lower():
            return _openai_chat_image_edit(
                ep, prompt, image_bytes, mime_type, aspect_ratio=eff_aspect, timeout=eff_timeout,
            )
        return _openai_image_edit(
            ep, prompt, image_bytes, mime_type,
            size=eff_size, quality=eff_quality, output_format=eff_output_format, timeout=eff_timeout,
        )
    if fmt == FORMAT_GEMINI:
        return _gemini_image_edit(
            ep, prompt, image_bytes, mime_type, aspect_ratio=eff_aspect, timeout=eff_timeout,
        )
    if fmt == FORMAT_VOLCENGINE_IMAGE:
        return _volcengine_image_edit(
            ep, prompt, image_bytes, mime_type, size=eff_size, timeout=eff_timeout,
        )
    if fmt == FORMAT_DASHSCOPE_IMAGE:
        return _dashscope_image_edit(
            ep, prompt, image_bytes, mime_type, size=eff_size, timeout=eff_timeout,
        )
    if fmt == FORMAT_ANTHROPIC:
        return _anthropic_image_edit(ep, prompt, image_bytes, mime_type, timeout=eff_timeout)
    raise ValueError(f"不支持的生图接口格式：{fmt}")
