#!/usr/bin/env python3
"""Crée la fiche Airtable des objets de la revue qui n'en ont pas encore.

Pour chaque objet sans fiche : identification (identifier.py), estimation du prix (estimer_prix.py), puis création de la
fiche avec la référence suivante du lot et la photo principale. Une identification ou une estimation déjà faite pour les
mêmes photos est réutilisée. Le lot et le propriétaire sont repris des fiches existantes. La fiche reste « À compléter » et
« Prix » reste vide : c'est Ben qui valide. Les fiches existantes ne sont jamais modifiées.

Lancé par « Mettre à jour » dans l'outil de revue, après l'ajout des photos à l'album du lot. Utilisable aussi à la main.
Usage : python3 worker/nouvelles_fiches.py --job SAM-STMARTIN-01 [--objets 47] [--essai]
"""
import argparse, io, json, re, sys, urllib.request
from datetime import date

import estimer_prix, identifier
from apercus_airtable import appeler, envoyer
from fiches_lot import AIRTABLE, BASE, CHAMPS, JOBS, TABLE, cle_airtable, lire_etat, lire_fiches, photo_propre
from publier_lot import album_assets, api

LIEN = "https://photos.paprika.lan/photos/"
LOT, PROPRIETAIRE, ETAT, CANAUX = "fldKVpHRuDrmWBM3V", "fldjClRkF6MlPHT42", "fldtAzRszxoH5lWkR", "fldh0CkcQcKAPbcEx"
MARQUE, CATEGORIE, ETIQUETTE = "fldfXBlydiTuD2wNT", "fldS6xmjBNsdeFoo3", "fldfxkb3P9Bogx2Rr"
PILE, ESTIMATION = "fld6BYuIM30x4SeAu", "flddsrSCQVIwj6qvM"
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


def champs_fiche(sku, objet, r, p, pile, liens):
    details = "\n".join(f"{nom} : {r[k]}" for k, nom in DETAILS.items() if r.get(k))
    champs = {CHAMPS["titre"]: r["titre"], CHAMPS["sku"]: sku, CHAMPS["statut"]: "À compléter",
              CHAMPS["estime"]: p["prix_propose"], CHAMPS["description"]: f"{r.get('description', '')}\n\n{details}".strip(),
              CHAMPS["notes"]: texte_notes(r, objet), ESTIMATION: texte_estimation(p), PILE: pile, ETAT: "used",
              CANAUX: ["Facebook"], MARQUE: r.get("marque"), CATEGORIE: r.get("categorie"),
              ETIQUETTE: "\n".join(f"Photo {x['photo']} : {x['texte_lu']}" for x in r.get("releves", []) if x.get("texte_lu")), **liens}
    return {k: v for k, v in champs.items() if v not in (None, "")}


def liens_du_lot(cle, fiche_id):
    """Lot et propriétaire, repris d'une fiche existante du lot."""
    req = urllib.request.Request(f"{AIRTABLE}/{BASE}/{TABLE}/{fiche_id}?returnFieldsByFieldId=true",
                                 headers={"Authorization": f"Bearer {cle}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        champs = json.load(r)["fields"]
    return {k: champs[k] for k in (LOT, PROPRIETAIRE) if champs.get(k)}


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
    ap.add_argument("--objets", help="numéros d'objet de la revue, séparés par des virgules (défaut : tous ceux sans fiche)")
    ap.add_argument("--essai", action="store_true", help="liste les objets concernés, sans rien lancer ni créer")
    a = ap.parse_args()
    cle, etat = cle_airtable(), lire_etat(a.job)
    fiches = lire_fiches(a.job)
    if not fiches:
        sys.exit("Aucune fiche existante pour ce lot : lot et propriétaire inconnus.")
    liees = {m.group(1): f["sku"] for f in fiches if (m := re.search(r"/photos/([0-9a-f-]{36})", f["notes"] or ""))}
    nouveaux = [o for o in etat["objets"] if not set(o["photos"]) & set(liees)]
    if a.objets:
        voulus = {int(x) for x in a.objets.split(",")}
        if autres := voulus - {o["num"] for o in nouveaux}:
            sys.exit(f"Objet(s) absent(s) de la revue ou ayant déjà une fiche : {', '.join(map(str, sorted(autres)))}")
        nouveaux = [o for o in nouveaux if o["num"] in voulus]
    else:
        presentes = {p for o in etat["objets"] for p in o["photos"]}
        if perdues := sorted({f["sku"] for f in fiches} - {s for p, s in liees.items() if p in presentes}):
            print("Fiche(s) sans objet dans la revue : " + ", ".join(perdues))
            if nouveaux:  # un objet « sans fiche » est peut-être celui d'une de ces fiches
                sys.exit("Risque de doublon : précise les objets vraiment nouveaux avec --objets. Sans fiche : "
                         + ", ".join(str(o["num"]) for o in nouveaux))
    if not nouveaux:
        return print("Tous les objets ont une fiche.")
    album = {x["id"] for x in album_assets(etat["album"])}
    if absents := [o["num"] for o in nouveaux if not set(o["photos"]) <= album]:
        sys.exit(f"Objet(s) {', '.join(map(str, absents))} : photos absentes de l'album. Clique d'abord « Mettre à jour » dans l'outil de revue.")
    suivant = max(int(f["sku"].rsplit("-", 1)[1]) for f in fiches) + 1
    if a.essai:
        for i, o in enumerate(nouveaux):
            print(f"objet {o['num']:03d} · {len(o['photos'])} photo(s) → {a.job}-{suivant + i:03d}")
        return
    liens = liens_du_lot(cle, fiches[0]["id"])
    piles = {x["id"]: s["id"] for s in api("/stacks") for x in s["assets"]}
    echecs = 0
    for o in nouveaux:
        num, sku = o["num"], f"{a.job}-{suivant:03d}"
        try:
            print(f"objet {num:03d} · identification et estimation (quelques minutes)…", flush=True)
            r = deja_fait(JOBS / a.job / "identification" / f"{num:03d}.json", o)
            f_prix = JOBS / a.job / "prix" / f"{num:03d}.json"
            p = json.loads(f_prix.read_text()) if r and f_prix.exists() else None
            r = r or identifier.identifier(a.job, o)
            p = p or estimer_prix.estimer(a.job, num)
            champs = champs_fiche(sku, o, r, p, piles.get(o["principale"], f"asset:{o['principale']}"), liens)
            enreg = appeler(cle, f"{AIRTABLE}/{BASE}/{TABLE}", {"fields": champs}, "POST")["id"]
            suivant += 1
        except Exception as e:  # noqa: BLE001
            echecs += 1
            print(f"objet {num:03d} · ÉCHEC, aucune fiche créée : {e}", flush=True)
            continue
        print(f"{sku} · {r['titre']} · {p['prix_propose']} € estimés · confiance {r.get('confiance')}", flush=True)
        try:
            tampon = io.BytesIO()
            photo_propre(o["principale"]).save(tampon, "JPEG", quality=85)
            envoyer(cle, enreg, f"{sku[-3:]}.jpg", tampon.getvalue(), False)
        except Exception as e:  # noqa: BLE001
            echecs += 1
            print(f"{sku} · fiche créée mais photo non envoyée ({e}) : relance apercus_airtable.py", flush=True)
    sys.exit(1 if echecs else 0)


if __name__ == "__main__":
    main()
