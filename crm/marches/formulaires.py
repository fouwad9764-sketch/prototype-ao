"""Remplissage automatique des formulaires officiels DC1 et DC2 fournis par l'acheteur.

Principe (celui appliqué à la main pour la candidature MGE / EDM) :
- on part du fichier de l'acheteur (.docx ; un .doc est converti si LibreOffice est disponible) ;
- on repère chaque rubrique par son libellé officiel (modèle du ministère, version 2019) ;
- on écrit la réponse dans le paragraphe vide qui suit, en gras bleu ;
- on coche les cases utiles (cases Word « anciennes », cases modernes ou symboles ☐) ;
- tout ce qui manque est écrit [À COMPLÉTER …] et surligné en jaune ;
- un rapport liste ce qui a été rempli et ce qui n'a pas été trouvé.
Rien n'est inventé : seules les données de la fiche client et les choix de l'utilisateur sont écrits.
"""

import html
import io
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

# Un paragraphe Word complet, ou vide et écrit en forme courte (<w:p/> ou <w:p w:rsidR="…"/>).
_P = re.compile(r"<w:p(?:\s[^>]*?)?/>|<w:p(?:\s[^>]*)?>.*?</w:p>", re.S)


# ---------- outils XML ----------
def _norm(t: str) -> str:
    t = html.unescape(t).replace("’", "'").replace("\xa0", " ").replace(" ", " ")
    t = t.replace("–", "-").replace("—", "-")
    return re.sub(r"\s+", " ", t).strip().lower()


def _texte(p: str) -> str:
    return html.unescape("".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", p)))


def _paras(x: str) -> list:
    return [(m.start(), m.end(), m.group(0)) for m in _P.finditer(x)]


def _runs(contenu: str, taille: int = 20) -> str:
    out = []
    for m in re.split(r"(\[À [^\]]+\])", contenu):
        if not m:
            continue
        hl = '<w:highlight w:val="yellow"/>' if m.startswith("[À ") else ""
        out.append('<w:r><w:rPr><w:rFonts w:ascii="Arial" w:hAnsi="Arial" w:cs="Arial"/><w:b/>%s'
                   '<w:color w:val="1F3864"/><w:sz w:val="%d"/><w:szCs w:val="%d"/></w:rPr>'
                   '<w:t xml:space="preserve">%s</w:t></w:r>' % (hl, taille, taille, escape(m)))
    return "".join(out)


def _ecrire(p: str, contenu: str) -> str:
    if p.endswith("/>"):  # paragraphe vide en forme courte
        p = p[:-2].rstrip() + "></w:p>"
    m = re.match(r"(<w:p[^>]*>)(\s*<w:pPr>.*?</w:pPr>)?", p, re.S)
    return m.group(1) + (m.group(2) or "") + _runs(contenu) + "</w:p>"


def _cocher(p: str, rang: int = 0) -> tuple:
    """Coche la case n° rang du paragraphe. Renvoie (paragraphe, réussi)."""
    if "<w:checkBox>" in p or "<w:checkBox " in p:
        parts = re.split(r"(<w:checkBox[ >])", p)
        # parts : [avant, balise, contenu, balise, contenu…]
        idx = 2 + 2 * rang
        if idx >= len(parts):
            return p, False
        fin = parts[idx].index("</w:checkBox>")
        inner = re.sub(r"<w:default[^>]*/>|<w:checked[^>]*/>", "", parts[idx][:fin])
        inner = re.sub(r"<w:sizeAuto>\s*</w:sizeAuto>", "<w:sizeAuto/>", inner)
        parts[idx] = inner + '<w:default w:val="1"/><w:checked/>' + parts[idx][fin:]
        return "".join(parts), True
    if "w14:checkbox" in p:
        n = [0]

        def rep(m):
            if n[0] == rang:
                n[0] += 1
                return m.group(0).replace('w14:val="0"', 'w14:val="1"')
            n[0] += 1
            return m.group(0)
        p2 = re.sub(r"<w14:checked [^>]*/>", rep, p)
        p2 = p2.replace("☐", "☒", 1)
        return p2, p2 != p
    if "☐" in p or "" in p or "" in p:
        for car in ("☐", "", ""):
            if car in p:
                return p.replace(car, "☒", 1), True
    return p, False


class _Doc:
    def __init__(self, xml: str):
        self.x = xml
        self.ops = {}          # index -> ("w", texte) | ("c", [rangs])
        self.rapport = []

    @property
    def ps(self):
        return getattr(self, "_ps", None) or self._calc()

    def _calc(self):
        self._ps = _paras(self.x)
        self._t = [_norm(_texte(p)) for _, _, p in self._ps]
        return self._ps

    def chercher(self, *mots, apres: int = -1, contient_case: bool = False, max_len: int = 10_000) -> int:
        self.ps
        for i, t in enumerate(self._t):
            if i <= apres or len(t) > max_len:
                continue
            if all(_norm(m) in t for m in mots):
                if contient_case and not self._a_case(i):
                    continue
                return i
        return -1

    def _a_case(self, i: int) -> bool:
        p = self._ps[i][2]
        return any(k in p for k in ("<w:checkBox", "w14:checkbox", "☐", "", ""))

    def vides_apres(self, i: int, n: int = 1, sauter_notes: bool = True) -> list:
        res, j = [], i + 1
        while j < len(self._ps) and len(res) < n:
            t = self._t[j]
            if not t and j not in self.ops:
                res.append(j)
            elif res:
                break
            elif t and not (sauter_notes and t.startswith("(")):
                break
            j += 1
        return res

    def remplir_apres(self, libelle: str, valeur: str, *mots, apres: int = -1, max_len: int = 400) -> int:
        i = self.chercher(*(mots or (libelle,)), apres=apres, max_len=max_len)
        if i < 0:
            self.rapport.append(("absent", f"Rubrique introuvable : {libelle}"))
            return -1
        v = self.vides_apres(i, 1)
        if not v:
            self.rapport.append(("absent", f"Pas de ligne vide après : {libelle}"))
            return i
        self.ops[v[0]] = ("w", valeur)
        self.rapport.append(("ok" if "[À " not in valeur else "a_completer", f"{libelle} : {valeur}"))
        return i

    def remplir_lignes(self, libelle: str, lignes: list, *mots, apres: int = -1) -> None:
        i = self.chercher(*mots, apres=apres, max_len=600)
        if i < 0:
            self.rapport.append(("absent", f"Rubrique introuvable : {libelle}"))
            return
        vides = self.vides_apres(i, len(lignes))
        for j, l in zip(vides, lignes):
            self.ops[j] = ("w", l)
        if not vides:
            self.rapport.append(("absent", f"Pas de place pour : {libelle}"))
            return
        if len(vides) < len(lignes):
            self.ops[vides[-1]] = ("w", " ".join(lignes[len(vides) - 1:]))
        self.rapport.append(("ok", f"{libelle} : {len(lignes)} ligne(s)"))

    def cocher(self, libelle: str, *mots, rangs=(0,), apres: int = -1) -> None:
        i = self.chercher(*mots, apres=apres, contient_case=True)
        if i < 0:
            self.rapport.append(("absent", f"Case introuvable : {libelle}"))
            return
        self.ops[i] = ("c", list(rangs))
        self.rapport.append(("ok", f"Case cochée : {libelle}"))

    def ecrire_index(self, i: int, valeur: str) -> None:
        self.ops[i] = ("w", valeur)

    def appliquer(self) -> str:
        x, ps = self.x, self.ps
        for i in sorted(self.ops, reverse=True):
            a, b, p = ps[i]
            k, v = self.ops[i]
            if k == "w":
                np_ = _ecrire(p, v)
            else:
                np_ = p
                for r in v:
                    np_, ok = _cocher(np_, r)
                    if not ok:
                        self.rapport.append(("absent", f"Case non cochée (format inconnu) : {_texte(p)[:60]}"))
            x = x[:a] + np_ + x[b:]
        return x


# ---------- conversion .doc ----------
def soffice() -> str | None:
    return shutil.which("soffice") or shutil.which("libreoffice")


def vers_docx(nom: str, data: bytes) -> bytes:
    """Renvoie un .docx. Un .doc est converti si LibreOffice est installé sur le serveur."""
    if nom.lower().endswith(".docx"):
        return data
    prog = soffice()
    if not prog:
        raise ValueError("Ce formulaire est au format .doc (ancien Word). Ouvre-le dans Pages, puis "
                         "Exporter → Word (.docx), et dépose le .docx ici.")
    with tempfile.TemporaryDirectory() as d:
        src = Path(d) / "formulaire.doc"
        src.write_bytes(data)
        subprocess.run([prog, "--headless", "--convert-to", "docx", "--outdir", d, str(src)],
                       capture_output=True, timeout=120)
        out = Path(d) / "formulaire.docx"
        if not out.exists():
            raise ValueError("Conversion du .doc impossible. Exporte-le en .docx depuis Pages.")
        return out.read_bytes()


def _reecrire(docx: bytes, xml: str) -> bytes:
    src = zipfile.ZipFile(io.BytesIO(docx))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for item in src.infolist():
            if item.filename.endswith("/"):
                continue
            data = xml.encode("utf-8") if item.filename == "word/document.xml" else src.read(item.filename)
            z.writestr(item, data)
    return out.getvalue()


def _xml(docx: bytes) -> str:
    return zipfile.ZipFile(io.BytesIO(docx)).read("word/document.xml").decode("utf-8")


# ---------- données du candidat ----------
def donnees_depuis_fiche(structure: dict) -> dict:
    """Prépare les réponses à partir de la fiche client (rien n'est inventé)."""
    ident = structure.get("identite", {})
    ac = lambda v, quoi: (str(v).strip() if str(v or "").strip() else f"[À COMPLÉTER : {quoi}]")
    siret = re.sub(r"\D", "", str(ident.get("SIRET") or ""))
    chiffres = [l for l in structure.get("chiffres", []) if str(l.get("CA global HT") or "").strip()]
    chiffres = sorted(chiffres, key=lambda l: str(l.get("Exercice")))[-3:]
    return {
        "nom": ac(ident.get("Raison sociale"), "raison sociale"),
        "adresse": ac(ident.get("Adresse du siège"), "adresse"),
        "email": ac(ident.get("E-mail de contact"), "adresse électronique"),
        "tel": ac(ident.get("Téléphone"), "téléphone"),
        "siret": (f"{siret[:3]} {siret[3:6]} {siret[6:9]} {siret[9:]}" if len(siret) == 14
                  else ac(ident.get("SIRET"), "SIRET")),
        "forme": ac(ident.get("Forme juridique"), "forme juridique"),
        "registre": (f"Inscrite au Registre du commerce et des sociétés sous le n° {siret[:3]} {siret[3:6]} "
                     f"{siret[6:9]} (extrait Kbis joint)." if len(siret) == 14
                     else "[À COMPLÉTER : n° d'inscription au registre]"),
        "date_creation": ident.get("Date de création") or "",
        "exercices": [{"Exercice": str(l.get("Exercice")), "Du": f"01/01/{l.get('Exercice')}",
                       "Au": f"31/12/{l.get('Exercice')}", "CA global HT": str(l.get("CA global HT")),
                       "Part du marché (%)": ""} for l in chiffres],
    }


# ---------- DC1 ----------
def remplir_dc1(docx: bytes, d: dict) -> tuple:
    """d : nom, adresse, email, tel, siret, lots ('unique'|'tous'|'lot'), lot_txt."""
    doc = _Doc(_xml(docx))
    lots = d.get("lots", "unique")
    if lots == "unique":
        doc.cocher("candidature pour le marché", "pour le marché", "non allotissement")
    elif lots == "tous":
        doc.cocher("candidature pour tous les lots", "pour tous les lots")
    else:
        doc.cocher("candidature pour un ou des lots", "pour le lot n°")
        i = doc.chercher("pour le lot n°")
        v = doc.vides_apres(i, 1) if i >= 0 else []
        if v:
            doc.ecrire_index(v[0], f"Lot(s) : {d.get('lot_txt') or '[À COMPLÉTER : n° de lot]'}")
    doc.cocher("candidat seul", "le candidat se présente seul")
    seul = doc.chercher("le candidat se présente seul")
    doc.remplir_apres("Nom et dénomination", d["nom"], "nom commercial et dénomination sociale", apres=seul)
    doc.remplir_apres("Adresse", d["adresse"], "adresses postale et du siège", apres=seul)
    doc.remplir_apres("Adresse électronique", d["email"], "adresse électronique", apres=seul, max_len=40)
    doc.remplir_apres("Téléphone", d["tel"], "numéros de téléphone", apres=seul, max_len=60)
    doc.remplir_apres("SIRET", d["siret"], "numéro siret", apres=seul)
    doc.cocher("déclaration sur l'honneur (exclusions)", "afin d'attester que le candidat")
    doc.cocher("capacités : DC2 et documents", "le formulaire dc2", rangs=(0, 1))
    return _reecrire(docx, doc.appliquer()), doc.rapport


# ---------- DC2 ----------
def remplir_dc2(docx: bytes, d: dict) -> tuple:
    """d : nom, adresse, email, tel, siret, forme, registre, pme (bool), exercices (≤3 lignes :
    Du, Au, CA global HT, Part du marché (%)), date_creation, f2 (lignes), g1 (lignes), assurance (bool)."""
    doc = _Doc(_xml(docx))
    c1 = doc.chercher("c1 - cas général")
    doc.remplir_apres("Nom et dénomination", d["nom"], "nom commercial et dénomination sociale",
                      "exécutera la prestation :", apres=c1, max_len=140)
    doc.remplir_apres("Adresse", d["adresse"], "adresses postale et du siège", apres=c1)
    doc.remplir_apres("Adresse électronique", d["email"], "adresse électronique", apres=c1, max_len=40)
    doc.remplir_apres("Téléphone", d["tel"], "numéros de téléphone", apres=c1, max_len=60)
    doc.remplir_apres("SIRET", d["siret"], "numéro siret", apres=c1)
    doc.remplir_apres("Forme juridique", d["forme"], "forme juridique du candidat", apres=c1)
    if d.get("pme") is not None:
        q = doc.chercher("micro, une petite ou une moyenne")
        if q >= 0:
            mot = "oui" if d["pme"] else "non"
            j = next((k for k in range(q + 1, min(q + 6, len(doc.ps)))
                      if doc._a_case(k) and doc._t[k].startswith(mot)), -1)
            if j >= 0:
                doc.ops[j] = ("c", [0])
                doc.rapport.append(("ok", f"Case cochée : PME = {mot}"))
            else:
                doc.rapport.append(("absent", "Case PME introuvable"))
    doc.remplir_apres("Registre professionnel (E1)", d["registre"], "e1 - renseignements sur l'inscription")

    # F1 : tableau des chiffres d'affaires
    ex = (d.get("exercices") or [])[:3]
    _remplir_tableau_ca(doc, ex, d.get("date_creation", ""))

    if d.get("f2"):
        doc.remplir_lignes("Autres informations financières (F2)", d["f2"], "f2 - autres informations")
    if d.get("assurance"):
        doc.cocher("assurance décennale (F3)", "en cochant cette case, le candidat déclare qu'il aura souscrit")
    if d.get("g1"):
        doc.remplir_lignes("Capacités techniques (G1)", d["g1"], "g1 - le candidat ne fournit")
    return _reecrire(docx, doc.appliquer()), doc.rapport


def _remplir_tableau_ca(doc: _Doc, ex: list, date_creation: str) -> None:
    x = doc.x
    i_ca = doc.chercher("chiffre d'affaires global")
    if i_ca < 0:
        doc.rapport.append(("absent", "Tableau des chiffres d'affaires introuvable"))
        return
    a = doc.ps[i_ca][0]
    debut, fin = x.rfind("<w:tbl>", 0, a), x.find("</w:tbl>", a)
    lignes = re.findall(r"<w:tr[ >].*?</w:tr>", x[debut:fin], re.S)
    pos = debut
    index_par_debut = {p[0]: k for k, p in enumerate(doc.ps)}
    rangs = []
    for tr in lignes:
        s = x.find(tr, pos)
        pos = s + len(tr)
        cellules = []
        cpos = s
        for tc in re.findall(r"<w:tc>.*?</w:tc>", tr, re.S):
            cs = x.find(tc, cpos)
            cpos = cs + len(tc)
            ids = [k for k, p in enumerate(doc.ps) if cs <= p[0] < cs + len(tc)]
            cellules.append(ids)
        rangs.append(cellules)
    for cellules in rangs:
        if len(cellules) < 2 or not cellules[0] and not cellules[1]:
            continue
        entete = doc._t[cellules[1][0]] if cellules[1] else ""
        lib = doc._t[cellules[0][0]] if cellules[0] else ""
        for col, ids in enumerate(cellules[1:4]):
            if col >= len(ex) or not ids:
                continue
            e = ex[col]
            if "exercice" in entete:
                doc.ecrire_index(ids[0], f"Exercice du {e.get('Du') or '…'} au {e.get('Au') or '…'}")
            elif "chiffre d'affaires global" in lib:
                cible = next((k for k in ids if not doc._t[k]), ids[0])
                doc.ecrire_index(cible, f"{e.get('CA global HT')} €" if e.get("CA global HT") else "n.c.")
            elif "part du chiffre" in lib:
                cible = next((k for k in ids if not doc._t[k]), ids[0])
                doc.ecrire_index(cible, str(e.get("Part du marché (%)") or "n.c."))
    if ex:
        doc.rapport.append(("ok", f"Chiffres d'affaires : {len(ex)} exercice(s)"))
    if date_creation:
        j = doc.chercher("date à laquelle l'opérateur économique a été créé")
        if j >= 0:
            k = next((m for m in range(j + 1, min(j + 4, len(doc.ps))) if "…" in doc._t[m] or "...." in doc._t[m]
                      or not doc._t[m]), -1)
            if k >= 0:
                doc.ecrire_index(k, date_creation)
                doc.rapport.append(("ok", f"Date de création : {date_creation}"))
