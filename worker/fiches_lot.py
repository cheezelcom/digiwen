"""Fiches Airtable et photos Immich d'un lot, communs aux exports et à l'ajout des aperçus."""
import io, json, os, re, sys, urllib.parse, urllib.request
from pathlib import Path

from PIL import Image, ImageOps
from publier_lot import api

JOBS = Path(os.environ.get("DIGIWEN_JOBS", "/srv/data/digiwen/capture/digiwen/jobs"))
ENV_MASTER = Path(os.environ.get("DIGIWEN_ENV", "/srv/paprika/private/secrets/.env.master"))
AIRTABLE = os.environ.get("AIRTABLE_URL", "https://api.airtable.com/v0")
BASE, TABLE = "appuWEU2yLJFHtYC9", "tblS5OMK2l98Stgv8"
CHAMPS = {"titre": "fldOKjUg4gmW373au", "sku": "fldtPsfpB3ji7xx50", "statut": "fldbHKIGnk6t1vYiZ",
          "prix": "fld5bLMXJ20FrNE8c", "estime": "flddHd0DhoHQjA0IP", "description": "fldE0BepkU4yIATzb",
          "notes": "fldh0n5SfgE3LvvZL", "apercu": "fld1pSlepWHteS4tS", "marque": "fldfXBlydiTuD2wNT",
          "categorie": "fldS6xmjBNsdeFoo3", "etat": "fldtAzRszxoH5lWkR", "etiquette": "fldfxkb3P9Bogx2Rr",
          "estimation": "flddsrSCQVIwj6qvM", "conditions": "fldg66nHmw6NpKGJu", "precisions": "fldLjuWdtc0gbHDTl"}


def cle_airtable():
    cle = os.environ.get("AIRTABLE_API_KEY")
    if not cle and ENV_MASTER.exists():
        m = re.findall(r"^AIRTABLE_API_KEY=(.*)$", ENV_MASTER.read_text(), re.M)
        cle = m[-1].strip().strip("\"'") if m else None
    if not cle:
        sys.exit(f"AIRTABLE_API_KEY absent de l'environnement et de {ENV_MASTER}.")
    return cle


def fiche(enreg):
    champs = enreg.get("cellValuesByFieldId") or enreg["fields"]
    f = {k: champs.get(v) for k, v in CHAMPS.items()}
    for k in ("statut", "etat"):
        if isinstance(f[k], dict):
            f[k] = f[k]["name"]
    f["conditions"] = [c["name"] if isinstance(c, dict) else c for c in f["conditions"] or []]
    return f | {"id": enreg["id"]}


def lire_fiches(lot, export=None):
    """Fiches du lot triées par SKU, depuis l'API ou un export JSON du connecteur (list_records_for_table)."""
    if export:
        enregs = json.loads(Path(export).read_text())["records"]
    else:
        cle, enregs, offset = cle_airtable(), [], None
        while True:
            params = {"returnFieldsByFieldId": "true", "pageSize": 100, "filterByFormula": f"FIND('{lot}-', {{SKU}}) = 1"}
            if offset:
                params["offset"] = offset
            req = urllib.request.Request(f"{AIRTABLE}/{BASE}/{TABLE}?{urllib.parse.urlencode(params)}",
                                         headers={"Authorization": f"Bearer {cle}"})
            with urllib.request.urlopen(req, timeout=60) as r:
                res = json.load(r)
            enregs += res["records"]
            offset = res.get("offset")
            if not offset:
                break
    fiches = [fiche(e) for e in enregs]
    return sorted((f for f in fiches if (f["sku"] or "").startswith(lot + "-")), key=lambda f: f["sku"])


def lire_etat(job):
    revue = JOBS / job / "revue"
    etat = json.loads((revue / "etat.json").read_text())
    if (revue / "legendes.json").exists():
        etat["releves"] = [p for p, v in json.loads((revue / "legendes.json").read_text()).items() if v.get("r")]
    if (revue / "analyse.json").exists():
        etat["sensibles"] = [p for p, v in json.loads((revue / "analyse.json").read_text())["photos"].items() if v.get("sens")]
    return etat


def numero(fiche):
    """Numéro de l'objet, tiré du SKU : SAM-STMARTIN-01-007 → 7."""
    return int(fiche["sku"].rsplit("-", 1)[1])


def photo_liee(fiche):
    m = re.search(r"/photos/([0-9a-f-]{36})", fiche["notes"] or "")
    return m.group(1) if m else None


def objet_de(fiche, etat):
    """Objet de la revue décrit par cette fiche : même numéro ou, pour un lot pas encore ouvert dans l'outil depuis la
    numérotation unique, celui qui contient la photo liée dans les notes."""
    if etat.get("refs"):
        return next((o for o in etat["objets"] if o["ref"] == numero(fiche)), None)
    pid = photo_liee(fiche)
    return next((o for o in etat["objets"] if pid in o["photos"]), None)


def au_catalogue(pid, etat):
    """Choix fait dans la revue ; par défaut tout sort, sauf les relevés (étiquettes, plaques) et les photos sensibles."""
    return etat.get("catalogue", {}).get(pid, pid not in etat.get("releves", []) and pid not in etat.get("sensibles", []))


def principale_a_confirmer(objet, etat):
    """Vrai si la principale est une photo sensible que Ben n'a pas explicitement gardée."""
    p = objet["principale"]
    return p in etat.get("sensibles", []) and not etat.get("catalogue", {}).get(p)


def photos_objet(fiche, etat, album=None):
    """Photos de l'objet à sortir : principale en tête, puis celles gardées au catalogue, dans l'ordre de la revue.

    Limitées à l'album du lot s'il est donné. Une principale sensible non confirmée ne sort pas."""
    objet = objet_de(fiche, etat)
    if not objet:
        return []
    ids = [] if principale_a_confirmer(objet, etat) else [objet["principale"]]
    ids += [p for p in objet["photos"] if p != objet["principale"] and au_catalogue(p, etat)]
    return [p for p in ids if album is None or p in album]


def photo_propre(pid):
    """Aperçu Immich (1440 px) redressé, dans une image neuve : aucune métadonnée reprise."""
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(api(f"/assets/{pid}/thumbnail?size=preview", raw=True)))).convert("RGB")
    propre = Image.new("RGB", img.size)
    propre.paste(img)
    return propre
