"""Everything that happens between a finished download and the upload."""
import asyncio
import html
import logging
import os
import re
import time
import zipfile

from pyrogram import enums
from pyrogram.types import InputMediaPhoto

from plugins.config import Config
from plugins import premium
from plugins.database.database import db
from plugins.functions.display_progress import progress_for_pyrogram, humanbytes
from plugins.functions.safety import CANCELLED, run_command, safe_filename
from plugins.script import Translation
from plugins.thumbnail import Gthumb01, Gthumb02, extract_media_info

logger = logging.getLogger(__name__)

VIDEO_EXT = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v", ".ts", ".flv"}
AUDIO_EXT = {".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wav"}
MAX_UNZIP_FILES = 20


def clean_name(name, options):
    """Apply the blocklist words and the filename cleaner."""
    stem, ext = os.path.splitext(name)
    for word in options.get("blocklist") or []:
        stem = re.sub(re.escape(word), "", stem, flags=re.IGNORECASE)
    if options.get("cleaner"):
        stem = re.sub(r"(https?://\S+|www\.\S+|@\w+|\[[^\]]*\])", "", stem)
        stem = re.sub(r"[_.]+", " ", stem)
    stem = re.sub(r"\s{2,}", " ", stem).strip(" -_.")
    return safe_filename(f"{stem or 'file'}{ext}")


def build_caption(template, path, default):
    if not template:
        return default[:1024]
    values = {
        "{filename}": html.escape(os.path.basename(path)),
        "{size}": humanbytes(os.path.getsize(path)),
    }
    text = html.escape(template, quote=False)
    for key, value in values.items():
        text = text.replace(key, value)
    return text[:1024]


def unzip(path, folder):
    """Extract a zip flat into folder, with limits against zip bombs."""
    with zipfile.ZipFile(path) as archive:
        members = [m for m in archive.infolist() if not m.is_dir()]
        if not members or len(members) > MAX_UNZIP_FILES:
            raise ValueError(f"ZIP must contain 1 to {MAX_UNZIP_FILES} files")
        if sum(m.file_size for m in members) > Config.TG_MAX_FILE_SIZE:
            raise ValueError("Extracted files are larger than the upload limit")
        if any(m.flag_bits & 1 for m in members):
            raise ValueError("Password protected ZIP")
        os.makedirs(folder, exist_ok=True)
        files = []
        for index, member in enumerate(members, 1):
            name = safe_filename(member.filename, f"file{index}")
            target = os.path.join(folder, name)
            if os.path.exists(target):
                target = os.path.join(folder, f"{index}_{name}")
            with archive.open(member) as source, open(target, "wb") as output:
                while chunk := source.read(1024 * 1024):
                    output.write(chunk)
            files.append(target)
    return files


async def set_metadata(path, title, key):
    output = os.path.join(os.path.dirname(path), "meta_" + os.path.basename(path))
    command = ["ffmpeg", "-y", "-i", path, "-map", "0", "-c", "copy",
               "-metadata", f"title={title}", "-metadata", f"author={title}",
               "-metadata:s:v", f"title={title}", "-metadata:s:a", f"title={title}",
               "-metadata:s:s", f"title={title}", output]
    code, _, error = await run_command(command, key)
    if code == 0:
        os.replace(output, path)
    else:
        logger.warning("Metadata failed: %s", error[-300:])
        if os.path.exists(output):
            os.remove(output)


async def make_screenshots(path, folder, duration, key, count=5):
    shots = []
    for index in range(1, count + 1):
        output = os.path.join(folder, f"shot{index}.jpg")
        position = duration * index // (count + 1)
        code, _, _ = await run_command(
            ["ffmpeg", "-y", "-ss", str(position), "-i", path,
             "-frames:v", "1", "-q:v", "3", output], key, 120)
        if code == 0 and os.path.exists(output):
            shots.append(output)
    return shots


async def make_sample(path, folder, duration, key, length=20):
    output = os.path.join(folder, "sample.mp4")
    start = max((duration - length) // 2, 0)
    code, _, error = await run_command(
        ["ffmpeg", "-y", "-ss", str(start), "-i", path, "-t", str(length),
         "-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac",
         "-movflags", "+faststart", output], key, 600)
    if code != 0:
        logger.warning("Sample failed: %s", error[-300:])
        return None
    return output


async def copy_to_dumps(sent, channels):
    for channel in channels:
        try:
            await sent.copy(channel)
        except Exception:
            logger.exception("Copy to dump channel %s failed", channel)


async def send_one(bot, update, path, caption, send_type, options, start):
    """Upload one file as audio, video note, video or document."""
    status = update.message
    extension = os.path.splitext(path)[1].lower()
    size = os.path.getsize(path)
    # Premium configured -> every upload goes through it, not just oversized ones.
    oversized = premium.available() or size > Config.BOT_API_FILE_SIZE
    common = dict(
        protect_content=bool(options.get("no_forward")),
        progress=progress_for_pyrogram,
        progress_args=(
            Translation.UPLOAD_START.format(html.escape(os.path.basename(path))),
            status, start,
        ),
    )
    text = dict(
        caption=caption,
        parse_mode=enums.ParseMode.HTML,
        show_caption_above_media=bool(options.get("caption_up")),
    )
    width, height, duration = extract_media_info(path)

    if send_type == "vm":
        thumb = await Gthumb02(bot, update, duration, path)
        if oversized:
            return await premium.send_large(
                bot, status.chat.id, "video_note", path,
                duration=duration, length=width, thumb=thumb, **common)
        return await status.reply_video_note(
            video_note=path, duration=duration, length=width, thumb=thumb, **common)
    if send_type == "audio" or extension in AUDIO_EXT and send_type == "auto":
        thumb = await Gthumb01(bot, update)
        text.pop("show_caption_above_media")
        if oversized:
            return await premium.send_large(
                bot, status.chat.id, "audio", path,
                duration=duration, thumb=thumb, **text, **common)
        return await status.reply_audio(
            audio=path, duration=duration, thumb=thumb, **text, **common)
    if options.get("upload_as_doc") and extension in VIDEO_EXT:
        thumb = await Gthumb02(bot, update, duration, path)
        if oversized:
            return await premium.send_large(
                bot, status.chat.id, "video", path,
                duration=duration, width=width, height=height,
                supports_streaming=True, thumb=thumb,
                has_spoiler=bool(options.get("spoiler")), **text, **common)
        return await status.reply_video(
            video=path, duration=duration, width=width, height=height,
            supports_streaming=True, thumb=thumb,
            has_spoiler=bool(options.get("spoiler")), **text, **common)
    thumb = await Gthumb01(bot, update)
    text.pop("show_caption_above_media")
    if oversized:
        return await premium.send_large(
            bot, status.chat.id, "document", path, thumb=thumb, **text, **common)
    return await status.reply_document(document=path, thumb=thumb, **text, **common)


async def deliver(bot, update, path, description, send_type, key, release=False):
    """Process a downloaded file according to the user's settings and send it."""
    user_id = update.from_user.id
    options = await db.get_user_data(user_id) or {}
    folder = os.path.dirname(path)

    if release:  # the filename cleaner would turn the dots into spaces
        options = {**options, "cleaner": False}
    cleaned = os.path.join(folder, clean_name(os.path.basename(path), options))
    if cleaned != path:
        os.replace(path, cleaned)
        path = cleaned

    files = [path]
    if options.get("unzip") and path.lower().endswith(".zip"):
        files = await asyncio.to_thread(unzip, path, os.path.join(folder, "unzipped"))
        send_type = "auto"

    for item in files:
        if key in CANCELLED:
            return
        extension = os.path.splitext(item)[1].lower()
        is_video = extension in VIDEO_EXT and send_type not in ("audio", "vm")
        if options.get("metadata") and extension in VIDEO_EXT | AUDIO_EXT:
            await set_metadata(item, options["metadata"], key)

        duration = extract_media_info(item)[2] if is_video else 0
        work = os.path.dirname(item)

        if is_video and options.get("sample") and duration > 30:
            sample = await make_sample(item, work, duration, key)
            if sample:
                await update.message.reply_video(
                    sample, caption="Sample video",
                    protect_content=bool(options.get("no_forward")),
                    has_spoiler=bool(options.get("spoiler")))

        default = html.escape(os.path.basename(item)) if release else description
        caption = build_caption(options.get("caption"), item, default)
        sent = await send_one(bot, update, item, caption, send_type, options, time.time())
        if sent is None:  # upload was cancelled
            return
        await copy_to_dumps(sent, options.get("dumps") or [])

        if is_video and options.get("screenshots") and duration > 5:
            shots = await make_screenshots(item, work, duration, key)
            if shots:
                await bot.send_media_group(
                    update.message.chat.id,
                    [InputMediaPhoto(shot, has_spoiler=bool(options.get("spoiler")))
                     for shot in shots],
                    protect_content=bool(options.get("no_forward")))
