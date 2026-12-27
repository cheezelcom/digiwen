#!/usr/bin/env python3
"""Catalogue PDF d'un lot, à partir des fiches Airtable et des photos Immich. Rien n'est publié ni envoyé.

- brouillon (défaut) : toutes les fiches sauf « Retiré », mention « BROUILLON », prix estimé si « Prix » est vide.
  Usage interne.
- --final : seulement les fiches « Prêt ». Un « Prix » laissé vide par Ben devient « Prix sur demande ». Exige
  --photos-verifiees, à ne donner qu'après avoir contrôlé dans le brouillon qu'aucune photo n'est sensible.
- --sans-prix, --sans-conditions : n'affichent pas ces informations, en brouillon comme en version finale.

Photos : toutes celles de l'objet marquées « PDF » dans la revue ET présentes dans l'album du lot, jamais le reste d'une
pile. Le brouillon signale les photos qui manquent dans l'album ; la version finale s'arrête s'il y en a.
Elles sont réencodées sans métadonnées. Le SKU (qui contient le propriétaire et le lieu), les numéros de série,
les notes et l'étiquette lue ne sortent pas : l'objet est désigné par « Réf. 007 ».

Lecture seule côté Airtable et Immich. Dépendances : Pillow, reportlab.

Usage : python3 exporters/catalogue_pdf/exporter.py --job SAM-STMARTIN-01 [--final --photos-verifiees] [--sans-prix] [--sans-conditions]
"""
import argparse, io, re, sys, time
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Image as ImagePdf
from reportlab.platypus import HRFlowable, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worker"))
from fiches_lot import JOBS, lire_etat, lire_fiches, photo_propre, photos_objet  # noqa: E402
from publier_lot import album_assets  # noqa: E402

# Lignes « Libellé : valeur » de la description reprises dans le PDF ; les autres (numéro de série…) sont omises.
LIBELLES = {"Dimensions": "Dimensions", "Matiere": "Matière", "Epoque": "Époque", "Modele": "Modèle",
            "Reference": "Référence", "Etat visible": "État"}
PAR_LIGNE = 5  # photos par ligne, sous le texte, au-delà des 4 premières
LARGEUR = A4[0] - 30 * mm
ENCRE, GRIS, ACCENT = HexColor("#14232c"), HexColor("#5b6870"), HexColor("#a8551b")


def style(nom, taille, couleur=ENCRE, gras=False, **k):
    return ParagraphStyle(nom, fontName="Helvetica-Bold" if gras else "Helvetica", fontSize=taille,
                          leading=taille * 1.3, textColor=couleur, **k)


REF, TITRE = style("ref", 8, GRIS), style("titre", 11.5, gras=True, spaceAfter=2)
PRIX, TEXTE = style("prix", 12, ACCENT, gras=True, spaceAfter=3), style("texte", 8.5, spaceAfter=3)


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


def image_pdf(pid, largeur, hauteur):
    img = photo_propre(pid)
    ech = min(largeur / img.width, hauteur / img.height)
    l, h = img.width * ech, img.height * ech
    img.thumbnail((int(l / 72 * 200), int(h / 72 * 200)))  # 200 ppp
    tampon = io.BytesIO()
    img.save(tampon, "JPEG", quality=82)
    tampon.seek(0)
    return ImagePdf(tampon, l, h)


def rangee(photos, colonnes, largeur, align="LEFT"):
    t = Table([photos + [""] * (colonnes - len(photos))], colWidths=[largeur] * colonnes, hAlign=align)
    t.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                           ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    return t


def euros(v):
    return (f"{v:,.0f}" if v == int(v) else f"{v:,.2f}").replace(",", "\u00a0").replace(".", ",") + "\u00a0€"


def bloc(f, ids, brouillon, avec_prix=True, avec_conditions=True):
    intro, details = textes(f["description"])
    if f["prix"] is not None:
        prix = euros(f["prix"]) + (" (négociable)" if "Prix négociable" in f["conditions"] else "")
    elif not brouillon:
        prix = "Prix sur demande"
    elif f["estime"] is not None:
        prix = f"Estimation : {euros(f['estime'])} (non validée)"
    else:
        prix = "Prix sur demande"
    droite = [Paragraph(f"Réf. {f['sku'][-3:]}" + (f" · {escape(f['statut'] or '')}" if brouillon else "")
                        + (f" · <b>{escape(f['alerte'])}</b>" if f["alerte"] else ""), REF),
              Paragraph(escape(f["titre"] or "Sans titre"), TITRE), *([Paragraph(prix, PRIX)] if avec_prix else []),
              Paragraph(escape(intro), TEXTE)]
    droite += [Paragraph(f"<b>{k} :</b> {escape(v)}", TEXTE) for k, v in details]
    vente = " · ".join(c for c in f["conditions"] if c != "Prix négociable")
    vente = "\n".join(x for x in (vente, f["precisions"]) if x)
    if vente and avec_conditions:
        droite.append(Paragraph("<b>Conditions :</b> " + escape(vente).replace("\n", "<br/>"), TEXTE))
    gauche = [Paragraph("Photo indisponible", REF)]
    if ids:
        gauche = [image_pdf(ids[0], 70 * mm, 48 * mm)]
        if vignettes := [image_pdf(p, 22 * mm, 16 * mm) for p in ids[1:4]]:
            gauche += [Spacer(1, 2 * mm), rangee(vignettes, 3, 24 * mm)]
    t = Table([[gauche, droite]], colWidths=[76 * mm, LARGEUR - 76 * mm])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    largeur = LARGEUR / PAR_LIGNE
    suite = [image_pdf(p, largeur - 2 * mm, 26 * mm) for p in ids[4:]]
    lignes = [rangee(suite[i:i + PAR_LIGNE], PAR_LIGNE, largeur, "CENTER") for i in range(0, len(suite), PAR_LIGNE)]
    return KeepTogether([t, *lignes, Spacer(1, 3 * mm), HRFlowable(width=LARGEUR, thickness=0.5, color=HexColor("#dddddd")),
                         Spacer(1, 4 * mm)])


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
    ap.add_argument("--final", action="store_true", help="version à diffuser : fiches « Prêt »")
    ap.add_argument("--photos-verifiees", action="store_true", help="les photos du brouillon ont été contrôlées")
    ap.add_argument("--sans-prix", action="store_true", help="aucun prix, ni « Prix sur demande » ni « négociable »")
    ap.add_argument("--sans-conditions", action="store_true", help="ni conditions ni précisions de vente")
    a = ap.parse_args()
    if a.final and not a.photos_verifiees:
        sys.exit("--final exige --photos-verifiees : contrôler d'abord les photos dans le brouillon.")

    fiches = [f for f in lire_fiches(a.job, a.articles) if f["statut"] != "Retiré"]
    if a.final:
        fiches = [f for f in fiches if f["statut"] == "Prêt"]
    if not fiches:
        sys.exit("Aucune fiche à exporter" + (" : il faut le statut « Prêt »." if a.final else "."))

    etat = lire_etat(a.job)
    album = {x["id"] for x in album_assets(etat["album"])}
    photos = {f["sku"]: photos_objet(f, etat, album) for f in fiches}
    principales = {o["principale"] for o in etat["objets"]}
    for f in fiches:
        ids, manque = photos[f["sku"]], len(photos_objet(f, etat)) - len(photos[f["sku"]])
        f["alerte"] = (f"{manque} photo(s) absente(s) de l'album" if manque else "") + (
            ", dont la principale" if manque and ids and ids[0] not in principales else "")
    if a.final and (autres := [f["sku"] for f in fiches if f["alerte"]]):
        sys.exit("Version finale annulée : photos de la revue absentes de l'album pour " + ", ".join(autres)
                 + ". Ouvre le lot dans l'outil de revue et attends « Enregistré ».")
    if sans := [f["sku"] for f in fiches if not photos[f["sku"]]]:
        print("Sans photo dans l'album :", ", ".join(sans), file=sys.stderr)
        if a.final:
            sys.exit("Version finale annulée : chaque objet doit avoir une photo.")

    exports = JOBS / a.job / "exports"
    exports.mkdir(exist_ok=True)
    options = ("_sans-prix" if a.sans_prix else "") + ("_sans-conditions" if a.sans_conditions else "")
    sortie = exports / f"catalogue_{'final' if a.final else 'brouillon'}{options}_{time.strftime('%Y%m%d')}.pdf"
    generer([bloc(f, photos[f["sku"]], not a.final, not a.sans_prix, not a.sans_conditions) for f in fiches], sortie, a.titre, not a.final)
    print(f"{len(fiches)} objet(s) · {sortie}")


if __name__ == "__main__":
    main()
