import math
import time

from pyrogram import enums
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from plugins.functions.safety import CANCELLED, task_key
from plugins.script import Translation


async def progress_for_pyrogram(current, total, label, message, start):
    """label is a short word: "Downloading" or "Upload Status"."""
    key = task_key(message)
    if key in CANCELLED:
        message._client.stop_transmission()
    now = time.time()
    diff = now - start
    if not (total and diff > 0 and (round(diff % 10.00) == 0 or current == total)):
        return

    percentage = current * 100 / total
    speed = current / diff
    time_left = TimeFormatter(round((total - current) / speed) * 1000) if speed else "0 s"
    filled = math.floor(percentage / 10)
    bar = "■" * filled + "░" * (10 - filled)

    text = Translation.PROGRESS.format(
        label, round(percentage, 1), bar,
        humanbytes(speed), humanbytes(current), humanbytes(total),
        time_left or "0 s",
    )
    try:
        await message.edit(
            text=text,
            parse_mode=enums.ParseMode.MARKDOWN,
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton(
                "⛔ Cancel", callback_data=f"cancel_download+{key}",
                style=enums.ButtonStyle.DANGER,
            )]]),
        )
    except Exception:
        pass


def humanbytes(size):
    # https://stackoverflow.com/a/49361727/4723940
    if not size:
        return ""
    power = 2 ** 10
    n = 0
    Dic_powerN = {0: ' ', 1: 'K', 2: 'M', 3: 'G', 4: 'T'}
    while size > power:
        size /= power
        n += 1
    return str(round(size, 2)) + " " + Dic_powerN[n] + 'B'


def TimeFormatter(milliseconds: int) -> str:
    seconds, milliseconds = divmod(int(milliseconds), 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    days, hours = divmod(hours, 24)
    tmp = ((str(days) + "d, ") if days else "") + \
          ((str(hours) + "h, ") if hours else "") + \
          ((str(minutes) + "m, ") if minutes else "") + \
          ((str(seconds) + "s, ") if seconds else "") + \
          ((str(milliseconds) + "ms, ") if milliseconds else "")
    return tmp[:-2]
