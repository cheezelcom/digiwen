# Reprise — état au 29/12/2026

Document de passation entre conversations. À lire avec `docs/architecture.md`.

## Lot SAM-STMARTIN-01 (vide maison chez Sam, Saint-Martin)

- **40 objets**, SKU `SAM-STMARTIN-01-001` à `-040`, tous « Prêt » avec un prix validé (1 814 €, 26/12).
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
- Brouillon par défaut (usage interne, prix estimés signalés). `--final` ne prend que les fiches « Prêt » (sans prix : « Prix sur demande »), et exige `--photos-verifiees` (contrôle humain des photos dans le brouillon, en attendant le filtre sensible).
- Seules les photos de l'album sortent. Le SKU contient le propriétaire et le lieu : les sorties affichent « Réf. 007 ».
- Testé avec les 39 fiches réelles et un **faux Immich** ; reste à lancer sur paprika avec les vraies photos.
- Export Facebook (flux Meta) non commencé : il exige des URL publiques de page et d'image, donc la remise en ligne de catalogue.digiwen.com. Le SKU ne doit pas y servir d'`id` tel quel.

## Modèle « véhicule » (27/12)

- `exporters/vehicule/generer.py`, mode d'emploi dans son README.
- **Dans l'outil (27/12)**, demandé par Ben : accueil > « Nouveau » > « Véhicule », puis page du véhicule (photos, 360°, zones à flouter, fiche, prix, brouillon, version finale). Testé avec de faux services seulement.
- Testé en régénérant le J7 depuis Immich dans un dossier temporaire : les 434 images sont identiques à celles de la page en ligne (`fiches/peugeot-j7/web2/`). Page essayée dans Chromium.
- Dans l'outil, en choisissant l'album du J7 dans « Nouveau », l'outil reprend `exemples/peugeot-j7.json` (ordre, floutages, plaque).
- La clé Immich n'a pas le droit `face.read` et l'OCR n'a rien rendu pour cet album, même sur les immatriculations : le repérage automatique n'aide pas, tout repose sur le contrôle à l'œil.
- À voir avec Ben : année, kilométrage, état de marche et prix du J7 ; poids de la plaque « à vérifier ».
- **28/12** : Ben a créé le J7 (`TJ7-01`, « Prêt », 1 500 €, sans texte). Il ne pouvait pas créer la version finale : « Marquer prêt » exigeait un texte et rien n'expliquait le bouton grisé. Corrigé : texte facultatif pour un véhicule, étapes restantes affichées, contrôle des floutages enregistré par brouillon. Ajoutés : rotation, photo de couverture, glisser-déposer, page d'annonce refaite.
- **Page J7 en ligne (29/12)**, validée par Ben : version finale de `TJ7-01` (`jobs/TJ7-01/public/`) à la même adresse, https://j7-qpd3r.digiwen.com/ (`noindex`). Vérifiée en ligne : couverture, 19 photos, 3 vues 360°, prix 1 500 €.
  - Méthode : ce sous-domaine est un site Hostinger à part, donc ni digiwen.com ni catalogue.digiwen.com ne sont touchés. Avec le MCP Hostinger : `hosting_deploy` (`domain` j7-qpd3r.digiwen.com, `path` le dossier `public/`, `type` static), qui remplace tout le contenu du site, puis `hosting_cache_clear`, car les noms de photos sont réutilisés d'une version à l'autre.
  - Retour arrière : même envoi avec `fiches/peugeot-j7/sauvegarde-en-ligne-20261229/` (ancienne page, identique à `web2/`).
  - Le CDN Hostinger recompresse les images et limite les grandes photos à 1600 px (2560 px dans `public/`).
  - **Nouvelle présentation en ligne (29/12, après-midi)**, validée par Ben : gabarit véhicule redessiné (`exporters/vehicule/modele.html`), mélange d'images entre deux vues 360° corrigé, vues renommées, poids « à vérifier » retirés de la plaque. Champ facultatif `orientations` : direction de départ de chaque 360°. Les images sont restées identiques à celles que Ben avait contrôlées.
  - **Signalé par Ben (29/12), corrigé, pas encore en ligne** : un visiteur déjà venu voyait d'anciennes tuiles 360° et photos mêlées aux nouvelles, car le navigateur garde les images une semaine et les noms (`v01`, `p01`…) sont réutilisés. Vider le cache Hostinger n'y change rien. Le générateur ajoute maintenant une version à l'adresse des images (`?v=…`). Reste à refaire la version finale et à l'envoyer, avec l'accord de Ben.
  - Ben ne veut **pas de contact** sur la page.
  - Page précédente : `fiches/peugeot-j7/sauvegarde-en-ligne-20261229-b/`.
  - Le clone de paprika reste sur la branche `claude/mise-en-ligne-j7` : le générateur de `main` refuse le champ `orientations` du J7. Après fusion, repasser sur `main` et redémarrer `digiwen-revue` (sinon les polices ne s'affichent pas dans l'aperçu de l'outil).
  - L'outil ne publie rien : chaque mise à jour en ligne demande l'accord de Ben.
- Pas encore fait : estimation du prix et proposition de texte par Claude pour un véhicule.

## Repères techniques

- Airtable : base `appuWEU2yLJFHtYC9`, table Articles `tblS5OMK2l98Stgv8`, lot `recFlWn57LQcSbyRl`.
- Validation des prix : interface Airtable « Digiwen — Validation » (page `pagjb2ia0nSyVn4Iu`, fiche par fiche) et vue grille « Validation des prix » (`viwuVuESs55dBHRG8`). Le champ « Aperçu » contient la photo principale des 39 objets depuis le 24/12 (`worker/apercus_airtable.py`, relançable : ignore les fiches déjà illustrées ; pour changer une photo, vider « Aperçu » puis relancer). Le champ « Commentaires » (`fldlm2EjzuLROTd1R`) est réservé à Ben : le lire avant de corriger une fiche, ne jamais l’écraser ni le reprendre dans les sorties.
- Outil de revue : http://10.0.0.1:8790/job/SAM-STMARTIN-01/ (service systemd `digiwen-revue`).
- PDF : http://10.0.0.1:8790/job/SAM-STMARTIN-01/catalogue.pdf régénère et ouvre le brouillon (lien en haut de l'outil de revue ; il faut `reportlab` pour le Python du service).
- **Outil de revue refondu (24/12)** : liste des objets à gauche (miniature, titre et réf. Airtable, recherche), glisser-déposer vers un objet ou à une place précise, ★ / ✕ / ⤢ directement sur chaque photo, barre d'actions affichée seulement avec une sélection, « Annuler » après chaque action. La principale est toujours en tête ; l'étiquette « PDF » se clique pour retirer ou remettre une photo au catalogue. Une fiche est reliée à son objet par la photo du lien Immich de ses Notes : si cette photo est écartée ou déplacée, la fiche suit la photo ; l'outil signale les fiches sans objet.
- **Étape 1 du nouveau parcours (26/12)** : accueil avec les lots et « Nouveau lot » (album ou dossier Immich), revue objet par objet ou tout le lot, « Valider » qui enregistre seul dans Immich et Airtable. Règles dans `docs/architecture.md`, fichiers dans `worker/README.md`. « Mettre à jour » n'existe plus.
- À la première ouverture de SAM-STMARTIN-01, chaque objet prend le numéro de sa fiche ; les 40 objets sont considérés comme validés. L'historique « Annuler » est alors vidé, rien n'est envoyé si la dernière mise à jour était complète.
- **Étape 2 (26/12)** : onglet « 2 · Description ». Claude propose (un objet, ou tous ceux qui restent), Ben corrige et valide, la fiche est remplie. Les 40 fiches de SAM-STMARTIN-01 comptent comme décrites et se corrigent au même endroit. Jamais testé avec le vrai `claude` lancé par le service `digiwen-revue`.
- **Prix estimés** : bouton « Estimer » de l'onglet 3, ou `worker/estimer_prix.py --job <LOT> --objets <num>`.
- Principales corrigées par Ben le 24/12 et aperçus Airtable remplacés pour 003, 009, 011 et 017 (`apercus_airtable.py --maj`).
- **Sortie alignée sur la revue (26/12)** : le PDF ne prenait que 4 photos par objet ; il prend maintenant toutes celles marquées « PDF » dans la revue (tout par défaut, sauf les relevés). Choix enregistré dans `etat.json` (`catalogue`). Le brouillon signale les photos absentes de l'album ; la version finale s'arrête s'il y en a.
- Doublons : « Plus » puis « Chercher les doublons du lot » dans l'outil de revue (`worker/doublons.py`, trois sensibilités). Il n'affiche que les objets concernés, prises presque identiques déjà sélectionnées ; Ben vérifie puis clique « Écarter la sélection ». Principales et photos légendées ou « relevé » jamais proposées. Seuils réglés sur des photos d'exemple, à ajuster sur le lot réel. Une photo écartée ne sort plus dans le PDF.
- Données : `/srv/data/digiwen/capture/digiwen/jobs/SAM-STMARTIN-01/` (`revue/etat.json`, `legendes.json`, `identification/`, `prix/`).
- Clone git sur paprika : `/workspace/projects/digiwen` (depuis le 23/12 ; ancienne copie gardée dans `digiwen.old-20261223`). On y développe, teste et pousse.
- catalogue.digiwen.com est **hors ligne** depuis l'incident CPL. Avant toute republication : publier uniquement les photos de l'album, passer un filtre de contenu sensible, et obtenir la validation explicite de Ben.

## Organisation du travail (depuis le 23/12)

- **Développement** : Claude Code sur paprika, dans le clone, lancé par `./scripts/claude.sh` (MCP Hostinger et Airtable déclarés dans `.mcp.json`).
- **Exploitation** (revue des lots, validation des fiches et des prix, décisions de publication) : un projet léger dans le chat Claude.
- Le lien entre les deux, c'est ce fichier : chacun le met à jour.
- À faire par Ben : créer un jeton Airtable (PAT, accès à la base `appuWEU2yLJFHtYC9`) et l'ajouter dans `.env.master` sous le nom `AIRTABLE_API_KEY`. Sans ce jeton, le MCP Airtable de Claude Code ne démarre pas.

## Étapes suivantes

**En cours (26/12)** : parcours en trois étapes, dessiné sur le tableau blanc https://claude.ai/artifact/Gm7pfQNG67cBVpr5UVPkJT. Ben a donné son accord pour l'étape 1 avec quatre points : numéro unique, objet par objet, correction sur place, photos sensibles repérées dès le regroupement. Elle est codée et testée avec de faux services seulement.

- À vérifier en réel sur paprika : droits de la clé Immich (`face.read`, lecture OCR, dossiers, `album.create`), qualité du regroupement et du repérage des photos sensibles. Si un contrôle est impossible, l'écran l'indique.
- Ben a trouvé l'étape 1 « pas mal » (26/12), sans dire s'il a essayé un vrai lot. **Étape 2** codée et testée avec de faux services.
- Un lot réel, BEN-SAINTJUST-01, existe dans Airtable depuis le 26/12 : l'enregistrement de l'étape 1 fonctionne donc sur paprika.
- **Étape 3** (onglet « 3 · Prix ») et **onglet « Ventes »** codés le 26/12, avec l'accord de Ben, testés avec de faux services. Règles dans `docs/architecture.md`. Champs « Conditions » et « Précisions de vente », tables « Contacts » et « Ventes » créés dans Airtable.
- À vérifier en réel : une estimation lancée par le service, et l'écriture dans « Ventes » et « Contacts » avec le jeton du service.
- À faire par Ben : régler la commission de chaque propriétaire (Ventes, puis Reversements ; 100 % pour ses propres objets).
- **PDF sans les prix (27/12)**, demandé par Ben : cases « Prix » et « Conditions et précisions » dans « Catalogue » (`--sans-prix`, `--sans-conditions`).
- Ensuite : annonces en masse, fiche individuelle. À demander à Ben : Facebook ou Leboncoin d'abord.

1. Ben valide les prix (champ Prix, puis statut « Prêt »). Fait le 24/12 : les 39 fiches sont « Prêt » avec un prix validé (1 819 €). Les 7 premiers commentaires (004, 009, 016, 021, 022, 027, 034) sont reportés dans les titres et descriptions.
2. Contrôler de nouveau les photos du brouillon (il en contient plus depuis le 26/12), puis créer la version finale depuis « Catalogue » (aucune publication sans l'accord de Ben).
3. Export Facebook, une fois décidée la remise en ligne de catalogue.digiwen.com.
4. Plus tard : spécification du mode « vide maison » (M0), filtre de contenu sensible, Immich ML sur tomato, MCP, contexte vocal.
