"""Decode the website envelope. Only top-level content may reach a text client."""
import json
import re

FORMAT = ('Return only raw JSON, no markdown. Use exactly {"content":"your full answer","tool_calls":[]}. '
          'Put content first. Escape newlines and quotes. No tools are available.')
CORRECT = "Your previous response had an invalid format. Reformat that answer without repeating the question. " + FORMAT
START = re.compile(r'^\s*\{\s*"content"\s*:\s*(")')


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("duplicate key")
    return dict(pairs)


def decode(raw):
    try:
        obj = json.loads(raw, object_pairs_hook=unique)
        if isinstance(obj, dict) and list(obj) == ["content","tool_calls"] and isinstance(obj["tool_calls"],list):
            value = obj["content"]
            if isinstance(value,str) and value.strip():
                value.encode()
                return value
    except (ValueError, RecursionError):
        pass
    return None


def partial(raw):
    match = START.match(raw)
    if not match:
        return ""
    text = raw[match.start(1):]
    try:
        value, _ = json.JSONDecoder().raw_decode(text)
    except ValueError:
        # A DOM snapshot can end inside an escape or a surrogate pair.
        try:
            value = json.loads(text + '"')
        except ValueError:
            return ""
    try:
        value.encode()
        return value
    except UnicodeError:
        return ""


class Output:
    def __init__(self, emit):
        self.emit = emit
        self.sent = ""

    async def write(self, text, final=False):
        if not self.emit:
            return
        if not text.startswith(self.sent):
            if final:
                raise ValueError("stream_changed")
            return
        if len(text) > len(self.sent):
            await self.emit(text[len(self.sent):])
            self.sent = text
