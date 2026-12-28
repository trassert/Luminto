import time
from math import ceil


class AttemptLimiter:
    """Ограничивает число неудачных попыток входа на пользователя."""

    def __init__(self, max_attempts: int, cooldown_minutes: int):
        self.max_attempts = max_attempts
        self.cooldown = cooldown_minutes * 60
        self._failures: dict[int, dict] = {}

    def blocked_minutes(self, user_id: int) -> int:
        record = self._failures.get(user_id)
        if not record or not record["blocked_until"]:
            return 0
        remaining = record["blocked_until"] - time.monotonic()
        if remaining <= 0:
            self._failures.pop(user_id, None)
            return 0
        return ceil(remaining / 60)

    def record_failure(self, user_id: int):
        record = self._failures.setdefault(
            user_id, {"count": 0, "blocked_until": 0.0}
        )
        record["count"] += 1
        if record["count"] >= self.max_attempts:
            record["count"] = 0
            record["blocked_until"] = time.monotonic() + self.cooldown

    def reset(self, user_id: int):
        self._failures.pop(user_id, None)
