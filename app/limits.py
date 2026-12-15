from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

KYIV_TZ = ZoneInfo("Europe/Kyiv")
LIMITS_FILE = Path(__file__).resolve().parent.parent / "limits.json"

# 0 = Monday .. 6 = Sunday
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


def load_limits() -> dict[str, float]:
    if LIMITS_FILE.exists():
        try:
            raw = json.loads(LIMITS_FILE.read_text(encoding="utf-8"))
            return {k: max(0.0, float(raw.get(k, DEFAULT_LIMITS[k]))) for k in WEEKDAY_KEYS}
        except Exception:
            pass
    return dict(DEFAULT_LIMITS)


def save_limits(new_limits: dict[str, float]) -> dict[str, float]:
    cleaned = {k: max(0.0, float(new_limits.get(k, DEFAULT_LIMITS[k]))) for k in WEEKDAY_KEYS}
    LIMITS_FILE.write_text(json.dumps(cleaned, indent=2), encoding="utf-8")
    return cleaned


def get_limit_for_dt(dt: datetime | None = None, limits: dict[str, float] | None = None) -> tuple[str, float]:
    target = dt or datetime.now(KYIV_TZ)
    lims = limits or load_limits()
    key = WEEKDAY_KEYS[target.weekday()]
    return key, lims.get(key, 0.0)
