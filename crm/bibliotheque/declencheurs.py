"""Remplissage de la Bibliothèque au fil de l'eau, selon le statut du dossier :
- « Déposé » : proposer de garder 1 à 3 parties du mémoire comme réponses types ;
- « Gagné », « Perdu » ou « No-go » : ouvrir directement le retour d'expérience.
Rien n'est enregistré sans que la personne le choisisse."""

from django.urls import reverse

from marches.models import Dossier

from .models import ReponseType, RetourExperience, SECTEURS, normaliser

FINS = (Dossier.GAGNE, Dossier.PERDU, Dossier.NO_GO)
MAX_A_GARDER = 3


def suite_apres_statut(dossier, ancien: str) -> str | None:
    """L'adresse où emmener la personne après un changement de statut, ou None."""
    if dossier.statut == ancien:
        return None
    if dossier.statut == Dossier.DEPOSE and parties_a_garder(dossier):
        return reverse("bibliotheque:garder", args=[dossier.pk])
    if dossier.statut in FINS and not RetourExperience.objects.filter(dossier=dossier).exists():
        return reverse("bibliotheque:nouvelle", args=["retour"]) + f"?dossier={dossier.pk}&apres=1"
    return None


def parties_a_garder(dossier):
    """Les parties du mémoire rédigées dans l'appli (avec un texte)."""
    return [p for p in dossier.memoire.all().order_by("ordre", "pk") if p.texte.strip()]


RUBRIQUES_PAR_MOT = [
    (("humain", "personnel", "equipe", "effectif", "encadrement", "competence"), "Moyens humains"),
    (("materiel", "equipement", "outillage", "vehicule", "engin"), "Moyens matériels"),
    (("planning", "delai", "calendrier", "phasage"), "Planning"),
    (("securite", "sante", "prevention", "hygiene"), "Sécurité"),
    (("environnement", "dechet", "durable", "rse", "carbone"), "Environnement"),
    (("reference",), "Références"),
    (("methodo", "organisation", "mode operatoire", "demarche", "execution"), "Méthodologie"),
]
SECTEURS_PAR_MOT = [
    (("btp", "batiment", "travaux", "construction", "gros oeuvre", "voirie", "maconnerie"), "BTP"),
    (("electri",), "Électricité"),
    (("restaur", "cantine", "traiteur"), "Restauration"),
    (("commerce", "vente", "fourniture"), "Commerce"),
    (("nettoy", "service", "espaces verts", "gardiennage", "formation"), "Services"),
]


def _deviner(texte, table, defaut):
    t = normaliser(texte)
    for mots, valeur in table:
        if any(m in t for m in mots):
            return valeur
    return defaut


def rubrique_probable(partie) -> str:
    return _deviner(f"{partie.titre} {partie.critere}", RUBRIQUES_PAR_MOT, "Autre")


def secteur_probable(dossier) -> str:
    client = dossier.client
    texte = " ".join(x for x in ((client.secteur, client.activite) if client else ()) if x) or dossier.nom
    s = _deviner(texte, SECTEURS_PAR_MOT, "Autre")
    return s if s in SECTEURS else "Autre"


def deja_gardees(dossier) -> set[str]:
    """Textes (normalisés) des réponses types déjà reliées à ce dossier : une partie déjà gardée,
    même sous un autre titre, n'est pas proposée deux fois. (Textes chiffrés : comparés ici, pas en base.)"""
    return {normaliser(r.texte) for r in ReponseType.objects.filter(dossiers=dossier)}
