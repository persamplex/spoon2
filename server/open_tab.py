"""Open one blank Chrome tab in a named group through Spoon2."""

import argparse
import asyncio
import json
import os

from websockets.asyncio.client import connect


async def open_tab(endpoint, group):
    headers = {"Authorization": "Bearer " + os.environ["SPOON2_OPERATOR_KEY"]}
    async with connect(endpoint, additional_headers=headers, proxy=None) as socket:
        await socket.send(json.dumps({"type": "tab.open", "group": group}))
        result = json.loads(await asyncio.wait_for(socket.recv(), 8))
        print(json.dumps(result, ensure_ascii=False))
        return 0 if "result" in result else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("endpoint")
    parser.add_argument("group")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(open_tab(args.endpoint, args.group)))
