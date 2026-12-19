"""Асинхронный пул соединений MariaDB/MySQL на базе asyncmy."""

import asyncio
from urllib.parse import urlparse

from asyncmy import create_pool
from asyncmy.cursors import DictCursor
from loguru import logger

from . import config

logger.info(f"Загружен модуль {__name__}!")


class Database:
    """Единый лениво создаваемый пул соединений с базой данных."""

    def __init__(self):
        self._pool = None
        self._lock = asyncio.Lock()

    @staticmethod
    def validate():
        """Проверяет, что в конфигурации указан URL подключения к БД."""
        if not config.cfg.db.url:
            logger.error(
                "В config.yml не задан db.url. "
                "Укажите строку вида mysql://user:password@host:3306/database"
            )
            raise SystemExit(1)

    async def pool(self):
        """Возвращает единственный созданный пул соединений."""
        if self._pool is None:
            async with self._lock:
                if self._pool is None:
                    url = urlparse(config.cfg.db.url)
                    logger.info(
                        "Создаю пул соединений с БД {}:{}",
                        url.hostname,
                        url.port,
                    )
                    self._pool = await create_pool(
                        minsize=config.cfg.db.minsize,
                        maxsize=config.cfg.db.maxsize,
                        host=url.hostname,
                        port=url.port,
                        user=url.username,
                        password=url.password or "",
                        database=url.path.lstrip("/"),
                        autocommit=True,
                        cursor_cls=DictCursor,
                    )
                    logger.info("Пул соединений готов")
        return self._pool

    async def close(self):
        """Закрывает пул соединений."""
        async with self._lock:
            if self._pool is not None:
                logger.info("Закрываю пул соединений")
                pool = self._pool
                pool.close()
                await pool.wait_closed()
                self._pool = None

    async def fetch(self, sql, *args):
        """Выполняет запрос и возвращает список строк-словарей."""
        pool = await self.pool()
        async with pool.acquire() as conn, conn.cursor() as cursor:
            await cursor.execute(sql, args or None)
            return await cursor.fetchall()

    async def fetchone(self, sql, *args):
        """Выполняет запрос и возвращает первую строку или None."""
        rows = await self.fetch(sql, *args)
        return rows[0] if rows else None
