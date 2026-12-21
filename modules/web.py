"""Веб-приложение aiohttp с маршрутами страниц наказаний."""

import asyncio
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import web
from loguru import logger

from . import config
from .punishments import NAME, UUID
from .render import fill

_INT = re.compile(config.cfg.patterns.integer)
_PREFIX = re.compile(config.cfg.patterns.prefix)

logger.info(f"Загружен модуль {__name__}!")


def _int(value):
    """Извлекает целое число из начала строки, как JavaScript parseInt."""
    match = _INT.match(str(value))
    return int(match.group(1)) if match else None


def _normalize_prefix(value):
    """Приводит base-path или префикс прокси к виду '/path' без хвоста."""
    value = (value or "").split(",")[0].strip()
    if not value or value.startswith("//"):
        return ""
    if not value.startswith("/"):
        value = "/" + value
    if not _PREFIX.fullmatch(value):
        return ""
    return value.rstrip("/")


def _safe_target(target):
    """Проверяет, что redirect ведёт на локальный путь без инъекций."""
    if (
        not target
        or not target.startswith("/")
        or target.startswith("//")
        or "\\" in target
        or "%5c" in target.lower()
        or any(ord(char) < 32 for char in target)
    ):
        return None
    parsed = urlsplit(target)
    if parsed.scheme or parsed.netloc:
        return None
    return target


class WebApplication:
    """Собирает aiohttp-приложение и обрабатывает запросы страниц."""

    def __init__(self, db, punishments, renderer):
        self.db = db
        self.pun = punishments
        self.render = renderer
        self.c = renderer.c
        self.language = renderer.language
        self.kinds = list(self.c.punishments.tables)
        self.p = self.c.web.params
        self.routes = self.c.web.routes
        self.plural_suffix = self.c.punishments.plural_suffix

    def _plural(self, kind):
        """Возвращает множественное имя типа наказания."""
        return kind + self.plural_suffix

    def _html(self, text, status=None):
        """Возвращает HTML-ответ."""
        if status is None:
            status = self.c.web.status_ok
        return web.Response(
            text=text,
            status=status,
            content_type=self.c.web.content_type,
            charset=self.c.web.encoding,
        )

    def _json(self, data, status=None):
        """Возвращает JSON-ответ."""
        if status is None:
            status = self.c.web.status_ok
        return web.Response(
            text=json.dumps(data, ensure_ascii=False),
            status=status,
            content_type=self.c.web.json_content_type,
            charset=self.c.web.encoding,
        )

    def _prefix(self, request):
        """Определяет внешний base-path из конфигурации или заголовка прокси."""
        base = _normalize_prefix(self.c.web.base_path)
        if base:
            return base
        return _normalize_prefix(
            request.headers.get(self.c.web.forwarded_prefix_header, "")
        )

    @staticmethod
    def _external_path(request, prefix):
        """Возвращает путь запроса таким, каким его видит браузер."""
        path = request.path
        if prefix and not (path == prefix or path.startswith(prefix + "/")):
            path = prefix + (path if path.startswith("/") else "/" + path)
        return path

    def _view(self, request):
        """Готовит локализованный рендерер и внешний путь для запроса."""
        prefix = self._prefix(request)
        path = self._external_path(request, prefix)
        current = path + (
            "?" + request.query_string if request.query_string else ""
        )
        code = self.language.code(request.cookies.get(self.c.web.lang_cookie))
        return self.render.bind(code, prefix, current), path

    async def _player_filter(self, query):
        """Преобразует параметр player в uuid игрока."""
        value = query.get(self.p.player)
        if not value:
            return None
        if UUID.match(value):
            return value
        if not NAME.match(value):
            return None
        row = await self.pun.player_by_name(value)
        return row["uuid"] if row else None

    async def _staff_filter(self, query):
        """Преобразует параметр staff в uuid либо имя персонала."""
        value = query.get(self.p.staff)
        if not value:
            return None
        console = self.c.site.console.uuid
        if UUID.match(value) or value == console:
            return value
        if not NAME.match(value):
            return None
        row = await self.pun.player_by_name(value)
        return row["uuid"] if row else value

    async def _filters(self, query):
        """Параллельно разбирает фильтры игрока и персонала."""
        return await asyncio.gather(
            self._player_filter(query), self._staff_filter(query)
        )

    @web.middleware
    async def _log_request(self, request, handler):
        """Логирует запросы и добавляет защитные HTTP-заголовки."""
        try:
            response = await handler(request)
        except web.HTTPException as exc:
            if exc.status >= self.c.web.status_server_error:
                logger.exception(
                    "Ошибка обработки {} {}", request.method, request.path
                )
            raise
        except Exception:
            logger.exception(
                "Ошибка обработки {} {}", request.method, request.path
            )
            raise
        for name, value in self.c.web.security_headers.items():
            response.headers.setdefault(str(name), str(value))
        logger.debug(
            "{} {} -> {}", request.method, request.path, response.status
        )
        return response

    async def _home(self, request):
        """Страница главной с карточками и историей."""
        query = dict(request.query)
        player, staff = await self._filters(query)
        view, path = self._view(request)
        return self._html(await view.home(path, query, player, staff))

    async def _history(self, request):
        """Страница общей истории наказаний."""
        query = dict(request.query)
        player, staff = await self._filters(query)
        view, path = self._view(request)
        return self._html(await view.history(path, query, player, staff))

    def _listing(self, kind):
        """Создаёт обработчик списка наказаний одного типа."""

        async def handler(request):
            query = dict(request.query)
            player, staff = await self._filters(query)
            view, path = self._view(request)
            text = await view.listing(kind, path, query, player, staff)
            return self._html(text)

        return handler

    def _detail(self, kind):
        """Создаёт обработчик страницы одного наказания."""

        async def handler(request):
            identifier = _int(request.match_info[self.p.id])
            view, _ = self._view(request)
            if identifier is None:
                return self._html(
                    await view.not_found(), self.c.web.status_not_found
                )
            item = await self.pun.get(kind, identifier)
            if not item:
                return self._html(
                    await view.not_found(), self.c.web.status_not_found
                )
            return self._html(await view.detail(kind, item))

        return handler

    def _player(self, kind):
        """Создаёт обработчик страницы игрока."""

        async def handler(request):
            name = request.match_info[self.p.player].replace(
                self.c.web.encoded_at, ""
            )
            query = dict(request.query)
            staff = await self._staff_filter(query)
            view, path = self._view(request)
            text = await view.player_page(name, kind, path, query, staff)
            if text is None:
                return self._html(
                    await view.not_found(), self.c.web.status_not_found
                )
            return self._html(text)

        return handler

    async def _player_check(self, request):
        """Проверяет наличие игрока для поиска в шапке сайта."""
        name = request.match_info[self.p.player]
        if not NAME.match(name):
            return self._json({"exists": False})
        row = await self.pun.player_by_name(name)
        exists = bool(row) and row.get("uuid") != self.c.site.console.uuid
        payload = {"exists": exists}
        if exists:
            payload["name"] = row.get("name") or name
        return self._json(payload)

    async def _language(self, request):
        """Запоминает выбранный язык в cookie и возвращает на страницу."""
        code = request.match_info[self.p.lang]
        if code not in self.language.codes:
            view, _ = self._view(request)
            return self._html(
                await view.not_found(), self.c.web.status_not_found
            )
        target = _safe_target(request.query.get(self.p.next, ""))
        if target is None:
            target = (self._prefix(request) or "") + "/"
        response = web.HTTPFound(target)
        response.set_cookie(
            self.c.web.lang_cookie,
            code,
            httponly=True,
            path=self.c.web.lang_cookie_path,
            samesite=self.c.web.lang_cookie_samesite,
            secure=bool(self.c.web.lang_cookie_secure),
        )
        return response

    async def _not_found(self, request):
        """Обработчик несуществующих маршрутов."""
        view, _ = self._view(request)
        return self._html(await view.not_found(), self.c.web.status_not_found)

    async def _cleanup(self, app):
        """Закрывает пул соединений при остановке приложения."""
        logger.info("Остановка приложения, закрываю пул соединений")
        await self.db.close()

    def build(self):
        """Создаёт и настраивает aiohttp-приложение."""
        routes = self.routes
        base = _normalize_prefix(self.c.web.base_path)
        app = web.Application(middlewares=[self._log_request])
        definitions = [
            (routes.home, self._home),
            (routes.history, self._history),
        ]
        for kind in self.kinds:
            plural = self._plural(kind)
            definitions.extend(
                [
                    (
                        fill(routes.listing, plural=plural),
                        self._listing(kind),
                    ),
                    (
                        fill(routes.detail, plural=plural),
                        self._detail(kind),
                    ),
                    (
                        fill(routes.player_listing, plural=plural),
                        self._player(kind),
                    ),
                ]
            )
        definitions.extend(
            [
                (routes.player, self._player(None)),
                (routes.player_check, self._player_check),
                (routes.language, self._language),
            ]
        )
        if base:
            for route, handler in definitions:
                path = base + "/" if route == "/" else base + route
                app.router.add_get(path, handler)
        for route, handler in definitions:
            app.router.add_get(route, handler)
        assets = Path(self.c.site.assets_dir)
        if assets.is_dir():
            if base:
                app.router.add_static(base + self.c.site.assets_url, assets)
            app.router.add_static(self.c.site.assets_url, assets)
        app.router.add_get(routes.static, self._not_found)
        app.on_cleanup.append(self._cleanup)
        logger.info("Приложение собрано (base_path={!r})", base)
        return app
