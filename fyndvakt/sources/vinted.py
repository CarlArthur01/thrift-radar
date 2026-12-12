"""Vinted via det inofficiella sök-API:t som vinted.se själv använder.

Vinted skyddar sig med Datadome/Cloudflare. Vi använder curl_cffi som
efterliknar en riktig Chrome-webbläsare och hämtar först en sessionskaka
från startsidan. Från molnservrar kan det ändå blockeras; då loggas det
och de andra källorna fortsätter som vanligt.
"""
from __future__ import annotations

import logging
import os
import time

from curl_cffi import requests as creq

from ..models import Item, Reference

log = logging.getLogger(__name__)

BASE = os.environ.get("VINTED_BASE", "https://www.vinted.se")


class VintedSource:
    name = "vinted"

    def __init__(self) -> None:
        self.s = creq.Session(impersonate="chrome")
        self.s.headers.update({"Accept-Language": "sv-SE,sv;q=0.9,en;q=0.8"})
        self._ready = False
        self.blocked = False

    def _warmup(self) -> None:
        if self._ready:
            return
        r = self.s.get(BASE + "/", timeout=30)
        log.info("vinted startsida: HTTP %s, kakor: %s", r.status_code, list(self.s.cookies.keys()))
        if r.status_code >= 400:
            self.blocked = True
        self._ready = True

    def search(self, ref: Reference, query: str) -> list[Item]:
        if self.blocked:
            return []
        self._warmup()
        if self.blocked:
            return []
        params = {
            "search_text": query,
            "order": "newest_first",
            "per_page": 96,
            "page": 1,
            "currency": "SEK",
        }
        if ref.min_price is not None:
            params["price_from"] = int(ref.min_price)
        if ref.max_price is not None:
            params["price_to"] = int(ref.max_price)
        for attempt in range(2):
            r = self.s.get(
                BASE + "/api/v2/catalog/items",
                params=params,
                headers={"Accept": "application/json, text/plain, */*", "Referer": BASE + "/catalog"},
                timeout=30,
            )
            if r.status_code == 401 and attempt == 0:
                # Kakan har gått ut; hämta en ny.
                self._ready = False
                self._warmup()
                continue
            break
        if r.status_code != 200:
            log.warning("vinted: HTTP %s för '%s' (troligen blockerad)", r.status_code, query)
            if r.status_code in (403, 429):
                self.blocked = True
            return []
        data = r.json()
        items = []
        for it in data.get("items", []):
            items.append(self._parse(it))
        time.sleep(1.0)
        return [i for i in items if i]

    @staticmethod
    def _parse(it: dict) -> Item | None:
        try:
            price = it.get("price")
            currency = "SEK"
            if isinstance(price, dict):
                currency = price.get("currency_code") or currency
                price = price.get("amount")
            price = float(price) if price not in (None, "") else None
            photo = it.get("photo") or {}
            img = None
            for th in photo.get("thumbnails") or []:
                if th.get("type") in ("thumb310x430", "thumb428x624"):
                    img = th.get("url")
            img = img or photo.get("url")
            url = it.get("url") or f"{BASE}/items/{it['id']}"
            if url.startswith("/"):
                url = BASE + url
            return Item(
                source="vinted",
                id=str(it["id"]),
                title=it.get("title", ""),
                price=price,
                currency=currency,
                url=url,
                image_url=img,
                brand=it.get("brand_title") or "",
                size=it.get("size_title") or "",
                extra=it.get("status") or "",
            )
        except Exception as e:  # noqa: BLE001
            log.debug("vinted: kunde inte läsa annons: %s", e)
            return None
