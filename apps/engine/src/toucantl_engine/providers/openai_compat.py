"""OpenAI-compatible Chat Completions adapter (Ollama, LM Studio, llama-server, BYOK clouds)."""

from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.request
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlparse

from toucantl_engine.core.errors import ProviderError
from toucantl_engine.core.prompt import build_translation_messages, parse_translation_array
from toucantl_engine.core.types import SecretString
from toucantl_engine.providers import (
    ProviderCapabilities,
    TranslationRequest,
    TranslationResult,
    UsageReport,
    UsageUnit,
)

PostJsonFn = Callable[[str, dict[str, str], dict[str, Any], float], Awaitable[tuple[int, str]]]


def normalize_chat_endpoint(base_url: str) -> str:
    """Validate and normalize an OpenAI-compatible base URL to `/chat/completions`."""
    cleaned = base_url.strip().rstrip("/")
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ProviderError(
            "provider base URL must start with http:// or https://",
            code="invalid_base_url",
        )
    if cleaned.endswith("/chat/completions"):
        return cleaned
    return f"{cleaned}/chat/completions"


def is_loopback_url(base_url: str) -> bool:
    """Return True when the URL points strictly at localhost / loopback."""
    host = (urlparse(base_url.strip()).hostname or "").lower()
    return host in {"localhost", "127.0.0.1", "::1"}


class OpenAiCompatProvider:
    """TranslationProvider speaking `/v1/chat/completions` over pooled httpx (or urllib)."""

    def __init__(
        self,
        *,
        provider_id: str,
        base_url: str,
        model: str,
        api_key: SecretString | None = None,
        timeout_s: float = 20.0,
        post_json: PostJsonFn | None = None,
    ) -> None:
        trimmed_model = model.strip()
        if not trimmed_model:
            raise ProviderError("model name cannot be empty", code="invalid_model")

        self._endpoint = normalize_chat_endpoint(base_url)
        self._model = trimmed_model
        self._api_key = api_key
        self._timeout_s = max(1.0, min(120.0, timeout_s))
        self._custom_post = post_json
        self._httpx_client: Any = None
        self._capabilities = ProviderCapabilities(
            id=provider_id,
            supports_context=False,
            supports_vision=False,
            supports_streaming=False,
            supports_cancellation=True,
            usage_unit=UsageUnit.TOKENS,
        )

    @property
    def capabilities(self) -> ProviderCapabilities:
        return self._capabilities

    @property
    def endpoint(self) -> str:
        return self._endpoint

    async def aclose(self) -> None:
        """Close pooled HTTP connections when owned by this adapter."""
        if self._httpx_client is not None:
            client = self._httpx_client
            self._httpx_client = None
            await client.aclose()

    async def translate(self, request: TranslationRequest) -> TranslationResult:
        if not request.blocks:
            return TranslationResult(
                session_id=request.session_id,
                seq_id=request.seq_id,
                translated_blocks=(),
                usage=UsageReport(unit=UsageUnit.TOKENS, amount=0),
            )

        system_msg, user_msg = build_translation_messages(
            source_lang=request.source_lang,
            target_lang=request.target_lang,
            texts=[b.text for b in request.blocks],
        )

        body: dict[str, Any] = {
            "model": self._model,
            "temperature": 0.1,
            "messages": [system_msg.to_dict(), user_msg.to_dict()],
        }
        headers = {"Content-Type": "application/json"}
        if self._api_key is not None:
            raw_key = self._api_key.expose_secret().strip()
            if raw_key:
                headers["Authorization"] = f"Bearer {raw_key}"

        status_code, raw_text = await self._send_post(headers, body)
        _raise_for_status(status_code)

        translated, token_count = _parse_chat_completion(
            raw_text, expected_count=len(request.blocks)
        )
        return TranslationResult(
            session_id=request.session_id,
            seq_id=request.seq_id,
            translated_blocks=translated,
            usage=UsageReport(
                unit=UsageUnit.TOKENS if token_count is not None else UsageUnit.UNAVAILABLE,
                amount=token_count,
            ),
        )

    async def _send_post(self, headers: dict[str, str], body: dict[str, Any]) -> tuple[int, str]:
        if self._custom_post is not None:
            return await self._custom_post(self._endpoint, headers, body, self._timeout_s)

        httpx_mod = _try_import_httpx()
        if httpx_mod is not None:
            if self._httpx_client is None:
                self._httpx_client = httpx_mod.AsyncClient(timeout=self._timeout_s)
            try:
                resp = await self._httpx_client.post(self._endpoint, headers=headers, json=body)
                return int(resp.status_code), resp.text
            except httpx_mod.TimeoutException as exc:
                raise ProviderError("translation request timed out", code="timeout") from exc
            except httpx_mod.HTTPError as exc:
                raise ProviderError(
                    f"unable to reach translation server: {type(exc).__name__}",
                    code="network_error",
                ) from exc

        return await asyncio.to_thread(
            _urllib_post_json, self._endpoint, headers, body, self._timeout_s
        )


def _try_import_httpx() -> Any | None:
    try:
        import httpx  # type: ignore[import-not-found]
    except ImportError:
        return None
    return httpx


def _urllib_post_json(
    url: str,
    headers: dict[str, str],
    body: dict[str, Any],
    timeout_s: float,
) -> tuple[int, str]:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            return int(resp.status), resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        body_text = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        return int(exc.code), body_text
    except TimeoutError as exc:
        raise ProviderError("translation request timed out", code="timeout") from exc
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, TimeoutError):
            raise ProviderError("translation request timed out", code="timeout") from exc
        raise ProviderError(
            "unable to reach translation server",
            code="network_error",
        ) from exc


def _raise_for_status(status_code: int) -> None:
    if 200 <= status_code < 300:
        return
    if status_code in {401, 403}:
        raise ProviderError(
            "translation provider rejected the API key",
            code="auth_failed",
        )
    if status_code == 404:
        raise ProviderError(
            "translation endpoint or model was not found",
            code="model_not_found",
        )
    if status_code == 429:
        raise ProviderError(
            "translation provider rate limit reached",
            code="rate_limited",
        )
    if status_code >= 500:
        raise ProviderError(
            f"translation provider returned HTTP {status_code}",
            code="upstream_error",
        )
    raise ProviderError(
        f"translation provider returned HTTP {status_code}",
        code="provider_error",
    )


def _parse_chat_completion(
    raw_text: str, *, expected_count: int
) -> tuple[tuple[str, ...], int | None]:
    try:
        payload = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ProviderError(
            f"provider returned malformed JSON: {exc.msg}",
            code="malformed_response",
        ) from exc

    if not isinstance(payload, dict):
        raise ProviderError("provider response must be a JSON object", code="malformed_response")

    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ProviderError("provider response missing choices", code="malformed_response")

    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str):
        raise ProviderError("provider response missing message content", code="malformed_response")

    usage = payload.get("usage")
    token_count: int | None = None
    if isinstance(usage, dict):
        raw_total = usage.get("total_tokens")
        if isinstance(raw_total, int) and not isinstance(raw_total, bool) and raw_total >= 0:
            token_count = raw_total

    translated = parse_translation_array(content, expected_count=expected_count)
    return translated, token_count
