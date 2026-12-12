"""Tradera via det officiella API:t (gratis utvecklarnyckel).

Kräver miljövariablerna TRADERA_APP_ID och TRADERA_APP_KEY (läggs som
hemliga nycklar i GitHub). Saknas de hoppas Tradera över.
"""
from __future__ import annotations

import json
import logging
import os

import requests

from ..models import Item, Reference

log = logging.getLogger(__name__)

BASE = "https://api.tradera.com/v4"


def _get(d: dict, *names):
    """Hämta första fältet som finns, oavsett camelCase/PascalCase."""
    for n in names:
        for k in (n, n[0].upper() + n[1:]):
            if k in d and d[k] not in (None, ""):
                return d[k]
    return None


class TraderaSource:
    name = "tradera"

    def __init__(self) -> None:
        self.app_id = os.environ.get("TRADERA_APP_ID", "").strip()
        self.app_key = os.environ.get("TRADERA_APP_KEY", "").strip()
        self.s = requests.Session()
        self.s.headers.update({"X-App-Id": self.app_id, "X-App-Key": self.app_key, "Accept": "application/json"})
        self._logged_sample = False
        if not self.enabled:
            log.info("tradera: ingen API-nyckel satt, hoppar över")

    @property
    def enabled(self) -> bool:
        return bool(self.app_id and self.app_key)

    def search(self, ref: Reference, query: str) -> list[Item]:
        if not self.enabled:
            return []
        r = self.s.get(
            BASE + "/search",
            params={"query": query, "categoryId": 0, "pageNumber": 1, "orderBy": "StartDateDescending"},
            timeout=30,
        )
        if r.status_code != 200:
            log.warning("tradera: HTTP %s: %s", r.status_code, r.text[:300])
            return []
        data = r.json()
        items = _get(data, "items") or []
        if items and not self._logged_sample:
            log.info("tradera exempel: %s", json.dumps(items[0], ensure_ascii=False)[:1200])
            self._logged_sample = True
        out = []
        for it in items:
            item = self._parse(it)
            if not item:
                continue
            if ref.min_price is not None and item.price is not None and item.price < ref.min_price:
                continue
            if ref.max_price is not None and item.price is not None and item.price > ref.max_price:
                continue
            out.append(item)
        return out

    @staticmethod
    def _parse(it: dict) -> Item | None:
        try:
            item_id = str(_get(it, "id"))
            price = _get(it, "buyItNowPrice", "nextBid", "maxBid", "price")
            if isinstance(price, dict):
                price = _get(price, "price", "amount")
            imgs = _get(it, "imageLinks") or []
            img = None
            if imgs:
                first = imgs[0]
                img = first if isinstance(first, str) else _get(first, "url", "link")
            img = img or _get(it, "thumbnailLink")
            url = _get(it, "itemUrl", "itemLink", "url") or f"https://www.tradera.com/item/{item_id}"
            return Item(
                source="tradera",
                id=item_id,
                title=str(_get(it, "shortDescription", "title") or "Tradera-annons"),
                price=float(price) if price is not None else None,
                currency="SEK",
                url=url,
                image_url=img,
                extra=str(_get(it, "itemType") or ""),
            )
        except Exception as e:  # noqa: BLE001
            log.debug("tradera: kunde inte läsa annons: %s", e)
            return None
