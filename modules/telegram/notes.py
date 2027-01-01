from typing import TYPE_CHECKING

from loguru import logger

from .. import config, notes, phrase, roles
from . import func
from .client import client

if TYPE_CHECKING:
    from telethon.tl.custom import Message
logger.info(f"Загружен модуль {__name__}!")


async def _photo_source(event: Message) -> Message | None:
    if event.photo:
        return event
    if not event.reply_to_msg_id:
        return None
    reply = await event.get_reply_message()
    if reply is not None and reply.photo:
        return reply
    return None


async def _create_note(
    event: Message,
    name: str,
    text: str,
    source: Message | None,
):
    if notes.exists(name):
        return await event.reply(phrase.notes.already_added)
    photo = None
    ext = config.cfg.Notes.PhotoExt
    if source is not None:
        try:
            downloaded = await source.download_media(file=bytes)
            if not isinstance(downloaded, bytes):
                logger.error("Не удалось скачать картинку заметки")
                return await event.reply(phrase.notes.error)
            photo = downloaded
            if source.file and source.file.ext:
                ext = source.file.ext
        except Exception as e:
            logger.error(f"Ошибка загрузки картинки заметки: {e}")
            return await event.reply(phrase.notes.error)
    try:
        created = await notes.create(event.sender_id, name, text, photo, ext)
    except Exception as e:
        logger.error(f"Ошибка сохранения заметки {name}: {e}")
        return await event.reply(phrase.notes.error)
    if created:
        return await event.reply(phrase.notes.new.format(name))
    return await event.reply(phrase.notes.already_added)


@func.new_command(
    [r"\+note (.+)\n([\s\S]+)", r"\+нот (.+)\n([\s\S]+)"],
    min_role=1,
)
async def add_note(event: Message):
    name = event.pattern_match.group(1).strip()
    text = event.text.split("\n", maxsplit=1)[1]
    return await _create_note(event, name, text, await _photo_source(event))


@func.new_command([r"\+note (.+)$", r"\+нот (.+)$"], min_role=1)
async def add_note_notext(event: Message):
    name = event.pattern_match.group(1).strip()
    source = await _photo_source(event)
    if source is None:
        return await event.reply(phrase.notes.notext)
    return await _create_note(event, name, "", source)


@func.new_command([r"\+нот\n([\s\S]+)", r"\+note\n([\s\S]+)"], min_role=1)
async def add_note_noname(event: Message):
    return await event.reply(phrase.notes.noname)


@func.new_command(r"\.(.+)")
async def get_note(event: Message):
    note_data = await notes.get(event.pattern_match.group(1).strip().lower())
    if note_data is None:
        return None
    note_text = note_data["text"]
    reply_to = event.id
    if event.reply_to_msg_id:
        reply_message: Message = await event.get_reply_message()
        if reply_message is None:
            return None
        reply_to = reply_message.id
    photo_path = notes.get_photo_path(note_data)
    if photo_path is None:
        return await client.send_message(
            event.chat_id,
            note_text,
            reply_to=reply_to,
            link_preview=False,
        )
    if not note_text:
        return await client.send_file(
            event.chat_id,
            photo_path,
            reply_to=reply_to,
        )
    if len(note_text) <= config.cfg.Notes.CaptionLimit:
        return await client.send_file(
            event.chat_id,
            photo_path,
            caption=note_text,
            reply_to=reply_to,
        )
    sent = await client.send_file(
        event.chat_id,
        photo_path,
        reply_to=reply_to,
    )
    return await client.send_message(
        event.chat_id,
        note_text,
        reply_to=sent.id,
        link_preview=False,
    )


def _numbered(names: list[str]) -> str:
    return "\n".join(f"{n}. {name}" for n, name in enumerate(names, 1))


@func.new_command([r"/notes$", r"/ноты$"])
async def get_all_notes(event: Message):
    allnotes = notes.get_all()
    if not allnotes:
        return await event.reply(phrase.notes.empty)
    return await event.reply(phrase.notes.alltext.format(_numbered(allnotes)))


@func.new_command([r"/моиноты$", r"/mynotes$"], min_role=1)
async def get_my_notes(event: Message):
    info = await notes.get_by_author(event.sender_id)
    if not info:
        return await event.reply(phrase.notes.my_notes_empty)
    return await event.reply(phrase.notes.my_notes.format(_numbered(info)))


@func.new_command(
    [r"\-нот (.+)$", r"\-note (.+)$", r"\-text (.+)$"],
    min_role=1,
)
async def del_note(event: Message):
    name = event.pattern_match.group(1).strip()
    note_data = await notes.get(name)
    if note_data is None:
        return await event.reply(phrase.notes.not_found)
    if (
        event.sender_id != note_data["author"]
        and await roles.get_user_role(event.sender_id) < roles.ADMIN
    ):
        return await event.reply(phrase.notes.not_author)
    if not await notes.remove(name):
        return await event.reply(phrase.notes.not_found)
    return await event.reply(phrase.notes.deleted)


@func.new_command([r"\-text$", r"\-нот$", r"\-note$"], min_role=1)
async def del_note_notext(event: Message):
    return await event.reply(phrase.notes.noname)
