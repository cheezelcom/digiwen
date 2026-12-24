# worker

## publier_lot.py — étape 1
Regroupe un album Immich par pile, nettoie les photos (sans EXIF/GPS, 1600 px), génère le site statique et `data/<lot>/manifest.json`.

```
python3 worker/publier_lot.py --album <id-album> --lot SAM-STMARTIN-01 --archive
```
Déploiement (provisoire) : l'archive `build/catalogue_*.zip` est envoyée sur `catalogue.digiwen.com` via l'API Hostinger (`deployStaticWebsite`, depuis l'iMac).

À venir : création des fiches Airtable depuis le manifest (aujourd'hui faite via le connecteur), lecture des étiquettes.

## apercus_airtable.py — photos dans Airtable
Ajoute la photo principale de chaque objet dans le champ « Aperçu ». Relançable : les fiches déjà illustrées sont ignorées, sauf avec `--maj`, qui remplace celles dont la principale a changé.

```
python3 worker/apercus_airtable.py --job SAM-STMARTIN-01 --essai   # sans rien envoyer
python3 worker/apercus_airtable.py --job SAM-STMARTIN-01
```
