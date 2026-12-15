"""One CDP reader for a group of independent API tabs on one device."""
import asyncio
import json
import secrets
from contextlib import asynccontextmanager

from websockets.exceptions import ConnectionClosed


class Channel:
    def __init__(self, socket):
        self.socket = socket
        self.pending = {}
        self.sequence = secrets.randbelow(2**29)
        self.reader = asyncio.create_task(self.receive())

    async def receive(self):
        try:
            while True:
                data = json.loads(await self.socket.recv())
                if isinstance(data, dict):
                    future = self.pending.get(data.get("id"))
                    if future and not future.done():
                        future.set_result(data)
        except (ConnectionClosed, ValueError):
            pass
        finally:
            for future in self.pending.values():
                if not future.done():
                    future.set_exception(ValueError("browser_unavailable"))

    async def request(self, payload):
        if self.reader.done():
            raise ValueError("browser_unavailable")
        self.sequence += 1
        uid = payload["id"] = self.sequence
        future = self.pending[uid] = asyncio.get_running_loop().create_future()
        try:
            await self.socket.send(json.dumps(payload))
            return await future
        finally:
            self.pending.pop(uid, None)


class ApiPool:
    def __init__(self):
        self.slots = asyncio.Semaphore(4)
        self.gate = asyncio.Lock()
        self.eco_composer = asyncio.Lock()
        self.active = 0

    @asynccontextmanager
    async def acquire(self, browser):
        async with self.slots:
            async with self.gate:
                if not self.active:
                    # Raw CDP and interactive setup still need exclusive access.
                    await browser.operator_lock.acquire()
                    self.channel = Channel(browser.socket)
                self.active += 1
            try:
                yield self.channel
            finally:
                async with self.gate:
                    self.active -= 1
                    if not self.active:
                        self.channel.reader.cancel()
                        try:
                            await asyncio.gather(self.channel.reader, return_exceptions=True)
                        finally:
                            browser.operator_lock.release()
