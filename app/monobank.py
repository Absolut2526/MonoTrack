from __future__ import annotations

import os
import time
from typing import Any

import httpx

MONO_BASE_URL = "https://api.monobank.ua"
UAH_CURRENCY_CODE = 980
CACHE_TTL_SECONDS = 60


class MonobankClient:
    """Async Monobank Open API client with 60s caching to respect rate limits."""

    def __init__(self) -> None:
        self._client_info_cache: tuple[float, dict[str, Any]] | None = None
        self._statement_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}
        self.preferred_card_type: str = os.getenv("MONO_CARD_TYPE", "").strip().lower()

    @property
    def token(self) -> str:
        return os.getenv("MONO_TOKEN", "").strip()

    def _headers(self) -> dict[str, str]:
        if not self.token:
            raise RuntimeError("MONO_TOKEN не налаштовано в змінних середовища.")
        return {"X-Token": self.token}

    async def get_client_info(self, force: bool = False) -> dict[str, Any]:
        now = time.time()
        if not force and self._client_info_cache:
            ts, data = self._client_info_cache
            if now - ts < CACHE_TTL_SECONDS:
                return data

        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(f"{MONO_BASE_URL}/personal/client-info", headers=self._headers())
            resp.raise_for_status()
            data = resp.json()
            self._client_info_cache = (now, data)
            return data

    def pick_primary_account(self, client_info: dict[str, Any]) -> dict[str, Any] | None:
        accounts = [a for a in client_info.get("accounts", []) if a.get("currencyCode") == UAH_CURRENCY_CODE]
        if not accounts:
            all_acc = client_info.get("accounts", [])
            return all_acc[0] if all_acc else None

        if self.preferred_card_type:
            for acc in accounts:
                if acc.get("type", "").lower() == self.preferred_card_type:
                    return acc

        for card_type in ("black", "white", "platinum", "iron"):
            for acc in accounts:
                if acc.get("type", "").lower() == card_type:
                    return acc
        return accounts[0]

    async def get_statement(
        self, account_id: str, from_ts: int, to_ts: int | None = None, force: bool = False
    ) -> list[dict[str, Any]]:
        now = time.time()
        cache_key = f"{account_id}:{from_ts // 300}"
        if not force and cache_key in self._statement_cache:
            ts, data = self._statement_cache[cache_key]
            if now - ts < CACHE_TTL_SECONDS:
                return data

        url = f"{MONO_BASE_URL}/personal/statement/{account_id}/{from_ts}"
        if to_ts is not None:
            url += f"/{to_ts}"

        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.get(url, headers=self._headers())
            resp.raise_for_status()
            data = resp.json()
            self._statement_cache[cache_key] = (now, data)
            return data

    async def set_webhook(self, webhook_url: str) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{MONO_BASE_URL}/personal/webhook",
                headers=self._headers(),
                json={"webHookUrl": webhook_url},
            )
            resp.raise_for_status()
            return {"ok": True, "status": resp.status_code}


mono_client = MonobankClient()
