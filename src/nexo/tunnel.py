"""Keep a temporary tunnel open while the TUI is running."""
import json
import os
import sys
import queue
import re
import subprocess
import threading
from contextlib import contextmanager
from urllib.error import HTTPError
from urllib.request import urlopen


@contextmanager
def quick_tunnel(port):
    process = subprocess.Popen(
        ["cloudflared", "tunnel", "--config", os.devnull, "--url", f"http://127.0.0.1:{port}"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    ready = queue.Queue()

    def monitor():
        for line in process.stdout:
            match = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com\b", line)
            if match:
                ready.put(match.group())
        ready.put(None)

    threading.Thread(target=monitor, daemon=True).start()
    try:
        if sys.stdout:
            print("Opening temporary HTTPS tunnel…", flush=True)
        try:
            address = ready.get(timeout=45)
        except queue.Empty:
            raise ValueError("Cloudflare did not return a URL within 45 seconds") from None
        if not address:
            raise ValueError("cloudflared exited before the tunnel opened")
        yield address
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def check_route(base, instance):
    try:
        with urlopen(base.rstrip("/") + "/health", timeout=4) as response:
            payload = json.loads(response.read(4096))
        if isinstance(payload, dict) and payload.get("instance") == instance:
            return "Public route verified"
        return "Public route reaches another service"
    except HTTPError as error:
        code = error.code
        error.close()
        return f"Public check: HTTP {code}"
    except (OSError, ValueError):
        return "Public check failed (DNS, TLS or network)"
