#!/usr/bin/env python3
"""Catalogue PDF d'un lot, à partir des fiches Airtable et des photos Immich. Rien n'est publié ni envoyé.

- brouillon (défaut) : toutes les fiches, mention « BROUILLON », prix estimé si « Prix » est vide. Usage interne.
- --final : seulement les fiches « Prêt » avec un « Prix » rempli par Ben. Exige --photos-verifiees, à ne donner
  qu'après avoir contrôlé dans le brouillon qu'aucune photo n'est sensible.

Photos : celles de l'objet dans la revue ET présentes dans l'album du lot, jamais le reste d'une pile.
Elles sont réencodées sans métadonnées. Le SKU (qui contient le propriétaire et le lieu), les numéros de série,
les notes et l'étiquette lue ne sortent pas : l'objet est désigné par « Réf. 007 ».

Lecture seule côté Airtable et Immich. Dépendances : Pillow, reportlab.

Usage : python3 exporters/catalogue_pdf/exporter.py --job SAM-STMARTIN-01 [--final --photos-verifiees]
"""
import argparse, io, json, os, re, sys, time, urllib.parse, urllib.request
from pathlib import Path
from xml.sax.saxutils import escape

from PIL import Image, ImageOps
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Image as ImagePdf
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worker"))
from publier_lot import album_assets, api  # noqa: E402

JOBS = Path(os.environ.get("DIGIWEN_JOBS", "/srv/data/digiwen/capture/digiwen/jobs"))
BASE, TABLE = "appuWEU2yLJFHtYC9", "tblS5OMK2l98Stgv8"
CHAMPS = {"titre": "fldOKjUg4gmW373au", "sku": "fldtPsfpB3ji7xx50", "statut": "fldbHKIGnk6t1vYiZ",
          "prix": "fld5bLMXJ20FrNE8c", "estime": "flddHd0DhoHQjA0IP", "description": "fldE0BepkU4yIATzb",
          "notes": "fldh0n5SfgE3LvvZL"}
# Lignes « Libellé : valeur » de la description reprises dans le PDF ; les autres (numéro de série…) sont omises.
LIBELLES = {"Dimensions": "Dimensions", "Matiere": "Matière", "Epoque": "Époque", "Modele": "Modèle",
            "Reference": "Référence", "Etat visible": "État"}
MAX_PHOTOS = 4
LARGEUR = A4[0] - 30 * mm
ENCRE, GRIS, ACCENT = HexColor("#14232c"), HexColor("#5b6870"), HexColor("#a8551b")


def style(nom, taille, couleur=ENCRE, gras=False, **k):
    return ParagraphStyle(nom, fontName="Helvetica-Bold" if gras else "Helvetica", fontSize=taille,
                          leading=taille * 1.3, textColor=couleur, **k)


REF, TITRE = style("ref", 8, GRIS), style("titre", 11.5, gras=True, spaceAfter=2)
PRIX, TEXTE = style("prix", 12, ACCENT, gras=True, spaceAfter=3), style("texte", 8.5, spaceAfter=3)


def lire_airtable(lot):
    cle = os.environ.get("AIRTABLE_API_KEY")
    if not cle:
        sys.exit("AIRTABLE_API_KEY absent : ajouter le jeton dans l'environnement, ou passer --articles <export.json>.")
    fiches, offset = [], None
    while True:
        params = {"returnFieldsByFieldId": "true", "pageSize": 100, "filterByFormula": f"FIND('{lot}-', {{SKU}}) = 1"}
        if offset:
            params["offset"] = offset
        req = urllib.request.Request(f"https://api.airtable.com/v0/{BASE}/{TABLE}?{urllib.parse.urlencode(params)}",
                                     headers={"Authorization": f"Bearer {cle}"})
        with urllib.request.urlopen(req, timeout=60) as r:
            res = json.load(r)
        fiches += [x["fields"] for x in res["records"]]
        offset = res.get("offset")
        if not offset:
            return fiches


def lire_export(chemin):
    """Export JSON du connecteur Airtable (list_records_for_table)."""
    return [x.get("cellValuesByFieldId") or x["fields"] for x in json.loads(Path(chemin).read_text())["records"]]


def fiche(champs):
    f = {k: champs.get(v) for k, v in CHAMPS.items()}
    if isinstance(f["statut"], dict):
        f["statut"] = f["statut"]["name"]
    return f


def sans_renvoi_photo(texte):
    """Retire les renvois « photo 4 », qui ne correspondent pas aux photos du PDF."""
    texte = re.sub(r"\s*\([^()]*\bphotos? \d[^()]*\)", "", texte)
    phrases = re.split(r"(?<=[.;])\s+", texte)
    texte = " ".join(p for p in phrases if not re.search(r"\bphotos? \d", p)).strip()
    return re.sub(r" (?=[;:!?»€])|(?<=«) ", "\u00a0", texte)


def textes(description):
    """Sépare le texte d'annonce et les caractéristiques publiables."""
    intro, _, reste = (description or "").partition("\n\n")
    details = []
    for ligne in reste.splitlines():
        libelle, sep, valeur = ligne.partition(" : ")
        valeur = sans_renvoi_photo(valeur)
        if sep and libelle.strip() in LIBELLES and valeur and not (
                libelle.strip() in ("Modele", "Reference") and "[illisible]" in valeur):
            details.append((LIBELLES[libelle.strip()], valeur))
    return sans_renvoi_photo(intro), details


def photos_objet(notes, etat, album):
    """Photos de l'objet : principale en tête, limitées à l'album du lot. L'objet est retrouvé par le lien Immich des notes."""
    m = re.search(r"/photos/([0-9a-f-]{36})", notes or "")
    objet = next((o for o in etat["objets"] if m and m.group(1) in o["photos"]), None)
    if not objet:
        return []
    ids = [objet["principale"]] + [p for p in objet["photos"] if p != objet["principale"]]
    return [p for p in ids if p in album]


def image_pdf(pid, largeur, hauteur):
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(api(f"/assets/{pid}/thumbnail?size=preview", raw=True)))).convert("RGB")
    ech = min(largeur / img.width, hauteur / img.height)
    l, h = img.width * ech, img.height * ech
    img.thumbnail((int(l / 72 * 200), int(h / 72 * 200)))  # 200 ppp
    propre = Image.new("RGB", img.size)  # image neuve : aucune métadonnée reprise
    propre.paste(img)
    tampon = io.BytesIO()
    propre.save(tampon, "JPEG", quality=82)
    tampon.seek(0)
    return ImagePdf(tampon, l, h)


def bloc(f, ids, brouillon):
    intro, details = textes(f["description"])
    if f["prix"] is not None:
        prix = f"{f['prix']:g} €"
    elif f["estime"] is not None:
        prix = f"Estimation : {f['estime']:g} € (non validée)"
    else:
        prix = "Prix à définir"
    droite = [Paragraph(f"Réf. {f['sku'][-3:]}" + (f" · {escape(f['statut'] or '')}" if brouillon else ""), REF),
              Paragraph(escape(f["titre"] or "Sans titre"), TITRE), Paragraph(prix, PRIX), Paragraph(escape(intro), TEXTE)]
    droite += [Paragraph(f"<b>{k} :</b> {escape(v)}", TEXTE) for k, v in details]
    gauche = [Paragraph("Photo indisponible", REF)]
    if ids:
        gauche = [image_pdf(ids[0], 70 * mm, 48 * mm)]
        if vignettes := [image_pdf(p, 22 * mm, 16 * mm) for p in ids[1:MAX_PHOTOS]]:
            t = Table([vignettes + [""] * (3 - len(vignettes))], colWidths=[24 * mm] * 3, hAlign="LEFT")
            t.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
            gauche += [Spacer(1, 2 * mm), t]
    t = Table([[gauche, droite]], colWidths=[76 * mm, LARGEUR - 76 * mm])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                           ("LINEBELOW", (0, 0), (-1, -1), 0.5, HexColor("#dddddd")),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 4 * mm)]))
    return KeepTogether([t, Spacer(1, 4 * mm)])


def generer(blocs, sortie, titre, brouillon):
    def habillage(c, doc):
        c.saveState()
        c.setFillColor(ENCRE)
        c.setFont("Helvetica-Bold", 13)
        c.drawString(15 * mm, A4[1] - 13 * mm, titre)
        if brouillon:
            c.setFillColor(ACCENT)
            c.setFont("Helvetica-Bold", 9)
            c.drawRightString(A4[0] - 15 * mm, A4[1] - 13 * mm, "BROUILLON – usage interne")
        c.setStrokeColor(ACCENT)
        c.line(15 * mm, A4[1] - 16 * mm, A4[0] - 15 * mm, A4[1] - 16 * mm)
        c.setFillColor(GRIS)
        c.setFont("Helvetica", 8)
        c.drawCentredString(A4[0] / 2, 9 * mm, f"Digiwen · page {doc.page}")
        c.restoreState()

    doc = SimpleDocTemplate(str(sortie), pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=21 * mm,
                            bottomMargin=15 * mm, title=titre, author="Digiwen")
    doc.build(blocs, onFirstPage=habillage, onLaterPages=habillage)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    ap.add_argument("--articles", help="export JSON des fiches (défaut : API Airtable)")
    ap.add_argument("--titre", default="Catalogue", help="titre visible : ne pas y mettre le nom du propriétaire")
    ap.add_argument("--final", action="store_true", help="version à diffuser : fiches « Prêt » avec un prix validé")
    ap.add_argument("--photos-verifiees", action="store_true", help="les photos du brouillon ont été contrôlées")
    a = ap.parse_args()
    if a.final and not a.photos_verifiees:
        sys.exit("--final exige --photos-verifiees : contrôler d'abord les photos dans le brouillon.")

    fiches = [fiche(c) for c in (lire_export(a.articles) if a.articles else lire_airtable(a.job))]
    fiches = sorted((f for f in fiches if (f["sku"] or "").startswith(a.job + "-")), key=lambda f: f["sku"])
    if a.final:
        fiches = [f for f in fiches if f["statut"] == "Prêt" and f["prix"] is not None]
    if not fiches:
        sys.exit("Aucune fiche à exporter" + (" : il faut le statut « Prêt » et un « Prix »." if a.final else "."))

    etat = json.loads((JOBS / a.job / "revue" / "etat.json").read_text())
    album = {x["id"] for x in album_assets(etat["album"])}
    photos = {f["sku"]: photos_objet(f["notes"], etat, album) for f in fiches}
    if sans := [f["sku"] for f in fiches if not photos[f["sku"]]]:
        print("Sans photo dans l'album :", ", ".join(sans), file=sys.stderr)
        if a.final:
            sys.exit("Version finale annulée : chaque objet doit avoir une photo.")

    exports = JOBS / a.job / "exports"
    exports.mkdir(exist_ok=True)
    sortie = exports / f"catalogue_{'final' if a.final else 'brouillon'}_{time.strftime('%Y%m%d')}.pdf"
    generer([bloc(f, photos[f["sku"]], not a.final) for f in fiches], sortie, a.titre, not a.final)
    print(f"{len(fiches)} objet(s) · {sortie}")


if __name__ == "__main__":
    main()
