# exporters/vehicule

Page statique d'un véhicule : visite 360° (Pannellum), photos, plaque constructeur. Album Immich en lecture seule ; ne
publie rien. Exemple complet : `exemples/peugeot-j7.json`.

D'habitude, tout se fait dans l'outil de revue (« Nouveau », puis « Véhicule ») : zones à flouter, textes, brouillon et
version finale. Les textes viennent alors de la fiche Airtable et remplacent ceux de `vehicule.json`. À la main :

```bash
# numpy et Pillow sont nécessaires ; environnement existant sur paprika :
PY=/srv/data/digiwen/capture/digiwen/fiches/.venv/bin/python

# 1. Créer jobs/<JOB>/vehicule.json depuis l'album (360° détectées), puis le compléter à la main
$PY exporters/vehicule/generer.py --job BEN-J7-01 --initialiser --album <id-album> --titre "Peugeot J7"

# 2. Brouillon, dans jobs/<JOB>/brouillon/ : contrôler chaque photo et chaque vue 360° en zoomant
$PY exporters/vehicule/generer.py --job BEN-J7-01

# 3. Version finale, dans jobs/<JOB>/public/, une fois les floutages contrôlés
$PY exporters/vehicule/generer.py --job BEN-J7-01 --final --floutages-verifies
```

La visite 360° ne s'ouvre pas par un double-clic sur `index.html` : servir le dossier, par exemple
`python3 -m http.server --bind 10.0.0.1 8791 --directory <dossier>`.
Pour un essai sans toucher aux vrais jobs : `DIGIWEN_JOBS=$(mktemp -d)`.

## vehicule.json

| Champ | Contenu |
|---|---|
| `titre`, `album` | titre visible (sans nom de propriétaire) ; identifiant de l'album Immich |
| `marque`, `modele`, `annee`, `kilometrage`, `energie`, `boite`, `etat_marche`, `controle_technique`, `carte_grise`, `dimensions`, `conditions`, `precisions`, `description`, `prix` | facultatifs, texte libre ; vides, ils n'apparaissent pas. `prix` : seulement un prix validé par Ben |
| `photo_plaque` | photo de la plaque constructeur, jamais publiée ; `null` s'il n'y en a pas |
| `plaque` | lignes recopiées de la plaque, **sans numéro de série, d'ordre ni de châssis** |
| `vues` | photos 360° dans l'ordre : nom du fichier, ou `{"photo": …, "titre": "Cabine"}` (« Vue 1 » par défaut) |
| `photos` | autres photos, dans l'ordre |
| `exclues` | photos à ne pas publier, avec la raison |
| `floutages` | par photo, zones `[gauche, haut, droite, bas]` entre 0 et 1, sur l'image redressée et tournée ; élargies de 30 % |
| `rotations` | facultatif : par photo (pas les 360°), 90, 180 ou 270 degrés dans le sens horaire |
| `orientations` | facultatif : par 360°, direction au départ, de -180 à 180 degrés (0 : centre de l'image) |
| `couverture` | facultatif : photo en tête de page, prise dans `photos` ; la première par défaut |

Les photos sont désignées par leur nom de fichier d'origine. Une zone à cheval sur le bord d'une 360° se déclare en deux.

## Garde-fous

- Seules les photos citées dans `vues` et `photos` sortent ; les autres sont signalées.
- Arrêt si un texte ressemble à une immatriculation, un numéro de série ou de châssis, un téléphone, un e-mail ou une adresse.
- Images réencodées, puis vérifiées sans métadonnées ; noms de fichiers neutres ; page `noindex`.
- La version finale copie les images du brouillon contrôlé. Elle est refusée si les photos, l'ordre, les floutages ou
  l'album ont changé depuis ; les textes et le prix peuvent changer.
- Le repérage d'Immich (visages, textes) n'est qu'une aide : le générateur ne trouve pas lui-même les zones à flouter.

## Présentation

`modele.html` : photo de couverture en pleine largeur, titre et prix, mosaïque de photos, visite 360° et plaque. Les champs
vides n'apparaissent pas. La mosaïque se remplit sans trou quel que soit le nombre de photos (à partir de 4).
Polices Barlow et Barlow Condensed incluses (`polices/`, licence OFL) : la page n'appelle aucun service extérieur.

Pannellum 2.5.6 est inclus (`pannellum/`, licence MIT dans `COPYING`).
