"""Text subset of Chat Completions and Responses."""

import json
from time import time

from api.options import (
    Problem,
    cap,
    compact,
    instructions,
    limit,
    require,
    tokens,
    unpack,
    validate,
)


def content(value, param):
    if isinstance(value, str) and value.strip():
        return value
    if (
        isinstance(value, list)
        and value
        and all(
            isinstance(p, dict)
            and p.get("type") in ("text", "input_text", "output_text")
            and isinstance(p.get("text"), str)
            for p in value
        )
    ):
        return content("".join(p["text"] for p in value), param)
    raise Problem("invalid_content", "Expected non-empty text.", param)


def function_turn(call):
    # Clients may omit response-only metadata or serialize arguments differently.
    fn = call.get("function", call)
    args = fn["arguments"]
    try:
        args = json.loads(args)
    except ValueError:
        pass
    return dict(call_id=call.get("call_id") or call.get("id"), name=fn["name"], arguments=args)


def assistant_turn(item):
    if item.get("type") == "function_call":
        return ("assistant", compact(function_turn(item)))
    if item.get("tool_calls"):
        return ("assistant", compact(dict(content=item.get("content") or None,
                        tool_calls=[function_turn(c) for c in item["tool_calls"]])))
    return ("assistant", content(item["content"],"content"))


def delivered(result):
    if result["object"] == "chat.completion":
        choice = result["choices"][0]
        if choice["finish_reason"] == "length" or choice["message"]["content"] == "":
            return []
        return [assistant_turn(choice["message"])]
    if result["status"] != "completed":
        return []
    return [assistant_turn(item) for item in result["output"]]


def parse(data, responses):
    if not isinstance(data, dict):
        raise Problem("invalid_request", "Expected a JSON object.")
    validate(data, responses)
    if data.get("n", 1) != 1 or type(data.get("n", 1)) is not int:
        raise Problem("invalid_value", "Only one answer is supported.", "n")
    if not isinstance(data.get("stream", False), bool):
        raise Problem("invalid_value", "Expected a boolean.", "stream")
    if not isinstance(data.get("model"), str) or not data["model"]:
        raise Problem("missing_required_parameter", "Specify a model.", "model")
    reasoning = data.get("reasoning", {})
    if not isinstance(reasoning, dict) or reasoning.keys() - {
        "effort",
        "summary",
        "generate_summary",
    }:
        raise Problem("invalid_value", "Invalid reasoning settings.", "reasoning")
    param = "input" if responses else "messages"
    items = data.get(param)
    if responses and isinstance(items, str):
        items = [{"role": "user", "content": items}]
    if not isinstance(items, list) or not 1 <= len(items) <= 128:
        raise Problem("invalid_value", "Provide 1 to 128 messages.", param)
    turns = []
    if data.get("instructions") is not None:
        turns.append(("developer", content(data["instructions"], "instructions")))
    for item in items:
        require(isinstance(item, dict), param)
        role = item.get("role")
        kind = item.get("type", "message")
        if responses and kind == "function_call":
            require(
                all(
                    isinstance(item.get(k), str)
                    for k in ("name", "arguments", "call_id")
                ),
                param,
            )
            turns.append(assistant_turn(item))
        elif (responses and kind == "function_call_output") or (
            not responses and role == "tool"
        ):
            key = "call_id" if responses else "tool_call_id"
            value = item.get("output" if responses else "content")
            require(isinstance(item.get(key), str), param)
            turns.append(
                (
                    "tool",
                    compact(
                        dict(
                            call_id=item[key],
                            output=value
                            if isinstance(value, str)
                            else content(value, param),
                        )
                    ),
                )
            )
        elif not responses and role == "assistant" and item.get("tool_calls"):
            calls = item["tool_calls"]
            require(
                isinstance(calls, list)
                and all(
                    isinstance(c, dict)
                    and isinstance(c.get("id"), str)
                    and isinstance(c.get("function"), dict)
                    and all(
                        isinstance(c["function"].get(k), str)
                        for k in ("name", "arguments")
                    )
                    for c in calls
                ),
                param,
            )
            turns.append(assistant_turn(item))
        else:
            require(
                role in ("system", "developer", "user", "assistant")
                and kind == "message"
                and not item.keys()
                - {
                    "type",
                    "role",
                    "content",
                    "name",
                    "id",
                    "status",
                    "refusal",
                    "annotations",
                    "tool_calls",
                    "phase",
                },
                param,
            )
            turns.append((role, content(item.get("content"), param)))
    if turns[-1][0] not in ("user", "tool"):
        raise Problem(
            "invalid_message", "Expected a user message or tool result.", param
        )
    extra = instructions(data)
    if extra:
        turns.append(("developer", extra))
    return turns, reasoning.get("effort", data.get("reasoning_effort"))


def render(turns):
    prompt = (
        turns[0][1] if len(turns) == 1 else "\n\n".join(f"{r}: {v}" for r, v in turns)
    )
    if len(prompt) > 131072:
        raise Problem(
            "context_length_exceeded", "Text exceeds 131,072 characters.", "messages"
        )
    return prompt


class Frames:
    def __init__(self, uid, data, responses):
        self.uid, self.data, self.responses = uid, data, responses
        self.sequence = 0
        self.created = int(time())

    def result(self, answer, *, opening=False):
        data = self.data
        text, calls = ("", []) if opening else unpack(answer, data, self.responses, self.uid)
        if calls:
            count = len(tokens(compact([c["function"] for c in calls])))
            reason = "tool_calls"
            if cap(data) and count > cap(data):
                calls, text, reason, count = [], "", "length", 0
        else:
            text, reason = limit(text, data)
            count = len(tokens(text))
        prompt = 0 if opening else len(
            tokens(
                compact(
                    {
                        k: data[k]
                        for k in (
                            "messages",
                            "instructions",
                            "input",
                            "tools",
                            "text",
                            "response_format",
                        )
                        if k in data
                    }
                )
            )
        )
        base = dict(model=data["model"])
        if not self.responses:
            msg = dict(role="assistant", content=text, refusal=None)
            if calls:
                msg["tool_calls"] = calls
            return dict(
                base,
                id="chatcmpl-" + self.uid,
                object="chat.completion",
                created=self.created,
                choices=[
                    dict(index=0, message=msg, finish_reason=reason, logprobs=None)
                ],
                usage=dict(
                    prompt_tokens=prompt,
                    completion_tokens=count,
                    total_tokens=prompt + count,
                ),
            )
        status = "incomplete" if reason == "length" else "completed"
        items = [
            dict(
                id=f"fc_{self.uid}_{i}",
                call_id=c["id"],
                type="function_call",
                status="completed",
                **c["function"],
            )
            for i, c in enumerate(calls)
        ]
        if not items:
            part = dict(type="output_text", text=text, annotations=[], logprobs=[])
            items = [
                dict(
                    type="message",
                    id="msg_" + self.uid,
                    role="assistant",
                    status=status,
                    content=[part],
                )
            ]
        return dict(
            base,
            id="resp_" + self.uid,
            object="response",
            created_at=self.created,
            status=status,
            output=items,
            error=None,
            incomplete_details=dict(reason="max_output_tokens")
            if status == "incomplete"
            else None,
            store=False,
            instructions=data.get("instructions"),
            tools=data.get("tools", []),
            tool_choice=data.get("tool_choice", "auto"),
            parallel_tool_calls=data.get("parallel_tool_calls", True),
            metadata=data.get("metadata", {}),
            max_output_tokens=cap(data),
            usage=dict(
                input_tokens=prompt,
                output_tokens=count,
                total_tokens=prompt + count,
                input_tokens_details=dict(cached_tokens=0),
                output_tokens_details=dict(reasoning_tokens=0),
            ),
            temperature=None,
            top_p=None,
            reasoning=data.get("reasoning"),
            text=data.get("text", {"format": {"type": "text"}}),
        )

    def chat_events(self, delta, result):
        include = self.data.get("stream_options", {}).get("include_usage", False)

        def chunk(change, finish=None):
            choice = dict(index=0, delta=change, finish_reason=finish, logprobs=None)
            body = dict(
                id="chatcmpl-" + self.uid,
                object="chat.completion.chunk",
                created=self.created,
                model=self.data["model"],
                choices=[choice],
            )
            if include:
                body["usage"] = None
            return body

        if not self.sequence:
            yield None, chunk(dict(role="assistant", content=""))
        if delta:
            yield None, chunk(dict(content=delta))
        if result:
            choice = result["choices"][0]
            for i, call in enumerate(choice["message"].get("tool_calls", [])):
                yield None, chunk(dict(tool_calls=[dict(call, index=i)]))
            yield None, chunk({}, choice["finish_reason"])
            if include:
                yield None, dict(chunk({}), choices=[], usage=result["usage"])
            yield None, None

    def response_events(self, delta, result):
        opening = not self.sequence
        if opening:
            running = dict(
                result or self.result("",opening=True),
                status="in_progress",
                output=[],
                usage=None,
                incomplete_details=None,
            )
            yield "created", dict(response=running)
            yield "in_progress", dict(response=running)
        items = (
            result["output"]
            if result
            else [dict(type="message", id="msg_" + self.uid, role="assistant")]
        )
        for i, item in enumerate(items):
            idx = dict(output_index=i, item_id=item["id"])
            if item["type"] == "function_call":
                yield (
                    "output_item.added",
                    dict(
                        output_index=i,
                        item=dict(item, arguments="", status="in_progress"),
                    ),
                )
                yield (
                    "function_call_arguments.delta",
                    dict(idx, delta=item["arguments"]),
                )
                yield (
                    "function_call_arguments.done",
                    dict(idx, arguments=item["arguments"], name=item["name"]),
                )
            else:
                idx["content_index"] = 0
                if opening:
                    yield (
                        "output_item.added",
                        dict(
                            output_index=i,
                            item=dict(item, content=[], status="in_progress"),
                        ),
                    )
                    yield (
                        "content_part.added",
                        dict(
                            idx,
                            part=dict(
                                type="output_text", text="", annotations=[], logprobs=[]
                            ),
                        ),
                    )
                if delta:
                    yield "output_text.delta", dict(idx, delta=delta, logprobs=[])
                if result:
                    part = item["content"][0]
                    yield "output_text.done", dict(idx, text=part["text"], logprobs=[])
                    yield "content_part.done", dict(idx, part=part)
            if result:
                yield "output_item.done", dict(output_index=i, item=item)
        if result:
            yield result["status"], dict(response=result)

    def blocks(self, delta="", result=None):
        events = self.response_events if self.responses else self.chat_events
        for event, body in events(delta, result):
            if event:
                event = "response." + event
                body.update(type=event, sequence_number=self.sequence)
            self.sequence += 1
            prefix = f"event: {event}\n" if event else ""
            payload = "[DONE]" if body is None else compact(body)
            yield (prefix + "data: " + payload + "\n\n").encode()
