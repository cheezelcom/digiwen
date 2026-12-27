# worker

## publier_lot.py — étape 1
Regroupe un album Immich par pile, nettoie les photos (sans EXIF/GPS, 1600 px), génère le site statique et `data/<lot>/manifest.json`.

```
python3 worker/publier_lot.py --album <id-album> --lot SAM-STMARTIN-01 --archive
```
Déploiement (provisoire) : l'archive `build/catalogue_*.zip` est envoyée sur `catalogue.digiwen.com` via l'API Hostinger (`deployStaticWebsite`, depuis l'iMac).

À venir : création des fiches Airtable depuis le manifest (aujourd'hui faite via le connecteur), lecture des étiquettes.

## Outil de revue et ventes

| Fichier | Rôle |
|---|---|
| `revue_app.py`, `accueil.html`, `revue_app.html` | serveur et écrans des lots |
| `lots.py` | création d'un lot (album ou dossier Immich, lot et propriétaire Airtable) et préparation |
| `regrouper.py` | proposition d'objets : piles existantes, heure, ressemblance, GPS |
| `analyser_lot.py` | visages, textes sensibles, doublons, photos floues |
| `synchro.py` | enregistre chaque objet validé dans Immich (album, pile) et Airtable (fiche, photo) |
| `description.py`, `identifier.py` | étape 2 : proposition de description (Claude), puis fiche Airtable après validation |
| `prix.py` | étape 3 : prix, conditions, statut « Prêt », écrits dans la fiche |
| `estimer_prix.py` | estimation d'un prix (Claude), depuis l'écran ou en ligne de commande |
| `vehicules.py`, `vehicule.html` | véhicule comme annonce à part entière ; la page est produite par `exporters/vehicule/` |
| `ventes.py`, `ventes.html` | contacts, offres, réservations, ventes, reversements |

## apercus_airtable.py — photos dans Airtable
Ajoute la photo principale de chaque objet dans le champ « Aperçu ». Relançable : les fiches déjà illustrées sont ignorées, sauf avec `--maj`, qui remplace celles dont la principale a changé.

```
python3 worker/apercus_airtable.py --job SAM-STMARTIN-01 --essai   # sans rien envoyer
python3 worker/apercus_airtable.py --job SAM-STMARTIN-01
```
