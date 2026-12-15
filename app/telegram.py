from __future__ import annotations

import html
import os
from datetime import datetime
from typing import Any

import httpx

from app.ai_advisor import analyze_finances, suggest_meal
from app.analytics import (
    KYIV_TZ,
    compute_budget_plan,
    compute_comparison,
    detect_subscriptions,
    filter_clean_transactions,
    fmt_uah,
    start_of_day_ts,
    summarize_transactions,
)
from app.limits import WEEKDAY_LABELS, get_limit_for_dt, save_budget_settings
from app.mcc import get_category
from app.monobank import mono_client


def _bot_token() -> str:
    return os.getenv("TELEGRAM_BOT_TOKEN", "").strip()


def _allowed_chat_id() -> str:
    return os.getenv("TELEGRAM_CHAT_ID", "").strip()


def _main_keyboard() -> dict[str, Any]:
    return {
        "keyboard": [
            [{"text": "🏦 Баланс"}, {"text": "📊 Сьогодні"}],
            [{"text": "📅 7 днів"}, {"text": "🗓 30 днів"}],
            [{"text": "🏆 Топ категорій"}, {"text": "🏪 Топ місць"}],
            [{"text": "💰 Бюджет"}, {"text": "🔄 Підписки"}],
            [{"text": "🍔 Хочу поїсти"}, {"text": "✨ ШІ-порада"}],
            [{"text": "🌐 Дашборд"}],
        ],
        "resize_keyboard": True,
        "is_persistent": True,
    }


async def send_telegram_message(
    chat_id: str | int,
    text: str,
    reply_markup: dict[str, Any] | None = None,
) -> None:
    token = _bot_token()
    if not token or not chat_id:
        return
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload: dict[str, Any] = {
        "chat_id": str(chat_id),
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    async with httpx.AsyncClient(timeout=15.0) as client:
        await client.post(url, json=payload)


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

    button_aliases = {
        "🏦 баланс": "/balance",
        "📊 сьогодні": "/today",
        "📅 7 днів": "/week",
        "🗓 30 днів": "/month",
        "🏆 топ категорій": "/top",
        "🏪 топ місць": "/merchants",
        "💰 бюджет": "/budget",
        "🔄 підписки": "/subs",
        "🍔 хочу поїсти": "/eat",
        "✨ ші-порада": "/ai",
        "🌐 дашборд": "/dashboard",
    }
    is_command = text.startswith("/") or (text.lower() in button_aliases)
    cmd = button_aliases.get(text.lower(), text.split()[0].lower())
    kb = _main_keyboard()

    if cmd in ("/start", "/help"):
        await send_telegram_message(
            chat_id,
            "<b>MonoTrack Bot</b> 🐾\n\n"
            "Користуйся кнопками внизу або командами:\n"
            "/balance — баланс карток і банок\n"
            "/today — витрати за сьогодні\n"
            "/week — витрати за 7 днів\n"
            "/month — витрати за 30 днів\n"
            "/top — топ категорій за місяць\n"
            "/id — показати твій Chat ID",
            reply_markup=kb,
        )
        return

    if cmd == "/dashboard":
        dash_url = (
            os.getenv("RENDER_EXTERNAL_URL", "").strip()
            or os.getenv("PUBLIC_URL", "").strip()
        )
        if dash_url:
            await send_telegram_message(
                chat_id,
                f"🌐 <b>Веб-дашборд MonoTrack:</b>\n{dash_url}",
                reply_markup=kb,
            )
        else:
            await send_telegram_message(
                chat_id,
                "🌐 Веб-дашборд доступний за URL твого сервісу на Render.",
                reply_markup=kb,
            )
        return

    if cmd == "/setbudget":
        parts = text.split()
        if len(parts) < 3:
            await send_telegram_message(
                chat_id,
                "Налаштування тижневого бюджету:\n"
                "<code>/setbudget [на_тиждень] [залишити] [день]</code>\n\n"
                "Приклад: <code>/setbudget 1500 300 пн</code>",
                reply_markup=kb,
            )
            return
        try:
            weekly_val = float(parts[1])
            save_val = float(parts[2])
            wd_map = {"пн": "mon", "вт": "tue", "ср": "wed", "чт": "thu", "пт": "fri", "сб": "sat", "нд": "sun"}
            wd_raw = parts[3].lower() if len(parts) >= 4 else "mon"
            wd_key = wd_map.get(wd_raw, wd_raw)
            saved = save_budget_settings(wd_key, weekly_val, save_val)
            await send_telegram_message(
                chat_id,
                f"✅ Збережено!\n"
                f"На тиждень: <b>{saved['weeklyAllowanceUah']:.0f} ₴</b>\n"
                f"Залишити в кінці: <b>{saved['targetSaveUah']:.0f} ₴</b>\n"
                f"День поповнення: <b>{WEEKDAY_LABELS.get(saved['allowanceWeekday'], 'Пн')}</b>\n\n"
                "Натисни <b>💰 Бюджет</b>, щоб побачити розрахунок.",
                reply_markup=kb,
            )
        except Exception:
            await send_telegram_message(chat_id, "⚠️ Приклад: <code>/setbudget 1500 300 пн</code>", reply_markup=kb)
        return

    if cmd == "/card":
        parts = text.split(maxsplit=1)
        if len(parts) < 2:
            await send_telegram_message(
                chat_id,
                "Вкажи тип картки, наприклад:\n<code>/card black</code> або <code>/card white</code>",
                reply_markup=kb,
            )
            return
        mono_client.preferred_card_type = parts[1].strip().lower()
        await send_telegram_message(
            chat_id,
            f"✅ Обрано картку: <b>{mono_client.preferred_card_type}</b>. Натисни 📊 Сьогодні.",
            reply_markup=kb,
        )
        return

    if cmd == "/id":
        await send_telegram_message(chat_id, f"Твій Chat ID: <code>{chat_id}</code>", reply_markup=kb)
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
            await send_telegram_message(chat_id, "\n".join(lines), reply_markup=kb)
            return

        if not primary:
            await send_telegram_message(chat_id, "Не знайдено жодного рахунку Monobank.", reply_markup=kb)
            return

        if cmd == "/budget":
            raw_items = await mono_client.get_statement(primary["id"], start_of_day_ts(7))
            clean_items = filter_clean_transactions(raw_items, clean_only=True)
            own_uah = max(0.0, (int(primary.get("balance", 0)) - int(primary.get("creditLimit", 0))) / 100.0)
            plan = compute_budget_plan(own_uah, clean_items=clean_items)
            status_line = (
                f"✅ У кінці тижня залишиться ~<b>{plan['projectedEndSaveUah']:.0f} ₴</b>"
                if plan["onTrack"]
                else f"⚠️ Перевищення! До кінця тижня лишиться ~<b>{plan['projectedEndSaveUah']:.0f} ₴</b> (ціль {plan['targetSaveUah']:.0f} ₴)"
            )
            await send_telegram_message(
                chat_id,
                f"💰 <b>Тижневий бюджет (до {plan['allowanceLabel']} {plan['nextResetDate']})</b>\n\n"
                f"💵 Дано на тиждень: <b>{plan['weeklyAllowanceUah']:,.0f} ₴</b>\n"
                f"🎯 Ціль залишку: <b>{plan['targetSaveUah']:,.0f} ₴</b>\n"
                f"💸 Витрачено за тиждень: <b>{plan['spentThisWeekUah']:,.0f} ₴</b>\n"
                f"💳 Зараз на картці: {own_uah:,.0f} ₴\n"
                f"📅 Днів до кінця тижня: <b>{plan['daysLeft']}</b>\n"
                f"✨ Можна витрачати: <b>{plan['dailySafeUah']:,.2f} ₴ / день</b>\n\n"
                f"{status_line}\n\n"
                f"<i>Змінити:</i> <code>/setbudget 1500 300 пн</code>",
                reply_markup=kb,
            )
            return

        if cmd == "/subs":
            raw_items = await mono_client.get_statement(primary["id"], start_of_day_ts(30))
            items = filter_clean_transactions(raw_items, clean_only=True)
            subs = detect_subscriptions(items)
            lines = ["🔄 <b>Підписки та регулярні списання (30 днів)</b>\n"]
            if not subs["items"]:
                lines.append("Регулярних списань поки не знайдено.")
            else:
                for s in subs["items"]:
                    lines.append(f"• {s['emoji']} {s['name']} — <b>{s['amountUah']:.2f} ₴</b> ({s['lastDate']})")
                lines.append(f"\n📌 Разом/міс: <b>{subs['monthlyTotalUah']:.2f} ₴</b> (~{subs['yearlyTotalUah']:.0f} ₴/рік)")
            await send_telegram_message(chat_id, "\n".join(lines), reply_markup=kb)
            return

        if cmd in ("/today", "/week", "/month", "/top", "/merchants"):
            days = 0 if cmd == "/today" else (7 if cmd == "/week" else 30)
            label = "сьогодні" if cmd == "/today" else ("7 днів" if cmd == "/week" else "30 днів")
            raw_items = await mono_client.get_statement(primary["id"], start_of_day_ts(days))
            items = filter_clean_transactions(raw_items, clean_only=True)
            summary = summarize_transactions(items, days=days)
            card_type = primary.get("type", "card").capitalize()
            pans = primary.get("maskedPan", [])
            pan_suffix = f" ({pans[0][-5:]})" if pans else ""

            if cmd == "/merchants":
                lines = [
                    f"🏪 <b>Топ місць за {label}</b>",
                    f"💳 Картка: {card_type}{pan_suffix}\n",
                ]
                for idx, m in enumerate(summary["merchants"][:10], start=1):
                    lines.append(
                        f"{idx}. {m['emoji']} {m['name']} — <b>{fmt_uah(m['amount'])}</b> ({m['count']}x)"
                    )
                if not summary["merchants"]:
                    lines.append("Витрат за цей період немає.")
                await send_telegram_message(chat_id, "\n".join(lines), reply_markup=kb)
                return

            lines = [
                f"📊 <b>Витрати за {label}</b>",
                f"💳 Картка: {card_type}{pan_suffix}\n",
                f"💸 Витрачено: <b>{fmt_uah(summary['spentKopecks'])}</b>",
                f"💰 Надходження: <b>{fmt_uah(summary['incomeKopecks'])}</b>",
                f"🧾 Операцій: {summary['txCount']}",
            ]

            if cmd == "/today":
                wd_key, limit_uah = get_limit_for_dt()
                if limit_uah > 0:
                    spent_uah = summary["spentUah"]
                    left_uah = limit_uah - spent_uah
                    wd_label = WEEKDAY_LABELS.get(wd_key, wd_key)
                    if left_uah >= 0:
                        lines.append(f"🎯 Ліміт ({wd_label}): {limit_uah:.0f} ₴ (залишилось {left_uah:.0f} ₴)")
                    else:
                        lines.append(f"🚨 <b>Перевищено ліміт ({wd_label})</b> на {abs(left_uah):.0f} ₴!")

            if summary["categories"]:
                lines.append("\n<b>Топ категорій:</b>")
                for cat in summary["categories"][:6]:
                    lines.append(
                        f"{cat['emoji']} {cat['category']}: <b>{fmt_uah(cat['amount'])}</b> ({cat['percent']}%)"
                    )

            await send_telegram_message(chat_id, "\n".join(lines), reply_markup=kb)
            return

        if cmd == "/eat":
            raw_items = await mono_client.get_statement(primary["id"], start_of_day_ts(30))
            clean_items = filter_clean_transactions(raw_items, clean_only=True)
            summary_30 = summarize_transactions(clean_items, days=30)

            own_uah = max(0.0, (int(primary.get("balance", 0)) - int(primary.get("creditLimit", 0))) / 100.0)
            plan = compute_budget_plan(own_uah, clean_items=clean_items)
            today_info = summary_30["today"]
            today_left = max(0.0, float(today_info["limitUah"]) - float(today_info["spentUah"])) if today_info["limitUah"] > 0 else own_uah
            eat_budget = round(min(own_uah, max(today_left, plan["dailySafeUah"])), 2)

            food_mccs = {5411, 5499, 5422, 5441, 5462, 5812, 5813, 5814}
            food_places: list[str] = []
            for tx in clean_items:
                if int(tx.get("amount", 0)) < 0 and int(tx.get("mcc", 0)) in food_mccs:
                    name = (tx.get("description") or "").strip()
                    if name and name not in food_places:
                        food_places.append(name)

            now_hour = datetime.now(KYIV_TZ).hour
            suggestions = await suggest_meal(eat_budget, own_uah, now_hour, food_places)

            await send_telegram_message(
                chat_id,
                f"🍔 <b>Що поїсти зараз</b>\n"
                f"💵 Бюджет на їжу: <b>~{eat_budget:.0f} ₴</b> "
                f"(залишок ліміту сьогодні: {today_left:.0f} ₴, на картці: {own_uah:.0f} ₴)\n\n"
                f"{html.escape(suggestions)}",
                reply_markup=kb,
            )
            return

        if cmd == "/ai" or not is_command:
            question = "" if cmd == "/ai" else text
            raw_items = await mono_client.get_statement(primary["id"], start_of_day_ts(30))
            clean_items = filter_clean_transactions(raw_items, clean_only=True)
            cur_items, comparison = compute_comparison(clean_items, 30)
            summary = summarize_transactions(cur_items, days=30)
            summary["comparison"] = comparison
            own_uah = (int(primary.get("balance", 0)) - int(primary.get("creditLimit", 0))) / 100.0
            plan = compute_budget_plan(own_uah, clean_items=cur_items)
            advice = await analyze_finances(summary, plan, own_uah, 30, question)
            await send_telegram_message(
                chat_id,
                f"🧠 <b>ШІ-фінансовий радник</b>\n\n{html.escape(advice)}",
                reply_markup=kb,
            )
            return

        await send_telegram_message(chat_id, "Невідома команда. Напиши /help або скористайся кнопками внизу.", reply_markup=kb)
    except Exception as exc:
        await send_telegram_message(chat_id, f"⚠️ Помилка: <code>{exc}</code>", reply_markup=kb)
