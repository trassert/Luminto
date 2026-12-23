from time import time

from loguru import logger

from . import files, pathes

logger.info(f"Загружен модуль {__name__}!")


async def add(user_id: int) -> None:
    """Запоминает время ожидания заявки на вступление в чат."""

    def _updater(data: dict) -> None:
        data[str(user_id)] = time()

    await files.update_json_async(pathes.join_requests, _updater, indent=True)


async def remove(user_id: int) -> None:
    """Удаляет запись о заявке пользователя."""

    def _updater(data: dict) -> None:
        data.pop(str(user_id), None)

    await files.update_json_async(pathes.join_requests, _updater, indent=True)


async def get_all() -> dict[str, float]:
    """Возвращает все ожидающие заявки с их временем создания."""
    try:
        return await files.load_json_async(pathes.join_requests)
    except FileNotFoundError:
        return {}
