"""La facture en PDF (A4), avec les mentions obligatoires."""
import io

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .models import Facture, ReglagesFacturation
from .services import euros

ENCRE = colors.HexColor("#1d2a30")
ACCENT = colors.HexColor("#0B5E78")
GRIS = colors.HexColor("#56656c")


def _p(texte, taille=9, gras=False, couleur=ENCRE, align=0, interligne=None):
    style = ParagraphStyle("p", fontName="Helvetica-Bold" if gras else "Helvetica", fontSize=taille,
                           leading=interligne or taille * 1.35, textColor=couleur, alignment=align)
    return Paragraph(texte, style)


def _html(t: str) -> str:
    return (t or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br/>")


def facture_pdf(f: Facture) -> bytes:
    reg = ReglagesFacturation.actuels()
    tampon = io.BytesIO()
    doc = SimpleDocTemplate(tampon, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm,
                            bottomMargin=16 * mm, title=f"{f.type} {f.numero or 'brouillon'}",
                            author=reg.raison_sociale)
    largeur = A4[0] - 36 * mm
    vendeur = [_p(_html(reg.raison_sociale), 15, True, ACCENT)]
    identite = " ".join(x for x in [reg.forme, f"au capital de {reg.capital} €" if reg.capital else ""] if x)
    for ligne in (identite, reg.adresse, f"SIREN {reg.siren}" if reg.siren else "",
                  f"RCS {reg.rcs}" if reg.rcs else "", " · ".join(x for x in (reg.telephone, reg.email) if x)):
        if ligne:
            vendeur.append(_p(_html(ligne)))
    titre = "AVOIR" if f.type == Facture.AVOIR else "FACTURE"
    entete = [_p(titre if f.numero else f"{titre} (BROUILLON)", 16, True, align=TA_RIGHT),
              _p(f"N° {f.numero or '— attribué à la validation'}", 10, True, align=TA_RIGHT)]
    if f.date_facture:
        entete.append(_p(f"Date : {f.date_facture:%d/%m/%Y}", align=TA_RIGHT))
    if f.date_echeance:
        entete.append(_p(f"Échéance : {f.date_echeance:%d/%m/%Y}", align=TA_RIGHT))
    if f.avoir_de:
        entete.append(_p(f"Avoir sur la facture {f.avoir_de.numero}", align=TA_RIGHT))
    haut = Table([[vendeur, entete]], colWidths=[largeur * 0.6, largeur * 0.4])
    haut.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                              ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))

    c = f.client
    acheteur = [_p("Facturé à", 8, couleur=GRIS), _p(_html(c.nom), 10, True)]
    if c.adresse:
        acheteur.append(_p(_html(c.adresse)))
    siren = "".join(ch for ch in (c.siret or "") if ch.isdigit())[:9]
    if siren:
        acheteur.append(_p(f"SIREN {siren}"))
    bloc = Table([["", acheteur]], colWidths=[largeur * 0.5, largeur * 0.5])
    bloc.setStyle(TableStyle([("BOX", (1, 0), (1, 0), 0.6, colors.HexColor("#c9d3d7")),
                              ("LEFTPADDING", (1, 0), (1, 0), 8), ("TOPPADDING", (1, 0), (1, 0), 6),
                              ("BOTTOMPADDING", (1, 0), (1, 0), 8)]))

    lignes = [[_p("Désignation", 8, True), _p("Période", 8, True), _p("Qté", 8, True, align=TA_RIGHT),
               _p("Prix unitaire", 8, True, align=TA_RIGHT), _p("Montant", 8, True, align=TA_RIGHT)]]
    for l in f.lignes.all():
        qte = f"{l.quantite:.2f}".rstrip("0").rstrip(".").replace(".", ",")
        lignes.append([_p(_html(l.designation)), _p(_html(l.periode)), _p(qte, align=TA_RIGHT),
                       _p(euros(l.prix_unitaire), align=TA_RIGHT), _p(euros(l.montant), align=TA_RIGHT)])
    t = Table(lignes, colWidths=[largeur * 0.44, largeur * 0.16, largeur * 0.08, largeur * 0.16, largeur * 0.16],
              repeatRows=1)
    t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, 0), 0.8, ENCRE),
                           ("LINEBELOW", (0, 1), (-1, -1), 0.3, colors.HexColor("#dfe5e8")),
                           ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 5),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))

    total = f.total
    totaux = Table([["", _p("Total HT"), _p(euros(total), align=TA_RIGHT)],
                    ["", _p("TVA", couleur=GRIS), _p(euros(0), couleur=GRIS, align=TA_RIGHT)],
                    ["", _p("Net à payer" if f.type == Facture.FACTURE else "Montant de l'avoir", 11, True),
                     _p(euros(total), 11, True, align=TA_RIGHT)]],
                   colWidths=[largeur * 0.55, largeur * 0.25, largeur * 0.2])
    totaux.setStyle(TableStyle([("LINEABOVE", (1, 2), (-1, 2), 0.8, ENCRE), ("TOPPADDING", (0, 0), (-1, -1), 3)]))

    pied = [_p(_html(reg.mention_tva), 8)]
    if f.type == Facture.FACTURE:
        pied.append(_p(_html(f"Paiement par virement à {reg.delai_paiement} jours"
                             + (f" · IBAN {reg.iban}" if reg.iban else "") + (f" · BIC {reg.bic}" if reg.bic else "")), 8))
        pied.append(_p(_html("En cas de retard de paiement : pénalités "
                             + (reg.penalites or "[À COMPLÉTER]")
                             + ", et indemnité forfaitaire pour frais de recouvrement de 40 €. "
                               "Pas d'escompte pour paiement anticipé."), 8))
    if f.note:
        pied.insert(0, _p(_html(f.note), 9))

    histoire = [haut, Spacer(1, 10 * mm), bloc, Spacer(1, 8 * mm), t, Spacer(1, 4 * mm), totaux,
                Spacer(1, 10 * mm)] + pied
    doc.build(histoire)
    return tampon.getvalue()
