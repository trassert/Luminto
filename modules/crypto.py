import base64
import secrets
from hashlib import pbkdf2_hmac

import orjson
from cryptography.fernet import Fernet, InvalidToken

from . import config


class CryptoManager:
    """Шифрует и расшифровывает словарь паролей."""

    @staticmethod
    def _derive_key(
        master_password: str, salt: bytes, iterations: int
    ) -> bytes:
        raw = pbkdf2_hmac(
            config.cfg.crypto.algorithm,
            master_password.encode(),
            salt,
            iterations,
            dklen=config.cfg.crypto.key_length,
        )
        return base64.urlsafe_b64encode(raw)

    @staticmethod
    def encrypt(data: dict[str, str], master_password: str) -> bytes:
        salt = secrets.token_bytes(config.cfg.crypto.salt_bytes)
        iterations = config.cfg.crypto.iterations
        key = CryptoManager._derive_key(master_password, salt, iterations)
        token = Fernet(key).encrypt(orjson.dumps(data))
        header = orjson.dumps(
            {
                "version": config.cfg.crypto.version,
                "iterations": iterations,
                "salt": salt.hex(),
            }
        )
        return header + b"\n" + token

    @staticmethod
    def _parse_header(header_raw: bytes) -> tuple[bytes, int]:
        header = orjson.loads(header_raw)
        if header["version"] != config.cfg.crypto.version:
            raise ValueError
        salt = bytes.fromhex(header["salt"])
        if len(salt) != config.cfg.crypto.salt_bytes:
            raise ValueError
        iterations = int(header["iterations"])
        if iterations <= 0:
            raise ValueError
        return salt, iterations

    @staticmethod
    def decrypt(file_content: bytes, master_password: str) -> dict[str, str]:
        try:
            header_raw, token = file_content.split(b"\n", 1)
            salt, iterations = CryptoManager._parse_header(header_raw)
            key = CryptoManager._derive_key(master_password, salt, iterations)
            return orjson.loads(Fernet(key).decrypt(token))
        except ValueError, KeyError, TypeError, InvalidToken:
            raise ValueError from None
