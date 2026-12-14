"""Read and validate Spoon2 server settings."""

from dataclasses import dataclass
import os
import re

EXTENSION_ORIGIN = re.compile(r"chrome-extension://[a-p]{32}")


def credential(name, minimum=32, required=True):
    value = os.environ.get(name, "")
    if (required or value) and (len(value) < minimum or not value.isascii() or not value.isprintable() or value != value.strip()):
        raise SystemExit(f"{name} must contain at least {minimum} printable ASCII characters without leading or trailing spaces")
    return value


@dataclass(frozen=True)
class Settings:
    shared_secret: str
    operator_key: str
    panel_password: str
    panel_origin: str
    allowed_origin: re.Pattern
    device_db: str

    @classmethod
    def from_env(cls):
        keys = (
            credential("SPOON2_SECRET"),
            credential("SPOON2_OPERATOR_KEY"),
            credential("SPOON2_PANEL_PASSWORD", minimum=12, required=False),
        )
        configured_keys = [key for key in keys if key]
        if len(configured_keys) != len(set(configured_keys)):
            raise SystemExit("Use distinct Spoon2 keys")
        origin = os.environ.get("SPOON2_EXTENSION_ORIGIN")
        if origin and not EXTENSION_ORIGIN.fullmatch(origin):
            raise SystemExit("SPOON2_EXTENSION_ORIGIN must be a Chrome extension origin")
        return cls(
            *keys, os.environ.get("SPOON2_PANEL_ORIGIN", ""),
            re.compile(re.escape(origin)) if origin else EXTENSION_ORIGIN,
            os.environ.get("SPOON2_DEVICE_DB", "/data/devices.sqlite"),
        )
