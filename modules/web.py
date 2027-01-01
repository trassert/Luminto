import asyncio
import base64
import ipaddress
import socket
from html.parser import HTMLParser
from urllib.parse import urlencode, urlparse
from xml.etree import ElementTree

import httpx


class _PageParser(HTMLParser):
    """Извлекает читаемый текст из HTML без скриптов и стилей."""

    _SKIP = {"script", "style", "noscript", "svg", "head"}
    _BREAK = {
        "p",
        "div",
        "br",
        "li",
        "tr",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "section",
        "article",
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._skip = 0
        self._parts = []

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self._skip += 1
        elif tag in self._BREAK:
            self._parts.append(" ")

    def handle_endtag(self, tag):
        if tag in self._SKIP:
            self._skip = max(0, self._skip - 1)
        elif tag in self._BREAK:
            self._parts.append(" ")

    def handle_data(self, data):
        if not self._skip:
            self._parts.append(data)

    def text(self) -> str:
        """Возвращает собранный текст."""
        return " ".join("".join(self._parts).split())


class SafeWeb:
    """Поиск в интернете и чтение страниц с защитой от SSRF и перегрузки."""

    def __init__(self, ai_cfg):
        self.max_bytes = ai_cfg.WebMaxBytes
        self.max_chars = ai_cfg.WebMaxChars
        self.snippet_chars = ai_cfg.WebSnippetChars
        self.max_redirects = ai_cfg.WebMaxRedirects
        self.search_limit = ai_cfg.WebSearchLimit
        self.search_url = ai_cfg.WebSearchUrl
        self.allowed_ports = set(ai_cfg.WebAllowedPorts)
        self.client = httpx.AsyncClient(
            timeout=ai_cfg.WebTimeout,
            follow_redirects=False,
            headers={"User-Agent": ai_cfg.WebUserAgent},
        )

    @staticmethod
    def _is_public(ip) -> bool:
        """Проверяет, что IP публичный и не ведёт во внутреннюю сеть."""
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        return ip.is_global and not (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
            or getattr(ip, "is_site_local", False)
        )

    async def _host_is_public(self, host: str, port: int) -> bool:
        """Проверяет все адреса, в которые разрешается имя хоста."""
        try:
            infos = await asyncio.get_running_loop().getaddrinfo(
                host, port, type=socket.SOCK_STREAM
            )
        except OSError:
            return False
        if not infos:
            return False
        for info in infos:
            try:
                ip = ipaddress.ip_address(info[4][0].split("%")[0])
            except ValueError:
                return False
            if not self._is_public(ip):
                return False
        return True

    async def _allowed(self, url: str) -> bool:
        """Проверяет схему, порт и публичность адреса."""
        try:
            parsed = urlparse(url)
            port = parsed.port
        except ValueError:
            return False
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return False
        if parsed.username or parsed.password:
            return False
        if port is None:
            port = 443 if parsed.scheme == "https" else 80
        if port not in self.allowed_ports:
            return False
        return await self._host_is_public(parsed.hostname, port)

    async def _fetch(self, url: str) -> tuple[str, str] | None:
        """Скачивает текстовый ответ с проверкой каждого редиректа и лимитом байт."""
        for _ in range(self.max_redirects + 1):
            if not await self._allowed(url):
                return None
            try:
                async with self.client.stream("GET", url) as resp:
                    if resp.is_redirect:
                        location = resp.headers.get("location")
                        if not location:
                            return None
                        url = str(resp.url.join(location))
                        continue
                    if resp.status_code != 200:
                        return None
                    chunks = []
                    size = 0
                    async for chunk in resp.aiter_bytes():
                        chunks.append(chunk[: self.max_bytes - size])
                        size += len(chunks[-1])
                        if size >= self.max_bytes:
                            break
                    body = b"".join(chunks).decode(
                        resp.encoding or "utf-8", errors="replace"
                    )
                    return resp.headers.get("content-type", ""), body
            except httpx.HTTPError, ValueError:
                return None
        return None

    @staticmethod
    def _link(url: str) -> str:
        """Декодирует ссылку-редирект Bing, если она закодирована."""
        parsed = urlparse(url)
        if parsed.netloc.endswith("bing.com") and parsed.path.startswith(
            "/ck/"
        ):
            encoded = parsed.query
            for part in encoded.split("&"):
                if part.startswith("u=a1"):
                    raw = part[4:]
                    raw += "=" * (-len(raw) % 4)
                    try:
                        return base64.urlsafe_b64decode(raw).decode(
                            "utf-8", errors="replace"
                        )
                    except ValueError:
                        return url
        return url

    async def search(self, query: str) -> str:
        """Ищет в интернете и возвращает заголовки, ссылки и описания."""
        result = await self._fetch(
            f"{self.search_url}?{urlencode({'q': query, 'format': 'rss'})}"
        )
        if result is None:
            return "Не удалось выполнить поиск в интернете."
        try:
            root = ElementTree.fromstring(result[1])
        except ElementTree.ParseError:
            return "Поиск вернул некорректный ответ."
        items = root.findall("./channel/item")[: self.search_limit]
        if not items:
            return f"По запросу «{query}» ничего не найдено."
        lines = []
        for index, item in enumerate(items, 1):
            title = (item.findtext("title") or "").strip()
            link = self._link((item.findtext("link") or "").strip())
            description = (item.findtext("description") or "").strip()
            if len(description) > self.snippet_chars:
                description = description[: self.snippet_chars].rstrip() + "…"
            lines.append(f"{index}. {title}\n{link}\n{description}".strip())
        return "\n\n".join(lines)

    async def read(self, url: str) -> str:
        """Безопасно читает текстовую страницу по ссылке и возвращает её текст."""
        result = await self._fetch(url.strip())
        if result is None:
            return "Не удалось безопасно открыть страницу."
        content_type, body = result
        if not content_type.startswith(("text/", "application/xhtml+xml")):
            return "Можно читать только текстовые страницы."
        if "html" in content_type or body.lstrip().startswith("<"):
            parser = _PageParser()
            parser.feed(body)
            text = parser.text()
        else:
            text = " ".join(body.split())
        if not text:
            return "Страница пуста."
        if len(text) > self.max_chars:
            return text[: self.max_chars].rstrip() + "\n\n[…страница обрезана]"
        return text
