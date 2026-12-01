"""Veille en ligne : avis européens publiés sur TED (Tenders Electronic Daily), API publique et gratuite.

Les marchés au-dessus des seuils européens exécutés à Mayotte (code NUTS FRY50) y sont publiés.
Les noms de champs de l'API ont varié : chaque valeur est cherchée sous plusieurs noms.
"""

from datetime import date, timedelta

import requests

URL_TED = "https://api.ted.europa.eu/v3/notices/search"
CHAMPS = ["publication-number", "notice-title", "buyer-name", "deadline-receipt-tender-date-lot",
          "contract-nature", "classification-cpv", "publication-date", "notice-type"]


class TedErreur(Exception):
    pass


def _texte(v) -> str:
    """Les valeurs TED sont souvent {langue: texte} ou {langue: [textes]} : on prend le français."""
    if isinstance(v, dict):
        v = v.get("fra") or v.get("FRA") or v.get("fr") or next(iter(v.values()), "")
    if isinstance(v, list):
        v = ", ".join(_texte(x) for x in v if x)
    return "" if v is None else str(v).strip()


def _date_fr(v: str) -> str:
    v = _texte(v)
    if len(v) >= 10 and v[4] == "-":
        heure = v[11:16] if len(v) >= 16 and v[10] in "T " else ""
        return f"{v[8:10]}/{v[5:7]}/{v[:4]}" + (f" {heure}" if heure and heure != "00:00" else "")
    return v


def vers_avis(n: dict) -> dict:
    numero = _texte(n.get("publication-number"))
    limites = n.get("deadline-receipt-tender-date-lot")
    if isinstance(limites, list) and limites:
        limites = sorted(_texte(x) for x in limites)[0]
    return {
        "acheteur": _texte(n.get("buyer-name")),
        "intitule": _texte(n.get("notice-title")),
        "description": "",
        "type": _texte(n.get("contract-nature")).replace("works", "Travaux").replace("services", "Services")
                                                .replace("supplies", "Fournitures"),
        "procedure": _texte(n.get("notice-type")),
        "cpv": _texte(n.get("classification-cpv")),
        "date_limite": _date_fr(limites or ""),
        "montant": "",
        "lieu": "Mayotte",
        "plateforme": f"https://ted.europa.eu/fr/notice/-/detail/{numero}" if numero else "https://ted.europa.eu",
        "reference": f"TED {numero}" if numero else "",
        "page": "",
        "parution": _date_fr(n.get("publication-date") or ""),
    }


def avis_ted(nuts: str = "FRY50", jours: int = 90) -> list:
    depuis = (date.today() - timedelta(days=jours)).strftime("%Y%m%d")
    requetes = [f"place-of-performance IN ({nuts}) AND publication-date >= {depuis}",
                f"place-of-performance = {nuts} AND publication-date >= {depuis}"]
    derniere = None
    for q in requetes:
        try:
            rep = requests.post(URL_TED, json={"query": q, "fields": CHAMPS, "limit": 100, "page": 1,
                                               "scope": "ACTIVE", "paginationMode": "PAGE_NUMBER"}, timeout=30)
            if rep.status_code != 200:
                raise TedErreur(f"TED {rep.status_code} : {rep.text[:200]}")
            avis = [vers_avis(n) for n in rep.json().get("notices") or []]
            from veille_en_ligne import _encore_ouvert
            return [a for a in avis if a["intitule"] and _encore_ouvert(a)]
        except (requests.RequestException, TedErreur, ValueError) as exc:
            derniere = exc
    raise TedErreur(f"TED inaccessible : {derniere}")
