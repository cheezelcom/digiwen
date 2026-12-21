#!/usr/bin/env python3
"""Page de choix des photos candidates à un lot (lecture seule).

Montre, par série, les photos d'une journée qui ne sont pas encore dans l'album du lot,
y compris celles qui sont dans la corbeille d'Immich, avec leur origine (S22, X5 original, X5 exporté),
et signale les doublons exacts (même empreinte de fichier). Les fichiers RAW (.dng) sont écartés :
ils doublent un JPG du même nom.

Ben coche ce qu'il veut garder et copie la liste ; l'ajout à l'album se fait ensuite.

Usage : python3 worker/candidats.py --album <id> --job SAM-STMARTIN-01 --jour 2026-12-17
"""
import argparse, html, json, urllib.request
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

IMMICH = "http://10.0.0.1:2283/api"
KEY = Path("/srv/paprika/private/immich/.api-key").read_text().strip()
STOCK = Path("/srv/data/digiwen/capture")


def api(path, body=None, raw=False):
    req = urllib.request.Request(IMMICH + path, data=json.dumps(body).encode() if body else None,
                                 headers={"x-api-key": KEY, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read() if raw else json.load(r)


def chercher(filtre):
    items, page = [], 1
    while page:
        res = api("/search/metadata", {**filtre, "size": 250, "page": page, "withExif": True})
        items += res["assets"]["items"]
        page = int(res["assets"]["nextPage"]) if res["assets"].get("nextPage") else None
    return items


def origine(a):
    e = a.get("exifInfo") or {}
    modele = f"{e.get('make') or ''} {e.get('model') or ''}"
    if "PHOTO_NORMAL" in modele:
        return "X5 exportée (app)"
    if "Insta360" in modele:
        return "X5 originale"
    if "samsung" in modele.lower():
        return "S22"
    return modele.strip() or "inconnue"


def quand(a):
    return datetime.fromisoformat(a["localDateTime"].replace("Z", "+00:00")).replace(tzinfo=None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--album", required=True)
    ap.add_argument("--job", required=True)
    ap.add_argument("--client", default="digiwen")
    ap.add_argument("--jour", required=True, help="AAAA-MM-JJ")
    a = ap.parse_args()

    debut = datetime.fromisoformat(a.jour)
    dans_album = {x["id"] for x in chercher({"albumIds": [a.album]})}
    tout = chercher({"takenAfter": (debut - timedelta(hours=2)).isoformat() + ".000Z",
                     "takenBefore": (debut + timedelta(hours=26)).isoformat() + ".000Z", "withDeleted": True})
    tout = [x for x in tout if x["type"] == "IMAGE" and quand(x).date() == debut.date()]
    cand = sorted([x for x in tout if x["id"] not in dans_album and not x["originalFileName"].lower().endswith(".dng")], key=quand)

    empreintes = defaultdict(list)
    for x in tout:
        empreintes[x.get("checksum")].append(x["id"])
    doublon = {i for ids in empreintes.values() if len(ids) > 1 for i in ids}

    series = []
    for x in cand:
        cle = (origine(x), bool(x.get("isTrashed")))
        if not series or series[-1]["cle"] != cle or (quand(x) - quand(series[-1]["photos"][-1])).total_seconds() > 600:
            series.append({"cle": cle, "photos": []})
        series[-1]["photos"].append(x)

    rev = STOCK / a.client / "jobs" / a.job / "revue"
    (rev / "v").mkdir(parents=True, exist_ok=True)
    for x in cand:
        f = rev / "v" / f"{x['id']}.webp"
        if not f.exists():
            f.write_bytes(api(f"/assets/{x['id']}/thumbnail?size=thumbnail", raw=True))

    blocs = []
    for n, s in enumerate(series, 1):
        org, corbeille = s["cle"]
        h1, h2 = quand(s["photos"][0]).strftime("%H:%M"), quand(s["photos"][-1]).strftime("%H:%M")
        tuiles = "".join(
            f'<label class="t"><input type="checkbox" value="{x["id"]}" data-s="{n}"><img src="v/{x["id"]}.webp" loading="lazy" alt="">'
            f'<span>{quand(x).strftime("%H:%M:%S")}{" · doublon" if x["id"] in doublon else ""}</span></label>'
            for x in s["photos"])
        blocs.append(f'<section><h2>Série {n} · {html.escape(org)}{" · dans la corbeille" if corbeille else ""} · {h1}–{h2} · '
                     f'{len(s["photos"])} photo(s) <button type="button" data-tout="{n}">Tout cocher</button></h2><div class="r">{tuiles}</div></section>')

    page = f"""<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="robots" content="noindex">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Candidats {a.job} {a.jour}</title>
<style>body{{font:15px system-ui,sans-serif;margin:0;background:#f6f5ef;color:#14232c;padding-bottom:90px}}
header{{padding:14px 18px;border-bottom:3px solid #a8551b}}h1{{margin:0;font-size:22px}}section{{padding:10px 18px;border-bottom:1px solid #ddd}}
h2{{font-size:16px;margin:0 0 8px}}h2 button{{margin-left:8px}}.r{{display:flex;flex-wrap:wrap;gap:8px}}
.t{{position:relative;cursor:pointer}}.t img{{height:150px;border-radius:6px;display:block;border:4px solid transparent}}
.t input{{position:absolute;top:8px;left:8px;width:22px;height:22px}}.t input:checked+img{{border-color:#1f8a4c}}
.t span{{display:block;font-size:12px;color:#5b6870}}button{{min-height:36px;padding:0 12px;border-radius:8px;border:1px solid #bbb;background:#fff;cursor:pointer}}
footer{{position:fixed;bottom:0;left:0;right:0;background:#14232c;color:#fff;padding:12px 18px;display:flex;gap:12px;align-items:center}}
footer textarea{{flex:1;height:40px;font-size:12px}}</style>
<header><h1>Photos du {debut.strftime('%d/%m')} hors du lot {a.job}</h1>
<div>{len(cand)} photos (RAW .dng écartés) · coche celles qui appartiennent au lot · rien n'est modifié tant que tu ne m'as pas donné la liste</div></header>
{''.join(blocs)}
<footer><span id="n">0 cochée(s)</span><button type="button" id="copier">Copier la liste</button><textarea id="liste" readonly></textarea></footer>
<script>
const maj=()=>{{const ids=[...document.querySelectorAll('input:checked')].map(i=>i.value);
document.getElementById('n').textContent=ids.length+' cochée(s)';document.getElementById('liste').value=ids.length?'LOT {a.job} AJOUTER '+ids.join(','):''}};
document.addEventListener('change',maj);
document.querySelectorAll('[data-tout]').forEach(b=>b.onclick=()=>{{const c=[...document.querySelectorAll('input[data-s="'+b.dataset.tout+'"]')];
const v=!c.every(i=>i.checked);c.forEach(i=>i.checked=v);maj()}});
document.getElementById('copier').onclick=()=>{{const t=document.getElementById('liste');t.select();
(navigator.clipboard?navigator.clipboard.writeText(t.value):Promise.reject()).catch(()=>document.execCommand('copy'))}};
</script></html>"""
    sortie = rev / f"candidats-{a.jour}.html"
    sortie.write_text(page)
    print(json.dumps({"candidats": len(cand), "series": [(s["cle"][0], s["cle"][1], len(s["photos"])) for s in series],
                      "doublons_exacts": len(doublon), "page": str(sortie)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
