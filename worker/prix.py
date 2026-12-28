"""Étape 3 : prix, conditions de vente et passage au statut « Prêt ».

Tout ce que Ben saisit ici est écrit directement dans sa fiche Airtable, qui fait foi. « Prix » n'est jamais rempli par
une estimation : seulement par une saisie, ou par un clic de Ben sur « Reprendre ». Un prix vide est permis.
"""
from analyser_lot import textes_sensibles
from apercus_airtable import appeler
from fiches_lot import AIRTABLE, BASE, CHAMPS, TABLE, cle_airtable

CONDITIONS = ("Retrait sur place", "Livraison possible", "Prix négociable", "Vendu en lot")
A_COMPLETER, PRET = "À compléter", "Prêt"


def montant(texte):
    """« 1 200,50 € » → 1200.5 ; vide → None."""
    t = "".join(str(texte if texte is not None else "").replace("€", "").replace(",", ".").split())
    if not t:
        return None
    try:
        v = round(float(t), 2)
    except ValueError:
        v = -1
    if not 0 <= v < 1_000_000:  # écarte aussi nan et inf
        raise ValueError("montant non compris : écris par exemple 120 ou 12,50")
    return int(v) if v == int(v) else v


def propre(champs):
    """Champs reçus de l'écran, prêts pour Airtable."""
    envoi = {}
    if "prix" in champs:
        envoi["prix"] = montant(champs["prix"])
    if "conditions" in champs:
        if inconnues := set(champs["conditions"]) - set(CONDITIONS):
            raise ValueError("condition inconnue : " + ", ".join(sorted(inconnues)))
        envoi["conditions"] = [c for c in CONDITIONS if c in champs["conditions"]]
    if "precisions" in champs:
        envoi["precisions"] = str(champs["precisions"] or "").strip()[:1000] or None
    return envoi


def ecrire(envois):
    """Écrit [(fiche, {champ : valeur})] dans Airtable, dix fiches par appel."""
    enregs = [{"id": f["id"], "fields": {CHAMPS[k]: v for k, v in champs.items()}} for f, champs in envois]
    for i in range(0, len(enregs), 10):
        appeler(cle_airtable(), f"{AIRTABLE}/{BASE}/{TABLE}", {"records": enregs[i:i + 10]}, "PATCH")


def modifier(fiches, ref, a, decrite=True):
    """Action de l'écran sur la fiche `ref`. Rend le nombre de fiches écrites. `decrite` : exiger une description pour « Prêt »."""
    fiche, quoi = fiches.get(ref), a.get("type")
    if not fiche:
        raise ValueError("la fiche Airtable n'est pas encore créée : attends « Enregistré »")
    if quoi == "champ":
        envois = [(fiche, propre(a.get("champs", {})))]
    elif quoi == "valider":
        if decrite and not fiche["description"]:
            raise ValueError("valide d'abord la description de cet objet")
        envois = [(fiche, {"statut": PRET})] if fiche["statut"] in (None, "", A_COMPLETER) else []
    elif quoi == "rouvrir":
        if fiche["statut"] != PRET:
            raise ValueError(f"cette fiche est « {fiche['statut']} »")
        envois = [(fiche, {"statut": A_COMPLETER})]
    elif quoi == "appliquer":  # mêmes conditions pour les autres objets pas encore prêts
        commun = {k: fiche[k] for k in ("conditions", "precisions")}
        envois = [(f, commun) for r, f in fiches.items() if r != ref and f["statut"] in (None, "", A_COMPLETER)]
    else:
        raise ValueError("action inconnue")
    ecrire(envois)
    return len(envois)


def alertes(fiche):
    return textes_sensibles(fiche["precisions"] or "")
