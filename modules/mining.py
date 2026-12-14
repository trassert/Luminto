import asyncio

from . import config

sessions = {}


async def cleanup_session(user_id: int, delay: int | None = None):
    delay = delay or config.cfg.Mining.Timeout
    await asyncio.sleep(delay)
    sessions.pop(user_id, None)
