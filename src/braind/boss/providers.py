"""Transport-blind ModelProvider adapters (OpenAI-compatible & Anthropic-compatible APIs)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

import httpx

from braind.config import ProviderProfile


@dataclass(frozen=True)
class ModelMessage:
    role: str
    content: str


@dataclass(frozen=True)
class ModelResponse:
    provider_name: str
    family: str
    model: str
    content: str
    usage: dict[str, int] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class ModelProvider(Protocol):
    name: str
    family: str
    default_model: str

    def complete(
        self,
        messages: list[ModelMessage],
        *,
        model: str | None = None,
        temperature: float = 0.0,
        max_tokens: int = 2048,
    ) -> ModelResponse: ...


class OpenAICompatProvider:
    """Adapter for OpenAI, xAI/Grok, Ollama, LM Studio, vLLM, SGLang, or any external OpenAI-compat API."""

    def __init__(
        self,
        name: str,
        profile: ProviderProfile,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.name = name
        self.family = profile.family
        self.default_model = profile.default_model
        self.profile = profile
        self._transport = transport

    def complete(
        self,
        messages: list[ModelMessage],
        *,
        model: str | None = None,
        temperature: float = 0.0,
        max_tokens: int = 2048,
    ) -> ModelResponse:
        target_model = model or self.default_model
        url = f"{self.profile.base_url.rstrip('/')}/chat/completions"
        headers = {"Content-Type": "application/json"}
        api_key = self.profile.resolve_api_key()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        payload = {
            "model": target_model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        with httpx.Client(transport=self._transport, timeout=self.profile.timeout_s) as client:
            resp = client.post(url, json=payload, headers=headers)
        resp.raise_for_status()
        data = resp.json()
        text = data["choices"][0]["message"]["content"]
        usage = data.get("usage") or {}
        return ModelResponse(
            provider_name=self.name,
            family=self.family,
            model=target_model,
            content=text,
            usage={
                "prompt_tokens": int(usage.get("prompt_tokens", 0)),
                "completion_tokens": int(usage.get("completion_tokens", 0)),
            },
            raw=data,
        )


class AnthropicCompatProvider:
    """Adapter for Anthropic Claude & Anthropic-compatible APIs."""

    def __init__(
        self,
        name: str,
        profile: ProviderProfile,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.name = name
        self.family = profile.family
        self.default_model = profile.default_model
        self.profile = profile
        self._transport = transport

    def complete(
        self,
        messages: list[ModelMessage],
        *,
        model: str | None = None,
        temperature: float = 0.0,
        max_tokens: int = 2048,
    ) -> ModelResponse:
        target_model = model or self.default_model
        url = f"{self.profile.base_url.rstrip('/')}/v1/messages"
        api_key = self.profile.resolve_api_key()
        headers = {
            "Content-Type": "application/json",
            "anthropic-version": "2023-06-01",
        }
        if api_key:
            headers["x-api-key"] = api_key

        system_parts = [m.content for m in messages if m.role == "system"]
        chat_msgs = [{"role": m.role, "content": m.content} for m in messages if m.role != "system"]
        payload: dict[str, Any] = {
            "model": target_model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": chat_msgs,
        }
        if system_parts:
            payload["system"] = "\n\n".join(system_parts)

        with httpx.Client(transport=self._transport, timeout=self.profile.timeout_s) as client:
            resp = client.post(url, json=payload, headers=headers)
        resp.raise_for_status()
        data = resp.json()
        blocks = data.get("content") or []
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        usage = data.get("usage") or {}
        return ModelResponse(
            provider_name=self.name,
            family=self.family,
            model=target_model,
            content=text,
            usage={
                "prompt_tokens": int(usage.get("input_tokens", 0)),
                "completion_tokens": int(usage.get("output_tokens", 0)),
            },
            raw=data,
        )


def build_provider_from_profile(name: str, profile: ProviderProfile) -> ModelProvider:
    if profile.api_format == "anthropic":
        return AnthropicCompatProvider(name, profile)
    return OpenAICompatProvider(name, profile)
