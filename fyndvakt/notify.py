"""Push-notiser via ntfy.sh (gratis, ingen inloggning)."""
from __future__ import annotations

import logging
import os

import requests

log = logging.getLogger(__name__)

SERVER = os.environ.get("NTFY_SERVER", "https://ntfy.sh")


def send(title: str, message: str, click: str | None = None, image: str | None = None,
         app_url: str | None = None, priority: int = 3) -> None:
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        log.info("notis (ingen NTFY_TOPIC satt): %s | %s", title, message)
        return
    body = {"topic": topic, "title": title, "message": message, "priority": priority, "tags": ["shirt"]}
    if click:
        body["click"] = click
    if image:
        body["attach"] = image
    actions = []
    if click:
        actions.append({"action": "view", "label": "Öppna annonsen", "url": click})
    if app_url:
        actions.append({"action": "view", "label": "Alla träffar", "url": app_url})
    if actions:
        body["actions"] = actions
    try:
        r = requests.post(SERVER, json=body, timeout=15)
        if r.status_code >= 300:
            log.warning("ntfy: HTTP %s %s", r.status_code, r.text[:200])
    except Exception as e:  # noqa: BLE001
        log.warning("ntfy misslyckades: %s", e)
