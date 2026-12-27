"""Création et préparation d'un lot depuis l'outil de revue.

Un lot part d'un album Immich, ou d'un dossier : un album au nom du lot est alors créé, car seules les photos de l'album du
lot peuvent sortir. Airtable reçoit le lot (et le propriétaire s'il est nouveau). Puis la préparation propose un
regroupement (regrouper.py), contrôle les photos (analyser_lot.py) et écrit l'état de départ de la revue.
"""
import json, re, subprocess, sys, urllib.parse, urllib.request
from pathlib import Path

import analyser_lot
import regrouper
from apercus_airtable import appeler
from fiches_lot import AIRTABLE, BASE, JOBS, cle_airtable
from publier_lot import api
from synchro import ecrire_json

T_LOTS, T_PROPRIETAIRES = "tblincS12t2y3l5py", "tblXEVXL4AeeQTgj9"
LOT = {"nom": "fldIOUa5GDNFyLj2F", "proprietaire": "fldiDqrklsRLHCeGC", "source": "fldSE2MmFUJyIugqS", "date": "fldtOFCKPHBDS5Cxx",
       "statut": "fldZZbplm6JHd9Qg0"}
PROPRIETAIRE = {"nom": "fldL5YvsCl237gr5a", "code": "fldZJ4ohvdCKnQ0rP"}
NOM_LOT = re.compile(r"[A-Z0-9]+(-[A-Z0-9]+)*-\d{2}")


def proprietaires():
    req = urllib.request.Request(f"{AIRTABLE}/{BASE}/{T_PROPRIETAIRES}?returnFieldsByFieldId=true",
                                 headers={"Authorization": f"Bearer {cle_airtable()}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        enregs = json.load(r)["records"]
    return [{"id": e["id"], "nom": e["fields"].get(PROPRIETAIRE["nom"], ""), "code": e["fields"].get(PROPRIETAIRE["code"], "")}
            for e in enregs]


def sources():
    """Albums et dossiers Immich qui peuvent faire un lot, les plus récents d'abord."""
    pris = {json.loads(f.read_text()).get("album") for nom in ("propositions", "lot", "vehicule") for f in JOBS.glob(f"*/{nom}.json")}
    albums = [{"id": a["id"], "nom": a["albumName"], "n": a["assetCount"], "date": (a.get("startDate") or "")[:10],
               "photo": a.get("albumThumbnailAssetId")} for a in api("/albums") if a["assetCount"] and a["id"] not in pris]
    try:
        dossiers = sorted(api("/view/folder/unique-paths"), reverse=True)
    except Exception:  # noqa: BLE001  (droit absent de la clé : les albums suffisent)
        dossiers = []
    return {"albums": sorted(albums, key=lambda a: a["date"], reverse=True), "dossiers": dossiers, "proprietaires": proprietaires()}


def creer(job, source, proprietaire, plus=None):
    """Enregistre le lot dans Immich et Airtable. source : {album} ou {dossier} ; proprietaire : {id} ou {nom, code}.

    `plus` complète lot.json : {type: "vehicule", titre} pour un véhicule."""
    if not NOM_LOT.fullmatch(job) or len(job) > 60:
        raise ValueError("Le nom du lot doit ressembler à SAM-STMARTIN-01 : majuscules, chiffres et tirets, avec un numéro à la fin.")
    if (JOBS / job).exists():
        raise ValueError(f"Le lot {job} existe déjà.")
    if not (proprietaire.get("id") or (proprietaire.get("nom") and re.fullmatch(r"[A-Z0-9]{2,12}", proprietaire.get("code", "")))):
        raise ValueError("Choisis un propriétaire, ou donne le nom et le code (2 à 12 majuscules ou chiffres) du nouveau.")
    cle, album = cle_airtable(), source.get("album")
    if not album:
        ids = [a["id"] for a in api("/view/folder?" + urllib.parse.urlencode({"path": source["dossier"]})) if a["type"] == "IMAGE"]
        if not ids:
            raise ValueError("Aucune photo dans ce dossier.")
        album = next((a["id"] for a in api("/albums") if a["albumName"] == job), None)  # essai précédent interrompu
        album = album or api("/albums", {"albumName": job, "assetIds": ids}, methode="POST")["id"]
    premiere = regrouper.photos_du_lot(album)
    if not premiere:
        raise ValueError("Aucune photo dans cet album.")

    def ajouter(table, champs):
        return appeler(cle, f"{AIRTABLE}/{BASE}/{table}", {"fields": champs}, "POST")["id"]

    pid = proprietaire.get("id") or ajouter(T_PROPRIETAIRES, {PROPRIETAIRE["nom"]: proprietaire["nom"], PROPRIETAIRE["code"]: proprietaire["code"]})
    lot = ajouter(T_LOTS, {LOT["nom"]: job, LOT["proprietaire"]: [pid], LOT["source"]: f"album:{album}", LOT["statut"]: "À trier",
                           LOT["date"]: regrouper.quand(premiere[0]).strftime("%Y-%m-%d")})
    (JOBS / job).mkdir(parents=True)
    ecrire_json(JOBS / job / "lot.json", {"album": album, "lot": lot, "proprietaire": pid} | (plus or {}))


def etat_initial(job):
    """État de départ de la revue : un objet par groupe proposé, numéroté dans l'ordre des prises de vue."""
    props = json.loads((JOBS / job / "propositions.json").read_text())
    objets = [{"num": i, "ref": i, "photos": [p["id"] for p in o["photos"]], "principale": o["photos"][0]["id"]}
              for i, o in enumerate(props["objets"], 1)]
    infos = {p["id"]: {"h": p["heure"], "f": p["fichier"]} for o in props["objets"] for p in o["photos"]}
    return {"job": job, "album": props["album"], "infos": infos, "objets": objets, "ensemble": [], "ecart": [], "a_trier": [],
            "historique": [], "num_max": len(objets), "refs": True}


def choisir_principales(etat, analyse):
    """Première photo de l'objet qui n'est ni sensible, ni floue, ni un doublon."""
    for o in etat["objets"]:
        bonnes = [p for p in o["photos"] if not {"sens", "flou", "double"} & analyse["photos"].get(p, {}).keys()]
        o["principale"] = (bonnes or o["photos"])[0]


def preparer(job, niveau, dire):
    """Regroupement et contrôle des photos ; l'état n'est écrit qu'à la fin. Peut être relancé après un échec."""
    album = json.loads((JOBS / job / "lot.json").read_text())["album"]
    dire("Regroupement des photos par objet…")
    r = subprocess.run([sys.executable, str(Path(__file__).with_name("regrouper.py")), "--album", album, "--job", job, "--niveau", niveau],
                       capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError((r.stderr.strip().splitlines() or ["regroupement impossible"])[-1])
    etat = etat_initial(job)
    choisir_principales(etat, analyser_lot.analyser(job, etat["objets"], dire=dire, regroupe=True))
    return etat


def nouvelles_photos(etat):
    """Photos ajoutées à l'album depuis la création du lot : versées dans « À trier »."""
    neuves = [p for p in regrouper.photos_du_lot(etat["album"]) if p["id"] not in etat["infos"]]
    etat["infos"] |= {p["id"]: regrouper.info(p) for p in neuves}
    etat["a_trier"] = etat.get("a_trier", []) + [p["id"] for p in neuves]
    return [p["id"] for p in neuves]
