# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""OS-backed secret store adapter (`keyring`) plus in-memory fake for tests."""

from __future__ import annotations

from typing import Any

from toucantl_engine.core.errors import StorageError
from toucantl_engine.core.types import SecretString

DEFAULT_KEYRING_SERVICE = "net.cloudcanopy.toucantl"
API_KEY_ACCOUNT = "translation_api_key"


def _import_keyring() -> Any:
    try:
        import keyring  # type: ignore[import-not-found]
    except ImportError as exc:
        raise StorageError(
            "OS keyring support requires `keyring`. Install with `pip install -e '.[translate]'`.",
            code="keyring_missing",
        ) from exc
    return keyring


class KeyringSecretStore:
    """Stores credentials strictly in the OS keychain (never plaintext JSON files)."""

    def get_secret(self, service: str, key: str) -> SecretString | None:
        kr = _import_keyring()
        try:
            raw = kr.get_password(service, key)
        except Exception as exc:
            raise StorageError(f"failed to read OS keyring: {exc}", code="keyring_error") from exc
        if raw is None or not str(raw):
            return None
        return SecretString(str(raw))

    def set_secret(self, service: str, key: str, secret: SecretString) -> None:
        kr = _import_keyring()
        try:
            kr.set_password(service, key, secret.expose_secret())
        except Exception as exc:
            raise StorageError(f"failed to write OS keyring: {exc}", code="keyring_error") from exc

    def delete_secret(self, service: str, key: str) -> None:
        kr = _import_keyring()
        try:
            kr.delete_password(service, key)
        except Exception:
            # Treat missing credentials on delete as already cleared.
            return


class InMemorySecretStore:
    """Process-local fake secret store for deterministic offline tests."""

    def __init__(self) -> None:
        self._items: dict[tuple[str, str], SecretString] = {}

    def get_secret(self, service: str, key: str) -> SecretString | None:
        return self._items.get((service, key))

    def set_secret(self, service: str, key: str, secret: SecretString) -> None:
        self._items[(service, key)] = secret

    def delete_secret(self, service: str, key: str) -> None:
        self._items.pop((service, key), None)
