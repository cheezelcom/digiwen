#!/usr/bin/env python3
"""Proposition de regroupement d'un lot Immich en objets (mode opératoire « vide maison »).

Critères, dans l'ordre :
  1. piles Immich déjà faites par Ben (limitées aux photos du lot) = groupes imposés
  2. chronologie : nouvel objet si l'écart avec la photo précédente dépasse --ecart secondes
  3. image : nouvel objet si la similarité visuelle (CLIP d'Immich) avec la précédente < --sim
  4. GPS : nouvel objet si la position saute de plus de --metres (quand les deux photos en ont)

Lecture seule (API Immich + base Postgres d'Immich). Sortie : revue/index.html + propositions.json
dans /srv/data/digiwen/capture/<client>/jobs/<job>/. Rien n'est publié.

Usage : python3 worker/regrouper.py --album <id> --job SAM-STMARTIN-01 [--client digiwen]
"""
import argparse, html, json, math, subprocess, urllib.request
from datetime import datetime
from pathlib import Path

IMMICH = "http://10.0.0.1:2283/api"
KEY = Path("/srv/paprika/private/immich/.api-key").read_text().strip()
STOCK = Path("/srv/data/digiwen/capture")


def api(path, body=None, raw=False):
    req = urllib.request.Request(IMMICH + path, data=json.dumps(body).encode() if body else None,
                                 headers={"x-api-key": KEY, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read() if raw else json.load(r)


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
    out = subprocess.run(["docker", "exec", "-i", "immich-postgres", "psql", "-U", "immich", "-d", "immich", "-At", "-F", "|"],
                         input=sql, capture_output=True, text=True, check=True).stdout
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--album", required=True)
    ap.add_argument("--job", required=True)
    ap.add_argument("--client", default="digiwen")
    ap.add_argument("--ecart", type=float, default=60, help="secondes")
    ap.add_argument("--sim", type=float, default=0.80)
    ap.add_argument("--metres", type=float, default=30)
    a = ap.parse_args()

    photos = sorted([x for x in assets_album(a.album) if x["type"] == "IMAGE"], key=quand)
    ids = {p["id"] for p in photos}
    vec = embeddings(list(ids))
    pile = {}
    for s in api("/stacks"):
        membres = [m["id"] for m in s["assets"] if m["id"] in ids]
        for m in membres:  # une pile = un objet, même si une seule de ses photos est dans le lot
            pile[m] = s["id"]

    groupes, prec = [], None
    for p in photos:
        raisons = []
        if prec is None:
            raisons = ["début"]
        else:
            ecart = (quand(p) - quand(prec)).total_seconds()
            meme_pile = pile.get(p["id"]) and pile.get(p["id"]) == pile.get(prec["id"])
            sim = cos(vec[p["id"]], vec[prec["id"]]) if p["id"] in vec and prec["id"] in vec else None
            g1, g2 = gps(p), gps(prec)
            d = distance_m(g1, g2) if g1 and g2 else None
            if meme_pile:
                raisons = []
            else:
                if pile.get(p["id"]) or pile.get(prec["id"]):
                    raisons.append("pile différente")
                if ecart > a.ecart:
                    raisons.append(f"écart {ecart:.0f} s")
                if sim is not None and sim < a.sim:
                    raisons.append(f"image différente ({sim:.2f})")
                if d is not None and d > a.metres:
                    raisons.append(f"déplacement {d:.0f} m")
            p["_sim"], p["_ecart"] = sim, ecart
        if raisons:
            groupes.append({"raisons": raisons, "photos": []})
        groupes[-1]["photos"].append(p)
        prec = p

    job = STOCK / a.client / "jobs" / a.job
    rev = job / "revue"
    (rev / "v").mkdir(parents=True, exist_ok=True)
    for p in photos:
        f = rev / "v" / f"{p['id']}.webp"
        if not f.exists():
            f.write_bytes(api(f"/assets/{p['id']}/thumbnail?size=thumbnail", raw=True))

    props = [{"objet": f"{i:03d}", "raisons": g["raisons"],
              "photos": [{"id": p["id"], "fichier": p["originalFileName"], "heure": quand(p).strftime("%d/%m %H:%M:%S"),
                          "pile": pile.get(p["id"]), "sim_prec": p.get("_sim"), "gps": bool(gps(p))} for p in g["photos"]]}
             for i, g in enumerate(groupes, 1)]
    (job / "propositions.json").write_text(json.dumps({"job": a.job, "album": a.album, "reglages": vars(a),
                                                        "sans_vecteur": len(ids) - len(vec), "objets": props},
                                                       indent=1, ensure_ascii=False))

    lignes = []
    for o in props:
        vign = "".join(
            f'<figure><img src="v/{p["id"]}.webp" loading="lazy" alt=""><figcaption>{p["heure"][6:]}'
            f'{" · pile" if p["pile"] else ""}{"" if p["sim_prec"] is None else f" · {p["sim_prec"]:.2f}"}</figcaption></figure>'
            for p in o["photos"])
        lignes.append(f'<section><h2>Objet {o["objet"]} <span>{len(o["photos"])} photo(s) · coupé car : '
                      f'{html.escape(", ".join(o["raisons"]))}</span></h2><div class="r">{vign}</div></section>')
    page = f"""<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="robots" content="noindex">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Revue {a.job}</title>
<style>body{{font:15px system-ui,sans-serif;margin:0;background:#f6f5ef;color:#14232c}}header{{padding:14px 18px;border-bottom:3px solid #a8551b}}
h1{{margin:0;font-size:22px}}section{{padding:10px 18px;border-bottom:1px solid #ddd}}h2{{font-size:16px;margin:0 0 6px}}h2 span{{font-weight:400;color:#5b6870;font-size:13px}}
.r{{display:flex;gap:8px;overflow-x:auto}}figure{{margin:0;flex:none}}img{{height:150px;border-radius:6px;display:block}}figcaption{{font-size:12px;color:#5b6870}}</style>
<header><h1>Revue du regroupement — {a.job}</h1><div>{len(photos)} photos → {len(props)} objets proposés ·
réglages : écart {a.ecart:.0f} s, similarité {a.sim}, {a.metres:.0f} m · {len(ids) - len(vec)} photo(s) sans analyse d'image · proposition, rien n'est modifié ni publié</div></header>
{''.join(lignes)}</html>"""
    (rev / "index.html").write_text(page)
    print(json.dumps({"photos": len(photos), "objets": len(props), "sans_vecteur": len(ids) - len(vec),
                      "tailles": [len(o["photos"]) for o in props]}))


if __name__ == "__main__":
    main()
