"""Veille en ligne : avis de marchés publiés au BOAMP (données ouvertes de la DILA, gratuites, sans compte).

L'API (Opendatasoft) renvoie les avis d'un département. On ne garde que les avis encore ouverts
(date limite de réponse à venir) et on les met au même format que les avis lus dans un journal,
pour que le rapprochement avec les clients soit identique.

Les noms de champs du BOAMP ont varié dans le temps : chaque valeur est cherchée sous plusieurs noms.
"""

from datetime import date, datetime

import requests

URL_BOAMP = "https://boamp-datadila.opendatasoft.com/api/explore/v2.1/catalog/datasets/boamp/records"
PAGE = 100


class VeilleErreur(Exception):
    pass


def _premier(enr: dict, *noms) -> str:
    for n in noms:
        v = enr.get(n)
        if isinstance(v, list):
            v = ", ".join(str(x) for x in v if x)
        if v not in (None, ""):
            return str(v).strip()
    return ""


def _date_fr(valeur: str) -> str:
    """'2026-12-18T12:00:00+00:00' -> '18/12/2026 12:00'."""
    if not valeur:
        return ""
    try:
        d = datetime.fromisoformat(valeur.replace("Z", "+00:00"))
        return d.strftime("%d/%m/%Y %H:%M") if (d.hour or d.minute) else d.strftime("%d/%m/%Y")
    except ValueError:
        return valeur


def vers_avis(enr: dict) -> dict:
    idweb = _premier(enr, "idweb", "id")
    url = _premier(enr, "url_avis", "url") or (f"https://www.boamp.fr/pages/avis/?q=idweb:%22{idweb}%22"
                                               if idweb else "https://www.boamp.fr")
    return {
        "acheteur": _premier(enr, "nomacheteur", "acheteur"),
        "intitule": _premier(enr, "objet", "intitule"),
        "description": _premier(enr, "descripteur_libelle", "descripteurs"),
        "type": _premier(enr, "type_marche", "type_marche_facette").title(),
        "procedure": _premier(enr, "procedure_libelle", "procedure_categorise", "nature_libelle"),
        "cpv": _premier(enr, "cpv", "code_cpv"),
        "date_limite": _date_fr(_premier(enr, "datelimitereponse", "date_limite_reponse")),
        "montant": "",
        "lieu": _premier(enr, "code_departement", "departement"),
        "plateforme": url,
        "reference": f"BOAMP {idweb}" if idweb else "",
        "page": "",
        "parution": _date_fr(_premier(enr, "dateparution", "date_publication")),
    }


def _appel(params: dict) -> list:
    rep = requests.get(URL_BOAMP, params=params, timeout=30)
    if rep.status_code != 200:
        raise VeilleErreur(f"BOAMP {rep.status_code} : {rep.text[:200]}")
    return rep.json().get("results") or []


def avis_boamp(departement: str = "976", max_avis: int = 300) -> list:
    """Avis BOAMP encore ouverts pour un département, au format de veille.py."""
    filtres = [  # du plus précis au plus simple, au cas où un nom de champ aurait changé
        {"refine": f"code_departement:{departement}", "where": "datelimitereponse >= now()"},
        {"where": f'code_departement = "{departement}" and datelimitereponse >= now()'},
        {"refine": f"code_departement:{departement}"},
    ]
    derniere = None
    for filtre in filtres:
        try:
            resultats, debut = [], 0
            while debut < max_avis:
                lot = _appel({**filtre, "order_by": "dateparution desc", "limit": PAGE, "offset": debut})
                resultats += lot
                if len(lot) < PAGE:
                    break
                debut += PAGE
            avis = [vers_avis(e) for e in resultats]
            return [a for a in avis if a["intitule"] and _encore_ouvert(a)]
        except (requests.RequestException, VeilleErreur, ValueError) as exc:
            derniere = exc
    raise VeilleErreur(f"BOAMP inaccessible : {derniere}")


def _encore_ouvert(avis: dict) -> bool:
    try:
        jour, mois, annee = avis["date_limite"][:10].split("/")
        return date(int(annee), int(mois), int(jour)) >= date.today()
    except (ValueError, KeyError):
        return False  # pas de date limite : avis d'attribution ou rectificatif
