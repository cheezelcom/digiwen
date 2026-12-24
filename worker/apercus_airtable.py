#!/usr/bin/env python3
"""Ajoute la photo principale de chaque objet dans le champ « Aperçu » de sa fiche Airtable.

La photo est stockée chez Airtable (visible des seuls collaborateurs de la base), sans métadonnées. Seules les photos
de l'album du lot sont prises. Une fiche qui a déjà un aperçu est ignorée : le script peut être relancé.
Le jeton Airtable doit avoir les droits data.records:read et data.records:write.

Usage : python3 worker/apercus_airtable.py --job SAM-STMARTIN-01 [--essai]
"""
import argparse, base64, io, json, os, sys, time, urllib.request

from fiches_lot import BASE, CHAMPS, cle_airtable, lire_etat, lire_fiches, photo_propre, photos_objet
from publier_lot import album_assets

ENVOI = os.environ.get("AIRTABLE_CONTENT_URL", "https://content.airtable.com/v0")


def envoyer(cle, enreg, nom, jpeg):
    corps = {"contentType": "image/jpeg", "filename": nom, "file": base64.b64encode(jpeg).decode()}
    req = urllib.request.Request(f"{ENVOI}/{BASE}/{enreg}/{CHAMPS['apercu']}/uploadAttachment", method="POST",
                                 data=json.dumps(corps).encode(),
                                 headers={"Authorization": f"Bearer {cle}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        r.read()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    ap.add_argument("--essai", action="store_true", help="liste ce qui serait ajouté, sans rien envoyer")
    a = ap.parse_args()
    cle, fiches, etat = cle_airtable(), lire_fiches(a.job), lire_etat(a.job)
    album = {x["id"] for x in album_assets(etat["album"])}
    faites, ignorees, echecs = 0, 0, 0
    for f in fiches:
        if f["apercu"]:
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
            if not a.essai:
                envoyer(cle, f["id"], f"{f['sku'][-3:]}.jpg", tampon.getvalue())
                time.sleep(0.25)  # limite Airtable : 5 requêtes par seconde
            faites += 1
            print(f"{f['sku']} · {len(tampon.getvalue()) // 1024} Ko", flush=True)
        except Exception as e:  # noqa: BLE001
            echecs += 1
            print(f"{f['sku']} · ÉCHEC : {e}", flush=True)
    print(f"{faites} photo(s) {'à ajouter' if a.essai else 'ajoutée(s)'}, {ignorees} déjà présente(s), {echecs} échec(s)")
    sys.exit(1 if echecs else 0)


if __name__ == "__main__":
    main()
