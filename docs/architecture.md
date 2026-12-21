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
