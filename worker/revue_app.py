#!/usr/bin/env python3
"""Outil de revue d'un lot (M1, provisoire) : regrouper les photos en objets en cochant, sans texte à recopier.

- part de jobs/<job>/propositions.json (sortie de regrouper.py) ; l'état de la revue est enregistré à chaque action
  dans jobs/<job>/revue/etat.json (historique pour « Annuler »)
- actions : glisser-déposer (vers un objet, ou à une place précise dans un objet), boutons ★ et ✕ sur chaque photo,
  sélection au clic (Maj+clic = plage) puis nouvel objet, déplacer vers, fusionner, vue d'ensemble, écarter
- la principale est toujours la première photo de l'objet ; les fiches Airtable (réf., titre) sont affichées en lecture seule
- « Doublons » : sélectionne les prises presque identiques d'un même objet (voir doublons.py) ; Ben vérifie puis écarte
- « Catalogue PDF » : régénère le brouillon interne (exporters/catalogue_pdf) et l'ouvre
- « Appliquer dans Immich » : crée une pile par objet (photo principale en tête). Rien d'autre n'est modifié,
  rien n'est publié.

Service : python3 worker/revue_app.py --bind 10.0.0.1 --port 8790   (VPN uniquement)
"""
import argparse, copy, io, json, re, subprocess, sys, threading, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image

import doublons
import fiches_lot

IMMICH = "http://10.0.0.1:2283/api"
KEY = Path("/srv/paprika/private/immich/.api-key").read_text().strip()
JOBS = Path("/srv/data/digiwen/capture/digiwen/jobs")
VERROU, VERROU_PDF = threading.Lock(), threading.Lock()
EXPORT_PDF = Path(__file__).resolve().parents[1] / "exporters" / "catalogue_pdf" / "exporter.py"


def immich(path, body=None, methode=None, raw=False):
    req = urllib.request.Request(IMMICH + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"x-api-key": KEY, "Content-Type": "application/json"}, method=methode)
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read() if raw else (json.load(r) if r.length != 0 else None)


def dossier(job):
    if not re.fullmatch(r"[A-Z0-9-]{3,60}", job):
        raise ValueError("job invalide")
    return JOBS / job


def numeroter(etat):
    """Numéro stable par objet : ne change plus quand on fusionne ou crée (les fiches y renvoient)."""
    n = max([o.get("num", 0) for o in etat["objets"]] + [etat.get("num_max", 0)])
    for o in etat["objets"]:
        if not o.get("num"):
            n += 1
            o["num"] = n
    etat["num_max"] = n  # un numéro n'est jamais réutilisé, même après fusion ou suppression
    return etat


def lire_etat(job):
    f = dossier(job) / "revue" / "etat.json"
    if f.exists():
        etat = json.loads(f.read_text())
        nettoyer(etat)
        return numeroter(etat)
    props = json.loads((dossier(job) / "propositions.json").read_text())
    infos = {p["id"]: {"h": p["heure"], "f": p["fichier"]} for o in props["objets"] for p in o["photos"]}
    objets = [{"photos": [p["id"] for p in o["photos"]], "principale": o["photos"][0]["id"]} for o in props["objets"]]
    return {"job": job, "album": props["album"], "infos": infos, "objets": objets, "ensemble": [], "ecart": [], "historique": []}


def ecrire_etat(job, etat):
    f = dossier(job) / "revue" / "etat.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(etat, ensure_ascii=False))
    tmp.replace(f)


def retirer(etat, ids):
    ids = set(ids)
    for o in etat["objets"]:
        if ids.isdisjoint(o["photos"]):
            continue
        o["photos"] = [p for p in o["photos"] if p not in ids]
        if o["principale"] in ids or o["principale"] not in o["photos"]:
            o["principale"] = o["photos"][0] if o["photos"] else None
    etat["ensemble"] = [p for p in etat["ensemble"] if p not in ids]
    etat["a_trier"] = [p for p in etat.get("a_trier", []) if p not in ids]
    etat["ecart"] = [p for p in etat["ecart"] if p not in ids]


def nettoyer(etat):
    etat["objets"] = [o for o in etat["objets"] if o["photos"]]
    for o in etat["objets"]:  # la principale reste en tête : l'ordre affiché est celui du catalogue
        if o["principale"] not in o["photos"]:
            o["principale"] = o["photos"][0]
        if o["photos"][0] != o["principale"]:
            o["photos"].remove(o["principale"])
            o["photos"].insert(0, o["principale"])


def agir(etat, a):
    sel = [p for p in a.get("photos", []) if p in etat["infos"]]
    t = a["type"]
    if t == "annuler":
        if etat["historique"]:
            prec = etat["historique"].pop()
            prec["historique"] = etat["historique"]
            return prec
        return etat
    if not sel:
        return etat
    instant = {k: copy.deepcopy(v) for k, v in etat.items() if k != "historique"}
    etat["historique"] = (etat["historique"] + [instant])[-50:]
    if t == "nouvel_objet":
        pos = min((i for i, o in enumerate(etat["objets"]) if set(o["photos"]) & set(sel)), default=len(etat["objets"]) - 1)
        retirer(etat, sel)
        etat["objets"].insert(pos + 1, {"photos": sel, "principale": sel[0]})
    elif t == "deplacer":
        cible = next((o for o in etat["objets"] if o["num"] == int(a["vers"])), None)
        if not cible:
            raise ValueError("cet objet n'existe plus : recharge la page")
        principale, avant = cible["principale"], a.get("avant")
        if avant in sel:  # déposé sur une photo déplacée : on vise la suivante qui reste en place
            suite = cible["photos"][cible["photos"].index(avant):] if avant in cible["photos"] else []
            avant = next((p for p in suite if p not in sel), None)
        retirer(etat, sel)
        i = cible["photos"].index(avant) if avant in cible["photos"] else len(cible["photos"])
        cible["photos"][i:i] = sel
        cible["principale"] = principale  # ranger ou ajouter des photos ne change pas la principale
    elif t == "fusionner":
        touches = [o for o in etat["objets"] if set(o["photos"]) & set(sel)]
        if touches:
            dest = touches[0]
            for o in touches[1:]:
                dest["photos"] += o["photos"]
                o["photos"] = []
    elif t == "principale":
        for o in etat["objets"]:  # une par objet : on peut en choisir plusieurs d'un coup
            choix = [p for p in sel if p in o["photos"]]
            if choix:
                o["principale"] = choix[0]
                o["photos"].remove(choix[0])
                o["photos"].insert(0, choix[0])
    elif t in ("ensemble", "ecart"):
        retirer(etat, sel)
        etat[t] += sel
    elif t == "remettre":
        retirer(etat, sel)
        etat["objets"].append({"photos": sel, "principale": sel[0]})
    nettoyer(etat)
    return numeroter(etat)


def appliquer(etat):
    """Ajoute à l'album les photos rangées en objets, puis une pile Immich par objet de 2 photos ou plus."""
    faites, erreurs = 0, []
    a_ajouter = [p for o in etat["objets"] for p in o["photos"]]
    try:
        immich(f"/albums/{etat['album']}/assets", {"ids": a_ajouter}, "PUT")
    except Exception as e:  # noqa: BLE001
        erreurs.append(f"album : {e}")
    try:
        piles = {a["id"]: st for st in immich("/stacks") for a in st["assets"]}
    except Exception:  # noqa: BLE001
        piles = {}
    for i, o in enumerate(etat["objets"], 1):
        if len(o["photos"]) < 2:
            continue
        actuelle = piles.get(o["principale"])
        if actuelle and actuelle["primaryAssetId"] == o["principale"] and {a["id"] for a in actuelle["assets"]} == set(o["photos"]):
            continue  # déjà conforme : on ne recrée pas la pile (son identifiant reste stable)
        ids = [o["principale"]] + [p for p in o["photos"] if p != o["principale"]]
        try:
            immich("/stacks", {"assetIds": ids}, "POST")
            faites += 1
        except Exception as e:  # noqa: BLE001
            erreurs.append(f"objet {o.get('num', i):03d} : {e}")
    return {"piles": faites, "erreurs": erreurs}


TAG_RELEVE = "À identifier"
_CACHE = {}


def tag_releve_id():
    for t in immich("/tags"):
        if t["value"] == TAG_RELEVE:
            return t["id"]
    return immich("/tags", {"name": TAG_RELEVE}, "POST")["id"]


def fichier_legendes(job):
    return dossier(job) / "revue" / "legendes.json"


def lire_legendes(job):
    f = fichier_legendes(job)
    return json.loads(f.read_text()) if f.exists() else {}


def lire_auto(job):
    """Textes lus automatiquement (identification), par photo."""
    res = {}
    for f in sorted((dossier(job) / "identification").glob("*.json")):
        try:
            r = json.loads(f.read_text())
        except ValueError:
            continue
        for rel in r.get("releves", []):
            i = int(rel.get("photo", 0))
            if 1 <= i <= len(r.get("_photos", [])) and rel.get("texte_lu"):
                res[r["_photos"][i - 1]] = rel["texte_lu"]
    return res


def details(job):
    """Légendes de Ben (stockées par Digiwen) + textes lus automatiquement.
    Immich ne garde pas les descriptions des bibliothèques externes (sidecar non inscriptible) : Digiwen fait foi."""
    leg, auto = lire_legendes(job), lire_auto(job)
    return {pid: {"d": v.get("d", ""), "r": v.get("r", False), "a": auto.get(pid, "")} for pid, v in leg.items()} | \
           {pid: {"d": "", "r": False, "a": t} for pid, t in auto.items() if pid not in leg}


def enregistrer_photo(job, pid, legende, releve):
    leg = lire_legendes(job)
    leg[pid] = {"d": legende, "r": releve}
    f = fichier_legendes(job)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(leg, ensure_ascii=False, indent=1))
    tmp.replace(f)
    try:  # tag Immich en plus, pour retrouver les relevés depuis l'app
        tid = tag_releve_id()
        immich(f"/tags/{tid}/assets", {"ids": [pid]}, "PUT" if releve else "DELETE")
    except Exception:  # noqa: BLE001
        pass


def apercu(job, pid):
    d = dossier(job) / "revue" / "p"
    d.mkdir(exist_ok=True)
    f = d / f"{pid}.jpg"
    if not f.exists():
        f.write_bytes(immich(f"/assets/{pid}/thumbnail?size=preview", raw=True))
    return f.read_bytes()


def fiches(job):
    """Réf., titre et statut des fiches Airtable, avec la photo qui les relie à leur objet (lien Immich des notes)."""
    try:
        lues = fiches_lot.lire_fiches(job)
    except SystemExit as e:  # clé Airtable absente
        raise RuntimeError(str(e)) from None
    liens = [(f, re.search(r"/photos/([0-9a-f-]{36})", f["notes"] or "")) for f in lues]
    return [{"ref": f["sku"][len(job) + 1:], "titre": f["titre"] or "", "statut": f["statut"] or "",
             "photo": m.group(1) if m else None} for f, m in liens]


def a_appliquer(job):
    """Vrai si la revue a changé depuis le dernier « Appliquer dans Immich » (ou s'il a eu des erreurs)."""
    etat, fait = dossier(job) / "revue" / "etat.json", dossier(job) / "revue" / "applique.json"
    if not etat.exists():
        return False
    return not fait.exists() or etat.stat().st_mtime > fait.stat().st_mtime or bool(json.loads(fait.read_text()).get("erreurs"))


def catalogue_pdf(job):
    """Régénère le brouillon du catalogue avec l'état actuel de la revue et d'Airtable, et rend le fichier."""
    if not (dossier(job) / "revue" / "etat.json").exists():
        raise ValueError("job inconnu")
    with VERROU_PDF:
        r = subprocess.run([sys.executable, str(EXPORT_PDF), "--job", job], capture_output=True, text=True, timeout=300)
        if r.returncode:
            raise RuntimeError((r.stderr.strip().splitlines() or ["échec de l'export"])[-1])
        return Path(r.stdout.strip().splitlines()[-1].split(" · ", 1)[1]).read_bytes()


PAGE = (Path(__file__).with_name("revue_app.html")).read_text


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def envoyer(self, code, corps, type_="application/json"):
        b = corps if isinstance(corps, bytes) else (json.dumps(corps, ensure_ascii=False) if type_ == "application/json" else corps).encode()
        self.send_response(code)
        self.send_header("Content-Type", type_ + ("; charset=utf-8" if not type_.startswith(("image", "application/pdf")) else ""))
        self.send_header("Cache-Control", "max-age=86400" if type_.startswith("image") else "no-store")
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        try:
            m = re.fullmatch(r"/job/([A-Z0-9-]+)/?", self.path)
            if m:
                return self.envoyer(200, PAGE().replace("__JOB__", m.group(1)), "text/html")
            m = re.fullmatch(r"/api/([A-Z0-9-]+)/etat", self.path)
            if m:
                with VERROU:
                    e = lire_etat(m.group(1))
                e = {k: v for k, v in e.items() if k != "historique"} | {"annulable": bool(e["historique"]), "a_appliquer": a_appliquer(m.group(1))}
                try:
                    e["details"] = details(m.group(1))
                except Exception:  # noqa: BLE001
                    e["details"] = {}
                return self.envoyer(200, e)
            m = re.fullmatch(r"/api/([A-Z0-9-]+)/fiches", self.path)
            if m:
                return self.envoyer(200, fiches(m.group(1)))
            m = re.fullmatch(r"/job/([A-Z0-9-]+)/catalogue\.pdf", self.path)
            if m:
                return self.envoyer(200, catalogue_pdf(m.group(1)), "application/pdf")
            m = re.fullmatch(r"/v/([A-Z0-9-]+)/([0-9a-f-]{36})\.webp", self.path)
            if m:
                f = dossier(m.group(1)) / "revue" / "v" / f"{m.group(2)}.webp"
                if not f.exists():
                    f.write_bytes(immich(f"/assets/{m.group(2)}/thumbnail?size=thumbnail", raw=True))
                return self.envoyer(200, f.read_bytes(), "image/webp")
            m = re.fullmatch(r"/p/([A-Z0-9-]+)/([0-9a-f-]{36})\.jpg", self.path)
            if m:
                return self.envoyer(200, apercu(*m.groups()), "image/jpeg")
            m = re.fullmatch(r"/api/([A-Z0-9-]+)/doublons/(strict|normal|large)", self.path)
            if m:
                job = m.group(1)
                with VERROU:
                    e = lire_etat(job)
                return self.envoyer(200, doublons.chercher(e["objets"], details(job),
                                                           lambda pid: Image.open(io.BytesIO(apercu(job, pid))),
                                                           doublons.SEUILS[m.group(2)]))
            if self.path in ("/", ""):
                jobs = sorted(p.name for p in JOBS.iterdir() if (p / "propositions.json").exists())
                liens = "".join(f'<li><a href="/job/{j}/">{j}</a></li>' for j in jobs)
                return self.envoyer(200, f"<!doctype html><meta charset=utf-8><title>Digiwen — revue</title><h1>Jobs</h1><ul>{liens}</ul>", "text/html")
            self.envoyer(404, {"erreur": "introuvable"})
        except Exception as e:  # noqa: BLE001
            self.envoyer(500, {"erreur": str(e)})

    def do_POST(self):
        try:
            n = int(self.headers.get("Content-Length", 0))
            a = json.loads(self.rfile.read(n) or b"{}")
            m = re.fullmatch(r"/api/([A-Z0-9-]+)/photo/([0-9a-f-]{36})", self.path)
            if m:
                e = lire_etat(m.group(1))
                if m.group(2) not in e["infos"]:
                    return self.envoyer(404, {"erreur": "photo hors du lot"})
                with VERROU:
                    enregistrer_photo(m.group(1), m.group(2), str(a.get("legende", ""))[:2000], bool(a.get("releve")))
                return self.envoyer(200, {"ok": True})
            m = re.fullmatch(r"/api/([A-Z0-9-]+)/(action|appliquer)", self.path)
            if not m:
                return self.envoyer(404, {"erreur": "introuvable"})
            job = m.group(1)
            with VERROU:
                e = lire_etat(job)
                if m.group(2) == "action":
                    e = agir(e, a)
                    ecrire_etat(job, e)
                    return self.envoyer(200, {"ok": True})
                r = appliquer(e)
                (dossier(job) / "revue" / "applique.json").write_text(json.dumps(r, ensure_ascii=False))
                return self.envoyer(200, r)
        except Exception as e:  # noqa: BLE001
            self.envoyer(500, {"erreur": str(e)})


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--bind", default="10.0.0.1")
    ap.add_argument("--port", type=int, default=8790)
    a = ap.parse_args()
    ThreadingHTTPServer((a.bind, a.port), H).serve_forever()
