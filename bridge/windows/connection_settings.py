"""Read the panel connection key and store it with Windows DPAPI."""

import json
import os
import re
import ctypes
from ctypes import wintypes
from dataclasses import asdict, dataclass, field
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlparse

NATIVE_PATH = "/spoon2/native/ws"
WINDOWS_DATA = Path(os.getenv("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "Spoon2"
PROFILE_PATH = WINDOWS_DATA / "connection.dpapi"
CRYPTPROTECT_UI_FORBIDDEN = 1


class DataBlob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]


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
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    operation = crypt32.CryptProtectData if action == "protect" else crypt32.CryptUnprotectData
    operation.argtypes = [ctypes.POINTER(DataBlob), ctypes.c_void_p, ctypes.c_void_p,
                          ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(DataBlob)]
    operation.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    buffer = ctypes.create_string_buffer(value)
    source = DataBlob(len(value), ctypes.addressof(buffer))
    output = DataBlob()
    try:
        if not operation(ctypes.byref(source), None, None, None, None,
                         CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(output)):
            raise RuntimeError(f"Windows DPAPI could not {action} the connection (error {ctypes.get_last_error()}).")
        return ctypes.string_at(output.data, output.size)
    finally:
        ctypes.memset(buffer, 0, ctypes.sizeof(buffer))
        if output.data:
            ctypes.memset(output.data, 0, output.size)
            kernel32.LocalFree(output.data)


def load_connection(path=PROFILE_PATH):
    try:
        encrypted = path.read_bytes()
    except FileNotFoundError:
        return None
    try:
        data = json.loads(dpapi("unprotect", encrypted))
        return Connection(**data)
    except (TypeError, ValueError, RuntimeError) as error:
        raise RuntimeError("Saved connection unavailable. Run Start-Spoon2.cmd --setup.") from error


def save_connection(connection, path=PROFILE_PATH):
    encrypted = dpapi("protect", json.dumps(asdict(connection)).encode("ascii"))
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="wb", dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        handle.write(encrypted)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
