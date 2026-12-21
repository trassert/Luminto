import asyncio
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent))

from modules import config, mcrcon

players = []


async def main():
    vanilla = config.tokens.modes.vanilla
    async with mcrcon.MinecraftClient(
        host=vanilla.host,
        port=vanilla.port,
        password=vanilla.password,
    ):
        for _player in players:
            pass


asyncio.run(main())
