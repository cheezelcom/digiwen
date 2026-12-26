#!/usr/bin/env python3
"""Remplit les fiches Airtable encore vides : identification, description et prix estimé.

Une fiche est créée sans description quand Ben valide l'objet dans l'outil de revue (synchro.py). Ce script lance
identifier.py puis estimer_prix.py pour ces objets et remplit leur fiche. Une identification ou une estimation déjà faite
pour les mêmes photos est réutilisée. Un titre saisi par Ben est gardé, « Prix » n'est jamais rempli et le statut reste
« À compléter » : c'est Ben qui valide. Les fiches qui ont une description ne sont pas touchées.

À lancer à la main en attendant l'étape 2 de l'outil de revue.
Usage : python3 worker/completer_fiches.py --job SAM-STMARTIN-01 [--objets 41,42] [--essai]
"""
import argparse, json, re, sys
from datetime import date

import estimer_prix, identifier
from apercus_airtable import appeler
from fiches_lot import AIRTABLE, BASE, CHAMPS, JOBS, TABLE, cle_airtable, lire_etat, lire_fiches, numero, objet_de
from synchro import LIEN

ETAT, CANAUX = "fldtAzRszxoH5lWkR", "fldh0CkcQcKAPbcEx"
MARQUE, CATEGORIE, ETIQUETTE = "fldfXBlydiTuD2wNT", "fldS6xmjBNsdeFoo3", "fldfxkb3P9Bogx2Rr"
ESTIMATION = "flddsrSCQVIwj6qvM"
DETAILS = {"modele": "Modele", "reference": "Reference", "dimensions": "Dimensions", "matiere": "Matiere",
           "epoque": "Epoque", "etat_visible": "Etat visible"}


def texte_estimation(p):
    bas, haut = p["fourchette"]
    lignes = [f"Fourchette : {bas}–{haut} € · confiance {p.get('confiance', 'basse')}"]
    if p.get("prix_neuf_indicatif"):
        lignes.append(f"Prix neuf indicatif : {p['prix_neuf_indicatif']} €")
    lignes += ["", p.get("justification", "")]
    if p.get("conseil_vente"):
        lignes += ["", f"Conseil : {p['conseil_vente']}"]
    if p.get("comparables"):
        lignes += ["", "Comparables :"] + [f"- {c.get('titre', '')} : {c.get('prix', '?')} € ({c.get('site', '')}) {c.get('url', '')}"
                                          for c in p["comparables"]]
    return "\n".join(lignes)


def texte_notes(r, objet):
    lignes = [f"[auto] Identification du {date.today():%d/%m} · confiance {r.get('confiance', 'basse')} · {len(objet['photos'])} photo(s)"]
    if r.get("a_confirmer"):
        lignes += ["À confirmer :"] + [f"- {x}" for x in r["a_confirmer"]]
    if urls := [s["url"] for s in r.get("sources", []) if s.get("url")]:
        lignes += ["Sources :"] + [f"- {u}" for u in urls]
    return "\n".join(lignes + [f"Immich : {LIEN}{objet['principale']}"])


def champs_fiche(f, objet, r, p):
    details = "\n".join(f"{nom} : {r[k]}" for k, nom in DETAILS.items() if r.get(k))
    provisoire = re.fullmatch(r"Objet \d{3}", f["titre"] or "")
    champs = {CHAMPS["titre"]: r["titre"] if provisoire or not f["titre"] else None, CHAMPS["estime"]: p["prix_propose"],
              CHAMPS["description"]: f"{r.get('description', '')}\n\n{details}".strip(),
              CHAMPS["notes"]: texte_notes(r, objet), ESTIMATION: texte_estimation(p), ETAT: "used", CANAUX: ["Facebook"],
              MARQUE: r.get("marque"), CATEGORIE: r.get("categorie"),
              ETIQUETTE: "\n".join(f"Photo {x['photo']} : {x['texte_lu']}" for x in r.get("releves", []) if x.get("texte_lu"))}
    return {k: v for k, v in champs.items() if v not in (None, "")}


def deja_fait(fichier, objet):
    """Résultat enregistré, s'il porte sur les mêmes photos."""
    if fichier.exists():
        r = json.loads(fichier.read_text())
        if set(r.get("_photos", [])) == set(objet["photos"]):
            return r
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    ap.add_argument("--objets", help="numéros d'objet, séparés par des virgules (défaut : toutes les fiches vides)")
    ap.add_argument("--essai", action="store_true", help="liste les fiches concernées, sans rien lancer ni modifier")
    a = ap.parse_args()
    cle, etat = cle_airtable(), lire_etat(a.job)
    voulus = {int(x) for x in a.objets.split(",")} if a.objets else None
    vides = [(f, o) for f in lire_fiches(a.job) if not f["description"] and f["statut"] == "À compléter" and (o := objet_de(f, etat))
             and (voulus is None or numero(f) in voulus)]
    if not vides:
        return print("Aucune fiche à remplir.")
    echecs = 0
    for f, o in vides:
        num = o["num"]  # nom des fichiers d'identification et de prix
        if a.essai:
            print(f"{f['sku']} · {len(o['photos'])} photo(s)")
            continue
        try:
            print(f"{f['sku']} · identification et estimation (quelques minutes)…", flush=True)
            r = deja_fait(JOBS / a.job / "identification" / f"{num:03d}.json", o)
            f_prix = JOBS / a.job / "prix" / f"{num:03d}.json"
            p = json.loads(f_prix.read_text()) if r and f_prix.exists() else None
            r = r or identifier.identifier(a.job, o)
            p = p or estimer_prix.estimer(a.job, num)
            appeler(cle, f"{AIRTABLE}/{BASE}/{TABLE}/{f['id']}", {"fields": champs_fiche(f, o, r, p)}, "PATCH")
            print(f"{f['sku']} · {r['titre']} · {p['prix_propose']} € estimés · confiance {r.get('confiance')}", flush=True)
        except Exception as e:  # noqa: BLE001
            echecs += 1
            print(f"{f['sku']} · ÉCHEC, fiche inchangée : {e}", flush=True)
    sys.exit(1 if echecs else 0)


if __name__ == "__main__":
    main()
