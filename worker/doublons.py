"""Recherche des photos en double (prises presque identiques) à l'intérieur de chaque objet. Lecture seule.

Le centre de chaque photo est cherché dans l'autre, avec un léger décalage ou zoom ; la ressemblance (0 à 1) porte sur
la luminosité et les contours. Une autre vue du même objet ressemble moins, et reste.
Pour chaque série de doublons on garde, dans l'ordre : la principale, les photos légendées ou marquées « relevé » par
Ben, celles portant un texte lu, puis la plus nette.
"""
import math
from functools import lru_cache

from PIL import Image, ImageFilter, ImageOps, ImageStat

SEUILS = {"strict": 0.86, "normal": 0.78, "large": 0.68}
N, M = 24, 18  # côté de l'image réduite et du motif central cherché dedans


def _norme(v):
    m = sum(v) / len(v)
    v = [x - m for x in v]
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v] if n > 1e-6 else None


def _fenetre(px, x0, y0):
    return [px[y * N + x] for y in range(y0, y0 + M) for x in range(x0, x0 + M)]


def signature(img):
    """Image réduite (luminosité, contours) à deux zooms, orientation et netteté."""
    img = ImageOps.exif_transpose(img).convert("L")
    img.thumbnail((720, 720))
    nettete = ImageStat.Stat(img.filter(ImageFilter.FIND_EDGES).crop((2, 2, img.width - 2, img.height - 2))).var[0]
    contours = img.filter(ImageFilter.FIND_EDGES).filter(ImageFilter.GaussianBlur(max(img.size) / 60))
    d, motifs, fenetres = (N - M) // 2, [], []
    for marge in (0, 0.07):
        boite = (img.width * marge, img.height * marge, img.width * (1 - marge), img.height * (1 - marge))
        plans = [list(p.resize((N, N), Image.BOX, box=boite).tobytes()) for p in (img, contours)]
        motifs.append([_norme(_fenetre(p, d, d)) for p in plans])
        fenetres.append([[_norme(_fenetre(p, x, y)) for p in plans] for y in range(N - M + 1) for x in range(N - M + 1)])
    return {"paysage": img.width >= img.height, "nettete": nettete, "motifs": motifs, "fenetres": fenetres}


def ressemblance(a, b):
    if a["paysage"] != b["paysage"]:
        return 0.0
    meilleur = 0.0
    for s, t in ((a, b), (b, a)):
        for i, motif in enumerate(s["motifs"]):
            for j, fenetres in enumerate(t["fenetres"]):
                if i and j:
                    continue  # même zoom des deux côtés : déjà vu
                for f in fenetres:
                    if None in motif or None in f:
                        continue
                    r = sum(sum(x * y for x, y in zip(p, q)) for p, q in zip(motif, f)) / 2
                    meilleur = max(meilleur, r)
    return meilleur


def signatures(ouvrir):
    """Signature d'une photo à partir de son identifiant, calculée une seule fois. `ouvrir(id)` rend l'image."""
    return lru_cache(maxsize=None)(lambda pid: signature(ouvrir(pid)))


def chercher(objets, details, sig, seuil):
    """Doublons à écarter : [{photo, garde, objet, score}]. `sig` vient de signatures(), `details` de l'outil de revue."""
    res = []
    for o in objets:
        if len(o["photos"]) < 2:
            continue

        def rang(p):
            d = details.get(p, {})
            return p != o["principale"], not (d.get("d") or d.get("r")), not d.get("a"), -sig(p)["nettete"]

        gardees = []
        for p in sorted(o["photos"], key=rang):
            d = details.get(p, {})
            score, proche = max(((ressemblance(sig(p), sig(g)), g) for g in gardees), default=(0, None))
            protegee = d.get("d") or d.get("r") or (d.get("a") and not details.get(proche, {}).get("a"))
            if score >= seuil and not protegee:
                res.append({"photo": p, "garde": proche, "objet": o["num"], "score": round(score, 2)})
            else:
                gardees.append(p)
    return res
