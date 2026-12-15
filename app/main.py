from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.analytics import start_of_day_ts, summarize_transactions
from app.limits import WEEKDAY_LABELS, load_limits, save_limits
from app.monobank import mono_client
from app.telegram import (
    format_live_tx_message,
    handle_telegram_update,
    send_telegram_message,
    set_telegram_webhook,
)

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(title="MonoTrack — Monobank & Telegram Tracker")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def _check_dashboard_auth(x_dashboard_key: str | None) -> None:
    expected = os.getenv("DASHBOARD_KEY", "").strip()
    if expected and x_dashboard_key != expected:
        raise HTTPException(status_code=401, detail="Невірний ключ доступу (DASHBOARD_KEY).")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
async def health() -> dict[str, bool]:
    return {"ok": True}


@app.get("/api/auth-required")
async def auth_required() -> dict[str, bool]:
    return {"required": bool(os.getenv("DASHBOARD_KEY", "").strip())}


@app.get("/api/dashboard")
async def get_dashboard(
    days: int = Query(default=30, ge=0, le=31),
    force: bool = Query(default=False),
    x_dashboard_key: str | None = Header(default=None),
) -> JSONResponse:
    _check_dashboard_auth(x_dashboard_key)

    if not mono_client.token:
        raise HTTPException(
            status_code=400,
            detail="MONO_TOKEN не налаштовано. Додай токен у змінні середовища на Render або в .env.",
        )

    try:
        info = await mono_client.get_client_info(force=force)
        primary = mono_client.pick_primary_account(info)
        if not primary:
            raise HTTPException(status_code=404, detail="Рахунки Monobank не знайдено.")

        items = await mono_client.get_statement(primary["id"], start_of_day_ts(days), force=force)
        summary = summarize_transactions(items, days=days)

        accounts = [
            {
                "id": acc.get("id"),
                "type": acc.get("type", "card"),
                "balanceUah": int(acc.get("balance", 0)) / 100.0,
                "creditLimitUah": int(acc.get("creditLimit", 0)) / 100.0,
                "currencyCode": acc.get("currencyCode"),
            }
            for acc in info.get("accounts", [])
            if acc.get("currencyCode") == 980
        ]
        jars = [
            {
                "title": j.get("title", "Банка"),
                "balanceUah": int(j.get("balance", 0)) / 100.0,
                "goalUah": int(j.get("goal", 0)) / 100.0 if j.get("goal") else None,
            }
            for j in info.get("jars", [])
        ]

        return JSONResponse({
            "owner": info.get("name", "Monobank User"),
            "days": days,
            "accounts": accounts,
            "jars": jars,
            "limits": load_limits(),
            "weekdayLabels": WEEKDAY_LABELS,
            "summary": summary,
        })
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Помилка Monobank API: {exc}") from exc


@app.get("/api/limits")
async def get_limits(x_dashboard_key: str | None = Header(default=None)) -> JSONResponse:
    _check_dashboard_auth(x_dashboard_key)
    return JSONResponse({"limits": load_limits(), "weekdayLabels": WEEKDAY_LABELS})


@app.post("/api/limits")
async def update_limits(
    request: Request,
    x_dashboard_key: str | None = Header(default=None),
) -> JSONResponse:
    _check_dashboard_auth(x_dashboard_key)
    payload: dict[str, Any] = await request.json()
    saved = save_limits(payload.get("limits", payload))
    return JSONResponse({"ok": True, "limits": saved})


@app.get("/webhook/monobank")
async def monobank_webhook_verify() -> dict[str, bool]:
    # Monobank sends a GET request to verify the webhook URL is reachable.
    return {"ok": True}


@app.post("/webhook/monobank")
async def monobank_webhook_receive(request: Request) -> dict[str, bool]:
    payload: dict[str, Any] = await request.json()
    if payload.get("type") == "StatementItem":
        data = payload.get("data", {})
        tx = data.get("statementItem")
        chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
        if tx and chat_id:
            msg = format_live_tx_message(tx)
            await send_telegram_message(chat_id, msg)
    return {"ok": True}


@app.post("/webhook/telegram")
async def telegram_webhook_receive(request: Request) -> dict[str, bool]:
    update: dict[str, Any] = await request.json()
    await handle_telegram_update(update)
    return {"ok": True}


@app.post("/api/setup-webhooks")
async def setup_webhooks(
    request: Request,
    x_dashboard_key: str | None = Header(default=None),
) -> JSONResponse:
    _check_dashboard_auth(x_dashboard_key)
    base_url = (
        os.getenv("RENDER_EXTERNAL_URL", "").strip()
        or os.getenv("PUBLIC_URL", "").strip()
        or str(request.base_url).rstrip("/")
    ).rstrip("/")

    results: dict[str, Any] = {"baseUrl": base_url}
    if mono_client.token:
        results["monobank"] = await mono_client.set_webhook(f"{base_url}/webhook/monobank")
    if os.getenv("TELEGRAM_BOT_TOKEN", "").strip():
        results["telegram"] = await set_telegram_webhook(f"{base_url}/webhook/telegram")
    return JSONResponse(results)
