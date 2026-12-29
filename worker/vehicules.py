"""Un véhicule est une annonce à part entière, à côté des lots d'objets : un album Immich, une fiche Airtable, une page.

- jobs/<JOB>/vehicule.json : les images (vues 360°, photos, ordre, exclusions, zones à flouter) et la plaque recopiée
- la fiche Airtable <JOB>-001 : titre, caractéristiques, texte, prix, conditions, statut. Elle fait foi ; ses textes sont
  recopiés dans vehicule.json à chaque génération. Les ventes s'y rattachent comme pour un objet
- la page (exporters/vehicule/generer.py) : brouillon, contrôle à l'œil des floutages, puis version finale si la fiche est
  « Prêt ». Rien n'est publié.
"""
import io, json, re, subprocess, sys, threading, time
from pathlib import Path

from PIL import Image, ImageOps

import description
from analyser_lot import textes_sensibles
from apercus_airtable import appeler, envoyer
from fiches_lot import AIRTABLE, BASE, CHAMPS, JOBS, TABLE, cle_airtable, lire_fiches
from prix import PRET
from publier_lot import album_assets, api
from synchro import LIEN, ecrire_json, liens_du_lot

GENERATEUR = Path(__file__).resolve().parents[1] / "exporters" / "vehicule" / "generer.py"
VENV = JOBS.parent / "fiches" / ".venv" / "bin" / "python"  # numpy y est installé sur paprika
LIBELLES = {"modele": "Modele", "annee": "Annee", "kilometrage": "Kilometrage", "energie": "Energie", "boite": "Boite de vitesses",
            "etat_marche": "Etat de marche", "controle_technique": "Controle technique", "carte_grise": "Carte grise",
            "dimensions": "Dimensions"}
DIRECTS = ("titre", "marque", "etat")
IMAGES = ("vues", "photos", "photo_plaque", "exclues", "floutages", "rotations")
MISE_EN_PAGE = {"rotations": {}, "couverture": None}  # absents des premiers vehicule.json
QUARTS = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_90}  # sens horaire
VERROU = threading.Lock()


def est_vehicule(job):
    f = JOBS / job / "lot.json"
    return (JOBS / job / "vehicule.json").exists() or (f.exists() and json.loads(f.read_text()).get("type") == "vehicule")


def lire_json(fichier, defaut=None):
    return json.loads(fichier.read_text()) if fichier.exists() else defaut


def lire_vehicule(job):
    d = lire_json(JOBS / job / "vehicule.json")
    return d and MISE_EN_PAGE | d


def lancer(job, *options):
    """Commande du générateur, avec un Python qui a numpy."""
    return [str(VENV if VENV.exists() else sys.executable), "-u", str(GENERATEUR), "--job", job, *options]


def initialiser(job):
    """Crée vehicule.json depuis l'album, ou reprend l'exemple préparé pour ce même album (ordre, floutages, plaque)."""
    fichier, lot = JOBS / job / "vehicule.json", lire_json(JOBS / job / "lot.json", {})
    if fichier.exists():
        return
    for f in (GENERATEUR.parent / "exemples").glob("*.json"):
        exemple = json.loads(f.read_text())
        if exemple["album"] == lot["album"]:
            return ecrire_json(fichier, exemple | {"titre": lot.get("titre") or exemple["titre"]})
    r = subprocess.run(lancer(job, "--initialiser", "--album", lot["album"], "--titre", lot.get("titre") or job),
                       capture_output=True, text=True, timeout=300)
    if r.returncode:
        raise RuntimeError((r.stderr.strip().splitlines() or ["création impossible"])[-1])


def photos_album(job, album, relire=False):
    """{nom : {id, v360}} pour les photos de l'album, gardé dans le dossier du job."""
    f = JOBS / job / "revue" / "photos.json"
    if relire or not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        ecrire_json(f, {a["originalFileName"]: {"id": a["id"], "v360": (a.get("exifInfo") or {}).get("projectionType") == "EQUIRECTANGULAR"}
                        for a in album_assets(album, exif=True) if a["type"] == "IMAGE"})
    return json.loads(f.read_text())


def fiche_de(job):
    """Fiche Airtable du véhicule, créée si elle n'existe pas encore."""
    if fiches := lire_fiches(job):
        return fiches[0]
    d = lire_vehicule(job)
    principale = photos_album(job, d["album"]).get(couverture(d), {}).get("id")
    champs = {CHAMPS["titre"]: d["titre"], CHAMPS["sku"]: f"{job}-001", CHAMPS["statut"]: "À compléter", CHAMPS["categorie"]: "Véhicule",
              CHAMPS["etat"]: "used"} | liens_du_lot(cle_airtable(), job)
    if principale:
        champs[CHAMPS["notes"]] = f"Immich : {LIEN}{principale}"
    appeler(cle_airtable(), f"{AIRTABLE}/{BASE}/{TABLE}", {"fields": champs}, "POST")
    return lire_fiches(job)[0]


def nom_vue(v):
    return v["photo"] if isinstance(v, dict) else v


def couverture(d):
    """Photo choisie par Ben, sinon la première."""
    if d["couverture"] in d["photos"]:
        return d["couverture"]
    return next(iter([*d["photos"], *map(nom_vue, d["vues"])]), None)


def id_couverture(job):
    """Photo à montrer dans l'outil ; None tant que l'album n'a pas été lu."""
    d, photos = lire_vehicule(job), lire_json(JOBS / job / "revue" / "photos.json", {})
    return photos.get(couverture(d), {}).get("id") if d else None


def champs_de(f):
    return {k: f[k] or "" for k in DIRECTS} | {k: "" for k in ("texte", *LIBELLES)} | description.decouper(f["description"], LIBELLES)[0]


def euros(v):
    return (f"{v:,.0f}" if v == int(v) else f"{v:,.2f}").replace(",", " ").replace(".", ",") + " €"


def textes(f):
    """Textes de la page, tirés de la fiche. « Prix » est celui de Ben, jamais l'estimation."""
    c = champs_de(f)
    prix = None if f["prix"] is None else euros(f["prix"]) + (" (négociable)" if "Prix négociable" in f["conditions"] else "")
    conditions = " · ".join(x for x in f["conditions"] if x != "Prix négociable")
    return {"titre": c["titre"], "marque": c["marque"] or None, "description": c["texte"] or None, "prix": prix,
            "conditions": conditions or None, "precisions": f["precisions"] or None} | {k: c[k] or None for k in LIBELLES}


def etat(job):
    with VERROU:  # deux ouvertures en même temps ne créent pas deux fiches
        initialiser(job)
        d = lire_vehicule(job)
        photos = photos_album(job, d["album"])
        f = fiche_de(job)
    dossier = JOBS / job
    controle, final = lire_json(dossier / "vehicule-controle.json"), lire_json(dossier / "revue" / "final.json")
    a_jour = bool(controle) and {"rotations": {}} | controle["images"] == {k: d[k] for k in IMAGES}
    t = textes(f)
    return {"job": job, "images": {k: d[k] for k in IMAGES}, "plaque": d["plaque"], "photos": photos, "couverture": couverture(d),
            "couverture_choisie": d["couverture"], "champs": champs_de(f), "alertes": textes_sensibles(" \n".join(str(v) for v in t.values() if v)),
            "fiche": {k: f[k] for k in ("id", "sku", "statut", "prix", "conditions", "precisions")},
            "brouillon": controle and {"date": controle["date"], "a_jour": a_jour, "verifie": a_jour and verifie(job, controle), "signalees": lire_json(dossier / "revue" / "signalees.json", {})},
            "final": final and {"date": final["date"], "a_jour": a_jour and final["textes"] == t and final["plaque"] == d["plaque"]
                                and final.get("couverture") == couverture(d)
                                and final["brouillon"] == controle["date"]}}


def verifie(job, controle):
    """Vrai si Ben a contrôlé à l'œil les images mêmes de ce brouillon."""
    return (lire_json(JOBS / job / "revue" / "verifie.json") or {}).get("empreinte") == controle["empreinte"]


def noter_verifie(job, oui):
    controle = lire_json(JOBS / job / "vehicule-controle.json")
    if oui and not controle:
        raise ValueError("crée d'abord le brouillon")
    ecrire_json(JOBS / job / "revue" / "verifie.json", {"empreinte": controle["empreinte"] if oui else None})


def modifier_images(job, a):
    """Choix, ordre et floutage des photos, et lignes de la plaque : ce qui est dans vehicule.json."""
    with VERROU:
        fichier = JOBS / job / "vehicule.json"
        d = lire_vehicule(job)
        photos = photos_album(job, d["album"])
        for k in set(a) & {"vues", "photos", "exclues", "floutages", "plaque", "photo_plaque", "rotations", "couverture"}:
            d[k] = a[k]
        vues, connues = [nom_vue(v) for v in d["vues"]], set(photos)
        cites = [*vues, *d["photos"], *d["exclues"], *([d["photo_plaque"]] if d["photo_plaque"] else [])]
        if not set(cites) | set(d["floutages"]) <= connues:
            raise ValueError("photo inconnue dans l'album : relis l'album")
        if len(set(cites)) != len(cites):
            raise ValueError("une photo est utilisée deux fois : recharge la page")
        if any(not photos[n]["v360"] for n in vues) or any(photos[n]["v360"] for n in d["photos"]):
            raise ValueError("vue 360° et photo confondues : recharge la page")
        for zones in d["floutages"].values():
            if any(len(z) != 4 or not (0 <= z[0] < z[2] <= 1 and 0 <= z[1] < z[3] <= 1) for z in zones):
                raise ValueError("zone à flouter invalide")
        d["rotations"] = {n: r for n, r in d["rotations"].items() if r}
        if any(r not in QUARTS or n not in photos or photos[n]["v360"] for n, r in d["rotations"].items()):
            raise ValueError("rotation invalide")
        if d["couverture"] not in d["photos"]:
            d["couverture"] = None
        d["floutages"] = {n: z for n, z in d["floutages"].items() if z}
        d["plaque"] = {str(k).strip()[:80]: str(v).strip()[:200] for k, v in d["plaque"].items() if str(k).strip() and str(v).strip()}
        ecrire_json(fichier, d)


def modifier_fiche(job, champs):
    """Écrit dans Airtable les seuls champs donnés."""
    champs = {k: str(v or "").strip()[:4000] for k, v in champs.items() if k in (*DIRECTS, "texte", *LIBELLES)}
    if "titre" in champs and not champs["titre"]:
        raise ValueError("le titre ne peut pas être vide")
    if champs.get("etat", "used") not in description.ETATS:
        raise ValueError("état inconnu")
    with VERROU:  # deux caractéristiques corrigées de suite sont dans le même champ Airtable
        f = fiche_de(job)
        description.envoyer(f, description.ecrire_fiche(f, champs, DIRECTS, LIBELLES))


def generer(job, final, dire):
    """Brouillon ou version finale, avec les textes actuels de la fiche. Rend le message de fin."""
    dossier = JOBS / job
    with VERROU:
        f = fiche_de(job)
        if final and f["statut"] != PRET:
            raise ValueError("la version finale demande une fiche « Prêt »")
        t = textes(f)
        d = lire_vehicule(job) | t
        ecrire_json(dossier / "vehicule.json", d)
    if final and not ((controle := lire_json(dossier / "vehicule-controle.json")) and verifie(job, controle)):
        raise ValueError("contrôle d'abord les floutages du brouillon")
    total, faites, signalees, lignes = len(d["vues"]) + len(d["photos"]), 0, {}, []
    dire("Vérification…" if final else f"Images : 0 sur {total}")
    p = subprocess.Popen(lancer(job, *(["--final", "--floutages-verifies"] if final else [])), stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True)
    for ligne in p.stdout:
        lignes.append(ligne.strip())
        if m := re.match(r"(.+) : \d+ zone\(s\) floutée\(s\)(?: · À VÉRIFIER : (.+))?$", ligne.strip()):
            faites += 1
            dire(f"Images : {faites} sur {total}")
            if m.group(2):
                signalees[m.group(1)] = m.group(2)
        elif ligne.startswith("Repérage automatique impossible"):
            signalees[""] = ligne.strip()
    if p.wait():
        raise RuntimeError((lignes or ["échec du générateur"])[-1])
    if final:
        ecrire_json(dossier / "revue" / "final.json", {"date": time.strftime("%Y-%m-%d %H:%M"), "textes": t, "plaque": d["plaque"], "couverture": couverture(d),
                                                       "brouillon": lire_json(dossier / "vehicule-controle.json")["date"]})
        return "Version finale créée, non publiée"
    ecrire_json(dossier / "revue" / "signalees.json", signalees)
    if d["photos"]:  # image du brouillon : déjà floutée, sans métadonnées
        img, tampon = Image.open(dossier / "brouillon" / f"p{d['photos'].index(couverture(d)) + 1:02d}.jpg"), io.BytesIO()
        img.thumbnail((1440, 1440))
        img.save(tampon, "JPEG", quality=85)
        if [x["size"] for x in f["apercu"] or []] != [len(tampon.getvalue())]:
            envoyer(cle_airtable(), f["id"], "001.jpg", tampon.getvalue(), bool(f["apercu"]))
    return "Brouillon prêt : contrôle chaque photo et chaque vue 360°"


def tourner(job, pid, image, demande=None):
    """Vignette ou aperçu tourné comme dans l'annonce. `demande` : rotation voulue par l'écran, pas forcément enregistrée."""
    if demande is None:
        nom = next((n for n, p in lire_json(JOBS / job / "revue" / "photos.json", {}).items() if p["id"] == pid), None)
        demande = (lire_vehicule(job) or MISE_EN_PAGE)["rotations"].get(nom, 0)
    if int(demande) not in QUARTS:
        return image
    img, tampon = Image.open(io.BytesIO(image)), io.BytesIO()
    ImageOps.exif_transpose(img).convert("RGB").transpose(QUARTS[int(demande)]).save(tampon, img.format, quality=88)
    return tampon.getvalue()


def grande(job, pid):
    """Original redressé, 4096 px au plus, pour tracer les zones à flouter. Usage interne : rien n'y est masqué."""
    f = JOBS / job / "revue" / "o" / f"{pid}.jpg"
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(api(f"/assets/{pid}/original", raw=True)))).convert("RGB")
        img.thumbnail((4096, 4096))
        tmp = f.with_suffix(".tmp")
        img.save(tmp, "JPEG", quality=85)
        tmp.replace(f)
    return f.read_bytes()


TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".txt": "text/plain", ".jpg": "image/jpeg",
         ".woff2": "font/woff2"}


def fichier_page(job, version, chemin):
    """(contenu, type) d'un fichier du brouillon ou de la version finale."""
    racine = (JOBS / job / version).resolve()
    f = (racine / (chemin or "index.html")).resolve()
    if not f.is_relative_to(racine) or f.suffix not in TYPES or not f.is_file():
        raise FileNotFoundError("page pas encore créée")
    return f.read_bytes(), TYPES[f.suffix]


def resume(job):
    """Carte du véhicule sur l'accueil."""
    d, lot = lire_vehicule(job), lire_json(JOBS / job / "lot.json", {})
    pid = id_couverture(job)
    return {"type": "vehicule", "titre": d["titre"] if d else lot.get("titre"), "pret": True, "couvertures": [pid] if pid else [],
            "vues": len(d["vues"]) if d else 0, "photos": len(d["photos"]) if d else 0,
            "page": "Version finale créée" if (JOBS / job / "public").exists() else "Brouillon créé" if (JOBS / job / "brouillon").exists() else "Annonce à préparer"}
