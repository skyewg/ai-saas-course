import os
import unittest
from unittest.mock import AsyncMock, patch

from aiohttp import ClientSession, web

import api


class RenderWebhookTests(unittest.IsolatedAsyncioTestCase):
    async def test_render_registers_webhook_and_rejects_missing_secret(self):
        environment = {
            "RENDER_EXTERNAL_URL": "https://example.onrender.com",
            "BOT_TOKEN": "123456:TEST_TOKEN",
            "TELEGRAM_WEBHOOK_SECRET": "test_secret",
        }
        with patch.dict(os.environ, environment), patch(
            "aiogram.Bot.set_webhook", new_callable=AsyncMock
        ) as set_webhook:
            app = api.create_app()
            runner = web.AppRunner(app)
            await runner.setup()
            try:
                self.assertEqual(
                    set_webhook.await_args.args[0],
                    "https://example.onrender.com/telegram/webhook",
                )
                site = web.TCPSite(runner, "127.0.0.1", 0)
                await site.start()
                port = site._server.sockets[0].getsockname()[1]
                async with ClientSession() as client:
                    async with client.post(f"http://127.0.0.1:{port}/telegram/webhook") as response:
                        self.assertEqual(response.status, 401)
            finally:
                await runner.cleanup()


if __name__ == "__main__":
    unittest.main()
