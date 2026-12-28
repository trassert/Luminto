import asyncio
import contextlib
import hashlib
from html import escape
from math import ceil

from aiogram import Bot, F, Router, types
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)
from loguru import logger

from . import config
from .generator import PasswordGenerator
from .search import PasswordSearch
from .session import SessionManager
from .storage import UserStorage
from .throttle import AttemptLimiter


class PasswordStates(StatesGroup):
    """Состояния диалога с пользователем."""

    waiting_for_master = State()
    waiting_for_key = State()
    waiting_for_value = State()
    waiting_for_search = State()


class BotHandlers:
    """Регистрирует обработчики Telegram-бота."""

    def __init__(self, sessions: SessionManager, limiter: AttemptLimiter):
        self.sessions = sessions
        self.limiter = limiter
        self.router = Router()
        self._tasks: set[asyncio.Task] = set()
        self._search_queries: dict[str, str] = {}
        self._register()

    def _register(self):
        router = self.router
        router.message.register(self.cmd_start, Command("start"))
        router.message.register(self.cmd_login, Command("login"))
        router.message.register(self.cmd_cancel, Command("cancel"))
        router.message.register(self.cmd_help, Command("help"))
        router.message.register(self.cmd_genpass, Command("genpass"))
        router.message.register(self.btn_add, F.text == config.cfg.msg.btn_add)
        router.message.register(
            self.btn_list, F.text == config.cfg.msg.btn_list
        )
        router.message.register(
            self.btn_find, F.text == config.cfg.msg.btn_find
        )
        router.message.register(
            self.btn_menu, F.text == config.cfg.msg.btn_menu
        )
        router.message.register(
            self.process_key, PasswordStates.waiting_for_key, F.text
        )
        router.message.register(
            self.process_value, PasswordStates.waiting_for_value, F.text
        )
        router.message.register(
            self.process_master, PasswordStates.waiting_for_master, F.text
        )
        router.message.register(
            self.process_search, PasswordStates.waiting_for_search, F.text
        )
        router.callback_query.register(self.cb_add_start, F.data == "add_start")
        router.callback_query.register(
            self.cb_list_start, F.data == "list_start"
        )
        router.callback_query.register(
            self.cb_search_start, F.data == "search_start"
        )
        router.callback_query.register(self.cb_gen_save, F.data == "gen_save")
        router.callback_query.register(self.cb_key_back, F.data == "key_back")
        router.callback_query.register(self.cb_nav, F.data.startswith("nav:"))
        router.callback_query.register(self.cb_view, F.data.startswith("view:"))
        router.callback_query.register(
            self.cb_search_nav, F.data.startswith("snav:")
        )
        router.callback_query.register(
            self.cb_view, F.data.startswith("sview:")
        )
        router.callback_query.register(
            self.cb_del_confirm, F.data.startswith("del_confirm:")
        )
        router.callback_query.register(
            self.cb_del_confirm, F.data.startswith("sdel_confirm:")
        )
        router.callback_query.register(
            self.cb_del_exec, F.data.startswith("del_exec:")
        )
        router.callback_query.register(
            self.cb_close_password, F.data == "close_password"
        )
        router.callback_query.register(
            self.cb_back_menu, F.data == "back_to_menu"
        )

    def _reply_keyboard(self) -> ReplyKeyboardMarkup:
        msg = config.cfg.msg
        return ReplyKeyboardMarkup(
            keyboard=[
                [
                    KeyboardButton(text=msg.btn_add),
                    KeyboardButton(text=msg.btn_list),
                ],
                [
                    KeyboardButton(text=msg.btn_find),
                    KeyboardButton(text=msg.btn_menu),
                ],
            ],
            resize_keyboard=config.cfg.keyboard.resize,
            is_persistent=config.cfg.keyboard.persistent,
        )

    @staticmethod
    async def _safe_edit(
        message: types.Message,
        text: str,
        reply_markup: InlineKeyboardMarkup | None = None,
    ) -> bool:
        try:
            await message.edit_text(text, reply_markup=reply_markup)
        except TelegramAPIError:
            return False
        else:
            return True

    @staticmethod
    async def _safe_delete(message: types.Message):
        with contextlib.suppress(TelegramAPIError):
            await message.delete()

    @staticmethod
    def _message_id(result: object) -> int | None:
        if isinstance(result, dict):
            return result.get("message_id")
        return getattr(result, "message_id", None)

    @staticmethod
    async def _edit_by_id(
        bot: Bot,
        chat_id: int,
        message_id: int,
        text: str,
        reply_markup: InlineKeyboardMarkup | None = None,
    ) -> bool:
        try:
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=message_id,
                text=text,
                reply_markup=reply_markup,
            )
        except TelegramAPIError:
            return False
        else:
            return True

    @staticmethod
    def _key_token(key: str) -> str:
        length = config.cfg.bot.callback_token_length
        return hashlib.sha256(key.encode()).hexdigest()[:length]

    @staticmethod
    def _find_key(passwords: dict[str, str], token: str) -> str | None:
        return next(
            (
                key
                for key in PasswordSearch.sort_keys(list(passwords))
                if BotHandlers._key_token(key) == token
            ),
            None,
        )

    def _search_token(self, query: str) -> str:
        length = config.cfg.bot.callback_token_length
        token = hashlib.sha256(query.casefold().encode()).hexdigest()[:length]
        self._search_queries[token] = query
        return token

    @staticmethod
    def _paginate(
        keys: list[str],
        page: int,
        *,
        header: str,
        action: str,
        view_prefix: str,
        nav_prefix: str,
    ):
        limit = config.cfg.bot.max_passwords_per_page
        total_pages = max(1, ceil(len(keys) / limit))
        page = max(0, min(page, total_pages - 1))
        start = page * limit
        rows = [
            [
                InlineKeyboardButton(
                    text=config.cfg.msg.btn_key.format(key=key),
                    callback_data=(
                        f"{view_prefix}:{BotHandlers._key_token(key)}"
                    ),
                )
            ]
            for key in keys[start : start + limit]
        ]
        nav_buttons = []
        if page > 0:
            nav_buttons.append(
                InlineKeyboardButton(
                    text=config.cfg.msg.btn_prev,
                    callback_data=f"{nav_prefix}:{page - 1}",
                )
            )
        if page < total_pages - 1:
            nav_buttons.append(
                InlineKeyboardButton(
                    text=config.cfg.msg.btn_next,
                    callback_data=f"{nav_prefix}:{page + 1}",
                )
            )
        if nav_buttons:
            rows.append(nav_buttons)
        text = header.format(
            page=page + 1,
            total_pages=total_pages,
            action=action,
        )
        return text, rows, page

    def _build_list(self, keys: list[str], page: int):
        text, rows, page = self._paginate(
            PasswordSearch.sort_keys(keys),
            page,
            header=config.cfg.msg.list_header,
            action=config.cfg.msg.action_select,
            view_prefix="view",
            nav_prefix="nav",
        )
        return text, InlineKeyboardMarkup(inline_keyboard=rows), page

    def _build_search(self, matches: list[str], token: str, page: int):
        text, rows, page = self._paginate(
            matches,
            page,
            header=config.cfg.msg.search_header,
            action=config.cfg.msg.action_select,
            view_prefix="view",
            nav_prefix=f"snav:{token}",
        )
        return text, InlineKeyboardMarkup(inline_keyboard=rows), page

    def _schedule_delete(
        self,
        bot: Bot,
        chat_id: int,
        message_id: int,
        *,
        show_menu: bool = False,
    ):
        task = asyncio.create_task(
            self._delete_later(bot, chat_id, message_id, show_menu)
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _delete_later(
        self,
        bot: Bot,
        chat_id: int,
        message_id: int,
        show_menu: bool,
    ):
        await asyncio.sleep(config.cfg.bot.password_display_seconds)
        with contextlib.suppress(TelegramAPIError):
            await bot.delete_message(chat_id=chat_id, message_id=message_id)
        if show_menu:
            with contextlib.suppress(TelegramAPIError):
                await bot.send_message(
                    chat_id=chat_id,
                    text=config.cfg.msg.welcome,
                    reply_markup=self._reply_keyboard(),
                )

    async def _start_auth(
        self,
        target: types.Message | types.CallbackQuery,
        state: FSMContext,
        text: str | None = None,
    ):
        prompt = text or config.cfg.msg.auth_required
        await state.clear()
        if isinstance(target, types.CallbackQuery):
            if not await self._safe_edit(target.message, prompt):
                await target.bot.send_message(
                    target.message.chat.id,
                    prompt,
                    reply_markup=self._reply_keyboard(),
                )
            await target.answer()
        else:
            await target.answer(prompt, reply_markup=self._reply_keyboard())
        await state.set_state(PasswordStates.waiting_for_master)

    async def cmd_start(self, message: types.Message, state: FSMContext):
        if not self.sessions.is_active(message.from_user.id):
            await self._start_auth(message, state, config.cfg.msg.welcome_auth)
            return
        await state.clear()
        await message.answer(
            config.cfg.msg.welcome, reply_markup=self._reply_keyboard()
        )

    async def cmd_login(self, message: types.Message, state: FSMContext):
        await state.clear()
        await message.answer(
            config.cfg.msg.master_password_prompt,
            reply_markup=self._reply_keyboard(),
        )
        await state.set_state(PasswordStates.waiting_for_master)

    async def cmd_cancel(self, message: types.Message, state: FSMContext):
        await state.clear()
        await message.answer(config.cfg.msg.cancel_done)

    async def cmd_help(self, message: types.Message, state: FSMContext):
        await state.clear()
        await message.answer(
            config.cfg.msg.help.format(
                minutes=config.cfg.bot.session_timeout_minutes
            )
        )

    async def cmd_genpass(self, message: types.Message, state: FSMContext):
        await state.clear()
        args = message.text.split()[1:]
        if not args:
            await message.answer(config.cfg.msg.error_gen_usage)
            return
        try:
            length = int(args[0])
        except ValueError:
            await message.answer(config.cfg.msg.len_is_int)
            return
        use_special = False
        if len(args) > 1:
            flag = args[1].lower()
            if flag in config.cfg.generator.special_flags:
                use_special = True
            elif flag in config.cfg.generator.no_special_flags:
                use_special = False
            else:
                await message.answer(config.cfg.msg.error_gen_flag)
                return
        try:
            password = PasswordGenerator.generate(length, use_special)
        except ValueError:
            await message.answer(
                config.cfg.msg.error_gen_length.format(
                    max_length=config.cfg.generator.max_length
                )
            )
            return
        special = (
            config.cfg.msg.mark_yes if use_special else config.cfg.msg.mark_no
        )
        result = await message.answer(
            config.cfg.msg.generated_password.format(
                value=escape(password),
                length=length,
                special=special,
            )
        )
        self._schedule_delete(
            message.bot, message.chat.id, self._message_id(result)
        )

    async def _start_key_input(
        self,
        target: types.Message | types.CallbackQuery,
        state: FSMContext,
    ):
        if not self.sessions.is_active(target.from_user.id):
            await self._start_auth(target, state)
            return
        await state.clear()
        if isinstance(target, types.CallbackQuery):
            await self._safe_edit(target.message, config.cfg.msg.prompt_key)
            await target.answer()
        else:
            await target.answer(
                config.cfg.msg.prompt_key,
                reply_markup=self._reply_keyboard(),
            )
        await state.set_state(PasswordStates.waiting_for_key)

    async def _start_search_input(
        self,
        target: types.Message | types.CallbackQuery,
        state: FSMContext,
    ):
        if not self.sessions.is_active(target.from_user.id):
            await self._start_auth(target, state)
            return
        await state.clear()
        await state.update_data(
            search_query=None, search_results=[], search_page=0
        )
        if isinstance(target, types.CallbackQuery):
            await state.update_data(search_message_id=target.message.message_id)
            await self._safe_edit(target.message, config.cfg.msg.prompt_search)
            await target.answer()
        else:
            result = await target.answer(
                config.cfg.msg.prompt_search,
                reply_markup=self._reply_keyboard(),
            )
            await state.update_data(search_message_id=self._message_id(result))
        await state.set_state(PasswordStates.waiting_for_search)

    async def _show_list(
        self,
        target: types.Message | types.CallbackQuery,
        state: FSMContext,
    ):
        is_callback = isinstance(target, types.CallbackQuery)
        user_id = target.from_user.id
        master_pw = self.sessions.get_password(user_id)
        if not master_pw:
            await self._start_auth(target, state)
            return
        try:
            passwords = UserStorage(user_id).get_passwords(master_pw)
        except ValueError:
            self.sessions.end_session(user_id)
            await state.clear()
            if is_callback:
                await target.answer(
                    config.cfg.msg.error_decrypt, show_alert=True
                )
            else:
                await target.answer(config.cfg.msg.error_decrypt)
            return
        except Exception:
            logger.exception(config.cfg.log.exception)
            if is_callback:
                await target.answer(
                    config.cfg.msg.error_generic, show_alert=True
                )
            else:
                await target.answer(config.cfg.msg.error_generic)
            return
        keys = PasswordSearch.sort_keys(list(passwords))
        await state.clear()
        await state.update_data(keys=keys, page=0, pending_delete=None)
        if not keys:
            if is_callback:
                await state.update_data(
                    list_message_id=target.message.message_id
                )
                await self._safe_edit(
                    target.message, config.cfg.msg.password_list_empty
                )
                await target.answer()
            else:
                result = await target.answer(
                    config.cfg.msg.password_list_empty,
                    reply_markup=self._reply_keyboard(),
                )
                await state.update_data(
                    list_message_id=self._message_id(result)
                )
            return
        text, markup, page = self._build_list(keys, 0)
        await state.update_data(page=page)
        if is_callback:
            await state.update_data(list_message_id=target.message.message_id)
            await self._safe_edit(target.message, text, markup)
            await target.answer()
        else:
            result = await target.answer(text, reply_markup=markup)
            await state.update_data(list_message_id=self._message_id(result))

    async def btn_add(self, message: types.Message, state: FSMContext):
        await self._start_key_input(message, state)

    async def btn_list(self, message: types.Message, state: FSMContext):
        await self._show_list(message, state)

    async def btn_find(self, message: types.Message, state: FSMContext):
        await self._start_search_input(message, state)

    async def btn_menu(self, message: types.Message, state: FSMContext):
        await self.cmd_start(message, state)

    async def process_key(self, message: types.Message, state: FSMContext):
        if not self.sessions.is_active(message.from_user.id):
            await self._start_auth(message, state)
            return
        key = message.text.strip()
        if not key:
            await message.answer(
                config.cfg.msg.prompt_key_empty,
                reply_markup=self._reply_keyboard(),
            )
            return
        await state.update_data(temp_key=key)
        await message.answer(
            config.cfg.msg.prompt_value.format(key=escape(key)),
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text=config.cfg.msg.btn_generate,
                            callback_data="gen_save",
                        )
                    ],
                    [
                        InlineKeyboardButton(
                            text=config.cfg.msg.btn_back,
                            callback_data="key_back",
                        )
                    ],
                ]
            ),
        )
        await state.set_state(PasswordStates.waiting_for_value)

    async def process_value(self, message: types.Message, state: FSMContext):
        data = await state.get_data()
        key = data.get("temp_key")
        value = message.text.strip()
        if not key:
            await self._safe_delete(message)
            await state.clear()
            await message.answer(config.cfg.msg.error_generic)
            return
        if not value:
            await message.answer(
                config.cfg.msg.prompt_value_empty.format(key=escape(key)),
                reply_markup=InlineKeyboardMarkup(
                    inline_keyboard=[
                        [
                            InlineKeyboardButton(
                                text=config.cfg.msg.btn_back,
                                callback_data="key_back",
                            )
                        ]
                    ]
                ),
            )
            return
        await self._safe_delete(message)
        master_pw = self.sessions.get_password(message.from_user.id)
        if not master_pw:
            await self._start_auth(message, state)
            return
        storage = UserStorage(message.from_user.id)
        try:
            storage.add_password(key, value, master_pw)
        except Exception:
            logger.exception(config.cfg.log.exception)
            await state.clear()
            await message.answer(config.cfg.msg.error_generic)
            return
        await state.clear()
        await message.answer(
            config.cfg.msg.password_added.format(key=escape(key)),
            reply_markup=self._reply_keyboard(),
        )

    async def process_master(self, message: types.Message, state: FSMContext):
        master_pw = message.text.strip()
        user_id = message.from_user.id
        await self._safe_delete(message)
        if not master_pw:
            await message.answer(config.cfg.msg.master_password_empty)
            return
        blocked = self.limiter.blocked_minutes(user_id)
        if blocked:
            await message.answer(
                config.cfg.msg.login_blocked.format(minutes=blocked)
            )
            await state.clear()
            return
        storage = UserStorage(user_id)
        try:
            if storage.exists():
                storage.get_passwords(master_pw)
            else:
                storage.save_passwords({}, master_pw)
        except ValueError:
            self.limiter.record_failure(user_id)
            await message.answer(config.cfg.msg.error_decrypt)
            await state.clear()
            return
        except Exception:
            logger.exception(config.cfg.log.exception)
            await message.answer(config.cfg.msg.error_generic)
            await state.clear()
            return
        self.limiter.reset(user_id)
        self.sessions.start_session(user_id, master_pw)
        await message.answer(
            config.cfg.msg.session_started.format(
                minutes=self.sessions.timeout_minutes
            ),
            reply_markup=self._reply_keyboard(),
        )
        await state.clear()

    async def cb_add_start(
        self, callback: types.CallbackQuery, state: FSMContext
    ):
        await self._start_key_input(callback, state)

    async def cb_key_back(
        self, callback: types.CallbackQuery, state: FSMContext
    ):
        await state.clear()
        await self._safe_edit(callback.message, config.cfg.msg.prompt_key)
        await state.set_state(PasswordStates.waiting_for_key)
        await callback.answer()

    async def cb_search_start(
        self, callback: types.CallbackQuery, state: FSMContext
    ):
        await self._start_search_input(callback, state)

    async def process_search(self, message: types.Message, state: FSMContext):
        query = message.text.strip()
        if not query:
            await message.answer(config.cfg.msg.search_query_empty)
            return
        master_pw = self.sessions.get_password(message.from_user.id)
        if not master_pw:
            await self._start_auth(message, state)
            return
        try:
            passwords = UserStorage(message.from_user.id).get_passwords(
                master_pw
            )
        except ValueError:
            self.sessions.end_session(message.from_user.id)
            await state.clear()
            await message.answer(config.cfg.msg.error_decrypt)
            return
        except Exception:
            logger.exception(config.cfg.log.exception)
            await message.answer(config.cfg.msg.error_generic)
            return
        matches = PasswordSearch.find(list(passwords), query)
        data = await state.get_data()
        if not matches:
            await state.update_data(
                search_query=query, search_results=[], search_page=0
            )
            await self._safe_delete(message)
            list_id = data.get("search_message_id")
            shown = False
            if list_id:
                shown = await self._edit_by_id(
                    message.bot,
                    message.chat.id,
                    list_id,
                    config.cfg.msg.search_not_found,
                )
            if not shown:
                result = await message.answer(
                    config.cfg.msg.search_not_found,
                    reply_markup=self._reply_keyboard(),
                )
                await state.update_data(
                    search_message_id=self._message_id(result)
                )
            await state.set_state(PasswordStates.waiting_for_search)
            return
        await self._safe_delete(message)
        await state.update_data(
            search_query=query, search_results=matches, search_page=0
        )
        token = self._search_token(query)
        text, markup, page = self._build_search(matches, token, 0)
        await state.update_data(search_page=page)
        list_id = data.get("search_message_id")
        shown = False
        if list_id:
            shown = await self._edit_by_id(
                message.bot, message.chat.id, list_id, text, markup
            )
        if not shown:
            result = await message.answer(text, reply_markup=markup)
            await state.update_data(search_message_id=self._message_id(result))
        await state.set_state(None)

    async def cb_search_nav(
        self, callback: types.CallbackQuery, state: FSMContext
    ):
        if not self.sessions.is_active(callback.from_user.id):
            await self._start_auth(callback, state)
            return
        try:
            _, token, page_str = callback.data.split(":", 2)
            page = int(page_str)
        except ValueError:
            await callback.answer(
                config.cfg.msg.search_expired, show_alert=True
            )
            return
        query = self._search_queries.get(token)
        if not query:
            await callback.answer(
                config.cfg.msg.search_expired, show_alert=True
            )
            return
        master_pw = self.sessions.get_password(callback.from_user.id)
        if not master_pw:
            await self._start_auth(callback, state)
            return
        try:
            passwords = UserStorage(callback.from_user.id).get_passwords(
                master_pw
            )
        except ValueError:
            self.sessions.end_session(callback.from_user.id)
            await state.clear()
            await callback.answer(config.cfg.msg.error_decrypt, show_alert=True)
            return
        except Exception:
            logger.exception(config.cfg.log.exception)
            await callback.answer(config.cfg.msg.error_generic, show_alert=True)
            return
        matches = PasswordSearch.find(list(passwords), query)
        if not matches:
            await state.update_data(
                search_query=query,
                search_results=[],
                search_page=0,
                search_message_id=callback.message.message_id,
            )
            await self._safe_edit(
                callback.message, config.cfg.msg.search_not_found
            )
            await callback.answer()
            return
        text, markup, page = self._build_search(matches, token, page)
        await state.update_data(
            search_query=query,
            search_results=matches,
            search_page=page,
            search_message_id=callback.message.message_id,
        )
        await self._safe_edit(callback.message, text, markup)
        await callback.answer()

    async def cb_gen_save(
        self, callback: types.CallbackQuery, state: FSMContext
    ):
        master_pw = self.sessions.get_password(callback.from_user.id)
        data = await state.get_data()
        key = data.get("temp_key")
        if not master_pw:
            await self._start_auth(callback, state)
            return
        if not key:
            await callback.answer(config.cfg.msg.key_not_found, show_alert=True)
            return
        password = PasswordGenerator.generate()
        storage = UserStorage(callback.from_user.id)
        try:
            storage.add_password(key, password, master_pw)
        except Exception:
            logger.exception(config.cfg.log.exception)
            await callback.answer(config.cfg.msg.error_generic, show_alert=True)
            return
        await self._safe_edit(
            callback.message,
            config.cfg.msg.generated_saved.format(
                key=escape(key),
                value=escape(password),
                seconds=config.cfg.bot.password_display_seconds,
            ),
        )
        await callback.answer(config.cfg.msg.answer_saved)
        await state.clear()
        self._schedule_delete(
            callback.bot,
            callback.message.chat.id,
            callback.message.message_id,
            show_menu=True,
        )

    async def cb_list_start(
        self, callback: types.CallbackQuery, state: FSMContext
    ):
        await self._show_list(callback, state)

    async def cb_nav(self, callback: types.CallbackQuery, state: FSMContext):
        if not self.sessions.is_active(callback.from_user.id):
            await self._start_auth(callback, state)
            return
        try:
            page = int(callback.data.split(":", 1)[1])
        except ValueError:
            await callback.answer()
            return
        master_pw = self.sessions.get_password(callback.from_user.id)
        if not master_pw:
            await self._start_auth(callback, state)
            return
        try:
            passwords = UserStorage(callback.from_user.id).get_passwords(
                master_pw
            )
        except ValueError:
            self.sessions.end_session(callback.from_user.id)
            await state.clear()
            await callback.answer(config.cfg.msg.error_decrypt, show_alert=True)
            return
        except Exception:
            logger.exception(config.cfg.log.exception)
            await callback.answer(config.cfg.msg.error_generic, show_alert=True)
            return
        keys = PasswordSearch.sort_keys(list(passwords))
        if not keys:
            await self._safe_edit(
                callback.message, config.cfg.msg.password_list_empty
            )
            await callback.answer()
            return
        text, markup, page = self._build_list(keys, page)
        await state.update_data(
            keys=keys,
            page=page,
            pending_delete=None,
            list_message_id=callback.message.message_id,
        )
        await self._safe_edit(callback.message, text, markup)
        await callback.answer()

    async def cb_reveal(
        self,
        callback: types.CallbackQuery,
        state: FSMContext,
        token: str,
    ):
        master_pw = self.sessions.get_password(callback.from_user.id)
        if not master_pw:
            await self._start_auth(callback, state)
            return
        try:
            passwords = UserStorage(callback.from_user.id).get_passwords(
                master_pw
            )
        except ValueError:
            self.sessions.end_session(callback.from_user.id)
            await state.clear()
            await callback.answer(config.cfg.msg.error_decrypt, show_alert=True)
            return
        except Exception:
            logger.exception(config.cfg.log.exception)
            await callback.answer(config.cfg.msg.error_generic, show_alert=True)
            return
        key = self._find_key(passwords, token)
        if key is None:
            await callback.answer(config.cfg.msg.key_not_found, show_alert=True)
            return
        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text=config.cfg.msg.btn_delete,
                        callback_data=f"del_confirm:{token}",
                    )
                ],
                [
                    InlineKeyboardButton(
                        text=config.cfg.msg.btn_back,
                        callback_data="close_password",
                    )
                ],
            ]
        )
        message = await callback.message.answer(
            config.cfg.msg.password_revealed.format(
                key=escape(key), value=escape(passwords[key])
            ),
            reply_markup=keyboard,
        )
        self._schedule_delete(
            callback.bot, message.chat.id, self._message_id(message)
        )
        await callback.answer(config.cfg.msg.answer_shown)

    async def cb_view(self, callback: types.CallbackQuery, state: FSMContext):
        token = callback.data.split(":", 1)[1]
        await self.cb_reveal(callback, state, token)

    async def cb_close_password(
        self, callback: types.CallbackQuery, state: FSMContext
    ):
        await self._safe_delete(callback.message)
        await state.update_data(pending_delete=None)
        await callback.answer()

    async def cb_del_confirm(
        self, callback: types.CallbackQuery, state: FSMContext
    ):
        master_pw = self.sessions.get_password(callback.from_user.id)
        if not master_pw:
            await self._start_auth(callback, state)
            return
        token = callback.data.split(":", 1)[1]
        try:
            passwords = UserStorage(callback.from_user.id).get_passwords(
                master_pw
            )
        except ValueError:
            self.sessions.end_session(callback.from_user.id)
            await state.clear()
            await callback.answer(config.cfg.msg.error_decrypt, show_alert=True)
            return
        except Exception:
            logger.exception(config.cfg.log.exception)
            await callback.answer(config.cfg.msg.error_generic, show_alert=True)
            return
        key = self._find_key(passwords, token)
        if key is None:
            await callback.answer(config.cfg.msg.key_not_found, show_alert=True)
            return
        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text=config.cfg.msg.btn_delete_yes,
                        callback_data=f"del_exec:{token}",
                    ),
                    InlineKeyboardButton(
                        text=config.cfg.msg.btn_delete_no,
                        callback_data="close_password",
                    ),
                ]
            ]
        )
        await self._safe_edit(
            callback.message,
            config.cfg.msg.delete_confirm.format(key=escape(key)),
            keyboard,
        )
        await callback.answer()

    async def cb_del_exec(
        self, callback: types.CallbackQuery, state: FSMContext
    ):
        master_pw = self.sessions.get_password(callback.from_user.id)
        if not master_pw:
            await self._start_auth(callback, state)
            return
        token = callback.data.split(":", 1)[1]
        storage = UserStorage(callback.from_user.id)
        try:
            passwords = storage.get_passwords(master_pw)
        except ValueError:
            self.sessions.end_session(callback.from_user.id)
            await state.clear()
            await callback.answer(config.cfg.msg.error_decrypt, show_alert=True)
            return
        except Exception:
            logger.exception(config.cfg.log.exception)
            await callback.answer(config.cfg.msg.error_generic, show_alert=True)
            return
        key = self._find_key(passwords, token)
        if key is None:
            await callback.answer(config.cfg.msg.key_not_found, show_alert=True)
            return
        try:
            passwords.pop(key)
            storage.save_passwords(passwords, master_pw)
        except Exception:
            logger.exception(config.cfg.log.exception)
            await callback.answer(config.cfg.msg.error_generic, show_alert=True)
            return
        data = await state.get_data()
        keys = data.get("keys", [])
        if key in keys:
            keys.remove(key)
        matches = data.get("search_results", [])
        if key in matches:
            matches.remove(key)
        query = data.get("search_query")
        await state.update_data(
            keys=keys,
            search_results=matches,
            pending_delete=None,
            pending_delete_source=None,
        )
        chat_id = callback.message.chat.id
        await self._safe_delete(callback.message)
        search_id = data.get("search_message_id")
        if query is not None and search_id:
            if matches:
                search_token = self._search_token(query)
                text, markup, search_page = self._build_search(
                    matches, search_token, data.get("search_page", 0)
                )
                await state.update_data(search_page=search_page)
                await self._edit_by_id(
                    callback.bot, chat_id, search_id, text, markup
                )
            else:
                await state.update_data(search_page=0)
                await self._edit_by_id(
                    callback.bot,
                    chat_id,
                    search_id,
                    config.cfg.msg.search_not_found,
                )
        list_id = data.get("list_message_id")
        if list_id:
            if keys:
                text, markup, page = self._build_list(keys, data.get("page", 0))
                await state.update_data(page=page)
                await self._edit_by_id(
                    callback.bot, chat_id, list_id, text, markup
                )
            else:
                await state.update_data(page=0)
                await self._edit_by_id(
                    callback.bot,
                    chat_id,
                    list_id,
                    config.cfg.msg.password_list_empty,
                )
        await callback.answer(config.cfg.msg.answer_deleted)

    async def cb_back_menu(
        self, callback: types.CallbackQuery, state: FSMContext
    ):
        if not self.sessions.is_active(callback.from_user.id):
            await self._start_auth(callback, state)
            return
        await state.clear()
        await self._safe_edit(callback.message, config.cfg.msg.welcome)
        await callback.answer()
