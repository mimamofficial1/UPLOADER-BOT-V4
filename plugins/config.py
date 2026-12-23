import os
from os import environ, getenv
import logging

logging.basicConfig(
    format='%(name)s - %(levelname)s - %(message)s',
    handlers=[logging.FileHandler('log.txt'),
              logging.StreamHandler()],
    level=logging.INFO
)

class Config(object):
    
    BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
    API_ID = int(os.environ.get("API_ID") or 0)
    API_HASH = os.environ.get("API_HASH", "")
    
    DOWNLOAD_LOCATION = "./DOWNLOADS"

    # Premium relay: a second, logged-in user account that uploads files
    # larger than the normal 2GB Bot API limit. Optional — leave SESSION_STRING
    # empty to keep the bot at the standard 2GB limit.
    SESSION_STRING = os.environ.get("SESSION_STRING", "")
    PREMIUM_RELAY_CHAT = int(os.environ.get("PREMIUM_RELAY_CHAT") or 0)
    BOT_API_FILE_SIZE = 2 * 1000 * 1000 * 1000  # hard Bot API ceiling
    PREMIUM_FILE_SIZE = 4 * 1000 * 1000 * 1000  # Telegram Premium ceiling
    TG_MAX_FILE_SIZE = PREMIUM_FILE_SIZE if (SESSION_STRING and PREMIUM_RELAY_CHAT) else BOT_API_FILE_SIZE
    MAX_FILE_SIZE = TG_MAX_FILE_SIZE
    FREE_USER_MAX_FILE_SIZE = TG_MAX_FILE_SIZE

    # Custom (premium) emoji: {"check": "5280728768921487305", ...}. Optional —
    # leave PREMIUM_EMOJI empty to use plain emoji everywhere.
    import json as _json
    try:
        PREMIUM_EMOJI = _json.loads(os.environ.get("PREMIUM_EMOJI") or "{}")
    except ValueError:
        PREMIUM_EMOJI = {}
    CHUNK_SIZE = int(os.environ.get("CHUNK_SIZE", 128))
    DEF_THUMB_NAIL_VID_S = os.environ.get("DEF_THUMB_NAIL_VID_S", "https://placehold.it/90x90")
    HTTP_PROXY = os.environ.get("HTTP_PROXY", "")
    
    OUO_IO_API_KEY = ""
    MAX_MESSAGE_LENGTH = 4096
    PROCESS_MAX_TIMEOUT = 3600
    DEF_WATER_MARK_FILE = "@UploaderXNTBot"

    ADMIN = set(
        int(x) for x in environ.get("ADMIN", "").split()
        if x.isdigit()
    )

    BANNED_USERS = set(
        int(x) for x in environ.get("BANNED_USERS", "").split()
        if x.isdigit()
    )

    DATABASE_URL = os.environ.get("DATABASE_URL", "")

    LOG_CHANNEL = int(os.environ.get("LOG_CHANNEL") or 0)
    LOGGER = logging
    OWNER_ID = int(os.environ.get("OWNER_ID") or 0)
    SESSION_NAME = "UploaderXNTBot"
    UPDATES_CHANNEL = os.environ.get("UPDATES_CHANNEL", "")

    TG_MIN_FILE_SIZE = 2194304000
    BOT_USERNAME = os.environ.get("BOT_USERNAME", "")
    ADL_BOT_RQ = {}

    # Set False off else True
    TRUE_OR_FALSE = os.environ.get("TRUE_OR_FALSE", "").lower() == "true"

    # Shortlink settings
    SHORT_DOMAIN = environ.get("SHORT_DOMAIN", "")
    SHORT_API = environ.get("SHORT_API", "")

    # Verification video link
    VERIFICATION = os.environ.get("VERIFICATION", "")

    
