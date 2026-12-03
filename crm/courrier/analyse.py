"""Règles du courrier (sans IA) : garder les mails utiles, les rattacher, repérer les demandes et leurs délais.

Tout ce qui est trouvé ici est une PROPOSITION : la personne valide l'action avant qu'elle n'aille au dossier.
"""

import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from marches.regles import normaliser

# Plateformes de dématérialisation et sources officielles : leurs mails sont toujours gardés.
DOMAINES_MARCHES = (
    "marches-publics.gouv.fr", "achatpublic.com", "marches-securises.fr", "e-marchespublics.com", "dematis.com",
    "boamp.fr", "klekoon.com", "aws-achat.fr", "aws-france.com", "marches-publics.info", "maximilien.fr",
    "megalis.bretagne.bzh", "synapse-entreprises.com", "centraledesmarches.com", "ted.europa.eu", "chorus-pro.gouv.fr",
    "francemarches.com", "marchesonline.com", "salle-des-marches.com", "e-attestations.com",
)
MOTS_MARCHES = ("marche public", "marches publics", "appel d offres", "consultation", "dce", "candidature",
                "attribution", "attributaire", "pieces complementaires", "demande de complement", "acte d engagement",
                "notification", "avis d appel", "mise en concurrence", "lot n", "offre")

# (catégorie, mots qui la reconnaissent, action proposée, délai par défaut en jours si aucun n'est écrit)
CATEGORIES = [
    ("Offre non retenue", ("n a pas ete retenue", "pas ete retenue", "non retenue", "rejet de votre offre",
                           "votre offre est rejetee", "classee en"), "Offre non retenue : demander les motifs du rejet", 15),
    ("Attribution", ("attributaire", "envisage de vous attribuer", "decide de retenir votre offre", "retenue",
                     "attribution du marche", "lettre de notification"), "Marché attribué : préparer les pièces demandées", 5),
    ("Attestations demandées", ("attestation", "attestations", "certificat", "certificats", "kbis", "assurance"),
     "Envoyer les attestations demandées", 5),
    ("Demande de complément", ("demande de complement", "pieces complementaires", "pieces manquantes",
                               "completer votre", "regularisation", "regulariser"), "Répondre à la demande de complément", 5),
    ("Négociation", ("negociation", "negocier", "nouvelle offre", "offre finale"), "Préparer la négociation", 5),
    ("Question de l'acheteur", ("precision", "precisions", "clarification", "eclaircissement"),
     "Répondre à la question de l'acheteur", 5),
    ("Nouveau DCE / modification", ("modification du dce", "avis rectificatif", "report de la date", "nouveau dce",
                                    "questions reponses"), "Lire la modification du DCE", 3),
]
MOIS = {"janvier": 1, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6, "juillet": 7, "aout": 8,
        "septembre": 9, "octobre": 10, "novembre": 11, "decembre": 12}


@dataclass
class Resultat:
    garder: bool = False
    raison: str = ""
    client: object = None
    dossier: object = None
    categorie: str = ""
    action: str = ""
    echeance: date | None = None
    echeance_a_verifier: bool = False  # True si le mail n'écrit aucun délai : date proposée par défaut
    raisons: list = field(default_factory=list)


def domaine(adresse: str) -> str:
    return adresse.rsplit("@", 1)[-1].lower().strip(" >") if "@" in adresse else ""


def _contient(norm: str, mot: str) -> bool:
    return f" {mot} " in norm


def echeance_ecrite(texte: str, recu: date) -> date | None:
    """« sous 5 jours », « dans un délai de 8 jours », « avant le 12 décembre 2026 », « au plus tard le 12/12/2026 »."""
    norm = normaliser(texte)
    m = re.search(r" (?:sous|dans un delai de|delai de|dans les) (\d{1,2}) jours?", norm)
    if m:
        return recu + timedelta(days=int(m.group(1)))
    m = re.search(r" (?:avant le|au plus tard le|d ici le|pour le|jusqu au) (\d{1,2}) (" + "|".join(MOIS) +
                  r")(?: (\d{4}))?", norm)
    if m:
        annee = int(m.group(3)) if m.group(3) else recu.year
        try:
            d = date(annee, MOIS[m.group(2)], int(m.group(1)))
        except ValueError:
            return None
        return d if m.group(3) or d >= recu else date(annee + 1, d.month, d.day)
    m = re.search(r"(?:avant le|au plus tard le|d.ici le|pour le|jusqu.au)\s+(\d{1,2})/(\d{1,2})/(\d{4})", texte.lower())
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
    return None


def _clients_par_adresse(adresse: str, clients) -> list:
    adresse, dom = adresse.lower(), domaine(adresse)
    generiques = ("gmail.com", "yahoo.fr", "yahoo.com", "hotmail.fr", "hotmail.com", "outlook.fr", "outlook.com",
                  "orange.fr", "wanadoo.fr", "free.fr", "laposte.net", "icloud.com", "live.fr", "sfr.fr")
    trouves = []
    for c in clients:
        contact = (c.contact or "").lower()
        if adresse and adresse in contact:
            trouves.append(c)
        elif dom and dom not in generiques and f"@{dom}" in contact:
            trouves.append(c)
    return trouves


def _dossier_cite(norm: str, dossiers) -> tuple:
    """Le dossier dont la référence, ou le nom, est cité. Renvoie (dossier, raison) ou (None, "")."""
    meilleur, score_max, raison = None, 0, ""
    for d in dossiers:
        score, pourquoi = 0, ""
        ref = normaliser(d.reference).strip()
        if len(ref) >= 4 and f" {ref} " in norm:
            score, pourquoi = 10, f"référence « {d.reference} » citée"
        mots = [m for m in normaliser(d.nom).split() if len(m) >= 5]
        communs = [m for m in mots if _contient(norm, m)]
        if mots and len(communs) >= max(2, len(mots) // 2) and score < 5:
            score, pourquoi = 5, f"nom du dossier « {d.nom} » reconnu"
        acheteur = normaliser(d.acheteur).strip()
        if acheteur and len(acheteur) >= 6 and f" {acheteur} " in norm:
            score += 2
            pourquoi = pourquoi or f"acheteur « {d.acheteur} » cité"
        if score > score_max:
            meilleur, score_max, raison = d, score, pourquoi
    return (meilleur, raison) if score_max >= 5 else (None, "")


def analyser(expediteur: str, objet: str, corps: str, recu: date, clients, dossiers) -> Resultat:
    r = Resultat()
    texte = f"{objet}\n{corps}"
    norm = normaliser(texte)
    norm_objet = normaliser(objet)

    trouves = _clients_par_adresse(expediteur, clients)
    if len(trouves) == 1:
        r.client = trouves[0]
        r.raisons.append(f"envoyé par le client {r.client.nom}")

    candidats = [d for d in dossiers if r.client is None or d.client_id in (None, r.client.pk)]
    r.dossier, pourquoi = _dossier_cite(norm, candidats or dossiers)
    if r.dossier:
        r.raisons.append(pourquoi)
        r.client = r.client or r.dossier.client

    dom = domaine(expediteur)
    plateforme = any(dom == p or dom.endswith("." + p) for p in DOMAINES_MARCHES)
    if plateforme:
        r.raisons.append(f"plateforme de marchés ({dom})")
    mot_marche = next((m for m in MOTS_MARCHES if _contient(norm_objet, m)), "")
    if mot_marche and not (r.client or r.dossier or plateforme):
        r.raisons.append(f"objet qui parle de marchés (« {mot_marche} »)")

    r.garder = bool(r.client or r.dossier or plateforme or mot_marche)
    if not r.garder:
        return r

    for categorie, mots, action, delai in CATEGORIES:
        if any(_contient(norm, m) for m in mots):
            r.categorie, r.action = categorie, action
            ecrite = echeance_ecrite(texte, recu)
            r.echeance = ecrite or recu + timedelta(days=delai)
            r.echeance_a_verifier = ecrite is None
            break
    r.raison = " · ".join(r.raisons)
    return r
