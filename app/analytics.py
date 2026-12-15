from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.limits import KYIV_TZ, WEEKDAY_KEYS, get_limit_for_dt, load_limits
from app.mcc import get_category


def fmt_uah(kopecks: int) -> str:
    value = kopecks / 100.0
    return f"{value:,.2f}".replace(",", " ") + " ₴"


def summarize_transactions(items: list[dict[str, Any]], days: int = 30) -> dict[str, Any]:
    spent_kopecks = 0
    income_kopecks = 0
    by_category: dict[str, dict[str, Any]] = {}
    by_merchant: dict[str, dict[str, Any]] = {}
    by_day: dict[str, dict[str, Any]] = {}
    enriched: list[dict[str, Any]] = []
    limits = load_limits()

    # Pre-fill daily buckets so days with 0 spending still appear on the chart
    now_dt = datetime.now(KYIV_TZ)
    num_days = max(1, days if days > 0 else 1)
    if days > 0:
        for d in range(days - 1, -1, -1):
            day_dt = now_dt - timedelta(days=d)
            day_key = day_dt.strftime("%Y-%m-%d")
            _, day_lim = get_limit_for_dt(day_dt, limits)
            by_day[day_key] = {
                "date": day_key,
                "label": day_dt.strftime("%d.%m"),
                "weekday": WEEKDAY_KEYS[day_dt.weekday()],
                "spentUah": 0.0,
                "limitUah": day_lim,
            }

    for tx in items:
        amount = int(tx.get("amount", 0))
        mcc = int(tx.get("mcc", 0))
        emoji, category = get_category(mcc)
        ts = int(tx.get("time", 0))
        dt = datetime.fromtimestamp(ts, tz=KYIV_TZ)
        desc = (tx.get("description") or "Операція").strip()

        if amount < 0:
            abs_amt = abs(amount)
            spent_kopecks += abs_amt
            if category not in by_category:
                by_category[category] = {"category": category, "emoji": emoji, "amount": 0, "count": 0}
            by_category[category]["amount"] += abs_amt
            by_category[category]["count"] += 1

            if desc not in by_merchant:
                by_merchant[desc] = {"name": desc, "emoji": emoji, "amount": 0, "count": 0}
            by_merchant[desc]["amount"] += abs_amt
            by_merchant[desc]["count"] += 1

            day_key = dt.strftime("%Y-%m-%d")
            if day_key not in by_day:
                _, day_lim = get_limit_for_dt(dt, limits)
                by_day[day_key] = {
                    "date": day_key,
                    "label": dt.strftime("%d.%m"),
                    "weekday": WEEKDAY_KEYS[dt.weekday()],
                    "spentUah": 0.0,
                    "limitUah": day_lim,
                }
            by_day[day_key]["spentUah"] = round(by_day[day_key]["spentUah"] + abs_amt / 100.0, 2)
        elif amount > 0:
            income_kopecks += amount

        enriched.append({
            "id": tx.get("id", ""),
            "time": ts,
            "timeFormatted": dt.strftime("%d.%m %H:%M"),
            "description": desc,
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

    merchants = sorted(by_merchant.values(), key=lambda x: x["amount"], reverse=True)[:10]
    for m in merchants:
        m["amountUah"] = m["amount"] / 100.0

    daily = [by_day[k] for k in sorted(by_day.keys())]
    today_key = now_dt.strftime("%Y-%m-%d")
    today_spent = by_day[today_key]["spentUah"] if today_key in by_day else 0.0
    today_wd, today_limit = get_limit_for_dt(now_dt, limits)

    return {
        "spentKopecks": spent_kopecks,
        "spentUah": spent_kopecks / 100.0,
        "incomeKopecks": income_kopecks,
        "incomeUah": income_kopecks / 100.0,
        "txCount": len(items),
        "categories": categories,
        "merchants": merchants,
        "daily": daily,
        "today": {
            "weekday": today_wd,
            "spentUah": today_spent,
            "limitUah": today_limit,
        },
        "transactions": enriched,
    }


def start_of_day_ts(days_ago: int = 0) -> int:
    now = datetime.now(KYIV_TZ)
    target = (now - timedelta(days=days_ago)).replace(hour=0, minute=0, second=0, microsecond=0)
    return int(target.timestamp())
