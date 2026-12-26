import httpx


class McWiki:
    """Поиск и чтение статей ру-вики Minecraft через MediaWiki API."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        base_url: str,
        max_chars: int,
        search_limit: int,
    ):
        self.client = client
        self.api = f"{base_url}/api.php"
        self.max_chars = max_chars
        self.search_limit = search_limit

    async def _query(self, params: dict) -> dict | None:
        try:
            resp = await self.client.get(
                self.api, params=params | {"action": "query", "format": "json"}
            )
            resp.raise_for_status()
        except httpx.HTTPError:
            return None
        try:
            return resp.json()
        except ValueError:
            return None

    async def search(self, query: str) -> str:
        """Возвращает названия статей, найденных по запросу."""
        data = await self._query(
            {"list": "search", "srsearch": query, "srlimit": self.search_limit}
        )
        if data is None:
            return "Не удалось выполнить поиск по вики Minecraft."
        hits = data.get("query", {}).get("search", [])
        if not hits:
            return f"По запросу «{query}» статей не найдено."
        return "\n".join(f"- {h['title']}" for h in hits)

    async def read(self, title: str) -> str:
        """Возвращает очищенный текст статьи, обрезанный до лимита."""
        data = await self._query(
            {
                "prop": "extracts",
                "explaintext": 1,
                "redirects": 1,
                "titles": title,
            }
        )
        if data is None:
            return "Не удалось получить статью из вики Minecraft."
        pages = list(data.get("query", {}).get("pages", {}).values())
        if not pages or pages[0].get("missing") is not None:
            return f"Статья «{title}» не найдена."
        text = (pages[0].get("extract") or "").strip()
        if not text:
            return "Статья пуста."
        if len(text) > self.max_chars:
            return text[: self.max_chars].rstrip() + "\n\n[…статья обрезана]"
        return text
