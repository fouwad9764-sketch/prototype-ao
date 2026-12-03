"""Règles métier du pôle Marchés publics, en un seul endroit.

Principe clé : **le Suivi fait foi.** L'avancement d'un dossier se calcule à partir de son statut,
des étapes cochées et des pièces rangées, enregistrés en base. Rien ne dépend de ce qui a été
ouvert à l'écran : un dossier importé comme « Déposé » est donc complet partout, tout de suite.
"""

import re
import unicodedata
from dataclasses import dataclass
from datetime import date

# ---------- Statuts ----------
A_TRAVAILLER = ("En analyse", "Go", "En préparation")
GO_OU_PLUS = ("Go", "En préparation", "Déposé", "Gagné", "Perdu")
DEPOSE_OU_PLUS = ("Déposé", "Gagné", "Perdu")
RESULTAT_CONNU = ("Gagné", "Perdu")
TERMINES = ("Gagné", "Perdu", "No-go", "Abandonné")

CATEGORIES_PIECES = ["DCE reçu", "Pièces déposées", "Preuves de dépôt", "Courriers et échanges"]


def a_travailler(statut: str) -> bool:
    """Un dossier apparaît dans « Dossiers » seulement s'il reste du travail de réponse."""
    return statut in A_TRAVAILLER


# ---------- Pastilles (à l'intérieur d'un dossier) ----------
@dataclass(frozen=True)
class Pastille:
    code: str
    libelle: str
    phase: str
    faite: bool


# code, libellé, phase
PASTILLES = [
    ("dce", "DCE reçu", "Analyser"),
    ("fiche_client", "Fiche client", "Analyser"),
    ("go", "Go / no-go", "Analyser"),
    ("dc1_dc2", "DC1 / DC2", "Rédiger"),
    ("memoire", "Mémoire", "Rédiger"),
    ("devis", "Devis", "Rédiger"),
    ("conformite", "Conformité", "Déposer"),
    ("depot", "Dépôt", "Déposer"),
]
PHASES = ["Analyser", "Rédiger", "Déposer"]


def pastilles(statut: str, codes_faits: set[str], categories_pieces: set[str]) -> list[Pastille]:
    """État de chaque pastille.

    - Statut Déposé, Gagné ou Perdu : tout est fait (le dossier est parti).
    - Sinon : « DCE reçu » est vert si un DCE est rangé, « Go » si le statut est Go ou plus,
      « Dépôt » si une preuve de dépôt est rangée ; les autres se cochent à la main.
    """
    depose = statut in DEPOSE_OU_PLUS
    sortie = []
    for code, libelle, phase in PASTILLES:
        faite = depose or code in codes_faits
        if code == "dce":
            faite = faite or "DCE reçu" in categories_pieces
        elif code == "go":
            faite = faite or statut in GO_OU_PLUS
        elif code == "depot":
            faite = faite or "Preuves de dépôt" in categories_pieces
        elif code in ("dc1_dc2", "memoire", "devis", "conformite"):
            faite = faite or ("Pièces déposées" in categories_pieces and "Preuves de dépôt" in categories_pieces)
        sortie.append(Pastille(code, libelle, phase, faite))
    return sortie


def phase_courante(statut: str, codes_faits: set[str], categories_pieces: set[str]) -> str:
    """La première phase qui a encore une pastille à faire (« Déposer » si tout est fait)."""
    etat = pastilles(statut, codes_faits, categories_pieces)
    for phase in PHASES:
        if any(not p.faite for p in etat if p.phase == phase):
            return phase
    return "Déposer"


# ---------- Les 10 étapes du Suivi ----------
ETAPES_SUIVI = [
    ("avis", "Avis repéré"),
    ("go", "Go décidé"),
    ("dce", "DCE téléchargé"),
    ("offre_prete", "Candidature / offre prête"),
    ("depose", "Dossier déposé"),
    ("complement_recu", "Demande de complément reçue"),
    ("complement_envoye", "Complément envoyé"),
    ("negociation", "Phase 2 / négociation"),
    ("resultat", "Résultat reçu"),
    ("notifie", "Marché notifié / démarrage"),
]
# Étapes que le statut suffit à cocher
_PAR_STATUT = {
    "Go": {"avis", "go"},
    "En préparation": {"avis", "go"},
    "Déposé": {"avis", "go", "dce", "offre_prete", "depose"},
    "Gagné": {"avis", "go", "dce", "offre_prete", "depose", "resultat"},
    "Perdu": {"avis", "go", "dce", "offre_prete", "depose", "resultat"},
}


@dataclass(frozen=True)
class EtapeSuivi:
    code: str
    libelle: str
    faite: bool
    automatique: bool  # cochée par le statut ou les pièces, pas à la main


def etapes_suivi(statut: str, codes_faits: set[str], categories_pieces: set[str]) -> list[EtapeSuivi]:
    auto = set(_PAR_STATUT.get(statut, set()))
    if "DCE reçu" in categories_pieces:
        auto.add("dce")
    if "Preuves de dépôt" in categories_pieces:
        auto |= {"offre_prete", "depose"}
    manuelles = {c.removeprefix("suivi:") for c in codes_faits if c.startswith("suivi:")}
    return [EtapeSuivi(code, libelle, code in auto or code in manuelles, code in auto)
            for code, libelle in ETAPES_SUIVI]


def statut_apres_etape(statut_actuel: str, code_etape: str) -> str:
    """Cocher une étape du suivi fait avancer le statut, jamais reculer."""
    ordre = ["En analyse", "Go", "En préparation", "Déposé"]
    cible = {"go": "Go", "dce": "En préparation", "offre_prete": "En préparation", "depose": "Déposé"}.get(code_etape)
    if not cible or statut_actuel not in ordre:
        return statut_actuel
    return cible if ordre.index(cible) > ordre.index(statut_actuel) else statut_actuel


# ---------- Dates ----------
def jours_avant(echeance: date | None, aujourd_hui: date | None = None) -> int | None:
    if echeance is None:
        return None
    return (echeance - (aujourd_hui or date.today())).days


# ---------- Veille : rapprochement et priorité ----------
def normaliser(texte: str) -> str:
    """« Bâtiment, Voirie ! » -> « batiment voirie », entouré d'espaces pour chercher des mots entiers."""
    sans = unicodedata.normalize("NFKD", texte or "").encode("ascii", "ignore").decode().lower()
    mots = "".join(c if c.isalnum() else " " for c in sans).split()
    return " " + " ".join(mots) + " "


def mot_cle_present(mot_cle: str, texte_normalise: str) -> bool:
    """Le mot-clé doit apparaître comme mot entier (« bati » ne trouve pas « batiment »),
    au singulier ou au pluriel (« véhicules » trouve « véhicule » et inversement)."""
    cle = normaliser(mot_cle).strip()
    if not cle:
        return False
    racine = cle[:-1] if len(cle) > 4 and cle.endswith(("s", "x")) else cle
    return re.search(rf" {re.escape(racine)}[sx]? ", texte_normalise) is not None


# ---------- Type de marché ----------
TYPES_MARCHE = ["Travaux", "Services", "Fournitures"]
_TYPES = {"travaux": "Travaux", "works": "Travaux", "services": "Services", "service": "Services",
          "fournitures": "Fournitures", "fourniture": "Fournitures", "supplies": "Fournitures"}
_MOTS_TYPE = [  # pour deviner quand la source ne le dit pas (résultat marqué « à vérifier »)
    ("Travaux", ("travaux", "construction", "rehabilitation", "refection", "renovation", "amenagement", "extension",
                 "demolition", "voirie", "terrassement", "gros oeuvre", "second oeuvre")),
    ("Fournitures", ("fourniture", "fournitures", "acquisition", "achat", "livraison", "location de vehicules")),
    ("Services", ("service", "services", "prestation", "prestations", "maitrise d oeuvre", "entretien", "nettoyage",
                  "etude", "etudes", "mission", "assistance", "accompagnement", "formation", "transport",
                  "gardiennage", "maintenance", "conseil", "audit", "restauration scolaire")),
]


def type_marche(valeur) -> str:
    """« TRAVAUX », « works », ["supplies", …] -> « Travaux » / « Fournitures »… ; « » si inconnu."""
    if isinstance(valeur, (list, tuple)):
        valeur = next((v for v in valeur if v), "")
    premier = normaliser(str(valeur or "")).split()
    return _TYPES.get(premier[0], "") if premier else ""


def type_depuis_cpv(texte: str) -> str:
    """Code CPV : 45… = travaux, 03 à 44 et 48 = fournitures, 50 à 98 = services."""
    m = re.search(r"\b(\d{2})\d{6}\b", texte or "")
    if not m:
        return ""
    d = int(m.group(1))
    return "Travaux" if d == 45 else "Services" if d >= 50 else "Fournitures" if d >= 3 else ""


def deviner_type(texte: str) -> str:
    """Devine le type à partir du code CPV ou des mots de l'annonce. « » si rien ne permet de le dire."""
    cpv = type_depuis_cpv(texte)
    if cpv:
        return cpv
    norm = normaliser(texte)
    for t, mots in _MOTS_TYPE:
        if any(f" {m} " in norm for m in mots):
            return t
    return ""


def cle_doublon(titre: str, date_limite: date | None) -> str:
    """Repère un même avis publié dans deux sources (BOAMP et TED) : début du titre + date limite."""
    return f"{normaliser(titre).strip()[:50]}|{date_limite or ''}"


def clients_correspondants(texte: str, clients) -> list:
    norm = normaliser(texte)
    return [c for c in clients if any(mot_cle_present(m, norm) for m in c.liste_mots_cles())]


@dataclass(frozen=True)
class Priorite:
    prioritaire: bool
    raisons_ok: list[str]
    raisons_ko: list[str]


def priorite(date_limite: date | None, statut_coffre: str, *, delai_min: int = 10,
             aujourd_hui: date | None = None) -> Priorite:
    """Règle 🎯 : client prêt (coffre complet) + au moins `delai_min` jours avant la date limite.

    Pas de limite de montant (décision du 2/12/2026) : les entreprises recrutent selon les marchés obtenus.
    Si une information manque, l'avis n'est pas prioritaire et la raison le dit.
    """
    ok, ko = [], []
    if statut_coffre == "Complet":
        ok.append("coffre complet")
    else:
        ko.append(f"coffre {statut_coffre.lower()}")

    j = jours_avant(date_limite, aujourd_hui)
    if j is None:
        ko.append("date limite inconnue")
    elif j >= delai_min:
        ok.append(f"J-{j}")
    elif j < 0:
        ko.append("date limite dépassée")
    else:
        ko.append(f"moins de {delai_min} jours (J-{j})")

    return Priorite(not ko, ok, ko)


# ---------- Check-list créée au « Go » ----------
EXIGENCES_DE_BASE = [
    "Lettre de candidature (DC1) ou DUME",
    "Déclaration du candidat (DC2)",
    "Extrait Kbis de moins de 3 mois",
    "Attestation de vigilance URSSAF de moins de 6 mois",
    "Attestation de régularité fiscale",
    "Attestation d'assurance RC professionnelle",
    "Références de moins de 3 ans",
    "Mémoire technique conforme au plan demandé",
    "Offre de prix (BPU / DPGF / DQE) complète",
    "Acte d'engagement (ATTRI1) si demandé",
    "Pièces signées électroniquement si exigé",
    "Respect du format et de la taille des fichiers de la plateforme",
]
