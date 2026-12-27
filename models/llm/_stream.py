"""Read terminal DeepSeek usage independently from metadata and rolling counts."""

import json

from dify_plugin.errors.model import InvokeError

from models.pricing import matching_usage_field, sdk_counts

_FAILED = {"error", "failed", "cancelled", "canceled", "abort", "aborted", "incomplete"}
_BILLING = {
    "prompt_tokens",
    "completion_tokens",
    "total_tokens",
    "prompt_cache_hit_tokens",
    "prompt_cache_miss_tokens",
    "total_price",
    "currency",
    "cost",
    "cost_currency",
    "prompt_price",
    "completion_price",
    "input_cost",
    "output_cost",
}


def require_success(event):
    if event.get("error") is not None or any(
        str(event.get(field)).strip().lower() in _FAILED
        for field in ("type", "status", "finish_reason")
    ):
        # Preserve the SDK's ValueError contract without exposing the payload.
        raise ValueError("DeepSeek response unavailable.")


def check_tools(message, reason, *, stream):
    """A complete argument object and a successful tool finish are both required."""
    calls = {}
    for call in message.tool_calls or ():
        if (stream or reason) and reason not in {
            "stop",
            "tool_calls",
            "function_call",
            "tool_use",
            "end_turn",
        }:
            raise InvokeError("DeepSeek did not finish its tool calls.")
        if not (call.id or "").strip() or not (call.function.name or "").strip():
            raise InvokeError("DeepSeek returned an incomplete tool call.")
        try:
            args = json.loads(call.function.arguments)
            if not isinstance(args, dict):
                raise ValueError
            json.dumps(args, allow_nan=False)
        except (TypeError, ValueError, RecursionError):
            raise InvokeError("DeepSeek returned invalid tool arguments.") from None
        if calls.setdefault(call.id, call).function != call.function:
            raise InvokeError("DeepSeek returned conflicting tool calls.")
    if calls:
        message.tool_calls = list(calls.values())


def _frames(response, kwargs):
    for frame in response.iter_lines(**kwargs):
        # A gateway may use CRLF even when the SDK splits on LF pairs.
        for raw in frame.replace("\r\n", "\n").split("\n\n"):
            data = []
            for line in raw.strip().splitlines():
                line = line.strip()
                if not line or line.startswith((":", "id:", "retry:")):
                    continue
                if line.startswith("event:"):
                    if line[6:].strip().lower() in _FAILED:
                        raise InvokeError("DeepSeek stream reported an error.")
                    continue
                data.append(line.removeprefix("data:").lstrip())
            if data:
                yield "\n".join(data)


class StreamResponse:
    def __init__(self, response):
        self.response = response
        self.metadata = {}
        self.created = None
        self.final_usage = {}
        self.conflict = False
        self.reason = None
        self.confirmed = False
        self._ids = {}
        self._names = {}

    def _merge(self, raw):
        # A second terminal packet is an update to the same snapshot. Never
        # sum snapshots. Ignore empty packets and tool-only metadata.
        if raw is None or raw == {}:
            return
        if not isinstance(raw, dict) or not isinstance(self.final_usage, dict):
            if self.final_usage:
                self.conflict = True
            else:
                self.final_usage = raw
            return
        fields = {k: raw[k] for k in _BILLING & raw.keys() if raw[k] is not None}
        details = raw.get("prompt_tokens_details")
        if isinstance(details, dict) and details.get("cached_tokens") is not None:
            fields["prompt_tokens_details"] = {"cached_tokens": details["cached_tokens"]}
        # Do not let a conflicting second quote fall back to the public table.
        for left, right in (
            ("total_price", "cost"),
            ("currency", "cost_currency"),
            ("prompt_price", "input_cost"),
            ("completion_price", "output_cost"),
        ):
            for old, new in ((left, right), (right, left)):
                if (
                    old in self.final_usage
                    and new in fields
                    and not matching_usage_field(old, self.final_usage[old], fields[new])
                ):
                    self.conflict = True
        for key, value in fields.items():
            previous = self.final_usage.setdefault(key, value)
            if not matching_usage_field(key, previous, value):
                self.conflict = True

    def _tool_ids(self, calls):
        # SDK 0.10.2 appends anonymous fragments to the last tool, which is
        # ambiguous when a gateway interleaves more than one tool.
        if not isinstance(calls, list):
            raise InvokeError("Invalid DeepSeek tool list.")
        for call in calls:
            if not isinstance(call, dict) or not isinstance(call.get("function"), dict):
                raise InvokeError("Invalid DeepSeek tool fragment.")
            index = call.get("index")
            if index is not None and (
                not isinstance(index, int) or isinstance(index, bool) or index < 0
            ):
                raise InvokeError("Invalid DeepSeek tool index.")
            tool_id = call.get("id") or self._ids.get(index)
            if not tool_id and index is None and len(self._names) == 1:
                tool_id = next(iter(self._names))
            if not isinstance(tool_id, str) or not tool_id.strip():
                raise InvokeError("Missing DeepSeek tool identifier.")
            if index is not None and self._ids.setdefault(index, tool_id) != tool_id:
                raise InvokeError("Conflicting DeepSeek tool identifiers.")
            call["id"] = tool_id
            name = call["function"].get("name")
            if name and self._names.setdefault(tool_id, name) != name:
                raise InvokeError("Conflicting DeepSeek tool names.")

    def iter_lines(self, **kwargs):
        reasoning = []
        done = saw_choice = False
        for data in _frames(self.response, kwargs):
            if data == "[DONE]":
                done = True
                break
            try:
                chunk = json.loads(data)
            except (ValueError, RecursionError):
                raise InvokeError("Malformed DeepSeek stream event.") from None
            if not isinstance(chunk, dict):
                raise InvokeError("Invalid DeepSeek stream event.")
            require_success(chunk)
            if self.created is None:
                self.created = chunk.get("created")
            usage = chunk.get("usage")
            if isinstance(usage, dict) and "server_tool_use" in usage:
                self.metadata["server_tool_use"] = usage["server_tool_use"]
            choices = chunk.get("choices")
            if choices == [] or (choices is None and isinstance(usage, dict)):
                self._merge(usage)
                continue
            if not isinstance(choices, list) or not isinstance(choices[0], dict):
                raise InvokeError("Invalid DeepSeek stream choices.")
            choice = choices[0]
            require_success(choice)
            reason = choice.get("finish_reason")
            delta = choice.get("delta") or {}
            if not isinstance(delta, dict) or (
                reason is not None and (not isinstance(reason, str) or not reason.strip())
            ):
                raise InvokeError("Invalid or failed DeepSeek stream choice.")
            if self.reason and (delta or (reason and self.reason != reason)):
                raise InvokeError("DeepSeek sent conflicting completion events.")
            if not self.reason and (delta or not reason):
                # A usage-only frame followed by more text was not terminal.
                self.final_usage = {}
                self.conflict = False
            saw_choice = True
            if reason:
                self.reason = reason
                self._merge(usage)
            if delta.get("tool_calls"):
                self._tool_ids(delta["tool_calls"])
            if delta.get("reasoning_content"):
                reasoning.append(delta["reasoning_content"])
            if (choice.get("server_tool_event") or {}).get("type") == "step_reasoning_done":
                reasoning.clear()
            for field in ("server_tool_calls", "annotations", "title", "refusal"):
                if field in delta:
                    self.metadata[field] = delta[field]
            if reason and "server_tool_calls" in self.metadata:
                self.metadata["reasoning_content"] = "".join(reasoning)
            # Let the SDK parse the original deltas but supply totals only once.
            chunk.pop("usage", None)
            yield json.dumps(chunk, ensure_ascii=False)

        counts = sdk_counts(self.final_usage)
        distinct_usage = isinstance(self.final_usage, dict) and all(
            isinstance(self.final_usage.get(key), int)
            and not isinstance(self.final_usage[key], bool)
            and self.final_usage[key] == value
            for key, value in counts.items()
        )
        if not (self.reason or distinct_usage or (saw_choice and done)):
            raise InvokeError("DeepSeek stream ended without a completion marker.")
        self.confirmed = True
        yield json.dumps({"choices": [], "usage": counts})
