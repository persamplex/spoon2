"""Text subset of Chat Completions and Responses."""
import json
from time import time


class Problem(Exception):
    def __init__(self, code, message, param=None, status=400):
        self.status = status
        kind = {401:"authentication_error", 429:"rate_limit_error"}.get(
            status, "server_error" if status >= 500 else "invalid_request_error")
        self.body = {"error":dict(message=message, type=kind, param=param, code=code)}


def content(value, param):
    if isinstance(value, str) and value.strip():
        return value
    if isinstance(value, list) and value and all(
        isinstance(p, dict) and p.get("type") in ("text","input_text","output_text")
        and isinstance(p.get("text"), str) for p in value
    ):
        return content("".join(p["text"] for p in value), param)
    raise Problem("invalid_content", "Expected non-empty text.", param)


def parse(data, responses):
    if not isinstance(data, dict):
        raise Problem("invalid_request", "Expected a JSON object.")
    fields = {"model","stream","store","user"}
    fields |= {"input","instructions","reasoning"} if responses else {"messages","reasoning_effort","n"}
    for key in data.keys() - fields:
        raise Problem("unsupported_parameter", f"Unsupported parameter: {key}", key)
    if data.get("store", False) is not False:
        raise Problem("unsupported_parameter", "Storage is not supported.", "store")
    if data.get("n", 1) != 1 or type(data.get("n", 1)) is not int:
        raise Problem("invalid_value", "Only one answer is supported.", "n")
    if not isinstance(data.get("stream", False), bool):
        raise Problem("invalid_value", "Expected a boolean.", "stream")
    if not isinstance(data.get("model"), str) or not data["model"]:
        raise Problem("missing_required_parameter", "Specify a model.", "model")
    reasoning = data.get("reasoning", {})
    if not isinstance(reasoning, dict) or reasoning.keys() - {"effort"}:
        raise Problem("invalid_value", "Only reasoning.effort is supported.", "reasoning")
    param = "input" if responses else "messages"
    items = data.get(param)
    if responses and isinstance(items, str):
        items = [{"role":"user", "content":items}]
    if not isinstance(items, list) or not 1 <= len(items) <= 128:
        raise Problem("invalid_value", "Provide 1 to 128 messages.", param)
    turns = []
    if data.get("instructions") is not None:
        turns.append(("developer", content(data["instructions"], "instructions")))
    for item in items:
        if (not isinstance(item, dict) or item.get("role") not in ("system","developer","user","assistant")
                or item.get("type","message") != "message" or item.keys() - {"type","role","content"}):
            raise Problem("invalid_message", "Expected a text message with a supported role.", param)
        turns.append((item["role"], content(item.get("content"), param)))
    if turns[-1][0] != "user":
        raise Problem("invalid_message", "The final message must be from the user.", param)
    return turns, reasoning.get("effort", data.get("reasoning_effort"))


def render(turns):
    prompt = turns[0][1] if len(turns) == 1 else "\n\n".join(f"{r}: {v}" for r,v in turns)
    if len(prompt) > 16000:
        raise Problem("context_length_exceeded", "Text exceeds 16,000 characters.", "messages")
    return prompt


def completion(uid, model, answer):
    message = dict(role="assistant",content=answer,refusal=None)
    return dict(id="chatcmpl-"+uid, object="chat.completion", created=int(time()), model=model,
                choices=[dict(index=0, message=message, finish_reason="stop", logprobs=None)])


def response(uid, model, answer, data):
    part = dict(type="output_text",text=answer,annotations=[])
    item = dict(type="message",id="msg_"+uid,role="assistant",status="completed",content=[part])
    return dict(id="resp_"+uid, object="response",created_at=int(time()),status="completed",
                model=model,output=[item],error=None,incomplete_details=None,store=False,
                instructions=data.get("instructions"),tools=[],tool_choice="none",parallel_tool_calls=False,
                metadata={},usage=None,temperature=None,top_p=None,reasoning=data.get("reasoning"))


def events(result):
    if result["object"] == "chat.completion":
        answer = result["choices"][0]["message"]["content"]
        for delta in [{"role":"assistant","content":""},{"content":answer},{}]:
            choice = dict(index=0,delta=delta,finish_reason=None if delta else "stop",logprobs=None)
            yield None, dict(result, object="chat.completion.chunk", choices=[choice])
        yield None, None
        return
    item = result["output"][0]
    part = item["content"][0]
    running = dict(result, status="in_progress",output=[])
    index = dict(output_index=0, content_index=0, item_id=item["id"])
    frames = [
        ("created",dict(response=running)),
        ("in_progress",dict(response=running)),
        ("output_item.added",dict(output_index=0,item=dict(item,content=[],status="in_progress"))),
        ("content_part.added",dict(index,part=dict(part,text=""))),
        ("output_text.delta",dict(index,delta=part["text"],logprobs=[])),
        ("output_text.done",dict(index,text=part["text"],logprobs=[])),
        ("content_part.done",dict(index,part=part)),
        ("output_item.done",dict(output_index=0,item=item)),
        ("completed",dict(response=result)),
    ]
    for seq,(name,payload) in enumerate(frames):
        event = "response." + name
        yield event, dict(payload,type=event,sequence_number=seq)


class Frames:
    def __init__(self, uid, data, responses):
        self.uid, self.data, self.responses = uid, data, responses
        self.sequence = 0

    def result(self, text):
        model = self.data["model"]
        if self.responses:
            return response(self.uid,model,text,self.data)
        return completion(self.uid,model,text)

    def blocks(self, text, done=False):
        frames = list(events(self.result(text)))
        index = 4 if self.responses else 1
        start = index + 1 if done else index if self.sequence else 0
        for event, body in frames[start:None if done else index+1]:
            if event:
                body["sequence_number"] = self.sequence
            self.sequence += 1
            prefix = f"event: {event}\n" if event else ""
            data = "[DONE]" if body is None else json.dumps(body,ensure_ascii=False)
            yield (prefix + "data: " + data + "\n\n").encode()
