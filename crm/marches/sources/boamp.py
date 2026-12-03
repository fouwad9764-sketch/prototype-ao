"""BOAMP : avis publiés au Bulletin officiel (données ouvertes de la DILA, sans compte), département 976."""

import json
import re

from .. import regles
from .commun import AvisSource, SourceErreur, appel_json, aujourdhui, lire_date, lire_montant

URL = "https://boamp-datadila.opendatasoft.com/api/explore/v2.1/catalog/datasets/boamp/records"
PAGE = 100


def _liste(v) -> str:
    if isinstance(v, list):
        return ", ".join(str(x) for x in v if x)
    return "" if v is None else str(v).strip()


def _montant(donnees: str):
    """Montant estimé lu dans le détail de l'avis (format eForms ou ancien format), s'il est indiqué."""
    if not donnees:
        return None
    for motif in (r'"cbc:EstimatedOverallContractAmount":\s*\{[^}]*"#text":\s*"([\d.]+)"',
                  r'"valeurEstimee"[^0-9]{0,40}([\d .,]+)', r'"montant[A-Za-z]*"\s*:\s*"([\d .,]+)"'):
        trouves = [lire_montant(x) for x in re.findall(motif, donnees)]
        trouves = [x for x in trouves if x]
        if trouves:
            return max(trouves)
    return None


def _description(donnees: str) -> str:
    try:
        d = json.loads(donnees) if donnees else {}
    except ValueError:
        return ""
    trouves = []

    def parcourir(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k in ("description", "cbc:Description") and isinstance(v, (str, dict)):
                    trouves.append(v.get("#text", "") if isinstance(v, dict) else v)
                else:
                    parcourir(v)
        elif isinstance(x, list):
            for v in x:
                parcourir(v)
    parcourir(d)
    return " ".join(t for t in trouves if isinstance(t, str))[:3000]


def vers_avis(e: dict) -> AvisSource | None:
    idweb = _liste(e.get("idweb") or e.get("id"))
    titre = _liste(e.get("objet"))
    if not idweb or not titre:
        return None
    donnees = e.get("donnees") or ""
    texte = " ".join(filter(None, [_liste(e.get("descripteur_libelle")), _liste(e.get("type_marche")),
                                   _description(donnees)]))
    return AvisSource(
        source="BOAMP", reference=idweb, titre=titre, acheteur=_liste(e.get("nomacheteur")),
        date_limite=lire_date(e.get("datelimitereponse")), montant=_montant(donnees),
        lien=_liste(e.get("url_avis")) or f"https://www.boamp.fr/pages/avis/?q=idweb:{idweb}",
        texte=texte, publie_le=lire_date(e.get("dateparution")), type_marche=regles.type_marche(e.get("type_marche")),
        extra={"procedure": _liste(e.get("procedure_libelle")), "famille": _liste(e.get("famille_libelle"))})


def recuperer(departement: str = "976", max_avis: int = 500) -> list[AvisSource]:
    """Avis de marché encore ouverts (date limite à venir) pour le département."""
    resultats, debut = [], 0
    while debut < max_avis:
        rep = appel_json("GET", URL, "BOAMP", params={
            "refine": f"code_departement:{departement}", "where": "datelimitereponse >= now()",
            "order_by": "dateparution desc", "limit": PAGE, "offset": debut})
        lot = rep.get("results")
        if lot is None:
            raise SourceErreur("BOAMP : réponse inattendue (pas de liste d'avis).")
        resultats += lot
        if len(lot) < PAGE:
            break
        debut += PAGE
    aujourd_hui = aujourdhui()
    avis = [vers_avis(e) for e in resultats]
    return [a for a in avis if a and a.date_limite and a.date_limite >= aujourd_hui]
