from pathlib import Path

from sycm import ConfigManager

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "config.yml"
DEFAULTS_PATH = ROOT / "defaults" / "config.yml"

CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
cfg = ConfigManager(CONFIG_PATH, DEFAULTS_PATH)
