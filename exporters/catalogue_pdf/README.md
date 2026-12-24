# exporters/catalogue_pdf

Catalogue PDF d'un lot (fiches Airtable + photos de l'album Immich). Ne publie rien.

```bash
pip install pillow reportlab
# jeton lu dans AIRTABLE_API_KEY ou .env.master ; sinon --articles <export.json>

# Brouillon interne : toutes les fiches, prix estimés signalés
python3 exporters/catalogue_pdf/exporter.py --job SAM-STMARTIN-01

# Version à diffuser : fiches « Prêt » avec un Prix, après contrôle des photos dans le brouillon
python3 exporters/catalogue_pdf/exporter.py --job SAM-STMARTIN-01 --final --photos-verifiees
```

Sortie : `jobs/<JOB>/exports/catalogue_{brouillon,final}_<date>.pdf`.
