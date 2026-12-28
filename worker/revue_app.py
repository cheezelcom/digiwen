#!/usr/bin/env python3
"""Outil de revue des lots : regrouper les photos en objets (étape 1), les décrire (étape 2), fixer prix et
conditions (étape 3) ; revoir et valider chaque fois.

- accueil : les lots et leur avancement ; « Nouveau lot » part d'un album ou d'un dossier Immich (lots.py), propose un
  regroupement et contrôle les photos (visages, textes sensibles, doublons, flous : analyser_lot.py)
- un lot se revoit objet par objet (photos, principale, titre provisoire, puis « Valider ») ou en vue d'ensemble
- un objet validé est enregistré tout seul dans Immich et Airtable (synchro.py), et le reste : les corrections suivantes
  sont enregistrées de la même façon, sans nouvelle validation
- un seul numéro par objet, donné au regroupement et jamais réutilisé : objet 7 = fiche <LOT>-007
- un objet validé peut être décrit : Claude propose titre, état, caractéristiques et texte (identifier.py), Ben corrige et
  valide, et la fiche Airtable est remplie (description.py). Rien n'est généré sans un clic : c'est le forfait de Ben
- prix (facultatif), conditions et précisions s'écrivent directement dans la fiche ; « Prêt » la fait entrer dans la version
  finale du catalogue (prix.py). Une estimation, au clic, ne remplit que « Prix estimé » (estimer_prix.py)
- l'état est écrit à chaque action dans jobs/<job>/revue/etat.json, avec l'historique pour « Annuler »
- une photo sensible ne sort pas sans accord explicite ; une principale sensible bloque la validation
- un véhicule est une annonce à part entière, à côté des lots : photos, vues 360°, zones à flouter, fiche, prix et page
  (vehicules.py, exporters/vehicule)
- « Ventes » suit offres, réservations, ventes et sommes dues aux propriétaires, pour tous les lots (ventes.py)
- « Catalogue » : reste à faire, brouillon et version finale (exporters/catalogue_pdf). Rien n'est publié.

Service : python3 worker/revue_app.py --bind 10.0.0.1 --port 8790   (VPN uniquement)
"""
import argparse, copy, io, json, os, re, shutil, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image

import analyser_lot
import description
import doublons
import estimer_prix
import fiches_lot
import identifier
import lots
import prix
import synchro
import vehicules
import ventes
from fiches_lot import JOBS
from publier_lot import api as immich
from regrouper import NIVEAUX

VERROU, VERROU_PDF = threading.Lock(), threading.Lock()
TRAVAUX = {}  # préparation ou contrôle en cours, ou le dernier, par job
ENVOIS = {}  # enregistrement automatique : {"en_cours": bool, "erreurs": {réf. : message}}, par job
GENERATIONS, FILE = {}, []  # suivi par job puis clé (réf., ou « p » + réf. pour un prix) : {"etat": "attente" | "cours" | "erreur"}
PARALLELE = 2
ECHECS = []  # échecs de génération à la suite
EXPORT_PDF = Path(__file__).resolve().parents[1] / "exporters" / "catalogue_pdf" / "exporter.py"


def dossier(job):
    if not re.fullmatch(r"[A-Z0-9-]{3,60}", job):
        raise ValueError("job invalide")
    return JOBS / job


def numeroter(etat):
    """Donne un numéro aux nouveaux objets. Il ne change plus et n'est jamais réutilisé, même après fusion ou annulation."""
    n = max([o.get("num", 0) for o in etat["objets"]] + [etat.get("num_max", 0)])
    for o in etat["objets"]:
        if not o.get("num"):
            n += 1
            o["num"] = n
            if etat.get("refs"):
                o["ref"] = n
    etat["num_max"] = n
    return etat


def lire_etat(job):
    f = dossier(job) / "revue" / "etat.json"
    if not f.exists():
        raise ValueError("lot inconnu ou pas encore prêt")
    etat = json.loads(f.read_text())
    nettoyer(etat)
    return numeroter(etat)


def relier(job, etat, lues):
    """Une fois par lot antérieur à la numérotation unique : chaque objet prend le numéro de sa fiche Airtable.

    `num` reste le nom des fichiers d'identification et de prix ; `ref` est le numéro affiché et celui du SKU."""
    if etat.get("refs"):
        return
    n = max([etat["num_max"]] + [fiches_lot.numero(f) for f in lues])
    fait, inchange = {}, not en_attente(job)
    for f in lues:
        o = fiches_lot.objet_de(f, etat)
        if o and "ref" not in o:
            o |= {"ref": fiches_lot.numero(f), "valide": True}
            fait[str(o["ref"])] = {"id": f["id"]} | ({"photos": synchro.photos(o), "apercu": o["principale"]} if inchange else {})
    for o in etat["objets"]:
        if "ref" not in o:
            n += 1
            o["ref"] = n
    etat |= {"num_max": n, "refs": True, "historique": []}
    synchro.ecrire_json(dossier(job) / "revue" / "synchro.json", fait)
    ecrire_etat(job, etat)


def en_attente(job):
    """Lot antérieur : la revue a-t-elle changé depuis la dernière « Mise à jour » manuelle ?"""
    revue = dossier(job) / "revue"
    faits = [json.loads(f.read_text()) if (f := revue / nom).exists() else {} for nom in ("applique.json", "airtable.json")]
    return any(f.get("version") != (revue / "etat.json").stat().st_mtime_ns or f.get("erreurs") for f in faits)


def ecrire_etat(job, etat):
    f = dossier(job) / "revue" / "etat.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    synchro.ecrire_json(f, etat)


def retirer(etat, ids):
    ids = set(ids)
    for o in etat["objets"]:
        if ids.isdisjoint(o["photos"]):
            continue
        o["photos"] = [p for p in o["photos"] if p not in ids]
        if o["principale"] in ids or o["principale"] not in o["photos"]:
            o["principale"] = o["photos"][0] if o["photos"] else None
    etat["ensemble"] = [p for p in etat["ensemble"] if p not in ids]
    etat["a_trier"] = [p for p in etat.get("a_trier", []) if p not in ids]
    etat["ecart"] = [p for p in etat["ecart"] if p not in ids]


def nettoyer(etat):
    etat["objets"] = [o for o in etat["objets"] if o["photos"]]
    for o in etat["objets"]:  # la principale reste en tête : l'ordre affiché est celui du catalogue
        if o["principale"] not in o["photos"]:
            o["principale"] = o["photos"][0]
        if o["photos"][0] != o["principale"]:
            o["photos"].remove(o["principale"])
            o["photos"].insert(0, o["principale"])


def agir(etat, a, sensibles=()):
    sel = [p for p in a.get("photos", []) if p in etat["infos"]]
    t = a["type"]
    if t == "annuler":
        if etat["historique"]:
            prec = etat["historique"].pop()
            prec |= {"historique": etat["historique"], "num_max": etat["num_max"], "refs": etat.get("refs", False)}
            return prec
        return etat
    objet = next((o for o in etat["objets"] if o["num"] == a.get("num")), None)
    if t in ("valider", "titre"):
        if not objet:
            raise ValueError("cet objet n'existe plus : recharge la page")
        if t == "valider" and fiches_lot.principale_a_confirmer(objet, etat | {"sensibles": sensibles}):
            raise ValueError("la photo principale est signalée comme sensible : confirme-la ou choisis-en une autre")
    elif not sel:
        return etat
    instant = {k: copy.deepcopy(v) for k, v in etat.items() if k != "historique"}
    etat["historique"] = (etat["historique"] + [instant])[-50:]
    if t == "valider":
        objet["valide"] = True
    elif t == "titre":
        objet |= {"titre": str(a.get("titre", "")).strip()[:200], "titre_n": objet.get("titre_n", 0) + 1}
    elif t == "nouvel_objet":
        pos = min((i for i, o in enumerate(etat["objets"]) if set(o["photos"]) & set(sel)), default=len(etat["objets"]) - 1)
        retirer(etat, sel)
        etat["objets"].insert(pos + 1, {"photos": sel, "principale": sel[0]})
    elif t == "deplacer":
        cible = next((o for o in etat["objets"] if o["num"] == int(a["vers"])), None)
        if not cible:
            raise ValueError("cet objet n'existe plus : recharge la page")
        principale, avant = cible["principale"], a.get("avant")
        if avant in sel:  # déposé sur une photo déplacée : on vise la suivante qui reste en place
            suite = cible["photos"][cible["photos"].index(avant):] if avant in cible["photos"] else []
            avant = next((p for p in suite if p not in sel), None)
        retirer(etat, sel)
        i = cible["photos"].index(avant) if avant in cible["photos"] else len(cible["photos"])
        cible["photos"][i:i] = sel
        cible["principale"] = principale  # ranger ou ajouter des photos ne change pas la principale
    elif t == "fusionner":
        touches = [o for o in etat["objets"] if set(o["photos"]) & set(sel)]
        if touches:
            dest = next((o for o in touches if o.get("valide")), touches[0])  # celui qui a déjà sa fiche la garde
            for o in touches:
                if o is not dest:
                    dest["photos"] += o["photos"]
                    o["photos"] = []
    elif t == "principale":
        for o in etat["objets"]:  # une par objet : on peut en choisir plusieurs d'un coup
            choix = [p for p in sel if p in o["photos"]]
            if choix:
                o["principale"] = choix[0]
                o["photos"].remove(choix[0])
                o["photos"].insert(0, choix[0])
    elif t == "catalogue":
        etat.setdefault("catalogue", {}).update({p: bool(a.get("valeur")) for p in sel})
    elif t in ("ensemble", "ecart"):
        retirer(etat, sel)
        etat[t] += sel
    elif t == "remettre":
        retirer(etat, sel)
        etat["objets"].append({"photos": sel, "principale": sel[0]})
    nettoyer(etat)
    return numeroter(etat)


TAG_RELEVE = "À identifier"


def tag_releve_id():
    for t in immich("/tags"):
        if t["value"] == TAG_RELEVE:
            return t["id"]
    return immich("/tags", {"name": TAG_RELEVE}, methode="POST")["id"]


def fichier_legendes(job):
    return dossier(job) / "revue" / "legendes.json"


def lire_legendes(job):
    f = fichier_legendes(job)
    return json.loads(f.read_text()) if f.exists() else {}


def lire_auto(job):
    """Textes lus automatiquement (identification), par photo."""
    res = {}
    for f in sorted((dossier(job) / "identification").glob("*.json")):
        try:
            r = json.loads(f.read_text())
        except ValueError:
            continue
        for rel in r.get("releves", []):
            i = int(rel.get("photo", 0))
            if 1 <= i <= len(r.get("_photos", [])) and rel.get("texte_lu"):
                res[r["_photos"][i - 1]] = rel["texte_lu"]
    return res


def details(job):
    """Légendes de Ben (stockées par Digiwen) + textes lus automatiquement.
    Immich ne garde pas les descriptions des bibliothèques externes (sidecar non inscriptible) : Digiwen fait foi."""
    leg, auto = lire_legendes(job), lire_auto(job)
    return {pid: {"d": v.get("d", ""), "r": v.get("r", False), "a": auto.get(pid, "")} for pid, v in leg.items()} | \
           {pid: {"d": "", "r": False, "a": t} for pid, t in auto.items() if pid not in leg}


def enregistrer_photo(job, pid, legende, releve):
    leg = lire_legendes(job)
    leg[pid] = {"d": legende, "r": releve}
    f = fichier_legendes(job)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(leg, ensure_ascii=False, indent=1))
    tmp.replace(f)
    try:  # tag Immich en plus, pour retrouver les relevés depuis l'app
        tid = tag_releve_id()
        immich(f"/tags/{tid}/assets", {"ids": [pid]}, methode="PUT" if releve else "DELETE")
    except Exception:  # noqa: BLE001
        pass


def fiches(job):
    """Réf., titre et statut des fiches Airtable. Relie au passage un lot antérieur à la numérotation unique."""
    try:
        lues = fiches_lot.lire_fiches(job)
    except SystemExit as e:  # clé Airtable absente
        raise RuntimeError(str(e)) from None
    with VERROU:
        relier(job, lire_etat(job), lues)
        planifier(job)
    return [{"ref": fiches_lot.numero(f), "id": f["id"], "titre": f["titre"] or "", "statut": f["statut"] or "", "prix": f["prix"],
             "decrite": bool(f["description"]), "champs": description.de_fiche(f), "etiquette": f["etiquette"] or "",
             "estime": f["estime"], "estimation": f["estimation"] or "", "conditions": f["conditions"],
             "precisions": f["precisions"] or "", "alertes": prix.alertes(f)}
            for f in lues if f["statut"] != "Retiré"]


def avec_sensibles(job, etat):
    return etat | {"sensibles": [p for p, v in analyser_lot.lire(job)["photos"].items() if v.get("sens")]}


def planifier(job, reessayer=False):
    """Lance l'enregistrement des objets validés qui ont changé, s'il n'est pas déjà en cours. À appeler avec VERROU."""
    suivi = ENVOIS.setdefault(job, {"en_cours": False, "erreurs": {}})
    if reessayer:
        suivi["erreurs"] = {}
    if not suivi["en_cours"] and restants(job, suivi):
        suivi["en_cours"] = True
        threading.Thread(target=enregistrer, args=(job, suivi), daemon=True).start()


def restants(job, suivi, etat=None):
    """Objets à enregistrer, sauf ceux en erreur (« Réessayer » ou une nouvelle correction les relance)."""
    etat = avec_sensibles(job, etat or lire_etat(job))
    return [o for o in synchro.a_enregistrer(etat, synchro.lire(job)) if str(o["ref"]) not in suivi["erreurs"]]


def enregistrer(job, suivi):
    while True:
        time.sleep(1)  # regroupe les actions rapprochées
        with VERROU:
            try:
                etat = lire_etat(job)
                reste = restants(job, suivi, etat)
            except Exception as e:  # noqa: BLE001
                reste, suivi["erreurs"]["0"] = [], synchro.message(e)
            if not reste:
                suivi["en_cours"] = False
                return
        for o in reste:
            ref = str(o["ref"])
            try:
                synchro.enregistrer(job, etat, o, synchro.lire(job).get(ref))
            except (Exception, SystemExit) as e:  # noqa: BLE001  (SystemExit : clé Airtable absente)
                suivi["erreurs"][ref] = synchro.message(e)


def travailler(job, nom, tache):
    """Lance une tâche longue du lot, une seule à la fois ; l'écran suit son avancement."""
    if TRAVAUX.get(job, {}).get("en_cours"):
        raise ValueError("une préparation est déjà en cours pour ce lot")
    t = TRAVAUX[job] = {"en_cours": True, "nom": nom, "etape": "Démarrage…", "erreur": None}

    def executer():
        try:
            t["etape"] = tache(lambda etape: t.update(etape=etape)) or "Terminé"
        except (Exception, SystemExit) as e:  # noqa: BLE001
            t["erreur"] = synchro.message(e)
        t["en_cours"] = False
    threading.Thread(target=executer, daemon=True).start()


def preparer(job, niveau):
    if niveau not in NIVEAUX:
        raise ValueError("niveau de regroupement inconnu")
    f = dossier(job) / "revue" / "etat.json"
    if f.exists():
        if any(o.get("valide") for o in lire_etat(job)["objets"]):
            raise ValueError("des objets sont déjà validés : le regroupement ne peut plus être refait")
        shutil.copy(f, f.with_name("etat.avant-regroupement.json"))

    def tache(dire):
        etat = lots.preparer(job, niveau, dire)
        with VERROU:
            if f.exists():
                avant = lire_etat(job)
                if any(o.get("valide") for o in avant["objets"]):
                    raise ValueError("un objet a été validé pendant le regroupement : rien n'a été changé")
            ecrire_etat(job, numeroter(etat))
        return f"{len(etat['objets'])} objets proposés"
    travailler(job, "Préparation du lot", tache)


def completer(job):
    """Ajoute à la revue les photos arrivées dans l'album, puis contrôle toutes celles qui ne l'ont pas encore été."""
    def tache(dire):
        dire("Recherche de nouvelles photos dans l'album…")
        with VERROU:
            etat = lire_etat(job)
            neuves = lots.nouvelles_photos(etat)
            if neuves:
                ecrire_etat(job, etat)
        analyser_lot.analyser(job, etat["objets"], etat.get("a_trier", []), dire)
        return f"{len(neuves)} nouvelle(s) photo(s), à trier" if neuves else "Aucune nouvelle photo ; toutes sont contrôlées"
    travailler(job, "Nouvelles photos", tache)


def generer(job, refs, precision="", quoi="description"):
    """Met en file la description ou l'estimation d'objets validés. Le résultat remplace le précédent."""
    with VERROU:
        objets = {o["ref"]: o for o in lire_etat(job)["objets"] if o.get("valide")}
        suivi = GENERATIONS.setdefault(job, {})
        for ref in refs:
            if ref not in objets:
                raise ValueError(f"valide d'abord les photos de l'objet {ref:03d}")
            cle = f"p{ref}" if quoi == "prix" else str(ref)
            if suivi.get(cle, {}).get("etat") not in ("attente", "cours"):
                suivi[cle] = {"etat": "attente"}
                FILE.append((job, cle, precision))
        actifs = sum(v["etat"] == "cours" for lot in GENERATIONS.values() for v in lot.values())
        for _ in range(min(PARALLELE - actifs, len(FILE))):
            prendre()


def prendre():
    """Lance la génération suivante. À appeler avec VERROU."""
    if FILE:
        job, cle, precision = FILE.pop(0)
        GENERATIONS[job][cle] = {"etat": "cours"}
        threading.Thread(target=executer, args=(job, cle, precision), daemon=True).start()


def vider_file(raison=None):
    """Retire les objets en attente. À appeler avec VERROU."""
    for job, cle, _ in FILE:
        GENERATIONS[job].pop(cle) if raison is None else GENERATIONS[job].update({cle: {"etat": "erreur", "message": raison}})
    FILE.clear()


def executer(job, cle, precision):
    ref = int(cle.lstrip("p"))
    try:
        with VERROU:
            objet = next((o for o in lire_etat(job)["objets"] if o["ref"] == ref), None)
        if not objet:
            raise ValueError("cet objet n'existe plus")
        if cle.startswith("p"):
            estimer_prix.estimer(job, objet, fiche_de(job, ref))
        else:
            decrire(job, objet, precision)
        with VERROU:
            GENERATIONS[job].pop(cle, None)
            ECHECS.clear()
            prendre()
    except (Exception, SystemExit) as e:  # noqa: BLE001
        with VERROU:
            GENERATIONS[job][cle] = {"etat": "erreur", "message": synchro.message(e)}
            ECHECS.append(cle)
            if len(ECHECS) >= 2:  # le plus souvent la limite du forfait : les suivants échoueraient aussi
                vider_file("arrêté après deux échecs de suite : " + synchro.message(e))
                ECHECS.clear()
            prendre()


def decrire(job, objet, precision):
    titre = objet.get("titre")
    dit = "\n".join(x for x in (f"Titre provisoire : {titre}" if titre else "", precision) if x)
    entree = description.de_generation(identifier.identifier(job, objet, dit), objet) | {"precision": precision}
    with VERROU:
        description.noter(job, objet["ref"], entree)


def fiche_de(job, ref):
    fiche = next((f for f in fiches_lot.lire_fiches(job) if fiches_lot.numero(f) == ref), None)
    if not fiche:
        raise ValueError("la fiche Airtable n'est pas encore créée : attends « Enregistré »")
    return fiche


def modifier_description(job, a):
    """Correction d'un champ, validation ou abandon d'une proposition."""
    ref, quoi = a.get("ref"), a.get("type")
    with VERROU:
        entree = description.lire(job).get(str(ref))
        objet = next((o for o in lire_etat(job)["objets"] if o.get("ref") == ref), None)
        if not objet:
            raise ValueError("cet objet n'existe plus : recharge la page")
        if quoi == "abandonner":
            return description.noter(job, ref, None)
        if quoi == "champ" and entree:
            entree["champs"] |= description.propre(a.get("champs", {}))
            return description.noter(job, ref, entree)
    fiche = fiche_de(job, ref)
    if quoi == "champ" and not fiche["description"]:  # saisie à la main, sans génération
        with VERROU:
            return description.noter(job, ref, {"champs": {"titre": fiche["titre"], "etat": "used"} | description.propre(a.get("champs", {}))})
    if quoi == "champ":
        return description.envoyer(fiche, description.ecrire_fiche(fiche, description.propre(a.get("champs", {}))))
    if quoi != "valider" or not entree:
        raise ValueError("aucune proposition à valider")
    description.valider(fiche, entree, objet)
    with VERROU:
        description.noter(job, ref, None)


def resume(job):
    """Ligne d'un lot sur l'accueil."""
    if vehicules.est_vehicule(job):
        return {"job": job, "travail": TRAVAUX.get(job)} | vehicules.resume(job)
    r = {"job": job, "travail": TRAVAUX.get(job), "pret": (dossier(job) / "revue" / "etat.json").exists()}
    if r["pret"]:
        objets = lire_etat(job)["objets"]
        r |= {"objets": len(objets), "valides": sum(bool(o.get("valide")) for o in objets), "ancien": not all("ref" in o for o in objets),
              "photos": sum(len(o["photos"]) for o in objets),
              "couvertures": [o["principale"] for o in objets[:4]]}
    return r


def etat_public(job):
    """État de la revue pour l'écran."""
    with VERROU:
        e = lire_etat(job)
        planifier(job)
        suivi, fait = ENVOIS[job], synchro.lire(job)
        attente = {o["num"] for o in synchro.a_enregistrer(avec_sensibles(job, e), fait)}
    analyse = analyser_lot.lire(job)
    objets = [o | {"enregistre": bool(o.get("valide")) and o["num"] not in attente,
                   "titre_ok": o.get("titre_n", 0) == fait.get(str(o.get("ref")), {}).get("titre_n", 0)} for o in e["objets"]]
    try:
        d = details(job)
    except Exception:  # noqa: BLE001
        d = {}
    controlees = analyse["photos"]
    return {k: v for k, v in e.items() if k != "historique"} | {
        "objets": objets, "annulable": bool(e["historique"]), "details": d, "envoi": {**suivi, "restant": len(attente)},
        "analyse": {p: v for p, v in controlees.items() if v}, "non_controle": analyse["absents"],
        "propositions": {ref: v | {"alertes": description.alertes(v["champs"])} for ref, v in description.lire(job).items()},
        "generation": GENERATIONS.get(job, {}),
        "a_controler": sum(p not in controlees for o in e["objets"] for p in o["photos"])}


def catalogue_pdf(job, final=False, options=()):
    """Régénère le catalogue avec l'état actuel de la revue et d'Airtable, et rend le fichier."""
    if not (dossier(job) / "revue" / "etat.json").exists():
        raise ValueError("lot inconnu")
    with VERROU_PDF:
        r = subprocess.run([sys.executable, str(EXPORT_PDF), "--job", job, *(["--final", "--photos-verifiees"] if final else []), *options],
                           capture_output=True, text=True, timeout=300)
        if r.returncode:
            raise RuntimeError((r.stderr.strip().splitlines() or ["échec de l'export"])[-1])
        return Path(r.stdout.strip().splitlines()[-1].split(" · ", 1)[1]).read_bytes()


def page(nom):
    return Path(__file__).with_name(nom).read_text()


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def envoyer(self, code, corps, type_="application/json", garder=True):
        b = corps if isinstance(corps, bytes) else (json.dumps(corps, ensure_ascii=False) if type_ == "application/json" else corps).encode()
        self.send_response(code)
        self.send_header("Content-Type", type_ + ("; charset=utf-8" if not type_.startswith(("image", "application/pdf")) else ""))
        self.send_header("Cache-Control", "max-age=86400" if type_.startswith("image") and garder else "no-store")
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        try:
            if self.path in ("/", ""):
                return self.envoyer(200, page("accueil.html"), "text/html")
            if self.path == "/api/lots":
                noms = sorted((p.name for p in JOBS.iterdir() if any((p / f).exists() for f in ("propositions.json", "lot.json", "vehicule.json"))),
                              reverse=True)
                return self.envoyer(200, [resume(j) for j in noms])
            if self.path.split("?")[0] == "/ventes":
                return self.envoyer(200, page("ventes.html"), "text/html")
            if self.path == "/api/ventes":
                return self.envoyer(200, ventes.lire())
            if self.path == "/api/sources":
                return self.envoyer(200, lots.sources())
            m = re.fullmatch(r"/vignette/([0-9a-f-]{36})\.webp", self.path)
            if m:
                return self.envoyer(200, immich(f"/assets/{m.group(1)}/thumbnail?size=thumbnail", raw=True), "image/webp")
            m = re.fullmatch(r"/job/([A-Z0-9-]+)/?", self.path)
            if m and vehicules.est_vehicule(m.group(1)):
                self.send_response(302)
                self.send_header("Location", f"/vehicule/{m.group(1)}/")
                return self.end_headers()
            if m:
                return self.envoyer(200, page("revue_app.html").replace("__JOB__", m.group(1)), "text/html")
            m = re.fullmatch(r"/vehicule/([A-Z0-9-]+)/", self.path)
            if m:
                return self.envoyer(200, page("vehicule.html").replace("__JOB__", m.group(1)), "text/html")
            m = re.fullmatch(r"/vehicule/([A-Z0-9-]+)/(brouillon|public)/([\w./-]*)(?:\?.*)?", self.path)
            if m:  # jamais gardé par le navigateur : le contrôle à l'œil doit porter sur les images actuelles
                dossier(m.group(1))
                return self.envoyer(200, *vehicules.fichier_page(*m.groups()), garder=False)
            m = re.fullmatch(r"/o/([A-Z0-9-]+)/([0-9a-f-]{36})\.jpg(?:\?r=(\d+))?", self.path)
            if m:
                dossier(m.group(1))
                return self.envoyer(200, vehicules.tourner(*m.groups()[:2], vehicules.grande(*m.groups()[:2]), m.group(3) or 0), "image/jpeg")
            m = re.fullmatch(r"/api/([A-Z0-9-]+)/vehicule", self.path)
            if m:
                return self.envoyer(200, vehicules.etat(m.group(1)) | {"travail": TRAVAUX.get(m.group(1))})
            m = re.fullmatch(r"/api/([A-Z0-9-]+)/(etat|fiches|suivi)", self.path)
            if m:
                job, quoi = m.groups()
                if quoi == "suivi":
                    return self.envoyer(200, {"travail": TRAVAUX.get(job), "envoi": ENVOIS.get(job), "generation": GENERATIONS.get(job, {})})
                return self.envoyer(200, etat_public(job) if quoi == "etat" else fiches(job))
            m = re.fullmatch(r"/job/([A-Z0-9-]+)/catalogue(-final)?\.pdf(?:\?(.*))?", self.path)
            if m:
                options = [f"--{o}" for o in ("sans-prix", "sans-conditions") if o in (m.group(3) or "").split("&")]
                return self.envoyer(200, catalogue_pdf(m.group(1), bool(m.group(2)), options), "application/pdf")
            m = re.fullmatch(r"/v/([A-Z0-9-]+)/([0-9a-f-]{36})\.webp(?:\?r=(\d+))?", self.path)
            if m:
                f = dossier(m.group(1)) / "revue" / "v" / f"{m.group(2)}.webp"
                if not f.exists():
                    f.parent.mkdir(parents=True, exist_ok=True)
                    f.write_bytes(immich(f"/assets/{m.group(2)}/thumbnail?size=thumbnail", raw=True))
                if vehicules.est_vehicule(m.group(1)):  # la rotation peut changer : pas gardé par le navigateur sans « r »
                    return self.envoyer(200, vehicules.tourner(*m.groups()[:2], f.read_bytes(), m.group(3)), "image/webp", bool(m.group(3)))
                return self.envoyer(200, f.read_bytes(), "image/webp")
            m = re.fullmatch(r"/p/([A-Z0-9-]+)/([0-9a-f-]{36})\.jpg(?:\?r=(\d+))?", self.path)
            if m:
                image = analyser_lot.apercu(*m.groups()[:2])
                return self.envoyer(200, vehicules.tourner(*m.groups()[:2], image, m.group(3)) if m.group(3) else image, "image/jpeg")
            m = re.fullmatch(r"/api/([A-Z0-9-]+)/doublons/(strict|normal|large)", self.path)
            if m:
                job = m.group(1)
                with VERROU:
                    e = lire_etat(job)
                return self.envoyer(200, doublons.chercher(e["objets"], details(job),
                                                           doublons.signatures(lambda pid: Image.open(io.BytesIO(analyser_lot.apercu(job, pid)))),
                                                           doublons.SEUILS[m.group(2)]))
            self.envoyer(404, {"erreur": "introuvable"})
        except (Exception, SystemExit) as e:  # noqa: BLE001
            self.envoyer(500, {"erreur": synchro.message(e)})

    def do_POST(self):
        try:
            n = int(self.headers.get("Content-Length", 0))
            a = json.loads(self.rfile.read(n) or b"{}")
            m = re.fullmatch(r"/api/([A-Z0-9-]+)/photo/([0-9a-f-]{36})", self.path)
            if m:
                e = lire_etat(m.group(1))
                if m.group(2) not in e["infos"]:
                    return self.envoyer(404, {"erreur": "photo hors du lot"})
                with VERROU:
                    enregistrer_photo(m.group(1), m.group(2), str(a.get("legende", ""))[:2000], bool(a.get("releve")))
                return self.envoyer(200, {"ok": True})
            if self.path == "/api/lots":
                job = str(a.get("job", ""))
                if a.get("type") == "vehicule":
                    titre = str(a.get("titre") or "").strip()[:200]
                    if not titre:
                        raise ValueError("Donne un titre à l'annonce, par exemple « Peugeot J7 ».")
                    lots.creer(job, a.get("source") or {}, a.get("proprietaire") or {}, {"type": "vehicule", "titre": titre})
                    return self.envoyer(200, {"ok": True})
                lots.creer(job, a.get("source") or {}, a.get("proprietaire") or {})
                preparer(job, a.get("niveau", "normal"))
                return self.envoyer(200, {"ok": True})
            if self.path == "/api/ventes":
                ventes.agir(a)
                return self.envoyer(200, ventes.lire())
            m = re.fullmatch(r"/api/([A-Z0-9-]+)/(action|reessayer|completer|preparer|retirer|generer|arreter|description|prix|images|vehicule|page)", self.path)
            if not m:
                return self.envoyer(404, {"erreur": "introuvable"})
            job, quoi = m.groups()
            if quoi == "completer":
                completer(job)
            elif quoi == "generer":
                generer(job, [int(x) for x in a.get("refs", [])], str(a.get("precision", ""))[:1000], a.get("quoi"))
            elif quoi == "arreter":
                with VERROU:
                    vider_file()
            elif quoi == "description":
                modifier_description(job, a)
            elif quoi == "prix":
                fiches_vues = {fiches_lot.numero(f): f for f in fiches_lot.lire_fiches(job)}
                return self.envoyer(200, {"ok": True, "n": prix.modifier(fiches_vues, a.get("ref"), a, decrite=not vehicules.est_vehicule(job))})
            elif quoi == "images":
                vehicules.modifier_images(job, a)
            elif quoi == "vehicule":
                if a.get("relire"):
                    vehicules.photos_album(job, vehicules.lire_json(dossier(job) / "vehicule.json")["album"], relire=True)
                else:
                    vehicules.modifier_fiche(job, a.get("champs", {}))
            elif quoi == "page":
                if "verifie" in a:
                    vehicules.noter_verifie(job, bool(a["verifie"]))
                    return self.envoyer(200, {"ok": True})
                final = bool(a.get("final"))
                travailler(job, "Version finale" if final else "Brouillon", lambda dire: vehicules.generer(job, final, dire))
            elif quoi == "preparer":
                preparer(job, a.get("niveau", "normal"))
            elif quoi == "retirer":
                if any(o.get("ref") == a.get("ref") for o in lire_etat(job)["objets"]):
                    raise ValueError("cet objet existe encore dans la revue")
                synchro.retirer_fiche(job, a.get("ref"))
            else:
                with VERROU:
                    if quoi == "action":
                        if TRAVAUX.get(job, {}).get("en_cours") and TRAVAUX[job]["nom"] == "Préparation du lot":
                            raise ValueError("le regroupement est en cours de calcul")
                        e = lire_etat(job)
                        ecrire_etat(job, agir(e, a, avec_sensibles(job, e)["sensibles"]))
                    planifier(job, reessayer=True)
            return self.envoyer(200, {"ok": True})
        except (Exception, SystemExit) as e:  # noqa: BLE001
            self.envoyer(500, {"erreur": synchro.message(e)})


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--bind", default="10.0.0.1")
    ap.add_argument("--port", type=int, default=8790)
    a = ap.parse_args()
    os.environ["PATH"] = f"{Path.home()}/.local/bin:{os.environ.get('PATH', '')}"  # pour trouver `claude` depuis le service
    ThreadingHTTPServer((a.bind, a.port), H).serve_forever()
