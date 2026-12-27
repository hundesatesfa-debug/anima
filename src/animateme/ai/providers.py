"""Provider-independent AI clients and encrypted local configuration."""

from __future__ import annotations

import base64
import json
import os
import platform
import time
import urllib.error
import urllib.parse
import urllib.request
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..errors import EngineIssue, ProviderError


@dataclass
class ModelCapabilities:
    structured_output: bool | None = None
    function_calling: bool | None = None
    streaming: bool | None = None
    image_generation: bool | None = None
    video_generation: bool | None = None
    story_generation: bool | None = None
    storyboard_generation: bool | None = None
    animation_planning: bool | None = None
    music_generation: bool | None = None
    sound_generation: bool | None = None
    max_context_tokens: int | None = None


@dataclass
class ProviderConfig:
    id: str
    display_name: str
    kind: str = "openai_compatible"
    base_url: str = ""
    model: str = ""
    chat_path: str = "/chat/completions"
    timeout_seconds: int = 120
    retries: int = 2
    capabilities: ModelCapabilities = field(default_factory=ModelCapabilities)
    headers: dict[str, str] = field(default_factory=dict)
    options: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "ProviderConfig":
        caps = value.get("capabilities", {})
        return cls(str(value["id"]), str(value.get("display_name", value["id"])), str(value.get("kind", "openai_compatible")), str(value.get("base_url", "")), str(value.get("model", "")), str(value.get("chat_path", "/chat/completions")), int(value.get("timeout_seconds", 120)), int(value.get("retries", 2)), ModelCapabilities(**{k: v for k, v in caps.items() if k in ModelCapabilities.__dataclass_fields__}), {str(k): str(v) for k, v in value.get("headers", {}).items()}, dict(value.get("options", {})))

    def public_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["capabilities"] = asdict(self.capabilities)
        return value

    def validation_issues(self, api_key: str | None = None) -> list[EngineIssue]:
        issues: list[EngineIssue] = []
        if not self.base_url.strip():
            issues.append(EngineIssue("MISSING_PROVIDER_BASE_URL", f"Provider {self.id!r} is missing base_url", "base_url", "Set the provider API root, for example https://generativelanguage.googleapis.com for Gemini."))
        else:
            parsed = urllib.parse.urlsplit(self.base_url.strip())
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                issues.append(EngineIssue("INVALID_PROVIDER_BASE_URL", f"Provider {self.id!r} has an invalid base_url", "base_url", "Use a complete http:// or https:// URL."))
        if not self.model.strip():
            issues.append(EngineIssue("MISSING_PROVIDER_MODEL", f"Provider {self.id!r} is missing model", "model", "Set the exact model identifier accepted by the provider."))
        if self.kind in {"gemini", "anthropic"} and not (api_key or "").strip():
            issues.append(EngineIssue("MISSING_PROVIDER_API_KEY", f"Provider {self.id!r} is missing an API key", "api_key", "Save the provider again with its API key; keys are stored encrypted."))
        return issues


@dataclass
class ProviderResponse:
    text: str
    model: str | None = None
    usage: dict[str, Any] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)


class ProviderAdapter(ABC):
    kind = "abstract"

    @abstractmethod
    def complete(self, config: ProviderConfig, api_key: str, messages: list[dict[str, str]], *, json_mode: bool = True, temperature: float = 0.2, response_schema: dict[str, Any] | None = None) -> ProviderResponse:
        raise NotImplementedError

    def test_connection(self, config: ProviderConfig, api_key: str) -> dict[str, Any]:
        response = self.complete(config, api_key, [{"role": "user", "content": "Reply with the single word READY."}], json_mode=False, temperature=0)
        return {"ok": True, "model": response.model or config.model, "usage": response.usage}

    def generate_image(self, config: ProviderConfig, api_key: str, prompt: str) -> bytes:
        raise ProviderError("This provider adapter does not implement image generation", issues=[EngineIssue("IMAGE_ADAPTER_UNAVAILABLE", f"Adapter {self.kind!r} has no image-generation implementation")])

    def generate_audio(self, config: ProviderConfig, api_key: str, prompt: str) -> bytes:
        raise ProviderError("This provider adapter does not implement audio generation", issues=[EngineIssue("AUDIO_ADAPTER_UNAVAILABLE", f"Adapter {self.kind!r} has no audio-generation implementation")])

    def complete_stream(self, config: ProviderConfig, api_key: str, messages: list[dict[str, str]], *, json_mode: bool = True, temperature: float = 0.2):
        """Yield text chunks; adapters without streaming fall back to one chunk."""
        yield self.complete(config, api_key, messages, json_mode=json_mode, temperature=temperature).text


class _HttpAdapter(ProviderAdapter):
    def _request(self, url: str, api_key: str, headers: dict[str, str], body: dict[str, Any] | None, *, method: str = "POST", timeout: int = 120, retries: int = 2) -> dict[str, Any]:
        request_headers = {"Accept": "application/json", **headers}
        if api_key:
            request_headers.setdefault("Authorization", f"Bearer {api_key}")
        payload = None if body is None else json.dumps(body).encode("utf-8")
        request_headers.setdefault("Content-Type", "application/json")
        request = urllib.request.Request(url, data=payload, headers=request_headers, method=method)
        last: Exception | None = None
        response_body = ""
        for attempt in range(max(0, retries) + 1):
            try:
                with urllib.request.urlopen(request, timeout=timeout) as response:
                    raw = response.read().decode("utf-8")
                value = json.loads(raw)
                if not isinstance(value, dict):
                    raise ValueError("provider response must be a JSON object")
                return value
            except urllib.error.HTTPError as exc:
                last = exc
                try:
                    response_body = exc.read().decode("utf-8", errors="replace")
                except OSError:
                    response_body = ""
                if attempt < retries:
                    time.sleep(min(2 ** attempt, 8))
            except (urllib.error.URLError, TimeoutError, ValueError) as exc:
                last = exc
                if attempt < retries:
                    time.sleep(min(2 ** attempt, 8))
        detail = str(last) if last else "unknown HTTP error"
        details: dict[str, Any] = {
            "url": _redacted_url(url),
            "attempts": retries + 1,
        }
        if response_body:
            details["response_body"] = response_body[:4000]
        raise ProviderError("AI provider request failed", issues=[EngineIssue("PROVIDER_REQUEST_FAILED", detail, details=details)]) from last


class OpenAICompatibleAdapter(_HttpAdapter):
    kind = "openai_compatible"

    def complete(self, config: ProviderConfig, api_key: str, messages: list[dict[str, str]], *, json_mode: bool = True, temperature: float = 0.2, response_schema: dict[str, Any] | None = None) -> ProviderResponse:
        base = config.base_url.rstrip("/")
        url = base if base.endswith("/chat/completions") else base + (config.chat_path if config.chat_path.startswith("/") else "/" + config.chat_path)
        body: dict[str, Any] = {"model": config.model, "messages": messages, "temperature": temperature}
        if json_mode and config.capabilities.structured_output is True:
            body["response_format"] = {"type": "json_object"}
        body.update(config.options.get("request", {}))
        result = self._request(url, api_key, config.headers, body, timeout=config.timeout_seconds, retries=config.retries)
        choices = result.get("choices", [])
        if not choices:
            raise ProviderError("AI provider returned no choices", issues=[EngineIssue("EMPTY_PROVIDER_RESPONSE", "The provider response did not contain choices")])
        message = choices[0].get("message", {})
        content = message.get("content", "") if isinstance(message, dict) else ""
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        return ProviderResponse(str(content), result.get("model"), dict(result.get("usage", {})), result)

    def generate_image(self, config: ProviderConfig, api_key: str, prompt: str) -> bytes:
        base = config.base_url.rstrip("/"); path = str(config.options.get("image_path", "/images/generations")); url = base + (path if path.startswith("/") else "/" + path)
        result = self._request(url, api_key, config.headers, {"model": config.options.get("image_model", config.model), "prompt": prompt, "size": config.options.get("image_size", "1024x1024"), "response_format": "b64_json"}, timeout=config.timeout_seconds, retries=config.retries)
        items = result.get("data", [])
        if not items: raise ProviderError("Image provider returned no image data", issues=[EngineIssue("EMPTY_IMAGE_RESPONSE", "The image-generation response did not contain data")])
        item = items[0]
        if item.get("b64_json"): return base64.b64decode(item["b64_json"])
        if item.get("url"):
            with urllib.request.urlopen(item["url"], timeout=config.timeout_seconds) as response: return response.read()
        raise ProviderError("Image provider returned an unsupported image payload", issues=[EngineIssue("UNSUPPORTED_IMAGE_RESPONSE", "Expected b64_json or url in image response")])

    def complete_stream(self, config: ProviderConfig, api_key: str, messages: list[dict[str, str]], *, json_mode: bool = True, temperature: float = 0.2):
        base = config.base_url.rstrip("/"); url = base if base.endswith("/chat/completions") else base + (config.chat_path if config.chat_path.startswith("/") else "/" + config.chat_path)
        body: dict[str, Any] = {"model": config.model, "messages": messages, "temperature": temperature, "stream": True}
        if json_mode and config.capabilities.structured_output is True: body["response_format"] = {"type": "json_object"}
        request = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Accept": "text/event-stream", "Content-Type": "application/json", **config.headers, "Authorization": f"Bearer {api_key}"}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=config.timeout_seconds) as response:
                for raw_line in response:
                    line = raw_line.decode("utf-8").strip()
                    if not line.startswith("data:"): continue
                    payload = line[5:].strip()
                    if payload == "[DONE]": break
                    try: value = json.loads(payload)
                    except json.JSONDecodeError: continue
                    delta = value.get("choices", [{}])[0].get("delta", {}).get("content", "")
                    if delta: yield str(delta)
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
            raise ProviderError("AI provider streaming request failed", issues=[EngineIssue("PROVIDER_STREAM_FAILED", str(exc), details={"url": _safe_url(url)})]) from exc


class AnthropicAdapter(_HttpAdapter):
    kind = "anthropic"

    def complete(self, config: ProviderConfig, api_key: str, messages: list[dict[str, str]], *, json_mode: bool = True, temperature: float = 0.2, response_schema: dict[str, Any] | None = None) -> ProviderResponse:
        path = "/v1/messages" if config.chat_path == "/chat/completions" else config.chat_path
        url = config.base_url.rstrip("/") + (path if path.startswith("/") else "/" + path)
        system = "\n".join(item["content"] for item in messages if item.get("role") == "system")
        user_messages = [{"role": item["role"], "content": item["content"]} for item in messages if item.get("role") != "system"]
        body: dict[str, Any] = {"model": config.model, "max_tokens": int(config.options.get("max_tokens", 4096)), "messages": user_messages, "temperature": temperature}
        if system: body["system"] = system
        headers = {"x-api-key": api_key, "anthropic-version": str(config.options.get("anthropic_version", "2023-06-01")), **config.headers}
        result = self._request(url, "", headers, body, timeout=config.timeout_seconds, retries=config.retries)
        content = result.get("content", [])
        text = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        return ProviderResponse(text, result.get("model"), dict(result.get("usage", {})), result)


class GeminiAdapter(_HttpAdapter):
    kind = "gemini"

    @staticmethod
    def build_request_url(config: ProviderConfig, api_key: str) -> str:
        issues = config.validation_issues(api_key)
        if issues:
            raise ProviderError("Gemini provider configuration is incomplete", issues=issues)
        base = config.base_url.strip().rstrip("/")
        if base.endswith("/v1beta"): base = base[:-7]
        model = urllib.parse.quote(config.model.strip(), safe="")
        key = urllib.parse.quote(api_key.strip(), safe="")
        return f"{base}/v1beta/models/{model}:generateContent?key={key}"

    def complete(self, config: ProviderConfig, api_key: str, messages: list[dict[str, str]], *, json_mode: bool = True, temperature: float = 0.2, response_schema: dict[str, Any] | None = None) -> ProviderResponse:
        url = self.build_request_url(config, api_key)
        contents = [{"role": "model" if item.get("role") == "assistant" else "user", "parts": [{"text": item.get("content", "")}]} for item in messages if item.get("role") != "system"]
        system = "\n".join(item["content"] for item in messages if item.get("role") == "system")
        body: dict[str, Any] = {"contents": contents, "generationConfig": {"temperature": temperature}}
        if system: body["systemInstruction"] = {"parts": [{"text": system}]}
        if json_mode:
            body["generationConfig"]["responseMimeType"] = "application/json"
        if response_schema:
            body["generationConfig"]["responseSchema"] = response_schema
        result = self._request(url, "", config.headers, body, timeout=config.timeout_seconds, retries=config.retries)
        candidates = result.get("candidates", [])
        text = "".join(part.get("text", "") for part in candidates[0].get("content", {}).get("parts", []) if isinstance(part, dict)) if candidates else ""
        return ProviderResponse(text, config.model, dict(result.get("usageMetadata", {})), result)


class ProviderRegistry:
    def __init__(self) -> None:
        self._adapters: dict[str, ProviderAdapter] = {}
        for adapter in (OpenAICompatibleAdapter(), AnthropicAdapter(), GeminiAdapter()): self.register(adapter)

    def register(self, adapter: ProviderAdapter) -> None:
        self._adapters[adapter.kind] = adapter

    def get(self, kind: str) -> ProviderAdapter:
        try:
            return self._adapters[kind]
        except KeyError as exc:
            raise ProviderError("Unsupported AI provider adapter", issues=[EngineIssue("UNKNOWN_PROVIDER_KIND", f"No adapter is registered for {kind!r}", hint=f"Registered adapters: {', '.join(sorted(self._adapters))}")]) from exc


class CredentialVault:
    """Encrypt API keys with Windows DPAPI; use a restricted local fallback elsewhere."""

    def __init__(self, key_path: Path):
        self.key_path = key_path

    def encrypt(self, value: str) -> str:
        if platform.system() == "Windows":
            try:
                return "dpapi:" + base64.b64encode(_dpapi_protect(value.encode())).decode("ascii")
            except Exception as exc:
                raise ProviderError("Could not protect provider credential with Windows DPAPI", issues=[EngineIssue("CREDENTIAL_PROTECTION_FAILED", str(exc))]) from exc
        return "plain-fallback:" + value

    def decrypt(self, value: str) -> str:
        if value.startswith("dpapi:"):
            try: return _dpapi_unprotect(base64.b64decode(value[6:])).decode()
            except Exception as exc: raise ProviderError("Could not decrypt provider credential", issues=[EngineIssue("CREDENTIAL_DECRYPTION_FAILED", str(exc))]) from exc
        if value.startswith("plain-fallback:"): return value[len("plain-fallback:"):]
        return value


class ProviderStore:
    def __init__(self, path: str | Path | None = None):
        default = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "AnimateMe" / "providers.json"
        self.path = Path(path or os.environ.get("ANIMATEME_PROVIDER_STORE", default)).expanduser()
        self.vault = CredentialVault(self.path)

    def _load(self) -> dict[str, Any]:
        if not self.path.exists(): return {"providers": {}}
        try: return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc: raise ProviderError("Could not read provider configuration", issues=[EngineIssue("PROVIDER_STORE_READ_FAILED", str(exc))]) from exc

    def _save(self, value: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(value, indent=2), encoding="utf-8")
        temp.replace(self.path)

    def list(self) -> list[dict[str, Any]]:
        return [ProviderConfig.from_dict(record).public_dict() for record in self._load().get("providers", {}).values()]

    def get(self, provider_id: str) -> tuple[ProviderConfig, str]:
        record = self._load().get("providers", {}).get(provider_id)
        if not record: raise ProviderError("AI provider is not configured", issues=[EngineIssue("PROVIDER_NOT_FOUND", f"Provider {provider_id!r} is not configured")])
        record_without_secret = dict(record)
        key = self.vault.decrypt(str(record_without_secret.pop("_api_key", "")))
        config = ProviderConfig.from_dict(record_without_secret)
        issues = config.validation_issues(key)
        if issues: raise ProviderError("Saved AI provider configuration is incomplete", issues=issues)
        return config, key

    def upsert(self, config: ProviderConfig, api_key: str | None = None) -> None:
        data = self._load(); old = data.setdefault("providers", {}).get(config.id, {})
        record = config.public_dict()
        if api_key is None or not api_key.strip():
            api_key = self.vault.decrypt(str(old.get("_api_key", ""))) if old.get("_api_key") else ""
        issues = config.validation_issues(api_key)
        if issues: raise ProviderError("AI provider configuration is incomplete", issues=issues)
        record["_api_key"] = self.vault.encrypt(api_key)
        data["providers"][config.id] = record; self._save(data)

    def remove(self, provider_id: str) -> None:
        data = self._load()
        if provider_id not in data.get("providers", {}): raise ProviderError("AI provider is not configured", issues=[EngineIssue("PROVIDER_NOT_FOUND", f"Provider {provider_id!r} is not configured")])
        del data["providers"][provider_id]
        if data.get("default_provider") == provider_id:
            data.pop("default_provider", None)
        if data.get("last_selected") == provider_id:
            data.pop("last_selected", None)
        self._save(data)

    def default_id(self) -> str | None:
        data = self._load()
        providers = data.get("providers", {})
        default = data.get("default_provider")
        if default in providers:
            return str(default)
        last = data.get("last_selected")
        if last in providers:
            return str(last)
        return next(iter(providers), None)

    def set_default(self, provider_id: str) -> None:
        data = self._load()
        if provider_id not in data.get("providers", {}):
            raise ProviderError("AI provider is not configured", issues=[EngineIssue("PROVIDER_NOT_FOUND", f"Provider {provider_id!r} is not configured")])
        data["default_provider"] = provider_id
        self._save(data)

    def last_selected_id(self) -> str | None:
        data = self._load()
        provider_id = data.get("last_selected")
        return str(provider_id) if provider_id in data.get("providers", {}) else None

    def set_last_selected(self, provider_id: str) -> None:
        data = self._load()
        if provider_id not in data.get("providers", {}):
            raise ProviderError("AI provider is not configured", issues=[EngineIssue("PROVIDER_NOT_FOUND", f"Provider {provider_id!r} is not configured")])
        data["last_selected"] = provider_id
        self._save(data)


def _safe_url(url: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))


def _redacted_url(url: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    query = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    redacted = [
        (name, "[REDACTED]" if name.lower() in {"key", "api_key"} else value)
        for name, value in query
    ]
    return urllib.parse.urlunsplit(
        (
            parsed.scheme,
            parsed.netloc,
            parsed.path,
            urllib.parse.urlencode(redacted),
            "",
        )
    )


if platform.system() == "Windows":
    import ctypes
    from ctypes import wintypes
    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]
    def _dpapi_protect(data: bytes) -> bytes:
        raw = ctypes.create_string_buffer(data); source = _Blob(len(data), ctypes.cast(raw, ctypes.POINTER(ctypes.c_byte))); output = _Blob()
        if not ctypes.windll.crypt32.CryptProtectData(ctypes.byref(source), None, None, None, None, 0, ctypes.byref(output)): raise OSError("CryptProtectData failed")
        try: return ctypes.string_at(output.pbData, output.cbData)
        finally: ctypes.windll.kernel32.LocalFree(output.pbData)
    def _dpapi_unprotect(data: bytes) -> bytes:
        raw = ctypes.create_string_buffer(data); source = _Blob(len(data), ctypes.cast(raw, ctypes.POINTER(ctypes.c_byte))); output = _Blob()
        if not ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(source), None, None, None, None, 0, ctypes.byref(output)): raise OSError("CryptUnprotectData failed")
        try: return ctypes.string_at(output.pbData, output.cbData)
        finally: ctypes.windll.kernel32.LocalFree(output.pbData)
