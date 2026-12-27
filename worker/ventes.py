"""Suivi commercial : contacts, offres, réservations, ventes et sommes dues aux propriétaires.

Tout est dans Airtable (tables « Contacts » et « Ventes ») : une ligne par offre, qui devient réservation puis vente.
« Vendu » passe la fiche de l'objet à « Vendu », ce qui la sort du catalogue ; annuler la vente la remet en vente. « Prix »
n'est jamais modifié : le montant réel est sur la vente. La commission du propriétaire est copiée sur la vente au moment
où elle est conclue ; tant qu'elle n'est pas fixée, aucune somme due n'est calculée. Usage interne : rien n'est publié.
"""
import json, threading, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date

from apercus_airtable import appeler
from fiches_lot import AIRTABLE, BASE, CHAMPS, JOBS, TABLE, cle_airtable
from lots import PROPRIETAIRE, T_PROPRIETAIRES
from prix import A_COMPLETER, PRET, montant
from synchro import PROPRIETAIRE as PROPRIETAIRE_ARTICLE
from vehicules import id_couverture

T_CONTACTS, T_VENTES = "tblsXyr8SlQWTtPgo", "tblfNTAGFtV1u8Sd9"
CONTACT = {"nom": "fldU1Ocp9WxK4fhEi", "tel": "fldyY5CR2tp4A68bL", "email": "fldXsNJDA7uD719th", "notes": "fldbr9lUl9yWx9syi"}
VENTE = {"nom": "fld9TW8EC37u3BYrT", "article": "fldo49LnC4ugLd1yT", "contact": "fldLtxWKMfHZpY83G", "etat": "fldVMIJJWpWtGm4ey",
         "montant": "fldYT8zhi9FRFV6NQ", "canal": "fld07KeDl3VlLCEGk", "date": "fldZt9RaGwqBA0lqV",
         "commission": "fldFpjXdEKobTkzU9", "reverse": "fldf9Dlr1GpGYAZfX", "notes": "fldqOVnyvrrQKL4t3"}
ARTICLE = {k: CHAMPS[k] for k in ("titre", "sku", "statut", "prix", "description")} | {"proprietaire": PROPRIETAIRE_ARTICLE}
PROPRIO = PROPRIETAIRE | {"commission": "fldRtdxIbjTRm4a6k"}
ETATS = ("Offre", "Réservé", "Vendu", "Annulé")
CANAUX = ("Direct", "Facebook", "Leboncoin", "eBay", "Vinted")
VERROU = threading.Lock()


def lister(table, champs):
    """Tous les enregistrements d'une table, limités à ces champs. Un lien vers une autre table devient un identifiant."""
    res, offset = [], None
    while True:
        params = [("returnFieldsByFieldId", "true"), ("pageSize", 100)] + [("fields[]", c) for c in champs.values()]
        params += [("offset", offset)] if offset else []
        req = urllib.request.Request(f"{AIRTABLE}/{BASE}/{table}?{urllib.parse.urlencode(params)}",
                                     headers={"Authorization": f"Bearer {cle_airtable()}"})
        with urllib.request.urlopen(req, timeout=60) as r:
            page = json.load(r)
        for e in page["records"]:
            v = {k: e["fields"].get(c) for k, c in champs.items()}
            res.append({k: (x[0] if x else None) if isinstance(x, list) else x for k, x in v.items()} | {"id": e["id"]})
        offset = page.get("offset")
        if not offset:
            return res


def principales(lots):
    """Photo principale par SKU, d'après la revue."""
    res = {}
    for lot in lots:
        f = JOBS / lot / "revue" / "etat.json"
        if f.exists():
            etat = json.loads(f.read_text())
            if etat.get("refs"):
                res |= {f"{lot}-{o['ref']:03d}": o["principale"] for o in etat["objets"] if o.get("ref")}
        elif pid := id_couverture(lot):  # véhicule
            res[f"{lot}-001"] = pid
    return res


def lire():
    tables = ((TABLE, ARTICLE), (T_VENTES, VENTE), (T_CONTACTS, CONTACT), (T_PROPRIETAIRES, PROPRIO))
    with ThreadPoolExecutor(4) as pool:
        articles, ventes, contacts, proprietaires = pool.map(lambda t: lister(*t), tables)
    for a in articles:
        a["sku"] = a["sku"] or ""
        a["job"], a["decrit"] = a["sku"].rpartition("-")[0], bool(a.pop("description"))
    photos = principales({a["job"] for a in articles if a["job"]})
    for a in articles:
        a["photo"] = photos.get(a["sku"])
    for v in ventes:
        v["du"] = du(v)
    return {"articles": sorted(articles, key=lambda a: a["sku"]), "ventes": ventes, "canaux": CANAUX, "proprietaires": proprietaires,
            "contacts": sorted(contacts, key=lambda c: (c["nom"] or "").lower())}


def du(v):
    """Somme due au propriétaire pour une vente ; None si la commission n'est pas fixée."""
    if v["etat"] != "Vendu" or v["montant"] is None or v["commission"] is None:
        return None
    return round(v["montant"] * (1 - v["commission"]), 2)


def creer(table, champs, valeurs):
    return appeler(cle_airtable(), f"{AIRTABLE}/{BASE}/{table}", {"fields": {champs[k]: v for k, v in valeurs.items()}}, "POST")["id"]


def ecrire(table, champs, envois):
    """envois : {identifiant : {champ : valeur}}, dix par appel."""
    enregs = [{"id": i, "fields": {champs[k]: v for k, v in x.items()}} for i, x in envois.items()]
    for i in range(0, len(enregs), 10):
        appeler(cle_airtable(), f"{AIRTABLE}/{BASE}/{table}", {"records": enregs[i:i + 10]}, "PATCH")


def trouver(liste, ident, quoi):
    x = next((x for x in liste if x["id"] == ident), None)
    if not x:
        raise ValueError(f"{quoi} introuvable : recharge la page")
    return x


def contact_de(tout, c):
    """Identifiant du contact donné par l'écran, créé s'il est nouveau ; None sans nom."""
    if c.get("id"):
        return trouver(tout["contacts"], c["id"], "contact")
    nom, tel = str(c.get("nom") or "").strip()[:120], str(c.get("tel") or "").strip()[:40]
    if not nom:
        return None
    connu = next((x for x in tout["contacts"] if ((x["nom"] or "").lower(), x["tel"] or "") == (nom.lower(), tel)), None)
    return connu or {"id": creer(T_CONTACTS, CONTACT, {"nom": nom, "tel": tel or None}), "nom": nom}


def noter(tout, a):
    """Crée ou modifie une offre, une réservation ou une vente."""
    avant = trouver(tout["ventes"], a["id"], "vente") if a.get("id") else None
    article = trouver(tout["articles"], avant["article"] if avant else a.get("article"), "objet")
    v = {"etat": a.get("etat"), "montant": montant(a.get("montant")), "canal": a.get("canal") or None,
         "notes": str(a.get("notes") or "").strip()[:2000] or None}
    if v["etat"] not in ETATS or v["canal"] not in (None, *CANAUX):
        raise ValueError("état ou canal inconnu")
    controler(tout, article, avant, v["etat"], v["montant"])
    if not avant and article["statut"] == "Retiré":
        raise ValueError("cet objet est « Retiré »")
    c = a.get("contact") or {}
    if v["etat"] != "Vendu" and not (c.get("id") or str(c.get("nom") or "").strip()):
        raise ValueError("indique le nom de la personne intéressée")
    contact = contact_de(tout, c)
    v |= {"contact": [contact["id"]] if contact else [], "nom": " · ".join(x for x in (article["titre"], (contact or {}).get("nom")) if x)[:250]}
    v |= suite(tout, article, avant, v["etat"])
    if avant:
        ecrire(T_VENTES, VENTE, {avant["id"]: v})
    else:
        creer(T_VENTES, VENTE, v | {"article": [article["id"]]})
    statut(article, avant, v["etat"])


def controler(tout, article, avant, etat, somme):
    if avant and avant["reverse"] and (etat != "Vendu" or somme != avant["montant"]):
        raise ValueError("cette vente a déjà été reversée au propriétaire : annule d'abord le reversement")
    if etat == "Vendu" and somme is None:
        raise ValueError("indique le montant de la vente")
    if etat in ("Réservé", "Vendu"):
        pris = next((x for x in tout["ventes"] if x["article"] == article["id"] and x["etat"] in ("Réservé", "Vendu")
                     and x["id"] != (avant or {}).get("id")), None)
        if pris:
            qui = next((c["nom"] for c in tout["contacts"] if c["id"] == pris["contact"]), None)
            raise ValueError(f"cet objet est déjà {pris['etat'].lower()}" + (f" ({qui})" if qui else "") + " : annule d'abord cette ligne")


def suite(tout, article, avant, etat):
    """Date et commission qui découlent d'un changement d'état."""
    if avant and avant["etat"] == etat:
        return {}
    p = next((p for p in tout["proprietaires"] if p["id"] == article["proprietaire"]), {})
    return {"date": date.today().isoformat(), "commission": p.get("commission") if etat == "Vendu" else None}


def statut(article, avant, etat):
    """Aligne la fiche de l'objet sur la vente."""
    if etat == "Vendu":
        nouveau = "Vendu"
    elif avant and avant["etat"] == "Vendu":
        nouveau = PRET if article["decrit"] else A_COMPLETER
    else:
        return
    if article["statut"] != nouveau:
        ecrire(TABLE, CHAMPS, {article["id"]: {"statut": nouveau}})


def changer(tout, a):
    """Change seulement l'état d'une ligne."""
    v = trouver(tout["ventes"], a.get("id"), "vente")
    article = trouver(tout["articles"], v["article"], "objet")
    if a.get("etat") not in ETATS:
        raise ValueError("état inconnu")
    controler(tout, article, v, a["etat"], v["montant"])
    ecrire(T_VENTES, VENTE, {v["id"]: {"etat": a["etat"]} | suite(tout, article, v, a["etat"])})
    statut(article, v, a["etat"])


def fixer_commission(tout, a):
    """Commission d'un propriétaire. Complète ses ventes qui n'en avaient pas ; les autres gardent la leur."""
    p = trouver(tout["proprietaires"], a.get("proprietaire"), "propriétaire")
    taux = montant(a.get("valeur"))
    if taux is None or taux > 100:
        raise ValueError("la commission est un pourcentage entre 0 et 100")
    siens = {x["id"] for x in tout["articles"] if x["proprietaire"] == p["id"]}
    ecrire(T_PROPRIETAIRES, PROPRIO, {p["id"]: {"commission": taux / 100}})
    ecrire(T_VENTES, VENTE, {v["id"]: {"commission": taux / 100} for v in tout["ventes"]
                             if v["article"] in siens and v["etat"] == "Vendu" and v["commission"] is None})


def reverser(tout, a):
    """Note (ou annule) le versement au propriétaire de sa part sur des ventes. Aucun paiement n'est fait ici."""
    ventes = [trouver(tout["ventes"], i, "vente") for i in a.get("ids", [])]
    if a.get("fait") and any(v["du"] is None or v["reverse"] for v in ventes):
        raise ValueError("une de ces ventes n'est pas à reverser : recharge la page")
    ecrire(T_VENTES, VENTE, {v["id"]: {"reverse": date.today().isoformat() if a.get("fait") else None} for v in ventes})


def modifier_contact(tout, a):
    c = trouver(tout["contacts"], a.get("id"), "contact")
    champs = {k: str(v or "").strip()[:2000] or None for k, v in a.get("champs", {}).items() if k in CONTACT}
    if "nom" in champs and not champs["nom"]:
        raise ValueError("le nom ne peut pas être vide")
    ecrire(T_CONTACTS, CONTACT, {c["id"]: champs})


ACTIONS = {"noter": noter, "etat": changer, "commission": fixer_commission, "reverser": reverser, "contact": modifier_contact}


def agir(a):
    if a.get("type") not in ACTIONS:
        raise ValueError("action inconnue")
    with VERROU:  # relu juste avant d'écrire : un objet ne peut pas être vendu deux fois
        ACTIONS[a["type"]](lire(), a)
