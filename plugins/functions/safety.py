import asyncio
import ipaddress
import os
import re
import signal
import socket
from urllib.parse import urlparse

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


def kill_process(process):
    if process.returncode is None:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


async def run_command(command, key=None, timeout=3600):
    """Run a command; it can be cancelled through its task key."""
    process = await asyncio.create_subprocess_exec(
        *command,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
    )
    if key:
        PROCESSES[key] = process
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout)
    except asyncio.TimeoutError:
        kill_process(process)
        await process.wait()
        return 1, "", "Timed out"
    finally:
        PROCESSES.pop(key, None)
    return (
        process.returncode,
        stdout.decode(errors="replace").strip(),
        stderr.decode(errors="replace").strip(),
    )
