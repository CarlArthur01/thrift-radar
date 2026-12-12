"""Bildlikhet med en gratis, lokal modell (ingen AI-tjänst, inga tokens).

Förstahandsval: Marqo FashionSigLIP, tränad på modebilder.
Reserv: vanlig CLIP (ViT-B/32) via fastembed om den första inte går att ladda.
"""
from __future__ import annotations

import io
import logging
import os
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import requests
from PIL import Image

log = logging.getLogger(__name__)

PRIMARY = "hf-hub:Marqo/marqo-fashionSigLIP"
FALLBACK = "Qdrant/clip-ViT-B-32-vision"
CACHE = os.environ.get("MODEL_CACHE", os.path.expanduser("~/.cache/fyndvakt-models"))


class Embedder:
    def __init__(self) -> None:
        self.name = None
        self._oc = None
        self._fe = None
        if os.environ.get("FYNDVAKT_MODEL", "fashion") == "fashion":
            try:
                import open_clip
                import torch

                torch.set_num_threads(os.cpu_count() or 2)
                model, _, preprocess = open_clip.create_model_and_transforms(PRIMARY, cache_dir=CACHE)
                model.eval()
                self._tok = open_clip.get_tokenizer(PRIMARY, cache_dir=CACHE)
                self._oc = (model, preprocess, torch)
                self.name = "marqo-fashionSigLIP"
            except Exception as e:  # noqa: BLE001
                log.warning("kunde inte ladda modemodellen (%s), använder CLIP", e)
        if self._oc is None:
            from fastembed import ImageEmbedding

            self._fe = ImageEmbedding(FALLBACK, cache_dir=CACHE)
            self.name = "clip-vit-b-32"
        log.info("bildmodell: %s", self.name)

    def embed_texts(self, texts: list[str]) -> np.ndarray:
        if self._oc:
            model, _, torch = self._oc
            with torch.no_grad():
                out = model.encode_text(self._tok(texts), normalize=True).cpu().numpy()
        else:
            from fastembed import TextEmbedding

            if not hasattr(self, "_fe_text"):
                self._fe_text = TextEmbedding("Qdrant/clip-ViT-B-32-text", cache_dir=CACHE)
            out = np.array(list(self._fe_text.embed(texts)), dtype=np.float32)
        out /= np.linalg.norm(out, axis=1, keepdims=True) + 1e-9
        return out.astype(np.float32)

    def embed_images(self, images: list[Image.Image]) -> np.ndarray:
        if not images:
            return np.zeros((0, 1), dtype=np.float32)
        if self._oc:
            model, preprocess, torch = self._oc
            vecs = []
            with torch.no_grad():
                for i in range(0, len(images), 32):
                    batch = torch.stack([preprocess(im) for im in images[i : i + 32]])
                    v = model.encode_image(batch, normalize=True)
                    vecs.append(v.cpu().numpy())
            out = np.concatenate(vecs)
        else:
            out = np.array(list(self._fe.embed(images, batch_size=32)), dtype=np.float32)
        out /= np.linalg.norm(out, axis=1, keepdims=True) + 1e-9
        return out.astype(np.float32)


_http = requests.Session()
_http.mount("https://", requests.adapters.HTTPAdapter(pool_maxsize=16))
_http.headers["User-Agent"] = "Mozilla/5.0 (fyndvakt; personligt bevakningsverktyg)"


def _fetch(url: str) -> Image.Image | None:
    try:
        r = _http.get(url, timeout=20)
        r.raise_for_status()
        im = Image.open(io.BytesIO(r.content)).convert("RGB")
        im.thumbnail((448, 448))
        return im
    except Exception as e:  # noqa: BLE001
        log.debug("kunde inte hämta bild %s: %s", url, e)
        return None


def fetch_images(urls: list[str]) -> list[Image.Image | None]:
    with ThreadPoolExecutor(max_workers=12) as ex:
        return list(ex.map(_fetch, urls))


def load_local(path) -> Image.Image:
    im = Image.open(path).convert("RGB")
    im.thumbnail((448, 448))
    return im
