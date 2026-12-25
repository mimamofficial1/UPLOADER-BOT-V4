"""Quality selector: pick video, audio and subtitle tracks, then download."""
import html
import json
import logging
import os
import shlex
import re
import shutil
import time

from pyrogram import Client, enums, errors, filters
from pyrogram.types import CopyTextButton, InlineKeyboardButton, InlineKeyboardMarkup

from plugins.config import Config
from plugins.cookies import COOKIES_FILE
from plugins.functions.display_progress import humanbytes
from plugins.functions.pipeline import deliver
from plugins.functions.ran_text import random_char
from plugins.functions.release import release_rename
from plugins.functions.forcesub import handle_force_subscribe
from plugins.functions.safety import CANCELLED, is_public_url, run_command, safe_filename, task_key
from plugins.functions.verify import check_verification
from plugins.database.add import AddUser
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
        chosen = {h: sum(menu["videos"][i]["height"] == h for i in menu["v"]) for h in heights}
        rows = grid([button(f"✅ {h}p · {chosen[h]}/{n}" if h in picked else f"🎞 {h}p · {n}",
                            f"s:view:{h}") for h, n in heights.items()])
        extra = []
        if menu["audios"]:
            total = len(menu["audios"])
            label = f"✅ Audio · {len(menu['a'])}/{total}" if menu["a"] else f"🎧 Audio · {total}"
            extra.append(button(label, "s:view:a"))
        if menu["subs"]:
            extra.append(button(f"💬 Subtitles · {len(menu['subs'])}", "s:view:t"))
        if extra:
            rows.append(extra)
        clear = menu["v"] or menu["a"] or menu["t"]
        rows.append([button("⭐ Best of each", "s:best"),
                     button("🚫 Clear", "s:clear") if clear else button("☑️ Select all", "s:all")])
        rows.append([button("❌ Cancel", "s:close", RED), button("⬇️ Download", "s:go", BLUE)])
        rows.append([button("⚙️ Settings", "s:settings", BLUE)])
        if menu.get("more"):
            rows.append([button("📋 Command", "s:command", BLUE), button("🏷 Title", "s:title", BLUE),
                         button("🖼 Cover", "s:cover", BLUE), button("▴", "s:more", BLUE)])
        else:
            rows.append([button("📋 Get Full EXT ▾", "s:more", BLUE)])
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


def full_command(menu):
    """The /ext command for this link. Logins and proxies are never included."""
    command = f"/ext {shlex.quote(menu['url'])} -f {shlex.quote(menu['title'])}"
    if menu.get("cover"):
        command += f" --img {shlex.quote(menu['cover'])}"
    return command


async def show_menu(message, info, url, username=None, password=None, file_name=None):
    """Return False when there is no resolution to choose from."""
    videos, audios, subs = parse_tracks(info)
    if not videos:
        return False
    title = (file_name or info.get("title") or "video").strip()
    menu = dict(user=message.from_user.id, url=url, username=username, password=password,
                title=title, cover=info.get("thumbnail"),
                language=info.get("language"),
                source="YT" if str(info.get("extractor", "")).startswith("youtube") else "WEB", more=False, videos=videos, audios=audios, subs=subs,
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
    command = ["yt-dlp", "--newline", "--concurrent-fragments", "8", "--downloader", "aria2c",
            "--downloader-args", "aria2c:-x8 -s8 -k1M", "--no-warnings", "--no-playlist",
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


YTDLP_PROGRESS = re.compile(
    r"\[download\]\s+(\d+\.?\d*)%.*?of\s+~?\s*([\d.]+\s*\wi?B).*?at\s+([\d.]+\s*\wi?B/s|Unknown speed)"
)


def progress_reporter(message, key, min_interval=4):
    """Returns an on_line callback that edits `message` with the bracket
    progress bar whenever yt-dlp prints a new [download] percentage line."""
    state = {"last": 0.0}

    async def on_line(line):
        match = YTDLP_PROGRESS.search(line)
        if not match or key in CANCELLED:
            return
        now = time.time()
        if now - state["last"] < min_interval:
            return
        state["last"] = now
        percent = float(match.group(1))
        filled = int(percent // 10)
        bar = "■" * filled + "░" * (10 - filled)
        speed = match.group(3)
        text = (
            f"**Downloading:** {percent:.1f}%\n\n[{bar}]\n\n"
            f"➪🚀Speed: {speed}\n➪📁Size: {match.group(2)}"
        )
        try:
            await message.edit_text(
                text, reply_markup=InlineKeyboardMarkup(
                    [[button("⛔ Cancel", f"cancel_download+{key}", RED)]]))
        except Exception:
            pass

    return on_line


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
                build_command(menu, video, output), key, Config.PROCESS_MAX_TIMEOUT,
                on_line=progress_reporter(query.message, key))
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
            if video:
                path = await release_rename(
                    path, menu["title"], video["height"], menu.get("source", "WEB"),
                    menu.get("language"))
            await deliver(bot, query, path, html.escape(menu["title"][:900]),
                          "auto" if video else "audio", key, release=bool(video))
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
    if query.data == "s:hide":
        await query.answer()
        return await query.message.delete()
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
    elif action == "clear":
        menu["v"], menu["a"], menu["t"] = set(), set(), set()
    elif action == "more":
        menu["more"] = not menu["more"]
    elif action == "command":
        await query.answer()
        command = full_command(menu)
        buttons = [button("❌ Close", "s:hide", RED)]
        if len(command) <= 256:
            buttons.insert(0, InlineKeyboardButton("📋 Copy", copy_text=CopyTextButton(text=command)))
        return await query.message.reply_text(
            "📋 <b>FULL /ext COMMAND</b>\n\n"
            f"<blockquote expandable><code>{html.escape(command[:3500])}</code></blockquote>",
            parse_mode=enums.ParseMode.HTML, reply_markup=InlineKeyboardMarkup([buttons]))
    elif action == "title":
        await query.answer()
        return await query.message.reply_text(
            f"<code>{html.escape(menu['title'][:1000])}</code>", parse_mode=enums.ParseMode.HTML)
    elif action == "cover":
        if not menu.get("cover"):
            return await query.answer("No cover found.", show_alert=True)
        await query.answer()
        try:
            return await query.message.reply_photo(menu["cover"])
        except errors.RPCError:
            return await query.message.reply_text(menu["cover"])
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


def parse_ext(text):
    """Return (url, file_name, cover) from an /ext command."""
    parts = shlex.split(text)[1:]
    url = file_name = cover = None
    while parts:
        part = parts.pop(0)
        if part == "-f" and parts:
            file_name = parts.pop(0)
        elif part == "--img" and parts:
            cover = parts.pop(0)
        elif url is None and part.startswith(("http://", "https://")):
            url = part
        else:
            raise ValueError(part)
    if not url:
        raise ValueError("missing URL")
    return url, file_name, cover


async def run_ext(bot, message):
    await AddUser(bot, message)
    if await handle_force_subscribe(bot, message) == 400:
        return
    user_id = message.from_user.id
    if (Config.TRUE_OR_FALSE and user_id != Config.OWNER_ID
            and not await check_verification(bot, user_id)):
        return await message.reply_text("Please verify first by sending a normal link.")
    try:
        url, file_name, cover = parse_ext(message.text)
    except ValueError:
        return await message.reply_text("Usage: /ext 'URL' -f 'File name' --img 'Image URL'")
    if not await is_public_url(url):
        return await message.reply_text("Invalid or unsupported URL.")

    status = await message.reply_text("Processing your link ⌛", quote=True)
    command = ["yt-dlp", "--concurrent-fragments", "8", "--downloader", "aria2c",
            "--downloader-args", "aria2c:-x8 -s8 -k1M", "--no-warnings", "--no-playlist", "--js-runtimes", "deno",
               "--remote-components", "ejs:github", "-j"]
    if Config.HTTP_PROXY:
        command += ["--proxy", Config.HTTP_PROXY]
    if os.path.exists(COOKIES_FILE):
        command += ["--cookies", COOKIES_FILE]
    code, output, error = await run_command(command + ["--", url], timeout=300)
    if code != 0 or not output:
        return await status.edit_text(f"Could not read the link:\n{error[-1500:]}")
    info = json.loads(output.split("\n")[0])
    if cover and await is_public_url(cover):
        info["thumbnail"] = cover
    if await show_menu(message, info, url, file_name=file_name):
        await status.delete()
    else:
        await status.edit_text("No video qualities found for this link.")


@Client.on_message(filters.private & filters.command("ext"), group=-1)
async def ext_command(bot, message):
    await run_ext(bot, message)
    message.stop_propagation()
