#!/usr/bin/env python3
"""Proposition de regroupement d'un lot Immich en objets (mode opératoire « vide maison »).

Critères, dans l'ordre :
  1. piles Immich déjà faites par Ben (limitées aux photos du lot) = groupes imposés
  2. chronologie : nouvel objet si l'écart avec la photo précédente dépasse --ecart secondes
  3. image : nouvel objet si la similarité visuelle (CLIP d'Immich) avec la précédente < --sim
  4. GPS : nouvel objet si la position saute de plus de --metres (quand les deux photos en ont)

Lecture seule (API Immich + base Postgres d'Immich). Sortie : propositions.json dans le dossier du job, relu par l'outil
de revue. Lancé par « Nouveau lot » (voir lots.py) ; rien n'est publié.

Usage : python3 worker/regrouper.py --album <id> --job SAM-STMARTIN-01 [--niveau serre|normal|large]
"""
import argparse, json, math, subprocess
from datetime import datetime

from fiches_lot import JOBS
from publier_lot import api

# (écart en secondes, similarité) : « serré » fait plus d'objets, « large » en fait moins
NIVEAUX = {"serre": (30, 0.86), "normal": (60, 0.80), "large": (180, 0.70)}


def assets_album(album):
    items, page = [], 1
    while page:
        res = api("/search/metadata", {"albumIds": [album], "size": 250, "page": page, "withExif": True, "withStacked": True})
        items += res["assets"]["items"]
        page = int(res["assets"]["nextPage"]) if res["assets"].get("nextPage") else None
    return items


def embeddings(ids):
    """Vecteurs CLIP depuis la base d'Immich (lecture seule)."""
    if not ids:
        return {}
    liste = ",".join(f"'{i}'" for i in ids)
    sql = f"select \"assetId\", embedding::text from smart_search where \"assetId\" in ({liste});"
    try:
        out = subprocess.run(["docker", "exec", "-i", "immich-postgres", "psql", "-U", "immich", "-d", "immich", "-At", "-F", "|"],
                             input=sql, capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError) as e:
        print(f"Analyse d'image d'Immich indisponible, regroupement par l'heure et les piles seulement : {e}", flush=True)
        return {}
    vec = {}
    for ligne in out.splitlines():
        aid, v = ligne.split("|", 1)
        x = [float(t) for t in v.strip("[]").split(",")]
        n = math.sqrt(sum(t * t for t in x)) or 1
        vec[aid] = [t / n for t in x]
    return vec


def cos(a, b):
    return sum(x * y for x, y in zip(a, b))


def distance_m(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371000 * 2 * math.asin(math.sqrt(h))


def gps(a):
    e = a.get("exifInfo") or {}
    return (e["latitude"], e["longitude"]) if e.get("latitude") and e.get("longitude") else None


def quand(a):
    return datetime.fromisoformat(a.get("localDateTime", a["fileCreatedAt"]).replace("Z", "+00:00")).replace(tzinfo=None)


def photos_du_lot(album):
    """Photos de l'album dans l'ordre de prise de vue. Les RAW (.dng) doublent un JPG : ils sont écartés."""
    return sorted([x for x in assets_album(album) if x["type"] == "IMAGE" and not x["originalFileName"].lower().endswith(".dng")],
                  key=quand)


def info(p):
    return {"h": quand(p).strftime("%d/%m %H:%M:%S"), "f": p["originalFileName"]}


def regrouper(photos, ecart_max, sim_min, metres):
    ids = {p["id"] for p in photos}
    vec = embeddings(list(ids))
    pile = {}
    for s in api("/stacks"):
        for m in s["assets"]:  # une pile = un objet, même si une seule de ses photos est dans le lot
            if m["id"] in ids:
                pile[m["id"]] = s["id"]
    groupes, prec, groupe_pile = [], None, {}
    for p in photos:
        if pile.get(p["id"]) in groupe_pile:  # pile commencée plus tôt, même si d'autres photos ont été prises entre-temps
            groupe_pile[pile[p["id"]]]["photos"].append(p)
            prec = p
            continue
        raisons = []
        if prec is None:
            raisons = ["début"]
        else:
            ecart = (quand(p) - quand(prec)).total_seconds()
            sim = cos(vec[p["id"]], vec[prec["id"]]) if p["id"] in vec and prec["id"] in vec else None
            g1, g2 = gps(p), gps(prec)
            d = distance_m(g1, g2) if g1 and g2 else None
            if pile.get(p["id"]) or pile.get(prec["id"]):
                raisons.append("pile différente")
            if ecart > ecart_max:
                raisons.append(f"écart {ecart:.0f} s")
            if sim is not None and sim < sim_min:
                raisons.append(f"image différente ({sim:.2f})")
            if d is not None and d > metres:
                raisons.append(f"déplacement {d:.0f} m")
            p["_sim"] = sim
        if raisons:
            groupes.append({"raisons": raisons, "photos": []})
        groupes[-1]["photos"].append(p)
        if pile.get(p["id"]):
            groupe_pile[pile[p["id"]]] = groupes[-1]
        prec = p
    return groupes, pile, len(ids) - len(vec)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--album", required=True)
    ap.add_argument("--job", required=True)
    ap.add_argument("--niveau", choices=NIVEAUX, default="normal")
    ap.add_argument("--ecart", type=float, help="secondes (remplace celui du niveau)")
    ap.add_argument("--sim", type=float, help="similarité (remplace celle du niveau)")
    ap.add_argument("--metres", type=float, default=30)
    a = ap.parse_args()
    ecart, sim = a.ecart or NIVEAUX[a.niveau][0], a.sim or NIVEAUX[a.niveau][1]
    photos = photos_du_lot(a.album)
    if not photos:
        raise SystemExit("Aucune photo dans cet album.")
    groupes, pile, sans = regrouper(photos, ecart, sim, a.metres)
    job = JOBS / a.job
    job.mkdir(parents=True, exist_ok=True)
    props = [{"objet": f"{i:03d}", "raisons": g["raisons"],
              "photos": [{"id": p["id"], "fichier": info(p)["f"], "heure": info(p)["h"], "pile": pile.get(p["id"]),
                          "sim_prec": p.get("_sim"), "gps": bool(gps(p))} for p in g["photos"]]}
             for i, g in enumerate(groupes, 1)]
    (job / "propositions.json").write_text(json.dumps({"job": a.job, "album": a.album, "reglages": vars(a), "sans_vecteur": sans,
                                                        "objets": props}, indent=1, ensure_ascii=False))
    print(f"{len(photos)} photos, {len(props)} objets proposés")


if __name__ == "__main__":
    main()
