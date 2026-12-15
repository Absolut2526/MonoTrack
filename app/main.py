from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.ai_advisor import analyze_finances, has_ai_key
from app.analytics import (
    compute_budget_plan,
    compute_comparison,
    filter_clean_transactions,
    start_of_day_ts,
    summarize_transactions,
)
from app.limits import (
    WEEKDAY_LABELS,
    adjust_cash,
    load_budget_settings,
    load_cash,
    load_limits,
    save_budget_settings,
    save_limits,
    set_cash,
)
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
    clean: bool = Query(default=True),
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

        fetch_days = 1 if days == 0 else (14 if days == 7 else 30)
        raw_items = await mono_client.get_statement(primary["id"], start_of_day_ts(fetch_days), force=force)
        filtered_items = filter_clean_transactions(raw_items, clean_only=clean)
        cur_items, comparison = compute_comparison(filtered_items, days)
        summary = summarize_transactions(cur_items, days=days)
        summary["comparison"] = comparison
        own_funds_uah = (int(primary.get("balance", 0)) - int(primary.get("creditLimit", 0))) / 100.0
        cash_uah = load_cash()
        budget_plan = compute_budget_plan(own_funds_uah, clean_items=filtered_items, cash_uah=cash_uah)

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
            "budgetPlan": budget_plan,
            "cashUah": load_cash(),
            "aiConfigured": has_ai_key(),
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


@app.get("/api/budget")
async def get_budget(x_dashboard_key: str | None = Header(default=None)) -> JSONResponse:
    _check_dashboard_auth(x_dashboard_key)
    return JSONResponse({"budget": load_budget_settings()})


@app.post("/api/budget")
async def update_budget(
    request: Request,
    x_dashboard_key: str | None = Header(default=None),
) -> JSONResponse:
    _check_dashboard_auth(x_dashboard_key)
    payload: dict[str, Any] = await request.json()
    saved = save_budget_settings(
        allowance_weekday=str(payload.get("allowanceWeekday", "mon")),
        weekly_allowance_uah=float(payload.get("weeklyAllowanceUah", 1200)),
        target_save_uah=float(payload.get("targetSaveUah", 500)),
        end_weekday=str(payload.get("endWeekday", "fri")),
    )
    return JSONResponse({"ok": True, "budget": saved})


@app.get("/api/cash")
async def get_cash(x_dashboard_key: str | None = Header(default=None)) -> JSONResponse:
    _check_dashboard_auth(x_dashboard_key)
    return JSONResponse({"cashUah": load_cash()})


@app.post("/api/cash")
async def update_cash(
    request: Request,
    x_dashboard_key: str | None = Header(default=None),
) -> JSONResponse:
    _check_dashboard_auth(x_dashboard_key)
    payload: dict[str, Any] = await request.json()
    if "set" in payload:
        cash = set_cash(float(payload["set"]))
    else:
        cash = adjust_cash(float(payload.get("delta", 0)))
    return JSONResponse({"ok": True, "cashUah": cash})


@app.post("/api/ai-analyze")
async def ai_analyze(
    request: Request,
    x_dashboard_key: str | None = Header(default=None),
) -> JSONResponse:
    _check_dashboard_auth(x_dashboard_key)
    payload: dict[str, Any] = await request.json()
    days = int(payload.get("days", 30))
    clean = bool(payload.get("clean", True))
    question = str(payload.get("question", "")).strip()

    try:
        info = await mono_client.get_client_info()
        primary = mono_client.pick_primary_account(info)
        if not primary:
            raise HTTPException(status_code=404, detail="Чорну картку Monobank не знайдено.")

        fetch_days = 1 if days == 0 else (14 if days == 7 else 30)
        raw_items = await mono_client.get_statement(primary["id"], start_of_day_ts(fetch_days))
        filtered_items = filter_clean_transactions(raw_items, clean_only=clean)
        cur_items, comparison = compute_comparison(filtered_items, days)
        summary = summarize_transactions(cur_items, days=days)
        summary["comparison"] = comparison
        own_funds_uah = (int(primary.get("balance", 0)) - int(primary.get("creditLimit", 0))) / 100.0
        cash_uah = load_cash()
        budget_plan = compute_budget_plan(own_funds_uah, clean_items=filtered_items, cash_uah=cash_uah)

        advice = await analyze_finances(summary, budget_plan, own_funds_uah, days, question)
        return JSONResponse({"ok": True, "advice": advice})
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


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
