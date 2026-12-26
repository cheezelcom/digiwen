#!/usr/bin/env python3
"""Estimation de prix des objets d'un lot, à partir de leur fiche d'identification.

Pour chaque objet : lance `claude -p` (forfait de Ben, outils Read, WebSearch, WebFetch) avec la fiche
identification/<num>.json et la photo principale, cherche des annonces ou ventes d'occasion comparables
(Leboncoin, eBay, Selency, Le Bon Coin Pro, sites d'enchères…) et enregistre le résultat dans
jobs/<job>/prix/<num>.json, puis dans « Prix estimé » et « Estimation prix » si la fiche n'a pas encore d'estimation. Ben valide ou corrige ensuite le prix dans Airtable : rien n'est publié.

Usage : python3 worker/estimer_prix.py --job SAM-STMARTIN-01 [--objets 1,2,3]
"""
import argparse, json, subprocess

from apercus_airtable import appeler
from fiches_lot import AIRTABLE, BASE, CHAMPS, JOBS, TABLE, cle_airtable, lire_etat, lire_fiches, objet_de
from identifier import reponse

ESTIMATION = "flddsrSCQVIwj6qvM"

CONSIGNE = """Tu estimes le prix de vente d'occasion, en France, d'un objet issu d'un vide-maison (vente entre
particuliers, objet vendu en l'état, à récupérer sur place dans le Gard / l'Ardèche).
Fiche d'identification (JSON) :
{fiche}
Photo principale (lis-la avec Read) : {photo}

Étapes :
1. Cherche en ligne (WebSearch, WebFetch) des annonces ou ventes comparables : même modèle si la référence est
   connue, sinon objets équivalents (type, matière, époque, état). Sites utiles : leboncoin.fr, ebay.fr (ventes
   terminées si possible), selency.fr, rakuten.fr, label-emmaus.co, sites d'enchères.
2. Retiens 2 à 5 comparables réels, avec leur prix et leur lien. N'invente aucun prix ni aucun lien.
3. Tiens compte de l'état visible, du fait que le fonctionnement n'est pas testé si c'est le cas, et de la vente
   rapide en lot (vide-maison) : le prix proposé doit permettre de vendre en quelques semaines.
4. Si tu ne trouves aucun comparable fiable, donne une fourchette prudente et mets la confiance à "basse".

Réponds UNIQUEMENT par un objet JSON, sans texte autour :
{{"prix_propose": 0, "fourchette": [0, 0], "prix_neuf_indicatif": null,
 "comparables": [{{"titre": "", "prix": 0, "site": "", "url": "", "etat": ""}}],
 "justification": "2 ou 3 phrases", "confiance": "haute|moyenne|basse",
 "conseil_vente": "une phrase (vente à l'unité ou en lot, canal le plus adapté)"}}
Prix en euros, nombres entiers."""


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


def estimer(job, num):
    fiche = json.loads((JOBS / job / "identification" / f"{num:03d}.json").read_text())
    travail = JOBS / job / "identification" / f"{num:03d}"
    photo = travail / "01.jpg"
    utile = {k: v for k, v in fiche.items() if not k.startswith("_") and k not in ("releves", "sources")}
    consigne = CONSIGNE.format(fiche=json.dumps(utile, ensure_ascii=False, indent=1), photo=photo)
    r = subprocess.run(["claude", "-p", consigne, "--output-format", "json", "--max-turns", "30",
                        "--allowedTools", "Read,WebSearch,WebFetch", "--disallowedTools", "Bash,Write,Edit"],
                       cwd=travail, capture_output=True, text=True, timeout=900, stdin=subprocess.DEVNULL)
    res = reponse(r)
    res["_objet"] = num
    sortie = JOBS / job / "prix"
    sortie.mkdir(exist_ok=True)
    (sortie / f"{num:03d}.json").write_text(json.dumps(res, indent=1, ensure_ascii=False))
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    ap.add_argument("--objets", help="numéros séparés par des virgules (défaut : tous les objets du lot)")
    a = ap.parse_args()
    etat, cle = lire_etat(a.job), cle_airtable()
    fiches = {o["num"]: f for f in lire_fiches(a.job) if (o := objet_de(f, etat))}
    nums = sorted(o["num"] for o in etat["objets"])
    if a.objets:
        nums = [n for n in nums if n in {int(x) for x in a.objets.split(",")}]
    for n in nums:
        try:
            res = estimer(a.job, n)
            if n in fiches and fiches[n]["estime"] is None:
                champs = {CHAMPS["estime"]: res["prix_propose"], ESTIMATION: texte_estimation(res)}
                appeler(cle, f"{AIRTABLE}/{BASE}/{TABLE}/{fiches[n]['id']}", {"fields": champs}, "PATCH")
            print(f"{n:03d} · {res.get('prix_propose')} € ({res.get('fourchette')}) · confiance {res.get('confiance')} · "
                  f"{len(res.get('comparables', []))} comparable(s)", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"{n:03d} · ÉCHEC : {e}", flush=True)


if __name__ == "__main__":
    main()
