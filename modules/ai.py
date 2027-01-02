import asyncio
import base64
import json
from collections.abc import AsyncGenerator
from copy import deepcopy
from datetime import datetime
from io import BytesIO
from types import SimpleNamespace
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import httpx
from loguru import logger
from openai import APIConnectionError, AsyncOpenAI
from PIL import Image, ImageOps, UnidentifiedImageError

from . import config, files, mcwiki, pathes, phrase, web

logger.info(f"Загружен модуль {__name__}!")


class AI:
    def __init__(self):
        ai_cfg = config.cfg.Ai
        self.model = ai_cfg.Model
        self.max_history_tokens = ai_cfg.MaxHistoryTokens
        self.max_completion_tokens = ai_cfg.MaxCompletionTokens
        self.wiki_timeout = ai_cfg.WikiTimeout
        self.wiki_max_chars = ai_cfg.WikiMaxChars
        self.max_tool_steps = ai_cfg.MaxToolSteps
        self.tool_retries = ai_cfg.ToolRetries
        self.tool_retry_delay = ai_cfg.ToolRetryDelay
        self.image_tokens = ai_cfg.ImageTokens
        self.photo_max_side = ai_cfg.PhotoMaxSide
        self.photo_quality = ai_cfg.PhotoQuality
        self.photo_max_pixels = ai_cfg.PhotoMaxPixels
        self.photo_allowed_mimes = set(ai_cfg.PhotoAllowedMimes)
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
        self.tools_tokens = self._tokens(
            json.dumps(phrase.ai.tools, ensure_ascii=False)
        )
        self.history = None
        self.total_tokens = 0
        self.lock = asyncio.Lock()

    def _tokens(self, value):
        if not value:
            return 0
        text = (
            value
            if isinstance(value, str)
            else json.dumps(value, ensure_ascii=False)
        )
        return len(text) // self.cpt

    def _message_tokens(self, message):
        content = message.get("content")
        if isinstance(content, list):
            total = sum(
                self.image_tokens
                if isinstance(part, dict) and part.get("type") == "image_url"
                else self._tokens(
                    part.get("text", "") if isinstance(part, dict) else part
                )
                for part in content
            )
        else:
            total = self._tokens(content)
        if message.get("tool_calls"):
            total += self._tokens(message["tool_calls"])
        if message.get("role") == "tool":
            total += self._tokens(message.get("tool_call_id", ""))
        return total

    def _count_tokens(self, messages):
        return self.tools_tokens + sum(
            self._message_tokens(m) for m in messages
        )

    def _sanitize(self, messages):
        out = [{"role": "system", "content": self.system_prompt}]
        i = (
            1
            if messages
            and isinstance(messages[0], dict)
            and messages[0].get("role") == "system"
            else 0
        )
        while i < len(messages):
            m = messages[i]
            if not isinstance(m, dict):
                i += 1
                continue
            role = m.get("role")
            content = m.get("content")
            if role == "user":
                if isinstance(content, str) and content:
                    out.append({"role": "user", "content": content})
                i += 1
                continue
            if role == "assistant" and m.get("tool_calls"):
                calls = []
                for call in m.get("tool_calls") or []:
                    if not isinstance(call, dict):
                        continue
                    fid = call.get("id")
                    func = call.get("function")
                    if (
                        isinstance(fid, str)
                        and fid
                        and isinstance(func, dict)
                        and isinstance(func.get("name"), str)
                        and func.get("name")
                        and isinstance(func.get("arguments"), str)
                    ):
                        calls.append(
                            {
                                "id": fid,
                                "type": call.get("type") or "function",
                                "function": {
                                    "name": func["name"],
                                    "arguments": func["arguments"],
                                },
                            }
                        )
                j = i + 1
                tools = {}
                while (
                    j < len(messages)
                    and isinstance(messages[j], dict)
                    and messages[j].get("role") == "tool"
                ):
                    tid = messages[j].get("tool_call_id")
                    if tid and tid not in tools:
                        tools[tid] = {
                            "role": "tool",
                            "tool_call_id": tid,
                            "content": str(messages[j].get("content") or ""),
                        }
                    j += 1
                if calls and all(call["id"] in tools for call in calls):
                    msg = {"role": "assistant", "tool_calls": calls}
                    if isinstance(content, str) and content:
                        msg["content"] = content
                    out.append(msg)
                    out.extend(tools[call["id"]] for call in calls)
                    i = j
                    continue
                if isinstance(content, str) and content:
                    out.append({"role": "assistant", "content": content})
                i += 1
                continue
            if role == "assistant" and isinstance(content, str) and content:
                out.append({"role": "assistant", "content": content})
            i += 1
        return out

    def _history_groups(self, start):
        groups = []
        current = []
        for message in self.history[start:]:
            if message.get("role") == "user" and current:
                groups.append(current)
                current = []
            current.append(message)
        if current:
            groups.append(current)
        return groups

    def _trim_history(self, extra=0):
        start = (
            1 if self.history and self.history[0].get("role") == "system" else 0
        )
        groups = self._history_groups(start)
        while (
            self.total_tokens + extra > self.max_history_tokens
            and len(groups) > 1
        ):
            removed = groups.pop(0)
            del self.history[start : start + len(removed)]
            self.total_tokens -= sum(self._message_tokens(m) for m in removed)
        if self.total_tokens + extra > self.max_history_tokens:
            logger.warning("История превышает лимит токенов.")

    def _append_history(self, messages, extra=0):
        self.history.extend(messages)
        self.total_tokens += sum(self._message_tokens(m) for m in messages)
        self._trim_history(extra)

    def add_to_history(self, role, content):
        is_assistant = role == "assistant"
        text = content if is_assistant else f"({role}: {content})"
        self._append_history(
            [
                {
                    "role": "assistant" if is_assistant else "user",
                    "content": text,
                }
            ]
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
        h = self._sanitize(data if isinstance(data, list) else [])
        self.total_tokens = self._count_tokens(h)
        return h

    async def _save(self):
        clean = self._sanitize(self.history)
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
        attempts = self.tool_retries + 1
        for attempt in range(attempts):
            try:
                return await self._dispatch_tool(call)
            except (
                httpx.TransportError,
                TimeoutError,
                APIConnectionError,
            ) as e:
                if attempt + 1 >= attempts:
                    logger.warning(
                        f"Ошибка инструмента {call.function.name}: {e}"
                    )
                    break
                logger.warning(f"Повтор инструмента {call.function.name}: {e}")
                await asyncio.sleep(self.tool_retry_delay * (attempt + 1))
            except Exception as e:
                logger.warning(f"Ошибка инструмента {call.function.name}: {e}")
                break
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

    def _prepare_image(self, data: bytes) -> tuple[bytes, str] | None:
        try:
            with Image.open(BytesIO(data)) as img:
                if img.width * img.height > self.photo_max_pixels:
                    return None
                mime = Image.MIME.get(img.format or "")
                orientation = img.getexif().get(274, 1)
                if (
                    mime in self.photo_allowed_mimes
                    and max(img.size) <= self.photo_max_side
                    and orientation in (None, 1)
                    and not getattr(img, "is_animated", False)
                ):
                    return data, mime
                img = ImageOps.exif_transpose(img)
                img.thumbnail((self.photo_max_side, self.photo_max_side))
                if img.mode in {"RGBA", "LA", "P"}:
                    rgba = img.convert("RGBA")
                    background = Image.new("RGB", rgba.size, "white")
                    background.paste(rgba, mask=rgba.getchannel("A"))
                    img = background
                else:
                    img = img.convert("RGB")
                out = BytesIO()
                img.save(out, format="JPEG", quality=self.photo_quality)
                return out.getvalue(), "image/jpeg"
        except (
            OSError,
            ValueError,
            UnidentifiedImageError,
            Image.DecompressionBombError,
            MemoryError,
        ):
            return None

    def _build_messages(self, image=None, mime=None):
        messages = [dict(m) for m in self.history]
        if image:
            encoded = base64.b64encode(image).decode("ascii")
            for message in reversed(messages):
                if message.get("role") == "user":
                    message["content"] = [
                        {"type": "text", "text": message.get("content", "")},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:{mime};base64,{encoded}"
                            },
                        },
                    ]
                    break
        return messages

    async def generate_response(
        self,
        user,
        prompt,
        image: bytes | None = None,
    ) -> AsyncGenerator[str]:
        async with self.lock:
            async for chunk in self._generate(user, prompt, image):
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

    async def _generate(
        self,
        user,
        prompt,
        image: bytes | None = None,
    ) -> AsyncGenerator[str]:
        self.history = self.history or await self._load()
        snapshot = deepcopy(self.history)
        snapshot_tokens = self.total_tokens
        self.add_to_history(user, prompt)
        answer = ""
        ok = False
        try:
            photo = None
            mime = None
            if image:
                prepared = await asyncio.to_thread(self._prepare_image, image)
                if prepared is None:
                    logger.warning("Некорректное изображение.")
                    raise ValueError
                photo, mime = prepared
                self._trim_history(self.image_tokens)
            image_extra = self.image_tokens if photo else 0
            for step in range(self.max_tool_steps + 1):
                tool_choice = "auto" if step < self.max_tool_steps else "none"
                messages = self._build_messages(photo, mime)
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
                        yield delta.content
                    for call in delta.tool_calls or []:
                        self._merge_tool_call(tool_calls, call)
                if not tool_calls:
                    answer = content
                    break
                if tool_choice == "none":
                    logger.warning("Превышен лимит вызовов инструментов.")
                    logger.warning(
                        "Модель вернула вызов инструмента при tool_choice=none."
                    )
                    answer = content
                    break
                ordered = [tool_calls[i] for i in sorted(tool_calls)]
                assistant = {"role": "assistant", "tool_calls": ordered}
                if content:
                    assistant["content"] = content
                step_messages = [assistant]
                for call in ordered:
                    fn = SimpleNamespace(
                        name=call["function"]["name"],
                        arguments=call["function"]["arguments"],
                    )
                    step_messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call["id"],
                            "content": await self._call_tool(
                                SimpleNamespace(id=call["id"], function=fn)
                            ),
                        }
                    )
                self._append_history(step_messages, image_extra)
            else:
                logger.warning("Превышен лимит вызовов инструментов.")
            ok = True
            if not answer:
                logger.warning("Пустой ответ модели.")
        finally:
            if ok and answer:
                self.add_to_history("assistant", answer)
                try:
                    await self._save()
                except Exception as e:
                    logger.error(f"Ошибка сохранения истории: {e}")
            else:
                self.history = snapshot
                self.total_tokens = snapshot_tokens


Ai = AI()
