"""Turn one completed Chat Completions response into native Dify LLMUsage."""

import json
import logging
import re
import time
from decimal import Decimal, InvalidOperation

from dify_plugin.entities.model.llm import LLMUsage

from models import catalog
from models.rates import ALIASES, BUNDLED, period

UNIT = Decimal("0.000001")
ZERO = Decimal(0)
logger = logging.getLogger(__name__)


class Unpriced(ValueError):
    """A safe, machine-readable reason for withholding a quote."""


def use_rates(credentials: dict) -> bool:
    mode = credentials.get("price_mode") or "auto"
    base = (credentials.get("endpoint_url") or "https://api.deepseek.com").strip()
    return mode == "official" or (
        mode == "auto"
        and bool(
            re.fullmatch(
                r"https://api\.deepseek\.com(?::443)?(?:/v1)?/?", base, re.IGNORECASE | re.ASCII
            )
        )
    )


def prepare(credentials: dict) -> None:
    """Start an eligible refresh while the SDK waits for model output."""
    credentials["_pricing_start"] = time.time()
    try:
        if use_rates(credentials) and credentials.get("price_refresh") != "offline":
            catalog.catalog.schedule(credentials.get("price_currency") or "RMB")
    except Exception as exc:
        logger.warning("deepseek_pricing refresh_unavailable error=%s", type(exc).__name__)


def _amount(value) -> Decimal | None:
    if not isinstance(value, (str, int, float)) or isinstance(value, bool) or len(str(value)) > 40:
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    if number.is_finite() and 0 <= number < 1000 and number.as_tuple().exponent >= -18:
        return number
    return None


def matching_usage_field(key, first, second) -> bool:
    """Compare duplicate terminal fields without conflating False with zero."""
    if key in ("currency", "cost_currency"):
        if first in ("CNY", "RMB") and second in ("CNY", "RMB"):
            return True
    elif key in ("total_price", "cost", "prompt_price", "input_cost", "completion_price", "output_cost"):
        amount = _amount(first)
        if amount is not None:
            return amount == _amount(second)
    elif key == "prompt_tokens_details":
        first, second = first["cached_tokens"], second["cached_tokens"]
    return type(first) is type(second) and first == second


def _direct(usage: LLMUsage, raw: dict, event: dict) -> LLMUsage | None:
    # Only recognize explicit amount / currency pairs. Never infer a unit from the UI.
    pairs = []
    for key, unit in (("total_price", "currency"), ("cost", "cost_currency")):
        if key in raw:
            price = _amount(raw[key])
            code = raw.get(unit, raw.get("currency"))
            if price is None or code not in ("RMB", "CNY", "USD"):
                return None
            pairs.append((price, code))
    if not pairs:
        return None
    total, code = pairs[0]
    if any(p != total or (c == "USD") != (code == "USD") for p, c in pairs[1:]):
        return None
    fields = {"total_price": total, "currency": code}
    event["source"] = "upstream_total"
    for left, right in (("prompt_price", "completion_price"), ("input_cost", "output_cost")):
        if left not in raw and right not in raw:
            continue
        a, b = _amount(raw.get(left)), _amount(raw.get(right))
        if a is None or b is None or a + b != total:
            return None
        fields.update(prompt_price=a, completion_price=b)
        # A gateway may include a fixed charge. Leave unknown unit rates unset.
        event["source"] = "upstream_split"
        break
    return usage.model_copy(update=fields)


def _count(n) -> bool:
    return isinstance(n, int) and not isinstance(n, bool) and 0 <= n < 2**31


def sdk_counts(raw) -> dict:
    """Don't let malformed usage abort SDK decoding or initiate tokenizer downloads."""
    data = raw if isinstance(raw, dict) else {}
    return {
        key: data[key] if _count(data.get(key)) else 0 for key in ("prompt_tokens", "completion_tokens")
    }


def _cache(raw: dict, size: int) -> tuple[int, int]:
    hits = raw.get("prompt_cache_hit_tokens")
    misses = raw.get("prompt_cache_miss_tokens")
    details = raw.get("prompt_tokens_details")
    cached = details.get("cached_tokens") if isinstance(details, dict) else None
    if any(x is not None and not _count(x) for x in (hits, misses, cached)):
        raise Unpriced("invalid_cache")
    if hits is None:
        hits = cached
    elif cached is not None and cached != hits:
        raise Unpriced("invalid_cache")
    if hits is None and misses is None:
        if size == 0:
            return 0, 0
        raise Unpriced("missing_cache")
    if hits is None:
        hits = size - misses
    if misses is None:
        misses = size - hits
    if min(hits, misses) < 0 or hits + misses != size:
        raise Unpriced("invalid_cache")
    return hits, misses


def _quote(usage, model, credentials, raw, created, event):
    if credentials.get("price_mode") == "disabled":
        raise Unpriced("disabled")
    if not raw:
        raise Unpriced("missing_usage")
    if not isinstance(raw, dict) or not all(
        _count(raw.get(key)) and raw[key] == getattr(usage, key)
        for key in ("prompt_tokens", "completion_tokens")
    ):
        raise Unpriced("invalid_counts")
    if "total_tokens" in raw and (
        not _count(raw["total_tokens"]) or raw["total_tokens"] != usage.total_tokens
    ):
        raise Unpriced("invalid_counts")
    direct = _direct(usage, raw, event)
    if direct is not None:
        return direct
    if not use_rates(credentials):
        raise Unpriced("custom_endpoint")
    hits, misses = _cache(raw, usage.prompt_tokens)
    currency = credentials.get("price_currency") or "RMB"
    book = (
        BUNDLED[currency]
        if credentials.get("price_refresh") == "offline"
        else catalog.catalog.current(currency)
    )
    try:
        window = period(
            created if _count(created) and created else credentials.get("_pricing_start", time.time())
        )
    except ValueError as exc:
        raise Unpriced("calendar_unavailable") from exc
    rates = book.rates.get((ALIASES.get(model, model), window))
    if rates is None:
        raise Unpriced("unknown_model")
    weighted = hits * rates.hit + misses * rates.miss
    prompt = weighted * UNIT
    output = usage.completion_tokens * rates.output * UNIT
    event.update(
        source=book.version, window=window, hit=hits, miss=misses, output=usage.completion_tokens
    )
    return usage.model_copy(
        update={
            "prompt_unit_price": weighted / usage.prompt_tokens if usage.prompt_tokens else ZERO,
            "prompt_price_unit": UNIT,
            "prompt_price": prompt,
            "completion_unit_price": rates.output,
            "completion_price_unit": UNIT,
            "completion_price": output,
            "total_price": prompt + output,
            "currency": book.currency,
        }
    )


def settle(
    usage: LLMUsage, model: str, credentials: dict, raw, created: int | None,
    *, conflicting_usage: bool = False,
) -> LLMUsage:
    event = {"model": model}
    try:
        if conflicting_usage and credentials.get("price_mode") != "disabled":
            raise Unpriced("conflicting_usage")
        priced = _quote(usage, model, credentials, raw, created, event)
        event.update(status="priced", total_price=str(priced.total_price), currency=priced.currency)
        logger.info("deepseek_pricing %s", json.dumps(event))
        return priced
    except Unpriced as exc:
        event.update(status=str(exc))
    except Exception as exc:
        # Log no upstream text, prompts, headers, keys or exception messages.
        event.update(status="pricing_error", error=type(exc).__name__)
    log = logger.info if event["status"] in ("disabled", "custom_endpoint") else logger.warning
    log("deepseek_pricing %s", json.dumps(event))
    return usage
