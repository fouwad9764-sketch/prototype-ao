"""Tableau de bord du pôle : période, indicateurs et objectifs.

Règle : uniquement des chiffres réels issus de l'appli (dossiers, suivi, facturation saisie).
"""

from datetime import date, datetime, timedelta

OBJECTIF_DOSSIERS_MOIS = 4  # fixé avec Fouwad le 01/12/2026
PERIODES = ["Ce mois-ci", "Le mois dernier", "Ce trimestre", "Cette année", "Depuis le début", "Personnalisée"]
TYPES_FACTURE = ["Abonnement", "Forfait dossier", "Success fee", "Autre"]


def bornes(choix: str, aujourd_hui: date | None = None) -> tuple:
    j = aujourd_hui or date.today()
    if choix == "Le mois dernier":
        fin = j.replace(day=1) - timedelta(days=1)
        return fin.replace(day=1), fin
    if choix == "Ce trimestre":
        mois = 3 * ((j.month - 1) // 3) + 1
        return date(j.year, mois, 1), j
    if choix == "Cette année":
        return date(j.year, 1, 1), j
    if choix == "Depuis le début":
        return date(2026, 10, 13), j  # lancement officiel du pôle
    return j.replace(day=1), j


def nb_mois(debut: date, fin: date) -> int:
    return max(1, (fin.year - debut.year) * 12 + fin.month - debut.month + 1)


def lire_date(texte) -> date | None:
    texte = str(texte or "").strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d/%m/%Y %H:%M"):
        try:
            return datetime.strptime(texte[:len(datetime(2000, 1, 1).strftime(fmt))], fmt).date()
        except ValueError:
            continue
    return None


def date_depot(dossier: dict, suivi_d: dict) -> date | None:
    """Date de dépôt : étape cochée dans le suivi, sinon date limite pour un dossier déposé."""
    d = lire_date((suivi_d.get("etapes") or {}).get("Dossier déposé"))
    if d:
        return d
    if dossier["statut"] in ("Déposé", "Gagné", "Perdu"):
        return lire_date(dossier.get("date_limite"))
    return None


def date_resultat(dossier: dict, suivi_d: dict) -> date | None:
    etapes = suivi_d.get("etapes") or {}
    return (lire_date(etapes.get("Résultat reçu")) or lire_date(etapes.get("Marché notifié / démarrage"))
            or lire_date(str(dossier.get("maj_le", ""))[:10]))


def indicateurs(dossiers: list, suivis: dict, factures: list, debut: date, fin: date) -> dict:
    dans = lambda d: d is not None and debut <= d <= fin
    deposes = [d for d in dossiers if dans(date_depot(d, suivis.get(d["id"]) or {}))]
    gagnes = [d for d in dossiers if d["statut"] == "Gagné" and dans(date_resultat(d, suivis.get(d["id"]) or {}))]
    perdus = [d for d in dossiers if d["statut"] == "Perdu" and dans(date_resultat(d, suivis.get(d["id"]) or {}))]
    facture = sum(float(f.get("Montant HT") or 0) for f in factures if dans(lire_date(f.get("Date"))))
    decides = len(gagnes) + len(perdus)
    return {"deposes": len(deposes), "objectif": OBJECTIF_DOSSIERS_MOIS * nb_mois(debut, fin),
            "gagnes": len(gagnes), "perdus": len(perdus),
            "taux": None if not decides else round(100 * len(gagnes) / decides),
            "facture": facture, "liste_deposes": deposes}


def euros(x: float) -> str:
    return f"{x:,.0f} €".replace(",", " ")
