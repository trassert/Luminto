import asyncio
import re
from random import choice
from typing import TYPE_CHECKING

from loguru import logger
from telethon import Button
from telethon import errors as tgerrors

from .. import config, db, formatter, nicks, pathes, phrase, states_helper
from . import func
from .client import client

if TYPE_CHECKING:
    from telethon.tl.custom import Message

logger.info(f"Загружен модуль {__name__}!")


async def _check_and_update_tier(
    state, players_len: int, name_cap: str
) -> None:
    """Обновляет статус (Княжество/Государство/Империя) при изменении состава."""
    new_type, label = None, ""

    if state.type == 0 and players_len >= config.cfg.Type1Players:
        new_type, label = 1, "Государство"
    elif state.type == 1 and players_len >= config.cfg.Type2Players:
        new_type, label = 2, "Империя"
    elif state.type == 2 and players_len < config.cfg.Type2Players:
        new_type, label = 1, "Государство"
    elif state.type == 1 and players_len < config.cfg.Type1Players:
        new_type, label = 0, "Княжество"

    if new_type is not None:
        old_type = state.type
        await state.change("type", new_type)
        msg_template = (
            phrase.state.up if new_type > old_type else phrase.state.down
        )
        await client.send_message(
            entity=config.chats.chat,
            message=msg_template.format(name=name_cap, type=label),
            reply_to=config.chats.topics.rp,
        )


@func.new_command(
    [
        r"/states$",
        r"/states@luminto_chatbot$",
        r"/госва$",
        r"/государства$",
        r"государства$",
        r"список госв$",
    ],
)
async def states_all(event: Message) -> Message:
    data = await states_helper.get_all()
    if not data:
        return await event.reply(phrase.state.empty_list)

    lines = [phrase.state.all]
    for n, (name, info) in enumerate(data.items(), 1):
        lines.append(f"{n}. **{name}** - {len(info['players']) + 1} чел.")
    return await event.reply("\n".join(lines))


@func.new_command(
    [
        r"/toptreasury$",
        r"/topstate@luminto_chatbot$",
        r"/топказна$",
        r"/топ казна$",
        r"/казна топ$",
        r"/казтоп$",
        r"/ктоп$",
        r"казна топ$",
        r"казтоп$",
    ],
)
async def states_all_top(event: Message) -> Message:
    data = await states_helper.get_all("money")
    if not data:
        return await event.reply(phrase.state.empty_list)

    lines, n = [phrase.state.toptreasury], 1
    for name, info in data.items():
        if info["money"] > 0:
            lines.append(f"{n}. **{name}** - {info['money']} амт.")
            n += 1
    return await event.reply("\n".join(lines))


@func.new_command(
    [r"/создать госво\s(.+)", r"\+госво\s(.+)", r"\+государство\s(.+)"]
)
async def state_make(event: Message) -> Message:
    arg = event.pattern_match.group(1).strip().capitalize()

    if len(arg) > 28:
        return await event.reply(phrase.state.too_long)
    if not re.fullmatch(r"^[а-яА-ЯёЁa-zA-Z\- ]+$", arg) or re.fullmatch(
        r"^[\- ]+$", arg
    ):
        return await event.reply(phrase.state.not_valid)
    if await nicks.get_byid(event.sender_id) is None:
        return await event.reply(phrase.state.not_connected)
    if await states_helper.if_author(event.sender_id):
        return await event.reply(phrase.state.already_author)
    if await states_helper.if_player(event.sender_id):
        return await event.reply(phrase.state.already_player)
    if await states_helper.exists(arg):
        return await event.reply(phrase.state.already_here)
    if await db.get_money(event.sender_id) < config.cfg.PriceForNewState:
        return await event.reply(
            phrase.state.require_emerald.format(
                price=config.cfg.PriceForNewState
            )
        )

    try:
        return await event.reply(
            phrase.state.warn_make.format(price=config.cfg.PriceForNewState),
            buttons=[
                [
                    Button.inline(
                        "🏰 Создать государство",
                        f"state.m.{event.sender_id}.{arg}".encode(),
                    ),
                ]
            ],
        )
    except tgerrors.ButtonDataInvalidError:
        return await event.reply(phrase.state.too_long)


@func.new_command([r"/создать госво$", r"\+госво$", r"\+государство$"])
async def state_make_empty(event: Message) -> Message:
    return await event.reply(phrase.state.no_name)


@func.new_command(r"/г налог(.*)")
async def state_tax(event: Message) -> Message:
    state_name = await states_helper.if_manager(event.sender_id)
    if not state_name:
        return await event.reply(phrase.state.not_a_author)

    arg = event.pattern_match.group(1).strip()
    if not arg or not re.fullmatch(r"-?\d+", arg):
        return await event.reply(phrase.state.howto_tax)

    amount = int(arg)
    await (await states_helper.State(state_name)).change("tax", max(amount, 0))
    if amount <= 0:
        return await event.reply(phrase.state.tax_disabled)
    return await event.reply(phrase.state.tax_set.format(amount))


@func.new_command(
    [
        r"/г собратьналог$",
        r"/г собратьналоги$",
        r"/госво собратьналоги$",
        r"/госво собратьналог$",
        r"/collecttax$",
    ],
)
async def state_collecttax(event: Message) -> Message:
    state_name = await states_helper.if_manager(event.sender_id)
    if not state_name:
        return await event.reply(phrase.state.not_a_author)

    state = await states_helper.State(state_name)
    if state.tax <= 0:
        return await event.reply(phrase.state.tax_disabled)

    ptx_result = await state.pay_tax()
    if ptx_result is None or ptx_result["collected"] == 0:
        return await event.reply(phrase.state.tax_collected_none)

    message = phrase.state.tax_collected.format(ptx_result["collected"])
    if ptx_result["kicked"]:
        kicked_players = []
        for player in ptx_result["kicked"]:
            nick = await func.get_name(player, minecraft=True)
            await client.send_message(
                entity=config.chats.chat,
                message=phrase.state.tax_kicked.format(
                    player=nick,
                    state=state_name.capitalize(),
                ),
                reply_to=config.chats.topics.rp,
            )
            kicked_players.append(nick)
        message += "\n" + phrase.state.tax_kicked_list.format(
            ", ".join(kicked_players)
        )
        await _check_and_update_tier(
            state, len(state.players), state.name.capitalize()
        )
    return await event.reply(message)


@func.new_command(r"/г неуплата(.*)")
async def state_tax_nonpayment(event: Message) -> Message:
    state_name = await states_helper.if_manager(event.sender_id)
    if not state_name:
        return await event.reply(phrase.state.not_a_author)

    arg = event.pattern_match.group(1).strip().lower()
    if not arg:
        return await event.reply(phrase.state.howto_tax_nonpayment)

    action = {
        "ничего": "nothing",
        "nothing": "nothing",
        "кик": "kick",
        "kick": "kick",
    }.get(arg)
    if action is None:
        return await event.reply(phrase.state.howto_tax_nonpayment)

    await (await states_helper.State(state_name)).change(
        "tax_nonpayment", action
    )
    return await event.reply(
        phrase.state.tax_nonpayment_set.format(
            "ничего" if action == "nothing" else "кик",
        ),
    )


@func.new_command(r"/г периодналогов(.*)")
async def state_tax_period(event: Message) -> Message:
    state_name = await states_helper.if_manager(event.sender_id)
    if not state_name:
        return await event.reply(phrase.state.not_a_author)

    arg = event.pattern_match.group(1).strip()
    if not arg or not re.fullmatch(r"-?\d+", arg):
        return await event.reply(phrase.state.howto_tax_period)

    period = int(arg)
    if period <= 0:
        period = 7

    await (await states_helper.State(state_name)).change("tax_period", period)
    return await event.reply(phrase.state.tax_period_set.format(period))


@func.new_command(
    [r"/вступить(.*)", r"вступить(.*)", r"/г вступить(.*)", r"/г войти(.*)"]
)
async def state_enter(event: Message) -> Message:
    arg = event.pattern_match.group(1).strip().capitalize()
    if not arg:
        return await event.reply(phrase.state.no_name)
    if not await states_helper.exists(arg):
        return await event.reply(phrase.state.not_find)

    nick = await nicks.get_byid(event.sender_id)
    if not nick:
        return await event.reply(phrase.state.not_connected)
    if await states_helper.if_player(
        event.sender_id
    ) or await states_helper.if_author(event.sender_id):
        return await event.reply(phrase.state.already_player)

    state = await states_helper.State(arg)
    if event.sender_id in state.banned:
        return await event.reply(phrase.state.banned_enter)
    if not state.enter:
        return await event.reply(phrase.state.enter_exit)

    if state.price != 0:
        return await event.reply(
            phrase.state.pay_to_enter,
            buttons=[
                [
                    Button.inline(
                        f"✅ Оплатить вход ({state.price})",
                        f"state.pay.{state.name}".encode(),
                    ),
                ]
            ],
        )

    players = state.players
    players.append(event.sender_id)
    await state.change("players", players)

    await client.send_message(
        entity=config.chats.chat,
        message=phrase.state.new_player.format(state=state.name, player=nick),
        reply_to=config.chats.topics.rp,
    )

    await _check_and_update_tier(state, len(players), state.name)
    return await event.reply(phrase.state.admit.format(state.name))


@func.new_command(
    [r"/state$", r"/state@luminto_chatbot$", r"/госво(.*)", r"/государство(.*)"]
)
async def state_get(event: Message):
    try:
        arg = event.pattern_match.group(1).strip().capitalize()
    except IndexError:
        arg = ""

    if not arg:
        state_name = await states_helper.if_player(
            event.sender_id
        ) or await states_helper.if_author(event.sender_id)
        if not state_name:
            return await event.reply(phrase.state.no_name)
    else:
        state_name = arg

    if not await states_helper.exists(state_name):
        return await event.reply(phrase.state.not_find)

    state = await states_helper.State(state_name)
    enter_val = "Свободный" if state.enter else "Закрыт"
    if state.price > 0:
        enter_val = formatter.value_to_str(state.price, phrase.currency)

    if state.is_recognized:
        recognition_val = phrase.state.status_recognized
    elif state.recognition_pending:
        recognition_val = phrase.state.status_pending
    else:
        recognition_val = phrase.state.status_not_recognized

    tax_val = "Отключён" if state.tax <= 0 else f"{state.tax} аметистов"
    nonpayment_val = "ничего" if state.tax_nonpayment == "nothing" else "кик"
    period_val = str(state.tax_period if state.tax_period > 0 else 7)

    players = list(state.players)
    names = await asyncio.gather(
        *[func.get_name(p, minecraft=True) for p in players]
    )
    names = [n or str(p) for n, p in zip(names, players, strict=False)]

    max_show = 50
    list_players = ", ".join(names[:max_show])
    if len(names) > max_show:
        list_players += " " + phrase.state.ban_list_more.format(
            count=len(names) - max_show
        )

    pic_path = pathes.states_pic / f"{state_name}.png"

    return await client.send_message(
        event.chat_id,
        phrase.state.info.format(
            type=phrase.state_types[state.type],
            name=state.name,
            money=formatter.value_to_str(int(state.money), phrase.currency),
            author=await nicks.get_byid(state.author),
            deputy=(
                await nicks.get_byid(state.deputy) if state.deputy else "Нет"
            ),
            enter=enter_val,
            tax=tax_val,
            period=period_val,
            nonpayment=nonpayment_val,
            recognition=recognition_val,
            desc=state.desc,
            date=state.date,
            players=len(state.players),
            list_players=list_players,
            xyz=state.coordinates,
        ),
        reply_to=event.id,
        link_preview=False,
        file=pic_path if pic_path.exists() else None,
    )


@func.new_command(
    [
        r"/ливнуть",
        r"/покинуть госво",
        r"/покинуть государство",
        r"выйти из государства",
        r"выйти из госва",
        r"/г покинуть",
        r"/г выйти",
    ],
)
async def state_leave(event: Message) -> Message:
    if state_name := await states_helper.if_author(event.sender_id):
        state = await states_helper.State(state_name)
        deputy = state.deputy
        if not deputy:
            return await event.reply(phrase.state.leave_no_deputy)

        players = list(state.players)
        if deputy in players:
            players.remove(deputy)
        await state.change("players", players)
        await state.change("author", deputy)
        await state.change("deputy", None)

        name_cap = state.name.capitalize()
        await client.send_message(
            entity=config.chats.chat,
            message=phrase.state.transfer_rp.format(
                state=name_cap,
                new_leader=await nicks.get_byid(deputy),
            ),
            reply_to=config.chats.topics.rp,
        )

        await _check_and_update_tier(state, len(players), name_cap)
        return await event.reply(phrase.state.leave)

    state_name = await states_helper.if_player(event.sender_id)
    if not state_name:
        return await event.reply(phrase.state.not_a_member)

    state = await states_helper.State(state_name)
    state.players.remove(event.sender_id)
    if state.deputy == event.sender_id:
        await state.change("deputy", None)
    await state.change("players", state.players)

    name_cap = state.name.capitalize()
    await client.send_message(
        entity=config.chats.chat,
        message=phrase.state.leave_player.format(
            state=name_cap,
            player=await nicks.get_byid(event.sender_id),
        ),
        reply_to=config.chats.topics.rp,
    )

    await _check_and_update_tier(state, len(state.players), name_cap)
    return await event.reply(phrase.state.leave)


@func.new_command(
    [
        r"/уничтожить госво",
        r"/удалить госво",
        r"/удалить государство",
        r"уничтожить государство",
        r"удалить государство",
        r"/г уничтожить",
        r"/г удалить",
    ],
)
async def state_rem(event: Message) -> Message:
    state_name = await states_helper.if_author(event.sender_id)
    if not state_name:
        return await event.reply(phrase.state.not_a_author)

    return await event.reply(
        phrase.state.rem_message.format(name=state_name),
        buttons=[
            [
                Button.inline(
                    phrase.state.rem_button,
                    f"state.remove.{state_name}".encode(),
                ),
            ]
        ],
    )


@func.new_command(
    [
        r"/г описание\s([\s\S]+)",
        r"/о госве\s([\s\S]+)",
        r"/г о госве\s([\s\S]+)",
    ],
)
async def state_desc(event: Message) -> Message:
    state_name = await states_helper.if_manager(event.sender_id)
    if not state_name:
        return await event.reply(phrase.state.not_a_author)

    new_desc = event.pattern_match.group(1).strip()
    if len(new_desc) > config.cfg.DescriptionsMaxLen:
        return await event.reply(
            phrase.state.max_len.format(config.cfg.DescriptionsMaxLen)
        )

    await (await states_helper.State(state_name)).change("desc", new_desc)
    return await event.reply(phrase.state.change_desc)


@func.new_command([r"/г корды\s(.+)", r"/г координаты\s(.+)"])
async def state_coords(event: Message) -> Message:
    state_name = await states_helper.if_manager(event.sender_id)
    if not state_name:
        return await event.reply(phrase.state.not_a_author)

    coords = [str(int(x)) for x in event.pattern_match.group(1).strip().split()]
    if len(coords) != 3:
        return await event.reply(phrase.state.howto_change_coords)

    await (await states_helper.State(state_name)).change(
        "coordinates", ", ".join(coords)
    )
    return await event.reply(phrase.state.change_coords)


@func.new_command([r"/г входы\s(.+)", r"/г вступления\s(.+)"])
async def state_enter_arg(event: Message) -> Message:
    state_name = await states_helper.if_manager(event.sender_id)
    if not state_name:
        return await event.reply(phrase.state.not_a_author)

    state = await states_helper.State(state_name)
    arg = event.pattern_match.group(1).strip().lower()

    if arg in ("да", "+", "разрешить", "открыть", "true", "ok", "ок", "можно"):
        await state.change("price", 0)
        await state.change("enter", True)
        return await event.reply(phrase.state.enter_open)

    if arg in (
        "нет",
        "-",
        "запретить",
        "закрыть",
        "false",
        "no",
        "нельзя",
        "закрыто",
    ):
        await state.change("enter", False)
        return await event.reply(phrase.state.enter_close)

    if arg.isdigit():
        price = int(arg)
        await state.change("price", price)
        await state.change("enter", True)
        return await event.reply(
            phrase.state.enter_price.format(
                formatter.value_to_str(price, phrase.currency)
            ),
        )

    return await event.reply(phrase.state.howto_enter)


@func.new_command(
    [
        r"/пополнить казну (.+)",
        r"/г пополнить (.+)",
        r"\+казна (.+)",
        r"г пополнить (.+)",
    ],
)
async def state_add_money(event: Message) -> Message:
    state_name = await states_helper.if_player(
        event.sender_id
    ) or await states_helper.if_author(event.sender_id)
    if not state_name:
        return await event.reply(phrase.state.not_a_member)

    arg = event.pattern_match.group(1).strip().lower()
    balance = await db.get_money(event.sender_id)

    if arg in ("все", "всё", "все деньги", "на все"):
        amount = balance
    elif arg.isdigit():
        amount = int(arg)
    else:
        return await event.reply(phrase.state.howto_add_balance)

    if amount < 1:
        return await event.reply(phrase.money.negative_count)
    if not await db.try_deduct_money(event.sender_id, amount):
        balance = await db.get_money(event.sender_id)
        return await event.reply(
            phrase.money.not_enough.format(
                formatter.value_to_str(balance, phrase.currency)
            ),
        )

    await states_helper.add_treasury(state_name, amount)
    return await event.reply(
        phrase.state.add_treasury.format(
            formatter.value_to_str(amount, phrase.currency)
        ),
    )


@func.new_command(
    [
        r"/забрать из казны (.+)",
        r"/г снять (.+)",
        r"\-казна (.+)",
        r"г снять (.+)",
    ],
)
async def state_rem_money(event: Message) -> Message:
    state_name = await states_helper.if_manager(event.sender_id)
    if not state_name:
        return await event.reply(phrase.state.not_a_author)

    state = await states_helper.State(state_name)
    arg = event.pattern_match.group(1).strip().lower()

    if arg in ("все", "всё", "все деньги", "на все"):
        amount = state.money
    elif arg.isdigit():
        amount = int(arg)
    else:
        return await event.reply(phrase.state.howto_rem_balance)

    if amount < 1:
        return await event.reply(phrase.money.negative_count)
    if await states_helper.withdraw_treasury(state_name, amount) is None:
        return await event.reply(phrase.state.too_low)

    await db.add_money(event.sender_id, amount)
    return await event.reply(
        phrase.state.rem_treasury.format(
            formatter.value_to_str(amount, phrase.currency)
        ),
    )


@func.new_command(
    [
        r"/г кик(.*)",
        r"/г кикнуть(.*)",
        r"/г изгнать(.*)",
        r"/г выгнать(.*)",
        r"/выгнать(.*)",
    ],
)
async def state_kick_user(event: Message) -> Message:
    state_name = await states_helper.if_manager(event.sender_id)
    if not state_name:
        return await event.reply(phrase.state.not_a_author)

    try:
        user_id = await func.get_id(event.pattern_match.group(1).strip())
    except Exception:
        user_id = None

    if user_id is None:
        msg_id = func.get_reply_message_id(event)
        if not msg_id:
            return await event.reply(phrase.state.player_not_in)
        user_id = await func.get_author_by_msgid(event.chat_id, msg_id)

    state = await states_helper.State(state_name)
    if user_id not in state.players:
        return await event.reply(phrase.state.player_not_in)

    state.players.remove(user_id)
    if state.deputy == user_id:
        await state.change("deputy", None)
    await state.change("players", state.players)

    target_name = await func.get_name(user_id, minecraft=True)
    await client.send_message(
        entity=config.chats.chat,
        message=choice(phrase.state.kicked_rp).format(
            state=state_name, player=target_name
        ),
        reply_to=config.chats.topics.rp,
    )

    await _check_and_update_tier(
        state, len(state.players), state.name.capitalize()
    )
    return await event.reply(phrase.state.kicked.format(target_name))


@func.new_command(
    [
        r"/г название (.+)",
        r"/г нейм (.+)",
        r"/г name (.+)",
        r"/г переназвать (.+)",
        r"/название госва (.+)",
    ],
)
async def state_rename(event: Message) -> Message:
    state_name = await states_helper.if_manager(event.sender_id)
    if not state_name:
        return await event.reply(phrase.state.not_a_author)

    new_name = event.pattern_match.group(1).strip()
    if await states_helper.exists(new_name.capitalize()):
        return await event.reply(phrase.state.already_here)

    return await event.reply(
        phrase.state.rename.format(new_name.capitalize()),
        buttons=[
            [
                Button.inline(
                    phrase.state.button_rename,
                    f"state.rn.{new_name}.{event.sender_id}".encode(),
                ),
            ]
        ],
        parse_mode="html",
    )


@func.new_command([r"/г pic$", r"/г картинка$", r"/г фото$"])
async def state_pic(event: Message) -> Message:
    state_name = await states_helper.if_manager(event.sender_id)
    if not state_name:
        return await event.reply(phrase.state.not_a_author)
    if not event.photo:
        return await event.reply(phrase.state.no_pic)

    await event.download_media(file=pathes.states_pic / f"{state_name}.png")
    return await event.reply(phrase.state.pic_set)


@func.new_command([r"/г конгресс$", r"/г заявка$"])
async def state_congress(event: Message) -> Message:
    state_name = await states_helper.if_author(event.sender_id)
    if not state_name:
        return await event.reply(phrase.state.congress_no_state)

    state = await states_helper.State(state_name)
    if state.is_recognized:
        return await event.reply(phrase.state.congress_already_recognized)
    if state.recognition_pending:
        return await event.reply(phrase.state.congress_already)

    await state.change("recognition_pending", True)
    return await event.reply(phrase.state.congress_sent.format(name=state_name))


@func.new_command(r"/г признать\s(.+)")
async def state_recognize(event: Message) -> Message:
    voter_state = await states_helper.if_author(event.sender_id)
    if not voter_state:
        return await event.reply(phrase.state.not_a_author)

    arg = event.pattern_match.group(1).strip().capitalize()
    if not await states_helper.exists(arg):
        return await event.reply(phrase.state.not_find)
    if arg == voter_state:
        return await event.reply(phrase.state.recognize_self)

    target = await states_helper.State(arg)
    if not target.recognition_pending:
        return await event.reply(phrase.state.recognize_no_pending)
    if voter_state in target.recognition_votes:
        return await event.reply(phrase.state.recognize_already)

    votes = target.recognition_votes
    votes.append(voter_state)
    await target.change("recognition_votes", votes)

    return await event.reply(
        phrase.state.recognize_ok.format(voter=voter_state, target=arg),
    )


@func.new_command(r"/г признать$")
async def state_recognize_empty(event: Message) -> Message:
    return await event.reply(phrase.state.recognize_no_name)


@func.new_command(r"/г статус\s(.+)")
async def state_status(event: Message) -> Message:
    arg = event.pattern_match.group(1).strip().capitalize()
    if not await states_helper.exists(arg):
        return await event.reply(phrase.state.not_find)

    state = await states_helper.State(arg)
    other_count = max(states_helper.count() - 1, 1)

    if state.is_recognized:
        status = phrase.state.status_recognized
    elif state.recognition_pending:
        status = phrase.state.status_pending
    else:
        status = phrase.state.status_not_recognized

    voters = (
        ", ".join(state.recognition_votes) if state.recognition_votes else "Нет"
    )

    return await event.reply(
        phrase.state.status_info.format(
            name=arg,
            status=status,
            votes=len(state.recognition_votes),
            total=other_count,
            money=state.money,
            type=phrase.state_types[state.type],
            voters=voters,
        ),
    )


@func.new_command(r"/г статус$")
async def state_status_empty(event: Message) -> Message:
    return await event.reply(phrase.state.status_no_name)


@func.new_command(r"/г передать(.*)")
async def state_transfer(event: Message) -> Message:
    state_name = await states_helper.if_author(event.sender_id)
    if not state_name:
        return await event.reply(phrase.state.not_a_author)

    try:
        user_id = await func.get_id(event.pattern_match.group(1).strip())
    except Exception:
        msg_id = func.get_reply_message_id(event)
        if not msg_id:
            return await event.reply(phrase.state.invalid_new)
        user_id = await func.get_author_by_msgid(event.chat_id, msg_id)

    if user_id is None:
        return await event.reply(phrase.state.invalid_new)
    if user_id == event.sender_id:
        return await event.reply(phrase.state.transfer_self)

    nick = await func.get_name(user_id, minecraft=True)
    if nick is None:
        return await event.reply(phrase.state.new_not_connected)
    if await states_helper.if_player(user_id) or await states_helper.if_author(
        user_id
    ):
        return await event.reply(phrase.state.new_already_player)

    state = await states_helper.State(state_name)
    if user_id in state.banned:
        return await event.reply(phrase.state.transfer_banned)

    return await event.reply(
        phrase.state.transfer.format(new_leader=nick, state=state_name),
        buttons=[
            [
                Button.inline(
                    phrase.state.button_transfer,
                    f"state.mv.{state_name}.{user_id}".encode(),
                ),
            ]
        ],
    )


@func.new_command(
    [
        r"/назначить зама(.*)",
        r"/г назначить зама(.*)",
        r"/назначить заместителя(.*)",
        r"/г назначить заместителя(.*)",
    ],
)
async def state_deputy_set(event: Message) -> Message:
    state_name = await states_helper.if_author(event.sender_id)
    if not state_name:
        return await event.reply(phrase.state.not_a_author)

    try:
        user_id = await func.get_id(event.pattern_match.group(1).strip())
    except Exception:
        msg_id = func.get_reply_message_id(event)
        if not msg_id:
            return await event.reply(phrase.state.deputy_no_player)
        user_id = await func.get_author_by_msgid(event.chat_id, msg_id)

    if user_id is None:
        return await event.reply(phrase.state.deputy_no_player)
    if user_id == event.sender_id:
        return await event.reply(phrase.state.deputy_self)

    state = await states_helper.State(state_name)
    if user_id not in state.players:
        return await event.reply(phrase.state.deputy_not_member)
    if state.deputy == user_id:
        return await event.reply(phrase.state.deputy_already)

    await state.change("deputy", user_id)
    return await event.reply(
        phrase.state.deputy_set.format(
            player=await func.get_name(user_id, minecraft=True) or user_id,
        ),
    )


@func.new_command(
    [
        r"/убрать зама(.*)",
        r"/г убрать зама(.*)",
        r"/убрать заместителя(.*)",
        r"/г убрать заместителя(.*)",
    ],
)
async def state_deputy_remove(event: Message) -> Message:
    state_name = await states_helper.if_author(event.sender_id)
    if not state_name:
        return await event.reply(phrase.state.not_a_author)

    try:
        user_id = await func.get_id(event.pattern_match.group(1).strip())
    except Exception:
        msg_id = func.get_reply_message_id(event)
        if not msg_id:
            return await event.reply(phrase.state.deputy_no_player)
        user_id = await func.get_author_by_msgid(event.chat_id, msg_id)

    if user_id is None:
        return await event.reply(phrase.state.deputy_no_player)

    state = await states_helper.State(state_name)
    if state.deputy != user_id:
        return await event.reply(phrase.state.deputy_none)

    await state.change("deputy", None)
    return await event.reply(
        phrase.state.deputy_remove.format(
            player=await func.get_name(user_id, minecraft=True) or user_id,
        ),
    )


@func.new_command([r"/г запретить въезд(.*)"])
async def state_ban_enter(event: Message) -> Message:
    state_name = await states_helper.if_manager(event.sender_id)
    if not state_name:
        return await event.reply(phrase.state.not_a_author)

    arg = event.pattern_match.group(1).strip()
    try:
        user_id = await func.get_id(arg) if arg else None
    except Exception:
        user_id = None

    if user_id is None:
        msg_id = func.get_reply_message_id(event)
        if not msg_id:
            return await event.reply(phrase.state.ban_enter_no_player)
        user_id = await func.get_author_by_msgid(event.chat_id, msg_id)

    if user_id is None:
        return await event.reply(phrase.state.ban_enter_no_player)
    if user_id == event.sender_id:
        return await event.reply(phrase.state.ban_enter_self)
    if await nicks.get_byid(user_id) is None:
        return await event.reply(phrase.state.ban_enter_not_connected)

    state = await states_helper.State(state_name)
    if user_id == state.author:
        return await event.reply(phrase.state.ban_enter_leader)
    banned = list(state.banned)
    if user_id in banned:
        return await event.reply(phrase.state.ban_enter_already)

    if user_id in state.players:
        players = list(state.players)
        players.remove(user_id)
        if state.deputy == user_id:
            await state.change("deputy", None)
        await state.change("players", players)

        kick_name = await func.get_name(user_id, minecraft=True) or str(user_id)
        await client.send_message(
            entity=config.chats.chat,
            message=choice(phrase.state.kicked_rp).format(
                state=state_name, player=kick_name
            ),
            reply_to=config.chats.topics.rp,
        )
        await _check_and_update_tier(
            state, len(players), state.name.capitalize()
        )

    banned.append(user_id)
    await state.change("banned", banned)

    target_name = await func.get_name(user_id, minecraft=True) or str(user_id)
    return await event.reply(
        phrase.state.ban_enter_ok.format(player=target_name)
    )


@func.new_command([r"/г разрешить въезд(.*)"])
async def state_unban_enter(event: Message) -> Message:
    state_name = await states_helper.if_manager(event.sender_id)
    if not state_name:
        return await event.reply(phrase.state.not_a_author)

    arg = event.pattern_match.group(1).strip()
    try:
        user_id = await func.get_id(arg) if arg else None
    except Exception:
        user_id = None

    if user_id is None:
        msg_id = func.get_reply_message_id(event)
        if not msg_id:
            return await event.reply(phrase.state.unban_enter_no_player)
        user_id = await func.get_author_by_msgid(event.chat_id, msg_id)

    if user_id is None:
        return await event.reply(phrase.state.unban_enter_no_player)

    state = await states_helper.State(state_name)
    banned = list(state.banned)
    if user_id not in banned:
        return await event.reply(phrase.state.unban_enter_not_banned)

    banned.remove(user_id)
    await state.change("banned", banned)

    target_name = await func.get_name(user_id, minecraft=True) or str(user_id)
    return await event.reply(
        phrase.state.unban_enter_ok.format(player=target_name)
    )


@func.new_command([r"/г банлист$"])
async def state_ban_list(event: Message) -> Message:
    state_name = await states_helper.if_manager(event.sender_id)
    if not state_name:
        return await event.reply(phrase.state.not_a_author)

    state = await states_helper.State(state_name)
    banned = list(state.banned)
    if not banned:
        return await event.reply(phrase.state.ban_list_empty)

    names = await asyncio.gather(
        *[func.get_name(p, minecraft=True) for p in banned]
    )
    names = [n or str(p) for n, p in zip(names, banned, strict=False)]

    max_per_msg = 150
    header = phrase.state.ban_list_header.format(count=len(names))
    lines = [header]
    for n, name in enumerate(names[:max_per_msg], 1):
        lines.append(f"{n}. {name}")

    if len(names) > max_per_msg:
        lines.append(
            phrase.state.ban_list_more.format(count=len(names) - max_per_msg)
        )
    return await event.reply("\n".join(lines))
