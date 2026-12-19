"""Точка входа веб-приложения LumintoBans."""

import sys

from aiohttp import web
from loguru import logger

from . import config
from .database import Database
from .language import Language
from .punishments import Punishments
from .render import Renderer
from .web import WebApplication


def configure_logging():
    """Настраивает вывод логов loguru из конфигурации."""
    logger.remove()
    logger.add(
        sys.stderr,
        level=config.cfg.logging.level,
        format=config.cfg.logging.format,
    )


def create_app():
    """Собирает зависимости и создаёт экземпляр aiohttp-приложения."""
    configure_logging()
    Database.validate()
    db = Database()
    language = Language()
    punishments = Punishments(db, config.cfg.pagination.page_size)
    renderer = Renderer(punishments, language)
    logger.debug("Доступные языки: {}", ", ".join(language.codes))
    logger.debug("Зависимости созданы")
    return WebApplication(db, punishments, renderer).build()


def main():
    """Запускает веб-сервер на хосте и порту из конфигурации."""
    app = create_app()
    logger.info(
        "Запуск сервера на {}:{}",
        config.cfg.web.host,
        config.cfg.web.port,
    )
    web.run_app(
        app,
        host=config.cfg.web.host,
        port=config.cfg.web.port,
        print=None,
    )


if __name__ == "__main__":
    main()
