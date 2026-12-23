# ©️ LISA-KOREA | @LISA_FAN_LK | NT_BOT_CHANNEL | @NT_BOTS_SUPPORT | LISA-KOREA/UPLOADER-BOT-V4
# [⚠️ Do not change this repo link ⚠️] :- https://github.com/LISA-KOREA/UPLOADER-BOT-V4

import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from plugins.config import Config
from pyrogram import Client
from plugins import premium
import logging

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)
logging.getLogger('pymongo').setLevel(logging.WARNING)
logging.getLogger("aiosqlite").setLevel(logging.WARNING)
logging.getLogger("requests_cache").setLevel(logging.WARNING)

class HealthHandler(BaseHTTPRequestHandler):
    """Answers the health checks of Koyeb, Render and Railway."""

    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"OK")

    do_HEAD = do_GET

    def log_message(self, *args):
        pass


def start_health_server():
    port = int(os.environ.get("PORT") or 8000)
    server = ThreadingHTTPServer(("0.0.0.0", port), HealthHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()


if __name__ == "__main__":
    missing = [n for n in ("BOT_TOKEN", "API_ID", "API_HASH", "DATABASE_URL", "OWNER_ID") if not getattr(Config, n)]
    if missing:
        raise SystemExit("Missing variables: " + ", ".join(missing))
    start_health_server()

    # 🚨 SECURITY WARNING SECTION 🚨
    print("\n" + "=" * 60)
    print("🚨  SECURITY WARNING for Forked Users  🚨")
    print("-" * 60)
    print("⚠️  This is a PUBLIC repository.")
    print("🧠  Do NOT expose your BOT_TOKEN, API_ID, API_HASH, or cookies.txt.")
    print("💡  Always use Heroku Config Vars or a private .env file to store secrets.")
    print("🔒  Never commit sensitive data to your fork — anyone can steal it!")
    print("📢  Support: @NT_BOTS_SUPPORT")
    print("=" * 60 + "\n")


    if not os.path.isdir(Config.DOWNLOAD_LOCATION):
        os.makedirs(Config.DOWNLOAD_LOCATION)


    plugins = dict(root="plugins")
    Client = Client(
        "@UploaderXNTBot",
        bot_token=Config.BOT_TOKEN,
        api_id=Config.API_ID,
        api_hash=Config.API_HASH,
        sleep_threshold=300,
        workers=32,
        # More parallel chunks per file for faster uploads/downloads.
        max_concurrent_transmissions=int(os.environ.get("MAX_CONCURRENT_TRANSMISSIONS", 12)),
        plugins=plugins
    )

    async def _boot(app):
        await premium.start()
        print("🎊 I AM ALIVE 🎊  • Support @NT_BOTS_SUPPORT")

    async def _shutdown(app):
        await premium.stop()

    import asyncio

    async def main():
        await Client.start()
        await _boot(Client)
        try:
            await asyncio.Event().wait()
        finally:
            await _shutdown(Client)
            await Client.stop()

    asyncio.run(main())
