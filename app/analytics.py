from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.mcc import get_category

KYIV_TZ = ZoneInfo("Europe/Kyiv")


def fmt_uah(kopecks: int) -> str:
    value = kopecks / 100.0
    return f"{value:,.2f}".replace(",", " ") + " ₴"


def summarize_transactions(items: list[dict[str, Any]]) -> dict[str, Any]:
    spent_kopecks = 0
    income_kopecks = 0
    by_category: dict[str, dict[str, Any]] = {}
    enriched: list[dict[str, Any]] = []

    for tx in items:
        amount = int(tx.get("amount", 0))
        mcc = int(tx.get("mcc", 0))
        emoji, category = get_category(mcc)
        ts = int(tx.get("time", 0))
        dt = datetime.fromtimestamp(ts, tz=KYIV_TZ)

        if amount < 0:
            abs_amt = abs(amount)
            spent_kopecks += abs_amt
            if category not in by_category:
                by_category[category] = {"category": category, "emoji": emoji, "amount": 0, "count": 0}
            by_category[category]["amount"] += abs_amt
            by_category[category]["count"] += 1
        elif amount > 0:
            income_kopecks += amount

        enriched.append({
            "id": tx.get("id", ""),
            "time": ts,
            "timeFormatted": dt.strftime("%d.%m %H:%M"),
            "description": tx.get("description", "Операція"),
            "amount": amount,
            "amountUah": amount / 100.0,
            "balance": tx.get("balance", 0),
            "mcc": mcc,
            "emoji": emoji,
            "category": category,
            "cashbackAmount": tx.get("cashbackAmount", 0),
        })

    categories = sorted(by_category.values(), key=lambda x: x["amount"], reverse=True)
    for c in categories:
        c["percent"] = round((c["amount"] / spent_kopecks * 100), 1) if spent_kopecks > 0 else 0.0
        c["amountUah"] = c["amount"] / 100.0

    return {
        "spentKopecks": spent_kopecks,
        "spentUah": spent_kopecks / 100.0,
        "incomeKopecks": income_kopecks,
        "incomeUah": income_kopecks / 100.0,
        "txCount": len(items),
        "categories": categories,
        "transactions": enriched,
    }


def start_of_day_ts(days_ago: int = 0) -> int:
    now = datetime.now(KYIV_TZ)
    target = (now - timedelta(days=days_ago)).replace(hour=0, minute=0, second=0, microsecond=0)
    return int(target.timestamp())
