from pathlib import Path

from loguru import logger
from sycm import ConfigManager

logger.info(f"Загружен модуль {__name__}!")

cfg = ConfigManager(
    "config.yml",
    defaults=Path("defaults") / "config.yml",
)
