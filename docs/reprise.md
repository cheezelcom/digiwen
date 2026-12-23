# Reprise — état au 23/12/2026

Document de passation entre conversations. À lire avec `docs/architecture.md`.

## Lot SAM-STMARTIN-01 (vide maison chez Sam, Saint-Martin)

- **39 objets**, SKU `SAM-STMARTIN-01-001` à `-039`, statut « À compléter ».
- Correspondance objet → SKU : `jobs/SAM-STMARTIN-01/revue/sku.json` (le numéro d'objet de l'outil de revue ≠ SKU).
- Les fiches obsolètes ont été supprimées d'Airtable. Les doublons d'objets et de photos ont été passés en écart (rien n'a été supprimé dans Immich).
- Les piles Immich sont propres : une pile par objet de 2 photos ou plus, sans photo écartée ni hors du lot. La clé API a désormais `stack.delete`.
- Identification complète. Les fiches Airtable contiennent : titre, description, marque, catégorie, étiquette lue, notes (confiance, points à confirmer sans demande de mesures, sources).
- Ben ne relève les dimensions que quand c'est utile : ne pas les réclamer (règle 6 de `identifier.py`).

## Estimation des prix (en cours)

- Script : `worker/estimer_prix.py`, qui lance `claude -p` avec WebSearch. Résultats dans `jobs/SAM-STMARTIN-01/prix/<num>.json`.
- **29 objets estimés**. **10 en échec** (objets 036 à 046), probablement à cause de la limite d'usage du forfait : sortie vide. À relancer :
  `python3 worker/estimer_prix.py --job SAM-STMARTIN-01 --objets 36,37,38,39,40,41,42,43,44,46`
- Champs Airtable créés : **Prix estimé** (`flddHd0DhoHQjA0IP`) et **Estimation prix** (`flddsrSCQVIwj6qvM`). Ils ne sont **pas encore remplis**.
- Le champ **Prix** (`fld5bLMXJ20FrNE8c`) reste réservé à Ben : il valide les prix en le remplissant.

## Repères techniques

- Airtable : base `appuWEU2yLJFHtYC9`, table Articles `tblS5OMK2l98Stgv8`, lot `recFlWn57LQcSbyRl`.
- Outil de revue : http://10.0.0.1:8790/job/SAM-STMARTIN-01/ (service systemd `digiwen-revue`).
- Données : `/srv/data/digiwen/capture/digiwen/jobs/SAM-STMARTIN-01/` (`revue/etat.json`, `legendes.json`, `identification/`, `prix/`).
- Clone git sur paprika : `/workspace/projects/digiwen` (depuis le 23/12 ; ancienne copie gardée dans `digiwen.old-20261223`). On y développe, teste et pousse.
- catalogue.digiwen.com est **hors ligne** depuis l'incident CPL. Avant toute republication : publier uniquement les photos de l'album, passer un filtre de contenu sensible, et obtenir la validation explicite de Ben.

## Organisation du travail (depuis le 23/12)

- **Développement** : Claude Code sur paprika, dans le clone, lancé par `./scripts/claude.sh` (MCP Hostinger et Airtable déclarés dans `.mcp.json`).
- **Exploitation** (revue des lots, validation des fiches et des prix, décisions de publication) : un projet léger dans le chat Claude.
- Le lien entre les deux, c'est ce fichier : chacun le met à jour.
- À faire par Ben : créer un jeton Airtable (PAT, accès à la base `appuWEU2yLJFHtYC9`) et l'ajouter dans `.env.master` sous le nom `AIRTABLE_API_KEY`. Sans ce jeton, le MCP Airtable de Claude Code ne démarre pas.

## Étapes suivantes

1. Relancer les 10 estimations, puis remplir Prix estimé et Estimation prix dans Airtable.
2. Ben valide les prix.
3. Sorties : catalogue PDF et/ou export Facebook Marketplace (aucune publication sans l'accord de Ben).
4. Plus tard : spécification du mode « vide maison » (M0), filtre de contenu sensible, Immich ML sur tomato, MCP, contexte vocal.
