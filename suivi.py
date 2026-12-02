"""Suivi d'un dossier de A à Z : informations clés, étapes datées, journal des échanges, prochaine action.

Le suivi est rangé dans le dossier (contenu["suivi"]). Il fonctionne aussi pour un dossier préparé
hors de l'appli : on le crée avec « Ajouter un dossier déjà en cours » et on renseigne ce qui est fait.
"""

import uuid
from datetime import date, datetime

ETAPES = ["Avis repéré", "Go décidé", "DCE téléchargé", "Candidature / offre prête", "Dossier déposé",
          "Demande de complément reçue", "Complément envoyé", "Phase 2 / négociation", "Résultat reçu",
          "Marché notifié / démarrage"]
# étape -> statut du dossier qu'elle implique (le statut ne recule jamais)
STATUT_ETAPE = {"Go décidé": "Go", "DCE téléchargé": "En préparation", "Candidature / offre prête": "En préparation",
                "Dossier déposé": "Déposé"}
ORDRE_STATUTS = ["En analyse", "Go", "En préparation", "Déposé"]
TYPES_EVENEMENT = ["Échange avec l'acheteur", "Échange avec le client", "Dépôt sur la plateforme",
                   "Demande de complément", "Réponse envoyée", "Résultat", "Note interne"]


def vide() -> dict:
    return {"acheteur": "", "reference": "", "plateforme": "", "montant": "", "etapes": {}, "journal": [],
            "prochaine_action": "", "echeance": ""}


def completer(suivi: dict | None) -> dict:
    base = vide()
    base.update(suivi or {})
    return base


def statut_apres(statut_actuel: str, etape: str) -> str:
    """Statut du dossier après avoir coché une étape (sans jamais revenir en arrière)."""
    cible = STATUT_ETAPE.get(etape)
    if not cible or statut_actuel not in ORDRE_STATUTS:
        return statut_actuel
    return cible if ORDRE_STATUTS.index(cible) > ORDRE_STATUTS.index(statut_actuel) else statut_actuel


def avancement(suivi: dict) -> tuple:
    faites = [e for e in ETAPES if (suivi.get("etapes") or {}).get(e)]
    return len(faites), len(ETAPES), (faites[-1] if faites else "")


def evenement(type_ev: str, texte: str, jour: date, par: str, fichier: str = "") -> dict:
    return {"id": uuid.uuid4().hex, "date": jour.isoformat(), "type": type_ev, "texte": texte.strip(),
            "fichier": fichier, "par": par, "saisi_le": datetime.now().strftime("%d/%m/%Y %H:%M")}


def jours_avant(echeance: str, aujourd_hui: date | None = None):
    try:
        return (date.fromisoformat(echeance) - (aujourd_hui or date.today())).days
    except (TypeError, ValueError):
        return None


def date_fr(iso: str) -> str:
    try:
        return date.fromisoformat(iso).strftime("%d/%m/%Y")
    except (TypeError, ValueError):
        return ""


# ---------- Pièces d'un dossier (déjà déposé ou en cours) ----------
CATEGORIES = ["DCE reçu", "Pièces déposées", "Preuves de dépôt", "Courriers et échanges"]
# mots du nom de fichier -> type du coffre du client (pièces administratives)
VERS_COFFRE = [
    (("kbis", "k-bis", "extrait"), "Extrait Kbis"),
    (("urssaf", "vigilance"), "Attestation de vigilance URSSAF"),
    (("fiscal", "impot", "dgfip", "regularite"), "Attestation de régularité fiscale"),
    (("decennale",), "Attestation d'assurance décennale"),
    (("rc pro", "rcpro", "responsabilite civile", "assurance", "attestation d'assurance"),
     "Attestation d'assurance RC professionnelle"),
    (("qualibat", "qualifelec", "qualiopi", "certificat", "certification", "iso"),
     "Certification / qualification (Qualibat, Qualifelec, Qualiopi…)"),
    (("habilitation", "caces", "aipr", "titre"), "Habilitations / titres du personnel"),
    (("bilan", "compte de resultat", "liasse"), "Bilan et compte de résultat"),
    (("rib",), "RIB"),
]
# pièces qui décrivent l'entreprise : servent à compléter la fiche client
POUR_FICHE = ("dc1", "dc2", "dume", "note", "capacite", "memoire", "presentation", "plaquette", "reference")


def _bas(texte: str) -> str:
    import unicodedata
    t = unicodedata.normalize("NFKD", texte or "").encode("ascii", "ignore").decode().lower()
    return t.replace("_", " ").replace("-", " ")


def type_coffre(nom_fichier: str) -> str | None:
    bas = _bas(nom_fichier)
    for mots, type_doc in VERS_COFFRE:
        if any(m.replace("-", " ") in bas for m in mots):
            return type_doc
    return None


def sert_a_la_fiche(nom_fichier: str) -> bool:
    bas = _bas(nom_fichier)
    return any(m in bas for m in POUR_FICHE)


def dates_du_texte(texte: str) -> list:
    """Toutes les dates JJ/MM/AAAA du texte, dans l'ordre chronologique."""
    import re
    trouvees = set()
    for j, m, a in re.findall(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](20\d{2})\b", texte or ""):
        try:
            trouvees.add(date(int(a), int(m), int(j)))
        except ValueError:
            continue
    return sorted(trouvees)


def proposer_dates(type_doc: str, texte: str, aujourd_hui: date | None = None) -> tuple:
    """(date du document, fin de validité) proposées à partir du texte ; à valider par l'utilisateur."""
    from coffre import fin_proposee
    dates = dates_du_texte(texte)
    if not dates:
        return None, None
    j = aujourd_hui or date.today()
    passees = [d for d in dates if d <= j]
    date_doc = passees[-1] if passees else dates[0]
    fin = fin_proposee(type_doc, date_doc)
    if fin is None and dates[-1] > date_doc:
        fin = dates[-1]  # ex. « période du 01/01/2026 au 31/12/2026 » sur une attestation d'assurance
    return date_doc, fin


def nouvelle_piece_dossier(categorie: str, nom_fichier: str, par: str) -> dict:
    return {"id": uuid.uuid4().hex, "categorie": categorie, "fichier": nom_fichier,
            "ajoute_le": datetime.now().strftime("%d/%m/%Y"), "par": par,
            "type_coffre": type_coffre(nom_fichier) if categorie == "Pièces déposées" else None,
            "pour_fiche": categorie == "Pièces déposées" and sert_a_la_fiche(nom_fichier),
            "copie_coffre": False, "lue_fiche": False}


def texte_rapide(nom_fichier: str, donnees: bytes, pages_max: int = 3) -> str:
    """Texte des premières pages d'un PDF, sans OCR (rapide et léger, pour proposer des dates)."""
    if not nom_fichier.lower().endswith(".pdf"):
        return ""
    try:
        import io
        from pypdf import PdfReader
        lecteur = PdfReader(io.BytesIO(donnees))
        return "\n".join((p.extract_text() or "") for p in lecteur.pages[:pages_max])
    except Exception:
        return ""


def fichiers_du_zip(donnees: bytes, taille_max: int = 15 * 1024 * 1024) -> list:
    """[(nom, contenu)] des fichiers d'une archive ZIP (dossiers et fichiers cachés ignorés)."""
    import io
    import os
    import zipfile
    sortie = []
    with zipfile.ZipFile(io.BytesIO(donnees)) as z:
        for info in z.infolist():
            nom = os.path.basename(info.filename)
            if info.is_dir() or not nom or nom.startswith((".", "__MACOSX")) or "__MACOSX" in info.filename:
                continue
            if info.file_size <= taille_max:
                sortie.append((nom, z.read(info)))
    return sorted(sortie)
