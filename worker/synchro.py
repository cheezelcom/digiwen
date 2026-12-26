"""Enregistrement automatique des objets validés dans Immich et Airtable, un par un.

Pour chaque objet validé dont les photos, la principale ou le titre ont changé : photos ajoutées à l'album du lot, une pile
par objet (principale en tête), puis fiche Airtable créée (statut « À compléter », sans prix) ou mise à jour (photo
principale, et titre s'il a été saisi dans l'outil). Le numéro de l'objet est celui de sa référence : objet 7 → <LOT>-007.
Aucune photo ni fiche n'est supprimée ; seules des piles dont tous les membres sont dans le lot sont refaites.

Ce qui est déjà enregistré est noté dans jobs/<job>/revue/synchro.json, par référence.
"""
import io, json, urllib.error, urllib.request

from apercus_airtable import appeler, envoyer
from fiches_lot import AIRTABLE, BASE, CHAMPS, JOBS, TABLE, cle_airtable, lire_fiches, numero, photo_propre, principale_a_confirmer
from publier_lot import api

LIEN = "https://photos.paprika.lan/photos/"
LOT, PROPRIETAIRE, PILE = "fldKVpHRuDrmWBM3V", "fldjClRkF6MlPHT42", "fld6BYuIM30x4SeAu"


def ecrire_json(fichier, contenu):
    tmp = fichier.with_suffix(".tmp")
    tmp.write_text(json.dumps(contenu, ensure_ascii=False))
    tmp.replace(fichier)


def lire(job):
    f = JOBS / job / "revue" / "synchro.json"
    return json.loads(f.read_text()) if f.exists() else {}


def noter(job, ref, entree):
    ecrire_json(JOBS / job / "revue" / "synchro.json", lire(job) | {str(ref): entree})


def photos(objet):
    """Principale, puis les autres : l'ordre des autres ne change rien à la pile."""
    return [objet["principale"], *sorted(p for p in objet["photos"] if p != objet["principale"])]


def a_jour(objet, entree):
    return bool(entree) and entree.get("photos") == photos(objet) and entree.get("apercu") == objet["principale"] and (
        objet.get("titre_n", 0) == entree.get("titre_n", 0))


def a_enregistrer(etat, fait):
    """Objets validés à envoyer. Une principale sensible attend la confirmation de Ben."""
    if not etat.get("refs"):
        return []
    return [o for o in etat["objets"] if o.get("valide") and not a_jour(o, fait.get(str(o["ref"])))
            and not principale_a_confirmer(o, etat)]


def ranger_immich(etat, objet):
    """Album et pile. Rend l'identifiant de la pile, ou celui de la photo seule."""
    ids = photos(objet)
    api(f"/albums/{etat['album']}/assets", {"ids": ids}, methode="PUT")
    touchees = [s for s in api("/stacks") if {a["id"] for a in s["assets"]} & set(ids)]
    for s in touchees:
        membres = {a["id"] for a in s["assets"]}
        if s["primaryAssetId"] == ids[0] and membres == set(ids):
            return s["id"]
        if membres <= set(etat["infos"]):  # sinon Immich fusionnerait l'ancienne pile entière dans la nouvelle
            api(f"/stacks/{s['id']}", methode="DELETE")
    return api("/stacks", {"assetIds": ids}, methode="POST")["id"] if len(ids) > 1 else f"asset:{ids[0]}"


def liens_du_lot(cle, job):
    """Lot et propriétaire Airtable : notés à la création du lot, sinon repris d'une fiche existante."""
    f = JOBS / job / "lot.json"
    if f.exists():
        lot = json.loads(f.read_text())
        return {LOT: [lot["lot"]], PROPRIETAIRE: [lot["proprietaire"]]}
    fiches = lire_fiches(job)
    if not fiches:
        raise RuntimeError("lot et propriétaire Airtable inconnus")
    req = urllib.request.Request(f"{AIRTABLE}/{BASE}/{TABLE}/{fiches[0]['id']}?returnFieldsByFieldId=true",
                                 headers={"Authorization": f"Bearer {cle}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        champs = json.load(r)["fields"]
    return {k: champs[k] for k in (LOT, PROPRIETAIRE) if champs.get(k)}


def enregistrer(job, etat, objet, entree):
    """Envoie un objet ; rend ce qui est enregistré, à noter dans synchro.json. `entree` : ce qui l'était déjà."""
    cle, ref, entree = cle_airtable(), objet["ref"], dict(entree or {})
    pile = ranger_immich(etat, objet)
    if not entree.get("id"):  # une fiche a pu être créée sans être notée : on cherche avant d'en créer une
        entree["id"] = next((f["id"] for f in lire_fiches(job) if numero(f) == ref), None)
    champs = {PILE: pile}
    if objet.get("titre") and objet["titre_n"] != entree.get("titre_n"):  # sinon un titre corrigé dans Airtable est gardé
        champs[CHAMPS["titre"]] = objet["titre"]
    existe = bool(entree["id"])
    if existe:
        appeler(cle, f"{AIRTABLE}/{BASE}/{TABLE}/{entree['id']}", {"fields": champs}, "PATCH")
    else:
        champs = {CHAMPS["titre"]: f"Objet {ref:03d}", CHAMPS["sku"]: f"{job}-{ref:03d}", CHAMPS["statut"]: "À compléter",
                  CHAMPS["notes"]: f"Immich : {LIEN}{objet['principale']}"} | champs | liens_du_lot(cle, job)
        entree["id"] = appeler(cle, f"{AIRTABLE}/{BASE}/{TABLE}", {"fields": champs}, "POST")["id"]
    noter(job, ref, entree)  # la fiche existe : même si la suite échoue, elle ne sera pas créée deux fois
    if entree.get("apercu") != objet["principale"]:
        tampon = io.BytesIO()
        photo_propre(objet["principale"]).save(tampon, "JPEG", quality=85)
        envoyer(cle, entree["id"], f"{ref:03d}.jpg", tampon.getvalue(), existe)
    entree |= {"photos": photos(objet), "apercu": objet["principale"], "titre_n": objet.get("titre_n", 0)}
    noter(job, ref, entree)
    return entree


def retirer_fiche(job, ref):
    """Passe en « Retiré » la fiche d'un objet qui n'existe plus dans la revue (fusionné ou écarté)."""
    fiche = next((f for f in lire_fiches(job) if numero(f) == ref), None)
    if fiche:
        appeler(cle_airtable(), f"{AIRTABLE}/{BASE}/{TABLE}/{fiche['id']}", {"fields": {CHAMPS["statut"]: "Retiré"}}, "PATCH")


def message(e):
    """Erreur lisible, avec le détail donné par le service s'il y en a un."""
    if isinstance(e, urllib.error.HTTPError):
        service = "Airtable" if "airtable" in (e.url or "") else "Immich"
        return f"{service} a refusé ({e.code}) : {e.read()[:200].decode(errors='replace')}"
    if isinstance(e, urllib.error.URLError):
        return f"service injoignable ({e.reason})"
    return str(e) or type(e).__name__
