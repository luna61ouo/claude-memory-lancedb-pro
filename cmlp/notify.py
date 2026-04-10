"""Optional notification adapters.

Currently supports Discord webhooks. Set CMLP_DISCORD_WEBHOOK to enable.
"""

import json
import urllib.request

from cmlp import DISCORD_WEBHOOK_URL


def send_discord(message: str, username: str | None = None) -> bool:
    """Send a plain text message to a Discord webhook.

    Returns True on 2xx response, False on any failure (silent — caller can
    decide whether to log).
    """
    if not DISCORD_WEBHOOK_URL:
        return False

    payload: dict = {"content": message[:2000]}  # Discord 2000-char limit
    if username:
        payload["username"] = username

    body = json.dumps(payload).encode()
    req = urllib.request.Request(
        DISCORD_WEBHOOK_URL,
        data=body,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False
