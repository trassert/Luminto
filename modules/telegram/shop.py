import asyncio
from datetime import datetime
from random import choice

from loguru import logger
from telethon import Button, events
from telethon.tl.types import Message

from .. import config, files, formatter, pathes, phrase, shop, task_gen
from . import func

logger.info(f"Загружен модуль {__name__}!")


@func.new_command(
    [r"/shop", r"/шоп$", r"/магазин$", r"магазин$", r"shop$", r"шоп$"]
)
async def shop_command(event: Message):
    try:
        shop_data = await shop.get()
    except FileNotFoundError:
        return await event.reply(phrase.shop.shop_theme_error)
    version = await shop.version()
    if not (theme := shop_data.pop("theme", None)):
        return await event.reply(phrase.shop.shop_theme_error)
    theme_data = phrase.shop_quotes[theme]

    items, btns = [], []
    for i, (name, info) in enumerate(
        list(shop_data.items())[: config.cfg.ShopItems]
    ):
        val = info["value"]
        items.append(
            f"{i + 1}. {name}{' (' + str(val) + ')' if val != 1 else ''} - "
            f"{info['price']} {phrase.currency_emoji}",
        )
        btns.append(
            Button.inline(f"{i + 1}\u20e3", f"shop.{i}.{version}".encode()),
        )

    return await event.reply(
        phrase.shop.shop.format(
            quote=choice(theme_data["quotes"]),
            emo=theme_data["emo"],
            items="\n".join(items),
            clock=formatter.fmtime(await task_gen.UpdateShopTask.info() or 0),
        ),
        buttons=[btns],
    )


def parse_log_line(line: str) -> tuple:
    parts = line.strip().split("|")
    if len(parts) != 2:
        return None, None, None
    player, item_part = parts
    if "-" not in item_part:
        return player, item_part, 1
    i = item_part.rfind("-")
    tail = item_part[i + 1 :]
    return player, item_part[:i], int(tail) if tail.isdigit() else 1


async def get_player_purchases(nick: str, limit: int = 50) -> list[dict]:
    if not pathes.shop_log.exists():
        return []

    now = datetime.now()
    nick_lower = nick.lower()
    purchases = []

    log_files = await asyncio.to_thread(
        lambda: sorted(pathes.shop_log.glob("*.log"))
    )
    for log_file in log_files:
        try:
            date_str = log_file.stem
            date_obj = (
                datetime.strptime(date_str, "%Y.%m.%d") if date_str else now
            )
            date_disp = (
                date_obj.strftime("%d.%m.%Y")
                if date_str
                else now.strftime("%d.%m.%Y")
            )
            content = await files.load_text_async(log_file)
            for line in content.splitlines():
                player, item, count = parse_log_line(line)
                if player and player.lower() == nick_lower:
                    purchases.append(
                        {
                            "date": date_obj,
                            "date_str": date_disp,
                            "item": item,
                            "count": count,
                        },
                    )
        except Exception as e:
            logger.error(f"Ошибка чтения {log_file.name}: {e}")

    return purchases[-limit:] if limit > 0 else purchases


def group_purchases(purchases: list[dict]) -> list[dict]:
    grouped: dict[tuple, dict] = {}
    for p in purchases:
        key = (p["date_str"], p["item"])
        entry = grouped.setdefault(
            key,
            {
                "date": p["date"],
                "date_str": p["date_str"],
                "item": p["item"],
                "total_count": 0,
            },
        )
        entry["total_count"] += p["count"]
    return sorted(grouped.values(), key=lambda x: x["date"], reverse=True)


def create_pagination_message(
    nick: str,
    items: list[dict],
    page: int = 0,
    per_page: int | None = None,
) -> tuple:
    per_page = config.cfg.ShopItems if per_page is None else per_page
    total = len(items)
    pages = (total + per_page - 1) // per_page if total > 0 else 1
    page = max(0, min(page, pages - 1))

    if not items:
        return (
            phrase.shop.history.format(player_nick=nick)
            + phrase.shop.history_empty,
            [],
        )

    msg = (
        phrase.shop.history.format(player_nick=nick)
        + phrase.shop.page.format(page=page + 1, total_pages=pages)
        + phrase.shop.total_items.format(total_items=total)
    )

    cur_date = None
    for item in items[page * per_page : min(page * per_page + per_page, total)]:
        if cur_date != item["date_str"]:
            cur_date = item["date_str"]
            msg += f"\n📆 **{cur_date}:**\n"
        msg += phrase.shop.item_line.format(
            item=item["item"],
            count=item["total_count"],
        )

    buttons = []
    if pages > 1:
        nav = []
        if page > 0:
            nav.append(
                Button.inline(
                    phrase.shop.btn_back, f"logshop.{nick}.{page - 1}"
                )
            )
        if page < pages - 1:
            nav.append(
                Button.inline(
                    phrase.shop.btn_forward, f"logshop.{nick}.{page + 1}"
                )
            )
        if nav:
            buttons.append(nav)
    buttons.append([Button.inline(phrase.shop.btn_close, "logshop.close")])

    return msg, buttons


@func.new_command(
    [r"/logshop (\S+)", r"/логшоп (\S+)", r"/покупки (\S+)"],
    min_role=2,
)
async def logshop_command(event: Message):
    nick = event.pattern_match.group(1).strip()
    if not nick:
        return await event.reply(phrase.shop.logshop_use)
    if not formatter.is_valid_mc_nick(nick):
        return await event.reply(phrase.shop.incorrect_nick)

    purchases = await get_player_purchases(nick)
    msg, btns = create_pagination_message(nick, group_purchases(purchases), 0)

    try:
        return await event.reply(msg, buttons=btns or None)
    except Exception:
        return await event.reply(msg)


@func.new_callback("logshop", min_role=2)
async def logshop_callback(event: events.CallbackQuery.Event):
    data = event.data.decode().split(".")

    if data[1] == "close":
        return await event.delete()

    if len(data) != 3:
        return await event.answer(
            f"{phrase.shop.error}: Неверные данные", alert=True
        )

    nick, page_str = data[1], data[2]
    if not formatter.is_valid_mc_nick(nick):
        return await event.answer(
            f"{phrase.shop.error}: Неверный ник", alert=True
        )

    try:
        page = int(page_str)
    except ValueError:
        return await event.answer(
            f"{phrase.shop.error}: Неверная страница", alert=True
        )

    purchases = await get_player_purchases(nick)
    msg, btns = create_pagination_message(
        nick, group_purchases(purchases), page
    )
    await event.edit(msg, buttons=btns or None)
    return await event.answer()


@func.new_command([r"/logshopstats$", r"/статистикапокупок$"], min_role=2)
async def logshop_stats_command(event: Message):
    if not pathes.shop_log.exists():
        return await event.reply(phrase.shop.history_empty)

    total, players, items = 0, set(), set()
    files_count = 0

    for log_file in pathes.shop_log.glob("*.log"):
        files_count += 1
        try:
            for line in (await files.load_text_async(log_file)).splitlines():
                player, item, count = parse_log_line(line)
                if player and item:
                    total += count
                    players.add(player)
                    items.add(item)
        except Exception:
            continue

    msg = phrase.shop.stats.format(
        files=files_count,
        players=len(players),
        total=total,
        items=len(items),
    )
    limit = config.cfg.ShopStatsItems
    if items:
        msg += (
            phrase.shop.stats_items
            + "\n"
            + "\n".join(f"  • {item}" for item in sorted(items)[:limit])
        )
        if len(items) > limit:
            msg += phrase.shop.stats_more.format(count=len(items) - limit)

    return await event.reply(msg)
