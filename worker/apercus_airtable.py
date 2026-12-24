#!/usr/bin/env python3
"""Ajoute la photo principale de chaque objet dans le champ « Aperçu » de sa fiche Airtable.

La photo est stockée chez Airtable (visible des seuls collaborateurs de la base), sans métadonnées. Seules les photos
de l'album du lot sont prises. Une fiche qui a déjà un aperçu est ignorée ; avec --maj, il est remplacé si la principale a
changé (une image ajoutée à la main dans « Aperçu » est alors remplacée aussi).
Le jeton Airtable doit avoir les droits data.records:read et data.records:write.

Usage : python3 worker/apercus_airtable.py --job SAM-STMARTIN-01 [--maj] [--essai]
"""
import argparse, base64, io, json, os, sys, time, urllib.request

from fiches_lot import AIRTABLE, BASE, CHAMPS, TABLE, cle_airtable, lire_etat, lire_fiches, photo_propre, photos_objet
from publier_lot import album_assets

ENVOI = os.environ.get("AIRTABLE_CONTENT_URL", "https://content.airtable.com/v0")


def appeler(cle, url, corps, methode):
    req = urllib.request.Request(url, method=methode, data=json.dumps(corps).encode(),
                                 headers={"Authorization": f"Bearer {cle}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)


def envoyer(cle, enreg, nom, jpeg, remplacer):
    corps = {"contentType": "image/jpeg", "filename": nom, "file": base64.b64encode(jpeg).decode()}
    res = appeler(cle, f"{ENVOI}/{BASE}/{enreg}/{CHAMPS['apercu']}/uploadAttachment", corps, "POST")
    if remplacer:  # la nouvelle photo est en place : on ne garde qu'elle
        nouvelle = res["fields"][CHAMPS["apercu"]][-1]["id"]
        appeler(cle, f"{AIRTABLE}/{BASE}/{TABLE}/{enreg}", {"fields": {CHAMPS["apercu"]: [{"id": nouvelle}]}}, "PATCH")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    ap.add_argument("--maj", action="store_true", help="remplace aussi les aperçus dont la principale a changé")
    ap.add_argument("--essai", action="store_true", help="liste ce qui serait ajouté, sans rien envoyer")
    a = ap.parse_args()
    cle, fiches, etat = cle_airtable(), lire_fiches(a.job), lire_etat(a.job)
    album = {x["id"] for x in album_assets(etat["album"])}
    faites, ignorees, echecs = 0, 0, 0
    for f in fiches:
        if f["apercu"] and not a.maj:
            ignorees += 1
            continue
        try:
            ids = photos_objet(f["notes"], etat, album)
            if not ids:
                raise ValueError("aucune photo dans l'album")
            if ids[0] not in {o["principale"] for o in etat["objets"]}:
                raise ValueError("la photo principale choisie dans la revue n'est pas dans l'album")
            tampon = io.BytesIO()
            photo_propre(ids[0]).save(tampon, "JPEG", quality=85)
            if f["apercu"] and [x["size"] for x in f["apercu"]] == [len(tampon.getvalue())]:
                ignorees += 1  # même image au même octet près
                continue
            if not a.essai:
                envoyer(cle, f["id"], f"{f['sku'][-3:]}.jpg", tampon.getvalue(), bool(f["apercu"]))
                time.sleep(0.25)  # limite Airtable : 5 requêtes par seconde
            faites += 1
            print(f"{f['sku']} · {len(tampon.getvalue()) // 1024} Ko", flush=True)
        except Exception as e:  # noqa: BLE001
            echecs += 1
            print(f"{f['sku']} · ÉCHEC : {e}", flush=True)
    print(f"{faites} photo(s) {'à ajouter' if a.essai else 'ajoutée(s)'}, {ignorees} inchangée(s), {echecs} échec(s)")
    sys.exit(1 if echecs else 0)


if __name__ == "__main__":
    main()
