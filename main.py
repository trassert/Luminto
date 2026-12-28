import asyncio
from sys import stderr

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from loguru import logger

from modules import config
from modules.handlers import BotHandlers
from modules.session import SessionManager
from modules.throttle import AttemptLimiter


def configure_logging():
    logger.remove()
    logger.add(
        stderr,
        format=config.cfg.log.format,
        level=config.cfg.log.level,
        colorize=True,
        backtrace=False,
        diagnose=False,
    )


async def main():
    configure_logging()
    if not config.cfg.bot.token:
        logger.error(config.cfg.log.no_token)
        return
    bot = Bot(
        token=config.cfg.bot.token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()
    sessions = SessionManager(config.cfg.bot.session_timeout_minutes)
    limiter = AttemptLimiter(
        config.cfg.auth.max_attempts, config.cfg.auth.cooldown_minutes
    )
    handlers = BotHandlers(sessions, limiter)
    dp.include_router(handlers.router)
    try:
        await bot.delete_webhook(drop_pending_updates=True)
    except Exception:
        logger.exception(config.cfg.log.webhook_error)
    logger.info(config.cfg.log.started)
    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()
        logger.info(config.cfg.log.stopped)


if __name__ == "__main__":
    try:
        try:
            import uvloop
        except ModuleNotFoundError:
            asyncio.run(main())
        else:
            uvloop.run(main())
    except KeyboardInterrupt, asyncio.CancelledError:
        logger.warning(config.cfg.log.closing)
