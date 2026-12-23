import asyncio
import shutil
from datetime import UTC, datetime, timedelta
from time import time

from aiogram import types
from loguru import logger
from telethon.tl.functions.messages import GetChatInviteImportersRequest
from telethon.tl.types import InputUserEmpty

from . import (
    config,
    db,
    formatter,
    nicks,
    pathes,
    phrase,
    shop,
    states_helper,
)
from .telegram.client import aio, client
from .telegram.states import _check_and_update_tier

logger.info(f"Загружен модуль {__name__}!")


async def update_shop():
    logger.info("Обновление магазина..")
    try:
        await shop.version(update=True)
        theme = await shop.update()
        if not theme:
            return

        await client.send_message(
            config.chats.chat,
            phrase.shop.arrived.format(
                emo=phrase.shop_quotes[theme]["emo"],
                theme=phrase.shop_quotes[theme]["translate"],
            ),
        )
        logger.info("Изменена тема магазина")
    except Exception:
        logger.exception("Ошибка при обновлении шопа")


async def rewards():
    logger.info("Начисление подарков за активность..")
    day_stat = await db.Statistic().get_all()
    for top in day_stat:
        tg_id = await nicks.get_byname(top[0])
        if tg_id is not None:
            await db.add_money(tg_id, config.cfg.ActiveGift)
            logger.info(f"Начислен подарок за активность {top[0]}")
            return await client.send_message(
                config.chats.chat,
                phrase.stat.gift.format(
                    user=top[0],
                    gift=formatter.value_to_str(
                        config.cfg.ActiveGift,
                        phrase.currency,
                    ),
                ),
            )
    return None


async def pay_state_taxes() -> None:
    from .telegram import func

    logger.info("Проверяем налоги государств..")
    states = await states_helper.get_all()

    for state_name in states:
        logger.info(f"Проверяем налоги государства {state_name}..")
        state = await states_helper.State(state_name)
        if state.tax <= 0:
            logger.info(f"Налог государства {state_name} отключён")
            continue
        try:
            last = datetime.strptime(state.tax_last_date, "%Y.%m.%d")
            if (datetime.now() - last).days < state.tax_period:
                continue
        except ValueError, AttributeError:
            pass
        ptx_result = await state.pay_tax()
        for kicked_player in ptx_result["kicked"]:
            await client.send_message(
                entity=config.chats.chat,
                message=phrase.state.tax_kicked.format(
                    player=await func.get_name(kicked_player, minecraft=True),
                    state=state_name.capitalize(),
                ),
                reply_to=config.chats.topics.rp,
            )
        await _check_and_update_tier(
            state,
            len(state.players),
            state.name.capitalize(),
        )


async def reject_stale_join_requests() -> None:
    """Отклоняет зависшие заявки в чат и уведомляет игроков."""
    logger.info("Проверяем зависшие заявки в чат..")
    try:
        result = await client(
            GetChatInviteImportersRequest(
                peer=config.chats.chat,
                offset_date=None,
                offset_user=InputUserEmpty(),
                limit=config.cfg.JoinRequestSyncLimit,
                requested=True,
            ),
        )
    except Exception as e:
        logger.warning(f"Не удалось получить заявки в чат: {e}")
        return
    now = time()
    for importer in result.importers:
        if importer.date is None:
            continue
        date = importer.date
        created = (
            date.replace(tzinfo=UTC) if date.tzinfo is None else date
        ).timestamp()
        if now - created < config.cfg.JoinRequestTimeout:
            continue
        if await nicks.get_byid(importer.user_id) is not None:
            continue
        try:
            await aio.decline_chat_join_request(
                chat_id=config.chats.chat,
                user_id=importer.user_id,
            )
        except Exception as e:
            logger.warning(
                f"Не удалось отклонить заявку {importer.user_id}: {e}"
            )
            continue
        try:
            await aio.send_message(
                importer.user_id,
                phrase.chataction.rejected,
                parse_mode="HTML",
                link_preview_options=types.LinkPreviewOptions(is_disabled=True),
            )
        except Exception as e:
            logger.warning(
                f"Не удалось уведомить {importer.user_id} об отклонении: {e}",
            )


async def remove_states() -> None:
    logger.info("Проверяем пустые государства..")
    states = await states_helper.get_all()
    today: datetime = datetime.now()
    for state in states:
        state_info = states[state]
        try:
            state_date = datetime.strptime(state_info["date"], "%Y.%m.%d")
        except KeyError, ValueError:
            continue
        if (len(state_info["players"]) == 0) and (
            today - state_date > timedelta(days=config.cfg.DaysToStatesRemove)
        ):
            await states_helper.remove(state)
            logger.warning(f"Государство {state} распалось")
            await client.send_message(
                entity=config.chats.chat,
                message=phrase.state.end.format(state),
                reply_to=config.chats.topics.rp,
            )


async def backup_db() -> None:
    """Создаёт бекап папки db, оставляет только 3 последних."""
    if not pathes.db.exists():
        logger.warning("Папка db не найдена, пропускаю бекап")
        return

    backup_root = pathes.backup_db
    backup_root.mkdir(parents=True, exist_ok=True)

    dest = backup_root / datetime.now().strftime("%Y-%m-%d")
    try:
        await asyncio.to_thread(
            shutil.copytree, pathes.db, dest, dirs_exist_ok=True
        )
        logger.info(f"Создан бекап DB: {dest}")
    except Exception:
        logger.exception("Ошибка при создании бекапа базы данных")
        return

    backups = sorted(
        [
            p
            for p in backup_root.iterdir()
            if p.is_dir()
            and len(p.name) == 10
            and p.name[4] == "-"
            and p.name[7] == "-"
        ],
        key=lambda p: p.name,
    )

    keep = max(1, config.cfg.BackupsToKeep)
    for old_backup in backups[:-keep]:
        try:
            await asyncio.to_thread(shutil.rmtree, old_backup)
            logger.info(f"Удалён старый бекап: {old_backup}")
        except Exception:
            logger.exception(f"Не удалось удалить старый бекап: {old_backup}")
