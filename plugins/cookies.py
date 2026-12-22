import logging
import os

from pyrogram import Client, filters

from plugins.config import Config

logger = logging.getLogger(__name__)

# /data survives redeploys on Altare.
DATA_DIR = "/data" if os.path.isdir("/data") and os.access("/data", os.W_OK) else "."
COOKIES_FILE = os.path.join(DATA_DIR, "cookies.txt")
MAX_SIZE = 1024 * 1024

owner = filters.private & filters.user(Config.OWNER_ID)


def is_netscape_cookies(path):
    """Check that the file has at least one tab separated cookie line."""
    with open(path, encoding="utf-8", errors="ignore") as handle:
        for line in handle:
            line = line.strip().removeprefix("#HttpOnly_")
            if line and not line.startswith("#") and len(line.split("\t")) == 7:
                return True
    return False


@Client.on_message(owner & filters.command("addcookie"), group=-1)
async def add_cookie(client, message):
    await save_cookie(message)
    # Stop the reply-to-media caption handler from answering too.
    message.stop_propagation()


async def save_cookie(message):
    source = message if message.document else message.reply_to_message
    document = source.document if source else None
    if not document:
        return await message.reply_text(
            "Send your cookies.txt file with the caption /addcookie", quote=True
        )
    if document.file_size > MAX_SIZE:
        return await message.reply_text("File is too large for a cookies file.", quote=True)

    temp = os.path.abspath(COOKIES_FILE + ".new")
    try:
        await source.download(file_name=temp)
        if not is_netscape_cookies(temp):
            return await message.reply_text(
                "This is not a Netscape format cookies.txt file.", quote=True
            )
        os.replace(temp, COOKIES_FILE)
        os.chmod(COOKIES_FILE, 0o600)
    except Exception:
        logger.exception("Saving cookies failed")
        return await message.reply_text("Could not save the cookies.", quote=True)
    finally:
        if os.path.exists(temp):
            os.remove(temp)

    await message.reply_text("✅ Cookies saved. Send your link again.", quote=True)
    try:
        await source.delete()
    except Exception:
        logger.warning("Could not delete the cookies message")


@Client.on_message(owner & filters.command("delcookie"), group=-1)
async def delete_cookie(client, message):
    if os.path.exists(COOKIES_FILE):
        os.remove(COOKIES_FILE)
        await message.reply_text("Cookies deleted.", quote=True)
    else:
        await message.reply_text("No cookies saved.", quote=True)
    message.stop_propagation()


@Client.on_message(owner & filters.command("mycookie"), group=-1)
async def my_cookie(client, message):
    status = "saved ✅" if os.path.exists(COOKIES_FILE) else "not saved ❌"
    await message.reply_text(f"Cookies: {status}", quote=True)
    message.stop_propagation()


@Client.on_message(
    filters.private & ~filters.user(Config.OWNER_ID)
    & filters.command(["addcookie", "delcookie", "mycookie"]),
    group=-1,
)
async def not_owner(client, message):
    await message.reply_text(
        f"Only the owner can use this. Your ID: `{message.from_user.id}`", quote=True
    )
    message.stop_propagation()
