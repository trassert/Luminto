from pathlib import Path
from typing import TypedDict

from loguru import logger

from . import config, files, pathes

logger.info(f"Загружен модуль {__name__}")

pathes.notes.mkdir(exist_ok=True, parents=True)
pathes.notes_pic.mkdir(exist_ok=True, parents=True)


class Note(TypedDict):
    author: int
    text: str
    photo: str | None


def _clean_name(name: str) -> str | None:
    clean = name.strip().lower()
    if not clean or "/" in clean or "\\" in clean or clean in {".", ".."}:
        return None
    return clean


def _get_file_path(name: str) -> Path | None:
    clean = _clean_name(name)
    if clean is None:
        return None
    return pathes.notes / f"{clean}.json"


def _photo_ext(ext: str) -> str:
    clean = ext.strip().lower().lstrip(".")
    if not clean or not clean.isalnum():
        return config.cfg.Notes.PhotoExt
    return clean


def exists(name: str) -> bool:
    """Проверить, существует ли заметка."""
    file_path = _get_file_path(name)
    return file_path is not None and file_path.exists()


async def get(name: str) -> Note | None:
    """Получить заметку по имени."""
    file_path = _get_file_path(name)
    if file_path is None or not file_path.exists():
        return None

    try:
        data = await files.load_json_async(file_path)
        return Note(
            author=data["author"],
            text=data["text"],
            photo=data.get("photo"),
        )
    except (KeyError, ValueError) as e:
        logger.error(f"Ошибка чтения заметки {name}: {e}")
        return None


async def create(
    author_id: int,
    name: str,
    text: str,
    photo: bytes | None = None,
    ext: str = "",
) -> bool:
    """Создать новую заметку с указанным автором."""
    file_path = _get_file_path(name)
    if file_path is None or file_path.exists():
        return False

    clean = _clean_name(name)
    photo_name = None
    photo_path = None
    if photo is not None:
        photo_name = f"{clean}.{_photo_ext(ext)}"
        photo_path = pathes.notes_pic / photo_name
        await files.save_bytes_async(photo_path, photo)

    note_data: Note = {
        "author": author_id,
        "text": text,
        "photo": photo_name,
    }
    try:
        await files.save_json_async(file_path, note_data, indent=True)
    except Exception:
        if photo_path is not None:
            await files.remove_file_async(photo_path)
        raise
    return True


def get_photo_path(note: Note) -> Path | None:
    """Вернуть путь к фото заметки, если оно есть."""
    filename = note.get("photo")
    if (
        not isinstance(filename, str)
        or not filename
        or "/" in filename
        or "\\" in filename
        or filename in {".", ".."}
    ):
        return None
    path = pathes.notes_pic / filename
    return path if path.is_file() else None


async def remove(name: str) -> bool:
    """Удалить заметку по имени."""
    file_path = _get_file_path(name)
    if file_path is None:
        return False
    note = await get(name)
    if not await files.remove_file_async(file_path):
        return False
    photo_path = get_photo_path(note) if note else None
    if photo_path is not None:
        await files.remove_file_async(photo_path)
    return True


def get_all() -> list[str]:
    """Получить список всех имён заметок."""
    if not pathes.notes.exists():
        return []
    return [
        f.stem
        for f in pathes.notes.iterdir()
        if f.is_file() and f.suffix == ".json"
    ]


async def get_by_author(author_id: int) -> list[tuple[str, str]]:
    """Получить все заметки конкретного автора."""
    if not pathes.notes.exists():
        return []

    result = []
    all_notes = get_all()
    for name in all_notes:
        note = await get(name)
        if note and note["author"] == author_id:
            result.append(name)
    return result
