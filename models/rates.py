"""DeepSeek list prices per million tokens and the Beijing billing calendar."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import NamedTuple

FLASH = "deepseek-flash"
PRO = "deepseek-v4-pro"
ALIASES = {"deepseek-v4-flash": FLASH, "deepseek-v4-flash-vision-exp": FLASH}
BEIJING = timezone(timedelta(hours=8))
# Inclusive dates in the State Council's published holiday periods. Weekends are
# always off-peak, even on a compensating workday. Source links in the README.
HOLIDAYS = {
    2026: ((101, 103), (215, 223), (404, 406), (501, 505), (619, 621), (925, 927), (1001, 1007)),
    2027: ((101, 103), (205, 213), (403, 405), (501, 505), (609, 609), (915, 915), (1001, 1007)),
}


def period(created: int | float) -> str:
    local = datetime.fromtimestamp(created, BEIJING)
    if local.weekday() >= 5 or not (9 <= local.hour < 12 or 14 <= local.hour < 18):
        return "off"
    md = local.month * 100 + local.day
    if local.year not in HOLIDAYS:
        raise ValueError("calendar_unavailable")
    return "off" if any(a <= md <= b for a, b in HOLIDAYS[local.year]) else "peak"


class Rates(NamedTuple):
    hit: Decimal
    miss: Decimal
    output: Decimal


@dataclass(frozen=True)
class PriceBook:
    currency: str
    version: str
    rates: dict[tuple[str, str], Rates]


def _bundled(currency: str, *rows: str) -> PriceBook:
    keys = [(FLASH, "off"), (FLASH, "peak"), (PRO, "off"), (PRO, "peak")]
    return PriceBook(
        currency,
        "bundled-2026-12-17",
        {key: Rates(*map(Decimal, row.split())) for key, row in zip(keys, rows, strict=True)},
    )


BUNDLED = {
    "RMB": _bundled("RMB", "0.02 1 4", "0.04 2 8", "0.15 4.5 13.5", "0.30 9 27"),
    "USD": _bundled("USD", "0.003 0.15 0.6", "0.006 0.3 1.2", "0.022 0.66 1.98", "0.044 1.32 3.96"),
}
