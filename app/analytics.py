from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from app.limits import (
    KYIV_TZ,
    WEEKDAY_KEYS,
    WEEKDAY_LABELS,
    get_limit_for_dt,
    load_budget_settings,
    load_limits,
)
from app.mcc import get_category

SUBSCRIPTION_MCCS = {4814, 4816, 4899, 5734, 5815, 5816, 5817, 5818}
SUBSCRIPTION_KEYWORDS = (
    "spotify", "netflix", "youtube", "apple", "icloud", "google", "openai",
    "chatgpt", "patreon", "telegram", "megogo", "kyivstar", "vodafone",
    "lifecell", "playstation", "xbox", "steam", "adobe", "notion", "figma",
)


INTERNAL_TRANSFER_MARKERS = (
    "поповнення «",
    "зняття банки",
    "часткове зняття банки",
    "з білої картки",
    "на білу картку",
    "з чорної картки",
    "на чорну картку",
    "між власними",
)


def is_internal_transfer(tx: dict[str, Any]) -> bool:
    desc = (tx.get("description") or "").strip().lower()
    return any(marker in desc for marker in INTERNAL_TRANSFER_MARKERS)


def filter_clean_transactions(items: list[dict[str, Any]], clean_only: bool = True) -> list[dict[str, Any]]:
    if not clean_only:
        return items
    return [tx for tx in items if not is_internal_transfer(tx)]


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
        "subscriptions": detect_subscriptions(items),
        "transactions": enriched,
    }


def detect_subscriptions(items: list[dict[str, Any]]) -> dict[str, Any]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for tx in items:
        amount = int(tx.get("amount", 0))
        if amount >= 0:
            continue
        desc = (tx.get("description") or "").strip()
        mcc = int(tx.get("mcc", 0))
        low = desc.lower()
        is_known = (mcc in SUBSCRIPTION_MCCS) or any(k in low for k in SUBSCRIPTION_KEYWORDS)
        grouped[desc].append({
            "amount": abs(amount),
            "time": int(tx.get("time", 0)),
            "mcc": mcc,
            "known": is_known,
        })

    subs: list[dict[str, Any]] = []
    for desc, txs in grouped.items():
        known = any(t["known"] for t in txs)
        # Detect if known subscription service OR same amount repeats on different days
        amounts = [t["amount"] for t in txs]
        days_set = {datetime.fromtimestamp(t["time"], tz=KYIV_TZ).date() for t in txs}
        repeated_same_amt = len(days_set) >= 2 and len(set(amounts)) == 1
        if not (known or repeated_same_amt):
            continue

        latest = max(txs, key=lambda t: t["time"])
        emoji, _ = get_category(latest["mcc"])
        amt_uah = round(latest["amount"] / 100.0, 2)
        dt = datetime.fromtimestamp(latest["time"], tz=KYIV_TZ)
        subs.append({
            "name": desc,
            "emoji": emoji,
            "amountUah": amt_uah,
            "count": len(txs),
            "lastDate": dt.strftime("%d.%m"),
        })

    subs.sort(key=lambda s: s["amountUah"], reverse=True)
    monthly_total = round(sum(s["amountUah"] for s in subs), 2)
    return {
        "items": subs,
        "monthlyTotalUah": monthly_total,
        "yearlyTotalUah": round(monthly_total * 12, 2),
    }


def compute_budget_plan(
    own_funds_uah: float,
    clean_items: list[dict[str, Any]] | None = None,
    settings: dict[str, Any] | None = None,
    cash_uah: float = 0.0,
) -> dict[str, Any]:
    cfg = settings or load_budget_settings()
    wd_key = cfg["allowanceWeekday"]
    end_wd_key = cfg.get("endWeekday", "fri")
    weekly_uah = float(cfg["weeklyAllowanceUah"])
    target_save_uah = float(cfg["targetSaveUah"])

    now = datetime.now(KYIV_TZ).date()
    target_wd = WEEKDAY_KEYS.index(wd_key)
    days_since_start = (now.weekday() - target_wd) % 7
    week_start_date = now - timedelta(days=days_since_start)
    week_start_ts = int(
        datetime(week_start_date.year, week_start_date.month, week_start_date.day, tzinfo=KYIV_TZ).timestamp()
    )

    end_wd = WEEKDAY_KEYS.index(end_wd_key)
    days_to_end = (end_wd - now.weekday()) % 7
    days_left = days_to_end + 1  # inclusive of end day (e.g. Friday)
    end_date = now + timedelta(days=days_to_end)

    spent_this_week = 0.0
    if clean_items:
        spent_this_week = round(
            sum(
                abs(int(t.get("amount", 0)))
                for t in clean_items
                if int(t.get("amount", 0)) < 0 and int(t.get("time", 0)) >= week_start_ts
            )
            / 100.0,
            2,
        )

    total_funds_uah = round(own_funds_uah + cash_uah, 2)
    allowed_week_spend = max(0.0, round(weekly_uah - target_save_uah, 2))
    remaining_by_plan = round(allowed_week_spend - spent_this_week, 2)
    available_uah = max(0.0, round(min(remaining_by_plan, total_funds_uah - target_save_uah), 2))
    if remaining_by_plan < 0:
        available_uah = 0.0
    daily_safe_uah = round(available_uah / max(1, days_left), 2)
    projected_end_save = round(weekly_uah - spent_this_week, 2)

    return {
        "allowanceWeekday": wd_key,
        "allowanceLabel": WEEKDAY_LABELS.get(wd_key, wd_key),
        "endWeekday": end_wd_key,
        "endLabel": WEEKDAY_LABELS.get(end_wd_key, end_wd_key),
        "weeklyAllowanceUah": weekly_uah,
        "targetSaveUah": target_save_uah,
        "cashUah": round(cash_uah, 2),
        "totalFundsUah": total_funds_uah,
        "spentThisWeekUah": spent_this_week,
        "nextResetDate": end_date.strftime("%d.%m"),
        "daysLeft": days_left,
        "availableUah": available_uah,
        "dailySafeUah": daily_safe_uah,
        "projectedEndSaveUah": projected_end_save,
        "onTrack": remaining_by_plan >= 0,
    }


def compute_comparison(
    all_items: list[dict[str, Any]], days: int
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Filter current period items and compare spending against the previous period."""
    if days == 0:
        cur_start = start_of_day_ts(0)
        prev_start = start_of_day_ts(1)
        label = "учора"
    elif days == 7:
        cur_start = start_of_day_ts(7)
        prev_start = start_of_day_ts(14)
        label = "попередні 7 днів"
    else:
        # Within a 30-day statement window, compare last 15 days vs previous 15 days
        cur_items = all_items
        mid_ts = start_of_day_ts(15)
        cur_half = sum(abs(int(t.get("amount", 0))) for t in all_items if int(t.get("amount", 0)) < 0 and int(t.get("time", 0)) >= mid_ts) / 100.0
        prev_half = sum(abs(int(t.get("amount", 0))) for t in all_items if int(t.get("amount", 0)) < 0 and int(t.get("time", 0)) < mid_ts) / 100.0
        diff_pct = round(((cur_half - prev_half) / prev_half) * 100, 1) if prev_half > 0 else None
        return cur_items, {
            "label": "попередні 15 днів",
            "currentUah": round(cur_half, 2),
            "previousUah": round(prev_half, 2),
            "diffPct": diff_pct,
        }

    cur_items = [t for t in all_items if int(t.get("time", 0)) >= cur_start]
    prev_items = [t for t in all_items if prev_start <= int(t.get("time", 0)) < cur_start]
    cur_spent = sum(abs(int(t.get("amount", 0))) for t in cur_items if int(t.get("amount", 0)) < 0) / 100.0
    prev_spent = sum(abs(int(t.get("amount", 0))) for t in prev_items if int(t.get("amount", 0)) < 0) / 100.0
    diff_pct = round(((cur_spent - prev_spent) / prev_spent) * 100, 1) if prev_spent > 0 else None

    return cur_items, {
        "label": label,
        "currentUah": round(cur_spent, 2),
        "previousUah": round(prev_spent, 2),
        "diffPct": diff_pct,
    }


def start_of_day_ts(days_ago: int = 0) -> int:
    now = datetime.now(KYIV_TZ)
    target = (now - timedelta(days=days_ago)).replace(hour=0, minute=0, second=0, microsecond=0)
    return int(target.timestamp())
