#!/usr/bin/env python3
"""Verse dans la revue d'un lot (bac « À trier ») les photos d'une journée qui n'y sont pas encore.

Écarte les RAW (.dng) et les photos de la corbeille. N'ajoute rien à l'album Immich : c'est « Appliquer »
qui le fait pour les photos rangées en objets.

Usage : python3 worker/ajouter_a_trier.py --job SAM-STMARTIN-01 --jour 2026-12-18
"""
import argparse, json, urllib.request
from datetime import datetime, timedelta
from pathlib import Path

IMMICH = "http://10.0.0.1:2283/api"
KEY = Path("/srv/paprika/private/immich/.api-key").read_text().strip()
JOBS = Path("/srv/data/digiwen/capture/digiwen/jobs")


def chercher(filtre):
    items, page = [], 1
    while page:
        req = urllib.request.Request(IMMICH + "/search/metadata", data=json.dumps({**filtre, "size": 250, "page": page}).encode(),
                                     headers={"x-api-key": KEY, "Content-Type": "application/json"})
        res = json.load(urllib.request.urlopen(req, timeout=60))
        items += res["assets"]["items"]
        page = int(res["assets"]["nextPage"]) if res["assets"].get("nextPage") else None
    return items


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    ap.add_argument("--jour", required=True)
    a = ap.parse_args()
    f = JOBS / a.job / "revue" / "etat.json"
    etat = json.loads(f.read_text())
    deja = set(etat["infos"])
    d = datetime.fromisoformat(a.jour)
    photos = chercher({"takenAfter": (d - timedelta(hours=2)).isoformat() + ".000Z",
                       "takenBefore": (d + timedelta(hours=26)).isoformat() + ".000Z"})
    photos = sorted([p for p in photos if p["type"] == "IMAGE" and p["localDateTime"].startswith(a.jour)
                     and not p["originalFileName"].lower().endswith(".dng") and p["id"] not in deja],
                    key=lambda p: p["localDateTime"])
    for p in photos:
        t = datetime.fromisoformat(p["localDateTime"].replace("Z", ""))
        etat["infos"][p["id"]] = {"h": t.strftime("%d/%m %H:%M:%S"), "f": p["originalFileName"]}
    etat["a_trier"] = etat.get("a_trier", []) + [p["id"] for p in photos]
    f.write_text(json.dumps(etat, ensure_ascii=False))
    print(len(photos), "photo(s) ajoutée(s) au bac À trier")


if __name__ == "__main__":
    main()
