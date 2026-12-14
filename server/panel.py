"""Serve the Devices panel and its authenticated presence endpoint."""

import hmac
from hashlib import sha256
import re
from http import HTTPStatus
from pathlib import Path
from time import perf_counter

from trace_log import trace, trace_id

ROOT = Path(__file__).with_name("web")
PANEL_PATH = "/spoon2/panel/"
DEVICES_PATH = "/spoon2/api/devices"
ASSET = re.compile(r"(?:pages|shared)/(?:[a-z0-9-]+/)*[a-z0-9-]+\.(?:js|css|html)")
BRAND_ASSET = "assets/spoon2.png"
MIME = {"html": "text/html", "css": "text/css", "js": "text/javascript"}


def asset_revision():
    digest = sha256()
    for path in sorted(ROOT.rglob("*")):
        if path.is_file():
            digest.update(path.relative_to(ROOT).as_posix().encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()[:16]


REVISION = asset_revision()
REVISION_PREFIX = re.compile(r"^v-[a-f0-9]{16}/")


def panel_response(connection, path):
    if path == PANEL_PATH.rstrip("/"):
        response = connection.respond(HTTPStatus.PERMANENT_REDIRECT, "")
        response.headers["Location"] = PANEL_PATH
        return response

    relative = REVISION_PREFIX.sub("", path.removeprefix(PANEL_PATH))
    if relative and relative != BRAND_ASSET and not ASSET.fullmatch(relative):
        return connection.respond(HTTPStatus.NOT_FOUND, "Not found")
    asset = ROOT / (relative or "index.html")
    if not asset.is_file():
        return connection.respond(HTTPStatus.NOT_FOUND, "Not found")
    if relative == BRAND_ASSET:
        response = connection.respond(HTTPStatus.OK, "")
        response.body = asset.read_bytes()
        del response.headers["Content-Length"]
        response.headers["Content-Length"] = str(len(response.body))
        content_type = "image/png"
    else:
        content = asset.read_text(encoding="utf-8")
        if not relative:
            content = content.replace("__PANEL_ASSETS__", f"v-{REVISION}/")
        response = connection.respond(HTTPStatus.OK, content)
        content_type = MIME[asset.suffix[1:]] + "; charset=utf-8"
    del response.headers["Content-Type"]
    response.headers["Content-Type"] = content_type
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' https:; "
        "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    versioned = relative and path.startswith(f"{PANEL_PATH}v-{REVISION}/")
    response.headers["Cache-Control"] = "private, max-age=31536000, immutable" if versioned else "no-store"
    return response


def bearer_matches(headers, key):
    entries = headers.get_all("Authorization")
    return bool(key) and len(entries) == 1 and hmac.compare_digest(entries[0].encode(), ("Bearer " + key).encode())


def devices_response(connection, enabled, authorized, devices, reply):
    identifier = trace_id()
    started = perf_counter()
    count = None
    if not enabled:
        status = HTTPStatus.SERVICE_UNAVAILABLE
        body = {"error": "panel_disabled"}
    elif not authorized:
        status = HTTPStatus.UNAUTHORIZED
        body = {"error": "unauthorized"}
    else:
        status = HTTPStatus.OK
        snapshots = devices()
        count = len(snapshots)
        body = {"devices": snapshots}
    response = reply(connection, status, **body)
    response.headers["X-Trace-Id"] = identifier
    trace("panel.devices", identifier, status=status.value, device_count=count,
          duration_ms=round((perf_counter() - started) * 1000, 2))
    return response
