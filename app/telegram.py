from __future__ import annotations

import os
from datetime import datetime
from typing import Any

import httpx

from app.analytics import KYIV_TZ, fmt_uah, start_of_day_ts, summarize_transactions
from app.mcc import get_category
from app.monobank import mono_client


def _bot_token() -> str:
    return os.getenv("TELEGRAM_BOT_TOKEN", "").strip()


def _allowed_chat_id() -> str:
    return os.getenv("TELEGRAM_CHAT_ID", "").strip()


async def send_telegram_message(chat_id: str | int, text: str) -> None:
    token = _bot_token()
    if not token or not chat_id:
        return
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    async with httpx.AsyncClient(timeout=15.0) as client:
        await client.post(
            url,
            json={
                "chat_id": str(chat_id),
                "text": text,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            },
        )


async def set_telegram_webhook(webhook_url: str) -> dict[str, Any]:
    token = _bot_token()
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN не налаштовано.")
    url = f"https://api.telegram.org/bot{token}/setWebhook"
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(url, json={"url": webhook_url})
        resp.raise_for_status()
        return resp.json()


def format_live_tx_message(tx: dict[str, Any], account_name: str = "Картка") -> str:
    amount = int(tx.get("amount", 0))
    balance = int(tx.get("balance", 0))
    mcc = int(tx.get("mcc", 0))
    desc = tx.get("description", "Операція")
    emoji, category = get_category(mcc)
    dt = datetime.fromtimestamp(int(tx.get("time", 0)), tz=KYIV_TZ).strftime("%H:%M")

    if amount < 0:
        header = f"💸 <b>-{fmt_uah(abs(amount))}</b>"
    else:
        header = f"💰 <b>+{fmt_uah(amount)}</b>"

    lines = [
        f"{header} · {desc}",
        f"{emoji} {category} · 🕒 {dt} ({account_name})",
        f"🏦 Залишок: <b>{fmt_uah(balance)}</b>",
    ]
    cashback = int(tx.get("cashbackAmount", 0))
    if cashback > 0:
        lines.append(f"🎁 Кешбек: +{fmt_uah(cashback)}")
    return "\n".join(lines)


async def handle_telegram_update(update: dict[str, Any]) -> None:
    msg = update.get("message") or update.get("edited_message")
    if not msg:
        return

    chat_id = str(msg.get("chat", {}).get("id", ""))
    text = (msg.get("text") or "").strip()
    if not chat_id or not text:
        return

    allowed = _allowed_chat_id()
    if allowed and chat_id != allowed:
        await send_telegram_message(
            chat_id,
            f"⛔ Доступ обмежено.\nТвій Chat ID: <code>{chat_id}</code>",
        )
        return

    cmd = text.split()[0].lower()

    if cmd in ("/start", "/help"):
        await send_telegram_message(
            chat_id,
            "<b>MonoTrack Bot</b> 🐾\n\n"
            "Команди:\n"
            "/balance — баланс карток і банок\n"
            "/today — витрати за сьогодні\n"
            "/week — витрати за 7 днів\n"
            "/month — витрати за 30 днів\n"
            "/top — топ категорій за місяць\n"
            "/id — показати твій Chat ID",
        )
        return

    if cmd == "/id":
        await send_telegram_message(chat_id, f"Твій Chat ID: <code>{chat_id}</code>")
        return

    try:
        info = await mono_client.get_client_info()
        primary = mono_client.pick_primary_account(info)

        if cmd == "/balance":
            lines = ["🏦 <b>Баланс Monobank</b>\n"]
            for acc in info.get("accounts", []):
                if acc.get("currencyCode") == 980:
                    bal = int(acc.get("balance", 0))
                    limit = int(acc.get("creditLimit", 0))
                    own = bal - limit
                    t = acc.get("type", "card").capitalize()
                    lines.append(f"• {t}: <b>{fmt_uah(bal)}</b> (власні: {fmt_uah(own)})")
            jars = info.get("jars", [])
            if jars:
                lines.append("\n🍯 <b>Банки:</b>")
                for jar in jars[:5]:
                    lines.append(f"• {jar.get('title', 'Банка')}: <b>{fmt_uah(int(jar.get('balance', 0)))}</b>")
            await send_telegram_message(chat_id, "\n".join(lines))
            return

        if not primary:
            await send_telegram_message(chat_id, "Не знайдено жодного рахунку Monobank.")
            return

        if cmd in ("/today", "/week", "/month", "/top"):
            days = 0 if cmd == "/today" else (7 if cmd == "/week" else 30)
            label = "сьогодні" if cmd == "/today" else ("7 днів" if cmd == "/week" else "30 днів")
            items = await mono_client.get_statement(primary["id"], start_of_day_ts(days))
            summary = summarize_transactions(items)

            lines = [
                f"📊 <b>Витрати за {label}</b>\n",
                f"💸 Витрачено: <b>{fmt_uah(summary['spentKopecks'])}</b>",
                f"💰 Надходження: <b>{fmt_uah(summary['incomeKopecks'])}</b>",
                f"🧾 Операцій: {summary['txCount']}",
            ]

            if summary["categories"]:
                lines.append("\n<b>Топ категорій:</b>")
                for cat in summary["categories"][:6]:
                    lines.append(
                        f"{cat['emoji']} {cat['category']}: <b>{fmt_uah(cat['amount'])}</b> ({cat['percent']}%)"
                    )

            await send_telegram_message(chat_id, "\n".join(lines))
            return

        await send_telegram_message(chat_id, "Невідома команда. Напиши /help")
    except Exception as exc:
        await send_telegram_message(chat_id, f"⚠️ Помилка: <code>{exc}</code>")
