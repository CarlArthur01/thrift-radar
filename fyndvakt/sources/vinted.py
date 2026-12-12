"""Vinted via det inofficiella sök-API:t som vinted.se själv använder.

Vinted skyddar sig med Datadome/Cloudflare. Vi använder curl_cffi som
efterliknar en riktig Chrome-webbläsare och hämtar först en sessionskaka
från startsidan. Från molnservrar kan det ändå blockeras; då loggas det
och de andra källorna fortsätter som vanligt.
"""
from __future__ import annotations

import html
import logging
import re
import os
import time

from curl_cffi import requests as creq

from ..models import Item, Reference

log = logging.getLogger(__name__)

BASE = os.environ.get("VINTED_BASE", "https://www.vinted.se")
API_BASES = [BASE, BASE.replace("://www.", "://core.")]

_IMG = re.compile(r'<img\b[^>]*>')
_ATTR = re.compile(r'(\w[\w-]*)="([^"]*)"')
_HREF = re.compile(r'href="(/items/(\d+)[^"?]*)')
_PRICE = re.compile(r'(\d[\d\s]*(?:[.,]\d+)?)\s*kr')


def parse_catalog_html(page: str) -> list[Item]:
    """Annonskorten har en img med alt-text som
    'Titel, varumärke: X, skick: Y, storlek: M, 255.43 kr, 275.70 kr'."""
    links = {m.group(2): m.group(1) for m in _HREF.finditer(page)}
    out, seen = [], set()
    for m in _IMG.finditer(page):
        tag = m.group(0)
        attrs = dict(_ATTR.findall(tag))
        tid = attrs.get("data-testid", "")
        mm = re.match(r"product-item-id-(\d+)--image--img", tid)
        if not mm or mm.group(1) in seen:
            continue
        item_id = mm.group(1)
        seen.add(item_id)
        alt = html.unescape(attrs.get("alt", ""))
        parts = [p.strip() for p in alt.split(",")]
        fields, title_parts = {}, []
        for p in parts:
            k, _, v = p.partition(":")
            if v and k.strip().lower() in ("varumärke", "skick", "storlek", "brand", "condition", "size"):
                fields[k.strip().lower()] = v.strip()
            elif not fields and not _PRICE.fullmatch(p):
                title_parts.append(p)
        prices = [float(x.replace(" ", "").replace("\u00a0", "").replace(",", ".")) for x in _PRICE.findall(alt)]
        href = links.get(item_id, f"/items/{item_id}")
        out.append(Item(
            source="vinted",
            id=item_id,
            title=", ".join(title_parts) or "Vinted-annons",
            price=prices[0] if prices else None,
            currency="SEK",
            url=BASE + href,
            image_url=html.unescape(attrs.get("src", "")) or None,
            brand=fields.get("varumärke", fields.get("brand", "")),
            size=fields.get("storlek", fields.get("size", "")),
            extra=fields.get("skick", fields.get("condition", "")),
        ))
    return out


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
        params = {"search_text": query, "order": "newest_first", "per_page": 96, "page": 1}
        if ref.min_price is not None:
            params["price_from"] = int(ref.min_price)
        if ref.max_price is not None:
            params["price_to"] = int(ref.max_price)
        # 1) JSON-API:t (har flyttat runt; prova kända adresser)
        for base in API_BASES:
            r = self.s.get(
                base + "/api/v2/catalog/items",
                params=params,
                headers={"Accept": "application/json, text/plain, */*", "Referer": BASE + "/catalog"},
                timeout=30,
            )
            if r.status_code == 200 and "json" in r.headers.get("content-type", ""):
                items = [self._parse(it) for it in r.json().get("items", [])]
                time.sleep(1.0)
                return [i for i in items if i]
            log.info("vinted api %s: HTTP %s", base, r.status_code)
        # 2) Reserv: läs annonserna direkt ur söksidans HTML
        r = self.s.get(BASE + "/catalog", params=params, timeout=30)
        if r.status_code != 200:
            log.warning("vinted: HTTP %s för '%s' (troligen blockerad)", r.status_code, query)
            if r.status_code in (403, 429):
                self.blocked = True
            return []
        items = parse_catalog_html(r.text)
        log.info("vinted html: %d annonser för '%s'", len(items), query)
        time.sleep(1.5)
        return items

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
