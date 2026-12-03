import re
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

import requests

DELAI_RESEAU = 30


class SourceErreur(Exception):
    """Erreur lisible à afficher (« BOAMP inaccessible… »)."""


@dataclass
class AvisSource:
    source: str            # BOAMP, TED, FMM
    reference: str         # identifiant unique dans la source
    titre: str
    acheteur: str = ""
    date_limite: date | None = None
    montant: Decimal | None = None
    lien: str = ""
    texte: str = ""        # description, descripteurs, CPV : sert au rapprochement par mots-clés
    publie_le: date | None = None
    type_marche: str = ""  # Travaux / Services / Fournitures, quand la source le donne
    extra: dict = field(default_factory=dict)


def lire_date(valeur) -> date | None:
    """Accepte « 2027-01-04T11:00:00+00:00 », « 2026-12-07+03:00 », « 24/12/2026 17:00 »."""
    if not valeur:
        return None
    v = str(valeur).strip()
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", v)
    if m:
        return date(int(m[1]), int(m[2]), int(m[3]))
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", v)
    if m:
        try:
            return date(int(m[3]), int(m[2]), int(m[1]))
        except ValueError:
            return None
    return None


def lire_montant(valeur) -> Decimal | None:
    """« 1 280 000,00 € » -> 1280000 ; renvoie None si rien de lisible."""
    if valeur in (None, ""):
        return None
    v = re.sub(r"[^\d,.]", "", str(valeur).replace(" ", "").replace("\xa0", ""))
    if not v:
        return None
    if "," in v and "." in v:
        v = v.replace(".", "").replace(",", ".") if v.rfind(",") > v.rfind(".") else v.replace(",", "")
    elif "," in v:
        entier, _, dec = v.rpartition(",")
        v = f"{entier.replace(',', '')}.{dec}" if len(dec) <= 2 else v.replace(",", "")
    elif v.count(".") > 1 or (v.count(".") == 1 and len(v.rpartition(".")[2]) == 3):
        v = v.replace(".", "")
    try:
        m = Decimal(v).quantize(Decimal(1))
    except InvalidOperation:
        return None
    return m if m > 0 else None


def appel_json(methode: str, url: str, nom: str, tentatives: int = 3, **kwargs):
    """Appel à une API publique, avec nouvelles tentatives si la connexion coupe."""
    for essai in range(1, tentatives + 1):
        try:
            rep = requests.request(methode, url, timeout=DELAI_RESEAU, **kwargs)
        except requests.RequestException as exc:
            if essai == tentatives:
                raise SourceErreur(f"{nom} inaccessible pour le moment ({exc.__class__.__name__}). "
                                   "Réessaie dans quelques minutes.") from exc
            time.sleep(2 * essai)
            continue
        if rep.status_code >= 500 and essai < tentatives:
            time.sleep(2 * essai)
            continue
        break
    if rep.status_code != 200:
        raise SourceErreur(f"{nom} a répondu {rep.status_code} : {rep.text[:200]}")
    try:
        return rep.json()
    except ValueError as exc:
        raise SourceErreur(f"{nom} a renvoyé une réponse illisible.") from exc


def aujourdhui() -> date:
    return datetime.now().date()
