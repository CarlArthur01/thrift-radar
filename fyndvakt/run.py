"""En sökrunda: hämta nya annonser, jämför bilder, spara träffar, skicka notiser.

Körs av GitHub Actions var 15:e minut. Ingen AI-tjänst anropas.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from . import notify
from .embed import Embedder, fetch_images, load_local
from . import autotag
from .models import Item, Reference
from .sources import ALL as SOURCES

log = logging.getLogger("fyndvakt")

ROOT = Path(__file__).resolve().parent.parent
REFS = ROOT / "docs" / "refs"
DATA = ROOT / "data"
MATCHES = ROOT / "docs" / "matches.json"
REFS_INDEX = ROOT / "docs" / "refs.json"
STATUS = ROOT / "docs" / "status.json"

SEEN_DAYS = 45
MAX_MATCHES = 1500
MAX_PUSH_PER_RUN = 8

QUALITY_WORDS = [
    "ull", "wool", "merino", "kashmir", "cashmere", "alpacka", "alpaca", "mohair", "lammull", "lambswool",
    "läder", "leather", "mocka", "suede", "linne", "linen", "siden", "silk", "tweed", "dun",
    "gore-tex", "goretex", "selvedge", "100% bomull", "100% cotton", "handgjord", "handmade",
]

# Kalibrerat på riktiga körningar: samma typ av plagg hamnar runt 0.65-0.80 med modemodellen.
DEFAULT_THRESHOLD = {"marqo-fashionSigLIP": 0.72, "clip-vit-b-32": 0.80}
NEAR_MARGIN = 0.05  # "nästan"-träffar visas i appen men ger ingen notis

# Ord i din kommentar som blir en extra sökning ("v-ringad stickad tröja")
COMMENT_TERMS = {
    "v-ringad": "v-ringad", "v ringad": "v-ringad", "v-neck": "v-ringad", "rundringad": "rundringad",
    "polokrage": "polo", "turtleneck": "polo", "flätstickad": "flätstickad", "kabelstickad": "flätstickad",
    "ull": "ull", "merino": "merino", "lammull": "lammull", "kashmir": "kashmir", "cashmere": "kashmir",
    "mohair": "mohair", "alpacka": "alpacka", "tweed": "tweed", "manchester": "manchester", "linne": "linne",
    "mocka": "mocka", "läder": "läder", "vintage": "vintage", "retro": "retro", "oversize": "oversize",
    "ivy": "ivy league", "college": "college", "preppy": "preppy", "randig": "randig", "rutig": "rutig",
}


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def save_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def load_refs() -> list[Reference]:
    refs = []
    if not REFS.exists():
        return refs
    for folder in sorted(p for p in REFS.iterdir() if p.is_dir()):
        if not (folder / "ref.json").exists():
            continue
        try:
            ref = Reference.load(folder)
        except Exception as e:  # noqa: BLE001
            log.warning("kunde inte läsa %s: %s", folder, e)
            continue
        if ref.images:
            refs.append(ref)
        else:
            log.warning("%s har ingen bild, hoppar över", folder.name)
    return refs


def ref_vectors(ref: Reference, emb: Embedder, cache: dict) -> np.ndarray:
    sig = hashlib.sha1()
    for p in ref.images:
        sig.update(p.name.encode())
        sig.update(p.read_bytes())
    key = f"{emb.name}:{sig.hexdigest()}"
    c = cache.get(ref.id)
    if c and c.get("key") == key and c.get("auto"):
        vecs = np.array(c["vectors"], dtype=np.float32)
    else:
        vecs = emb.embed_images([load_local(p) for p in ref.images])
        auto = autotag.guess(vecs, emb.embed_texts)
        log.info("%s: bilden ser ut som %s", ref.id, auto["candidates"])
        auto.pop("candidates")
        c = cache[ref.id] = {"key": key, "vectors": [[round(float(x), 5) for x in v] for v in vecs], "auto": auto}
    apply_auto(ref, c["auto"])
    return vecs


def apply_auto(ref: Reference, auto: dict) -> None:
    """Fyll i det du inte skrivit själv med det modellen såg på bilden."""
    ref.auto = auto
    if not ref.keywords:
        ref.keywords = list(auto["queries"])
        # Lägg till sökningar från din kommentar, t.ex. "v-ringad" och "ull".
        c = " " + ref.comment.lower() + " "
        extra = []
        for k, term in COMMENT_TERMS.items():
            if re.search(r"(?<![\wåäö])" + re.escape(k) + r"(?![\wåäö])", c) and term not in extra:
                extra.append(term)
        for term in extra[:3]:
            q = f"{term} {auto['type']}"
            if q not in ref.keywords:
                ref.keywords.append(q)
    if not ref.name:
        ref.name = auto["name"]
    if not ref.colors and auto.get("color"):
        ref.colors = [auto["color"]]


def write_refs_index(refs: list[Reference], vcache: dict) -> None:
    out = []
    for r in refs:
        if not r.auto and vcache.get(r.id, {}).get("auto"):
            apply_auto(r, vcache[r.id]["auto"])
        out.append({
            "id": r.id, "name": r.name or "Ny bevakning", "keywords": r.keywords, "min_price": r.min_price,
            "max_price": r.max_price, "sizes": r.sizes, "colors": r.colors, "brands": r.brands,
            "comment": r.comment, "images": [f"refs/{r.id}/{p.name}" for p in r.images],
            "sources": r.sources, "threshold": r.threshold, "auto": r.auto, "active": r.active,
        })
    save_json(REFS_INDEX, out)


def words(s: str) -> set[str]:
    return set(re.findall(r"[0-9a-zåäöéü]+", s.lower()))


def passes_filters(ref: Reference, item: Item) -> bool:
    text = item.text()
    if any(x in text for x in ref.exclude):
        return False
    if item.price is not None:
        if ref.min_price is not None and item.price < ref.min_price:
            return False
        if ref.max_price is not None and item.price > ref.max_price:
            return False
    if ref.sizes and item.size:
        size_words = words(item.size)
        if not any(s in size_words or s == item.size.lower().strip() for s in ref.sizes):
            return False
    return True


def bonus(ref: Reference, item: Item) -> tuple[float, list[str]]:
    text = item.text()
    b, why = 0.0, []
    if ref.brands and any(br in text for br in ref.brands):
        b += 0.03
        why.append("märke")
    if ref.colors and any(c in text for c in ref.colors):
        b += 0.01
        why.append("färg")
    q = [w for w in QUALITY_WORDS if w in text]
    if q:
        b += min(0.03, 0.01 * len(q))
        why.append("kvalitet: " + ", ".join(q[:3]))
    return b, why


def format_price(item: Item) -> str:
    if item.price is None:
        return "pris okänt"
    return f"{item.price:.0f} {item.currency}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-notify", action="store_true")
    ap.add_argument("--only", help="kör bara en källa, t.ex. sellpy")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    t0 = time.time()

    all_refs = load_refs()
    refs = [r for r in all_refs if r.active]
    if not refs:
        write_refs_index(all_refs, {})
        log.info("inga aktiva referensbilder ännu")
        save_json(STATUS, {"last_run": now_iso(), "note": "inga referensbilder"})
        return

    seen: dict = load_json(DATA / "seen.json", {})
    state: dict = load_json(DATA / "state.json", {"initialized_refs": []})
    vcache: dict = load_json(DATA / "ref_vectors.json", {})
    matches: list = load_json(MATCHES, [])
    match_keys = {(m["ref_id"], m["key"]) for m in matches}

    emb = Embedder()
    app_url = os.environ.get("APP_URL") or None
    source_objs = {name: cls() for name, cls in SOURCES.items() if not args.only or name == args.only}
    stats = {name: {"fetched": 0, "new": 0, "ok": True} for name in source_objs}
    new_matches: list[dict] = []
    first_run_counts: dict[str, int] = {}

    for ref in refs:
        rv = ref_vectors(ref, emb, vcache)
        threshold = ref.threshold or DEFAULT_THRESHOLD.get(emb.name, 0.8)
        # Ändrade inställningar eller gräns = bedöm om allt och räkna som ny bevakning.
        sig = hashlib.sha1(json.dumps([ref.keywords, ref.min_price, ref.max_price, ref.sizes, threshold,
                                       ref.sources, ref.exclude, emb.name], ensure_ascii=False).encode()).hexdigest()[:12]
        if state.setdefault("ref_sig", {}).get(ref.id) != sig:
            if ref.id in state["ref_sig"]:
                log.info("%s: inställningarna har ändrats, bedömer om", ref.name)
            seen = {k: v for k, v in seen.items() if not k.startswith(ref.id + "|")}
            matches[:] = [m for m in matches if m["ref_id"] != ref.id]
            match_keys = {(m["ref_id"], m["key"]) for m in matches}
            if ref.id in state["initialized_refs"]:
                state["initialized_refs"].remove(ref.id)
            state["ref_sig"][ref.id] = sig
        first_run = ref.id not in state["initialized_refs"]
        candidates: dict[str, Item] = {}
        for sname, src in source_objs.items():
            if sname not in ref.sources:
                continue
            for q in ref.keywords:
                try:
                    found = src.search(ref, q)
                except Exception as e:  # noqa: BLE001
                    log.warning("%s: fel vid sökning '%s': %s", sname, q, e)
                    stats[sname]["ok"] = False
                    continue
                stats[sname]["fetched"] += len(found)
                for it in found:
                    candidates.setdefault(it.key, it)
            if getattr(src, "blocked", False):
                stats[sname]["ok"] = False

        # Bara annonser vi inte redan bedömt för just den här referensen.
        fresh = [it for it in candidates.values()
                 if f"{ref.id}|{it.key}" not in seen and it.image_url and passes_filters(ref, it)]
        log.info("%s: %d kandidater, %d nya att bedöma", ref.name, len(candidates), len(fresh))
        for it in fresh:
            stats[it.source]["new"] += 1
        if not fresh:
            continue

        imgs = fetch_images([it.image_url for it in fresh])
        pairs = [(it, im) for it, im in zip(fresh, imgs) if im is not None]
        # Markera som bedömda (bilder som inte gick att hämta provas igen nästa gång).
        for it in candidates.values():
            if not passes_filters(ref, it) or any(it is p[0] for p in pairs):
                seen.setdefault(f"{ref.id}|{it.key}", int(time.time()))
        if not pairs:
            continue
        iv = emb.embed_images([im for _, im in pairs])
        sims = (iv @ rv.T).max(axis=1)
        scored = []
        for (it, _), s in zip(pairs, sims):
            b, why = bonus(ref, it)
            scored.append((float(s) + b, float(s), why, it))
        scored.sort(key=lambda x: -x[0])
        top = ", ".join(f"{x[0]:.3f}" for x in scored[:5])
        log.info("%s: högsta likhet %s (gräns %.2f)", ref.name, top, threshold)

        for score, sim, why, it in scored:
            if score < threshold - NEAR_MARGIN or (ref.id, it.key) in match_keys:
                continue
            near = score < threshold
            m = {
                "ref_id": ref.id, "ref_name": ref.name, "key": it.key, "score": round(score, 4),
                "similarity": round(sim, 4), "why": why, "found_at": now_iso(), "near": near, **it.to_dict(),
            }
            matches.append(m)
            match_keys.add((ref.id, it.key))
            if near:
                continue
            if first_run:
                first_run_counts[ref.name] = first_run_counts.get(ref.name, 0) + 1
            else:
                new_matches.append(m)
        if first_run:
            state["initialized_refs"].append(ref.id)

    # Notiser
    if not args.no_notify:
        new_matches.sort(key=lambda m: -m["score"])
        for m in new_matches[:MAX_PUSH_PER_RUN]:
            notify.send(
                title=f"{m['title'][:60]} – {format_price(Item(**{k: m[k] for k in Item.__dataclass_fields__}))}",
                message=f"{m['source'].capitalize()} · liknar \"{m['ref_name']}\" ({m['similarity']:.0%})"
                + (f" · {m['size']}" if m.get("size") else "")
                + (f" · {', '.join(m['why'])}" if m.get("why") else ""),
                click=m["url"], image=m.get("image_url"), app_url=app_url,
                priority=4 if m["score"] >= 0.88 else 3,
            )
        rest = len(new_matches) - MAX_PUSH_PER_RUN
        if rest > 0:
            notify.send(f"+{rest} fler träffar", "Se alla i appen.", click=app_url, app_url=None)
        for name, n in first_run_counts.items():
            notify.send(f"Ny bevakning: {name}", f"Hittade {n} befintliga träffar. Från och med nu får du notis om nya.",
                        click=app_url)

    write_refs_index(all_refs, vcache)

    # Städa och spara
    cutoff = time.time() - SEEN_DAYS * 86400
    seen = {k: v for k, v in seen.items() if v >= cutoff}
    matches = sorted(matches, key=lambda m: m["found_at"], reverse=True)[:MAX_MATCHES]
    save_json(DATA / "seen.json", seen)
    save_json(DATA / "state.json", state)
    save_json(DATA / "ref_vectors.json", vcache)
    save_json(MATCHES, matches)
    save_json(STATUS, {"last_run": now_iso(), "seconds": round(time.time() - t0, 1), "model": emb.name,
                       "sources": stats, "new_matches": len(new_matches) + sum(first_run_counts.values())})
    log.info("klart på %.0f s, %d nya träffar", time.time() - t0, len(new_matches))


if __name__ == "__main__":
    main()
