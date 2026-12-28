import time


class SessionManager:
    """Хранит мастер-пароли активных сессий."""

    def __init__(self, timeout_minutes: int):
        self.timeout_minutes = timeout_minutes
        self.timeout = timeout_minutes * 60
        self._sessions: dict[int, dict] = {}

    def _purge(self):
        now = time.monotonic()
        for user_id, session in list(self._sessions.items()):
            if session["expires_at"] <= now:
                del self._sessions[user_id]

    def start_session(self, user_id: int, master_password: str):
        self._purge()
        self._sessions[user_id] = {
            "password": master_password,
            "expires_at": time.monotonic() + self.timeout,
        }

    def is_active(self, user_id: int) -> bool:
        self._purge()
        return user_id in self._sessions

    def get_password(self, user_id: int) -> str | None:
        self._purge()
        session = self._sessions.get(user_id)
        return session["password"] if session else None

    def end_session(self, user_id: int):
        self._sessions.pop(user_id, None)
