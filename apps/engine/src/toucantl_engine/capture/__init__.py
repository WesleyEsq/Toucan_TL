# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Screen and window capture protocols."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from toucantl_engine.core.types import CaptureFrame, NormalizedRect


@dataclass(frozen=True, slots=True)
class CaptureSourceInfo:
    """Metadata describing an available monitor or window capture source."""

    id: str
    label: str
    is_window: bool


class CaptureSource(Protocol):
    """Platform-abstracted screen/window capture port."""

    async def list_sources(self) -> list[CaptureSourceInfo]: ...

    async def capture_once(self, source_id: str, region: NormalizedRect) -> CaptureFrame: ...
