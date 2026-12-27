#!/usr/bin/env python3
"""Étape 1 du pipeline Digiwen : publier un lot Immich sur catalogue.digiwen.com.

- regroupe les photos d'un album Immich par pile (une pile = un objet ; photo isolée = objet seul)
- télécharge les originaux, supprime toutes les métadonnées (EXIF/GPS), redimensionne
- génère un site statique noindex : /a/<jeton>/ par article, /l/<jeton>/ par lot
- écrit manifest.json (base de l'étape 2 : fiches Airtable) et des planches de revue

Idempotent : les jetons et SKU sont conservés dans data/<lot>/state.json.
Lecture seule côté Immich.

Usage :
  python3 worker/publier_lot.py --album <id> --lot SAM-STMARTIN-01 [--archive]
"""
import argparse, html, io, json, os, secrets, shutil, sys, time, urllib.request
from pathlib import Path
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent.parent
IMMICH = os.environ.get("IMMICH_URL", "http://10.0.0.1:2283/api")
KEY_FILE = os.environ.get("IMMICH_API_KEY_FILE", "/srv/paprika/private/immich/.api-key")
BASE_URL = os.environ.get("CATALOGUE_BASE_URL", "https://catalogue.digiwen.com")
MAX_PX, THUMB_PX, QUALITY = 1600, 400, 85


def api(path, body=None, raw=False, methode=None):
    key = Path(KEY_FILE).read_text().strip()
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(IMMICH + path, data=data,
                                 headers={"x-api-key": key, "Content-Type": "application/json"},
                                 method=methode)
    with urllib.request.urlopen(req, timeout=120) as r:
        corps = r.read()
    return corps if raw else (json.loads(corps) if corps else None)


def album_assets(album_id, exif=False):
    items, page = [], 1
    while page:
        res = api("/search/metadata", {"albumIds": [album_id], "size": 250, "page": page, "withStacked": True,
                                       "withExif": exif, "order": "asc"})
        items += res["assets"]["items"]
        page = res["assets"].get("nextPage")
        page = int(page) if page else None
    return items


def grouper(album_id):
    """Retourne une liste de groupes {cle, stack, assets[]} triée par date."""
    assets = {a["id"]: a for a in album_assets(album_id)}
    groupes, vus = [], set()
    for s in api("/stacks"):
        ids = [a["id"] for a in s["assets"]]
        if not any(i in assets for i in ids):
            continue
        membres = sorted(s["assets"], key=lambda a: (a["id"] != s["primaryAssetId"], a.get("fileCreatedAt", "")))
        groupes.append({"cle": "stack:" + s["id"], "stack": s["id"], "assets": membres})
        vus.update(ids)
    for a in assets.values():
        if a["id"] not in vus:
            groupes.append({"cle": "asset:" + a["id"], "stack": None, "assets": [a]})
    groupes.sort(key=lambda g: min(a.get("fileCreatedAt", "") for a in g["assets"]))
    return groupes


def nettoyer(raw, dest, thumb):
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB")
    full = img.copy(); full.thumbnail((MAX_PX, MAX_PX))
    full.save(dest, "JPEG", quality=QUALITY, progressive=True)  # aucun exif écrit
    t = img.copy(); t.thumbnail((THUMB_PX, THUMB_PX))
    t.save(thumb, "JPEG", quality=80)
    return full.size


PAGE = """<!doctype html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex,nofollow">
<title>{titre}</title><style>
body{{margin:0;font:16px/1.5 system-ui,sans-serif;background:#f6f5ef;color:#14232c}}
header{{padding:16px 20px;border-bottom:3px solid #a8551b}}h1{{margin:0;font-size:22px}}
.m{{color:#5b6870;font-size:14px}}main{{padding:16px 20px;max-width:1200px;margin:auto}}
.g{{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:12px}}
.g a{{display:block;background:#fff;border:1px solid #ddd;border-radius:8px;overflow:hidden;color:inherit;text-decoration:none}}
.g img{{width:100%;aspect-ratio:4/3;object-fit:cover;display:block}}.g span{{display:block;padding:6px 10px;font-weight:600}}
.ph img{{width:100%;max-width:1000px;display:block;margin:0 auto 12px;border-radius:8px}}
footer{{padding:20px;color:#5b6870;font-size:13px;text-align:center}}
</style></head><body><header><h1>{titre}</h1><div class="m">{sous}</div></header>
<main>{corps}</main><footer>Digiwen</footer></body></html>"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--album", required=True)
    ap.add_argument("--lot", required=True)
    ap.add_argument("--archive", action="store_true", help="produire une archive zip prête à déployer")
    a = ap.parse_args()

    data = ROOT / "data" / a.lot
    data.mkdir(parents=True, exist_ok=True)
    state_f = data / "state.json"
    state = json.loads(state_f.read_text()) if state_f.exists() else {"lot_token": secrets.token_hex(6), "articles": {}}

    site = ROOT / "build" / "site"
    (site / "a").mkdir(parents=True, exist_ok=True)
    (site / "l").mkdir(parents=True, exist_ok=True)
    (site / "robots.txt").write_text("User-agent: *\nDisallow: /\n")
    (site / "index.html").write_text(PAGE.format(titre="Digiwen — catalogue", sous="", corps="<p>Catalogue privé.</p>"))

    groupes = grouper(a.album)
    manifest = []
    for g in groupes:
        art = state["articles"].get(g["cle"])
        if not art:
            n = len(state["articles"]) + 1
            art = state["articles"][g["cle"]] = {"sku": f"{a.lot}-{n:03d}", "token": secrets.token_hex(8)}
        d = site / "a" / art["token"]
        d.mkdir(exist_ok=True)
        urls = []
        for i, asset in enumerate(g["assets"], 1):
            dest, thumb = d / f"{i}.jpg", d / f"t{i}.jpg"
            if not dest.exists():
                nettoyer(api(f"/assets/{asset['id']}/original", raw=True), dest, thumb)
            urls.append(f"{BASE_URL}/a/{art['token']}/{i}.jpg")
        page_url = f"{BASE_URL}/a/{art['token']}/"
        corps = '<div class="ph">' + "".join(f'<img src="{i}.jpg" alt="Photo {i}" loading="lazy">' for i in range(1, len(urls) + 1)) + "</div>"
        (d / "index.html").write_text(PAGE.format(titre=html.escape(art["sku"]), sous=f"{len(urls)} photo(s)", corps=corps))
        manifest.append({"sku": art["sku"], "token": art["token"], "stack": g["stack"],
                         "assets": [x["id"] for x in g["assets"]], "fichiers": [x["originalFileName"] for x in g["assets"]],
                         "date": min(x.get("fileCreatedAt", "") for x in g["assets"]),
                         "image_principale": urls[0], "images": urls, "page": page_url})
        print(art["sku"], len(urls), "photo(s)", file=sys.stderr)

    lot_dir = site / "l" / state["lot_token"]
    lot_dir.mkdir(exist_ok=True)
    cartes = "".join(f'<a href="../../a/{m["token"]}/"><img src="../../a/{m["token"]}/t1.jpg" alt="" loading="lazy"><span>{html.escape(m["sku"])}</span></a>' for m in manifest)
    (lot_dir / "index.html").write_text(PAGE.format(titre=html.escape(a.lot), sous=f"{len(manifest)} articles", corps=f'<div class="g">{cartes}</div>'))

    state_f.write_text(json.dumps(state, indent=1))
    (data / "manifest.json").write_text(json.dumps({"lot": a.lot, "album": a.album, "page_lot": f"{BASE_URL}/l/{state['lot_token']}/", "articles": manifest}, indent=1, ensure_ascii=False))

    # planches de revue (5 articles par planche) pour lecture des étiquettes
    rev = data / "revue"; rev.mkdir(exist_ok=True)
    for k in range(0, len(manifest), 5):
        lignes = []
        for m in manifest[k:k + 5]:
            ims = [Image.open(site / "a" / m["token"] / f"t{i}.jpg") for i in range(1, len(m["images"]) + 1)][:6]
            h = 300
            ims = [im.resize((int(im.width * h / im.height), h)) for im in ims]
            lignes.append((m["sku"], ims))
        W = max(sum(im.width for im in ims) + 10 * len(ims) for _, ims in lignes) + 10
        sheet = Image.new("RGB", (W, len(lignes) * 340), "white")
        from PIL import ImageDraw
        dr = ImageDraw.Draw(sheet)
        for r, (sku, ims) in enumerate(lignes):
            y = r * 340; dr.text((10, y + 8), sku, fill="black")
            x = 10
            for im in ims:
                sheet.paste(im, (x, y + 30)); x += im.width + 10
        sheet.save(rev / f"planche_{k // 5 + 1:02d}.jpg", quality=80)

    if a.archive:
        arch = ROOT / "build" / f"catalogue_{time.strftime('%Y%m%d_%H%M%S')}"
        print(shutil.make_archive(str(arch), "zip", site))
    print(json.dumps({"articles": len(manifest), "page_lot": f"{BASE_URL}/l/{state['lot_token']}/"}))


if __name__ == "__main__":
    main()
