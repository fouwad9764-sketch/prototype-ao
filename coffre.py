"""Coffre de documents des clients, avec dates de fin de validité et alertes.

- Les informations sur chaque document (type, dates, nom du fichier) sont rangées dans la fiche
  du client : contenu["coffre"] = [ {...}, ... ].
- Le fichier lui-même est rangé à part, chiffré, sous la clé « coffre_<id> », pour que l'ouverture
  d'une fiche client reste rapide.
- Un client est « Complet » quand toutes les pièces obligatoires sont présentes et encore valables.
"""

import uuid
from datetime import date, datetime, timedelta

# type -> (obligatoire pour candidater, durée de validité proposée en jours après la date du document, aide)
TYPES = {
    "Extrait Kbis": (True, 90, "Valable 3 mois pour une candidature."),
    "Attestation de vigilance URSSAF": (True, 180, "Valable 6 mois."),
    "Attestation de régularité fiscale": (True, None, "Indique la date de fin si elle figure sur l'attestation."),
    "Attestation d'assurance RC professionnelle": (True, None, "Date de fin de la période couverte."),
    "Attestation d'assurance décennale": (False, None, "Obligatoire pour les travaux de bâtiment."),
    "Certification / qualification (Qualibat, Qualifelec, Qualiopi…)": (False, None, ""),
    "Habilitations / titres du personnel": (False, None, ""),
    "Bilan et compte de résultat": (False, None, "Pas de date de fin."),
    "RIB": (False, None, "Pas de date de fin."),
    "Autre": (False, None, ""),
}
OBLIGATOIRES = [t for t, (o, _, _) in TYPES.items() if o]
ALERTE_JOURS = 30
TAILLE_MAX = 10 * 1024 * 1024


def fin_proposee(type_doc: str, date_doc: date | None) -> date | None:
    duree = TYPES.get(type_doc, (False, None, ""))[1]
    return date_doc + timedelta(days=duree) if (duree and date_doc) else None


def nouvelle_piece(type_doc: str, nom_fichier: str, date_doc: date | None, fin: date | None, par: str) -> dict:
    return {"id": uuid.uuid4().hex, "type": type_doc, "fichier": nom_fichier,
            "date_doc": date_doc.isoformat() if date_doc else "",
            "fin": fin.isoformat() if fin else "",
            "ajoute_le": datetime.now().strftime("%d/%m/%Y"), "par": par}


def _date(texte: str) -> date | None:
    try:
        return date.fromisoformat(texte) if texte else None
    except ValueError:
        return None


def jours_restants(piece: dict, aujourd_hui: date | None = None) -> int | None:
    fin = _date(piece.get("fin", ""))
    return None if fin is None else (fin - (aujourd_hui or date.today())).days


def etat(piece: dict, aujourd_hui: date | None = None) -> str:
    j = jours_restants(piece, aujourd_hui)
    if j is None:
        return "Sans date de fin"
    if j < 0:
        return "Expiré"
    if j <= ALERTE_JOURS:
        return "Expire bientôt"
    return "Valable"


def date_fr(texte: str) -> str:
    d = _date(texte)
    return d.strftime("%d/%m/%Y") if d else ""


def manquants(pieces: list, aujourd_hui: date | None = None) -> list:
    """Pièces obligatoires absentes ou expirées (une pièce sans date de fin compte comme présente)."""
    manque = []
    for t in OBLIGATOIRES:
        valables = [p for p in pieces if p["type"] == t and etat(p, aujourd_hui) != "Expiré"]
        if not valables:
            manque.append(t)
    return manque


def statut_client(pieces: list, aujourd_hui: date | None = None) -> str:
    if not pieces:
        return "À demander"
    return "Complet" if not manquants(pieces, aujourd_hui) else "Partiel"


def alertes(clients: list, aujourd_hui: date | None = None) -> list:
    """[(client, pièce, état, jours)] des pièces expirées ou qui expirent dans les 30 jours,
    en gardant pour chaque type la pièce la plus récente (une attestation renouvelée efface l'alerte)."""
    sortie = []
    for c in clients:
        recentes = {}
        for p in (c["contenu"].get("coffre") or []):
            if p["type"] not in recentes or p.get("fin", "") > recentes[p["type"]].get("fin", ""):
                recentes[p["type"]] = p
        for p in recentes.values():
            e = etat(p, aujourd_hui)
            if e in ("Expiré", "Expire bientôt"):
                sortie.append((c, p, e, jours_restants(p, aujourd_hui)))
    return sorted(sortie, key=lambda x: x[3])


def mail_renouvellement(nom_client: str, pieces: list, signature: str) -> tuple:
    liste = "\n".join(f"- {p['type']} (fin de validité : {date_fr(p['fin'])})" for p in pieces)
    objet = f"{nom_client} – documents à renouveler"
    corps = (f"Bonjour,\n\nPour que nous puissions continuer à répondre aux appels d'offres pour {nom_client}, "
             f"les documents suivants doivent être renouvelés :\n{liste}\n\n"
             "Pouvez-vous nous transmettre les versions à jour en PDF dès que possible ?\n\n"
             f"Merci,\n\n{signature}")
    return objet, corps
