import asyncio
import logging

from pyrogram import Client, enums, errors, filters, types
from pyrogram.types import LinkPreviewOptions, Message

from plugins.database.add import AddUser
from plugins.database.database import db

logger = logging.getLogger(__name__)

TOGGLES = {
    "screenshots": "Screenshots",
    "sample": "Sample Video",
    "spoiler": "Spoiler Effect",
    "no_forward": "No Forwards",
    "cleaner": "Filename Cleaner",
    "caption_up": "Caption Up",
    "unzip": "Auto Unzip",
}
HELP = {
    "caption": "Set: <code>/scaption My caption {filename} {size}</code>\nRemove: <code>/dlcaption</code>",
    "metadata": "Set: <code>/metadata Your Name</code>\nRemove: <code>/metadata off</code>",
    "dumps": "Make the bot admin in your channel, then:\n<code>/setdump -100xxxxxxxxxx</code> (max 2)\nRemove: <code>/deldump</code>",
    "blocklist": "Set: <code>/blockwords word1, word2</code>\nRemove: <code>/blockwords off</code>",
}


def button(text, data, style=enums.ButtonStyle.SUCCESS):
    return types.InlineKeyboardButton(text, callback_data=data, style=style)


def keyboard(user):
    mode = "📹 Upload Video" if user.get("upload_as_doc") else "📁 Upload File"
    buttons = [
        button(mode, "triggerUploadMode"),
        button("🏞 Thumbnail", "showThumbnail" if user.get("thumbnail") else "setThumbnail"),
    ]
    buttons += [button(f"{'✅' if user.get(k) else '❌'} {label}", f"opt:{k}")
                for k, label in TOGGLES.items()]
    buttons += [
        button("📝 Custom Caption", "optinfo:caption"),
        button("⚙️ Metadata", "optinfo:metadata"),
        button("📤 Dump Channels", "optinfo:dumps"),
        button("⚠️ Blocklist Words", "optinfo:blocklist"),
    ]
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    rows.append([button("🔄 Reset Settings", "optreset", enums.ButtonStyle.DANGER)])
    rows.append([button("🔙 Back", "home", enums.ButtonStyle.PRIMARY)])
    return types.InlineKeyboardMarkup(rows)


async def OpenSettings(m: "types.Message"):
    user = await db.get_user_data(m.chat.id)
    if not user:
        await m.edit("Please send /start first.")
        return
    try:
        await m.edit(
            text="⚙️ **Bot Settings**\n\nSettings apply to your next uploads.",
            reply_markup=keyboard(user),
            link_preview_options=LinkPreviewOptions(is_disabled=True),
        )
    except errors.MessageNotModified:
        pass
    except errors.FloodWait as e:
        await asyncio.sleep(e.value)
        await OpenSettings(m)
    except Exception:
        logger.exception("Could not show settings")


@Client.on_callback_query(filters.regex(r"^opt(:|info:|reset$)"), group=-1)
async def option_callback(bot, query):
    user_id = query.from_user.id
    kind, _, name = query.data.partition(":")
    user = await db.get_user_data(user_id)
    if not user:
        await query.answer("Send /start first", show_alert=True)
    elif kind == "optinfo" and name in HELP:
        await query.answer()
        await query.message.reply_text(HELP[name], parse_mode=enums.ParseMode.HTML)
    elif kind == "optreset":
        await db.reset_options(user_id)
        await query.answer("Settings reset")
        await OpenSettings(query.message)
    elif name in TOGGLES:
        await db.set_option(user_id, name, not user.get(name))
        await query.answer()
        await OpenSettings(query.message)
    query.stop_propagation()


@Client.on_message(filters.private & filters.command("settings"), group=-1)
async def settings_handler(bot: Client, m: Message):
    await AddUser(bot, m)
    editable = await m.reply_text("**Checking...**", quote=True)
    await OpenSettings(editable)
    m.stop_propagation()
