import html

from loguru import logger

from . import config

logger.info(f"Загружен модуль {__name__}!")


def esc(s) -> str:
    return html.escape(str(s), quote=False)


def href(url: str) -> str:
    return html.escape(url, quote=True)


def __getattr__(name: str):
    value = getattr(config.phrases, name)
    globals()[name] = value
    return value
