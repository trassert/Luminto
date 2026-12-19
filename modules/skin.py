"""Построение ссылок на рендеры скинов игроков."""

from . import config


def skin_id(name, uuid):
    """Выбирает идентификатор скина: бедрок-игроки получают скин по умолчанию."""
    bedrock = config.cfg.site.bedrock
    if bedrock.enabled and name and name.startswith(bedrock.prefix):
        return config.cfg.site.default_skin
    return name or uuid or config.cfg.site.default_skin


def url(render, name, uuid):
    """Строит URL рендера скина (face, fullbody или bust)."""
    path = config.cfg.site.skin_renders[render]
    return f"{config.cfg.site.skin_renderer}/{path}/{skin_id(name, uuid)}"


def face(name, uuid):
    """URL квадратного рендера лица."""
    return url("face", name, uuid)


def bust(name, uuid):
    """URL рендера бюста."""
    return url("bust", name, uuid)


def body(name, uuid):
    """URL рендера полного тела."""
    return url("fullbody", name, uuid)


def default(render):
    """URL рендера скина по умолчанию."""
    return url(render, config.cfg.site.default_skin, None)
