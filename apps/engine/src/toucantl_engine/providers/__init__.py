# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Translation provider protocol and capability descriptors."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from toucantl_engine.core.types import LanguageCode, OcrBlock, SeqId, SessionId


class UsageUnit(StrEnum):
    TOKENS = "tokens"
    CHARACTERS = "characters"
    GATEWAY_CREDITS = "gateway_credits"
    LOCAL_ESTIMATE = "local_estimate"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class ProviderCapabilities:
    """Declarative capabilities advertised by a translation provider adapter."""

    id: str
    supports_context: bool
    supports_vision: bool
    supports_streaming: bool
    supports_cancellation: bool
    usage_unit: UsageUnit


@dataclass(frozen=True, slots=True)
class TranslationRequest:
    """Source-agnostic translation request dispatched by TranslationSession."""

    session_id: SessionId
    seq_id: SeqId
    source_lang: LanguageCode
    target_lang: LanguageCode
    blocks: tuple[OcrBlock, ...]


@dataclass(frozen=True, slots=True)
class UsageReport:
    """Usage metadata attached to a completed translation response."""

    unit: UsageUnit
    amount: int | None = None
    cache_hit: bool = False


@dataclass(frozen=True, slots=True)
class TranslationResult:
    """Normalized response returned by any translation provider."""

    session_id: SessionId
    seq_id: SeqId
    translated_blocks: tuple[str, ...]
    usage: UsageReport


class TranslationProvider(Protocol):
    """Unified port for BYOK clouds, local OpenAI-compat servers, MT, Vision, and Gateway."""

    @property
    def capabilities(self) -> ProviderCapabilities: ...

    async def translate(self, request: TranslationRequest) -> TranslationResult: ...
