"""Import de la liste des clients depuis un tableau (.xlsx ou .csv).

Le tableau a une ligne par client. Les colonnes sont reconnues par leur titre (sans tenir compte
des accents ni des majuscules) : Client, Activité, Contact, SIRET, Effectif, Zone d'intervention,
Mots-clés de veille, Statut des infos, Ce qui manque. Les autres colonnes sont ignorées.

Rien n'est écrasé : une case déjà remplie dans l'appli garde sa valeur.
"""

import io
import re

import pandas as pd

from veille import mots_cles, sans_accents

# titre normalisé (début) -> clé interne
COLONNES = {
    "client": "nom", "raison sociale": "nom", "entreprise": "nom",
    "statut": "statut", "activite": "activite", "contact": "contact", "siret": "siret",
    "effectif": "effectif", "zone": "zone", "mots-cles": "mots_cles", "mots cles": "mots_cles",
    "ce qui manque": "manque", "ca n-1": "ca1", "ca n-2": "ca2", "ca n-3": "ca3",
}
# clé interne -> champ de la fiche client (identité)
VERS_IDENTITE = {"nom": "Raison sociale", "activite": "Activité principale", "siret": "SIRET",
                 "effectif": "Effectif total", "zone": "Zone d'intervention"}
TEXTES_VIDES = ("a demander", "a preciser", "a verifier", "a valider", "a definir", "nan", "none")


def _cle(titre: str):
    t = sans_accents(titre)
    return next((v for k, v in COLONNES.items() if t.startswith(k)), None)


def _valeur(v) -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    texte = str(v).strip().lstrip("'")
    return "" if sans_accents(texte).startswith(TEXTES_VIDES) else texte


def lire_tableau(contenu: bytes, nom_fichier: str) -> list:
    """[{nom, activite, contact, siret, …}] une entrée par ligne de client."""
    if nom_fichier.lower().endswith(".csv"):
        texte = contenu.decode("utf-8-sig", errors="replace")
        sep = ";" if texte.count(";") > texte.count(",") else ","
        df = pd.read_csv(io.StringIO(texte), sep=sep, dtype=str)
    else:
        df = pd.read_excel(io.BytesIO(contenu), dtype=object)
    correspondance = {c: _cle(str(c)) for c in df.columns}
    if "nom" not in correspondance.values():
        raise ValueError("Colonne « Client » introuvable dans le tableau.")
    lignes = []
    for _, ligne in df.iterrows():
        entree = {}
        for col, cle in correspondance.items():
            if cle and cle not in entree:
                brut = ligne[col]
                if cle in ("statut", "manque"):  # gardés tels quels (« À demander » est un statut)
                    entree[cle] = "" if brut is None or (isinstance(brut, float) and pd.isna(brut)) else str(brut).strip()
                else:
                    entree[cle] = _valeur(brut)
        if entree.get("nom"):
            entree["nom"] = re.sub(r"\s+", " ", entree["nom"]).strip()
            lignes.append(entree)
    return lignes


def separer_contact(contact: str) -> tuple:
    """« +262 639 27 54 15 / mge@x.com » -> (téléphone, e-mail)."""
    mail = re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", contact or "")
    tel = re.search(r"\+?\d[\d .]{7,}\d", contact or "")
    return (tel.group(0).strip() if tel else ""), (mail.group(0) if mail else "")


def appliquer(contenu: dict, entree: dict, structure_vide) -> tuple:
    """Complète le contenu d'un client (fiche + veille) sans rien écraser. Renvoie (contenu, nb champs ajoutés)."""
    structure = contenu.get("structure") or structure_vide()
    ident = structure.setdefault("identite", {})
    ajouts = 0
    valeurs = {VERS_IDENTITE[k]: v for k, v in entree.items() if k in VERS_IDENTITE and v}
    tel, mail = separer_contact(entree.get("contact", ""))
    if tel:
        valeurs["Téléphone"] = tel
    if mail:
        valeurs["E-mail de contact"] = mail
    for champ, v in valeurs.items():
        if not str(ident.get(champ) or "").strip():
            ident[champ] = v
            ajouts += 1
    contenu["structure"] = structure
    veille = contenu.setdefault("veille", {})
    nouveaux = mots_cles(entree.get("mots_cles", ""))
    if nouveaux:
        deja = veille.get("mots_cles") or []
        bas = {sans_accents(m) for m in deja}
        ajout_mots = [m for m in nouveaux if sans_accents(m) not in bas]
        veille["mots_cles"] = deja + ajout_mots
        ajouts += len(ajout_mots)
    for cle in ("statut", "manque"):
        if entree.get(cle) and not veille.get(cle):
            veille[cle] = entree[cle]
    # dernier chiffre d'affaires connu (N-1, sinon N-2, sinon N-3), pour juger si un marché est absorbable
    if not veille.get("ca"):
        for cle in ("ca1", "ca2", "ca3"):
            montant = montant_euros(entree.get(cle, ""))
            if montant:
                veille["ca"] = montant
                ajouts += 1
                break
    return contenu, ajouts


def montant_euros(texte) -> float | None:
    """« 106 000 € » ou 106000 -> 106000.0 ; texte sans nombre -> None."""
    if isinstance(texte, (int, float)):
        return float(texte) or None
    m = re.search(r"\d[\d\s\u202f\u00a0.]*(?:,\d+)?", str(texte or ""))
    if not m:
        return None
    brut = re.sub(r"[\s\u202f\u00a0]", "", m.group(0))
    if "," in brut:
        brut = brut.replace(".", "").replace(",", ".")
    elif brut.count(".") > 1 or (brut.count(".") == 1 and len(brut.split(".")[1]) == 3):
        brut = brut.replace(".", "")
    try:
        valeur = float(brut)
    except ValueError:
        return None
    return valeur if valeur >= 1000 else None  # évite de prendre une année ou un numéro de lot
