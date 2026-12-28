# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Local persistence protocols for durable glossaries and OS keyring secrets."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from toucantl_engine.core.types import SecretString


@dataclass(frozen=True, slots=True)
class GlossaryEntry:
    """User-confirmed glossary entry scoped to a game or reading profile."""

    id: str
    profile_id: str
    source_term: str
    target_term: str
    note: str | None = None


class GlossaryRepository(Protocol):
    """Repository port for durable user-confirmed character names and terminology."""

    def list_by_profile(self, profile_id: str) -> list[GlossaryEntry]: ...

    def upsert(self, entry: GlossaryEntry) -> None: ...

    def delete(self, entry_id: str) -> None: ...


class SecretStore(Protocol):
    """OS-backed credential storage port (Windows Credential Manager / Linux SecretService)."""

    def get_secret(self, service: str, key: str) -> SecretString | None: ...

    def set_secret(self, service: str, key: str, secret: SecretString) -> None: ...

    def delete_secret(self, service: str, key: str) -> None: ...
