"""Testsök: kollar att varje sajt svarar och visar några annonser. Inga bilder, inga notiser."""
import logging
import sys
from pathlib import Path

from .models import Reference
from .sources import ALL


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    q = " ".join(a for a in sys.argv[1:] if not a.startswith("--")) or "ulltröja"
    ref = Reference(id="probe", folder=Path("."), name=q, keywords=[q])
    for name, cls in ALL.items():
        try:
            items = cls().search(ref, q)
        except Exception as e:  # noqa: BLE001
            print(f"[{name}] FEL: {e}")
            continue
        print(f"[{name}] {len(items)} annonser för '{q}'")
        for it in items[:3]:
            print(f"   {it.title[:50]!r} {it.price} {it.currency} {it.size!r} {it.url} bild={bool(it.image_url)}")
        if items and "--model" in sys.argv:
            import time
            from .embed import Embedder, fetch_images
            t = time.time()
            emb = Embedder()
            ims = [im for im in fetch_images([i.image_url for i in items[:20]]) if im]
            v = emb.embed_images(ims)
            sims = v @ v[0]
            from .autotag import guess
            for it, im in list(zip(items, fetch_images([i.image_url for i in items[:6]])))[:6]:
                if im is None:
                    continue
                g = guess(emb.embed_images([im]), emb.embed_texts)
                print(f"[auto] {it.title[:40]!r} ({it.extra[:40]}) -> {g['queries']} | mat={g['material']} mönster={g['pattern']}")
            print(f"[modell] {emb.name}: {len(ims)} bilder på {time.time()-t:.1f}s, likhet mot första: {[round(float(x),3) for x in sims[:10]]}")


if __name__ == "__main__":
    main()
