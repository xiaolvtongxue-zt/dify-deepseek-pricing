"""Exercise the provider through the SDK with synthetic responses, no live API key."""

import json
from datetime import datetime
from decimal import Decimal as D
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
import yaml
from dify_plugin.entities.model import AIModelEntity
from dify_plugin.entities.model.message import UserPromptMessage

from models.llm.llm import DeepseekLargeLanguageModel

ROOT = Path(__file__).resolve().parents[1]
FLASH = "deepseek-flash"
PRO = "deepseek-v4-pro"
USAGE = {
    "prompt_tokens": 1000,
    "completion_tokens": 100,
    "total_tokens": 1100,
    "prompt_cache_hit_tokens": 800,
    "prompt_cache_miss_tokens": 200,
    "completion_tokens_details": {"reasoning_tokens": 60},
}


def timestamp(when):
    return int(datetime.fromisoformat(when + "+08:00").timestamp())


def invoke(usage=USAGE, *, when="2026-12-17T09:30", model=FLASH, stream=False, **settings):
    schema = yaml.safe_load((ROOT / f"models/llm/{model}.yaml").read_text("utf-8"))
    llm = DeepseekLargeLanguageModel(model_schemas=[AIModelEntity.model_validate(schema)])
    response = Mock(status_code=200, encoding="utf-8")
    response.json.return_value = {
        "model": model,
        "created": timestamp(when) if when else None,
        "usage": usage,
        "choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}],
    }
    if stream:
        events = [
            {
                "created": response.json.return_value["created"],
                "choices": [{"delta": {"content": "OK"}}],
                "usage": None,
            },
            {"choices": [{"delta": {}, "finish_reason": "stop"}], "usage": usage},
        ]
        if stream == "separate":
            events[1]["usage"] = None
            events.append({"choices": [], "usage": usage})
        elif stream == "partial":
            events[0]["usage"] = usage
            events.pop()
        response.iter_lines.return_value = ["data: " + json.dumps(e) for e in events] + ["data: [DONE]"]
    with patch("requests.post", return_value=response) as post:
        chunks = list(
            llm.invoke(
                model,
                {"api_key": "test", "price_refresh": "offline", **settings},
                [UserPromptMessage(content="Hi")],
                {},
                stream=bool(stream),
            )
        )
    assert b"price_" not in post.call_args.kwargs["data"]
    assert "".join(c.delta.message.content or "" for c in chunks) == "OK"
    bills = [c.delta.usage for c in chunks if c.delta.usage is not None]
    assert len(bills) == 1
    return bills[0]


def test_flash_uses_mixed_cache_and_inclusive_output_counts():
    usage = invoke()
    assert usage.total_price == D("0.001232")
    assert usage.currency == "RMB"
    assert usage.prompt_price == D("0.000432")
    assert usage.prompt_unit_price == D("0.432")
    assert usage.completion_price == D("0.0008")
    assert usage.completion_unit_price == 8
    assert usage.prompt_price_unit == usage.completion_price_unit == D("0.000001")
    assert usage.total_tokens == 1100


@pytest.mark.parametrize(
    ("model", "currency", "at", "total"),
    [
        (FLASH, "RMB", "2026-12-17T08:59:59", "0.000616"),
        (FLASH, "RMB", "2026-12-17T09:00", "0.001232"),
        (FLASH, "RMB", "2026-12-17T12:00", "0.000616"),
        (PRO, "RMB", "2026-12-17T14:00", "0.00474"),
        (PRO, "RMB", "2026-12-17T18:00", "0.00237"),
        (FLASH, "USD", "2026-12-17T10:00", "0.0001848"),
        ("deepseek-v4-flash", "USD", "2026-12-19T10:00", "0.0000924"),
        ("deepseek-v4-flash-vision-exp", "RMB", "2026-10-06T11:59", "0.000616"),
        (PRO, "USD", "2027-02-08T10:00", "0.0003476"),
        (PRO, "USD", "2027-02-17T10:00", "0.0006952"),
        (FLASH, "RMB", "2027-02-14T10:00", "0.000616"),  # adjusted Sunday
    ],
)
def test_price_book_selection(model, currency, at, total):
    u = invoke(model=model, price_currency=currency, when=at)
    assert (u.total_price, u.currency) == (D(total), currency)


@pytest.mark.parametrize("stream", [True, "separate", "partial"])
def test_only_the_final_stream_usage_is_priced(stream):
    u = invoke(stream=stream)
    assert u.total_price == (0 if stream == "partial" else D("0.001232"))


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    ("data", "reason"),
    [
        (None, "missing_usage"),
        ({"prompt_tokens": 104}, "invalid_counts"),
        ({**USAGE, "completion_tokens": "oops"}, "invalid_counts"),
        ({**USAGE, "total_tokens": 999}, "invalid_counts"),
        ({"prompt_tokens": 1000, "completion_tokens": 100}, "missing_cache"),
        ({**USAGE, "prompt_cache_hit_tokens": 700}, "invalid_cache"),
        ({**USAGE, "prompt_cache_miss_tokens": -20}, "invalid_cache"),
        ({**USAGE, "prompt_cache_hit_tokens": True}, "invalid_cache"),
        ({**USAGE, "prompt_tokens_details": {"cached_tokens": 3}}, "invalid_cache"),
        (["bad data"], "invalid_counts"),
    ],
)
def test_unreliable_usage_never_breaks_the_answer_or_creates_a_charge(data, reason, stream, caplog):
    u = invoke(data, stream=stream)
    assert u.total_price == 0
    assert reason in caplog.text


@pytest.mark.parametrize(
    "details",
    [
        {"prompt_tokens_details": {"cached_tokens": 800}},
        {"prompt_cache_miss_tokens": 200},
        {"prompt_cache_hit_tokens": 800},
    ],
)
def test_recover_split_from_one_counter(details):
    u = invoke({"prompt_tokens": 1000, "completion_tokens": 100, **details})
    assert u.total_price == D("0.001232")


@pytest.mark.parametrize(
    ("endpoint", "mode", "total"),
    [
        ("https://api.deepseek.com/v1/", "auto", "0.001232"),
        ("https://api.deepseek.com:443", "auto", "0.001232"),
        ("https://api.deepseek.com.evil.invalid", "auto", "0"),
        ("https://gateway.example/v1", "auto", "0"),
        ("https://gateway.example/v1", "official", "0.001232"),
        ("http://api.deepseek.com", "auto", "0"),
        ("https://api.deepseek.com", "disabled", "0"),
    ],
)
def test_rate_scope(endpoint, mode, total):
    assert invoke(endpoint_url=endpoint, price_mode=mode).total_price == D(total)


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    ("amounts", "total", "currency"),
    [
        (
            {
                "total_price": "0.12",
                "currency": "USD",
                "prompt_price": "0.02",
                "completion_price": "0.10",
            },
            "0.12",
            "USD",
        ),
        ({"cost": 0.11, "cost_currency": "CNY"}, "0.11", "CNY"),
        ({"cost": "0.25", "currency": "USD"}, "0.25", "USD"),
        ({"cost": 0, "cost_currency": "USD"}, "0", "USD"),
        ({"total_price": "0.5"}, "0.001232", "RMB"),
        ({"cost": "-1", "cost_currency": "USD"}, "0.001232", "RMB"),
        ({"cost": "NaN", "cost_currency": "RMB"}, "0.001232", "RMB"),
        ({"cost": True, "cost_currency": "USD"}, "0.001232", "RMB"),
        (
            {"total_price": "0.4", "currency": "USD", "cost": "0.5", "cost_currency": "USD"},
            "0.001232",
            "RMB",
        ),
    ],
)
def test_valid_explicit_upstream_amount_wins_without_conversion(amounts, total, currency, stream):
    u = invoke({**USAGE, **amounts}, stream=stream)
    assert (u.total_price, u.currency) == (D(total), currency)
    if "prompt_price" in amounts:
        assert u.prompt_price == D("0.02") and u.completion_price == D("0.10")


def test_auto_refresh_updates_sdk_charges_and_offline_stays_bundled(monkeypatch):
    import gevent
    import httpx
    from contextlib import contextmanager
    from test_catalog import ZH

    updates = []

    @contextmanager
    def respond(method, url, **kwargs):
        updates.append((method, url, kwargs.get("headers")))
        data = ZH.replace("4元 | 13.5", "5元 | 13.5").replace("8元 | 27", "10元 | 27")
        yield httpx.Response(200, text=data, request=httpx.Request(method, url))

    monkeypatch.setattr(httpx, "stream", respond)
    invoke(price_refresh="daily")
    gevent.sleep(0.01)
    assert invoke(price_refresh="daily").total_price == D("0.001432")
    assert invoke().total_price == D("0.001232")
    assert updates == [("GET", "https://api-docs.deepseek.com/zh-cn/quick_start/pricing.md", None)]


def test_unrecognized_year_does_not_guess_a_holiday(caplog):
    assert invoke(when="2028-01-03T10:00").total_price == 0
    assert "calendar_unavailable" in caplog.text


def test_zero_input_and_sub_cent_prices_are_preserved():
    u = invoke({"prompt_tokens": 0, "completion_tokens": 1})
    assert u.prompt_unit_price == 0 and u.total_price == D("0.000008")
    u = invoke({"prompt_tokens": 1, "completion_tokens": 0, "prompt_cache_hit_tokens": 1})
    assert u.total_price == D("0.00000004")


def test_bad_pricing_configuration_returns_content_with_no_monetary_charge(caplog):
    assert invoke(price_currency="NOT_SECRET").total_price == 0
    assert "pricing_error" in caplog.text and "NOT_SECRET" not in caplog.text


def test_no_created_field_uses_request_start_in_beijing():
    with patch("time.time", return_value=timestamp("2026-12-17T13:58")):
        assert invoke(when=None, stream=True).total_price == D("0.000616")


def test_gateway_accepts_direct_amount_without_cache_and_can_disable_all_costs():
    gateway = "https://example.invalid/v1"
    data = {"prompt_tokens": 5, "completion_tokens": 1, "cost": "0.019", "cost_currency": "USD"}
    u = invoke(data, endpoint_url=gateway)
    assert (u.total_price, u.currency, u.prompt_price, u.completion_price) == (D("0.019"), "USD", 0, 0)
    assert invoke(data, endpoint_url=gateway, price_mode="disabled").total_price == 0
