from __future__ import annotations

import os
from typing import Any

import httpx

GEMINI_MODELS = [
    "gemini-2.5-flash",
    "gemini-2.0-flash",
    "gemini-2.0-flash-lite",
    "gemini-1.5-flash",
]


def has_ai_key() -> bool:
    return bool(os.getenv("GEMINI_API_KEY", "").strip())


def _build_financial_context(
    summary: dict[str, Any],
    budget_plan: dict[str, Any] | None,
    own_funds_uah: float,
    days: int,
) -> str:
    period_label = "сьогодні" if days == 0 else f"останні {days} днів"
    cats = ", ".join(
        f"{c['category']}: {c['amountUah']:.0f} ₴ ({c['percent']}%)"
        for c in summary.get("categories", [])[:8]
    ) or "немає"
    merchants = ", ".join(
        f"{m['name']}: {m['amountUah']:.0f} ₴ ({m['count']}x)"
        for m in summary.get("merchants", [])[:7]
    ) or "немає"
    subs_data = summary.get("subscriptions", {})
    subs = ", ".join(
        f"{s['name']}: {s['amountUah']:.0f} ₴"
        for s in subs_data.get("items", [])[:6]
    ) or "немає"

    cmp = summary.get("comparison") or {}
    cmp_text = (
        f"{cmp['diffPct']}% порівняно з {cmp['label']}"
        if cmp.get("diffPct") is not None
        else "немає даних"
    )
    today = summary.get("today", {})
    bp = budget_plan or {}

    return (
        f"Період: {period_label}\n"
        f"Власні кошти на картці: {own_funds_uah:.2f} ₴\n"
        f"Витрачено за період: {summary.get('spentUah', 0):.2f} ₴\n"
        f"Надходження за період: {summary.get('incomeUah', 0):.2f} ₴\n"
        f"Кількість операцій: {summary.get('txCount', 0)}\n"
        f"Динаміка: {cmp_text}\n"
        f"Сьогодні витрачено: {today.get('spentUah', 0):.2f} ₴ при ліміті {today.get('limitUah', 0):.0f} ₴\n"
        f"Бюджет до зарплати ({bp.get('nextPaydayDate', '—')}): "
        f"{bp.get('daysLeft', '—')} дн., безпечно витрачати {bp.get('dailySafeUah', 0):.2f} ₴/день\n"
        f"Категорії витрат: {cats}\n"
        f"Топ місць: {merchants}\n"
        f"Підписки (~{subs_data.get('monthlyTotalUah', 0):.0f} ₴/міс): {subs}\n"
    )


async def analyze_finances(
    summary: dict[str, Any],
    budget_plan: dict[str, Any] | None,
    own_funds_uah: float,
    days: int,
    user_question: str = "",
) -> str:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError(
            "GEMINI_API_KEY не налаштовано. Отримай безкоштовний ключ на aistudio.google.com і додай у змінні середовища на Render."
        )

    context = _build_financial_context(summary, budget_plan, own_funds_uah, days)
    if user_question.strip():
        task = (
            f"Користувач питає: \"{user_question.strip()}\"\n"
            "Дай чітку, дружню та практичну відповідь українською мовою на основі цифр вище (до 8-10 рядків)."
        )
    else:
        task = (
            "Зроби короткий, живий і чесний фінансовий аналіз українською мовою:\n"
            "1. Головний інсайт (де найбільший перекос або що добре).\n"
            "2. 3 конкретні поради з цифрами, як оптимізувати витрати.\n"
            "3. Короткий прогноз до зарплати.\n"
            "Пиши лаконічно, без води, можна з кількома емодзі."
        )

    prompt = (
        "Ти — особистий фінансовий AI-радник у додатку MonoTrack.\n"
        "Ось зведена статистика витрат користувача (без персональних даних):\n"
        f"{context}\n"
        f"{task}"
    )

    data: dict[str, Any] | None = None
    last_err = "Невідома помилка Gemini API"
    async with httpx.AsyncClient(timeout=25.0) as client:
        for model in GEMINI_MODELS:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            resp = await client.post(
                f"{url}?key={api_key}",
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": 0.6, "maxOutputTokens": 700},
                },
            )
            if resp.status_code == 200:
                data = resp.json()
                break
            try:
                err_msg = resp.json().get("error", {}).get("message", resp.text)
            except Exception:
                err_msg = f"HTTP {resp.status_code}"
            last_err = f"Gemini ({model}): {resp.status_code} — {err_msg}"
            if resp.status_code != 404:
                break

    if data is None:
        raise RuntimeError(last_err)

    candidates = data.get("candidates", [])
    if not candidates:
        raise RuntimeError("Gemini не повернув відповідь.")
    parts = candidates[0].get("content", {}).get("parts", [])
    text = "".join(p.get("text", "") for p in parts).strip()
    if not text:
        raise RuntimeError("Порожня відповідь від Gemini.")
    return text
