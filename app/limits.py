from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

KYIV_TZ = ZoneInfo("Europe/Kyiv")
LIMITS_FILE = Path(__file__).resolve().parent.parent / "limits.json"

WEEKDAY_KEYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
WEEKDAY_LABELS = {
    "mon": "Пн",
    "tue": "Вт",
    "wed": "Ср",
    "thu": "Чт",
    "fri": "Пт",
    "sat": "Сб",
    "sun": "Нд",
}

DEFAULT_LIMITS: dict[str, float] = {
    "mon": 600.0,
    "tue": 600.0,
    "wed": 600.0,
    "thu": 600.0,
    "fri": 800.0,
    "sat": 1200.0,
    "sun": 1000.0,
}

DEFAULT_BUDGET: dict[str, Any] = {
    "allowanceWeekday": "mon",
    "endWeekday": "fri",
    "weeklyAllowanceUah": 1500.0,
    "targetSaveUah": 300.0,
}


def _read_raw_store() -> dict[str, Any]:
    if LIMITS_FILE.exists():
        try:
            data = json.loads(LIMITS_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def _write_raw_store(data: dict[str, Any]) -> None:
    LIMITS_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def load_limits() -> dict[str, float]:
    raw = _read_raw_store()
    src = raw.get("limits", raw) if "limits" in raw else raw
    return {k: max(0.0, float(src.get(k, DEFAULT_LIMITS[k]))) for k in WEEKDAY_KEYS}


def save_limits(new_limits: dict[str, float]) -> dict[str, float]:
    raw = _read_raw_store()
    cleaned = {k: max(0.0, float(new_limits.get(k, DEFAULT_LIMITS[k]))) for k in WEEKDAY_KEYS}
    raw["limits"] = cleaned
    if "budget" not in raw:
        raw["budget"] = dict(DEFAULT_BUDGET)
    _write_raw_store(raw)
    return cleaned


def load_budget_settings() -> dict[str, Any]:
    raw = _read_raw_store()
    b = raw.get("budget", {})
    wd = str(b.get("allowanceWeekday", DEFAULT_BUDGET["allowanceWeekday"])).lower()
    if wd not in WEEKDAY_KEYS:
        wd = DEFAULT_BUDGET["allowanceWeekday"]
    end_wd = str(b.get("endWeekday", DEFAULT_BUDGET["endWeekday"])).lower()
    if end_wd not in WEEKDAY_KEYS:
        end_wd = DEFAULT_BUDGET["endWeekday"]
    weekly = max(0.0, float(b.get("weeklyAllowanceUah", DEFAULT_BUDGET["weeklyAllowanceUah"])))
    save_target = max(0.0, float(b.get("targetSaveUah", b.get("reserveUah", DEFAULT_BUDGET["targetSaveUah"]))))
    return {
        "allowanceWeekday": wd,
        "endWeekday": end_wd,
        "weeklyAllowanceUah": weekly,
        "targetSaveUah": save_target,
    }


def save_budget_settings(
    allowance_weekday: str,
    weekly_allowance_uah: float,
    target_save_uah: float,
    end_weekday: str = "fri",
) -> dict[str, Any]:
    raw = _read_raw_store()
    if "limits" not in raw:
        raw["limits"] = load_limits()
    wd = str(allowance_weekday).lower()
    if wd not in WEEKDAY_KEYS:
        wd = "mon"
    end_wd = str(end_weekday).lower()
    if end_wd not in WEEKDAY_KEYS:
        end_wd = "fri"
    cleaned = {
        "allowanceWeekday": wd,
        "endWeekday": end_wd,
        "weeklyAllowanceUah": max(0.0, float(weekly_allowance_uah)),
        "targetSaveUah": max(0.0, float(target_save_uah)),
    }
    raw["budget"] = cleaned
    _write_raw_store(raw)
    return cleaned


def get_limit_for_dt(dt: datetime | None = None, limits: dict[str, float] | None = None) -> tuple[str, float]:
    target = dt or datetime.now(KYIV_TZ)
    lims = limits or load_limits()
    key = WEEKDAY_KEYS[target.weekday()]
    return key, lims.get(key, 0.0)


def load_cash() -> float:
    raw = _read_raw_store()
    return max(0.0, round(float(raw.get("cashUah", 0.0)), 2))


def adjust_cash(delta: float) -> float:
    raw = _read_raw_store()
    current = max(0.0, float(raw.get("cashUah", 0.0)))
    updated = max(0.0, round(current + float(delta), 2))
    raw["cashUah"] = updated
    _write_raw_store(raw)
    return updated


def set_cash(amount: float) -> float:
    raw = _read_raw_store()
    updated = max(0.0, round(float(amount), 2))
    raw["cashUah"] = updated
    _write_raw_store(raw)
    return updated
