"""Text subset of Chat Completions and Responses."""

import json
import re

import tiktoken
from jsonschema import Draft202012Validator, SchemaError


class Problem(Exception):
    def __init__(self, code, message, param=None, status=400):
        self.status = status
        kind = {401: "authentication_error", 429: "rate_limit_error"}.get(
            status, "server_error" if status >= 500 else "invalid_request_error"
        )
        self.body = {"error": dict(message=message, type=kind, param=param, code=code)}


ENC = tiktoken.get_encoding("o200k_base")


def require(ok, field):
    if not ok:
        raise Problem("invalid_value", f"Invalid value for {field}.", field)


def compact(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def tokens(text):
    return ENC.encode_ordinary(text)


def cap(data):
    return next(
        (
            data[k]
            for k in ("max_completion_tokens", "max_tokens", "max_output_tokens")
            if data.get(k) is not None
        ),
        None,
    )


def live_prefix(text, data):
    """Only emit text that cannot become part of a cross-chunk stop or exceed the budget."""
    stops = data.get("stop") or []
    stops = [stops] if isinstance(stops,str) else stops
    end = len(text)
    for stop in stops:
        index = text.find(stop)
        if index >= 0:
            end = min(end,index)
        else:
            # Withhold only the suffix that might grow into this stop sequence.
            start = text.find(stop[0],max(0,len(text)-len(stop)+1))
            while start >= 0 and start < end:
                if stop.startswith(text[start:]):
                    end = start
                    break
                start = text.find(stop[0],start+1)
    text = text[:end]
    budget = cap(data)
    if not budget or len(text.encode()) <= budget:
        return text
    # Appending text can change the last tokens. Finalization flushes the tail.
    stable, _ = ENC.encode_with_unstable(text,disallowed_special=())
    confirmed = ENC.decode(stable[:budget],errors="ignore")
    byte_prefix = text.encode()[:budget].decode(errors="ignore")
    return max(confirmed,byte_prefix,key=len)


def limit(text, data):
    stops = data.get("stop") or []
    for stop in [stops] if isinstance(stops, str) else stops:
        text = text.partition(stop)[0]
    count = cap(data)
    if count:
        ids = tokens(text)
        if len(ids) > count:
            return ENC.decode(ids[:count], errors="ignore"), "length"
    return text, "stop"


def check_schema(schema, field):
    # Untrusted schemas must never resolve references or execute regexes.
    require(isinstance(schema, dict), field)

    def visit(value, depth):
        require(depth < 32, field)
        if isinstance(value, dict):
            require(
                not value.keys()
                & {
                    "$ref",
                    "$dynamicRef",
                    "pattern",
                    "patternProperties",
                    "$schema",
                    "$id",
                },
                field,
            )
            for child in value.values():
                visit(child, depth + 1)
        elif isinstance(value, list):
            for child in value:
                visit(child, depth + 1)

    visit(schema, 0)
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError:
        require(False, field)


def definitions(data, responses):
    tools = data.get("tools") or []
    require(isinstance(tools, list) and len(tools) <= 128, "tools")
    result = {}
    for tool in tools:
        require(isinstance(tool, dict) and tool.get("type") == "function", "tools")
        fn = tool if responses else tool.get("function")
        require(isinstance(fn, dict), "tools")
        name = fn.get("name")
        require(
            isinstance(name, str)
            and re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", name)
            and name not in result,
            "tools",
        )
        result[name] = fn
    return result


def choice(data):
    val = data.get("tool_choice", "auto")
    if isinstance(val, dict):
        fn = val.get("function", val)
        require(
            val.get("type") == "function"
            and isinstance(fn, dict)
            and isinstance(fn.get("name"), str),
            "tool_choice",
        )
        return fn["name"]
    require(val in ("none", "auto", "required"), "tool_choice")
    return val


def output_format(data):
    fmt = data.get(
        "response_format", data.get("text", {}).get("format", {"type": "text"})
    )
    require(
        isinstance(fmt, dict)
        and fmt.get("type") in ("text", "json_object", "json_schema"),
        "response_format",
    )
    return fmt


def validate(data, responses):
    fields = {
        "model",
        "stream",
        "stream_options",
        "store",
        "user",
        "metadata",
        "temperature",
        "top_p",
        "tools",
        "tool_choice",
        "parallel_tool_calls",
        "service_tier",
        "safety_identifier",
        "prompt_cache_key",
        "prompt_cache_retention",
    }
    if responses:
        fields.update(
            (
                "input",
                "instructions",
                "reasoning",
                "max_output_tokens",
                "text",
                "truncation",
                "include",
                "background",
                "previous_response_id",
            )
        )
    else:
        fields.update(
            (
                "messages",
                "reasoning_effort",
                "n",
                "max_tokens",
                "max_completion_tokens",
                "stop",
                "response_format",
                "frequency_penalty",
                "presence_penalty",
                "seed",
                "logprobs",
                "modalities",
                "verbosity",
            )
        )
    for k in data:
        if k not in fields:
            raise Problem("unsupported_parameter", f"Unsupported parameter: {k}", k)
    for k in ("store", "background", "logprobs"):
        require(data.get(k, False) is False, k)
    require(data.get("previous_response_id") is None, "previous_response_id")
    require(data.get("modalities", ["text"]) == ["text"], "modalities")
    require(data.get("include", []) in ([], ["reasoning.encrypted_content"]), "include")
    require(type(data.get("parallel_tool_calls", True)) is bool, "parallel_tool_calls")
    require(isinstance(data.get("metadata", {}), dict), "metadata")
    require(isinstance(data.get("text", {}), dict), "text")
    require(type(data.get("seed", 0)) is int, "seed")
    require(
        not (data.get("max_tokens") and data.get("max_completion_tokens")), "max_tokens"
    )
    for k in ("max_tokens", "max_completion_tokens", "max_output_tokens"):
        if k in data:
            require(type(data[k]) is int and data[k] > 0, k)
    for k, low, high in [
        ("temperature", 0, 2),
        ("top_p", 0, 1),
        ("frequency_penalty", -2, 2),
        ("presence_penalty", -2, 2),
    ]:
        v = data.get(k, 0)
        require(type(v) in (float, int) and low <= v <= high, k)
    stops = data.get("stop", [])
    if isinstance(stops, str):
        stops = [stops]
    require(
        isinstance(stops, list)
        and len(stops) <= 4
        and all(isinstance(s, str) and s for s in stops),
        "stop",
    )
    options = data.get("stream_options", {})
    require(
        isinstance(options, dict)
        and not options.keys() - {"include_usage", "include_obfuscation"}
        and all(type(v) is bool for v in options.values())
        and (not options or data.get("stream")),
        "stream_options",
    )
    require(isinstance(data.get("tools", []), list), "tools")
    tools = definitions(data, responses)
    for fn in tools.values():
        if fn.get("strict"):
            check_schema(fn.get("parameters"), "tools")
    mode = choice(data)
    if isinstance(data.get("tool_choice"), dict):
        require(mode in tools, "tool_choice")
    if mode == "required":
        require(tools, "tool_choice")
    fmt = output_format(data)
    if fmt["type"] == "json_schema":
        spec = fmt.get("json_schema", fmt)
        require(isinstance(spec, dict), "response_format")
        check_schema(spec.get("schema"), "response_format")


def uses_tools(data):
    return bool(data.get("tools")) and data.get("tool_choice") != "none"


def instructions(data):
    fmt = output_format(data)
    if uses_tools(data):
        return (
            'Return only raw JSON. For a final answer use {"content":"answer","tool_calls":[]}. '
            'For function calls use {"content":null,"tool_calls":[{"name":"function_name","arguments":{}}]}. '
            "Do not execute tools. Follow these settings. The format applies to the final content string. "
            + compact(
                dict(
                    tools=data["tools"],
                    tool_choice=data.get("tool_choice", "auto"),
                    parallel_tool_calls=data.get("parallel_tool_calls", True),
                    format=fmt,
                )
            )
        )
    if fmt["type"] != "text":
        return "Return only raw JSON matching this format: " + compact(fmt)
    return ""


def tool_guide(data, responses):
    names = list(definitions(data, responses))
    if isinstance(data.get("tool_choice"), dict):
        names = [choice(data)]
    allowed = compact(names)
    if len(allowed) > 1600:
        allowed = "see the tools array in the transcript"
    return (
        "Allowed function names: " + allowed + ". Use only exact names and declared arguments. "
        "Follow tool_choice. Do not execute tools. Return only raw JSON without markdown. "
        'For a call set content to null and tool_calls to an array of objects with name and arguments. '
        'For a final reply put content first: {"content":"answer","tool_calls":[]}.'
    )


def unpack(answer, data, responses, uid):
    calls = []
    if not uses_tools(data) and output_format(data)["type"] == "text":
        return answer, calls
    try:
        raw = answer.strip()
        if raw.startswith("```") and raw.endswith("```"):
            raw = raw.split("\n", 1)[-1][:-3]
        reason = "invalid_json"
        obj = json.loads(raw)
        compact(obj).encode()
        if uses_tools(data):
            tools = definitions(data, responses)
            mode = choice(data)
            reason = "invalid_envelope"
            items = obj.get("tool_calls", [])
            if not isinstance(items, list) or len(items) > (
                128 if data.get("parallel_tool_calls", True) else 1
            ):
                raise ValueError
            for i, item in enumerate(items):
                reason = "invalid_call"
                fn = item.get("function", item)
                name = fn["name"]
                reason = "unknown_tool"
                spec = tools[name]
                reason = "wrong_tool"
                if isinstance(data.get("tool_choice"), dict) and mode != name:
                    raise ValueError
                reason = "invalid_arguments"
                args = fn["arguments"]
                if isinstance(args, str):
                    args = json.loads(args)
                if not isinstance(args, dict) or (
                    spec.get("strict")
                    and not Draft202012Validator(spec["parameters"]).is_valid(args)
                ):
                    raise ValueError
                calls.append(
                    dict(
                        id=f"call_{uid}_{i}",
                        type="function",
                        function=dict(name=name, arguments=compact(args)),
                    )
                )
            compact(calls).encode()
            if calls:
                return None, calls
            reason = "required_call_missing"
            if mode != "auto" or isinstance(data.get("tool_choice"), dict):
                raise ValueError
            reason = "missing_content"
            obj = obj["content"]
        reason = "invalid_content"
        fmt = output_format(data)
        if fmt["type"] == "text":
            if not isinstance(obj, str) or not obj.strip():
                raise ValueError
            return obj, calls
        if isinstance(obj, str) and uses_tools(data):
            obj = json.loads(obj)
        if fmt["type"] == "json_object" and not isinstance(obj, dict):
            raise ValueError
        reason = "schema_mismatch"
        if fmt["type"] == "json_schema" and not Draft202012Validator(
            fmt.get("json_schema", fmt)["schema"]
        ).is_valid(obj):
            raise ValueError
        return compact(obj), calls
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        error = Problem(
            "invalid_model_json",
            f"Website returned an invalid structured reply ({reason}). Request ID: req_{uid}",
            status=502,
        )
        error.reason = reason
        raise error from None
