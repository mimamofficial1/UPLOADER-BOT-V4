import asyncio
import ipaddress
import logging
import os
import re
import signal
import socket
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

CANCELLED = set()
PROCESSES = {}


def task_key(message):
    return f"{message.chat.id}_{message.id}"


def safe_filename(name, default="file"):
    """Return a basename that cannot leave the download folder."""
    name = os.path.basename(str(name or "").replace("\\", "/"))
    name = re.sub(r"[\x00-\x1f]", "", name).strip().lstrip(".-")
    if not name:
        return default
    stem, ext = os.path.splitext(name)
    ext = ext[:16]
    stem = stem.encode()[:180].decode(errors="ignore")
    return stem + ext


async def is_public_url(url):
    """Allow only http(s) URLs that resolve to public addresses."""
    try:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return False
        loop = asyncio.get_running_loop()
        infos = await loop.getaddrinfo(parsed.hostname, None, type=socket.SOCK_STREAM)
        return all(ipaddress.ip_address(i[4][0].split("%")[0]).is_global for i in infos)
    except (OSError, ValueError):
        return False


PIXELDRAIN_SHARE = re.compile(
    r"^https?://(pixeldrain\.(?:com|dev))/[ul]/([A-Za-z0-9]+)/?(?:\?.*)?$"
)


def rewrite_known_host(url):
    """Turn a share-page link from a known host into its direct-download
    link, for hosts whose share page isn't itself a downloadable file
    (so yt-dlp's generic extractor can't resolve it and gets confused)."""
    match = PIXELDRAIN_SHARE.match(url or "")
    if match:
        host, file_id = match.groups()
        return f"https://{host}/api/file/{file_id}?download"
    return url


def kill_process(process):
    if process.returncode is None:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


async def run_command(command, key=None, timeout=3600, on_line=None):
    """Run a command; it can be cancelled through its task key.

    When on_line is given, it is awaited with each decoded stdout line as
    the process runs (for yt-dlp's live "[download] 12.3% of ..." lines),
    instead of only returning output once the process finishes.
    """
    process = await asyncio.create_subprocess_exec(
        *command,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
    )
    if key:
        PROCESSES[key] = process

    async def drain_stderr():
        data = await process.stderr.read()
        return data.decode(errors="replace").strip()

    async def stream_stdout():
        chunks = []
        total = 0
        async for raw in process.stdout:
            line = raw.decode(errors="replace")
            if on_line:
                try:
                    await on_line(line)
                except Exception:
                    logger.debug("on_line callback failed", exc_info=True)
            total += len(line)
            if total < 20000:  # keep only enough to report a useful error
                chunks.append(line)
        return "".join(chunks).strip()

    try:
        if on_line:
            stdout, stderr = await asyncio.wait_for(
                asyncio.gather(stream_stdout(), drain_stderr()), timeout)
        else:
            raw_stdout, raw_stderr = await asyncio.wait_for(process.communicate(), timeout)
            stdout = raw_stdout.decode(errors="replace").strip()
            stderr = raw_stderr.decode(errors="replace").strip()
    except asyncio.TimeoutError:
        kill_process(process)
        await process.wait()
        return 1, "", "Timed out"
    finally:
        PROCESSES.pop(key, None)
    await process.wait()
    return process.returncode, stdout, stderr
