import html
import logging
import os
import shutil

from pyrogram import Client, enums, filters

from plugins.config import Config
from plugins.database.add import AddUser
from plugins.database.database import db
from plugins.functions.forcesub import handle_force_subscribe
from plugins.functions.ran_text import random_char
from plugins.functions.safety import run_command, safe_filename

logger = logging.getLogger(__name__)
ADMINS = (enums.ChatMemberStatus.OWNER, enums.ChatMemberStatus.ADMINISTRATOR)
COMMANDS = ["scaption", "dlcaption", "metadata", "blockwords", "setdump",
            "deldump", "audio", "features"]

FEATURES = """<b>Bot Features</b>

/settings - upload mode, thumbnail, screenshots, sample, spoiler, no forwards, cleaner, unzip
/scaption - custom caption
/dlcaption - remove caption
/metadata - set media title
/blockwords - remove words from file names
/setdump - auto copy uploads to your channel
/deldump - remove dump channels
/audio - reply to a video to get MP3
/showthumb, /delthumb - thumbnail"""


async def reply(message, text):
    await message.reply_text(text, quote=True, parse_mode=enums.ParseMode.HTML)


async def add_dump(bot, message, value):
    user_id = message.from_user.id
    user = await db.get_user_data(user_id)
    dumps = user.get("dumps") or []
    if not value.startswith("-100") or not value[1:].isdigit():
        return await reply(message, "Usage: <code>/setdump -100xxxxxxxxxx</code>")
    if len(dumps) >= 2:
        return await reply(message, "Maximum 2 channels. Use /deldump first.")
    channel = int(value)
    try:
        # Only a channel admin may send files there through the bot.
        member = await bot.get_chat_member(channel, user_id)
        me = await bot.get_chat_member(channel, "me")
    except Exception:
        return await reply(message, "Add the bot as admin in that channel first.")
    if member.status not in ADMINS or me.status not in ADMINS:
        return await reply(message, "You and the bot must both be admins there.")
    await db.set_option(user_id, "dumps", sorted(set(dumps + [channel])))
    await reply(message, "✅ Dump channel saved.")


async def extract_audio(bot, message):
    source = message.reply_to_message
    media = source and (source.video or source.document or source.audio)
    if not media:
        return await reply(message, "Reply to a video or file with /audio")
    if media.file_size > Config.TG_MAX_FILE_SIZE:
        return await reply(message, "File is too large.")
    status = await message.reply_text("Extracting audio...", quote=True)
    folder = os.path.abspath(os.path.join(Config.DOWNLOAD_LOCATION, f"a{random_char(8)}"))
    os.makedirs(folder, exist_ok=True)
    try:
        name = safe_filename(getattr(media, "file_name", None), "video.mp4")
        path = await source.download(file_name=os.path.join(folder, name))
        output = os.path.join(folder, os.path.splitext(name)[0] + "_audio.mp3")
        code, _, error = await run_command(
            ["ffmpeg", "-y", "-i", path, "-vn", "-q:a", "2", output])
        if code != 0:
            logger.warning("Audio extract failed: %s", error[-300:])
            return await status.edit_text("No audio could be extracted.")
        await message.reply_audio(output, quote=True)
        await status.delete()
    except Exception:
        logger.exception("Audio extract failed")
        await status.edit_text("Audio extraction failed.")
    finally:
        shutil.rmtree(folder, ignore_errors=True)


async def run(bot, message):
    await AddUser(bot, message)
    if await handle_force_subscribe(bot, message) == 400:
        return
    user_id = message.from_user.id
    command = message.command[0].lower()
    parts = message.text.split(maxsplit=1)
    value = parts[1].strip() if len(parts) > 1 else ""

    if command == "features":
        await reply(message, FEATURES)
    elif command == "scaption":
        if not value:
            return await reply(message, "Usage: <code>/scaption {filename} | {size}</code>")
        await db.set_option(user_id, "caption", value[:900])
        await reply(message, f"✅ Caption saved:\n{html.escape(value[:900])}")
    elif command == "dlcaption":
        await db.set_option(user_id, "caption", None)
        await reply(message, "Caption removed.")
    elif command == "metadata":
        if not value:
            return await reply(message, "Usage: <code>/metadata Your Name</code>")
        await db.set_option(user_id, "metadata", None if value.lower() == "off" else value[:100])
        await reply(message, "✅ Metadata updated.")
    elif command == "blockwords":
        if not value:
            return await reply(message, "Usage: <code>/blockwords word1, word2</code>")
        words = [] if value.lower() == "off" else [w.strip() for w in value.split(",") if w.strip()]
        await db.set_option(user_id, "blocklist", words[:30])
        await reply(message, "✅ Blocklist updated.")
    elif command == "setdump":
        await add_dump(bot, message, value)
    elif command == "deldump":
        await db.set_option(user_id, "dumps", [])
        await reply(message, "Dump channels removed.")
    elif command == "audio":
        await extract_audio(bot, message)


# group=-1 runs before the link and reply-to-media handlers.
@Client.on_message(filters.private & filters.command(COMMANDS), group=-1)
async def extra_commands(bot, message):
    await run(bot, message)
    message.stop_propagation()
