"""Run the Telegram bot inside the API service on Render using a webhook."""

import os
import re

from aiohttp import web


WEBHOOK_PATH = "/telegram/webhook"


def configure_render_webhook(app: web.Application) -> None:
    base_url = os.getenv("WEBHOOK_BASE_URL") or os.getenv("RENDER_EXTERNAL_URL")
    if not base_url:
        return  # Local Compose keeps running the bot with polling.

    if not base_url.startswith("https://"):
        raise RuntimeError("Telegram webhook requires an HTTPS base URL")
    secret = os.getenv("TELEGRAM_WEBHOOK_SECRET", "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", secret):
        raise RuntimeError("TELEGRAM_WEBHOOK_SECRET must contain 1-256 letters, digits, _ or -")

    from aiogram import Bot
    from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application
    from main import bot_token, dispatcher

    bot = Bot(token=bot_token)
    SimpleRequestHandler(
        dispatcher=dispatcher, bot=bot, secret_token=secret,
        handle_in_background=False,
    ).register(app, WEBHOOK_PATH)
    setup_application(app, dispatcher, bot=bot)

    async def register_webhook(app: web.Application) -> None:
        await bot.set_webhook(
            f"{base_url.rstrip('/')}{WEBHOOK_PATH}",
            secret_token=secret,
            allowed_updates=dispatcher.resolve_used_update_types(),
        )

    app.on_startup.append(register_webhook)
