import secrets

from . import config


class PasswordGenerator:
    """Генерирует криптостойкие пароли из настроек конфигурации."""

    @staticmethod
    def generate(
        length: int | None = None, use_special: bool | None = None
    ) -> str:
        generator = config.cfg.generator
        length = generator.length if length is None else length
        use_special = (
            generator.use_special if use_special is None else use_special
        )
        if length <= 0 or length > generator.max_length:
            raise ValueError
        alphabet = generator.letters + generator.digits
        if use_special:
            alphabet += generator.special
        return "".join(secrets.choice(alphabet) for _ in range(length))
