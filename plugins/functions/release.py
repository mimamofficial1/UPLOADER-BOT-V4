"""Release style file names: Title.480p.YT.WEB.DL.Hindi.AAC2.0.H.264.Group.mp4"""
import json
import os
import re
import unicodedata

from plugins.functions.safety import run_command

GROUP = os.environ.get("RELEASE_GROUP", "Mrn_Officialx")
LANGUAGES = {
    "hi": "Hindi", "hin": "Hindi", "en": "English", "eng": "English",
    "ta": "Tamil", "tam": "Tamil", "te": "Telugu", "tel": "Telugu",
    "ml": "Malayalam", "mal": "Malayalam", "kn": "Kannada", "kan": "Kannada",
    "bn": "Bengali", "ben": "Bengali", "mr": "Marathi", "mar": "Marathi",
    "pa": "Punjabi", "pan": "Punjabi", "gu": "Gujarati", "guj": "Gujarati",
    "ur": "Urdu", "urd": "Urdu", "ja": "Japanese", "jpn": "Japanese",
    "ko": "Korean", "kor": "Korean",
}
VIDEO = {"h264": "H.264", "hevc": "H.265", "vp9": "VP9", "av1": "AV1"}
AUDIO = {"aac": "AAC", "opus": "Opus", "eac3": "DDP", "ac3": "DD", "mp3": "MP3"}
CHANNELS = {1: "1.0", 2: "2.0", 6: "5.1", 8: "7.1"}


def dotted(title, limit=100):
    """Turn a title into Dot.Separated.Words, keeping Hindi vowel signs."""
    title = title.replace("'", "").replace("’", "")
    text = "".join(
        c if c == "-" or unicodedata.category(c)[0] in "LMN" else " " for c in title)
    words = [w for w in text.split() if w.strip("-")]
    return ".".join(words)[:limit].strip(".-") or "Video"


def unique(items):
    return list(dict.fromkeys(i for i in items if i))


def build_name(title, streams, extension, height=None, source="WEB", language=None):
    videos = [s for s in streams if s.get("codec_type") == "video"
              and not s.get("disposition", {}).get("attached_pic")]
    audios = [s for s in streams if s.get("codec_type") == "audio"]
    parts = [dotted(title)]
    height = height or (videos[0].get("height") if videos else None)
    if height and not re.search(rf"\b{height}p\b", title):
        parts.append(f"{height}p")
    if source and source.upper() != "WEB":  # avoid WEB.WEB.DL when source is already "WEB"
        parts.append(source)
    parts.append("WEB.DL")

    languages = [LANGUAGES.get((a.get("tags") or {}).get("language", "").split("-")[0])
                 for a in audios]
    if not any(languages) and language:
        languages = [LANGUAGES.get(language.split("-")[0])]
    parts += unique(languages)
    if any(s.get("codec_type") == "subtitle" for s in streams):
        parts.append("ESub")
    if audios:
        codec = AUDIO.get(audios[0].get("codec_name"), str(audios[0].get("codec_name", "")).upper())
        parts.append(codec + CHANNELS.get(audios[0].get("channels"), ""))
    if videos:
        codec = videos[0].get("codec_name", "")
        parts.append(VIDEO.get(codec, codec.upper()))
    parts.append(GROUP)
    return ".".join(unique(parts)) + extension


async def release_rename(path, title, height=None, source="WEB", language=None):
    """Rename a downloaded video and return its new path."""
    code, output, _ = await run_command(
        ["ffprobe", "-v", "error", "-show_streams", "-of", "json", path], timeout=120)
    streams = json.loads(output).get("streams", []) if code == 0 and output else []
    extension = os.path.splitext(path)[1]
    if GROUP.lower() in title.lower():  # already a finished release name
        stem = title[:-len(extension)] if title.lower().endswith(extension.lower()) else title
        name = os.path.basename(stem.replace("/", ".")) + extension
    else:
        name = build_name(title, streams, extension, height, source, language)
    target = os.path.join(os.path.dirname(path), name)
    os.replace(path, target)
    return target
