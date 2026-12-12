from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from pathlib import Path


@dataclass
class Item:
    """En annons från någon av sajterna, i ett gemensamt format."""

    source: str  # "vinted" | "sellpy" | "tradera"
    id: str
    title: str
    price: float | None
    currency: str
    url: str
    image_url: str | None
    brand: str = ""
    size: str = ""
    extra: str = ""  # färg, material, skick m.m. som fritext

    @property
    def key(self) -> str:
        return f"{self.source}:{self.id}"

    def text(self) -> str:
        return " ".join([self.title, self.brand, self.size, self.extra]).lower()

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Reference:
    """En referensbild (eller flera) + vad du letar efter."""

    id: str
    folder: Path
    name: str
    keywords: list[str]
    min_price: float | None = None
    max_price: float | None = None
    sizes: list[str] = field(default_factory=list)
    colors: list[str] = field(default_factory=list)
    brands: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)
    comment: str = ""
    sources: list[str] = field(default_factory=lambda: ["vinted", "sellpy", "tradera"])
    threshold: float | None = None
    active: bool = True

    @property
    def images(self) -> list[Path]:
        exts = {".jpg", ".jpeg", ".png", ".webp"}
        return sorted(p for p in self.folder.iterdir() if p.suffix.lower() in exts)

    @classmethod
    def load(cls, folder: Path) -> "Reference":
        cfg = json.loads((folder / "ref.json").read_text(encoding="utf-8"))

        def as_list(v):
            if v is None:
                return []
            if isinstance(v, str):
                return [s.strip() for s in v.split(",") if s.strip()]
            return [str(s).strip() for s in v if str(s).strip()]

        def as_num(v):
            if v in (None, ""):
                return None
            return float(v)

        keywords = as_list(cfg.get("keywords"))
        name = cfg.get("name") or (keywords[0] if keywords else folder.name)
        return cls(
            id=folder.name,
            folder=folder,
            name=name,
            keywords=keywords or [name],
            min_price=as_num(cfg.get("min_price")),
            max_price=as_num(cfg.get("max_price")),
            sizes=[s.lower() for s in as_list(cfg.get("sizes"))],
            colors=[s.lower() for s in as_list(cfg.get("colors"))],
            brands=[s.lower() for s in as_list(cfg.get("brands"))],
            exclude=[s.lower() for s in as_list(cfg.get("exclude"))],
            comment=cfg.get("comment", ""),
            sources=as_list(cfg.get("sources")) or ["vinted", "sellpy", "tradera"],
            threshold=as_num(cfg.get("threshold")),
            active=bool(cfg.get("active", True)),
        )
