"""Validate DeepSeek's two public Markdown price tables before activating them."""

import hashlib
import logging
import re
import ssl
import time
import unicodedata
from decimal import Decimal

import gevent
import httpx

from models.rates import BUNDLED, FLASH, PRO, PriceBook, Rates

logger = logging.getLogger(__name__)
URLS = {
    "RMB": "https://api-docs.deepseek.com/zh-cn/quick_start/pricing.md",
    "USD": "https://api-docs.deepseek.com/quick_start/pricing.md",
}

_LABELS = {
    "RMB": (
        "模型",
        "价格",
        ("百万tokens输入/(缓存命中)", "百万tokens输入/(缓存未命中)", "百万tokens输出"),
        {"空闲时段": "off", "高峰时段": "peak"},
    ),
    "USD": (
        "model",
        "pricing",
        ("1minputtokens/(cachehit)", "1minputtokens/(cachemiss)", "1moutputtokens"),
        {"off-peak": "off", "peak": "peak"},
    ),
}
_WINDOWS = {
    "RMB": r"北京时间周一至周五\(不含中国法定节假日\)0?9:00-12:00、14:00-18:00为高峰时段",
    "USD": r"peakhoursare01:00-04:00and06:00-10:00utc,mondaythroughfriday,excludingchinesepublicholidays",
}


def _value(cell: str, currency: str) -> Decimal:
    number = r"([0-9]{1,4}(?:\.[0-9]{1,9})?)"
    match = re.fullmatch(number + "元" if currency == "RMB" else r"\$" + number, cell)
    if not match or (price := Decimal(match[1])) <= 0:
        raise ValueError("Invalid rate or currency")
    return price


def parse_catalog(text: str, currency: str) -> PriceBook:
    """Reject changed units, windows, currency, repeated fields and incomplete tables."""
    header, label, kinds, periods = _LABELS[currency]
    clean = unicodedata.normalize("NFKC", text).lower()
    if not re.search(_WINDOWS[currency], "".join(clean.split())):
        raise ValueError("Billing schedule changed")
    columns = {}
    entries = {}
    for line in clean.splitlines():
        if not line.strip().startswith("|"):
            continue
        cells = ["".join(c.split()) for c in line.strip()[1:].rstrip("|").split("|")]
        first = re.sub(r"\(\d+\)$", "", cells[0])
        if first == header and cells[:3] == [header] * 3:
            for index, name in enumerate(cells[3:], start=3):
                name = re.sub(r"\(\d+\)$", "", name)
                if name in (FLASH, PRO):
                    if name in columns:
                        raise ValueError("Duplicate model")
                    columns[name] = index
        if first != label:
            continue
        if len(columns) != 2 or len(cells) <= max(columns.values()):
            raise ValueError("Incomplete model table")
        if cells[1] not in kinds or cells[2] not in periods:
            raise ValueError("Unexpected rate tier")
        key = periods[cells[2]], kinds.index(cells[1])
        if key in entries:
            raise ValueError("Duplicate rate tier")
        entries[key] = {model: _value(cells[index], currency) for model, index in columns.items()}
    if len(entries) != 6:
        raise ValueError("Incomplete price list")
    rates = {}
    for model in (FLASH, PRO):
        for window in ("off", "peak"):
            rate = Rates(*(entries[window, index][model] for index in range(3)))
            if rate.hit > rate.miss:
                raise ValueError("Invalid cache discount")
            rates[model, window] = rate
        if any(a * 2 != b for a, b in zip(rates[model, "off"], rates[model, "peak"], strict=True)):
            raise ValueError("Peak/off-peak ratio changed")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
    return PriceBook(currency, "online-" + digest, rates)


def download(currency: str) -> str:
    """Fetch only a pinned public document, separately from model HTTP requests."""
    body = bytearray()
    with httpx.stream(
        "GET", URLS[currency], follow_redirects=False, verify=ssl.create_default_context(), timeout=5
    ) as response:
        response.raise_for_status()
        for chunk in response.iter_bytes(chunk_size=8192):
            if len(body) + len(chunk) > 256 * 1024:
                raise ValueError("Oversized document")
            body.extend(chunk)
    return body.decode("utf-8-sig")


class Catalog:
    """Per-SDK-process last-known-good snapshots. Serving never waits for refresh."""

    def __init__(self, fetch=download, clock=time.monotonic):
        self.fetch = fetch
        self.clock = clock
        self.books = BUNDLED.copy()
        self.next_refresh = {}

    def current(self, currency: str) -> PriceBook:
        return self.books[currency]

    def schedule(self, currency: str):
        if currency not in self.books or self.clock() < self.next_refresh.get(currency, 0):
            return None
        # Set the lease before yielding to the SDK's cooperative scheduler.
        self.next_refresh[currency] = self.clock() + 300
        return gevent.spawn(self._refresh, currency)

    def _refresh(self, currency: str) -> None:
        try:
            with gevent.Timeout(10, TimeoutError("catalog timeout")):
                book = parse_catalog(self.fetch(currency), currency)
            self.books[currency] = book
            self.next_refresh[currency] = self.clock() + 86400
            logger.info("deepseek_pricing refreshed currency=%s version=%s", currency, book.version)
        except Exception as exc:
            self.next_refresh[currency] = self.clock() + 300
            logger.warning(
                "deepseek_pricing refresh_failed currency=%s retained=%s error=%s",
                currency,
                self.books[currency].version,
                type(exc).__name__,
            )


catalog = Catalog()
