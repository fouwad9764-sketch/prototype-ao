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
