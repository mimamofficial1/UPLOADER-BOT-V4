import asyncio
import logging

from pyrogram import enums
from pyrogram.errors import FloodWait, UserNotParticipant
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton

from plugins.config import Config

logger = logging.getLogger(__name__)


async def handle_force_subscribe(bot, message):
    """Return 400 when the user must not continue, otherwise None."""
    channel = str(Config.UPDATES_CHANNEL or "").strip()
    if not channel:
        return None
    chat = int(channel) if channel.lstrip("-").isdigit() else channel
    user_id = message.from_user.id
    try:
        member = await bot.get_chat_member(chat, user_id)
        if member.status == enums.ChatMemberStatus.BANNED:
            await bot.send_message(user_id, "Sorry, you are banned from using this bot.")
            return 400
        return None
    except UserNotParticipant:
        pass
    except FloodWait as e:
        await asyncio.sleep(e.value)
        return await handle_force_subscribe(bot, message)
    except Exception:
        logger.exception("Force subscribe check failed")
        await bot.send_message(user_id, "Updates channel is not configured correctly. Contact the admin.")
        return 400
    try:
        invite = await bot.create_chat_invite_link(chat)
    except Exception:
        logger.exception("Invite link creation failed")
        await bot.send_message(user_id, "Bot needs admin rights in the updates channel. Contact the admin.")
        return 400
    await bot.send_message(
        user_id,
        "Please join the Updates Channel to use this bot!",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("Join Channel", url=invite.invite_link, style=enums.ButtonStyle.PRIMARY)],
            [InlineKeyboardButton("Refresh", callback_data="refreshForceSub", style=enums.ButtonStyle.SUCCESS)],
        ]),
    )
    return 400
