#!/usr/bin/env python3
"""Page d'un véhicule : visite 360°, photos et plaque constructeur, à partir d'un album Immich. Rien n'est publié.

La description du véhicule est dans jobs/<JOB>/vehicule.json (voir README.md et exemples/peugeot-j7.json).
Seules les photos nommées dans « vues » et « photos » sortent ; les autres photos de l'album sont signalées.

1. --initialiser : crée vehicule.json depuis l'album, les 360° (type équirectangulaire) à part.
2. brouillon (défaut) : jobs/<JOB>/brouillon/, à contrôler à l'œil.
3. --final : reprend dans jobs/<JOB>/public/ les images mêmes du brouillon contrôlé. Exige --floutages-verifies, à ne
   donner qu'après avoir vérifié dans le brouillon qu'aucune immatriculation, aucun visage ni numéro de série n'est
   lisible. Refusé si les photos, leur ordre ou les floutages ont changé depuis ce brouillon.

Lecture seule côté Immich, aucun accès à Airtable. Dépendances : numpy, Pillow.

Usage : python3 exporters/vehicule/generer.py --job <JOB> [--initialiser --album <id> --titre <titre>]
                                              [--final --floutages-verifies]
"""
import argparse, hashlib, html, io, json, math, re, shutil, sys, time
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter, ImageOps

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parents[1] / "worker"))
from analyser_lot import sensible, textes_sensibles  # noqa: E402
from fiches_lot import JOBS  # noqa: E402
from publier_lot import album_assets, api  # noqa: E402

TUILE, REPLI = 512, 1024  # côté des tuiles 360° et des faces de secours, en pixels
PHOTO_PX, VIGNETTE_PX = 2560, 400
MARGE = 0.3  # agrandissement de chaque zone floutée, de chaque côté
SIGNATURE = '<meta name="generator" content="Digiwen véhicule">'
FACULTATIFS = {"marque": "Marque", "modele": "Modèle", "annee": "Année", "kilometrage": "Kilométrage", "energie": "Énergie",
               "boite": "Boîte de vitesses", "etat_marche": "État de marche", "controle_technique": "Contrôle technique",
               "carte_grise": "Carte grise", "dimensions": "Dimensions", "conditions": "Conditions", "precisions": "Précisions"}
CLES = ("annee", "kilometrage", "energie", "boite", "etat_marche")  # mis en avant sous le titre
ACCROCHE = ("prix", "description")  # sous le titre, facultatifs aussi
MISE_EN_PAGE = {"rotations": {}, "couverture": None, "orientations": {}}  # facultatifs, avec leur valeur par défaut
OBLIGATOIRES = {"titre", "album", "photo_plaque", "plaque", "vues", "photos", "exclues", "floutages"}
IMAGES = ("vues", "photos", "photo_plaque", "exclues", "floutages", "rotations")  # ce que le contrôle humain a couvert
# En plus des motifs d'analyser_lot : ancien format d'immatriculation, numéro de châssis, libellés de numéro de série.
INTERDITS = {
    "plaque d'immatriculation": r"\b\d{1,4}[ -]?[A-Z]{1,3}[ -]?(\d{2}|2[AB])\b",
    "numéro de châssis": r"\b(?=\w*\d)[A-HJ-NPR-Z0-9]{17}\b",
    "numéro de série": r"(?i)\bch[âa]ssis\b|\bVIN\b|\bimmatriculation\b"
                       r"|(\bn[°ºo]\.?|\bnum[ée]ro)\s*(d['’]\s*|de\s+|dans\s+la\s+)?(ordre|s[ée]rie)\b",
}


def lire_album(album):
    """Photos de l'album, dans l'ordre de prise de vue."""
    return [a for a in album_assets(album, exif=True) if a["type"] == "IMAGE"]


def est_360(photo):
    return (photo.get("exifInfo") or {}).get("projectionType") == "EQUIRECTANGULAR"


def nom_vue(vue):
    return vue["photo"] if isinstance(vue, dict) else vue


def verifier_description(d):
    """Arrête tout si la description est incomplète, incohérente ou contient un texte à ne pas publier."""
    erreurs = [f"champ manquant : {c}" for c in sorted(OBLIGATOIRES - d.keys())]
    erreurs += [f"champ inconnu : {c}" for c in sorted(d.keys() - OBLIGATOIRES - FACULTATIFS.keys() - set(ACCROCHE) - MISE_EN_PAGE.keys())]
    if erreurs:
        sys.exit("vehicule.json : " + " ; ".join(erreurs))
    for c, defaut in MISE_EN_PAGE.items():
        d[c] = d.get(c) or defaut
    publiees = [nom_vue(v) for v in d["vues"]] + d["photos"]
    if d["couverture"] and d["couverture"] not in d["photos"]:
        erreurs.append(f"la couverture {d['couverture']} n'est pas dans « photos »")
    vues = [nom_vue(v) for v in d["vues"]]
    erreurs += [f"rotation invalide pour {n} : {r}" for n, r in d["rotations"].items() if r not in QUARTS or n in vues]
    erreurs += [f"orientation invalide pour {n} : {o}" for n, o in d["orientations"].items()
                if n not in vues or not isinstance(o, (int, float)) or not -180 <= o <= 180]
    if not publiees:
        erreurs.append("aucune photo à publier")
    erreurs += [f"{n} cité plusieurs fois" for n in sorted({n for n in publiees if publiees.count(n) > 1})]
    exclues = set(d["exclues"]) | ({d["photo_plaque"]} if d["photo_plaque"] else set())
    erreurs += [f"{n} est à la fois publiée et exclue" for n in publiees if n in exclues]
    for n, zones in d["floutages"].items():
        if n not in publiees and n not in exclues:
            erreurs.append(f"floutage d'une photo qui n'est citée nulle part : {n}")
        for z in zones:
            if len(z) != 4 or not (0 <= z[0] < z[2] <= 1 and 0 <= z[1] < z[3] <= 1):
                erreurs.append(f"zone invalide pour {n} : {z} (attendu : gauche, haut, droite, bas, entre 0 et 1)")
    textes = [("titre", d["titre"])] + [(c, str(d.get(c) or "")) for c in (*FACULTATIFS, *ACCROCHE)]
    textes += [(f"titre de la vue {k}", v.get("titre", "")) for k, v in enumerate(d["vues"], 1) if isinstance(v, dict)]
    textes += [(f"ligne {k} de la plaque", f"{nom} : {v}") for k, (nom, v) in enumerate(d["plaque"].items(), 1)]
    for champ, t in textes:
        trouves = textes_sensibles(t) + [nom for nom, motif in INTERDITS.items() if re.search(motif, t)]
        if trouves:  # le texte lui-même n'est pas affiché : il finirait dans les journaux
            erreurs.append(f"{champ} : à retirer ({', '.join(dict.fromkeys(trouves))})")
    if erreurs:
        sys.exit("vehicule.json : " + " ; ".join(erreurs))


def resoudre(d, album):
    """{nom: photo Immich} pour toutes les photos citées. Arrête tout si une photo manque ou est mal classée."""
    par_nom = {}
    for a in album:
        par_nom.setdefault(a["originalFileName"], []).append(a)
    vues = [nom_vue(v) for v in d["vues"]]
    cites = [*vues, *d["photos"], *d["exclues"], *([d["photo_plaque"]] if d["photo_plaque"] else [])]
    erreurs, photos = [], {}
    for n in cites:
        trouvees = par_nom.get(n, [])
        if len(trouvees) != 1:
            erreurs.append(f"{n} : " + ("absente de l'album" if not trouvees else "plusieurs photos de ce nom"))
            continue
        photos[n] = trouvees[0]
        if n in vues and not est_360(trouvees[0]):
            erreurs.append(f"{n} : pas une photo 360° équirectangulaire")
        if n in d["photos"] and est_360(trouvees[0]):
            erreurs.append(f"{n} : photo 360°, à mettre dans « vues »")
    if erreurs:
        sys.exit("Album : " + " ; ".join(erreurs))
    return photos


QUARTS = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_90}  # sens horaire


def charger(photo, zones, rotation=0):
    """Original redressé et tourné, sans métadonnées, zones floutées."""
    src = ImageOps.exif_transpose(Image.open(io.BytesIO(api(f"/assets/{photo['id']}/original", raw=True)))).convert("RGB")
    if rotation:
        src = src.transpose(QUARTS[rotation])
    im = Image.new("RGB", src.size)
    im.paste(src)
    l, h = im.size
    for x0, y0, x1, y1 in zones:
        mx, my = (x1 - x0) * MARGE, (y1 - y0) * MARGE
        cadre = (max(0, int((x0 - mx) * l)), max(0, int((y0 - my) * h)),
                 min(l, int((x1 + mx) * l)), min(h, int((y1 + my) * h)))
        zone = im.crop(cadre)
        im.paste(zone.filter(ImageFilter.GaussianBlur(max(zone.size) / 6)), cadre)
    return im


def face_cube(e, face, n):
    """Face de cube de n pixels depuis une image équirectangulaire, en interpolation bilinéaire."""
    haut, large = e.shape[:2]
    t = 2 * (np.arange(n, dtype=np.float32) + .5) / n - 1
    a, b = np.meshgrid(t, t)
    u = np.ones_like(a)
    x, y, z = {"f": (a, -b, u), "r": (u, -b, -a), "b": (-a, -b, -u), "l": (-u, -b, a), "u": (a, u, b),
               "d": (a, -u, -b)}[face]
    px = (np.arctan2(x, z) / (2 * np.pi) + .5) * large - .5
    py = np.clip((.5 - np.arctan2(y, np.hypot(x, z)) / np.pi) * haut - .5, 0, haut - 1)
    x0, y0 = np.floor(px).astype(int), np.floor(py).astype(int)
    fx, fy = (px - x0)[..., None], (py - y0)[..., None]
    x0 %= large
    x1, y1 = (x0 + 1) % large, np.minimum(y0 + 1, haut - 1)
    s = (e[y0, x0] * (1 - fx) + e[y0, x1] * fx) * (1 - fy) + (e[y1, x0] * (1 - fx) + e[y1, x1] * fx) * fy
    return Image.fromarray(np.clip(s + .5, 0, 255).astype(np.uint8))


def decouper_360(im, dossier):
    """Tuiles multirésolution pour Pannellum ; rend la description de la scène."""
    cube = 8 * int(im.width / math.pi / 8)
    niveaux = max(0, math.ceil(math.log2(cube / TUILE))) + 1
    e = np.asarray(im, dtype=np.float32)
    (dossier / "fallback").mkdir(parents=True)
    for f in "fblrud":
        face = face_cube(e, f, cube)
        face.resize((REPLI, REPLI), Image.LANCZOS).save(dossier / "fallback" / f"{f}.jpg", quality=85)
        for niveau in range(1, niveaux + 1):
            cote = cube >> (niveaux - niveau)
            (dossier / str(niveau)).mkdir(exist_ok=True)
            reduite = face if cote == cube else face.resize((cote, cote), Image.LANCZOS)
            for j in range(math.ceil(cote / TUILE)):
                for i in range(math.ceil(cote / TUILE)):
                    reduite.crop((i * TUILE, j * TUILE, min((i + 1) * TUILE, cote), min((j + 1) * TUILE, cote))).save(
                        dossier / str(niveau) / f"{f}{j}_{i}.jpg", quality=92)
    return {"type": "multires", "multiRes": {"basePath": dossier.name, "path": "/%l/%s%y_%x",
            "fallbackPath": "/fallback/%s", "extension": "jpg", "tileResolution": TUILE, "maxLevel": niveaux,
            "cubeResolution": cube}}


def ecrire_page(dossier, d, scenes, brouillon):
    def tableau(titre, lignes, classe):
        corps = "".join(f"<div><dt>{html.escape(k)}</dt><dd>{html.escape(str(v))}</dd></div>" for k, v in lignes)
        return f'<div class="{classe}"><h2>{titre}</h2><dl>{corps}</dl></div>' if lignes else ""

    # les navigateurs gardent les images une semaine et les noms sont réutilisés d'une version à l'autre (p01, v01…) :
    # sans version dans l'adresse, un visiteur revenu verrait d'anciennes tuiles mêlées aux nouvelles
    version = f"?v={empreinte(dossier)[:10]}"
    titre, visite, css, js, couverture = html.escape(d["titre"]), "", "", "", ""
    if scenes:
        scenes = {s: v | {"multiRes": v["multiRes"] | {"extension": v["multiRes"]["extension"] + version}, "yaw": d["orientations"].get(nom_vue(vue), 0)} for (s, v), vue in zip(scenes.items(), d["vues"])}
        boutons = "".join(
            f'<button data-s="{s}">{html.escape(v.get("titre") if isinstance(v, dict) and v.get("titre") else f"Vue {k}")}'
            "</button>" for k, (s, v) in enumerate(zip(scenes, d["vues"]), 1))
        visite = ('<section id="visite"><div class="entete"><div><h2>Visite 360°</h2><p class="aide">Glissez pour tourner, pincez pour zoomer.</p></div>'
                  f'<nav aria-label="Vues 360°">{boutons}</nav></div><div id="v"></div></section>')
        css, js = '<link rel="stylesheet" href="pannellum.css">', '<script src="pannellum.js"></script>'
    # une grande photo prend 4 cases : leur nombre est choisi pour remplir exactement une grille de 4 (ou 2) colonnes
    n = len(d["photos"])
    grandes = n % 4 or (4 if n >= 12 else 0)
    places = {i * n // grandes for i in range(grandes)}
    photos = "".join(
        f'<a href="p{k:02d}.jpg{version}"{' class="grand"' if k - 1 in places else ""}>'
        f'<img src="{"p" if k - 1 in places else "m"}{k:02d}.jpg{version}" alt="{titre}, photo {k}" loading="lazy"></a>' for k in range(1, n + 1))
    if n:
        k = d["photos"].index(d["couverture"]) + 1 if d["couverture"] else 1
        couverture = f'<img class="couv" src="p{k:02d}.jpg{version}" alt="{titre}" data-k="{k - 1}" fetchpriority="high">'
    cles = "".join(f"<li><span>{nom}</span>{html.escape(d[c])}</li>" for c, nom in FACULTATIFS.items() if c in CLES and d.get(c))
    # les champs mis en avant sous la photo ne sont pas répétés dans le tableau
    infos = tableau("Informations", [(nom, d[c]) for c, nom in FACULTATIFS.items() if d.get(c) and c not in CLES], "infos")
    plaque = tableau("Plaque constructeur", list(d["plaque"].items()), "plaque")
    valeurs = {
        "prix": f'<p class="prix">{html.escape(d["prix"])}</p>' if d.get("prix") else "",
        "description": f'<section><p class="texte">{html.escape(d["description"])}</p></section>' if d.get("description") else "",
        "couverture": couverture, "cles": f'<ul class="cles">{cles}</ul>' if cles else "",
        "allers": "".join(f'<a href="#{i}">{nom}</a>' for i, nom, oui in (("photos", f"Voir les {n} photos" if n > 1 else "Voir la photo", n), ("visite", "Visite 360°", scenes)) if oui),
        "titre_page": titre + (" – visite 360°" if scenes else ""), "titre": titre, "css_visite": css, "js_visite": js,
        "bandeau": '<p class="b">BROUILLON – usage interne, floutages à contrôler</p>' if brouillon else "",
        "visite": visite, "fiche": f'<section class="fiche">{infos}{plaque}</section>' if infos or plaque else "",
        "photos": f'<section id="photos"><h2>Photos</h2><div class="g">{photos}</div></section>' if photos else "",
        "scenes": json.dumps(scenes)}
    page = re.sub(r"@@(\w+)@@", lambda m: valeurs[m.group(1)], (ICI / "modele.html").read_text())
    (dossier / "index.html").write_text(page)
    (dossier / "robots.txt").write_text("User-agent: *\nDisallow: /\n")
    (dossier / ".htaccess").write_text('Options -Indexes\nHeader set X-Robots-Tag "noindex, nofollow"\n')
    for f in (ICI / "polices").iterdir():
        shutil.copyfile(f, dossier / f.name)
    if scenes:
        for f in ("pannellum.js", "pannellum.css"):
            shutil.copyfile(ICI / "pannellum" / f, dossier / f)
        shutil.copyfile(ICI / "pannellum" / "COPYING", dossier / "pannellum-licence.txt")


def verifier_metadonnees(dossier):
    """Une image ne doit contenir que l'en-tête JFIF : ni EXIF, ni XMP, ni commentaire, ni profil."""
    for f in dossier.rglob("*.jpg"):
        with Image.open(f) as im:
            if im.getexif() or set(im.info) - {"jfif", "jfif_version", "jfif_unit", "jfif_density", "dpi"}:
                sys.exit(f"Métadonnées trouvées dans {f} : arrêt.")


def empreinte(dossier):
    """Résumé de toutes les images du dossier : noms et contenus."""
    h = hashlib.sha256()
    for f in sorted(dossier.rglob("*.jpg")):
        h.update(f"{f.relative_to(dossier)}\0".encode() + hashlib.sha256(f.read_bytes()).digest())
    return h.hexdigest()


def preparer(cible):
    """Dossier provisoire vide à côté de la cible. Refuse une cible qui ne vient pas de cet outil."""
    index = cible / "index.html"
    if cible.exists() and any(cible.iterdir()) and not (index.exists() and SIGNATURE in index.read_text()):
        sys.exit(f"{cible} contient autre chose qu'une page véhicule : rien n'est remplacé.")
    provisoire = cible.with_name(cible.name + ".encours")
    if provisoire.exists():
        shutil.rmtree(provisoire)
    provisoire.mkdir(parents=True)
    return provisoire


def remplacer(provisoire, cible):
    if cible.exists():
        shutil.rmtree(cible)
    provisoire.rename(cible)


def initialiser(fichier, album, titre):
    if fichier.exists():
        sys.exit(f"{fichier} existe déjà : à modifier à la main.")
    photos = lire_album(album)
    if not photos:
        sys.exit("Album vide ou introuvable.")
    d = {"titre": titre, "album": album, "annee": None, "kilometrage": None, "etat_marche": None, "prix": None,
         "photo_plaque": None, "plaque": {}, "vues": [a["originalFileName"] for a in photos if est_360(a)],
         "photos": [a["originalFileName"] for a in photos if not est_360(a)], "exclues": {}, "floutages": {}, **MISE_EN_PAGE}
    fichier.parent.mkdir(parents=True, exist_ok=True)
    fichier.write_text(json.dumps(d, indent=1, ensure_ascii=False) + "\n")
    print(f"{len(d['vues'])} vue(s) 360° et {len(d['photos'])} photo(s) · {fichier}\n"
          "À compléter : photo de la plaque, photos exclues, floutages, ordre et textes.")


def generer_brouillon(d, cible, controle):
    album = lire_album(d["album"])
    photos = resoudre(d, album)
    for a in album:
        if a["originalFileName"] not in photos:
            print(f"Non citée, ne sort pas : {a['originalFileName']}")
    provisoire, scenes, absents = preparer(cible), {}, set()
    controle.unlink(missing_ok=True)  # l'ancien contrôle ne vaut plus

    def suivante(n):
        raisons, manques = sensible(photos[n]["id"])
        absents.update(manques)
        zones = d["floutages"].get(n, [])
        print(f"{n} : {len(zones)} zone(s) floutée(s)" + (f" · À VÉRIFIER : {', '.join(raisons)}" if raisons else ""),
              flush=True)
        return charger(photos[n], zones, d["rotations"].get(n, 0))

    for k, v in enumerate(d["vues"], 1):
        scenes[f"v{k:02d}"] = decouper_360(suivante(nom_vue(v)), provisoire / f"v{k:02d}")
    for k, n in enumerate(d["photos"], 1):
        im = suivante(n)
        im.thumbnail((PHOTO_PX, PHOTO_PX))
        im.save(provisoire / f"p{k:02d}.jpg", quality=88)
        im.thumbnail((VIGNETTE_PX, VIGNETTE_PX))
        im.save(provisoire / f"m{k:02d}.jpg", quality=80)
    ecrire_page(provisoire, d, scenes, brouillon=True)
    verifier_metadonnees(provisoire)
    remplacer(provisoire, cible)
    controle.write_text(json.dumps({
        "date": time.strftime("%Y-%m-%d %H:%M"), "images": {c: d[c] for c in IMAGES}, "album": d["album"],
        "ids": {n: photos[n]["id"] for n in [*map(nom_vue, d["vues"]), *d["photos"]]}, "scenes": scenes,
        "empreinte": empreinte(cible)}, indent=1, ensure_ascii=False))
    if absents:
        print(f"Repérage automatique impossible : {', '.join(sorted(absents))}.")
    print("L'absence de « À VÉRIFIER » ne prouve rien : Immich peut n'avoir ni lu ni repéré une zone sensible.")
    print(f"Brouillon à contrôler (toutes les photos, et chaque vue 360° en zoomant) : {cible}")


def generer_final(d, brouillon, cible, controle):
    if not controle.exists() or not brouillon.exists():
        sys.exit("Version finale refusée : générer d'abord un brouillon et le contrôler.")
    c = json.loads(controle.read_text())
    if c["album"] != d["album"] or {"rotations": {}} | c["images"] != {k: d[k] for k in IMAGES}:
        sys.exit("Version finale refusée : photos ou floutages modifiés depuis le brouillon. Le refaire et le contrôler.")
    if c["empreinte"] != empreinte(brouillon):
        sys.exit("Version finale refusée : les images du brouillon ont changé. Le refaire et le contrôler.")
    if {n: p["id"] for n, p in resoudre(d, lire_album(d["album"])).items() if n in c["ids"]} != c["ids"]:
        sys.exit("Version finale refusée : l'album a changé depuis le brouillon. Le refaire et le contrôler.")
    provisoire = preparer(cible)
    for f in brouillon.rglob("*.jpg"):
        copie = provisoire / f.relative_to(brouillon)
        copie.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(f, copie)
    ecrire_page(provisoire, d, c["scenes"], brouillon=False)
    verifier_metadonnees(provisoire)
    remplacer(provisoire, cible)
    print(f"Version finale, non publiée : {cible}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    ap.add_argument("--initialiser", action="store_true", help="créer vehicule.json depuis l'album")
    ap.add_argument("--album", help="avec --initialiser : identifiant de l'album Immich")
    ap.add_argument("--titre", help="avec --initialiser : titre visible, sans nom de propriétaire")
    ap.add_argument("--final", action="store_true", help="version à diffuser, dans public/")
    ap.add_argument("--floutages-verifies", action="store_true", help="les images du brouillon ont été contrôlées à l'œil")
    a = ap.parse_args()
    if not re.fullmatch(r"[A-Z0-9]+(-[A-Z0-9]+)+", a.job):
        sys.exit("Nom de job invalide (exemple : BEN-J7-01).")
    dossier = JOBS / a.job
    fichier = dossier / "vehicule.json"
    if a.initialiser:
        if not a.album or not a.titre:
            sys.exit("--initialiser exige --album et --titre.")
        return initialiser(fichier, a.album, a.titre)
    if a.final and not a.floutages_verifies:
        sys.exit("--final exige --floutages-verifies : contrôler d'abord les images du brouillon.")
    if not fichier.exists():
        sys.exit(f"{fichier} absent : le créer avec --initialiser.")
    d = json.loads(fichier.read_text())
    verifier_description(d)
    brouillon, controle = dossier / "brouillon", dossier / "vehicule-controle.json"
    if a.final:
        generer_final(d, brouillon, dossier / "public", controle)
    else:
        generer_brouillon(d, brouillon, controle)


if __name__ == "__main__":
    main()
