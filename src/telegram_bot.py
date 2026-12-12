"""Send-only Telegram notifications through the Bot API. Without a token and chat id, messages are logged."""

from __future__ import annotations

import http.client
import json
import logging
import urllib.request
from typing import Protocol

from src.config import Settings

log = logging.getLogger(__name__)

API = "https://api.telegram.org/bot{token}/sendMessage"
MAX_LENGTH = 4096  # Telegram's limit per message


class Notifier(Protocol):
    def send(self, text: str) -> bool: ...


class LogNotifier:
    """Used when Telegram is not configured: the message only goes to the log."""

    def send(self, text: str) -> bool:
        log.info("telegram disabled, message:\n%s", text)
        return False


class TelegramNotifier:
    def __init__(self, token: str, chat_id: str, timeout_s: float = 15.0) -> None:
        self._url = API.format(token=token)
        self._chat_id = chat_id
        self._timeout = timeout_s

    def send(self, text: str) -> bool:
        """Send one plain-text message; failures are logged, never raised, so a run never dies on them."""
        body = json.dumps({"chat_id": self._chat_id, "text": text[:MAX_LENGTH]}).encode("utf-8")
        request = urllib.request.Request(self._url, data=body, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                ok = bool(json.loads(response.read().decode("utf-8")).get("ok"))
        except (OSError, http.client.HTTPException, ValueError) as exc:  # URLError is an OSError
            log.error("telegram send failed: %s", exc)  # the URL holds the token, so it is never logged
            return False
        if not ok:
            log.error("telegram rejected the message")
        return ok


def create_notifier(settings: Settings) -> Notifier:
    env = settings.env
    if env.telegram_token is None or not env.chat_id:
        log.warning("TELEGRAM_TOKEN or CHAT_ID not set: messages are only logged")
        return LogNotifier()
    return TelegramNotifier(env.telegram_token.get_secret_value(), env.chat_id)
