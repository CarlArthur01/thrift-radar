"""Gissa sökord från referensbilden med samma gratis bildmodell (zero-shot).

Modellen jämför bilden mot korta textbeskrivningar ("a photo of a suede jacket")
och väljer de som passar bäst. Resultatet blir svenska sökord som
"brun mockajacka". Ingen AI-tjänst anropas.
"""
from __future__ import annotations

import numpy as np

# (engelsk beskrivning för modellen, svenskt sökord)
TYPES = [
    ("suede jacket", "mockajacka"), ("leather jacket", "skinnjacka"), ("denim jacket", "jeansjacka"),
    ("bomber jacket", "bomberjacka"), ("puffer down jacket", "dunjacka"), ("parka", "parkas"),
    ("wool coat", "ullrock"), ("trench coat", "trenchcoat"), ("blazer", "kavaj"),
    ("overshirt shirt jacket", "skjortjacka"), ("field jacket", "fältjacka"), ("fleece jacket", "fleecejacka"),
    ("rain shell jacket", "skaljacka"), ("quilted jacket", "quiltad jacka"), ("chore work jacket", "arbetsjacka"),
    ("knitted sweater", "stickad tröja"), ("cardigan", "kofta"), ("hoodie", "huvtröja"),
    ("sweatshirt", "sweatshirt"), ("t-shirt", "t-shirt"), ("button-up shirt", "skjorta"),
    ("flannel shirt", "flanellskjorta"), ("polo shirt", "pikétröja"), ("knitted vest", "stickad väst"),
    ("gilet vest", "väst"), ("jeans", "jeans"), ("chino trousers", "chinos"), ("tailored trousers", "kostymbyxor"),
    ("cargo pants", "cargobyxor"), ("corduroy trousers", "manchesterbyxor"), ("shorts", "shorts"),
    ("dress", "klänning"), ("skirt", "kjol"), ("suit", "kostym"),
    ("leather boots", "kängor"), ("sneakers", "sneakers"), ("loafers", "loafers"), ("leather shoes", "skor"),
    ("handbag", "väska"), ("backpack", "ryggsäck"), ("scarf", "halsduk"), ("beanie hat", "mössa"),
    ("cap", "keps"), ("belt", "bälte"),
]
COLORS = [
    ("black", "svart"), ("white", "vit"), ("cream off-white", "beige"), ("beige", "beige"), ("grey", "grå"),
    ("navy blue", "marinblå"), ("blue", "blå"), ("light blue", "ljusblå"), ("green", "grön"),
    ("olive green", "olivgrön"), ("brown", "brun"), ("camel tan", "brun"), ("burgundy", "vinröd"),
    ("red", "röd"), ("pink", "rosa"), ("yellow", "gul"), ("orange", "orange"), ("purple", "lila"),
]
MATERIALS = [
    ("wool", "ull"), ("leather", "läder"), ("suede", "mocka"), ("denim", "denim"), ("corduroy", "manchester"),
    ("linen", "linne"), ("cotton", "bomull"), ("fleece", "fleece"), ("tweed", "tweed"), ("nylon", "nylon"),
    ("cashmere", "kashmir"), ("knit", "stickad"),
]
PATTERNS = [
    ("plain solid color", ""), ("striped", "randig"), ("checked plaid", "rutig"), ("floral", "blommig"),
    ("cable knit", "flätstickad"), ("camouflage", "kamouflage"),
]
# Material som är värda att söka på när de inte redan ingår i plaggtypen.
SEARCHABLE_MATERIALS = {"ull", "manchester", "linne", "tweed", "kashmir", "mocka", "läder"}


def _softmax(x: np.ndarray, scale: float = 50.0) -> np.ndarray:
    z = (x - x.max()) * scale
    e = np.exp(z)
    return e / e.sum()


def _pick(img_vec: np.ndarray, labels, embed_texts, prompt: str):
    vecs = embed_texts([prompt.format(en) for en, _ in labels])
    sims = vecs @ img_vec
    p = _softmax(sims)
    order = np.argsort(-p)
    return [(labels[i][1], float(p[i])) for i in order[:3]]


def guess(img_vecs: np.ndarray, embed_texts) -> dict:
    """img_vecs: normaliserade bildvektorer för referensbilderna."""
    v = img_vecs.mean(axis=0)
    v = v / (np.linalg.norm(v) + 1e-9)
    typ = _pick(v, TYPES, embed_texts, "a photo of a {}")
    col = _pick(v, COLORS, embed_texts, "a photo of a {} garment")
    mat = _pick(v, MATERIALS, embed_texts, "a photo of a garment made of {}")
    pat = _pick(v, PATTERNS, embed_texts, "a photo of a {} garment")

    t, c, m, pt = typ[0][0], col[0][0], mat[0], pat[0]
    queries = [f"{c} {t}", t]
    if m[1] > 0.45 and m[0] in SEARCHABLE_MATERIALS and m[0] not in t:
        queries.insert(1, f"{m[0]} {t}")
    if pt[0] and pt[1] > 0.5:
        queries.insert(1, f"{pt[0]} {t}")
    # Unika, max tre sökningar per sajt
    seen, out = set(), []
    for q in queries:
        if q not in seen:
            seen.add(q)
            out.append(q)
    return {
        "type": t, "color": c,
        "material": m[0] if m[1] > 0.45 else "",
        "pattern": pt[0] if pt[1] > 0.5 else "",
        "queries": out[:3],
        "name": f"{c.capitalize()} {t}",
        "candidates": {"type": typ, "color": col, "material": mat, "pattern": pat},
    }
