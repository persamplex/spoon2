"""Describe authenticated connections without exposing transport data."""

from dataclasses import dataclass, field

from trace_log import timestamp, trace, trace_id


@dataclass(frozen=True)
class Device:
    kind: str
    id: str = field(default_factory=trace_id)
    connected_at: str = field(default_factory=timestamp)

    def snapshot(self):
        return {"id": self.id, "kind": self.kind, "connected_at": self.connected_at}


def record_presence(device, event):
    trace(event, device.id, device_kind=device.kind)
