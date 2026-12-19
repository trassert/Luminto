"""Словарь интерфейса и форматирование дат."""

import math
from datetime import datetime
from pathlib import Path

import yaml
from loguru import logger

from . import config

logger.info(f"Загружен модуль {__name__}!")


class Node(dict):
    """Словарь с доступом к ключам через атрибуты."""

    def __init__(self, data):
        super().__init__(data)
        for key, value in data.items():
            self[key] = Node(value) if isinstance(value, dict) else value

    def __getattr__(self, key):
        try:
            return self[key]
        except KeyError:
            raise AttributeError(key) from None


def _plural(number, forms):
    """Выбирает правильную форму русского множественного числа."""
    mod10, mod100 = number % 10, number % 100
    if mod10 == 1 and mod100 != 11:
        return forms[0]
    if mod10 in (2, 3, 4) and not 12 <= mod100 <= 14:
        return forms[1]
    return forms[2]


def _round(value):
    """Округляет как JavaScript Math.round."""
    return int(math.floor(value + 0.5))


class Localized:
    """Один загруженный словарь языка с форматированием дат."""

    def __init__(self, data):
        self.data = data

    @staticmethod
    def parse(text, **values):
        """Подставляет значения в шаблон вида {key}."""
        for key, value in values.items():
            text = text.replace(f"{{{key}}}", str(value))
        return text

    @staticmethod
    def quantity(key, value):
        """Возвращает существительное в нужном числе."""
        return key.singular if value == 1 else key.plural

    @staticmethod
    def _timestamp(ts):
        """Преобразует метку времени в миллисекундах в datetime."""
        return datetime.fromtimestamp(
            int(ts) / config.cfg.format.timestamp_unit
        )

    @staticmethod
    def format_date(ts):
        """Форматирует метку времени по шаблону из конфига."""
        return Localized._timestamp(ts).strftime(config.cfg.format.date)

    @staticmethod
    def locale(ts):
        """Форматирует дату как русская локаль браузера."""
        return Localized._timestamp(ts).strftime(config.cfg.format.locale)

    def relative(self, dt):
        """Возвращает русскую относительную подпись даты."""
        relative = self.data.relative
        diff = -int(datetime.now().timestamp() - dt.timestamp())
        absolute = abs(diff)
        value, unit = diff, config.cfg.language.relative.fallback
        for scale in config.cfg.language.relative.scales:
            if absolute > scale.above:
                value, unit = _round(diff / scale.divisor), scale.unit
                break
        if value == 0:
            return relative.zero
        special = relative.special.get(unit, {})
        if str(value) in special:
            return special[str(value)]
        word = _plural(abs(value), relative.units[unit])
        if value < 0:
            return self.parse(relative.past, value=abs(value), unit=word)
        return self.parse(relative.future, value=value, unit=word)


class Language:
    """Загружает доступные языковые словари и выбирает нужный."""

    def __init__(self):
        encoding = config.cfg.language.encoding
        available = config.cfg.language.available
        self.default = config.cfg.language.default
        self.views = {}
        for code, path in available.items():
            file = Path(path)
            data = yaml.safe_load(file.read_text(encoding=encoding))
            self.views[code] = Localized(Node(data))
            logger.debug("Словарь {} загружен", file)
        if self.default not in self.views:
            self.default = next(iter(self.views))

    @property
    def codes(self):
        """Возвращает список доступных кодов языков."""
        return list(self.views)

    def code(self, requested):
        """Возвращает допустимый код языка или язык по умолчанию."""
        return requested if requested in self.views else self.default

    def get(self, code):
        """Возвращает локализованный словарь по коду языка."""
        return self.views[self.code(code)]
