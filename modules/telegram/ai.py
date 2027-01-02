import asyncio
import contextlib
from time import monotonic
from typing import TYPE_CHECKING

from loguru import logger
from telethon.errors.rpcerrorlist import MessageNotModifiedError

from .. import ai, config, floodwait, phrase
from . import func
from .client import client

if TYPE_CHECKING:
    from telethon.tl.custom import Message

logger.info(f"Загружен модуль {__name__}!")


async def _photo_source(event: Message) -> Message | None:
    if event.photo:
        return event
    if event.reply_to_msg_id:
        reply = await event.get_reply_message()
        if reply is not None and reply.photo:
            return reply
    return None


@func.new_command(
    [r"/ai(?:\s+([\s\S]*))?$", r"/ии(?:\s+([\s\S]*))?$"],
    min_role=1,
)
async def ai_handler(event: Message):
    if event.chat_id != config.chats.chat:
        return await event.reply(phrase.ai.not_in_chat)
    req = (event.pattern_match.group(1) or "").strip()
    if not req and not event.photo and not event.reply_to_msg_id:
        return await event.reply(phrase.ai.no_question)
    fw_request = floodwait.WaitAI.request(event.sender_id)
    if fw_request is False:
        return await event.reply(phrase.wait.ai)
    if fw_request:
        message = await event.reply(
            phrase.ai.wait_until.format(
                emoji=config.phrases.wait_emoji, seconds=fw_request
            )
        )
        await asyncio.sleep(fw_request)
        await message.edit(
            phrase.ai.wait.format(emoji=config.phrases.wait_emoji)
        )
    else:
        message = await event.reply(
            phrase.ai.wait.format(emoji=config.phrases.wait_emoji)
        )
    source = await _photo_source(event)
    if not req and source is None:
        return await message.edit(phrase.ai.no_question)
    photo = None
    if source is not None:
        file_info = getattr(source, "file", None)
        file_size = getattr(file_info, "size", None)
        if (
            isinstance(file_size, int)
            and file_size > config.cfg.Ai.PhotoMaxBytes
        ):
            return await message.edit(phrase.ai.photo_too_big)
        try:
            data = await source.download_media(file=bytes)
        except Exception as e:
            logger.error(f"Ошибка загрузки фото для ИИ: {e}")
            return await message.edit(phrase.ai.error)
        if not isinstance(data, bytes) or not data:
            logger.error("Не удалось скачать фото для ИИ")
            return await message.edit(phrase.ai.error)
        if len(data) > config.cfg.Ai.PhotoMaxBytes:
            return await message.edit(phrase.ai.photo_too_big)
        photo = data
    if not req:
        req = phrase.ai.photo_prompt
    try:
        user = await client.get_entity(event.sender_id)
        full_name = f"{user.first_name or ''} {user.last_name or ''}".strip()
    except Exception:
        full_name = "Неопознанный персонаж"
    max_len, edit_step, edit_interval = (
        config.cfg.Ai.TgMaxMessageLen,
        config.cfg.Ai.TgEditStep,
        config.cfg.Ai.TgEditInterval,
    )
    full_text = ""
    last_edit_len = 0
    last_edit_at = 0.0

    async def edit_msg(target, text):
        nonlocal last_edit_at
        delay = edit_interval - (monotonic() - last_edit_at)
        if delay > 0:
            await asyncio.sleep(delay)
        with contextlib.suppress(MessageNotModifiedError):
            await target.edit(text)
        last_edit_at = monotonic()

    try:
        async for chunk in ai.Ai.generate_response(full_name, req, photo):
            full_text += chunk
            if (
                len(full_text) - last_edit_len >= edit_step
                and monotonic() - last_edit_at >= edit_interval
            ):
                await edit_msg(message, full_text)
                last_edit_len = len(full_text)
            if len(full_text) > max_len:
                await edit_msg(message, full_text[:max_len])
                message = await event.reply(full_text[max_len:])
                full_text = full_text[max_len:]
                last_edit_len = 0
    except Exception as e:
        logger.error(f"Ошибка в ai_handler: {e}")
        return await edit_msg(message, phrase.ai.error)
    if not full_text:
        return await edit_msg(message, phrase.ai.empty)
    if len(full_text) > last_edit_len:
        await edit_msg(message, full_text)
    return None
