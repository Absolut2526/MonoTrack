from __future__ import annotations

import os
from typing import Any

import httpx

GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
_cached_model: str | None = None


async def _get_candidate_models(client: httpx.AsyncClient, api_key: str) -> list[str]:
    if _cached_model:
        return [_cached_model]

    resp = await client.get(f"{GEMINI_BASE}/models?key={api_key}")
    if resp.status_code != 200:
        try:
            err_msg = resp.json().get("error", {}).get("message", f"HTTP {resp.status_code}")
        except Exception:
            err_msg = f"HTTP {resp.status_code}"
        raise RuntimeError(f"Gemini ListModels ({resp.status_code}): {err_msg}")

    models = resp.json().get("models", [])
    supported = [
        m.get("name", "")
        for m in models
        if "generateContent" in m.get("supportedGenerationMethods", [])
    ]
    if not supported:
        raise RuntimeError("Для цього GEMINI_API_KEY не знайдено жодної моделі з generateContent.")

    excluded = ("tts", "audio", "image", "embedding", "aqa", "robotics", "computer-use")
    text_models = [
        name for name in supported
        if not any(tag in name.lower() for tag in excluded)
    ] or supported

    # Sort newest flash models first, with explicit preference for 3.5 / 3.x
    preferred_order = [
        "models/gemini-3.5-flash-lite",
        "models/gemini-3.5-flash",
        "models/gemini-3-flash-lite",
        "models/gemini-3-flash",
        "models/gemini-2.5-flash-lite",
        "models/gemini-2.5-flash",
        "models/gemini-2.0-flash",
    ]
    ordered: list[str] = [m for m in preferred_order if m in text_models]
    flash_rest = sorted(
        [m for m in text_models if "flash" in m.lower() and m not in ordered],
        reverse=True,
    )
    other_rest = [m for m in text_models if m not in ordered and m not in flash_rest]
    return ordered + flash_rest + other_rest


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
        f"Щотижневий бюджет до {bp.get('allowanceLabel', 'Пн')} ({bp.get('nextPaydayDate', '—')}): "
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
            "Зроби короткий, живий і чесний фінансовий аналіз українською мовою (враховуй, що це студент зі щотижневим бюджетом від батьків, без зарплати):\n"
            "1. Головний інсайт (де найбільше непомітно зливаються гроші).\n"
            "2. 3 конкретні поради з цифрами, як оптимізувати витрати.\n"
            "3. Короткий прогноз до наступного поповнення на тиждень.\n"
            "Пиши лаконічно, без води, можна з кількома емодзі."
        )

    prompt = (
        "Ти — особистий фінансовий AI-радник у додатку MonoTrack для студента.\n"
        "Ось зведена статистика витрат користувача (без персональних даних):\n"
        f"{context}\n"
        f"{task}"
    )

    global _cached_model
    data: dict[str, Any] | None = None
    last_err = "Невідома помилка Gemini API"

    async with httpx.AsyncClient(timeout=25.0) as client:
        candidates_models = await _get_candidate_models(client, api_key)
        for model_name in candidates_models:
            resp = await client.post(
                f"{GEMINI_BASE}/{model_name}:generateContent?key={api_key}",
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": 0.6, "maxOutputTokens": 700},
                },
            )
            if resp.status_code == 200:
                _cached_model = model_name
                data = resp.json()
                break
            try:
                err_msg = resp.json().get("error", {}).get("message", f"HTTP {resp.status_code}")
            except Exception:
                err_msg = f"HTTP {resp.status_code}"
            last_err = f"Gemini ({model_name}): {resp.status_code} — {err_msg}"
            if resp.status_code not in (400, 404):
                break

    if data is None:
        _cached_model = None
        raise RuntimeError(last_err)

    candidates = data.get("candidates", [])
    if not candidates:
        raise RuntimeError("Gemini не повернув відповідь.")
    parts = candidates[0].get("content", {}).get("parts", [])
    text = "".join(p.get("text", "") for p in parts).strip()
    if not text:
        raise RuntimeError("Порожня відповідь від Gemini.")
    return text
