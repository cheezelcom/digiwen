#!/usr/bin/env python3
"""Identification d'objets d'un lot (pilote) : lecture des photos, recherche en ligne, vérification.

Pour chaque objet demandé : copie les aperçus des photos dans un dossier de travail, lance `claude -p`
(forfait de Ben, outils limités à Read, WebSearch, WebFetch) et enregistre le résultat JSON dans
jobs/<job>/identification/<num>.json. Puis, sur les photos de relevé (étiquette, plaque, référence) :
les textes lus sont gardés dans le JSON et affichés dans l'outil de revue (Immich ne conserve pas les
descriptions des bibliothèques externes). Pas d'estimation de prix.

Usage : python3 worker/identifier.py --job SAM-STMARTIN-01 --objets 5,13,18,20
"""
import argparse, json, subprocess

from fiches_lot import JOBS
from publier_lot import api

CONSIGNE = """Tu identifies un objet d'un vide-maison à partir de ses photos, pour une fiche de vente.
Photos (lis-les toutes avec Read) :
{photos}
Légendes écrites par Ben (font foi, notamment les dimensions) : {legendes}
Ce que Ben dit de l'objet (fait foi) : {precision}
Photos marquées « relevé » par Ben (étiquette, plaque, référence) : {releves}

Étapes :
1. Décris l'objet (nature, matière, couleur, style, époque probable) et lis tout texte visible : marque, modèle,
   référence, numéro de série, EAN, plaque, étiquette, poinçon, dimensions sur un mètre.
2. S'il y a une marque ou une référence lisible, cherche-la en ligne (WebSearch, WebFetch) pour trouver le produit exact
   et ses caractéristiques. Ne cherche PAS de prix.
3. Vérifie que le produit trouvé correspond bien à ce que montrent les photos. En cas de doute, dis-le.
4. N'invente rien : un champ inconnu reste vide. Pour un texte partiellement lisible, ne transcris que les lettres
   dont tu es sûr et remplace le reste par [illisible] ; ne complète jamais un mot par déduction.
5. Dans "releves", ne mets que les photos portant un vrai texte d'identification (marque, modèle, référence, série,
   plaque, étiquette, mesure). Pas les logos répétés ni les photos d'ensemble.
6. Dans "a_confirmer", ne demande pas de mesurer l'objet : Ben ne relève les dimensions que quand c'est utile.
   Utilise les mesures qu'il donne, sans réclamer celles qui manquent.
7. La description et le titre seront publiés : n'y mets ni numéro de série, ni nom, adresse ou téléphone lus sur les photos,
   et n'y renvoie pas à une photo par son numéro. Signale honnêtement les défauts visibles.

Réponds UNIQUEMENT par un objet JSON, sans texte autour :
{{"titre": "titre d'annonce court et précis", "categorie": "", "marque": "", "modele": "", "reference": "",
 "numero_serie": "", "ean": "", "dimensions": "", "matiere": "", "couleur": "", "epoque": "",
 "caracteristiques": ["..."], "etat": "used|new|refurbished", "etat_visible": "", "description": "3 à 5 phrases neutres pour l'annonce",
 "releves": [{{"photo": 1, "texte_lu": "texte exact lu sur cette photo"}}],
 "sources": [{{"titre": "", "url": ""}}], "confiance": "haute|moyenne|basse", "a_confirmer": ["..."]}}
"photo" est le numéro de la photo dans la liste ci-dessus."""


def legendes(job):
    f = JOBS / job / "revue" / "legendes.json"
    return json.loads(f.read_text()) if f.exists() else {}


def json_de(texte):
    debut, fin = texte.find("{"), texte.rfind("}")
    return json.loads(texte[debut:fin + 1])


def reponse(r):
    """Objet JSON rendu par `claude -p`, ou une erreur qui dit ce que Claude a répondu (limite du forfait, connexion…)."""
    try:
        texte = json.loads(r.stdout).get("result") or ""
    except ValueError:
        texte = r.stdout
    try:
        return json_de(texte)
    except ValueError:
        raise RuntimeError((texte or r.stderr).strip()[:200] or "Claude n'a rien répondu (limite du forfait ?)") from None


def identifier(job, objet, precision=""):
    travail = JOBS / job / "identification" / f"{objet['num']:03d}"
    travail.mkdir(parents=True, exist_ok=True)
    chemins, legs, rels, ben = [], {}, [], legendes(job)
    for i, pid in enumerate(objet["photos"], 1):
        f = travail / f"{i:02d}.jpg"  # réécrite à chaque fois : le rang des photos change avec les corrections
        f.write_bytes(api(f"/assets/{pid}/thumbnail?size=preview", raw=True))
        chemins.append(f"{i}. {f}")
        if (l := ben.get(pid, {}).get("d")):
            legs[i] = l
        if ben.get(pid, {}).get("r"):
            rels.append(i)
    consigne = CONSIGNE.format(photos="\n".join(chemins), legendes=json.dumps(legs, ensure_ascii=False) if legs else "aucune",
                               precision=precision or "rien de plus",
                               releves=", ".join(map(str, rels)) or "aucune (repère-les toi-même)")
    r = subprocess.run(["claude", "-p", consigne, "--output-format", "json", "--max-turns", "30",
                        "--allowedTools", "Read,WebSearch,WebFetch", "--disallowedTools", "Bash,Write,Edit"],
                       cwd=travail, capture_output=True, text=True, timeout=900, stdin=subprocess.DEVNULL)
    res = reponse(r)
    res["_objet"], res["_photos"] = objet["num"], objet["photos"]
    (JOBS / job / "identification" / f"{objet['num']:03d}.json").write_text(json.dumps(res, indent=1, ensure_ascii=False))
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    ap.add_argument("--objets", required=True, help="numéros séparés par des virgules")
    a = ap.parse_args()
    etat = json.loads((JOBS / a.job / "revue" / "etat.json").read_text())
    voulus = {int(x) for x in a.objets.split(",")}
    for o in etat["objets"]:
        if o.get("num") in voulus:
            try:
                res = identifier(a.job, o)
                print(f"{o['num']:03d} · {res.get('titre')} · confiance {res.get('confiance')} · {len(res.get('sources', []))} source(s)")
            except Exception as e:  # noqa: BLE001
                print(f"{o['num']:03d} · ÉCHEC : {e}")


if __name__ == "__main__":
    main()
