"""Contrôles de cohérence avant dépôt : les pièges repérés à la main sur la candidature MGE / EDM.

Chaque contrôle renvoie (niveau, titre, détail) : niveau = "bloquant", "attention" ou "info".
Les contrôles signalent ; ils ne corrigent rien. La décision reste au responsable du dossier.
"""

import re
import unicodedata
from datetime import date, datetime

MOIS = {"janvier": 1, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6, "juillet": 7, "aout": 8,
        "septembre": 9, "octobre": 10, "novembre": 11, "decembre": 12}


def _plat(t: str) -> str:
    t = (t or "").replace("’", "'")
    return unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()


def montant(texte) -> float | None:
    """« 456 782 € », « 233 657,30 € », « 98 409 » → nombre. None si illisible."""
    t = str(texte or "").replace("\xa0", " ").replace(" ", " ")
    m = re.search(r"\d[\d .]*(?:,\d{1,2})?", t)
    if not m:
        return None
    brut = m.group(0).replace(" ", "")
    if "," in brut:
        brut = brut.replace(".", "").replace(",", ".")
    elif brut.count(".") >= 1 and len(brut.split(".")[-1]) == 3:
        brut = brut.replace(".", "")
    try:
        return float(brut)
    except ValueError:
        return None


def annee(texte) -> int | None:
    m = re.search(r"(19|20)\d{2}", str(texte or ""))
    return int(m.group(0)) if m else None


def dates(texte: str) -> list:
    """Toutes les dates d'un texte (formats 05/11/2026, 5-11-26, 5 novembre 2026)."""
    res, t = [], _plat(texte)
    for j, m, a in re.findall(r"\b(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2,4})\b", t):
        a = int(a) + (2000 if len(a) == 2 else 0)
        try:
            res.append(date(a, int(m), int(j)))
        except ValueError:
            pass
    for j, mois, a in re.findall(r"\b(\d{1,2}) (" + "|".join(MOIS) + r") (\d{4})", t):
        try:
            res.append(date(int(a), MOIS[mois], int(j)))
        except ValueError:
            pass
    return res


def _date_fr(texte) -> date | None:
    d = dates(str(texte or ""))
    return d[0] if d else None


# ---------- contrôles ----------
def ca_et_references(structure: dict) -> list:
    """Le montant des références d'une année ne devrait pas dépasser le chiffre d'affaires de cette année."""
    ca = {}
    for l in structure.get("chiffres", []):
        a, v = annee(l.get("Exercice")), montant(l.get("CA global HT"))
        if a and v:
            ca[a] = v
    refs = {}
    for l in structure.get("references", []):
        a, v = annee(l.get("Année")), montant(l.get("Montant HT"))
        if a and v:
            refs[a] = refs.get(a, 0) + v
    res = []
    for a, total in sorted(refs.items()):
        if a in ca and total > ca[a] * 1.05:
            res.append(("attention", f"Références {a} supérieures au chiffre d'affaires {a}",
                        f"Les références datées de {a} totalisent {total:,.0f} € alors que le chiffre d'affaires "
                        f"{a} est de {ca[a]:,.0f} €. Les dates sont sans doute des dates de notification : "
                        "intitule la colonne « Année de notification » ou indique l'année de réalisation."
                        .replace(",", " ")))
    return res


def references_avant_creation(structure: dict) -> list:
    creation = _date_fr(structure.get("identite", {}).get("Date de création"))
    if not creation:
        return []
    avant = [l for l in structure.get("references", []) if (annee(l.get("Année")) or 9999) < creation.year]
    if not avant:
        return []
    return [("attention", f"{len(avant)} référence(s) antérieure(s) à la création de l'entreprise",
             f"L'entreprise a été créée le {creation:%d/%m/%Y}. Ces références ont été réalisées par une autre "
             "structure ou par le dirigeant : ne les présente pas comme des références de l'entreprise.")]


def assurance(pieces: dict, texte_rc: str) -> list:
    """pieces : {nom: texte}. Le RC demande une responsabilité civile, mais on n'a qu'une décennale ?"""
    rc = _plat(texte_rc)
    if "responsabilite civile" not in rc:
        return []
    textes = [_plat(t) for t in pieces.values()]
    a_rc = any("responsabilite civile" in t and ("attestation" in t or "assur" in t) for t in textes)
    a_dec = any("decennale" in t for t in textes)
    if a_rc:
        return []
    if a_dec:
        return [("attention", "Assurance : décennale seulement",
                 "Le règlement demande une attestation de responsabilité civile professionnelle. La décennale "
                 "est une autre assurance : demande l'attestation RC pro en cours de validité.")]
    return [("bloquant", "Attestation d'assurance absente",
             "Le règlement demande une attestation de responsabilité civile professionnelle.")]


def validites(pieces: dict, date_limite: date | None) -> list:
    """Repère les dates de fin de validité dépassées (habilitations, assurances, attestations)."""
    ref = date_limite or date.today()
    res = []
    motifs = r"(valable jusqu.?au|valide jusqu.?au|validite|fin de validite|date d'expiration|expire le|echeance|" \
             r"periode du .{0,25} au|jusqu.?au)"
    for nom, texte in pieces.items():
        t = _plat(texte)
        for m in re.finditer(motifs, t):
            fenetre = t[m.end(): m.end() + 60]
            ds = dates(fenetre)
            if ds and ds[0] < ref:
                res.append(("attention", f"Date dépassée dans {nom}",
                            f"« …{texte_extrait(t, m.start())}… » : {ds[0]:%d/%m/%Y}, avant le "
                            f"{ref:%d/%m/%Y}. Vérifie si la pièce est encore valable."))
                break
    return res


def texte_extrait(t: str, pos: int) -> str:
    return re.sub(r"\s+", " ", t[max(0, pos - 10): pos + 70]).strip()


def kbis_recent(pieces: dict, date_limite: date | None) -> list:
    ref = date_limite or date.today()
    for nom, texte in pieces.items():
        t = _plat(texte)
        if "kbis" not in _plat(nom) and "extrait kbis" not in t and "immatriculation principale" not in t:
            continue
        ds = [d for d in dates(texte) if d <= date.today()]
        if not ds:
            return [("info", "Kbis : date non lue", "Vérifie que le Kbis a moins de 3 mois.")]
        recent = max(ds)
        age = (ref - recent).days
        if age > 92:
            return [("bloquant", "Kbis de plus de 3 mois",
                     f"Date la plus récente lue sur le Kbis : {recent:%d/%m/%Y} ({age} jours avant la date limite). "
                     "Demande un Kbis récent.")]
        return [("info", "Kbis récent", f"Daté du {recent:%d/%m/%Y}.")]
    return []


def luhn(n: str) -> bool:
    """Un SIRET valide respecte la clé de Luhn : écarte les chiffres mal lus par la reconnaissance de texte."""
    total = 0
    for i, c in enumerate(reversed(n)):
        d = int(c) * (2 if i % 2 else 1)
        total += d - 9 if d > 9 else d
    return total % 10 == 0


def identite(structure: dict, pieces: dict) -> list:
    """Nom, adresse ou SIRET différents d'une pièce à l'autre (ex. fiche fournisseur ancienne chez l'acheteur)."""
    ident = structure.get("identite", {})
    siret = re.sub(r"\D", "", str(ident.get("SIRET") or ""))
    nom = _plat(ident.get("Raison sociale") or "")
    mots_nom = [m for m in re.findall(r"[a-z]{4,}", nom) if m not in ("sarl", "societe")]
    res = []
    for p, texte in pieces.items():
        t = _plat(texte)
        brut = re.sub(r"[ .]", "", t)
        autres = {x for x in re.findall(r"\b\d{14}\b", brut) if luhn(x)} - {siret}
        if siret and autres and siret[:9] not in brut:
            res.append(("attention", f"SIRET différent dans {p}",
                        f"SIRET lu : {', '.join(sorted(autres))[:60]} — fiche client : {siret}."))
        if mots_nom and siret and siret[:9] in brut and not all(m in t for m in mots_nom[:2]):
            res.append(("info", f"Nom différent dans {p}",
                        "Le SIREN correspond, mais la raison sociale n'apparaît pas telle quelle. "
                        "Vérifie l'orthographe ou la mise à jour de la fiche chez l'acheteur."))
    return res


def mayotte(structure: dict) -> list:
    adr = str(structure.get("identite", {}).get("Adresse du siège") or "")
    if re.search(r"\b976\d{2}\b", adr):
        return [("info", "Entreprise à Mayotte : pas de TVA",
                 "Montants HT = TTC (article 294 du CGI). Indique « TVA non applicable » à côté des montants.")]
    return []


def tous(structure: dict, pieces: dict, texte_rc: str = "", date_limite: date | None = None,
         pieces_admin: dict | None = None) -> list:
    """pieces_admin : pièces administratives (Kbis, assurance, attestations, commandes) pour le contrôle d'identité."""
    res = []
    for f in (lambda: ca_et_references(structure), lambda: references_avant_creation(structure),
              lambda: assurance(pieces, texte_rc), lambda: validites(pieces, date_limite),
              lambda: kbis_recent(pieces, date_limite),
              lambda: identite(structure, pieces if pieces_admin is None else pieces_admin),
              lambda: mayotte(structure)):
        try:
            res.extend(f())
        except Exception as exc:  # un contrôle en échec ne doit pas bloquer les autres
            res.append(("info", "Contrôle non réalisé", str(exc)))
    ordre = {"bloquant": 0, "attention": 1, "info": 2}
    return sorted(res, key=lambda r: ordre[r[0]])


def date_limite_depuis(texte) -> date | None:
    d = _date_fr(texte)
    return d
