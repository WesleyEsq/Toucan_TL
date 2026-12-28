# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""OpenAI-compatible Chat Completions adapter over a single persistent httpx HTTP/2 pool."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any, Literal
from urllib.parse import urlparse

from toucantl_engine.core.errors import ProviderError
from toucantl_engine.core.prompt import (
    build_single_line_message,
    build_translation_messages,
    parse_translation_array,
)
from toucantl_engine.core.types import SecretString
from toucantl_engine.providers import (
    ProviderCapabilities,
    TranslationRequest,
    TranslationResult,
    UsageReport,
    UsageUnit,
)

PromptStyle = Literal["batch_json", "single_line"]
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


def _create_httpx_client(timeout_s: float) -> Any:
    try:
        import httpx  # type: ignore[import-not-found]
    except ImportError as exc:
        raise ProviderError(
            "HTTP translation requires `httpx`. Install with `pip install -e '.[translate]'`.",
            code="provider_dependency_missing",
        ) from exc

    limits = httpx.Limits(max_keepalive_connections=4, max_connections=8)
    try:
        return httpx.AsyncClient(http2=True, timeout=timeout_s, limits=limits)
    except ImportError:
        # Fallback cleanly to HTTP/1.1 keep-alive pooling if the optional `h2` package is absent.
        return httpx.AsyncClient(http2=False, timeout=timeout_s, limits=limits)


class OpenAiCompatProvider:
    """TranslationProvider speaking `/v1/chat/completions` over a persistent httpx pool."""

    def __init__(
        self,
        *,
        provider_id: str,
        base_url: str,
        model: str,
        api_key: SecretString | None = None,
        timeout_s: float = 15.0,
        prompt_style: PromptStyle = "batch_json",
        max_concurrency: int = 2,
        post_json: PostJsonFn | None = None,
    ) -> None:
        trimmed_model = model.strip()
        if not trimmed_model:
            raise ProviderError("model name cannot be empty", code="invalid_model")

        self._endpoint = normalize_chat_endpoint(base_url)
        self._model = trimmed_model
        self._api_key = api_key
        self._timeout_s = max(1.0, min(120.0, timeout_s))
        self._prompt_style: PromptStyle = prompt_style
        self._max_concurrency = max(1, min(8, max_concurrency))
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
        """Close the persistent HTTP connection pool owned by this adapter."""
        if self._httpx_client is not None:
            client = self._httpx_client
            self._httpx_client = None
            await client.aclose()

    def _build_headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._api_key is not None:
            raw_key = self._api_key.expose_secret().strip()
            if raw_key:
                headers["Authorization"] = f"Bearer {raw_key}"
        return headers

    async def translate(self, request: TranslationRequest) -> TranslationResult:
        if not request.blocks:
            return TranslationResult(
                session_id=request.session_id,
                seq_id=request.seq_id,
                translated_blocks=(),
                usage=UsageReport(unit=UsageUnit.TOKENS, amount=0),
            )

        headers = self._build_headers()
        if self._prompt_style == "single_line":
            return await self._translate_single_line(request, headers)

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

    async def _translate_single_line(
        self,
        request: TranslationRequest,
        headers: dict[str, str],
    ) -> TranslationResult:
        sem = asyncio.Semaphore(self._max_concurrency)

        async def run_one(text: str) -> tuple[str, int | None]:
            if not text.strip():
                return "", 0
            msg = build_single_line_message(target_lang=request.target_lang, text=text)
            body: dict[str, Any] = {
                "model": self._model,
                "temperature": 0.0,
                "max_tokens": 160,
                "messages": [msg.to_dict()],
            }
            async with sem:
                status_code, raw_text = await self._send_post(headers, body)
            _raise_for_status(status_code)
            content, tokens = _extract_completion_content(raw_text)
            return content.strip(), tokens

        tasks: list[asyncio.Task[tuple[str, int | None]]] = []
        try:
            async with asyncio.TaskGroup() as group:
                for block in request.blocks:
                    tasks.append(group.create_task(run_one(block.text)))
        except* ProviderError as exc_group:
            raise exc_group.exceptions[0] from None
        except* Exception as exc_group:
            raise exc_group.exceptions[0] from None

        pairs = [task.result() for task in tasks]
        translated = tuple(text for text, _ in pairs)
        token_values = [tok for _, tok in pairs]
        total_tokens = (
            sum(t for t in token_values if t is not None)
            if all(t is not None for t in token_values)
            else None
        )
        return TranslationResult(
            session_id=request.session_id,
            seq_id=request.seq_id,
            translated_blocks=translated,
            usage=UsageReport(
                unit=UsageUnit.TOKENS if total_tokens is not None else UsageUnit.UNAVAILABLE,
                amount=total_tokens,
            ),
        )

    async def _send_post(self, headers: dict[str, str], body: dict[str, Any]) -> tuple[int, str]:
        if self._custom_post is not None:
            return await self._custom_post(self._endpoint, headers, body, self._timeout_s)

        if self._httpx_client is None:
            self._httpx_client = _create_httpx_client(self._timeout_s)

        import httpx  # type: ignore[import-not-found]

        try:
            resp = await self._httpx_client.post(self._endpoint, headers=headers, json=body)
            return int(resp.status_code), resp.text
        except httpx.TimeoutException as exc:
            raise ProviderError("translation request timed out", code="timeout") from exc
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"unable to reach translation server: {type(exc).__name__}",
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


def _extract_completion_content(raw_text: str) -> tuple[str, int | None]:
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

    return content, token_count


def _parse_chat_completion(
    raw_text: str, *, expected_count: int
) -> tuple[tuple[str, ...], int | None]:
    content, token_count = _extract_completion_content(raw_text)
    translated = parse_translation_array(content, expected_count=expected_count)
    return translated, token_count
