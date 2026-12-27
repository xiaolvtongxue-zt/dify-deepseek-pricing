"""Check the SDK stream boundary with local DeepSeek and gateway fixtures."""

import json
import logging
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
import yaml
from dify_plugin.entities.model import AIModelEntity
from dify_plugin.entities.model.message import UserPromptMessage
from dify_plugin.errors.model import InvokeError

from models.llm.llm import DeepseekLargeLanguageModel

MODEL = "deepseek-flash"
PEAK = int(datetime.fromisoformat("2026-12-17T09:30+08:00").timestamp())
COUNTS = {"prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100}
CACHE = {"prompt_cache_hit_tokens": 800, "prompt_cache_miss_tokens": 200}
USAGE = {**COUNTS, **CACHE}
TEXT = {"created": PEAK, "choices": [{"delta": {"content": "OK"}}]}
DONE = "data: [DONE]"
WEB = {"tool_search": 1, "tool_fetch": 0}
ERROR = (InvokeError, ValueError)


@pytest.fixture(scope="module")
def llm():
    path = Path(__file__).resolve().parents[1] / f"models/llm/{MODEL}.yaml"
    schema = AIModelEntity.model_validate(yaml.safe_load(path.read_text("utf-8")))
    return DeepseekLargeLanguageModel(model_schemas=[schema])


@pytest.fixture
def response():
    return Mock(status_code=200, encoding="utf-8")


def _end(usage=None, reason="stop"):
    return {"choices": [{"delta": {}, "finish_reason": reason}], "usage": usage}


def _tail(usage):
    return {"choices": [], "usage": usage}


def _tool(arguments="{}", *, continuation=False):
    call = {"index": 0, "function": {"arguments": arguments}}
    if not continuation:
        call.update(id="call_1", type="function")
        call["function"]["name"] = "lookup"
    return {"choices": [{"delta": {"tool_calls": [call]}}]}


def _stream(llm, response, frames, currency="RMB"):
    response.iter_lines.return_value = (
        f if isinstance(f, str) else "data: " + json.dumps(f) for f in frames
    )
    settings = {"api_key": "mock-key", "price_refresh": "offline", "price_currency": currency}
    with patch("requests.post", return_value=response):
        yield from llm.invoke(MODEL, settings, [UserPromptMessage(content="Hi")], {}, stream=True)


def _bill(chunks):
    assert "".join(c.delta.message.content or "" for c in chunks) == "OK"
    bills = [c.delta.usage for c in chunks if c.delta.usage is not None]
    assert len(bills) == 1
    return bills[0]


def _statuses(caplog):
    prefix = "deepseek_pricing "
    return [
        json.loads(r.getMessage().removeprefix(prefix))["status"]
        for r in caplog.records
        if r.name == "models.pricing" and r.getMessage().startswith(prefix + "{")
    ]


@pytest.mark.parametrize("separate", [False, True])
@pytest.mark.parametrize(
    "tail",
    [{"choices": []}, _tail(None), _tail({}), _tail({"server_tool_use": WEB}), _tail(USAGE)],
)
def test_empty_metadata_or_repeated_tail_preserves_charge(llm, response, separate, tail, caplog):
    caplog.set_level(logging.INFO, logger="models.pricing")
    ending = [_end(), _tail(USAGE)] if separate else [_end(USAGE)]
    chunks = list(_stream(llm, response, [TEXT, *ending, tail, DONE]))
    bill = _bill(chunks)
    assert (bill.total_tokens, bill.currency, bill.total_price) == (1100, "RMB", Decimal("0.001232"))
    assert chunks[-1].delta.finish_reason == "stop"
    if (tail.get("usage") or {}).get("server_tool_use"):
        assert chunks[-1].delta.message.opaque_body["server_tool_use"] == WEB
    assert _statuses(caplog) == ["priced"]
    response.close.assert_called_once()


@pytest.mark.parametrize(
    "first, second",
    [
        (COUNTS, USAGE),
        (USAGE, COUNTS),
        ({"prompt_tokens": 1000}, USAGE),
        (COUNTS, CACHE),
    ],
)
def test_consistent_terminal_fields_complete_one_snapshot(llm, response, first, second):
    frames = [{**TEXT, "usage": {"completion_tokens": 2}}, _end(first), _tail(second), DONE]
    bill = _bill(list(_stream(llm, response, frames)))
    assert (bill.prompt_tokens, bill.completion_tokens) == (1000, 100)
    assert (bill.prompt_price, bill.completion_price) == (Decimal("0.000432"), Decimal("0.0008"))


def test_repeated_equivalent_direct_totals_keep_first_currency_and_no_invented_split(llm, response):
    first = {**USAGE, "cost": "0.019", "cost_currency": "RMB"}
    second = {**USAGE, "cost": 0.019, "cost_currency": "CNY"}
    bill = _bill(list(_stream(llm, response, [TEXT, _end(first), _tail(second), DONE])))
    assert (bill.total_price, bill.currency) == (Decimal("0.019"), "RMB")
    assert bill.prompt_price == bill.completion_price == 0


@pytest.mark.parametrize(
    "first, second",
    [
        (USAGE, {**USAGE, "completion_tokens": 101, "total_tokens": 1101}),
        (USAGE, {**COUNTS, "prompt_cache_hit_tokens": 900, "prompt_cache_miss_tokens": 100}),
        ({**USAGE, "cost": "0.01", "cost_currency": "USD"}, {"total_price": "0.02", "currency": "USD"}),
        (
            {**USAGE, "cost": "0.01", "cost_currency": "USD"},
            {**USAGE, "cost": "0.02", "cost_currency": "USD"},
        ),
        (
            {**USAGE, "total_price": "0.01", "currency": "USD"},
            {**USAGE, "total_price": "0.01", "currency": "CNY"},
        ),
    ],
)
def test_conflicting_terminal_usage_keeps_answer_without_a_quote(llm, response, first, second, caplog):
    frames = [TEXT, _end(first), _tail(second), _tail(first), DONE]
    chunks = list(_stream(llm, response, frames))
    bill = _bill(chunks)
    assert chunks[-1].delta.finish_reason == "stop"
    assert (bill.prompt_tokens, bill.completion_tokens, bill.total_tokens) == (1000, 100, 1100)
    assert bill.total_price == bill.prompt_price == bill.completion_price == 0
    assert _statuses(caplog) == ["conflicting_usage"]


def test_late_gateway_total_keeps_original_currency_and_overrides_public_rate(llm, response):
    frames = [TEXT, _end(USAGE), _tail({"cost": "0.019", "cost_currency": "CNY"}), _tail(None), DONE]
    bill = _bill(list(_stream(llm, response, frames, currency="USD")))
    assert (bill.total_tokens, bill.total_price, bill.currency) == (1100, Decimal("0.019"), "CNY")


def test_true_zero_is_reported_even_after_progress_and_an_empty_tail(llm, response, caplog):
    caplog.set_level(logging.INFO, logger="models.pricing")
    zero = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    frames = [{**TEXT, "usage": USAGE}, _end(zero), _tail(None), DONE]
    bill = _bill(list(_stream(llm, response, frames)))
    assert (bill.total_tokens, bill.total_price, bill.currency) == (0, 0, "RMB")
    assert _statuses(caplog) == ["priced"]


@pytest.mark.parametrize("tail", [[DONE], [_end(), DONE]])
def test_rolling_usage_never_substitutes_for_a_missing_final_report(llm, response, tail, caplog):
    frames = [{**TEXT, "usage": USAGE}, *tail]
    assert _bill(list(_stream(llm, response, frames))).total_price == 0
    assert _statuses(caplog) == ["missing_usage"]


@pytest.mark.parametrize("tail", [[_end(USAGE)], [_tail(USAGE), DONE], [{"usage": USAGE}]])
def test_compatible_text_endings_with_one_terminal_signal(llm, response, tail):
    bill = _bill(list(_stream(llm, response, [TEXT, *tail])))
    assert bill.total_price == Decimal("0.001232")


def test_crlf_frames_keep_comments_out_of_the_sdk_and_preserve_usage(llm, response):
    event = "event: message\r\nid: 12\r\ndata: " + json.dumps(TEXT)
    joined = event + "\r\n\r\ndata: " + json.dumps(_end(USAGE)) + "\r\n\r\ndata: [DONE]"
    bill = _bill(list(_stream(llm, response, [": keep-alive", joined])))
    assert bill.total_price == Decimal("0.001232")


@pytest.mark.parametrize(
    "tail",
    [
        [],
        [": keep-alive"],
        [_tail(None)],
        [_tool()],
        [_tool(), DONE],
        [_tool(), _tail(USAGE), DONE],
        [_tool(), _end(USAGE, "length"), DONE],
        [_tool(), _end(USAGE, "content_filter"), DONE],
        [_tool('{"id":'), _end(USAGE, "tool_calls"), DONE],
        [_tool(), _end(USAGE), "data: not-json private-sentinel"],
        [_tool(), {"error": {"message": "private-sentinel"}}],
        [_tool(), {"error": {"message": "private-sentinel"}, "choices": []}, DONE],
        [_tool(), _end(USAGE), {"type": "error", "message": "private-sentinel", "choices": []}, DONE],
        [_tool(), _end(USAGE), "event: error\ndata: private-sentinel", DONE],
        [_end(USAGE, "error"), DONE],
    ],
)
def test_failure_does_not_issue_a_tool_or_final_bill(llm, response, tail, caplog):
    seen = []
    with pytest.raises(ERROR) as exc:
        seen.extend(_stream(llm, response, [TEXT, *tail]))
    assert "private-sentinel" not in str(exc.value) + caplog.text
    assert not any(c.delta.message.tool_calls or c.delta.usage or c.delta.finish_reason for c in seen)
    response.close.assert_called_once()


@pytest.mark.parametrize("reason", ["stop", "tool_calls"])
@pytest.mark.parametrize("currency, total", [("RMB", "0.001232"), ("USD", "0.0001848")])
def test_complete_tool_fragments_release_once_with_cache_price(llm, response, reason, currency, total):
    frames = [
        TEXT,
        _tool('{"id":'),
        _tool("42}", continuation=True),
        _end(reason=reason),
        _tail(USAGE),
        _tail({"server_tool_use": WEB}),
        DONE,
    ]
    chunks = list(_stream(llm, response, frames, currency))
    calls = [t for c in chunks for t in c.delta.message.tool_calls]
    assert [(t.id, t.function.name, t.function.arguments) for t in calls] == [
        ("call_1", "lookup", '{"id":42}')
    ]
    assert chunks[-1].delta.finish_reason == reason
    assert chunks[-1].delta.message.opaque_body["server_tool_use"] == WEB
    bill = _bill(chunks)
    assert (bill.currency, bill.total_price) == (currency, Decimal(total))


def test_sdk_finalization_failure_does_not_release_a_pending_tool(llm, response):
    seen = []
    frames = [TEXT, _tool(), _end(USAGE, "tool_calls"), DONE]
    with patch.object(type(llm), "_calc_response_usage", side_effect=InvokeError("failed")):
        with pytest.raises(InvokeError):
            seen.extend(_stream(llm, response, frames))
    assert not any(c.delta.message.tool_calls or c.delta.usage for c in seen)
    response.close.assert_called_once()


def test_cancel_closes_http_without_draining_or_settling(llm, response):
    def frames():
        yield TEXT
        raise AssertionError("A cancelled stream must not consume the tail.")

    stream = _stream(llm, response, frames())
    first = next(stream).delta
    assert first.message.content == "OK" and first.usage is None
    stream.close()
    response.close.assert_called_once()


def test_usage_just_before_empty_finish_survives_but_intermediate_usage_does_not(llm, response):
    bill = _bill(list(_stream(llm, response, [TEXT, _tail(USAGE), _end(), DONE])))
    assert bill.total_price == Decimal("0.001232")
    bill = _bill(list(_stream(llm, response, [_tail(USAGE), TEXT, _end(), DONE])))
    assert bill.total_price == 0


@pytest.mark.parametrize("stream", [False, True])
def test_failure_marker_cannot_be_hidden_by_valid_text(llm, response, stream):
    if stream:
        result = _stream(llm, response, [TEXT, _end(USAGE), {"status": "failed", "choices": []}, DONE])
    else:
        response.json.return_value = {
            "status": "failed",
            "choices": [{"message": {"content": "OK"}}],
            "usage": USAGE,
        }
        result = llm._handle_generate_response
    with pytest.raises(ERROR):
        if stream:
            list(result)
        else:
            result(MODEL, {"mode": "chat"}, response, [UserPromptMessage(content="Hi")])
