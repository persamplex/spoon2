"""Read the panel connection key and store it with Windows DPAPI."""

import json
import os
import re
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlparse

NATIVE_PATH = "/spoon2/native/ws"
WINDOWS_DATA = Path(os.getenv("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "Spoon2"
PROFILE_PATH = WINDOWS_DATA / "connection.dpapi"
DPAPI_COMMANDS = {
    "protect": "$secret = ConvertTo-SecureString -String $inputText -AsPlainText -Force; "
               "[Console]::Write((ConvertFrom-SecureString -SecureString $secret))",
    "unprotect": "$secret = ConvertTo-SecureString -String $inputText; "
                 "[Console]::Write(([Net.NetworkCredential]::new('', $secret)).Password)",
}


@dataclass(frozen=True)
class Connection:
    server: str
    device_id: str | None
    secret: str = field(repr=False)


def server_url(value):
    url = urlparse(value)
    if (url.scheme != "wss" or not url.hostname or url.username or url.password
            or url.query or url.fragment or url.path.rstrip("/") != NATIVE_PATH):
        raise ValueError(f"Use wss://HOST{NATIVE_PATH}.")
    return url._replace(path=NATIVE_PATH).geturl()


def parse_connection_key(value):
    value = value.strip()
    if not value.startswith("SP2:"):
        raise ValueError("Paste the connection key shown in the Spoon2 panel.")
    parts = value[4:].rsplit(":", 2)
    if len(parts) != 3:
        raise ValueError("Invalid Spoon2 connection key.")
    host, device_id, secret = parts
    if (not host or not host.isascii() or any(char.isspace() or char in "/?#@" for char in host)
            or not re.fullmatch(r"[a-f0-9]{32}", device_id)
            or not re.fullmatch(r"[a-f0-9]{64}", secret)):
        raise ValueError("Invalid Spoon2 connection key.")
    return Connection(server_url(f"wss://{host}{NATIVE_PATH}"), device_id, secret)


def dpapi(action, value):
    if os.name != "nt":
        raise RuntimeError("Saved Spoon2 connections require Windows.")
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    script = ("$ErrorActionPreference = 'Stop'; "
              "$inputText = [Console]::In.ReadToEnd(); " + DPAPI_COMMANDS[action])
    try:
        result = subprocess.run(
            [str(powershell), "-NoProfile", "-NonInteractive", "-Command", script],
            input=value, encoding="ascii", capture_output=True, check=True, timeout=15,
        )
    except (OSError, subprocess.SubprocessError, UnicodeError) as error:
        raise RuntimeError("Windows could not read or protect the Spoon2 connection.") from error
    if not result.stdout:
        raise RuntimeError("Windows returned an empty Spoon2 connection.")
    return result.stdout


def load_connection(path=PROFILE_PATH):
    try:
        encrypted = path.read_text(encoding="ascii")
    except FileNotFoundError:
        return None
    try:
        data = json.loads(dpapi("unprotect", encrypted))
        return Connection(**data)
    except (TypeError, ValueError, RuntimeError) as error:
        raise RuntimeError("Saved connection unavailable. Run Start-Spoon2.cmd --setup.") from error


def save_connection(connection, path=PROFILE_PATH):
    encrypted = dpapi("protect", json.dumps(asdict(connection)))
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="ascii", dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        handle.write(encrypted)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
