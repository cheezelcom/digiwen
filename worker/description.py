"""Étape 2 : proposition de description d'un objet, revue par Ben, puis enregistrée dans sa fiche Airtable.

Une proposition (générée par identifier.py ou saisie à la main) attend dans jobs/<job>/revue/descriptions.json, par
référence. Tant qu'elle n'est pas validée, Airtable n'est pas touché. Une fois validée, elle disparaît d'ici : la fiche
Airtable fait foi, et les corrections suivantes y sont écrites champ par champ.

Dans Airtable, « Description » contient le texte de l'annonce, une ligne vide, puis des lignes « Libellé : valeur » ; les
lignes inconnues (« Numero serie »…) sont conservées telles quelles.
"""
import json, re
from datetime import date

from analyser_lot import textes_sensibles
from apercus_airtable import appeler
from fiches_lot import AIRTABLE, BASE, CHAMPS, JOBS, TABLE, cle_airtable
from synchro import LIEN, ecrire_json

LIBELLES = {"modele": "Modele", "reference": "Reference", "dimensions": "Dimensions", "matiere": "Matiere", "epoque": "Epoque",
            "etat_visible": "Etat visible"}
DIRECTS = ("titre", "marque", "categorie", "etat")  # un champ Airtable chacun
EDITABLES = (*DIRECTS, "texte", *LIBELLES)
ETATS = ("used", "new", "refurbished")


def lire(job):
    f = JOBS / job / "revue" / "descriptions.json"
    return json.loads(f.read_text()) if f.exists() else {}


def noter(job, ref, entree):
    """Remplace ou retire (None) la proposition d'un objet."""
    tout = lire(job)
    tout.pop(str(ref), None)
    ecrire_json(JOBS / job / "revue" / "descriptions.json", tout | ({str(ref): entree} if entree else {}))


def decouper(description, libelles=LIBELLES):
    """Texte, caractéristiques connues et lignes à conserver."""
    cles = {v: k for k, v in libelles.items()}
    texte, _, suite = (description or "").partition("\n\n")
    if texte.partition(" : ")[0].strip() in cles:  # pas de texte : les caractéristiques commencent tout de suite
        texte, suite = "", description
    champs, reste = {"texte": texte}, []
    for ligne in suite.splitlines():
        libelle, sep, valeur = ligne.partition(" : ")
        if sep and libelle.strip() in cles:
            champs[cles[libelle.strip()]] = valeur.strip()
        else:
            reste.append(ligne)
    return champs, reste


def assembler(champs, reste=(), libelles=LIBELLES):
    texte = re.sub(r"\n\s*\n+", "\n", champs.get("texte") or "").strip()  # la première ligne vide sépare les caractéristiques
    lignes = [f"{nom} : {' '.join(champs[k].split())}" for k, nom in libelles.items() if (champs.get(k) or "").strip()]
    return "\n\n".join(x for x in (texte, "\n".join([*lignes, *reste]).strip()) if x)


def de_fiche(f):
    """Champs modifiables d'une fiche Airtable."""
    return {k: f[k] or "" for k in DIRECTS} | {k: "" for k in ("texte", *LIBELLES)} | decouper(f["description"])[0]


def de_generation(r, objet):
    """Proposition à partir du résultat de identifier.py."""
    champs = {k: str(r.get(k) or "") for k in ("titre", "marque", "categorie", *LIBELLES)} | {"texte": r.get("description") or ""}
    return {"champs": champs | {"etat": r["etat"] if r.get("etat") in ETATS else "used"}, "photos": objet["photos"],
            "confiance": r.get("confiance") or "basse", "a_confirmer": r.get("a_confirmer") or [],
            "sources": [s for s in r.get("sources") or [] if s.get("url")],
            "etiquette": "\n".join(f"Photo {x['photo']} : {x['texte_lu']}" for x in r.get("releves") or [] if x.get("texte_lu"))}


def propre(champs):
    """Champs reçus de l'écran, vérifiés."""
    champs = {k: str(v or "").strip()[:4000] for k, v in champs.items() if k in EDITABLES}
    if champs.get("etat", "used") not in ETATS:
        raise ValueError("état inconnu")
    if "titre" in champs and not champs["titre"]:
        raise ValueError("le titre ne peut pas être vide")
    return champs


def alertes(champs):
    """Informations sensibles restées dans les textes qui seront publiés."""
    return textes_sensibles(" \n".join(champs.get(k) or "" for k in ("titre", "texte", *LIBELLES)))


def notes(entree, objet, anciennes):
    """Notes générées. Celles que Ben aurait écrites à la main sont gardées à la suite."""
    lignes = [f"[auto] Description du {date.today():%d/%m} · confiance {entree['confiance']} · {len(entree['photos'])} photo(s)"]
    if entree["a_confirmer"]:
        lignes += ["À confirmer :"] + [f"- {x}" for x in entree["a_confirmer"]]
    if entree["sources"]:
        lignes += ["Sources :"] + [f"- {s['url']}" for s in entree["sources"]]
    lignes.append(f"Immich : {LIEN}{objet['principale']}")
    if anciennes and not anciennes.startswith(("[auto]", "Immich :")):
        lignes += ["", anciennes]
    return "\n".join(lignes)


def ecrire_fiche(f, champs, directs=DIRECTS, libelles=LIBELLES):
    """Écrit dans Airtable les seuls champs donnés, sans toucher au reste de la description."""
    envoi = {CHAMPS[k]: champs[k] or None for k in directs if k in champs}
    if set(champs) - set(directs):
        actuels, reste = decouper(f["description"], libelles)
        envoi[CHAMPS["description"]] = assembler(actuels | champs, reste, libelles)
    return envoi


def envoyer(f, envoi):
    appeler(cle_airtable(), f"{AIRTABLE}/{BASE}/{TABLE}/{f['id']}", {"fields": envoi}, "PATCH")


def valider(f, entree, objet):
    """Enregistre une proposition dans la fiche."""
    champs = propre(entree["champs"])
    if not champs.get("titre") or not champs.get("texte"):
        raise ValueError("il manque le titre ou la description")
    envoi = ecrire_fiche(f, {k: "" for k in EDITABLES} | {"etat": "used"} | champs)
    if entree.get("confiance"):  # proposition générée, pas saisie à la main
        envoi[CHAMPS["notes"]] = notes(entree, objet, f["notes"])
        if entree["etiquette"]:
            envoi[CHAMPS["etiquette"]] = entree["etiquette"]
    envoyer(f, envoi)
