from collections import defaultdict
from datetime import datetime, timedelta
from random import choice, randint
from time import time

import asyncmy
from loguru import logger

from . import config, files, formatter, nicks, pathes

logger.info(f"Загружен модуль {__name__}!")


async def get_money(id: int) -> int:
    """Получение баланса с защитой от чтения во время записи."""
    data = await files.load_json_or(pathes.money, {})
    return data.get(str(id), 0)


async def get_all_money():
    """Получить все деньги"""
    data = await files.load_json_or(pathes.money, {})
    return sum(data.values())


async def add_money(id: int, count: int):
    """
    Атомарное изменение баланса.
    """
    id_str = str(id)

    def _updater(data: dict) -> int:
        old = data.get(id_str, 0)
        new_val = max(old + count, 0)
        data[id_str] = new_val
        return new_val

    new_val = await files.update_json_async(pathes.money, _updater, indent=True)
    logger.info(f"Изменён баланс {id} -> {new_val}")
    return new_val


async def try_deduct_money(id: int, count: int) -> bool:
    """
    Атомарно проверяет и списывает сумму.
    Возвращает True, если баланса хватило, иначе False.
    """
    id_str = str(id)

    def _updater(data: dict) -> bool:
        old = data.get(id_str, 0)
        if old < count:
            return False
        data[id_str] = old - count
        return True

    success = await files.update_json_async(pathes.money, _updater, indent=True)
    if success:
        logger.info(f"Списан баланс {id} на {count}")
    return success


async def transfer_money(sender: int, recipient: int, amount: int) -> bool:
    """
    Атомарно переводит сумму между двумя счетами.
    Возвращает True, если на счёте отправителя хватило средств.
    """
    sender_str, recipient_str = str(sender), str(recipient)

    def _updater(data: dict) -> bool:
        sender_balance = data.get(sender_str, 0)
        if sender_balance < amount:
            return False
        data[sender_str] = sender_balance - amount
        data[recipient_str] = data.get(recipient_str, 0) + amount
        return True

    success = await files.update_json_async(pathes.money, _updater, indent=True)
    if success:
        logger.info(f"Перевод {amount}: {sender} -> {recipient}")
    return success


async def try_deduct_many(
    ids: list[int], count: int
) -> tuple[list[int], list[int]]:
    if not ids:
        return [], []

    def _updater(data: dict) -> tuple[list[int], list[int]]:
        paid, failed = [], []
        for user_id in ids:
            key = str(user_id)
            balance = data.get(key, 0)
            if balance < count:
                failed.append(user_id)
            else:
                data[key] = balance - count
                paid.append(user_id)
        return paid, failed

    return await files.update_json_async(pathes.money, _updater, indent=True)


async def check_and_update_withdraw_limit(
    id: int,
    amount: int,
) -> tuple[bool, int]:
    """
    Атомарная проверка и обновление day-limit.
    """
    id_str = str(id)
    today = datetime.now().date().isoformat()
    limit = config.cfg.WithdrawDailyLimit

    def _updater(data: dict) -> tuple[bool, int]:
        record = data.get(id_str)
        already_withdrawn = 0
        if isinstance(record, dict) and record.get("date") == today:
            already_withdrawn = record.get("withdrawn", 0)
        remaining = limit - already_withdrawn
        if amount > remaining:
            return False, remaining
        data[id_str] = {
            "date": today,
            "withdrawn": already_withdrawn + amount,
        }
        return True, remaining - amount

    return await files.update_json_async(pathes.wdraw, _updater, indent=True)


async def rollback_withdraw_limit(id: int, amount: int):
    """Откатывает лимит назад."""
    id_str = str(id)

    def _updater(data: dict) -> None:
        record = data.get(id_str)
        if isinstance(record, dict):
            current = record.get("withdrawn", 0)
            record["withdrawn"] = max(0, current - amount)

    await files.update_json_async(pathes.wdraw, _updater, indent=True)


async def ready_to_mine(id: str) -> bool:
    id = str(id)
    data = await files.load_json_async(pathes.mine)
    now = int(time())
    last = data.get(id, 0)
    if now - last > config.cfg.MineWait:
        data[id] = now
        await files.save_json_async(pathes.mine, data, indent=True)
        return True
    return False


class Statistic:
    def __init__(self, days=1, nick=None):
        self.days = days
        self.nick = nick

    async def get(self, nick, all_days=False, data=False):
        filepath = pathes.stats / f"{nick}.json"
        try:
            stats = await files.load_json_async(filepath)
        except FileNotFoundError:
            stats = {datetime.now().strftime("%Y.%m.%d"): 0}
            await files.save_json_async(filepath, stats, sort_keys=True)
            return 0
        if all_days or self.days <= 0:
            return stats if data else sum(stats.values())
        start_date = datetime.now() - timedelta(days=self.days)
        filtered = {
            date: value
            for date, value in stats.items()
            if datetime.strptime(date, "%Y.%m.%d") >= start_date
        }
        return filtered if data else sum(filtered.values())

    async def get_summary(self, nick: str) -> tuple[int, int, int, int]:
        filepath = pathes.stats / f"{nick}.json"
        try:
            stats = await files.load_json_async(filepath)
        except FileNotFoundError:
            stats = {datetime.now().strftime("%Y.%m.%d"): 0}
            await files.save_json_async(filepath, stats, sort_keys=True)
            return 0, 0, 0, 0
        now = datetime.now()
        day = week = month = 0
        for date_str, value in stats.items():
            date = datetime.strptime(date_str, "%Y.%m.%d")
            if date >= now - timedelta(days=1):
                day += value
            if date >= now - timedelta(days=7):
                week += value
            if date >= now - timedelta(days=30):
                month += value
        return day, week, month, sum(stats.values())

    async def get_all(self, all_days=False):
        data = {}
        if not pathes.stats.exists():
            return []
        for file in pathes.stats.iterdir():
            if file.suffix != ".json":
                continue
            nick = file.stem
            try:
                nick_stat = await self.get(nick, all_days=all_days)
            except Exception:
                logger.warning(
                    f"Ошибка при получении статистики для игрока {nick}",
                )
                continue
            else:
                if nick_stat > 0:
                    data[nick] = nick_stat
        return sorted(data.items(), key=lambda item: item[1], reverse=True)

    async def add(self, nick: str | None = None, date=None):
        """
        Добавляет единицу статистики для игрока.
        Args:
            nick: Имя игрока. Если не указан, используется self.nick
            date: Дата в формате YYYY.MM.DD (опционально)
        """
        target_nick = nick or self.nick
        if not target_nick:
            msg = "Nickname must be provided either as argument or via __init__"
            raise ValueError(msg)
        if not formatter.is_valid_mc_nick(target_nick):
            msg = f"Invalid nickname: {target_nick}"
            raise ValueError(msg)
        now = date or datetime.now().strftime("%Y.%m.%d")
        filepath = pathes.stats / f"{target_nick}.json"

        def _updater(stats: dict) -> None:
            stats[now] = stats.get(now, 0) + 1

        await files.update_json_async(filepath, _updater, sort_keys=True)

    async def get_inactive(self):
        """Возвращает активных игроков по возрастанию активности за период."""
        if not pathes.stats.exists():
            return []
        data = {}
        for file in pathes.stats.iterdir():
            if file.suffix != ".json":
                continue
            try:
                total = await self.get(file.stem, all_days=True)
                if total <= 0:
                    continue
                data[file.stem] = await self.get(file.stem)
            except Exception:
                logger.warning(
                    f"Ошибка при получении статистики для игрока {file.stem}",
                )
        return sorted(data.items(), key=lambda item: (item[1], item[0].lower()))

    async def get_raw(self) -> dict[str, int]:
        totals = defaultdict(int)
        if not pathes.stats.exists():
            return {}
        for json_file in pathes.stats.iterdir():
            if json_file.suffix != ".json":
                continue
            try:
                data = await files.load_json_async(json_file)
                for date, count in data.items():
                    totals[date] += count
            except Exception:
                logger.error(f"Ошибка при чтении файла - {json_file.name}")
        if self.days <= 0:
            return dict(sorted(totals.items()))
        start_date = datetime.now() - timedelta(days=self.days)
        return {
            date: value
            for date, value in totals.items()
            if datetime.strptime(date, "%Y.%m.%d") >= start_date
        }


class Mysql:
    def __init__(
        self,
        host: str,
        user: str,
        password: str,
        db: str,
        table_name: str,
        port: int = 3306,
        minsize: int = 1,
        maxsize: int = 10,
    ):
        self.host = host
        self.user = user
        self.password = password
        self.db = db
        self.port = port
        self.minsize = minsize
        self.maxsize = maxsize
        self.pool = None
        self.table_name = table_name

    async def initialize(self):
        self.pool = await asyncmy.create_pool(
            host=self.host,
            port=self.port,
            user=self.user,
            password=self.password,
            db=self.db,
            minsize=self.minsize,
            maxsize=self.maxsize,
        )

    async def get_by_id(self, id: int) -> dict[str, int]:
        async with self.pool.acquire() as conn, conn.cursor() as cur:
            await cur.execute(
                f"SELECT wins_casino, lose_moneys_in_casino FROM {self.table_name} WHERE id = %s",
                (id,),
            )
            result = await cur.fetchone()
            if result:
                return {
                    "wins_casino": result[0],
                    "lose_moneys_in_casino": result[1],
                }
            return {"wins_casino": 0, "lose_moneys_in_casino": 0}

    async def get_all(self) -> dict[int, dict[str, int]]:
        async with self.pool.acquire() as conn, conn.cursor() as cur:
            await cur.execute(
                f"SELECT id, wins_casino, lose_moneys_in_casino FROM {self.table_name}",
            )
            results = await cur.fetchall()
            return {
                row[0]: {"wins_casino": row[1], "lose_moneys_in_casino": row[2]}
                for row in results
            }

    async def add_win(self, id: int):
        async with self.pool.acquire() as conn, conn.cursor() as cur:
            await cur.execute(
                f"INSERT INTO {self.table_name} (id, wins_casino, lose_moneys_in_casino) "
                f"VALUES (%s, 1, 0) ON DUPLICATE KEY UPDATE wins_casino = wins_casino + 1",
                (id,),
            )
            await conn.commit()

    async def add_lose_money(self, id: int, amount: int = 1):
        async with self.pool.acquire() as conn, conn.cursor() as cur:
            await cur.execute(
                f"INSERT INTO {self.table_name} (id, wins_casino, lose_moneys_in_casino) "
                f"VALUES (%s, 0, %s) ON DUPLICATE KEY UPDATE lose_moneys_in_casino = lose_moneys_in_casino + %s",
                (id, amount, amount),
            )
            await conn.commit()


Users = Mysql(
    host=config.tokens.mysql_users.host,
    user=config.tokens.mysql_users.user,
    password=config.tokens.mysql_users.password,
    db=config.tokens.mysql_users.database,
    table_name=config.tokens.mysql_users.table,
)


class CitiesGame:
    def __init__(self):
        self.data_file = pathes.cities
        self.data = self._load_data()
        self._valid_cities = {
            c.strip().lower()
            for c in pathes.chk_city.read_text(encoding="utf8").splitlines()
            if c.strip()
        }
        self._cities_list = list(self._valid_cities)

    def _default_data(self) -> dict:
        return {
            "current_game": {
                "players": [],
                "current_player_id": 0,
                "last_city": None,
                "cities": [],
            },
            "statistics": {},
            "status": False,
            "start_players": 0,
            "id": 0,
        }

    def _load_data(self) -> dict:
        defaults = self._default_data()
        if not self.data_file.exists():
            return defaults

        try:
            loaded = files.load_json_sync(self.data_file)
        except Exception as e:
            self.logger(f"Битый файл: {e}")
            return defaults

        if not isinstance(loaded, dict):
            return defaults

        for key, val in defaults.items():
            if key not in loaded:
                loaded[key] = val

        cg = loaded.get("current_game")
        if not isinstance(cg, dict):
            loaded["current_game"] = defaults["current_game"]
        else:
            for key, val in defaults["current_game"].items():
                cg.setdefault(key, val)
            if not isinstance(cg.get("players"), list):
                cg["players"] = []
            if not isinstance(cg.get("cities"), list):
                cg["cities"] = []

        if not isinstance(loaded.get("statistics"), dict):
            loaded["statistics"] = {}

        return loaded

    def logger(self, msg: str):
        logger.info(f"[Города] {msg}")

    def _save_data(self):
        files.save_json_sync(self.data_file, self.data, indent=True)

    def get_players(self) -> list[int]:
        return self.data["current_game"]["players"]

    def add_player(self, player_id: int):
        players = self.get_players()
        if player_id not in players:
            players.append(player_id)
            self.data["start_players"] = self.data.get("start_players", 0) + 1
            self._save_data()

    def rem_player(self, player_id: int):
        players = self.get_players()
        if player_id not in players:
            return self.who_answer()
        self.next_answer()
        players.remove(player_id)
        self._save_data()
        if len(players) < 2:
            return None
        return self.who_answer()

    def who_answer(self) -> int | None:
        players = self.get_players()
        return (
            self.data["current_game"]["current_player_id"] if players else None
        )

    def next_answer(self):
        players = self.get_players()
        if not players:
            return
        current_id = self.data["current_game"]["current_player_id"]
        if current_id not in players:
            self.data["current_game"]["current_player_id"] = players[0]
        else:
            idx = players.index(current_id)
            self.data["current_game"]["current_player_id"] = players[
                (idx + 1) % len(players)
            ]
        self.logger(
            f"Очередь игрока {self.data['current_game']['current_player_id']} отвечать",
        )
        self._save_data()

    def get_all_stat(self) -> dict[int, int]:
        return dict(
            sorted(
                ((int(k), v) for k, v in self.data["statistics"].items()),
                key=lambda item: item[1],
                reverse=True,
            ),
        )

    def end_game(self):
        old_id = self.data.get("id", 0)
        self.data = self._default_data()
        self.data["id"] = old_id + 1
        self.logger("Экземпляр Города закончен.")
        self._save_data()

    def start_game(self):
        city = choice(self._cities_list)
        self.data["id"] = self.data.get("id", 0) + 1
        self.data["status"] = True
        self.data["current_game"]["last_city"] = city
        self.data["current_game"]["current_player_id"] = choice(
            self.get_players(),
        )
        self.logger(f"Запущена игра Города. Начинается с города {city}")
        self.logger(f"Игроки: {self.get_players()}")
        self.logger(
            f"Отвечает: {self.data['current_game']['current_player_id']}",
        )
        self._save_data()
        return self.data

    def answer(self, id: int, city: str):
        city = city.strip().lower()
        players = self.get_players()
        if not self.data["status"] or len(players) < 2:
            self.logger(f"{id} ответил, но игра не активна")
            return 3

        if id not in players:
            self.logger(f"{id} не в списке игроков")
            return 3
        if id != self.data["current_game"]["current_player_id"]:
            self.logger(f"{id} сейчас не должен отвечать")
            return 2
        if city not in self._valid_cities:
            self.logger(f"{id} ответил неизвестным городом")
            return 1

        last_city = self.data["current_game"]["last_city"]
        if not last_city or city[0] != formatter.city_last_letter(last_city):
            self.logger(
                f"{id} ответил городом с разными буквами "
                f"({city[0]} != {last_city[-1] if last_city else '?'})",
            )
            return 4

        if city in self.data["current_game"]["cities"]:
            self.logger(f"{id} ответил городом, который был")
            return 5

        self.data["current_game"]["last_city"] = city
        self.data["statistics"][str(id)] = (
            self.data["statistics"].get(str(id), 0) + 1
        )
        self.data["current_game"]["cities"].append(city)
        self.next_answer()
        self._save_data()
        return 0

    def get_last_city(self) -> str | None:
        return self.data["current_game"]["last_city"]

    def get_game_status(self):
        return self.data["status"]

    def get_count_players(self):
        return self.data.get("start_players", 0)

    def get_id(self):
        return self.data.get("id", 0)


async def mailing_get():
    users = (await nicks.get_all()).values()
    data = await files.load_json_or(pathes.mailing, {})
    unsub_set = set(data.get("unsub", []))
    return [x for x in users if x not in unsub_set]


async def _set_subscription(id: int, subscribe: bool) -> bool:
    if not isinstance(id, int):
        msg = f"Int expected, got {type(id).__name__}"
        raise TypeError(msg)

    def _updater(data: dict) -> bool:
        unsub = data.setdefault("unsub", [])
        if subscribe == (id not in unsub):
            return False
        unsub.remove(id) if subscribe else unsub.append(id)
        return True

    return await files.update_json_async(pathes.mailing, _updater)


async def mailing_addsub(id: int) -> bool:
    return await _set_subscription(id, subscribe=True)


async def mailing_rmsub(id: int) -> bool:
    return await _set_subscription(id, subscribe=False)


async def add_votes(player: str, count: int = 1) -> None:
    player = str(player)

    def _updater(data: dict) -> None:
        data[player] = data.get(player, 0) + count

    await files.update_json_async(pathes.votes, _updater)


async def is_vote_new(source: str, player: str, timestamp: str) -> bool:
    key = f"{source}:{player}:{timestamp}"

    def _updater(data: dict) -> bool:
        if key in data:
            return False
        data[key] = int(time())
        return True

    return await files.update_json_async(pathes.vote_seen, _updater)


_crocomap_cache: dict | None = None


async def _crocomap() -> dict:
    global _crocomap_cache
    if _crocomap_cache is None:
        _crocomap_cache = await files.load_json_or(pathes.crocomap, {})
    return _crocomap_cache


async def get_crocodile_word() -> str:
    words = await _crocomap()
    return choice(list(words))


async def get_crocodile_hint(word: str) -> str | None:
    hints = (await _crocomap()).get(word)
    return choice(hints) if hints else None


async def add_pending_hint(
    user_id: int | str,
    hint_string: str,
    word: str,
) -> int:
    def _updater(data: dict) -> int:
        pending_id = max((int(k) for k in data), default=0) + 1
        data[str(pending_id)] = {
            "user": str(user_id),
            "hint": str(hint_string),
            "word": str(word),
        }
        return pending_id

    return await files.update_json_async(
        pathes.pending_hints, _updater, indent=True
    )


async def remove_pending_hint(id: int | str):
    def _updater(data: dict) -> bool | None:
        if str(id) not in data:
            return None
        del data[str(id)]
        return True

    return await files.update_json_async(
        pathes.pending_hints, _updater, indent=True
    )


async def get_latest_pending_hint() -> dict:
    data = await files.load_json_or(pathes.pending_hints, {})
    if not data:
        return {}
    hint_id = max(data, key=int)
    hint = data.get(hint_id, {})
    hint["id"] = hint_id
    return hint


async def get_hint_byid(id: str | int) -> dict | None:
    data = await files.load_json_or(pathes.pending_hints, {})
    return data.get(str(id))


async def append_hint(word: str, hint: str):
    global _crocomap_cache

    def _updater(data: dict) -> None:
        word_hints = data.get(word, [])
        if hint not in word_hints:
            word_hints.append(hint)
        data[word] = word_hints

    await files.update_json_async(pathes.crocomap, _updater, indent=True)
    _crocomap_cache = None


async def add_mine_top(id: int | str, count: int):
    id = str(id)

    def _updater(data: dict) -> None:
        data[id] = data.get(id, 0) + int(count)

    await files.update_json_async(pathes.mine_stat, _updater, indent=True)


async def get_mine_top() -> list[tuple[str, int]]:
    data = await files.load_json_or(pathes.mine_stat, {})
    return sorted(data.items(), key=lambda x: -x[1])


class CrocodileGame:
    def __init__(self):
        self.data_file = pathes.crocodile
        self.data = self._load_data()

    def _load_data(self):
        try:
            return files.load_json_sync(self.data_file)
        except FileNotFoundError, ValueError:
            return {"bets": {}, "current_game": {}}

    async def _save_data(self, data):
        await files.save_json_async(self.data_file, data)

    def get_current(self):
        """Возвращает текущее состояние игры или 0, если игры нет."""
        return self.data.get("current_game", 0)

    async def set_current(self, value):
        """Устанавливает текущее состояние игры и сохраняет файл."""
        self.data["current_game"] = value
        await self._save_data(self.data)

    async def is_running(self) -> bool:
        return self.get_current() != 0

    async def start_game(self, word: str):
        """Запускает игру с указанным словом."""
        payload = {
            "hints": [],
            "word": str(word),
            "unsec": "".join("_" if x.isalpha() else x for x in str(word)),
        }
        await self.set_current(payload)
        return payload

    async def stop_game(self):
        """Останавливает текущую игру, возвращая слово и очищая состояние."""
        current = self.get_current()
        word = None
        if isinstance(current, dict):
            word = current.get("word")
        await self.set_current(0)
        await self.clear_bets()
        return word

    def get_bets(self) -> dict:
        return dict(self.data.get("bets", {}))

    async def set_bets(self, bets: dict):
        self.data["bets"] = dict(bets)
        await self._save_data(self.data)

    async def clear_bets(self):
        self.data["bets"] = {}
        await self._save_data(self.data)

    async def add_hint(self, user_id: int) -> bool:
        """Добавляет пользователя в список запросивших подсказку. Возвращает False если уже просил."""
        current = self.get_current()
        if not current or not isinstance(current, dict):
            return False
        hints = current.get("hints", [])
        if user_id in hints:
            return False
        hints.append(user_id)
        current["hints"] = hints
        await self.set_current(current)
        return True

    async def reveal_on_guess(self, guess: str):
        """Обновляет маску (`unsec`) по частичному отгадыванию.
        Возвращает tuple (changed: bool, new_mask: str, finished_full_mask: bool).
        finished_full_mask=True означает, что маска совпала с словом (до исправления).
        """
        current = self.get_current()
        if not current or not isinstance(current, dict):
            return False, None, False
        word = current.get("word", "")
        mask = list(current.get("unsec", ""))
        changed = False
        for i, (w_char, g_char) in enumerate(zip(word, guess, strict=False)):
            if w_char == g_char and mask[i] == "_":
                mask[i] = w_char
                changed = True
        new_mask_str = "".join(mask)
        finished = False
        if new_mask_str == word:
            if len(mask) > 0:
                mask[randint(0, len(mask) - 1)] = "_"
            new_mask_str = "".join(mask)
            finished = True
        current["unsec"] = new_mask_str
        await self.set_current(current)
        return changed, new_mask_str, finished

    async def guess_word(self, user_id: int, guess: str):
        """Пытается угадать слово полностью. Возвращает словарь с результатом.
        {"win": bool, "word": str, "bets": dict}
        """
        current = self.get_current()
        if not current or not isinstance(current, dict):
            return {"win": False}
        word = current.get("word")
        if str(guess).strip().lower() == str(word).strip().lower():
            bets = self.get_bets()
            await self.set_current(0)
            await self.clear_bets()
            return {"win": True, "word": word, "bets": bets}
        return {"win": False}

    def get_last_hint(self):
        """Возвращает значение последней подсказки (обычно int) или 0."""
        return self.data.get("crocodile_last_hint", 0)

    async def set_last_hint(self, value):
        self.data["crocodile_last_hint"] = value
        await self._save_data(self.data)

    async def clear_last_hint(self):
        if "crocodile_last_hint" in self.data:
            del self.data["crocodile_last_hint"]
            await self._save_data(self.data)
