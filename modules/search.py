import re
from difflib import SequenceMatcher

from . import config


class PasswordSearch:
    """Ищет ключи паролей по подстроке и сходству."""

    @staticmethod
    def sort_keys(keys: list[str]) -> list[str]:
        return sorted(keys, key=lambda key: (key.casefold(), key))

    @staticmethod
    def _score(query: str, key: str) -> float:
        tokens = re.findall(r"\w+", key.casefold())
        return max(
            (SequenceMatcher(None, query, token).ratio() for token in tokens),
            default=0.0,
        )

    @staticmethod
    def find(keys: list[str], query: str) -> list[str]:
        needle = query.strip().casefold()
        if not needle:
            return []
        limit = config.cfg.bot.search_results_limit
        threshold = config.cfg.bot.search_min_score
        substring_matches = []
        fuzzy_matches = []
        for key in PasswordSearch.sort_keys(keys):
            lowered = key.casefold()
            if needle in lowered:
                substring_matches.append((lowered.find(needle), lowered, key))
                continue
            score = PasswordSearch._score(needle, key)
            if score >= threshold:
                fuzzy_matches.append((-score, lowered, key))
        substring_matches.sort()
        fuzzy_matches.sort()
        results = [key for _, _, key in substring_matches]
        results.extend(key for _, _, key in fuzzy_matches)
        return results[:limit]
