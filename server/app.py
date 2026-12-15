"""Compose and run the Spoon2 server."""

import asyncio
import logging
import signal

from websockets.asyncio.server import serve

from api.http import api_listener
from config import Settings
from connections import Connections
from device_registry import DeviceRegistry
from routing import Router


def build_router(settings):
    registry = DeviceRegistry(settings.device_db, settings.shared_secret) if settings.panel_password else None
    return Router(settings, Connections(settings.shared_secret, registry))


async def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("websockets.server").setLevel(logging.WARNING)
    router = build_router(Settings.from_env())
    stopped = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(signum, stopped.set)
    async with api_listener(router.connections), serve(router.websocket, "0.0.0.0", 8765, process_request=router.request,
                     max_size=64 * 1024 * 1024, max_queue=4,
                     compression=None, open_timeout=15, close_timeout=3):
        print("Spoon2 listening on port 8765", flush=True)
        await stopped.wait()


if __name__ == "__main__":
    asyncio.run(main())
