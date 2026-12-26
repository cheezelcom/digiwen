# Architecture

## Identifiants

- **owner_id** : code court du propriétaire (ex. `SAM`)
- **Lot** : `<OWNER>-<LIEU>-<NN>` (ex. `SAM-STMARTIN-01`) ; source = `album:<id>` ou `tag:<nom>` Immich
- **SKU article** : `<LOT>-<NNN>` (ex. `SAM-STMARTIN-01-007`) — sert d'`id` Meta et de chemin web

## Étape 0 — Capture & tri (manuel)
- Une **pile Immich par objet** (couverture = vue principale ; étiquette/plaque dans la pile)
- Photos isolées = objet à une photo, ou à regrouper
- Le lot = un album ou un tag

## Étape 1 — Upload cloud (`worker`)
1. Lister les piles du lot via l'API Immich (`/search/metadata` + `/stacks`), y compris les photos de pile hors album
2. Télécharger les originaux, **supprimer EXIF/GPS**, redimensionner (1600 px max, + vignette 400 px)
3. Générer `site/` : `/<SKU-aléatoire>/` par article (pages `noindex`, URL non devinables)
4. Déployer sur `catalogue.digiwen.com` (API Hostinger `deployStaticWebsite` ou rsync/SSH)

URL d'image : `https://catalogue.digiwen.com/<lot>/<token>/<n>.jpg`

## Étape 2 — Catalogue Airtable (`worker`)
- Une fiche `Articles` par pile : SKU, lot, propriétaire, image principale, images supplémentaires, page, `Immich stack`
- Lecture des étiquettes (photos « plaque/notice ») → `Étiquette lue`, proposition de titre, marque, catégorie, description
- Statut initial `À compléter` ; **Ben** renseigne prix, état, canaux puis passe en `Prêt`
- Idempotent : une pile déjà connue (`Immich stack`) est mise à jour, jamais dupliquée

## Étape 3 — Export (`exporters/`)
- Déclenché pour les articles `Prêt` ayant le canal visé
- `facebook/` : mapping `Articles` → colonnes Meta (`Worksheet`), flux CSV/feed hébergé sur `catalogue.digiwen.com/feeds/facebook.csv`
- Autres canaux ensuite (Leboncoin, eBay, Vinted)

## Étape 4 — Communication & ads
- Posts et campagnes générés depuis les fiches publiées, **publication uniquement après validation**

## Sécurité
- Aucun secret dans le dépôt : `.env` local sur paprika (voir `.env.example`)
- Les photos de tiers sont publiées sans métadonnées de localisation

## Évolution (21/12/2026)

- **Plateforme multi-services** : Digiwen propose d'autres services (hébergement de contenu, apps, documents). Le code et le stockage sont organisés par **service** puis par **client** (`<service>/<client>/…`), pour que l'outil de capture puisse devenir un SaaS.
- **Stockage local** : disque de 465 Go sur paprika monté en `/srv/data` ; `/srv/data/digiwen/capture/<client>/jobs/<job>/{originaux,derives,public,exports}`. Seul `public/` est poussé vers Hostinger. Le dépôt IPFS (pack-mécano, doclaire) est dans `/srv/data/ipfs`.
- **Leçon du lot Sam** : on publie uniquement les photos présentes dans le lot (jamais le reste d'une pile Immich), après filtre sensible et revue humaine.
- **Import caméra** : Insta360 X5 branchée en USB sur paprika, mode « File Transfer », montage en lecture seule, copie vers la bibliothèque Insta360 d'Immich puis scan.
- **Propriétaires** : nom visible en interne ; pseudonyme uniquement dans les sorties.
- **Premier mode opératoire** : vide maison (principale, vues, dimensions, références ; groupes, OCR, fiche).

## Tri des photos candidates (M1)

Chaque photo d'un import reçoit une **destination**. La liste est **ouverte et configurable** (fichier de config, comme les modes opératoires, et ajout à la volée depuis l'écran de tri) ; exemples : ce lot · un autre chantier (ex. timbres) · perso · contenu / réseaux sociaux · écarter.
- Les RAW (.dng) sont écartés d'office (doublons du JPG du même nom).
- Les exports de l'app Insta360 (modèle `PHOTO_NORMAL`) sont signalés : un export est souvent un doublon d'un original de la carte.
- Une photo dans la corbeille Immich n'est jamais restaurée sans accord explicite.

## Légendes et relevés (22/12/2026)

- **Ben** : dans l'outil de revue (double-clic sur une photo), légende courte sur la photo principale, dimensions sur la photo de mesure (`L 120 × P 45 × H 85 cm`), case « Relevé à identifier » sur les étiquettes, plaques et références. Enregistré dans Immich (description de la photo, tag « À identifier »).
- **Automate** (relevés uniquement) : OCR → recherche en ligne de la référence → vérification contre la photo principale → légende `[auto]` dans Immich et champs de la fiche Airtable (titre proposé, marque, étiquette lue, sources). Ne remplace jamais un texte de Ben. Moteur : `claude -p` sur paprika (forfait).
- **Prix** : étape ultérieure, une fois chaque produit identifié.
- La X5 écrit le nom du fichier (`DCIM\Camera01\…`) dans la description EXIF : ignoré.

## Parcours en trois étapes (26/12/2026)

Logique voulue par Ben : (1) regrouper, (2) décrire, (3) prix et conditions, chaque étape étant revue puis validée. Les étapes 1 et 2 sont faites, avec ces règles :

- **Un seul numéro par objet**, donné au regroupement et jamais réutilisé : objet 7 = SKU `<LOT>-007`. Dans `etat.json`, `ref` est ce numéro ; `num`, égal à `ref` sauf dans SAM-STMARTIN-01, nomme les fichiers d'identification et de prix.
- **Objet par objet** : un objet validé avance sans attendre le reste du lot.
- **Corriger sur place** : un objet validé le reste ; `synchro.py` compare ce qui est enregistré (`synchro.json`) à la revue et n'envoie que les différences.
- **Photos sensibles** : signalées dès le regroupement (`analyse.json`), elles ne sortent pas sans accord explicite, et une principale sensible bloque la validation. C'est une aide : le contrôle à l'œil du brouillon reste obligatoire.
- **Airtable** reste la référence des fiches. L'outil n'y écrit que : création (« À compléter », sans prix), photo principale, pile, titre saisi dans l'outil, description validée ou corrigée dans l'outil, et « Retiré » à la demande pour une fiche sans objet.
- **Description** : une proposition attend dans `descriptions.json` et n'est écrite dans Airtable qu'à la validation. Ensuite la fiche fait foi, chaque correction y est écrite champ par champ. Deux générations en parallèle au plus ; deux échecs de suite vident la file (limite du forfait).
- **Prix facultatif** : une fiche « Prêt » sans prix sort avec « Prix sur demande ».
