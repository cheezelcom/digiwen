#!/usr/bin/env python3
"""Contrôle automatique des photos d'un lot, avant la revue. Lecture seule côté Immich.

- photos sensibles : visages repérés par Immich, et textes lus par Immich (n° de série, téléphone, e-mail, adresse,
  plaque d'immatriculation, IBAN). Elles restent dans l'objet mais ne sortent pas sans l'accord de Ben.
- prises presque identiques (doublons.py) et photos nettement plus floues que les autres du même objet : suggestions.

Résultat dans jobs/<job>/revue/analyse.json, affiché par l'outil de revue. Une photo déjà contrôlée n'est pas reprise.
Le contrôle aide Ben mais ne le remplace pas : un visage ou un texte peut échapper à Immich.

Usage : python3 worker/analyser_lot.py --job SAM-STMARTIN-01
"""
import argparse, io, json, re, urllib.error
from concurrent.futures import ThreadPoolExecutor

from PIL import Image

import doublons
from fiches_lot import JOBS
from publier_lot import api

MOTIFS = {
    "n° de série": r"\bs\s?/\s?n\b|\bserial\b|\bn[°ºo]?\.?\s*(de\s+)?s[ée]rie\b",
    "téléphone": r"(?<!\d)(\+33\s?|0)[1-9]([ .-]?\d{2}){4}(?!\d)",
    "e-mail": r"[\w.+-]+@[\w-]+\.[a-z]{2,}",
    "adresse": r"\b\d{1,4}\s*(bis|ter)?,?\s+(rue|avenue|av\.|chemin|impasse|route|place|boulevard|bd|all[ée]e|quai)\s+\w",
    "plaque d'immatriculation": r"\b[a-hj-np-tv-z]{2}[- ]\d{3}[- ][a-hj-np-tv-z]{2}\b",
    "IBAN": r"\bfr\d{2}(\s?[a-z0-9]{4}){5}",
}
FLOU = 0.25  # part de la netteté de la meilleure photo de l'objet, en dessous de laquelle une photo est signalée


def textes_sensibles(texte):
    return [nom for nom, motif in MOTIFS.items() if re.search(motif, texte, re.I)]


def sensible(pid):
    """(raisons, contrôles impossibles) pour une photo."""
    raisons, absents = [], []
    for nom, chemin in (("visages", f"/faces?id={pid}"), ("textes", f"/assets/{pid}/ocr")):
        try:
            res = api(chemin) or []
        except (urllib.error.URLError, ValueError):  # version d'Immich ou droits de la clé insuffisants
            absents.append(nom)
            continue
        if nom == "visages":
            raisons += ["visage"] if res else []
        else:
            raisons += textes_sensibles(" ".join(x.get("text") or "" for x in res))
    return raisons, absents


def apercu(job, pid):
    """Aperçu Immich (1440 px), gardé dans le dossier du job."""
    d = JOBS / job / "revue" / "p"
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{pid}.jpg"
    if not f.exists():
        f.write_bytes(api(f"/assets/{pid}/thumbnail?size=preview", raw=True))
    return f.read_bytes()


def lire(job):
    f = JOBS / job / "revue" / "analyse.json"
    return json.loads(f.read_text()) if f.exists() else {"photos": {}, "absents": []}


def analyser(job, objets, autres=(), dire=print, regroupe=False):
    """Contrôle les photos des objets et des bacs ; rend l'analyse complète du lot.

    regroupe : les objets ont été refaits, les comparaisons entre photos d'un même objet aussi."""
    analyse = lire(job)
    faites = analyse["photos"]
    a_voir = [p for p in [*(p for o in objets for p in o["photos"]), *autres] if p not in faites or faites[p].get("absents")]
    with ThreadPoolExecutor(6) as groupe:
        for i, _ in enumerate(groupe.map(lambda p: apercu(job, p), a_voir), 1):
            if i % 20 == 0 or i == len(a_voir):
                dire(f"Photos chargées : {i} sur {len(a_voir)}")
        for i, (pid, (raisons, absents)) in enumerate(zip(a_voir, groupe.map(sensible, a_voir)), 1):
            faites[pid] = ({"sens": raisons} if raisons else {}) | ({"absents": absents} if absents else {})
            if i % 20 == 0 or i == len(a_voir):
                dire(f"Contrôle des photos sensibles : {i} sur {len(a_voir)}")
    sig = doublons.signatures(lambda pid: Image.open(io.BytesIO(apercu(job, pid))))
    nouvelles = set(a_voir)
    a_comparer = [o for o in objets if (regroupe or nouvelles & set(o["photos"])) and len(o["photos"]) > 1]
    if regroupe:
        for v in faites.values():
            v.pop("flou", None), v.pop("double", None)
    for i, o in enumerate(a_comparer, 1):
        dire(f"Doublons et photos floues : objet {i} sur {len(a_comparer)}")
        nettete = max(sig(p)["nettete"] for p in o["photos"])
        for p in o["photos"]:
            if sig(p)["nettete"] < FLOU * nettete:
                faites[p]["flou"] = True
        for d in doublons.chercher([o], {}, sig, doublons.SEUILS["normal"]):
            faites[d["photo"]]["double"] = d["garde"]
    analyse["absents"] = sorted({x for v in faites.values() for x in v.get("absents", [])})
    f = JOBS / job / "revue" / "analyse.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(analyse, ensure_ascii=False))
    tmp.replace(f)
    return analyse


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    a = ap.parse_args()
    etat = json.loads((JOBS / a.job / "revue" / "etat.json").read_text())
    r = analyser(a.job, etat["objets"], etat.get("a_trier", []))
    n = sum(bool(v.get("sens")) for v in r["photos"].values())
    print(f"{len(r['photos'])} photo(s) contrôlée(s), {n} sensible(s)"
          + (f". Non contrôlé : {', '.join(r['absents'])}" if r["absents"] else ""))


if __name__ == "__main__":
    main()
