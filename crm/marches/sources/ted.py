"""TED (Tenders Electronic Daily) : avis européens exécutés à Mayotte (code NUTS FRY50). API publique."""

import re

from .. import regles
from .commun import AvisSource, appel_json, aujourdhui, lire_date, lire_montant

URL = "https://api.ted.europa.eu/v3/notices/search"
CHAMPS = ["publication-number", "contract-nature", "notice-title", "buyer-name", "deadline-receipt-tender-date-lot",
          "estimated-value-lot", "description-lot", "contract-nature", "classification-cpv", "publication-date"]


def _texte(v) -> str:
    """Les valeurs TED sont souvent {langue: texte} ou {langue: [textes]} : on prend le français."""
    if isinstance(v, dict):
        v = v.get("fra") or v.get("FRA") or v.get("fr") or next(iter(v.values()), "")
    if isinstance(v, list):
        return ", ".join(dict.fromkeys(_texte(x) for x in v if x))
    return "" if v is None else str(v).strip()


def _titre(v) -> str:
    """« France – Services de nettoyage – Nettoyage des locaux » -> « Nettoyage des locaux »."""
    t = _texte(v)
    morceaux = re.split(r"\s+[–-]\s+", t, maxsplit=2)
    return morceaux[2] if len(morceaux) == 3 and morceaux[0].lower() == "france" else t


def vers_avis(n: dict) -> AvisSource | None:
    numero = _texte(n.get("publication-number"))
    titre = _titre(n.get("notice-title"))
    if not numero or not titre:
        return None
    dates = sorted(d for d in (lire_date(x) for x in (n.get("deadline-receipt-tender-date-lot") or [])) if d)
    a_venir = [d for d in dates if d >= aujourdhui()]
    montants = [m for m in (lire_montant(x) for x in (n.get("estimated-value-lot") or [])) if m]
    acheteurs = _texte(n.get("buyer-name"))
    return AvisSource(
        source="TED", reference=numero, titre=titre, acheteur=acheteurs[:300],
        type_marche=regles.type_marche(n.get("contract-nature")),
        date_limite=(a_venir or dates or [None])[0], montant=sum(montants) if montants else None,
        lien=f"https://ted.europa.eu/fr/notice/-/detail/{numero}",
        texte=" ".join(filter(None, [_texte(n.get("description-lot")), _texte(n.get("contract-nature")),
                                     _texte(n.get("classification-cpv"))]))[:3000],
        publie_le=lire_date(_texte(n.get("publication-date"))))


def recuperer(nuts: str = "FRY50", pages_max: int = 5) -> list[AvisSource]:
    """Avis dont la date limite n'est pas passée."""
    requete = f"place-of-performance IN ({nuts}) AND deadline-receipt-tender-date-lot >= {aujourdhui():%Y%m%d}"
    avis = []
    for page in range(1, pages_max + 1):
        rep = appel_json("POST", URL, "TED", json={"query": requete, "fields": CHAMPS, "limit": 100, "page": page,
                                                   "scope": "ACTIVE", "paginationMode": "PAGE_NUMBER"})
        lot = rep.get("notices") or []
        avis += [a for a in (vers_avis(n) for n in lot) if a]
        if len(lot) < 100:
            break
    return [a for a in avis if a.date_limite and a.date_limite >= aujourdhui()]
