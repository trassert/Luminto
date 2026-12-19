"""Репозиторий наказаний: запросы к БД и нормализация записей."""

import re
from datetime import datetime

from loguru import logger

from . import config

UUID = re.compile(config.cfg.patterns.uuid, re.IGNORECASE)
NAME = re.compile(config.cfg.patterns.name)

logger.info(f"Загружен модуль {__name__}!")


def _flag(value):
    """Приводит значение BIT/boolean к Python bool."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (bytes, bytearray)):
        return any(value)
    if value is None:
        return False
    return str(value) in config.cfg.parsing.true_flags


def _date(value):
    """Преобразует метку времени в миллисекундах в datetime."""
    return datetime.fromtimestamp(int(value) / config.cfg.format.timestamp_unit)


def _permanent(value):
    """Определяет перманентность наказания по полю until."""
    if value is None:
        return True
    return str(value) in config.cfg.parsing.permanent_until


class Punishments:
    """Асинхронная работа с таблицами наказаний LiteBans."""

    def __init__(self, db, page_size):
        self.db = db
        self.page_size = page_size
        self.c = config.cfg
        self.fields = self.c.punishments.fields
        self.tables = self.c.punishments.tables

    def _columns(self, keys):
        """Строит список колонок SQL по логическим именам полей."""
        return ", ".join(self.fields[key] for key in keys)

    def _extra_columns(self, kind):
        """Возвращает дополнительные колонки для типа наказания."""
        keys = self.c.punishments.extra_fields.get(kind, [])
        return ", " + self._columns(keys) if keys else ""

    @staticmethod
    def _filter(player, staff):
        """Строит WHERE-условие и параметры для фильтров игрока и персонала."""
        fields = config.cfg.punishments.fields
        where, params = [], []
        if player:
            where.append(f"{fields.uuid} = %s")
            params.append(player)
        if staff:
            column = (
                fields.staff_uuid if UUID.match(staff) else fields.staff_name
            )
            where.append(f"{column} = %s")
            params.append(staff)
        clause = " WHERE " + " AND ".join(where) if where else ""
        return clause, params

    async def counts(self, player=None, staff=None):
        """Возвращает счётчики всех типов наказаний одним запросом."""
        clause, params = self._filter(player, staff)
        selects = [
            f"(SELECT COUNT(*) FROM {self.tables[kind]}{clause}) AS {kind}"
            for kind in self.tables
        ]
        return await self.db.fetchone(
            "SELECT " + ", ".join(selects), *(params * len(self.tables))
        )

    async def count(self, kind, player=None, staff=None):
        """Возвращает число наказаний заданного типа."""
        clause, params = self._filter(player, staff)
        alias = self.c.punishments.count_alias
        row = await self.db.fetchone(
            f"SELECT COUNT(*) AS {alias} FROM {self.tables[kind]}{clause}",
            *params,
        )
        return row[alias]

    async def list(self, kind, page, player=None, staff=None):
        """Возвращает страницу наказаний заданного типа."""
        clause, params = self._filter(player, staff)
        table = self.tables[kind]
        columns = self._columns(
            self.c.punishments.summary_fields
        ) + self._extra_columns(kind)
        order = self.fields.time
        offset = (page - 1) * self.page_size
        rows = await self.db.fetch(
            f"SELECT {columns} FROM {table}{clause} "
            f"ORDER BY {order} DESC LIMIT {self.page_size} OFFSET {offset}",
            *params,
        )
        return await self._sanitize(rows, kind)

    async def history(self, page, player=None, staff=None):
        """Возвращает объединённую страницу истории всех наказаний."""
        clause, params = self._filter(player, staff)
        columns = self._columns(self.c.punishments.summary_fields)
        order = self.fields.time
        alias = self.fields.type
        parts = [
            f"SELECT {columns}, '{kind}' AS {alias} FROM {table}{clause}"
            for kind, table in self.tables.items()
        ]
        offset = (page - 1) * self.page_size
        query = (
            " UNION ALL ".join(parts)
            + f" ORDER BY {order} DESC LIMIT {self.page_size} OFFSET {offset}"
        )
        rows = await self.db.fetch(query, *(params * len(parts)))
        return await self._sanitize(rows)

    async def get(self, kind, identifier):
        """Возвращает детали одного наказания по идентификатору."""
        columns = self._columns(
            self.c.punishments.detail_fields
        ) + self._extra_columns(kind)
        row = await self.db.fetchone(
            f"SELECT {columns} FROM {self.tables[kind]} "
            f"WHERE {self.fields.id} = %s",
            identifier,
        )
        if not row:
            return None
        names = await self._names([row.get(self.fields.uuid)])
        item = self._sanitize_row(row, kind, names, datetime.now())
        item["server"] = row[self.fields.server]
        item["ipban"] = _flag(row.get(self.fields.ipban))
        return item

    async def player_by_name(self, name):
        """Возвращает последнюю запись истории игрока по нику."""
        table = self.c.punishments.history_table
        fields = self.fields
        return await self.db.fetchone(
            f"SELECT {fields.uuid}, {fields.name} FROM {table} "
            f"WHERE {fields.name} = %s ORDER BY {fields.date} DESC LIMIT 1",
            name,
        )

    async def player_name(self, uuid):
        """Возвращает последний известный ник игрока по uuid."""
        table = self.c.punishments.history_table
        fields = self.fields
        row = await self.db.fetchone(
            f"SELECT {fields.name} FROM {table} "
            f"WHERE {fields.uuid} = %s ORDER BY {fields.date} DESC LIMIT 1",
            uuid,
        )
        return row[fields.name] if row else None

    async def _names(self, uuids):
        """Возвращает последние ники для списка uuid одним запросом."""
        unique = list({uuid for uuid in uuids if uuid})
        if not unique:
            return {}
        fields = self.fields
        table = self.c.punishments.history_table
        marks = ", ".join(["%s"] * len(unique))
        rows = await self.db.fetch(
            f"SELECT {fields.uuid}, {fields.name} FROM {table} "
            f"WHERE {fields.uuid} IN ({marks}) ORDER BY {fields.date} DESC",
            *unique,
        )
        names = {}
        for row in rows:
            names.setdefault(row[fields.uuid], row[fields.name])
        return names

    async def _sanitize(self, rows, kind=None):
        """Нормализует строки БД в структуру наказаний для рендера."""
        fields = self.fields
        names = await self._names(
            [row.get(fields.uuid) for row in rows]
            + [row.get(fields.staff_uuid) for row in rows]
        )
        now = datetime.now()
        return [
            self._sanitize_row(row, kind or row[fields.type], names, now)
            for row in rows
        ]

    def _sanitize_row(self, row, kind, names, now):
        """Нормализует одну строку наказания."""
        fields = self.fields
        item = dict(row)
        item.update(
            {
                "id": str(row[fields.id]),
                "name": names.get(row.get(fields.uuid)),
                "time": _date(row[fields.time]),
                "console": row[fields.staff_uuid] == self.c.site.console.uuid,
                "active": _flag(row.get(fields.active)),
            }
        )
        if kind in self.c.punishments.timed:
            permanent = _permanent(row.get(fields.until))
            item["permanent"] = permanent
            item["until"] = None if permanent else _date(row.get(fields.until))
            if permanent:
                item["status"] = item["active"]
            else:
                item["status"] = False if item["until"] < now else None
        if kind == self.c.punishments.warn_kind:
            item["warned"] = _flag(row.get(fields.warned))
        return item
