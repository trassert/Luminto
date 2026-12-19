import sys
from pathlib import Path

from loguru import logger
from sycm import ConfigManager

cfg = ConfigManager(
    "config.yml",
    defaults=Path("defaults") / "config.yml",
)

logger.remove()
logger.add(
    sys.stderr,
    level=cfg.logging.level,
    format=cfg.logging.format,
)
logger.info(f"Загружен модуль {__name__}!")
