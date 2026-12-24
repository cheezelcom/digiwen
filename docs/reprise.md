# Reprise — état au 24/12/2026

Document de passation entre conversations. À lire avec `docs/architecture.md`.

## Lot SAM-STMARTIN-01 (vide maison chez Sam, Saint-Martin)

- **39 objets**, SKU `SAM-STMARTIN-01-001` à `-039`, statut « À compléter ».
- Correspondance objet → SKU : `jobs/SAM-STMARTIN-01/revue/sku.json` (le numéro d'objet de l'outil de revue ≠ SKU).
- Les fiches obsolètes ont été supprimées d'Airtable. Les doublons d'objets et de photos ont été passés en écart (rien n'a été supprimé dans Immich).
- Les piles Immich sont propres : une pile par objet de 2 photos ou plus, sans photo écartée ni hors du lot. La clé API a désormais `stack.delete`.
- Identification complète. Les fiches Airtable contiennent : titre, description, marque, catégorie, étiquette lue, notes (confiance, points à confirmer sans demande de mesures, sources).
- Ben ne relève les dimensions que quand c'est utile : ne pas les réclamer (règle 6 de `identifier.py`).

## Estimation des prix

- Script : `worker/estimer_prix.py`, qui lance `claude -p` avec WebSearch. Résultats dans `jobs/SAM-STMARTIN-01/prix/<num>.json`.
- **39 objets estimés** : les 10 échecs (036 à 044 et 046) ont été relancés avec succès le 23/12. Confiance basse pour 039, 042, 043, 044 et 046.
- Champs Airtable créés : **Prix estimé** (`flddHd0DhoHQjA0IP`) et **Estimation prix** (`flddsrSCQVIwj6qvM`). Ils sont **remplis** pour les 39 objets (reportés le 23/12).
- Le champ **Prix** (`fld5bLMXJ20FrNE8c`) reste réservé à Ben : il valide les prix en le remplissant.

## Sorties : catalogue PDF (24/12)

- Script : `exporters/catalogue_pdf/exporter.py` (Pillow + reportlab). Écrit dans `jobs/<JOB>/exports/`, ne publie rien.
- Brouillon par défaut (usage interne, prix estimés signalés). `--final` ne prend que les fiches « Prêt » avec un **Prix**, et exige `--photos-verifiees` (contrôle humain des photos dans le brouillon, en attendant le filtre sensible).
- Seules les photos de l'album sortent. Le SKU contient le propriétaire et le lieu : les sorties affichent « Réf. 007 ».
- Testé avec les 39 fiches réelles et un **faux Immich** ; reste à lancer sur paprika avec les vraies photos.
- Export Facebook (flux Meta) non commencé : il exige des URL publiques de page et d'image, donc la remise en ligne de catalogue.digiwen.com. Le SKU ne doit pas y servir d'`id` tel quel.

## Repères techniques

- Airtable : base `appuWEU2yLJFHtYC9`, table Articles `tblS5OMK2l98Stgv8`, lot `recFlWn57LQcSbyRl`.
- Validation des prix : interface Airtable « Digiwen — Validation » (page `pagjb2ia0nSyVn4Iu`, fiche par fiche) et vue grille « Validation des prix » (`viwuVuESs55dBHRG8`). Le champ « Aperçu » contient la photo principale des 39 objets depuis le 24/12 (`worker/apercus_airtable.py`, relançable : ignore les fiches déjà illustrées ; pour changer une photo, vider « Aperçu » puis relancer). Le champ « Commentaires » (`fldlm2EjzuLROTd1R`) est réservé à Ben : le lire avant de corriger une fiche, ne jamais l’écraser ni le reprendre dans les sorties.
- Outil de revue : http://10.0.0.1:8790/job/SAM-STMARTIN-01/ (service systemd `digiwen-revue`).
- PDF : http://10.0.0.1:8790/job/SAM-STMARTIN-01/catalogue.pdf régénère et ouvre le brouillon (lien en haut de l'outil de revue ; il faut `reportlab` pour le Python du service).
- **Principales à revoir (24/12)** : dans l'outil de revue, « ★ Principale » ne vidait pas la sélection, si bien que les choix suivants étaient perdus tout en affichant « Enregistré ». Corrigé. Ben doit vérifier les ★ du lot, puis lancer `worker/apercus_airtable.py --job SAM-STMARTIN-01 --maj` (remplace seulement les aperçus dont la principale a changé).
- **Outil de revue refondu (24/12)** : liste des objets à gauche (miniature, titre et réf. Airtable, recherche), glisser-déposer vers un objet ou à une place précise, ★ / ✕ / ⤢ directement sur chaque photo, barre d'actions affichée seulement avec une sélection, « Annuler » après chaque action. La principale est toujours en tête ; l'étiquette « PDF » marque les 4 photos du catalogue. « Appliquer dans Immich » passe à « Immich à jour » quand il n'y a rien à envoyer. Une fiche est reliée à son objet par la photo du lien Immich de ses Notes : si cette photo est écartée ou déplacée, la fiche suit la photo ; l'outil signale les fiches sans objet.
- **Nouveaux objets** : `worker/nouvelles_fiches.py --job SAM-STMARTIN-01` crée la fiche des objets de la revue qui n'en ont pas (identification, estimation, SKU suivant, photo), statut « À compléter », Prix vide. « Appliquer dans Immich » d'abord ; `--essai` pour voir la liste. Au 24/12, à lancer pour le lot de pots plastique ajouté par Ben (il sera `-040` si c'est le seul nouvel objet).
- Le 24/12 à 16 h 37, aucun « Aperçu » n'avait encore été remplacé dans Airtable : `apercus_airtable.py --maj` reste à lancer ou à vérifier.
- Doublons : bouton « Doublons » de l'outil de revue (`worker/doublons.py`, trois sensibilités). Il n'affiche que les objets concernés, prises presque identiques déjà sélectionnées ; Ben vérifie puis clique « Écarter la sélection ». Principales et photos légendées ou « relevé » jamais proposées. Seuils réglés sur des photos d'exemple, à ajuster sur le lot réel. Une photo écartée ne sort plus dans le PDF.
- Données : `/srv/data/digiwen/capture/digiwen/jobs/SAM-STMARTIN-01/` (`revue/etat.json`, `legendes.json`, `identification/`, `prix/`).
- Clone git sur paprika : `/workspace/projects/digiwen` (depuis le 23/12 ; ancienne copie gardée dans `digiwen.old-20261223`). On y développe, teste et pousse.
- catalogue.digiwen.com est **hors ligne** depuis l'incident CPL. Avant toute republication : publier uniquement les photos de l'album, passer un filtre de contenu sensible, et obtenir la validation explicite de Ben.

## Organisation du travail (depuis le 23/12)

- **Développement** : Claude Code sur paprika, dans le clone, lancé par `./scripts/claude.sh` (MCP Hostinger et Airtable déclarés dans `.mcp.json`).
- **Exploitation** (revue des lots, validation des fiches et des prix, décisions de publication) : un projet léger dans le chat Claude.
- Le lien entre les deux, c'est ce fichier : chacun le met à jour.
- À faire par Ben : créer un jeton Airtable (PAT, accès à la base `appuWEU2yLJFHtYC9`) et l'ajouter dans `.env.master` sous le nom `AIRTABLE_API_KEY`. Sans ce jeton, le MCP Airtable de Claude Code ne démarre pas.

## Étapes suivantes

1. Ben valide les prix (champ Prix, puis statut « Prêt »). Fait le 24/12 : les 39 fiches sont « Prêt » avec un prix validé (1 819 €). Les 7 premiers commentaires (004, 009, 016, 021, 022, 027, 034) sont reportés dans les titres et descriptions.
2. Lancer le brouillon du catalogue PDF sur paprika, contrôler les photos, puis produire la version finale (aucune publication sans l'accord de Ben).
3. Export Facebook, une fois décidée la remise en ligne de catalogue.digiwen.com.
4. Plus tard : spécification du mode « vide maison » (M0), filtre de contenu sensible, Immich ML sur tomato, MCP, contexte vocal.
