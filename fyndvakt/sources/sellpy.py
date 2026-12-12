"""Sellpy via samma Algolia-sökning som sellpy.se använder i webbläsaren.

App-id och söknyckeln är publika (de skickas till alla besökare). Kan bytas
via miljövariabler om Sellpy roterar dem.
"""
from __future__ import annotations

import json
import logging
import os
import time

import requests

from ..models import Item, Reference

log = logging.getLogger(__name__)

APP_ID = os.environ.get("SELLPY_ALGOLIA_APP", "M6WNFR0LVI")
API_KEY = os.environ.get("SELLPY_ALGOLIA_KEY", "313e09c3b00b6e2da5dbe382cd1c8f4b")
INDEX = os.environ.get("SELLPY_INDEX", "prod_marketItem_se_relevance")
RECENT_DAYS = int(os.environ.get("SELLPY_RECENT_DAYS", "7"))
URL = f"https://{APP_ID}-dsn.algolia.net/1/indexes/*/queries"


def _first(*vals):
    for v in vals:
        if v not in (None, "", [], {}):
            return v
    return None


class SellpySource:
    name = "sellpy"

    def __init__(self) -> None:
        self.s = requests.Session()
        self.s.headers.update(
            {
                "x-algolia-application-id": APP_ID,
                "x-algolia-api-key": API_KEY,
                "Content-Type": "application/json",
                "Origin": "https://www.sellpy.se",
                "Referer": "https://www.sellpy.se/",
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/131.0 Safari/537.36",
            }
        )
        self._logged_sample = False

    def search(self, ref: Reference, query: str) -> list[Item]:
        numeric = []
        if ref.min_price is not None:
            numeric.append(f"price_SE.amount >= {int(ref.min_price * 100)}")
        if ref.max_price is not None:
            numeric.append(f"price_SE.amount <= {int(ref.max_price * 100)}")
        # Bara plagg som lagts ut senaste dagarna, så att nya annonser inte drunknar.
        since = int(time.time()) - RECENT_DAYS * 86400
        hits = self._query(query, numeric + [f"saleStartedAt > {since}"], 100)
        if hits is None:
            hits = self._query(query, numeric, 60) or []
        if hits and not self._logged_sample:
            log.info("sellpy exempelfält: %s", sorted(hits[0].keys()))
            log.info("sellpy exempel: %s", json.dumps(hits[0], ensure_ascii=False)[:1500])
            self._logged_sample = True
        out = [self._parse(h) for h in hits]
        return [i for i in out if i]

    def _query(self, query: str, numeric: list[str], n: int):
        body = {
            "requests": [
                {
                    "indexName": INDEX,
                    "query": query,
                    "hitsPerPage": n,
                    "page": 0,
                    "filters": "price_SE.amount > 0",
                    "numericFilters": numeric,
                    "enablePersonalization": False,
                }
            ]
        }
        r = self.s.post(URL, data=json.dumps(body), timeout=30)
        if r.status_code != 200:
            log.warning("sellpy: HTTP %s: %s", r.status_code, r.text[:200])
            return None
        return r.json()["results"][0].get("hits", [])

    @staticmethod
    def _parse(h: dict) -> Item | None:
        try:
            if h.get("isReserved") or h.get("isForSale") is False:
                return None
            md = h.get("metadata") or {}
            price_obj = h.get("price_SE") or {}
            price = price_obj.get("amount") if isinstance(price_obj, dict) else price_obj
            imgs = h.get("images") or h.get("photos") or []
            img = None
            if imgs:
                first = imgs[0]
                img = first if isinstance(first, str) else _first(first.get("url"), first.get("src"))
            img = img or h.get("image") or h.get("imageUrl")
            item_id = str(_first(h.get("objectID"), h.get("id")))
            brand = _first(md.get("brand"), h.get("brand")) or ""
            typ = _first(md.get("type"), h.get("type")) or ""
            model = md.get("model") or ""
            title = " ".join(x for x in [brand, model or typ] if x) or "Sellpy-plagg"
            sizes = _first(h.get("sizes"), md.get("size")) or ""
            if isinstance(sizes, list):
                sizes = ", ".join(map(str, sizes))
            # "WMN-INT-M" -> "M"
            sizes = ", ".join(x.split("-")[-1] for x in str(sizes).split(", ") if x)
            extra_parts = []
            for k in ("type", "color", "material", "condition", "fabric", "pattern", "details"):
                v = md.get(k)
                if isinstance(v, list):
                    v = ", ".join(map(str, v))
                if v:
                    extra_parts.append(str(v))
            return Item(
                source="sellpy",
                id=item_id,
                title=str(title),
                price=float(price) / 100 if price is not None else None,  # öre -> kr
                currency="SEK",
                url=f"https://www.sellpy.se/item/{item_id}",
                image_url=img,
                brand=str(brand),
                size=str(sizes),
                extra=" ".join(extra_parts),
            )
        except Exception as e:  # noqa: BLE001
            log.debug("sellpy: kunde inte läsa annons: %s", e)
            return None
