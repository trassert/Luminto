import contextlib
import re
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from loguru import logger

from .. import phrase, roles
from . import func
from .client import client

if TYPE_CHECKING:
    from telethon.tl.custom import Message

logger.info(f"Загружен модуль {__name__}!")

_UNITS = {
    "ч": 3600,
    "h": 3600,
    "д": 86400,
    "d": 86400,
    "н": 604800,
    "w": 604800,
    "г": 31536000,
    "y": 31536000,
}
_LABELS = {
    "ч": "ч",
    "h": "ч",
    "д": "д",
    "d": "д",
    "н": "н",
    "w": "н",
    "г": "г",
    "y": "г",
}
_DURATION_RE = re.compile(r"(\d+)\s*([чднг]|h|d|w|y)", re.IGNORECASE)
_MD_SPECIAL = re.compile(r"[*_~`\[\]()]")
_MAX_REASON = 3000


def _parse_duration(token: str) -> tuple[int, str] | None:
    match = _DURATION_RE.fullmatch(token)
    if not match:
        return None
    return int(match.group(1)), match.group(2).lower()


def _clean_reason(raw: str) -> str:
    """Нормализует и обезвреживает причину для отправки в markdown."""
    reason = " ".join(raw.split())
    return _MD_SPECIAL.sub("", reason)[:_MAX_REASON]


async def _resolve(
    event: Message, allow_duration: bool
) -> tuple[int | None, tuple[int, str] | None, str, str | None]:
    """Возвращает цель, срок, причину и код ошибки (None, если всё ок)."""
    line = event.pattern_match.group(1).strip()
    reason = _clean_reason(event.text.partition("\n")[2])
    duration = None
    user_id = None

    if allow_duration and line:
        with contextlib.suppress(Exception):
            user_id = await func.get_id(line)

    if user_id is None:
        if allow_duration:
            kept = []
            for token in line.split():
                parsed = _parse_duration(token)
                if parsed and duration is None:
                    duration = parsed
                    continue
                kept.append(token)
            target = " ".join(kept).strip() or None
        else:
            target = line or None

        if target:
            try:
                user_id = await func.get_id(target)
            except Exception:
                return None, duration, reason, "notfound"
        else:
            reply_id = func.get_reply_message_id(event)
            if reply_id:
                user_id = await func.get_author_by_msgid(
                    event.chat_id, reply_id
                )
            if user_id is None:
                return None, duration, reason, "no_target"

    return user_id, duration, reason, None


async def _check_target(
    event: Message, user_id: int, check_admin: bool = True
) -> str | None:
    """Проверяет цель и возвращает текст ошибки или None."""
    if user_id == event.sender_id:
        return phrase.moderation.self_action
    me = await client.get_me()
    if me is not None and user_id == me.id:
        return phrase.moderation.bot_self
    try:
        perms = await client.get_permissions(event.chat_id, user_id)
    except Exception:
        return phrase.moderation.not_in_chat
    if perms.is_banned:
        return phrase.moderation.already_banned
    if perms.has_left:
        return phrase.moderation.not_in_chat
    if check_admin and perms.is_admin:
        return phrase.moderation.not_admin
    return None


def _until(duration: tuple[int, str]) -> datetime:
    return datetime.now() + timedelta(seconds=_UNITS[duration[1]] * duration[0])


async def _confirm(
    event: Message,
    key: str,
    user_id: int,
    reason: str = "",
    duration: tuple[int, str] | None = None,
) -> Message | None:
    """Отправляет подтверждение действия с причиной, если она указана."""
    text = phrase.moderation[key].format(
        user=await func.get_name(user_id),
        duration=(f"{duration[0]}{_LABELS[duration[1]]}" if duration else ""),
    )
    if reason:
        text += f"\n{phrase.moderation.reason.format(reason=reason)}"
    try:
        return await event.reply(text)
    except Exception:
        logger.warning(f"Не удалось отправить подтверждение {key}")
        return None


@func.new_command(
    [
        r"/кик(?:@\w+)?(.*)",
        r"/кикнуть(?:@\w+)?(.*)",
        r"/kick(?:@\w+)?(.*)",
    ],
    min_role=roles.MODER,
)
async def kick(event: Message) -> Message | None:
    """Исключает пользователя из чата (обратный вход разрешён)."""
    user_id, _, reason, error = await _resolve(event, allow_duration=False)
    if error == "notfound":
        return await event.reply(phrase.moderation.notfound)
    if error == "no_target":
        return await event.reply(phrase.moderation.no_target)
    if error_text := await _check_target(event, user_id):
        return await event.reply(error_text)
    try:
        msg = await client.kick_participant(event.chat_id, user_id)
        with contextlib.suppress(Exception):
            if msg:
                await msg.delete()
    except Exception:
        logger.warning(f"Ошибка кика {user_id}")
        return await event.reply(phrase.moderation.error)
    return await _confirm(event, "kicked", user_id, reason)


@func.new_command(
    [
        r"/мут(?:@\w+)?(.*)",
        r"/mute(?:@\w+)?(.*)",
    ],
    min_role=roles.MODER,
)
async def mute(event: Message) -> Message | None:
    """Запрещает пользователю писать и отправлять сообщения на время."""
    user_id, duration, reason, error = await _resolve(
        event, allow_duration=True
    )
    if error == "notfound":
        return await event.reply(phrase.moderation.notfound)
    if error == "no_target":
        return await event.reply(phrase.moderation.no_target)
    if duration is None or duration[0] < 1:
        return await event.reply(phrase.moderation.no_duration)
    if error_text := await _check_target(event, user_id):
        return await event.reply(error_text)
    try:
        await client.edit_permissions(
            event.chat_id,
            user_id,
            _until(duration),
            send_messages=False,
            send_media=False,
            send_stickers=False,
            send_gifs=False,
            send_games=False,
            send_inline=False,
            embed_link_previews=False,
            send_polls=False,
            change_info=False,
            invite_users=False,
            pin_messages=False,
        )
    except Exception:
        logger.warning(f"Ошибка мута {user_id}")
        return await event.reply(phrase.moderation.error)
    return await _confirm(event, "muted", user_id, reason, duration)


@func.new_command(
    [
        r"/бан(?:@\w+)?(.*)",
        r"/ban(?:@\w+)?(.*)",
    ],
    min_role=roles.MODER,
)
async def ban(event: Message) -> Message | None:
    """Удаляет пользователя из чата с запретом входа на время."""
    user_id, duration, reason, error = await _resolve(
        event, allow_duration=True
    )
    if error == "notfound":
        return await event.reply(phrase.moderation.notfound)
    if error == "no_target":
        return await event.reply(phrase.moderation.no_target)
    if duration is None or duration[0] < 1:
        return await event.reply(phrase.moderation.no_duration)
    if error_text := await _check_target(event, user_id):
        return await event.reply(error_text)
    try:
        await client.edit_permissions(
            event.chat_id,
            user_id,
            _until(duration),
            view_messages=False,
        )
    except Exception:
        logger.warning(f"Ошибка бана {user_id}")
        return await event.reply(phrase.moderation.error)
    return await _confirm(event, "banned", user_id, reason, duration)


@func.new_command(
    [
        r"/размут(?:@\w+)?(.*)",
        r"/unmute(?:@\w+)?(.*)",
    ],
    min_role=roles.MODER,
)
async def unmute(event: Message) -> Message | None:
    """Снимает мут с пользователя."""
    user_id, _, _, error = await _resolve(event, allow_duration=False)
    if error == "notfound":
        return await event.reply(phrase.moderation.notfound)
    if error == "no_target":
        return await event.reply(phrase.moderation.no_target)
    if error_text := await _check_target(event, user_id, check_admin=False):
        return await event.reply(error_text)
    try:
        await client.edit_permissions(event.chat_id, user_id)
    except Exception:
        logger.warning(f"Ошибка размута {user_id}")
        return await event.reply(phrase.moderation.error)
    return await _confirm(event, "unmuted", user_id)


@func.new_command(
    [
        r"/разбан(?:@\w+)?(.*)",
        r"/unban(?:@\w+)?(.*)",
    ],
    min_role=roles.MODER,
)
async def unban(event: Message) -> Message | None:
    """Снимает бан с пользователя."""
    user_id, _, _, error = await _resolve(event, allow_duration=False)
    if error == "notfound":
        return await event.reply(phrase.moderation.notfound)
    if error == "no_target":
        return await event.reply(phrase.moderation.no_target)
    if error_text := await _check_target(event, user_id, check_admin=False):
        return await event.reply(error_text)
    try:
        await client.edit_permissions(event.chat_id, user_id)
    except Exception:
        logger.warning(f"Ошибка разбана {user_id}")
        return await event.reply(phrase.moderation.error)
    return await _confirm(event, "unbanned", user_id)
