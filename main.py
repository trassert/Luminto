import asyncio

from loguru import logger

from modules import log

log.setup()


async def main():
    from modules import config, db, task_gen, tasks, webhooks
    from modules.ai import Ai
    from modules.telegram import games
    from modules.telegram.client import aio, client, dp

    await db.Users.initialize()
    await client.start(bot_token=config.tokens.bot.token)

    await task_gen.UpdateShopTask.create(tasks.update_shop, 2)
    await task_gen.RewardsTask.create(tasks.rewards, "19:00")
    await task_gen.RemoveStatesTask.create(tasks.remove_states, "17:00")
    await task_gen.TaxTask.create(tasks.pay_state_taxes, "12:00")
    await task_gen.BackupDBTask.create(tasks.backup_db, "1:00")
    await task_gen.JoinRequestsTask.create(tasks.reject_stale_join_requests, 1)
    await games.crocodile_onboot()

    logger.info("Бот запущен.")

    await webhooks.server()
    try:
        await dp.start_polling(aio, handle_signals=True)
    finally:
        await Ai.close()


if __name__ == "__main__":
    try:
        try:
            import uvloop

            uvloop.run(main())
        except ModuleNotFoundError:
            logger.warning("Uvloop не найден. Использую стандартный asyncio.")
            asyncio.run(main())
    except KeyboardInterrupt:
        logger.warning("Получен сигнал прерывания (Ctrl+C). Выход...")
    except Exception as e:
        logger.critical(f"Необработанное исключение: {e}")
