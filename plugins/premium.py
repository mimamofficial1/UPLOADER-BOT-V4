"""Optional premium relay: lets the bot deliver files over the 2GB Bot API
limit by uploading them with a second, logged-in Telegram Premium account
(SESSION_STRING) to a private relay chat, then copying that message to the
user. Copying only references the file already on Telegram's servers, so it
is not limited by the Bot API's own upload ceiling.

Also offers optional custom ("premium") emoji in status text.
"""
import logging

from pyrogram import Client
from pyrogram.types import MessageEntity

from plugins.config import Config

logger = logging.getLogger(__name__)

user_client: Client | None = None
if Config.SESSION_STRING and Config.PREMIUM_RELAY_CHAT:
    user_client = Client(
        "premium_relay",
        api_id=Config.API_ID,
        api_hash=Config.API_HASH,
        session_string=Config.SESSION_STRING,
        no_updates=True,
        in_memory=True,
    )


def available():
    return user_client is not None and user_client.is_connected


async def start():
    if user_client is None:
        return
    await user_client.start()
    me = await user_client.get_me()
    if not me.is_premium:
        logger.warning(
            "SESSION_STRING account is not Telegram Premium — uploads stay "
            "capped at 2GB even though PREMIUM_RELAY_CHAT is set."
        )
    logger.info("Premium relay client connected as %s", me.first_name)


async def stop():
    if user_client is not None and user_client.is_connected:
        await user_client.stop()


SEND = {
    "document": "send_document",
    "video": "send_video",
    "audio": "send_audio",
    "video_note": "send_video_note",
}


async def send_large(bot, chat_id, kind, path, **kwargs):
    """Upload `path` via the premium account and deliver it to chat_id.

    kwargs are passed through to the user client's send_* method (caption,
    thumb, duration, width, height, progress, progress_args, has_spoiler...).
    Returns the message as it appears in chat_id (via copy), or raises.
    """
    if not available():
        raise RuntimeError(
            "This file is larger than 2GB. Set SESSION_STRING and "
            "PREMIUM_RELAY_CHAT to enable larger uploads."
        )
    method = getattr(user_client, SEND[kind])
    relayed = await method(Config.PREMIUM_RELAY_CHAT, path, **kwargs)
    try:
        return await bot.copy_message(chat_id, Config.PREMIUM_RELAY_CHAT, relayed.id)
    finally:
        # Keep the relay chat from filling up; the user's own copy remains.
        try:
            await user_client.delete_messages(Config.PREMIUM_RELAY_CHAT, relayed.id)
        except Exception:
            logger.debug("Could not clean up relay message", exc_info=True)


def premium_text(key, fallback, text=""):
    """A plain emoji, or — if PREMIUM_EMOJI[key] is configured — a custom
    emoji entity pointing at `fallback` as the placeholder character."""
    emoji_id = Config.PREMIUM_EMOJI.get(key)
    if not emoji_id:
        return fallback + text, []
    entity = MessageEntity(type="custom_emoji", offset=0,
                            length=len(fallback), custom_emoji_id=emoji_id)
    return fallback + text, [entity]
