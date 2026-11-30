"""Préparation du dossier de dépôt sur une plateforme de marchés publics.

Ce qui a été fait à la main pour la candidature MGE / EDM, en procédure :
- reconnaître chaque pièce (Kbis, DC1, habilitations, ITST…) et lui donner un numéro ;
- la renommer au format des plateformes (30 caractères maximum, sans accent ni espace) ;
- la convertir en PDF (photos, captures) et redresser les scans à l'envers ;
- repérer les doublons (même fichier, ou même document scanné deux fois) ;
- fusionner plusieurs fichiers en une seule pièce (ex. les ITST) ;
- produire une archive ZIP prête à déposer et la liste des pièces.
"""

import difflib
import hashlib
import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass, field

LIMITE_NOM = 30          # caractères, extension comprise (conditions générales AWS et autres plateformes)
TAILLE_ALERTE = 10_000_000   # octets : au-delà, le dépôt devient lent

# rubrique -> (numéro d'ordre, nom court, mots-clés dans le nom ou le texte)
RUBRIQUES = {
    "DC1 – Lettre de candidature": (1, "DC1", ["dc1", "lettre de candidature"]),
    "DC2 – Déclaration du candidat": (2, "DC2", ["dc2", "declaration du candidat"]),
    "Déclaration sur l'honneur": (3, "Declaration_honneur", ["honneur"]),
    "DUME": (3, "DUME", ["dume"]),
    "Extrait Kbis": (4, "Kbis", ["kbis", "extrait d'immatriculation", "registre du commerce"]),
    "Attestation d'assurance": (5, "Assurance", ["assurance", "decennale", "responsabilite civile"]),
    "Note des capacités / références": (6, "Note_capacites", ["note de presentation", "capacites", "references"]),
    "Mémoire technique": (6, "Memoire_technique", ["memoire technique", "memoire"]),
    "Bon ou lettre de commande (référence)": (7, "Commande", ["lettre de commande", "bon de commande", "attestation de bonne execution"]),
    "Habilitations électriques / TST": (8, "Habilitation", ["habilitation", "titre d'habilitation", "b2v", "tst"]),
    "Instructions de travail (ITST…)": (9, "ITST", ["itst", "instruction de travail"]),
    "CACES": (10, "CACES", ["caces"]),
    "AIPR": (10, "AIPR", ["aipr"]),
    "Qualification (Qualifelec, Qualibat…)": (11, "Qualification", ["qualifelec", "qualibat", "opqibi", "certificat de qualification"]),
    "Attestation URSSAF": (12, "URSSAF", ["urssaf", "vigilance"]),
    "Attestation fiscale": (12, "Attestation_fiscale", ["regularite fiscale", "attestation fiscale", "dgfip"]),
    "Bilan / chiffre d'affaires": (13, "Bilan", ["bilan", "compte de resultat", "liasse"]),
    "RIB": (14, "RIB", ["rib", "releve d'identite bancaire", "iban"]),
    "Autre pièce": (20, "Piece", []),
}


def _plat(t: str) -> str:
    t = (t or "").replace("’", "'")
    return unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()


def deviner_rubrique(nom: str, texte: str = "") -> str:
    """Rubrique la plus probable : d'abord le nom du fichier, puis le début du texte."""
    n, t = re.sub(r"[_\-.]+", " ", _plat(nom)), _plat(texte[:3000])
    # les rubriques précises passent avant les générales (ITST avant habilitation, DC1 avant honneur…)
    ordre = ["DC1 – Lettre de candidature", "DC2 – Déclaration du candidat", "DUME", "Instructions de travail (ITST…)",
             "Bon ou lettre de commande (référence)", "CACES", "AIPR", "Extrait Kbis", "Attestation URSSAF",
             "Attestation fiscale", "Qualification (Qualifelec, Qualibat…)", "Habilitations électriques / TST",
             "Attestation d'assurance", "Déclaration sur l'honneur", "Mémoire technique",
             "Note des capacités / références", "Bilan / chiffre d'affaires", "RIB"]
    for source in (n, t):
        for rub in ordre:
            for m in RUBRIQUES[rub][2]:
                motif = r"\b" + re.escape(m) + r"\b" if len(m) <= 5 else re.escape(m)
                if re.search(motif, source):
                    return rub
    return "Autre pièce"


def nom_conforme(numero: int, court: str, suffixe: str = "", client: str = "", ext: str = ".pdf") -> str:
    """Ex. 04_Kbis_MGE.pdf — 30 caractères maximum, sans accent, espace ni caractère spécial."""
    def propre(s):
        s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
        return re.sub(r"_+", "_", re.sub(r"[^A-Za-z0-9]+", "_", s)).strip("_")
    morceaux = [f"{numero:02d}", propre(court)]
    if suffixe:
        morceaux.append(propre(suffixe))
    if client:
        morceaux.append(propre(client)[:10])
    base = "_".join(m for m in morceaux if m)
    return base[:LIMITE_NOM - len(ext)].rstrip("_") + ext


@dataclass
class PieceDepot:
    nom: str
    data: bytes
    texte: str = ""
    rubrique: str = "Autre pièce"
    inclure: bool = True
    nom_final: str = ""
    alertes: list = field(default_factory=list)

    @property
    def empreinte(self) -> str:
        return hashlib.md5(self.data).hexdigest()

    @property
    def taille(self) -> int:
        return len(self.data)

    @property
    def est_pdf(self) -> bool:
        return self.data[:5] == b"%PDF-"


# ---------- conversion et redressement ----------
def image_vers_pdf(nom: str, data: bytes) -> bytes:
    from PIL import Image, ImageOps
    if nom.lower().endswith(".heic"):
        import pillow_heif
        pillow_heif.register_heif_opener()
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    if max(im.size) > 2400:  # réduit le poids sans perdre la lisibilité
        r = 2400 / max(im.size)
        im = im.resize((int(im.width * r), int(im.height * r)))
    out = io.BytesIO()
    im.save(out, "PDF", resolution=150)
    return out.getvalue()


def vers_pdf(nom: str, data: bytes) -> tuple:
    """Renvoie (pdf, alerte). Les .docx ne sont convertis que si LibreOffice est présent."""
    bas = nom.lower()
    if data[:5] == b"%PDF-":
        return data, ""
    if bas.endswith((".jpg", ".jpeg", ".png", ".heic", ".tif", ".tiff", ".bmp", ".webp")):
        try:
            return image_vers_pdf(nom, data), "Photo convertie en PDF."
        except Exception as exc:
            return None, f"Conversion de l'image impossible : {exc}"
    if bas.endswith((".docx", ".doc")):
        from formulaires import soffice
        import subprocess, tempfile
        from pathlib import Path
        prog = soffice()
        if not prog:
            return None, "Fichier Word : ouvre-le dans Pages puis Exporter → PDF, et redépose le PDF."
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / ("piece" + Path(bas).suffix)
            src.write_bytes(data)
            subprocess.run([prog, "--headless", "--convert-to", "pdf", "--outdir", d, str(src)],
                           capture_output=True, timeout=120)
            out = Path(d) / "piece.pdf"
            return (out.read_bytes(), "Word converti en PDF.") if out.exists() else (None, "Conversion Word impossible.")
    return None, "Format non accepté par les plateformes : dépose un PDF."


MOTS_FR = set("le la les de des du et en un une pour par sur dans est sont au aux avec ou que qui ne pas "
               "travaux entreprise date article marche selon son ses ce cette".split())


def _score_fr(texte: str) -> int:
    return sum(1 for m in re.findall(r"[a-z]+", _plat(texte)) if m in MOTS_FR)


def _angle_page(img) -> int:
    """Angle à appliquer (0, 90, 180, 270) : celui qui donne le plus de mots français lisibles."""
    import pytesseract
    meilleur, score0 = 0, _score_fr(pytesseract.image_to_string(img, lang="fra"))
    if score0 >= 25:
        return 0
    meilleur_score = score0
    for angle in (180, 90, 270):
        s = _score_fr(pytesseract.image_to_string(img.rotate(angle, expand=True), lang="fra"))
        if s > meilleur_score * 1.5 + 5:
            meilleur, meilleur_score = angle, s
            if s >= 25:
                break
    return meilleur


def redresser(pdf: bytes) -> tuple:
    """Tourne les pages scannées à l'envers ou de côté. Renvoie (pdf, nb de pages tournées)."""
    try:
        from pdf2image import convert_from_bytes
        from pypdf import PdfReader, PdfWriter
        from extraction import _configurer_tesseract
        _configurer_tesseract()
        lecteur = PdfReader(io.BytesIO(pdf))
        if len(lecteur.pages) > 20:
            return pdf, 0
        images = convert_from_bytes(pdf, dpi=100)
        ecrivain, tournees = PdfWriter(), 0
        for page, img in zip(lecteur.pages, images):
            angle = _angle_page(img.convert("L"))
            if angle:
                # PIL tourne dans le sens antihoraire, le PDF dans le sens horaire
                page.rotate((360 - angle) % 360)
                tournees += 1
            ecrivain.add_page(page)
        if not tournees:
            return pdf, 0
        out = io.BytesIO()
        ecrivain.write(out)
        return out.getvalue(), tournees
    except Exception:
        return pdf, 0


def fusionner(pdfs: list) -> bytes:
    from pypdf import PdfReader, PdfWriter
    w = PdfWriter()
    for data in pdfs:
        for page in PdfReader(io.BytesIO(data)).pages:
            w.add_page(page)
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


def nb_pages(pdf: bytes) -> int:
    try:
        from pypdf import PdfReader
        return len(PdfReader(io.BytesIO(pdf)).pages)
    except Exception:
        return 0


# ---------- doublons ----------
def _signature(texte: str) -> str:
    return re.sub(r"[^a-z0-9]", "", _plat(texte))[:4000]


def doublons(pieces: list) -> list:
    """Groupes d'indices de pièces identiques ou quasi identiques (même document scanné deux fois)."""
    groupes, vus = [], set()
    sig = [_signature(p.texte) for p in pieces]
    for i, a in enumerate(pieces):
        if i in vus:
            continue
        groupe = [i]
        for j in range(i + 1, len(pieces)):
            if j in vus:
                continue
            b = pieces[j]
            meme = a.empreinte == b.empreinte
            if not meme and len(sig[i]) > 300 and len(sig[j]) > 300:
                meme = difflib.SequenceMatcher(None, sig[i], sig[j], autojunk=False).quick_ratio() > 0.93 and \
                    difflib.SequenceMatcher(None, sig[i][:1500], sig[j][:1500]).ratio() > 0.85
            if meme:
                groupe.append(j)
                vus.add(j)
        if len(groupe) > 1:
            groupes.append(groupe)
    return groupes


# ---------- numérotation et archive ----------
def numeroter(pieces: list, client: str = "") -> None:
    """Donne à chaque pièce incluse un nom conforme, dans l'ordre des rubriques."""
    incluses = sorted((p for p in pieces if p.inclure), key=lambda p: (RUBRIQUES.get(p.rubrique, (20,))[0], p.nom))
    compte = {}
    for p in incluses:
        compte[p.rubrique] = compte.get(p.rubrique, 0) + 1
    rang = {}
    for p in incluses:
        num, court, _ = RUBRIQUES.get(p.rubrique, RUBRIQUES["Autre pièce"])
        rang[p.rubrique] = rang.get(p.rubrique, 0) + 1
        suffixe = str(rang[p.rubrique]) if compte[p.rubrique] > 1 else ""
        p.nom_final = nom_conforme(num, court, suffixe, client if not suffixe else "")


def archive(pieces: list) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in pieces:
            if p.inclure and p.nom_final:
                z.writestr(p.nom_final, p.data)
    return out.getvalue()


def liste_pieces(pieces: list) -> list:
    return [{"N°": p.nom_final[:2], "Fichier à déposer": p.nom_final, "Pièce": p.rubrique,
             "Pages": nb_pages(p.data) if p.est_pdf else "", "Taille": f"{p.taille / 1_000_000:.1f} Mo".replace(".", ",")}
            for p in sorted(pieces, key=lambda p: p.nom_final) if p.inclure and p.nom_final]


def verifier(pieces: list) -> list:
    """Alertes de forme avant dépôt."""
    alertes = []
    for p in pieces:
        if not p.inclure:
            continue
        if not p.est_pdf:
            alertes.append(("erreur", f"{p.nom} n'est pas un PDF."))
        if p.taille > TAILLE_ALERTE:
            alertes.append(("attention", f"{p.nom_final or p.nom} pèse {p.taille / 1_000_000:.0f} Mo : dépôt lent, "
                                          "compresse ou rescanne en qualité moyenne."))
        if p.nom_final and len(p.nom_final) > LIMITE_NOM:
            alertes.append(("erreur", f"Nom trop long : {p.nom_final}"))
        if p.est_pdf and nb_pages(p.data) == 0:
            alertes.append(("erreur", f"{p.nom} semble vide ou abîmé : ouvre-le pour vérifier."))
    return alertes
