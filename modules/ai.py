import asyncio
import json
from collections.abc import AsyncGenerator
from datetime import datetime
from types import SimpleNamespace
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import httpx
from loguru import logger
from openai import AsyncOpenAI

from . import config, files, mcwiki, pathes, phrase, web

logger.info(f"Загружен модуль {__name__}!")
VALID_ROLES = {"system", "user", "assistant"}


class AI:
    def __init__(self):
        ai_cfg = config.cfg.Ai
        self.model = ai_cfg.Model
        self.max_history_tokens = ai_cfg.MaxHistoryTokens
        self.max_completion_tokens = ai_cfg.MaxCompletionTokens
        self.wiki_timeout = ai_cfg.WikiTimeout
        self.wiki_max_chars = ai_cfg.WikiMaxChars
        self.max_tool_steps = ai_cfg.MaxToolSteps
        self.cpt = ai_cfg.CharsPerToken
        self.wiki_base = ai_cfg.WikiBaseUrl
        self.wiki_llms_url = ai_cfg.WikiLlmsUrl
        proxy_str = (
            config.tokens.ai.proxy.proxy_str
            if config.tokens.ai.proxy.enabled
            else None
        )
        self.client = AsyncOpenAI(
            api_key=config.tokens.ai.token,
            base_url=config.tokens.ai.url,
            timeout=60.0,
            http_client=httpx.AsyncClient(proxy=proxy_str, timeout=60.0)
            if proxy_str
            else None,
        )
        self.wiki_client = httpx.AsyncClient(timeout=self.wiki_timeout)
        self.mcwiki = mcwiki.McWiki(
            self.wiki_client,
            ai_cfg.McWikiBaseUrl,
            ai_cfg.McWikiMaxChars,
            ai_cfg.McWikiSearchLimit,
        )
        self.timezone = ZoneInfo(ai_cfg.Timezone)
        self.time_format = ai_cfg.TimeFormat
        self.web = web.SafeWeb(ai_cfg)
        self.history_file = pathes.ai
        self.system_prompt = phrase.ai.prompt
        self.history = None
        self.total_tokens = 0
        self.lock = asyncio.Lock()

    def _tokens(self, s):
        return len(s) // self.cpt if s else 0

    def add_to_history(self, role, content):
        is_assistant = role == "assistant"
        text = content if is_assistant else f"({role}: {content})"
        self.history.append(
            {
                "role": "assistant" if is_assistant else "user",
                "content": text,
            }
        )
        self.total_tokens += self._tokens(text)
        start = 1 if self.history[0].get("role") == "system" else 0
        while (
            self.total_tokens > self.max_history_tokens
            and len(self.history) > start + 1
        ):
            removed = self.history.pop(start)
            self.total_tokens -= self._tokens(removed.get("content", ""))
        if self.total_tokens > self.max_history_tokens:
            logger.warning(
                "История слишком большая. Очищаю до системного промпта."
            )
            self.history = self.history[:start]
            self.total_tokens = sum(
                self._tokens(m.get("content", "")) for m in self.history
            )

    async def _load(self):
        try:
            data = (
                await files.load_json_async(self.history_file)
                if self.history_file.exists()
                else []
            )
        except Exception as e:
            logger.error(f"Ошибка загрузки истории: {e}. Создаю новую.")
            data = []
        h = [
            {"role": m["role"], "content": m["content"]}
            for m in (data if isinstance(data, list) else [])
            if isinstance(m, dict)
            and m.get("role") in VALID_ROLES
            and m.get("content")
        ]
        if h and h[0]["role"] == "system":
            h[0]["content"] = self.system_prompt
        else:
            h.insert(0, {"role": "system", "content": self.system_prompt})

        self.total_tokens = sum(self._tokens(m.get("content", "")) for m in h)
        return h

    async def _save(self):
        clean = [
            m
            for m in self.history
            if m.get("role") in VALID_ROLES and m.get("content")
        ]
        await files.save_json_async(self.history_file, clean)

    async def close(self):
        await self.wiki_client.aclose()
        await self.web.client.aclose()
        await self.client.close()

    @staticmethod
    def _port(parsed) -> int:
        return parsed.port or (443 if parsed.scheme == "https" else 80)

    def _is_wiki_url(self, url: str) -> bool:
        try:
            target = urlparse(url)
            base = urlparse(self.wiki_base)
            if target.username or target.password:
                return False
            return (
                target.scheme in {"http", "https"}
                and target.scheme == base.scheme
                and (target.hostname or "").lower()
                == (base.hostname or "").lower()
                and self._port(target) == self._port(base)
            )
        except ValueError:
            return False

    async def _wiki_get(self, url: str) -> str:
        response = await self.wiki_client.get(url)
        response.raise_for_status()
        text = response.text
        if len(text) > self.wiki_max_chars:
            return (
                text[: self.wiki_max_chars].rstrip()
                + "\n\n[…страница обрезана]"
            )
        return text

    def current_time(self) -> str:
        """Возвращает текущие дату и время в часовом поясе из конфига."""
        return datetime.now(self.timezone).strftime(self.time_format)

    @staticmethod
    def _arg(call, key: str) -> str:
        try:
            data = json.loads(call.function.arguments or "{}")
        except json.JSONDecodeError, TypeError, AttributeError:
            return ""
        if not isinstance(data, dict):
            return ""
        value = data.get(key, "")
        return "" if value is None else str(value)

    async def _call_tool(self, call) -> str:
        try:
            return await self._dispatch_tool(call)
        except Exception as e:
            logger.warning(f"Ошибка инструмента {call.function.name}: {e}")
            return "Инструмент не смог выполнить запрос."

    async def _dispatch_tool(self, call) -> str:
        name = call.function.name
        if name == "get_wiki_index":
            return await self._wiki_get(self.wiki_llms_url)
        if name == "read_wiki_page":
            url = self._arg(call, "url")
            if not self._is_wiki_url(url):
                return "Можно читать только страницы этой вики."
            return await self._wiki_get(url)
        if name == "search_mcwiki":
            query = self._arg(call, "query").strip()
            if not query:
                return "Укажите поисковый запрос."
            return await self.mcwiki.search(query)
        if name == "read_mcwiki":
            title = self._arg(call, "title").strip()
            if not title:
                return "Укажите название статьи."
            return await self.mcwiki.read(title)
        if name == "get_current_time":
            return self.current_time()
        if name == "web_search":
            query = self._arg(call, "query").strip()
            if not query:
                return "Укажите поисковый запрос."
            return await self.web.search(query)
        if name == "web_read":
            url = self._arg(call, "url").strip()
            if not url:
                return "Укажите ссылку."
            return await self.web.read(url)
        return f"Неизвестный инструмент: {name}"

    async def _chat(
        self,
        messages: list,
        stream: bool = False,
        tool_choice: str = "auto",
    ):
        return await self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=1,
            top_p=1,
            max_completion_tokens=self.max_completion_tokens,
            tools=phrase.ai.tools,
            tool_choice=tool_choice,
            stream=stream,
        )

    async def generate_response(self, user, prompt) -> AsyncGenerator[str]:
        async with self.lock:
            async for chunk in self._generate(user, prompt):
                yield chunk

    @staticmethod
    def _merge_tool_call(tool_calls: dict, delta) -> None:
        index = getattr(delta, "index", 0) or 0
        slot = tool_calls.setdefault(
            index,
            {
                "id": "",
                "type": "function",
                "function": {"name": "", "arguments": ""},
            },
        )
        if delta.id:
            slot["id"] = delta.id
        func = getattr(delta, "function", None)
        if func:
            if func.name:
                slot["function"]["name"] += func.name
            if func.arguments:
                slot["function"]["arguments"] += func.arguments

    async def _generate(self, user, prompt) -> AsyncGenerator[str]:
        self.history = self.history or await self._load()
        self.add_to_history(user, prompt)
        snapshot = [m.copy() for m in self.history]
        full = ""
        ok = False
        try:
            messages = list(self.history)
            for step in range(self.max_tool_steps + 1):
                tool_choice = "auto" if step < self.max_tool_steps else "none"
                stream = await self._chat(
                    messages, stream=True, tool_choice=tool_choice
                )
                content = ""
                tool_calls: dict = {}
                async for chunk in stream:
                    if not chunk.choices:
                        continue
                    delta = chunk.choices[0].delta
                    if delta.content:
                        content += delta.content
                        full += delta.content
                        yield delta.content
                    for call in delta.tool_calls or []:
                        self._merge_tool_call(tool_calls, call)
                if not tool_calls or tool_choice == "none":
                    if tool_calls:
                        logger.warning(
                            "Модель вернула вызов инструмента при tool_choice=none."
                        )
                    break
                ordered = [tool_calls[i] for i in sorted(tool_calls)]
                assistant = {"role": "assistant", "tool_calls": ordered}
                if content:
                    assistant["content"] = content
                messages.append(assistant)
                for call in ordered:
                    fn = SimpleNamespace(
                        name=call["function"]["name"],
                        arguments=call["function"]["arguments"],
                    )
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call["id"],
                            "content": await self._call_tool(
                                SimpleNamespace(id=call["id"], function=fn)
                            ),
                        }
                    )
            else:
                logger.warning("Превышен лимит вызовов инструментов.")
            ok = True
            if not full:
                logger.warning("Пустой ответ модели.")
        finally:
            if ok and full:
                self.add_to_history("assistant", full)
                try:
                    await self._save()
                except Exception as e:
                    logger.error(f"Ошибка сохранения истории: {e}")
            else:
                self.history = snapshot
                self.total_tokens = sum(
                    self._tokens(m.get("content", "")) for m in self.history
                )


Ai = AI()
