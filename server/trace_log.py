"""Structured logs for device presence and the panel API."""

import json
import logging
from datetime import datetime, timezone
from uuid import uuid4

logger = logging.getLogger("spoon2")


def trace_id():
    return uuid4().hex


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def trace(event, identifier, **fields):
    logger.info(json.dumps({
        "timestamp": timestamp(), "event": event, "trace_id": identifier, **fields,
    }, separators=(",", ":")))
