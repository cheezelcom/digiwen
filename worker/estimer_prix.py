#!/usr/bin/env python3
"""Estimation de prix des objets d'un lot, à partir de leur fiche d'identification.

Pour chaque objet : lance `claude -p` (forfait de Ben, outils Read, WebSearch, WebFetch) avec la fiche Airtable validée,
complétée par identification/<num>.json s'il existe, et la photo principale, cherche des annonces ou ventes d'occasion comparables
(Leboncoin, eBay, Selency, Le Bon Coin Pro, sites d'enchères…) et enregistre le résultat dans
jobs/<job>/prix/<num>.json, puis dans « Prix estimé » et « Estimation prix ». Jamais dans « Prix » : c'est Ben qui le
fixe, à l'étape 3 de l'outil de revue ou dans Airtable. Rien n'est publié.

En ligne de commande, une fiche qui a déjà une estimation la garde.

Usage : python3 worker/estimer_prix.py --job SAM-STMARTIN-01 [--objets 1,2,3]
"""
import argparse, json, subprocess

from description import de_fiche
from fiches_lot import JOBS, lire_etat, lire_fiches, objet_de
from identifier import reponse
from prix import ecrire
from publier_lot import api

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


def estimer(job, objet, fiche):
    """Estime un objet et écrit le résultat dans « Prix estimé » et « Estimation prix »."""
    num, sortie = objet["num"], JOBS / job / "prix"
    travail = sortie / f"{num:03d}"
    travail.mkdir(parents=True, exist_ok=True)
    photo, lu = travail / "01.jpg", JOBS / job / "identification" / f"{num:03d}.json"
    photo.write_bytes(api(f"/assets/{objet['principale']}/thumbnail?size=preview", raw=True))
    lu = json.loads(lu.read_text()) if lu.exists() else {}
    utile = {k: v for k, v in lu.items() if not k.startswith("_") and k not in ("releves", "sources", "description")}
    utile |= {k: v for k, v in de_fiche(fiche).items() if v}  # la fiche validée par Ben l'emporte
    consigne = CONSIGNE.format(fiche=json.dumps(utile, ensure_ascii=False, indent=1), photo=photo)
    r = subprocess.run(["claude", "-p", consigne, "--output-format", "json", "--max-turns", "30",
                        "--allowedTools", "Read,WebSearch,WebFetch", "--disallowedTools", "Bash,Write,Edit"],
                       cwd=travail, capture_output=True, text=True, timeout=900, stdin=subprocess.DEVNULL)
    res = reponse(r)
    champs = {"estime": res["prix_propose"], "estimation": texte_estimation(res)}
    res["_objet"] = num
    (sortie / f"{num:03d}.json").write_text(json.dumps(res, indent=1, ensure_ascii=False))
    ecrire([(fiche, champs)])
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    ap.add_argument("--objets", help="numéros séparés par des virgules (défaut : tous les objets sans estimation)")
    a = ap.parse_args()
    etat = lire_etat(a.job)
    fiches = {o["num"]: (o, f) for f in lire_fiches(a.job) if (o := objet_de(f, etat))}
    nums = sorted(n for n, (_, f) in fiches.items() if f["estime"] is None)
    if a.objets:
        nums = [n for n in nums if n in {int(x) for x in a.objets.split(",")}]
    for n in nums:
        try:
            res = estimer(a.job, *fiches[n])
            print(f"{n:03d} · {res.get('prix_propose')} € ({res.get('fourchette')}) · confiance {res.get('confiance')} · "
                  f"{len(res.get('comparables', []))} comparable(s)", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"{n:03d} · ÉCHEC : {e}", flush=True)


if __name__ == "__main__":
    main()
