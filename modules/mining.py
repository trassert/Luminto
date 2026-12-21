import asyncio

from . import config

sessions: dict[int, dict] = {}
_tasks: dict[int, asyncio.Task] = {}


async def cleanup_session(user_id: int, delay: int | None = None):
    try:
        await asyncio.sleep(delay or config.cfg.Mining.Timeout)
        sessions.pop(user_id, None)
    finally:
        _tasks.pop(user_id, None)


def start_session(user_id: int, data: dict) -> None:
    sessions[user_id] = data
    _tasks[user_id] = asyncio.create_task(cleanup_session(user_id))


def close_session(user_id: int) -> dict | None:
    session = sessions.pop(user_id, None)
    task = _tasks.pop(user_id, None)
    if task and task is not asyncio.current_task() and not task.done():
        task.cancel()
    return session
