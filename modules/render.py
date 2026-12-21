"""Серверный HTML-рендер страниц наказаний без шаблонизатора."""

import asyncio
import copy
import html
import json
import re
from math import ceil
from pathlib import Path
from urllib.parse import quote, urlencode

from loguru import logger

from . import config, skin
from .punishments import UUID

esc = html.escape

logger.info(f"Загружен модуль {__name__}!")


def fill(template, **values):
    """Подставляет значения в шаблон вида {key}."""
    for key, value in values.items():
        template = template.replace(f"{{{key}}}", str(value))
    return template


class Renderer:
    """Собирает HTML-страницы из данных наказаний и словаря."""

    def __init__(self, punishments, language):
        self.pun = punishments
        self.language = language
        self.lang_code = language.default
        self.lang = language.get(self.lang_code)
        self.d = self.lang.data
        self.c = config.cfg
        self.kinds = list(self.c.punishments.tables)
        self.ui = self.c.render.ui
        self.p = self.c.web.params
        self.links = self.c.web.links
        self.routes = self.c.web.routes
        self.prefix = ""
        self.current = ""
        self.plural_suffix = self.c.punishments.plural_suffix
        self.warn_kind = self.c.punishments.warn_kind
        encoding = self.c.render.encoding
        templates = self.c.render.templates
        style = Path(templates.style).read_text(encoding=encoding)
        cdn = self.c.render.cdn
        self.head = fill(
            Path(templates.head).read_text(encoding=encoding),
            preconnect_google=cdn.preconnect_google,
            preconnect_gstatic=cdn.preconnect_gstatic,
            inter_font=cdn.inter_font,
            tailwind=cdn.tailwind,
        ).replace("__STYLE__", style)
        self.page = Path(templates.page).read_text(encoding=encoding)

    def bind(self, code, prefix, current):
        """Создаёт представление рендера для языка, base-path и запроса."""
        view = copy.copy(self)
        view.lang_code = self.language.code(code)
        view.lang = self.language.get(view.lang_code)
        view.d = view.lang.data
        view.prefix = prefix
        view.current = current
        return view

    def _u(self, path):
        """Добавляет base-path к внутренней ссылке или ресурсу."""
        if not path or path.startswith(("http://", "https://", "//")):
            return path
        if not self.prefix:
            return path
        return self.prefix + (path if path.startswith("/") else "/" + path)

    def _fb(self, fallbacks):
        """Строит атрибуты цепочки запасных изображений."""
        if not fallbacks:
            return ""
        payload = esc(json.dumps(fallbacks, ensure_ascii=False))
        return f' data-fallbacks="{payload}" onerror="mbImgFallback(this)"'

    def _skin_fb(self, render):
        """Возвращает цепочку fallback для рендера скина."""
        key = self.ui.skin_path_keys[render]
        path = self.c.site.default_skin_paths[key]
        return [skin.default(render), self._u(path)]

    def _icon(self, kind, classes="w-4 h-4 mr-1"):
        """Рендерит SVG-иконку типа наказания."""
        icons = {
            "ban": '<path d="M18.364 18.364C19.9926 16.7353 21 14.4853 21 '
            "12C21 7.02944 16.9706 3 12 3C9.51472 3 7.26472 4.00736 "
            "5.63604 5.63604M18.364 18.364C16.7353 19.9926 14.4853 21 12 "
            "21C7.02944 21 3 16.9706 3 12C3 9.51472 4.00736 7.26472 "
            '5.63604 5.63604M18.364 18.364L5.63604 5.63604" stroke="currentColor" '
            'stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
            "warn": '<path d="M12 15H12.01M12 12V9M4.98207 19H19.0179C20.5615 '
            "19 21.5233 17.3256 20.7455 15.9923L13.7276 3.96153C12.9558 "
            "2.63852 11.0442 2.63852 10.2724 3.96153L3.25452 15.9923C2.47675 "
            '17.3256 3.43849 19 4.98207 19Z" stroke="currentColor" '
            'stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
            "kick": '<path d="M16 8L8 16M8.00001 8L16 16M21 12C21 16.9706 '
            "16.9706 21 12 21C7.02944 21 3 16.9706 3 12C3 7.02944 7.02944 3 "
            '12 3C16.9706 3 21 7.02944 21 12Z" stroke="currentColor" '
            'stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>',
            "mute": '<path fill="currentColor" d="M436.418,244.958v-26.706h-35.395v26.706c-0.021,20.719-4.369,40.396-12.217,58.212l26.432,26.44C428.735,304.384,436.403,275.558,436.418,244.958z"/><path fill="currentColor" d="M336.135,244.958V80.124C336.121,35.926,300.209,0.014,256.003,0c-44.184,0.014-80.11,35.926-80.124,80.124v10.119l160.068,160.076C336.063,248.544,336.135,246.769,336.135,244.958z"/><path fill="currentColor" d="M393.815,361.087c0.202-0.237,0.431-0.453,0.633-0.69l-25.117-25.125c-0.194,0.244-0.431,0.46-0.626,0.704l-46.311-46.318c0.18-0.259,0.396-0.489,0.568-0.755L175.88,141.843v1.301L84.608,51.873l-25.8,25.793L175.88,194.737v50.22c0.014,44.184,35.94,80.096,80.124,80.11c14.423-0.007,27.928-3.888,39.627-10.579l46.692,46.692c-24.169,18.01-53.914,28.776-86.319,28.776c-40.001,0-76.164-16.228-102.482-42.531c-26.303-26.318-42.531-62.466-42.531-102.468v-26.706H75.597v26.706c0.028,91.494,68.438,167.033,156.828,178.675V512h47.188v-88.367c32.929-4.348,62.998-17.672,87.886-37.277l59.901,59.901l25.793-25.793L393.815,361.087z"/>',
        }
        box = "0 0 512 512" if kind == "mute" else "0 0 24 24"
        return (
            f'<svg class="{classes}" xmlns="http://www.w3.org/2000/svg" '
            f'viewBox="{box}" fill="none">{icons.get(kind, "")}</svg>'
        )

    def _plural(self, kind):
        """Возвращает множественное имя типа наказания."""
        return kind + self.plural_suffix

    def _page(self, query):
        """Нормализует номер страницы из строки запроса."""
        match = re.match(
            self.c.patterns.integer, str(query.get(self.p.page, 1))
        )
        value = int(match.group(1)) if match else 1
        return max(value, 1)

    def _link(self, path, query, **changes):
        """Строит ссылку с изменёнными параметрами строки запроса."""
        params = dict(query)
        for key, value in changes.items():
            if value is None:
                params.pop(key, None)
            else:
                params[key] = str(value)
        return path + ("?" + urlencode(params) if params else "")

    def _relative(self, value):
        """Рендерит дату с подсказкой относительного времени."""
        return (
            f'<span class="cursor-default" '
            f'title="{esc(self.lang.relative(value))}">'
            f"{esc(self.lang.locale(value.timestamp() * self.c.format.timestamp_unit))}</span>"
        )

    def _status_dot(self, local, status):
        """Рендерит цветную точку статуса наказания."""
        colors = self.ui.status_colors
        if status is None:
            color = colors.temporal
            label = local.table.active.temporal
        elif status:
            color = colors.active
            label = local.table.active["true"]
        else:
            color = colors.expired
            label = local.table.active["false"]
        return (
            f'<span class="mr-2 flex rounded-full p-1 {color}" '
            f'title="{esc(label)}"></span>'
        )

    def _expires(self, local, item):
        """Рендерит ячейку срока действия наказания."""
        if item.get("permanent"):
            until = (
                f'<span class="cursor-default">'
                f"{esc(local.table.permanent)}</span>"
            )
        else:
            until = self._relative(item["until"])
        return (
            f'<p class="flex items-center">'
            f"{self._status_dot(local, item.get('status'))}{until}</p>"
        )

    def _avatar(self, field, name, uuid, console, path, query):
        """Рендерит ссылку-фильтр с аватаром и ником."""
        href = self._link(
            path,
            {key: value for key, value in query.items() if key != self.p.page},
            **{field: uuid},
        )
        if console:
            img = (
                f'<img src="{esc(self._u(self.c.site.console.icon))}" '
                f'alt="{esc(name or "")}" width="32" height="32" '
                'class="mx-auto h-8 w-8 rounded-sm">'
            )
        else:
            img = (
                f'<img src="{esc(skin.face(name, uuid))}" '
                f'alt="{esc(self.ui.avatar_alt)}" width="32" height="32" '
                'class="mx-auto h-8 w-8 rounded-sm"'
                f"{self._fb(self._skin_fb('face'))}>"
            )
        return (
            f'<a href="{esc(href)}" class="inline-flex flex-col items-center">'
            f"{img}<p>{esc(name or '')}</p></a>"
        )

    def _filter_badge(self, field, label, name, uuid, console, path, query):
        """Рендерит активный фильтр игрока или персонала."""
        href = self._link(path, query, **{field: None, self.p.page: None})
        if console:
            avatar = (
                f'<img src="{esc(self._u(self.c.site.console.icon))}" '
                'width="16" height="16" alt="" '
                'class="mr-1 h-4 w-4 rounded-sm">'
            )
        else:
            avatar = (
                f'<img src="{esc(skin.face(name, uuid))}" width="16" '
                'height="16" alt="" class="mr-1 h-4 w-4 rounded-sm"'
                f"{self._fb(self._skin_fb('face'))}>"
            )
        return (
            f'<a href="{esc(href)}" class="mx-auto flex h-8 max-w-full '
            "items-center justify-center whitespace-nowrap rounded-md border "
            "border-dashed border-input bg-background px-3 text-xs font-medium "
            "shadow-sm transition-colors hover:bg-accent "
            'hover:text-accent-foreground lg:mx-0">'
            f"<span>{esc(label)}</span>"
            '<span class="mx-2 h-4 w-px shrink-0 bg-border"></span>'
            '<span class="inline-flex min-w-0 items-center truncate '
            "rounded-sm border border-transparent bg-secondary px-1 "
            'font-normal text-secondary-foreground">'
            f"{avatar}{esc(name)}</span>"
            f'<span class="ml-2 leading-none">{esc(self.ui.filter_remove)}</span>'
            "</a>"
        )

    async def _filters(self, path, query, player, staff):
        """Рендерит блок активных фильтров, если они заданы."""
        parts = []
        if player:
            name = await self.pun.player_name(player) or player
            parts.append(
                self._filter_badge(
                    self.p.player,
                    self.d.words.player,
                    name,
                    player,
                    False,
                    path,
                    query,
                )
            )
        if staff:
            console = staff == self.c.site.console.uuid
            if console:
                name = self.c.site.console.name
            elif UUID.match(staff):
                name = await self.pun.player_name(staff) or staff
            else:
                name = staff
            parts.append(
                self._filter_badge(
                    self.p.staff,
                    self.d.words.staff,
                    name,
                    staff,
                    console,
                    path,
                    query,
                )
            )
        return (
            '<div class="space-y-2 lg:flex lg:space-y-0 lg:space-x-2">'
            + "".join(parts)
            + "</div>"
            if parts
            else ""
        )

    def _pagination(self, path, query, page, count):
        """Рендерит пагинацию списка наказаний."""
        total = ceil(count / self.c.pagination.page_size)
        if total <= 1:
            return ""
        if page == 1 or total == 2:
            left = 1
        elif page == total:
            left = total - 2
        else:
            left = page - 1
        numbers = [left + offset for offset in range(min(3, total))]
        items = [
            self._page_item(
                self.d.pagination.previous,
                None
                if page == 1
                else self._link(
                    path,
                    query,
                    **{self.p.page: 1 if total == 2 else page - 1},
                ),
                False,
                page == 1,
                icon="left",
            )
        ]
        items.extend(
            self._page_item(
                str(number),
                self._link(path, query, **{self.p.page: number}),
                page == number,
                False,
            )
            for number in numbers
        )
        items.append(
            self._page_item(
                self.d.pagination.next,
                None
                if page >= total
                else self._link(
                    path,
                    query,
                    **{self.p.page: 2 if total == 2 else page + 1},
                ),
                False,
                page >= total,
                icon="right",
            )
        )
        return (
            '<nav role="navigation" aria-label="pagination" class="mx-auto flex '
            'w-full justify-center"><ul class="flex flex-row items-center gap-1">'
            f"{''.join(items)}</ul></nav>"
        )

    @staticmethod
    def _page_item(label, href, active, disabled, icon=None):
        """Рендерит элемент пагинации."""
        chevron = {
            "left": '<svg class="h-4 w-4" viewBox="0 0 24 24" fill="none" '
            'stroke="currentColor" stroke-width="2" stroke-linecap="round" '
            'stroke-linejoin="round"><path d="m15 18-6-6 6-6"/></svg>',
            "right": '<svg class="h-4 w-4" viewBox="0 0 24 24" fill="none" '
            'stroke="currentColor" stroke-width="2" stroke-linecap="round" '
            'stroke-linejoin="round"><path d="m9 18 6-6-6-6"/></svg>',
        }
        variant = (
            "border border-input bg-background shadow-sm hover:bg-accent "
            "hover:text-accent-foreground"
            if active
            else "hover:bg-accent hover:text-accent-foreground"
        )
        size = "h-9 px-4 py-2" if icon else "h-9 w-9"
        extra = (
            " gap-1 pl-2.5"
            if icon == "left"
            else " gap-1 pr-2.5"
            if icon == "right"
            else ""
        )
        cls = (
            "inline-flex items-center justify-center whitespace-nowrap "
            "rounded-md text-sm font-medium transition-colors "
            "focus-visible:outline-none focus-visible:ring-1 "
            f"focus-visible:ring-ring {variant} {size}{extra} "
            "aria-[current=page]:border aria-[current=page]:border-input "
            "aria-[current=page]:bg-background aria-[current=page]:shadow-sm "
            + (
                "hover:cursor-default pointer-events-none opacity-50"
                if disabled
                else ""
            )
        )
        text = esc(label)
        if icon == "left":
            text = chevron[icon] + text
        elif icon == "right":
            text += chevron[icon]
        if not href:
            return f'<li><span class="{cls}">{text}</span></li>'
        return f'<li><a href="{esc(href)}" class="{cls}">{text}</a></li>'

    def _table(self, heads, rows, path, query, player, staff, count, filters):
        """Рендерит таблицу с фильтрами, телом и пагинацией."""
        head_html = "".join(
            f'<th class="h-12 px-4 align-middle font-medium '
            f'text-muted-foreground {cls}">{esc(text)}</th>'
            for text, cls in heads
        )
        return (
            f'<div class="space-y-2">{filters}<div data-mobile-table '
            'class="relative overflow-x-auto border-y shadow-sm '
            'lg:rounded-xl lg:border">'
            '<table class="w-full caption-bottom text-sm"><thead><tr '
            f'class="border-b bg-muted/50">{head_html}</tr></thead><tbody '
            f'class="[&_tr:last-child]:border-0">{"".join(rows)}</tbody>'
            f"</table></div>{self._pagination(path, query, self._page(query), count)}"
            "</div>"
        )

    def _row(self, cells, labels):
        """Рендерит строку таблицы с подписями колонок для мобильных."""
        content = []
        for index, cell in enumerate(cells):
            label = labels[index] if index < len(labels) else ""
            attr = f' data-label="{esc(label)}"' if label else ""
            if isinstance(cell, tuple):
                col = f' data-col="{esc(cell[2])}"' if len(cell) > 2 else ""
                content.append(
                    f'<td class="p-4 align-middle {cell[0]}"{attr}{col}>'
                    f"{cell[1]}</td>"
                )
            else:
                content.append(
                    f'<td class="p-4 align-middle"{attr}>{cell}</td>'
                )
        return (
            '<tr class="border-b transition-colors hover:bg-muted/50">'
            f"{''.join(content)}</tr>"
        )

    def _info_button(self, kind, identifier):
        """Рендерит кнопку перехода на страницу наказания."""
        href = self._u(
            fill(
                self.links.info,
                plural=self._plural(kind),
                id=esc(str(identifier)),
            )
        )
        return (
            f'<a href="{esc(href)}"><span class="inline-flex h-8 w-8 items-center '
            "justify-center rounded-md bg-secondary text-secondary-foreground "
            "shadow-sm transition ease-in-out hover:scale-110 "
            f'hover:bg-secondary/80">{esc(self.ui.info_arrow)}</span></a>'
        )

    def _kind_rows(self, kind, rows, path, query, labels):
        """Рендерит строки таблицы для одного типа наказания."""
        local = self.d.pages[self._plural(kind)]
        reason_width = self.ui.reason_widths.get(
            kind, self.ui.reason_width_default
        )
        result = []
        for item in rows:
            cells = [
                (
                    "w-40 space-y-1 text-center",
                    self._avatar(
                        self.p.player,
                        item["name"],
                        item.get("uuid"),
                        False,
                        path,
                        query,
                    ),
                    "player",
                ),
                (
                    "w-40 space-y-1 text-center",
                    self._avatar(
                        self.p.staff,
                        item.get("banned_by_name"),
                        item.get("banned_by_uuid"),
                        item["console"],
                        path,
                        query,
                    ),
                    "staff",
                ),
                (reason_width, esc(item.get("reason") or ""), "reason"),
                ("w-[215px]", self._relative(item["time"]), "date"),
            ]
            if kind in self.c.punishments.timed:
                cells.append(
                    ("w-[215px]", self._expires(local, item), "expires")
                )
            elif kind == self.warn_kind:
                cells.append(
                    (
                        "w-[150px]",
                        self._notified(item.get("warned")),
                        "notified",
                    )
                )
            cells.append(
                ("!pl-0 !pr-3", self._info_button(kind, item["id"]), "info")
            )
            result.append(self._row(cells, labels))
        return result

    def _history_rows(self, rows, path, query, labels):
        """Рендерит строки объединённой таблицы истории."""
        local = self.d.pages.history
        result = []
        for item in rows:
            kind = item["type"]
            plural = self._plural(kind)
            label = self.d.words[plural].singular.upper()
            color = self.ui.badge_colors.get(kind, "")
            type_badge = (
                '<span class="inline-flex items-center rounded-md border '
                "border-transparent px-1 py-0.5 text-xs font-semibold "
                f"text-primary-foreground shadow-sm transition-colors "
                f'dark:text-primary {color}">{esc(label)}</span>'
            )
            if kind in self.c.punishments.timed:
                expires = self._expires(local, item)
            else:
                expires = esc(local.table.expire_not_applicable)
            result.append(
                self._row(
                    [
                        ("w-24 !px-0.5 text-center", type_badge, "type"),
                        (
                            "w-[148px] space-y-1 text-center",
                            self._avatar(
                                self.p.player,
                                item["name"],
                                item.get("uuid"),
                                False,
                                path,
                                query,
                            ),
                            "player",
                        ),
                        (
                            "w-[148px] space-y-1 text-center",
                            self._avatar(
                                self.p.staff,
                                item.get("banned_by_name"),
                                item.get("banned_by_uuid"),
                                item["console"],
                                path,
                                query,
                            ),
                            "staff",
                        ),
                        (
                            "w-[180px]",
                            esc(item.get("reason") or ""),
                            "reason",
                        ),
                        ("w-[200px]", self._relative(item["time"]), "date"),
                        ("w-[205px]", expires, "expires"),
                        (
                            "!pl-0 !pr-3",
                            self._info_button(kind, item["id"]),
                            "info",
                        ),
                    ],
                    labels,
                )
            )
        return result

    def _history_table(self, rows, path, query, player, staff, count, filters):
        """Рендерит таблицу истории наказаний."""
        centered = self.ui.centered_history
        heads = [
            (value, "text-center" if key in centered else "text-left")
            for key, value in self.d.pages.history.table.heads.items()
        ]
        heads.append(("", "text-left"))
        return self._table(
            heads,
            self._history_rows(rows, path, query, [text for text, _ in heads]),
            path,
            query,
            player,
            staff,
            count,
            filters,
        )

    def _notified(self, warned):
        """Рендерит иконку уведомления по варну."""
        if warned:
            return (
                '<svg class="mx-auto h-5 w-5 text-xl" viewBox="0 0 24 24" '
                'fill="currentColor"><path d="M9 16.2 4.8 12l-1.4 1.4L9 '
                '19 21 7l-1.4-1.4z"/></svg>'
            )
        return (
            '<svg class="mx-auto h-[1.125rem] w-[1.125rem] text-lg" viewBox="0 0 24 24" '
            'fill="currentColor"><path d="M18.3 5.7 12 12l6.3 6.3-1.4 '
            "1.4L10.6 13.4 4.3 19.7 2.9 18.3 9.2 12 2.9 5.7l1.4-1.4 "
            '6.3 6.3 6.3-6.3z"/></svg>'
        )

    def _kind_table(
        self, kind, rows, path, query, player, staff, count, filters
    ):
        """Рендерит таблицу наказаний одного типа."""
        centered = self.ui.centered_kind
        local = self.d.pages[self._plural(kind)]
        heads = [
            (value, "text-center" if key in centered else "text-left")
            for key, value in local.table.heads.items()
        ]
        heads.append(("", "text-left"))
        return self._table(
            heads,
            self._kind_rows(
                kind, rows, path, query, [text for text, _ in heads]
            ),
            path,
            query,
            player,
            staff,
            count,
            filters,
        )

    def _default_page(self, title, description, body, width=None):
        """Рендерит стандартную обёртку страницы."""
        width = width or self.ui.default_width
        return (
            '<div class="relative flex h-full flex-col items-center gap-3 py-6 '
            'sm:gap-4 sm:py-8 md:py-12 md:pb-8 lg:py-18">'
            '<div aria-hidden class="pointer-events-none absolute inset-x-0 top-0 '
            'h-48 bg-gradient-to-b from-muted/50 to-transparent"></div>'
            '<h1 class="text-gradient px-4 text-center text-4xl font-bold '
            "leading-tight tracking-tighter sm:text-5xl md:text-6xl "
            f'lg:leading-[1.1]">{esc(title)}</h1>'
            '<p class="max-w-[750px] px-4 text-balance text-center text-base '
            f'text-muted-foreground sm:text-lg md:text-xl">{esc(description)}</p>'
            f'<section class="{width}">{body}</section></div>'
        )

    def _nav_links(self, active, counts, mobile):
        """Рендерит ссылки навигации по типам наказаний."""
        links = []
        for kind in self.kinds:
            plural = self._plural(kind)
            href = self._u(fill(self.links.listing, plural=plural))
            is_active = active == kind
            classes = (
                "text-foreground"
                if is_active
                else "text-foreground/60 hover:text-foreground"
            )
            badge = (
                "border-transparent bg-primary text-primary-foreground "
                "hover:bg-primary/80"
                if is_active
                else "border-transparent bg-secondary text-secondary-foreground "
                "hover:bg-secondary/80"
            )
            badge_base = (
                "inline-flex items-center rounded-md border px-1 py-0 "
                "text-xs font-semibold shadow-sm transition-colors"
            )
            if mobile:
                links.append(
                    f'<a href="{esc(href)}" class="flex w-full items-center '
                    "justify-between border-b border-border/60 px-4 py-2.5 "
                    "text-sm font-medium transition-colors hover:bg-accent "
                    f'{classes}">'
                    f"{esc(self.d.words[plural].plural)}"
                    f'<span class="ml-2 {badge_base} {badge}">'
                    f"{counts.get(kind, 0)}</span></a>"
                )
            else:
                links.append(
                    f'<a href="{esc(href)}" class="transition-colors '
                    f'{classes}">{esc(self.d.words[plural].plural)} '
                    f'<span class="{badge_base} ml-1 hidden lg:inline-flex '
                    f'{badge}">{counts.get(kind, 0)}</span></a>'
                )
        return links

    def _player_lookup(self):
        """Рендерит поле поиска игрока в шапке."""
        name = self.c.site.default_player_lookup
        fb = self._fb(self._skin_fb("face"))
        title = esc(self.d.notifications.playerNotFound.title)
        description = esc(self.d.notifications.playerNotFound.description)
        return (
            '<div class="relative h-10 w-32 min-w-0 shrink sm:w-48" '
            "data-player-lookup "
            f'data-default-lookup="{esc(name)}" '
            f'data-toast-title="{title}" '
            f'data-toast-description="{description}">'
            f'<img data-player-avatar src="{esc(skin.face(name, None))}" '
            f'alt="{esc(self.ui.avatar_alt)}" width="32" height="32" '
            'class="absolute right-1 top-1/2 z-10 h-8 w-8 -translate-y-1/2 '
            f'rounded-sm"{fb}>'
            f'<input data-player-input type="text" placeholder="{esc(name)}" '
            'autocomplete="off" class="flex h-10 w-full rounded-md border '
            "border-input bg-background px-3 py-2 pr-10 text-sm "
            "ring-offset-background placeholder:text-muted-foreground "
            "focus-visible:outline-none focus-visible:ring-2 "
            "focus-visible:ring-ring focus-visible:ring-offset-2 "
            'disabled:cursor-not-allowed disabled:opacity-50">'
            "</div>"
        )

    def _language_changer(self):
        """Рендерит переключатель языка в шапке."""
        items = []
        for code in self.language.codes:
            info = self.language.get(code).data.info
            flag = fill(
                self.c.language.flag_url,
                code=str(info.country_code).lower(),
            )
            href = self._u(fill(self.routes.language, lang=code))
            if self.current:
                href += "?" + urlencode({self.p.next: self.current})
            items.append(
                f'<a href="{esc(href)}" class="relative flex cursor-default '
                "select-none items-center gap-1 rounded-sm px-2 py-1.5 "
                "text-sm outline-none transition-colors hover:bg-accent "
                'hover:text-accent-foreground">'
                f'<img src="{esc(flag)}" alt="" class="h-4 w-auto">'
                f"<span>{esc(info.lang_name)}</span></a>"
            )
        current = self.lang.data.info
        flag = fill(
            self.c.language.flag_url,
            code=str(current.country_code).lower(),
        )
        return (
            '<div class="relative" data-dropdown>'
            '<button type="button" data-dropdown-toggle class="inline-flex '
            "h-9 items-center justify-center gap-1 whitespace-nowrap "
            "rounded-md px-2 py-2 text-sm font-medium transition-colors sm:px-4 "
            "hover:bg-accent hover:text-accent-foreground "
            "focus-visible:outline-none focus-visible:ring-1 "
            "focus-visible:ring-ring disabled:pointer-events-none "
            'disabled:opacity-50">'
            f'<img src="{esc(flag)}" alt="" class="h-4 w-auto">'
            '<span class="hidden sm:inline">'
            f"{esc(current.lang_name)}</span></button>"
            '<div data-dropdown-menu class="absolute right-0 top-full z-50 '
            "mt-2 min-w-[8rem] overflow-hidden rounded-md border bg-popover "
            'p-1 text-popover-foreground shadow-md hidden">'
            f"{''.join(items)}</div></div>"
        )

    def _theme_toggle(self):
        """Рендерит переключатель темы в шапке."""
        options = (
            ("light", self.d.theme.light),
            ("dark", self.d.theme.dark),
            ("system", self.d.theme.system),
        )
        buttons = "".join(
            f'<button type="button" data-theme-set="{value}" class="relative '
            "flex w-full cursor-default select-none items-center rounded-sm "
            "px-2 py-1.5 text-left text-sm outline-none transition-colors "
            f'hover:bg-accent hover:text-accent-foreground">{esc(label)}'
            "</button>"
            for value, label in options
        )
        return (
            '<div class="relative" data-dropdown>'
            '<button type="button" data-dropdown-toggle class="relative '
            "inline-flex h-9 w-9 items-center justify-center whitespace-nowrap "
            "rounded-md text-sm font-medium transition-colors hover:bg-accent "
            "hover:text-accent-foreground focus-visible:outline-none "
            'focus-visible:ring-1 focus-visible:ring-ring">'
            '<svg class="h-[1.2rem] w-[1.2rem] rotate-0 scale-100 '
            'transition-all dark:-rotate-90 dark:scale-0" viewBox="0 0 24 24" '
            'fill="none" stroke="currentColor" stroke-width="2" '
            'stroke-linecap="round" stroke-linejoin="round"><circle cx="12" '
            'cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 '
            "1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 "
            '1.41M19.07 4.93l-1.41 1.41"/></svg>'
            '<svg class="absolute h-[1.2rem] w-[1.2rem] rotate-90 scale-0 '
            'transition-all dark:rotate-0 dark:scale-100" viewBox="0 0 24 24" '
            'fill="none" stroke="currentColor" stroke-width="2" '
            'stroke-linecap="round" stroke-linejoin="round"><path d="M12 '
            '3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/></svg>'
            '<span class="sr-only">Toggle theme</span></button>'
            '<div data-dropdown-menu class="absolute right-0 top-full z-50 '
            "mt-2 min-w-[8rem] overflow-hidden rounded-md border bg-popover "
            'p-1 text-popover-foreground shadow-md hidden">'
            f"{buttons}</div></div>"
        )

    def _github(self, mobile=False):
        """Рендерит ссылку перехода на GitHub для шапки или меню."""
        icon = (
            '<svg class="h-4 w-4" viewBox="0 0 24 24" fill="currentColor">'
            '<path d="M12 .297c-6.63 0-12 5.373-12 12 0 5.303 3.438 9.8 '
            '8.205 11.385.6.113.82-.258.82-.577 0-.285-.01-1.04-.015-2.04-3.338.724-4.042-1.61-4.042-1.61C4.422 18.07 3.633 17.7 3.633 17.7c-1.087-.744.084-.729.084-.729 1.205.084 1.838 1.236 1.838 1.236 1.07 1.835 2.809 1.305 3.495.998.108-.776.417-1.305.76-1.605-2.665-.3-5.466-1.332-5.466-5.93 0-1.31.465-2.38 1.235-3.22-.135-.303-.54-1.523.105-3.176 0 0 1.005-.322 3.3 1.23.96-.267 1.98-.399 3-.405 1.02.006 2.04.138 3 .405 2.28-1.552 3.285-1.23 3.285-1.23.645 1.653.24 2.873.12 3.176.765.84 1.23 1.91 1.23 3.22 0 4.61-2.805 5.625-5.475 5.92.42.36.81 1.096.81 2.22 0 1.606-.015 2.896-.015 3.286 0 .315.21.69.825.57C20.565 22.092 24 17.592 24 12.297c0-6.627-5.373-12-12-12"/>'
            "</svg>"
        )
        if mobile:
            return (
                f'<a href="{esc(self.c.site.github)}" target="_blank" '
                'rel="noreferrer" class="mt-auto flex items-center justify-center '
                "gap-2 border-t border-border/60 px-4 py-3 text-sm font-medium "
                "text-foreground/70 transition-colors hover:bg-accent "
                f'hover:text-foreground">{icon}<span>GitHub</span></a>'
            )
        return (
            f'<a href="{esc(self.c.site.github)}" target="_blank" '
            'rel="noreferrer" class="hidden h-9 w-9 items-center justify-center '
            "whitespace-nowrap rounded-md px-0 text-sm font-medium "
            "transition-colors hover:bg-accent hover:text-accent-foreground "
            "focus-visible:outline-none focus-visible:ring-1 "
            f'focus-visible:ring-ring sm:inline-flex">{icon}'
            '<span class="sr-only">GitHub</span></a>'
        )

    def _header(self, active, counts):
        """Рендерит шапку сайта с навигацией и счётчиками."""
        links = self._nav_links(active, counts, False)
        mobile = self._nav_links(active, counts, True)
        home = esc(self._u(self.links.home))
        logo = esc(self._u(self.c.site.logo))
        title = esc(self.c.site.title)
        return (
            '<header class="sticky top-0 z-50 w-full border-b border-border/40 '
            "bg-background/95 backdrop-blur "
            'supports-[backdrop-filter]:bg-background/60"><div class="mx-auto '
            'flex h-14 w-full max-w-screen-2xl items-center gap-2 px-3 sm:px-4">'
            '<button type="button" data-mobile-toggle aria-expanded="false" '
            'class="inline-flex h-9 w-9 shrink-0 items-center justify-center '
            "rounded-md transition-colors hover:bg-accent "
            "focus-visible:outline-none focus-visible:ring-1 "
            'focus-visible:ring-ring md:hidden">'
            '<svg class="h-5 w-5" viewBox="0 0 24 24" fill="none" '
            'stroke="currentColor" stroke-width="1.5" stroke-linecap="round">'
            '<path d="M3 5H11"/><path d="M3 12H16"/><path d="M3 19H21"/>'
            '</svg><span class="sr-only">Toggle Menu</span></button>'
            f'<a href="{home}" class="flex shrink-0 items-center md:hidden">'
            f'<img src="{logo}" alt="{title} Logo" width="24" height="24" '
            'class="h-6 w-6">'
            "</a>"
            '<div class="mr-4 hidden md:flex">'
            f'<a href="{home}" class="mr-6 flex items-center space-x-2">'
            f'<img src="{logo}" alt="{title} Logo" width="24" height="24">'
            f'<span class="hidden font-bold sm:inline-block">{title}</span>'
            f'</a><nav class="flex items-center gap-6 text-sm">'
            f"{''.join(links)}</nav></div>"
            '<div class="flex min-w-0 flex-1 justify-end"><nav class="flex '
            'min-w-0 items-center gap-1">'
            f"{self._player_lookup()}{self._language_changer()}"
            f"{self._theme_toggle()}{self._github()}"
            "</nav></div></div></header>"
            '<div data-mobile-nav class="fixed inset-0 z-50 hidden md:hidden">'
            '<div data-mobile-close class="fixed inset-0 bg-black/80"></div>'
            '<div class="fixed inset-y-0 left-0 z-50 flex h-full w-full '
            'flex-col overflow-y-auto bg-background shadow-xl">'
            '<div class="flex items-center justify-between gap-2 border-b '
            'border-border/60 px-4 py-3">'
            f'<a href="{home}" class="flex min-w-0 items-center gap-2">'
            f'<img src="{logo}" alt="{title} Logo" width="24" height="24" '
            'class="h-6 w-6 shrink-0">'
            f'<span class="truncate font-bold">{title}</span></a>'
            '<button type="button" data-mobile-close class="inline-flex h-9 w-9 '
            "shrink-0 items-center justify-center rounded-md opacity-70 "
            "transition-colors hover:bg-accent hover:opacity-100 "
            'focus:outline-none focus:ring-2 focus:ring-ring">'
            '<svg class="h-5 w-5" viewBox="0 0 24 24" fill="none" '
            'stroke="currentColor" stroke-width="2"><path d="M18 6 6 18M6 '
            '6l12 12"/></svg><span class="sr-only">Close</span></button></div>'
            f'<nav class="flex flex-col">{"".join(mobile)}</nav>'
            f"{self._github(True)}</div></div>"
        )

    async def _layout(self, title, content, active=None, counts=None):
        """Оборачивает контент в полный HTML-документ."""
        if counts is None:
            counts = await self.pun.counts()
        return fill(
            self.page,
            lang=self.lang_code,
            title=esc(f"{title} | {self.c.site.title}"),
            description=esc(self.d.site.description),
            favicon=esc(self._u(self.c.site.favicon)),
            head=self.head,
            header=self._header(active, counts),
            content=content,
            base_path=esc(self.prefix),
            skin_renderer=esc(self.c.site.skin_renderer),
            default_skin=esc(self.c.site.default_skin),
            bedrock_enabled="true" if self.c.site.bedrock.enabled else "false",
            bedrock_prefix=esc(self.c.site.bedrock.prefix),
            toast_timeout=self.ui.toast_timeout,
            shake_duration=self.ui.shake_duration,
            skin_face=esc(self.c.site.skin_renders.face),
            route_player_check=esc(self.routes.player_check),
            route_player=esc(self.routes.player),
            player_param=esc(self.p.player),
        )

    def _not_found_content(self):
        """Рендерит содержимое страницы 404."""
        local = self.d.pages.errors.notFound
        button = (
            f'<a href="{esc(self._u(self.links.home))}" class="inline-flex h-9 '
            "items-center justify-center whitespace-nowrap rounded-md "
            "bg-primary px-4 py-2 text-sm font-medium text-primary-foreground "
            "shadow-sm transition-colors hover:bg-primary/90 "
            "focus-visible:outline-none focus-visible:ring-1 "
            f'focus-visible:ring-ring">{esc(local.button)}</a>'
        )
        return self._default_page(local.title, local.description, button)

    async def not_found(self):
        """Возвращает HTML страницы 404."""
        return await self._layout(
            self.d.pages.errors.notFound.title, self._not_found_content()
        )

    async def home(self, path, query, player, staff):
        """Рендерит главную страницу с карточками и историей."""
        counts, rows, filters = await asyncio.gather(
            self.pun.counts(),
            self.pun.history(self._page(query), player, staff),
            self._filters(path, query, player, staff),
        )
        cards = []
        for kind in self.kinds:
            plural = self._plural(kind)
            href = self._u(fill(self.links.listing, plural=plural))
            title = self.lang.quantity(self.d.words[plural], counts[kind])
            icon = self._icon(
                kind,
                f"{self.ui.card_icon_classes} {self.ui.card_icon_colors[kind]}",
            )
            cards.append(
                f'<a href="{esc(href)}" class="flex"><div class="group relative '
                "flex h-28 w-full flex-col items-center overflow-hidden "
                "rounded-xl border bg-card text-card-foreground shadow-sm "
                "transition ease-in-out hover:bg-gradient-to-tr sm:h-36 "
                f'sm:hover:scale-110 to-transparent {self.ui.card_gradients[kind]}">'
                f'{icon}<div class="z-[1] flex h-full w-full flex-col '
                'items-center justify-center gap-1 p-3 text-center sm:p-6">'
                '<div class="text-4xl font-bold leading-none '
                'sm:text-[3.5rem]">'
                f"{counts[kind]}</div>"
                '<div class="text-base font-medium leading-none tracking-tight '
                f'sm:text-2xl">{esc(title)}</div></div></div></a>'
            )
        if player or staff:
            total = sum((await self.pun.counts(player, staff)).values())
        else:
            total = sum(counts.values())
        table = self._history_table(
            rows, path, query, player, staff, total, filters
        )
        content = self._default_page(
            self.c.site.title,
            self.lang.parse(self.d.pages.home.subtitle, total=total),
            '<div class="mx-auto grid w-full grid-cols-2 gap-3 px-4 '
            'sm:w-[496px] sm:gap-4 sm:px-0 lg:w-[1024px] lg:grid-cols-4">'
            f'{"".join(cards)}</div><div class="mx-auto w-full '
            f'{self.ui.default_width}">{table}</div>',
            width=self.ui.home_width,
        )
        return await self._layout(
            self.d.pages.home.title, content, counts=counts
        )

    async def history(self, path, query, player, staff):
        """Рендерит страницу общей истории наказаний."""
        counts, rows, filters = await asyncio.gather(
            self.pun.counts(player, staff),
            self.pun.history(self._page(query), player, staff),
            self._filters(path, query, player, staff),
        )
        total = sum(counts.values())
        local = self.d.pages.history
        content = self._default_page(
            local.title,
            self.lang.parse(local.subtitle, total=total),
            self._history_table(
                rows, path, query, player, staff, total, filters
            ),
        )
        return await self._layout(local.title, content)

    async def listing(self, kind, path, query, player, staff):
        """Рендерит страницу списка наказаний одного типа."""
        local = self.d.pages[self._plural(kind)]
        count, rows, filters = await asyncio.gather(
            self.pun.count(kind, player, staff),
            self.pun.list(kind, self._page(query), player, staff),
            self._filters(path, query, player, staff),
        )
        content = self._default_page(
            local.title,
            self.lang.parse(local.subtitle, total=count),
            self._kind_table(
                kind, rows, path, query, player, staff, count, filters
            ),
        )
        return await self._layout(local.title, content, active=kind)

    def _player_header(self, player, player_name, counts, active):
        """Рендерит заголовок страницы игрока с бейджами наказаний."""
        badges = []
        for kind in self.kinds:
            plural = self._plural(kind)
            count = counts.get(kind, 0)
            if count <= 0:
                continue
            styling = (
                "border-transparent bg-primary text-primary-foreground "
                "shadow-sm hover:bg-primary/80"
                if active == kind
                else "border-transparent bg-secondary "
                "text-secondary-foreground/50 hover:bg-secondary/80"
            )
            label = self.lang.quantity(self.d.words[plural], count).upper()
            href = self._u(
                fill(
                    self.links.player_listing,
                    name=quote(player_name, safe=""),
                    plural=plural,
                )
            )
            badges.append(
                f'<a href="{esc(href)}"><span class="inline-flex items-center '
                "rounded-md border px-1 py-0.5 text-xs font-semibold "
                f'transition-colors {styling}">'
                f"{self._icon(kind)} {count} {esc(label)}</span></a>"
            )
        title = self.lang.parse(
            self.d.pages.playerHistory.title, player=player_name
        )
        bust_fb = self._fb(self._skin_fb("bust"))
        return (
            '<div class="space-y-2 md:flex md:space-x-4">'
            f'<img src="{esc(skin.bust(player.get("name"), player.get("uuid")))}" '
            f'alt="{esc(player_name)}" width="192" height="192" '
            'class="mx-auto h-36 w-36 rounded-lg object-contain sm:h-48 '
            f'sm:w-48"{bust_fb}>'
            '<div class="space-y-1 md:w-[350px] md:py-4"><h1 class="text-gradient '
            "text-center text-3xl font-bold leading-tight tracking-tighter "
            f'sm:text-4xl md:text-left md:text-5xl">{esc(title)}</h1>'
            '<div class="flex flex-wrap justify-center gap-2 md:justify-start">'
            f"{''.join(badges)}</div></div></div>"
        )

    async def player_page(self, player_name, kind, path, query, staff):
        """Рендерит страницу игрока (история или один тип наказаний)."""
        player = await self.pun.player_by_name(player_name)
        if not player or player.get("uuid") == self.c.site.console.uuid:
            return None
        uuid = player.get("uuid")
        counts = await self.pun.counts(player=uuid)
        header = self._player_header(player, player_name, counts, kind)
        if kind:
            count, rows, filters = await asyncio.gather(
                self.pun.count(kind, uuid, staff),
                self.pun.list(kind, self._page(query), uuid, staff),
                self._filters(path, query, uuid, staff),
            )
            table = self._kind_table(
                kind, rows, path, query, uuid, staff, count, filters
            )
        elif staff:
            table_counts, rows, filters = await asyncio.gather(
                self.pun.counts(uuid, staff),
                self.pun.history(self._page(query), uuid, staff),
                self._filters(path, query, uuid, staff),
            )
            total = sum(table_counts.values())
            table = self._history_table(
                rows, path, query, uuid, staff, total, filters
            )
        else:
            rows, filters = await asyncio.gather(
                self.pun.history(self._page(query), uuid, staff),
                self._filters(path, query, uuid, staff),
            )
            total = sum(counts.values())
            table = self._history_table(
                rows, path, query, uuid, staff, total, filters
            )
        content = (
            '<div class="flex h-full flex-col items-center gap-4 py-8 md:py-12 '
            f'md:pb-8 lg:py-18">{header}<section class="w-full '
            f'{self.ui.default_width}">{table}</section></div>'
        )
        title = self.lang.parse(
            self.d.pages.playerHistory.title, player=player_name
        )
        return await self._layout(title, content)

    def _detail_icon(self, name):
        """Рендерит SVG-иконку поля в блоке деталей."""
        icons = {
            "reason": '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 '
            '2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="M8 13h8M8 17h8"/>',
            "date": '<rect width="18" height="18" x="3" y="4" rx="2"/>'
            '<path d="M16 2v4M8 2v4M3 10h18"/>',
            "expires": '<circle cx="12" cy="12" r="10"/>'
            '<path d="M12 6v6l4 2"/>',
            "notified": '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 '
            '3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/>',
            "server": '<circle cx="12" cy="12" r="10"/>'
            '<path d="M2 12h20M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 '
            '10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>',
        }
        return (
            '<svg class="mr-2 h-4 w-4" viewBox="0 0 24 24" fill="none" '
            'stroke="currentColor" stroke-width="2" stroke-linecap="round" '
            f'stroke-linejoin="round">{icons[name]}</svg>'
        )

    def _details(self, kind, item):
        """Рендерит блок деталей наказания."""
        local = self.d.pages[self._plural(kind)]
        rows = [
            ("reason", self.d.words.reason, esc(item.get("reason") or "")),
            ("date", self.d.words.date, self._relative(item["time"])),
        ]
        if kind in self.c.punishments.timed:
            rows.append(
                ("expires", self.d.words.expires, self._expires(local, item))
            )
        if kind == self.warn_kind:
            rows.append(
                (
                    "notified",
                    self.d.words.notified,
                    esc(
                        self.d.words.yes
                        if item.get("warned")
                        else self.d.words.no
                    ),
                )
            )
        rows.append(
            (
                "server",
                self.d.words.originServer,
                esc(item.get("server") or ""),
            )
        )
        return "".join(
            '<div class="space-y-1"><h3 class="inline-flex items-center '
            "text-xs font-semibold uppercase tracking-widest "
            f'text-muted-foreground">{self._detail_icon(icon)}'
            f'{esc(label)}</h3><div class="text-base leading-relaxed">'
            f"{value}</div></div>"
            for icon, label, value in rows
        )

    def _info_card(self, kind, item):
        """Рендерит карточку подробностей наказания."""
        console = item["console"]
        player_body = skin.body(item["name"], item.get("uuid"))
        staff_body = (
            self._u(self.c.site.console.body)
            if console
            else skin.body(
                item.get("banned_by_name"), item.get("banned_by_uuid")
            )
        )
        staff_bust = (
            self._u(self.c.site.console.bust)
            if console
            else skin.bust(
                item.get("banned_by_name"), item.get("banned_by_uuid")
            )
        )
        face_fb = self._fb(self._skin_fb("face"))
        staff_icon = (
            f'<img src="{esc(self._u(self.c.site.console.icon))}" width="24" '
            'height="24" alt="">'
            if console
            else (
                f'<img src="{esc(skin.face(item.get("banned_by_name"), item.get("banned_by_uuid")))}" '
                f'alt="{esc(self.ui.avatar_alt)}" width="24" height="24" '
                f'class="rounded-sm"{face_fb}>'
            )
        )
        details = self._details(kind, item)
        raw_player_name = item["name"] or ""
        player_name = esc(raw_player_name)
        staff_name = esc(item.get("banned_by_name") or "")
        player_href = self._u(
            fill(
                self.links.player,
                name=quote(raw_player_name, safe=""),
            )
        )
        staff_href = self._u(
            fill(
                self.links.staff_filter,
                uuid=esc(str(item.get("banned_by_uuid") or "")),
            )
        )
        body_fb = self._fb(self._skin_fb("fullbody"))
        bust_fb = self._fb(self._skin_fb("bust"))
        staff_body_fb = "" if console else self._fb(self._skin_fb("fullbody"))
        staff_bust_fb = "" if console else self._fb(self._skin_fb("bust"))
        return (
            '<div class="rounded-2xl border bg-card p-4 text-center shadow-sm '
            'sm:p-6 md:p-8">'
            '<div class="flex flex-col items-center gap-4 sm:gap-6 md:flex-row '
            'md:items-start md:justify-center md:gap-8">'
            '<div class="flex flex-1 flex-col items-center gap-4"><h2 class="text-xs '
            'font-semibold uppercase tracking-widest text-muted-foreground">'
            f"{esc(self.d.words.player)}</h2>"
            f'<a href="{esc(player_href)}" class="group block">'
            f'<img src="{esc(player_body)}" alt="{player_name}" width="184" '
            'height="312" class="hidden object-contain drop-shadow-xl '
            "transition ease-in-out group-hover:scale-105 md:block "
            f'md:h-[312px]"{body_fb}>'
            f'<img src="{esc(skin.bust(item["name"], item.get("uuid")))}" '
            f'alt="{player_name}" width="312" height="312" class="mx-auto '
            "h-40 w-40 object-contain drop-shadow-xl transition ease-in-out "
            f'group-hover:scale-105 sm:h-52 sm:w-52 md:hidden"{bust_fb}></a>'
            '<div class="flex items-center gap-2 rounded-full border bg-muted/50 '
            f'px-3 py-1"><img src="{esc(skin.face(item["name"], item.get("uuid")))}" '
            f'alt="{esc(self.ui.avatar_alt)}" width="24" height="24" '
            f'class="rounded-sm"{face_fb}><p class="text-lg font-medium">'
            f"{player_name}</p></div></div>"
            '<div class="hidden w-[350px] shrink-0 md:block"><div class="space-y-4 '
            f'text-left">{details}</div></div>'
            '<div class="flex flex-1 flex-col items-center gap-4"><h2 class="text-xs '
            'font-semibold uppercase tracking-widest text-muted-foreground">'
            f"{esc(self.d.words.staff)}</h2>"
            f'<a href="{esc(staff_href)}" class="group block"><div '
            f'class="scale-x-[-1]"><img src="{esc(staff_body)}" alt="{staff_name}" '
            'width="184" height="312" class="hidden object-contain '
            "drop-shadow-xl transition ease-in-out group-hover:scale-105 "
            f'md:block md:h-[312px]"{staff_body_fb}>'
            f'<img src="{esc(staff_bust)}" alt="{staff_name}" width="312" '
            'height="312" class="mx-auto h-40 w-40 object-contain '
            "drop-shadow-xl transition ease-in-out group-hover:scale-105 "
            'sm:h-52 sm:w-52 md:hidden"'
            f"{staff_bust_fb}>"
            '</div></a><div class="flex items-center gap-2 rounded-full border '
            f'bg-muted/50 px-3 py-1">{staff_icon}<p class="text-lg font-medium">'
            f"{staff_name}</p></div></div></div>"
            '<div class="mx-auto mt-6 w-full max-w-[350px] md:hidden"><div '
            f'class="space-y-4 text-center">{details}</div></div></div>'
        )

    async def detail(self, kind, item):
        """Рендерит страницу одного наказания."""
        local = self.d.pages[self._plural(kind)]
        badges = []
        if kind in self.c.punishments.ipban_badges:
            if item.get("ipban"):
                badges.append(
                    local.info.badges[self.c.punishments.ipban_badges[kind]]
                )
            if item.get("active"):
                badges.append(local.info.badges.active)
            if item.get("status") is not None and not item.get("status"):
                badges.append(local.info.badges.expired)
            if item.get("permanent") and item.get("status"):
                badges.append(local.info.badges.permanent)
        badge_html = "".join(
            '<span class="inline-flex items-center rounded-md border '
            "border-transparent bg-secondary px-2.5 py-0.5 text-xs "
            "font-semibold text-secondary-foreground transition-colors "
            f'hover:bg-secondary/80">{esc(text)}</span>'
            for text in badges
        )
        title = self.lang.parse(local.info.title, id=item["id"])
        content = (
            '<div class="flex h-full flex-col items-center gap-4 px-4 py-6 '
            'sm:py-8 md:py-12 md:pb-8 lg:py-18"><div class="space-y-2"><h1 '
            'class="text-gradient text-center text-3xl font-bold leading-tight '
            f'tracking-tighter sm:text-4xl md:text-5xl">{esc(title)}</h1><div class="flex '
            f'flex-wrap justify-center gap-2">{badge_html}</div></div>'
            '<section class="w-full max-w-5xl">'
            f"{self._info_card(kind, item)}</section></div>"
        )
        return await self._layout(title, content, active=kind)
