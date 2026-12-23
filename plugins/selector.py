"""Quality selector: pick video, audio and subtitle tracks, then download."""
import html
import logging
import os
import shutil

from pyrogram import Client, enums, errors, filters
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from plugins.config import Config
from plugins.cookies import COOKIES_FILE
from plugins.functions.display_progress import humanbytes
from plugins.functions.pipeline import deliver
from plugins.functions.ran_text import random_char
from plugins.functions.safety import CANCELLED, run_command, safe_filename, task_key
from plugins.settings.settings import OpenSettings

logger = logging.getLogger(__name__)

MENUS = {}
BUSY = set()
MAX_MENUS = 200
MAX_JOBS = 12
GREEN = enums.ButtonStyle.SUCCESS
BLUE = enums.ButtonStyle.PRIMARY
RED = enums.ButtonStyle.DANGER


def has(codec):
    return codec not in (None, "none")


def size_of(fmt):
    return fmt.get("filesize") or fmt.get("filesize_approx") or 0


def parse_tracks(info):
    videos, audios = [], []
    for fmt in info.get("formats") or []:
        if fmt.get("ext") == "mhtml" or not fmt.get("format_id"):
            continue
        if fmt.get("vcodec") != "none" and fmt.get("height"):
            videos.append(fmt)
        elif has(fmt.get("acodec")) and fmt.get("vcodec") == "none":
            audios.append(fmt)
    videos.sort(key=lambda f: (f["height"], size_of(f), f.get("tbr") or 0), reverse=True)
    audios.sort(key=lambda f: (f.get("abr") or f.get("tbr") or 0), reverse=True)
    subs = sorted(k for k in (info.get("subtitles") or {}) if k != "live_chat")
    return videos, audios[:20], subs[:30]


def button(text, data, style=GREEN):
    return InlineKeyboardButton(text, callback_data=data, style=style)


def grid(buttons, width=2):
    return [buttons[i:i + width] for i in range(0, len(buttons), width)]


def video_label(fmt):
    size = humanbytes(size_of(fmt)) if size_of(fmt) else "?"
    codec = (fmt.get("vcodec") or "").split(".")[0]
    fps = f" {int(fmt['fps'])}fps" if fmt.get("fps") else ""
    return f"{fmt['height']}p {fmt.get('ext', '')} {codec}{fps} · {size}"


def audio_label(fmt):
    size = humanbytes(size_of(fmt)) if size_of(fmt) else "?"
    language = fmt.get("language") or ""
    return f"{language} {fmt.get('ext', '')} {int(fmt.get('abr') or fmt.get('tbr') or 0)}k · {size}".strip()


def mark(selected, value, text):
    return f"{'✅ ' if value in selected else ''}{text}"


def keyboard(menu):
    view = menu["view"]
    if view == "main":
        heights = {}
        for fmt in menu["videos"]:
            heights[fmt["height"]] = heights.get(fmt["height"], 0) + 1
        picked = {menu["videos"][i]["height"] for i in menu["v"]}
        rows = grid([button(f"{'✅' if h in picked else '🎞'} {h}p · {n}", f"s:view:{h}")
                     for h, n in heights.items()])
        extra = []
        if menu["audios"]:
            extra.append(button(f"🎧 Audio · {len(menu['audios'])}", "s:view:a"))
        if menu["subs"]:
            extra.append(button(f"💬 Subtitles · {len(menu['subs'])}", "s:view:t"))
        if extra:
            rows.append(extra)
        rows.append([button("⭐ Best of each", "s:best"), button("☑️ Select all", "s:all")])
        rows.append([button("❌ Cancel", "s:close", RED), button("⬇️ Download", "s:go", BLUE)])
        rows.append([button("⚙️ Settings", "s:settings", BLUE)])
        rows.append([button("📋 Get Full EXT", "s:ext", BLUE)])
        return InlineKeyboardMarkup(rows)

    if view == "a":
        rows = [[button(mark(menu["a"], i, audio_label(f)), f"s:a:{i}")]
                for i, f in enumerate(menu["audios"])]
    elif view == "t":
        rows = grid([button(mark(menu["t"], i, lang), f"s:t:{i}")
                     for i, lang in enumerate(menu["subs"])], 3)
    else:
        rows = [[button(mark(menu["v"], i, video_label(f)), f"s:v:{i}")]
                for i, f in enumerate(menu["videos"]) if f["height"] == int(view)]
    rows.append([button("🔙 Back", "s:view:main", BLUE)])
    return InlineKeyboardMarkup(rows)


async def show_menu(message, info, url, username=None, password=None, file_name=None):
    """Return False when there is no resolution to choose from."""
    videos, audios, subs = parse_tracks(info)
    if not videos:
        return False
    title = (file_name or info.get("title") or "video").strip()
    menu = dict(user=message.from_user.id, url=url, username=username, password=password,
                title=title, videos=videos, audios=audios, subs=subs,
                v=set(), a=set(), t=set(), view="main")
    sent = await message.reply_text(
        f"<b>{html.escape(title[:200])}</b>\n\nChoose quality, then tap Download. "
        "If you pick no audio, the best audio is added automatically.",
        reply_markup=keyboard(menu), parse_mode=enums.ParseMode.HTML, quote=True)
    MENUS[task_key(sent)] = menu
    while len(MENUS) > MAX_MENUS:
        MENUS.pop(next(iter(MENUS)))
    return True


def build_command(menu, video, output):
    """yt-dlp command for one video format, or one audio format if video is None."""
    audios = [menu["audios"][i] for i in sorted(menu["a"])]
    command = ["yt-dlp", "--no-warnings", "--no-playlist",
               "--js-runtimes", "deno", "--remote-components", "ejs:github",
               "--max-filesize", str(Config.TG_MAX_FILE_SIZE), "-o", output]
    if video is None:
        selector = menu["job_audio"]
    else:
        vid = video["format_id"]
        if audios:
            selector = "+".join([vid] + [a["format_id"] for a in audios])
        elif has(video.get("acodec")):
            selector = vid
        else:
            selector = f"{vid}+bestaudio[ext=m4a]/{vid}+bestaudio/{vid}"
        langs = [menu["subs"][i] for i in sorted(menu["t"])]
        if len(audios) > 1 or (audios and has(video.get("acodec"))):
            command.append("--audio-multistreams")
        container = "mkv" if len(audios) > 1 or langs else "mp4/mkv"
        command += ["--merge-output-format", container]
        if langs:
            command += ["--write-subs", "--sub-langs", ",".join(langs), "--embed-subs"]
    command += ["-f", selector]
    if Config.HTTP_PROXY:
        command += ["--proxy", Config.HTTP_PROXY]
    if menu["username"]:
        command += ["--username", menu["username"]]
    if menu["password"]:
        command += ["--password", menu["password"]]
    if os.path.exists(COOKIES_FILE):
        command += ["--cookies", COOKIES_FILE]
    return command + ["--", menu["url"]]


async def set_status(message, text, key=None):
    markup = None
    if key:
        markup = InlineKeyboardMarkup(
            [[button("⛔ Cancel", f"cancel_download+{key}", RED)]])
    try:
        await message.edit_text(text[:4000], reply_markup=markup)
    except errors.MessageNotModified:
        pass


async def download_jobs(bot, query, menu, key):
    videos = [menu["videos"][i] for i in sorted(menu["v"])]
    audios = [menu["audios"][i] for i in sorted(menu["a"])]
    jobs = [(v, None) for v in videos] or [(None, a) for a in audios]
    failed = []
    stem = os.path.splitext(safe_filename(menu["title"]))[0].replace("%", "_")[:80]

    for number, (video, audio) in enumerate(jobs, 1):
        if key in CANCELLED:
            break
        label = video_label(video) if video else audio_label(audio)
        await set_status(query.message, f"📥 {number}/{len(jobs)}: {label}", key)
        folder = os.path.abspath(os.path.join(
            Config.DOWNLOAD_LOCATION, f"{menu['user']}{random_char(8)}"))
        os.makedirs(folder, exist_ok=True)
        try:
            tag = f"{video['height']}p" if video else "audio"
            if audio:
                menu["job_audio"] = audio["format_id"]
            output = os.path.join(folder, f"{stem}_{tag}.%(ext)s")
            code, _, error = await run_command(
                build_command(menu, video, output), key, Config.PROCESS_MAX_TIMEOUT)
            if key in CANCELLED:
                break
            files = [os.path.join(folder, f) for f in os.listdir(folder)
                     if not f.endswith((".part", ".ytdl", ".vtt", ".srt"))]
            if code != 0 or not files:
                logger.error("yt-dlp failed: %s", error[-500:])
                failed.append(f"{label}: {error[-200:] or 'no file downloaded'}")
                continue
            path = max(files, key=os.path.getsize)
            if os.path.getsize(path) > Config.TG_MAX_FILE_SIZE:
                failed.append(f"{label}: larger than the upload limit")
                continue
            await deliver(bot, query, path, html.escape(menu["title"][:900]),
                          "auto" if video else "audio", key)
        except Exception as error:
            logger.exception("Job failed")
            failed.append(f"{label}: {error}")
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    if key in CANCELLED:
        await set_status(query.message, "Cancelled.")
    elif failed:
        await set_status(query.message, "Finished with errors:\n" + "\n".join(failed))
    else:
        await set_status(query.message, "✅ Done.")


async def handle(bot, query):
    key = task_key(query.message)
    menu = MENUS.get(key)
    if not menu:
        return await query.answer("Menu expired. Send the link again.", show_alert=True)
    if query.from_user.id != menu["user"]:
        return await query.answer("Not your link.", show_alert=True)
    parts = query.data.split(":")
    action = parts[1]

    if action == "view":
        menu["view"] = parts[2]
    elif action in ("v", "a", "t"):
        menu[action] ^= {int(parts[2])}
    elif action == "best":
        best = {}
        for index, fmt in enumerate(menu["videos"]):
            best.setdefault(fmt["height"], index)
        menu["v"] = set(best.values())
    elif action == "all":
        everything = set(range(len(menu["videos"])))
        menu["v"] = set() if menu["v"] == everything else everything
    elif action == "close":
        MENUS.pop(key, None)
        await query.answer()
        return await query.message.delete()
    elif action == "settings":
        await query.answer()
        reply = await query.message.reply_text("...")
        return await OpenSettings(reply)
    elif action == "ext":
        await query.answer()
        lines = [f"{f['format_id']}: {video_label(f)}" for f in menu["videos"]]
        lines += [f"{f['format_id']}: {audio_label(f)}" for f in menu["audios"]]
        return await query.message.reply_text("\n".join(lines)[:4000])
    elif action == "go":
        count = len(menu["v"]) or len(menu["a"])
        if not count:
            return await query.answer("Select a quality first.", show_alert=True)
        if count > MAX_JOBS:
            return await query.answer(f"Select at most {MAX_JOBS}.", show_alert=True)
        if menu["user"] in BUSY:
            return await query.answer("Wait for your current download.", show_alert=True)
        await query.answer("Starting...")
        BUSY.add(menu["user"])
        CANCELLED.discard(key)
        MENUS.pop(key, None)
        try:
            return await download_jobs(bot, query, menu, key)
        finally:
            BUSY.discard(menu["user"])
            CANCELLED.discard(key)

    await query.answer()
    try:
        await query.message.edit_reply_markup(keyboard(menu))
    except errors.MessageNotModified:
        pass


@Client.on_callback_query(filters.regex(r"^s:"), group=-1)
async def selector_callback(bot, query):
    await handle(bot, query)
    query.stop_propagation()
