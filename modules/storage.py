from . import config
from .crypto import CryptoManager


class UserStorage:
    """Зашифрованное хранилище паролей пользователя."""

    def __init__(self, user_id: int):
        self.user_id = user_id
        self.directory = config.ROOT / config.cfg.storage.directory
        self.file_path = self.directory / f"{user_id}.bin"

    def _ensure_directory(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        self.directory.chmod(int(config.cfg.storage.dir_mode, 8))

    def exists(self) -> bool:
        return self.file_path.exists()

    def _read_raw(self) -> bytes:
        return self.file_path.read_bytes()

    def _write_raw(self, data: bytes):
        self._ensure_directory()
        temp_path = self.file_path.with_suffix(".tmp")
        temp_path.write_bytes(data)
        temp_path.chmod(int(config.cfg.storage.file_mode, 8))
        temp_path.replace(self.file_path)

    def get_passwords(self, master_password: str) -> dict[str, str]:
        if not self.exists():
            return {}
        return CryptoManager.decrypt(self._read_raw(), master_password)

    def save_passwords(self, passwords: dict[str, str], master_password: str):
        encrypted = CryptoManager.encrypt(passwords, master_password)
        self._write_raw(encrypted)

    def add_password(self, key: str, value: str, master_password: str):
        passwords = self.get_passwords(master_password)
        passwords[key] = value
        self.save_passwords(passwords, master_password)

    def delete_password(self, key: str, master_password: str) -> bool:
        passwords = self.get_passwords(master_password)
        if key not in passwords:
            return False
        del passwords[key]
        self.save_passwords(passwords, master_password)
        return True
