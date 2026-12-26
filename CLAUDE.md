# Consignes pour Claude Code

- Projet Digiwen (ex-BETA-DIGITALS), auteur : Ben. Langue : français. Réponses courtes et directes.
- Lire `docs/architecture.md` avant toute modification, et `docs/reprise.md` pour savoir où en est le travail.
- Utiliser Opus pour le code de ce dépôt.
- Jamais de secret commité ; lire les clés depuis `.env` / fichiers sous `/srv/paprika/private/`.
- Opérations Immich non destructives : jamais de suppression d'asset ; les piles et tags peuvent être créés/modifiés.
- Toute publication externe (site, marketplace, réseaux, ads) exige une validation explicite de Ben. On ne publie que
  les photos de l'album du lot, jamais le reste d'une pile, et après un filtre de contenu sensible.
- Champ Airtable « Prix » réservé à la validation de Ben ; les estimations vont dans « Prix estimé ».
- Ben ne relève les dimensions que quand c'est utile : ne pas les réclamer.
- Avant de clore une session : mettre à jour `docs/reprise.md`, committer et pousser.

## Environnement

- Clone de travail : `/workspace/projects/digiwen` sur paprika (dépôt `git@github.com:cheezelcom/digiwen.git`).
- Données (hors git) : `/srv/data/digiwen/capture/<client>/jobs/<JOB>/` — `revue/etat.json`, `revue/legendes.json`,
  `revue/sku.json`, `revue/synchro.json`, `revue/analyse.json`, `identification/`, `prix/`.
- Immich : `http://10.0.0.1:2283/api`, clé dans `/srv/paprika/private/immich/.api-key`.
- Airtable : base `appuWEU2yLJFHtYC9`, table Articles `tblS5OMK2l98Stgv8`.
- Lancer Claude Code avec les MCP du projet : `./scripts/claude.sh` (charge seulement les variables utiles depuis
  `/srv/paprika/private/secrets/.env.master`, puis lance `claude` ; voir `.mcp.json`).

## Commandes utiles

```bash
# Outil de revue (service systemd, 10.0.0.1:8790)
sudo systemctl restart digiwen-revue && journalctl -u digiwen-revue -f

# Identification d'objets (claude -p, long : lancer en service transitoire)
sudo systemd-run --unit digiwen-identif --uid=ben --working-directory=$PWD \
  python3 -u worker/identifier.py --job SAM-STMARTIN-01 --objets 12,29

# Estimation des prix
sudo systemd-run --unit digiwen-prix --uid=ben --working-directory=$PWD \
  python3 -u worker/estimer_prix.py --job SAM-STMARTIN-01 --objets 36,37
journalctl -u digiwen-prix -o cat -f

# Nouveau lot, regroupement, contrôle des photos : dans l'outil de revue (http://10.0.0.1:8790)
python3 worker/regrouper.py --help      # proposition de regroupement
python3 worker/analyser_lot.py --help   # visages, textes sensibles, doublons, flous
python3 worker/completer_fiches.py --help  # identification et estimation des fiches encore vides (claude -p)
python3 worker/candidats.py --help
```

Les jobs `claude -p` consomment le forfait de Ben : une sortie vide en série signale en général la limite d'usage
(attendre, puis relancer seulement les objets en échec).
