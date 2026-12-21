import asyncio
from typing import TYPE_CHECKING

from loguru import logger

from .. import db, floodwait, formatter, phrase, tickets
from . import func

if TYPE_CHECKING:
    from telethon.tl.custom import Message

logger.info(f"Загружен модуль {__name__}!")


@func.new_command([r"\+чек(.*)", r"\+ticket(.*)"])
async def do_ticket(event: Message):
    if not event.is_private:
        return await event.reply(phrase.ticket.in_chat)
    arg = event.pattern_match.group(1).strip()
    if arg == "":
        return await event.reply(phrase.ticket.no_value)
    try:
        arg = int(arg)
    except ValueError:
        return await event.reply(phrase.ticket.not_int)
    if arg < 1:
        return await event.reply(phrase.ticket.bigger_than_zero)
    if not await db.try_deduct_money(event.sender_id, arg):
        balance = await db.get_money(event.sender_id)
        return await event.reply(
            phrase.money.not_enough.format(
                formatter.value_to_str(balance, phrase.currency),
            ),
        )
    try:
        ticket_id = await tickets.add(event.sender_id, arg)
    except Exception:
        await db.add_money(event.sender_id, arg)
        raise
    return await event.reply(
        phrase.ticket.added.format(
            value=arg,
            author=await func.get_name(event.sender_id),
            id=ticket_id,
        ),
    )


@func.new_command(
    [
        r"/чек(.*)",
        r"/ticket(.*)",
        r"/активировать(.*)",
        r"активировать(.*)",
        r"/activate(.*)",
    ],
)
async def get_ticket(event: Message):
    arg = event.pattern_match.group(1).strip()
    if arg == "":
        return await event.reply(phrase.ticket.no_value)

    wait = floodwait.WaitTicket.request(event.sender_id)
    if wait is False:
        return await event.reply(phrase.ticket.floodwait)
    if wait:
        await asyncio.sleep(wait)

    ticket_info = await tickets.pop(arg)
    if ticket_info is None:
        return await event.reply(phrase.ticket.no_such)
    await db.add_money(event.sender_id, ticket_info["value"])
    return await event.reply(
        phrase.ticket.got.format(
            author=await func.get_name(ticket_info["author"]),
            value=formatter.value_to_str(ticket_info["value"], phrase.currency),
        ),
    )
