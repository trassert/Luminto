from time import time

from loguru import logger

from . import config

logger.info(f"Загружен модуль {__name__}!")


class FloodWaitBase:
    def __init__(
        self,
        name="FloodWaitSys",
        timer=5,
        exit_multiplier=3,
        lasttime=None,
    ) -> None:
        logger.info(f"ФлудВайт: {name} инициализирован")
        if lasttime is None:
            lasttime = time()
        self.time = lasttime
        self.timer = timer
        self.exit_multiplier = exit_multiplier
        self._times: dict[object, float] = {}

    def request(self, key=None) -> int | bool:
        now = time()
        until = self.time if key is None else self._times.get(key, 0.0)
        remaining = until - now
        if remaining <= 0:
            if key is None:
                self.time = now + self.timer
            else:
                self._times[key] = now + self.timer
            return 0
        if remaining > self.timer * self.exit_multiplier:
            return False
        return round(remaining)


WaitCasino = FloodWaitBase(
    "WaitCasino", config.cfg.Flood.Casino, exit_multiplier=1
)
WaitPic = FloodWaitBase("WaitPic", config.cfg.Flood.Pic, exit_multiplier=1)
WaitAI = FloodWaitBase("WaitAI", config.cfg.Flood.AI, exit_multiplier=1)
WaitTicket = FloodWaitBase(
    "WaitTicket", config.cfg.Flood.Tickets, exit_multiplier=1
)
