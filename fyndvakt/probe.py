"""Testsök: kollar att varje sajt svarar och visar några annonser. Inga bilder, inga notiser."""
import logging
import sys
from pathlib import Path

from .models import Reference
from .sources import ALL


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    q = " ".join(sys.argv[1:]) or "ulltröja"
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


if __name__ == "__main__":
    main()
