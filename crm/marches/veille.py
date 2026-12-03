"""Calcul de la priorité 🎯 des avis, pour l'écran Veille et le tableau de bord."""

from dataclasses import dataclass
from datetime import date

from django.conf import settings

from . import regles


@dataclass
class AvisAnnote:
    avis: object
    lignes: list  # [(client, Priorite)]

    @property
    def prioritaire(self) -> bool:
        return any(p.prioritaire for _, p in self.lignes)

    @property
    def a_verifier(self) -> bool:
        return not self.prioritaire and bool(self.lignes)


def annoter(avis_qs, aujourd_hui: date | None = None) -> list[AvisAnnote]:
    sortie = []
    for avis in avis_qs.prefetch_related("clients_rapproches__documents"):
        lignes = []
        for client in avis.clients_rapproches.all():
            p = regles.priorite(avis.date_limite, client.statut_coffre(aujourd_hui),
                                delai_min=settings.DELAI_MIN_JOURS, aujourd_hui=aujourd_hui)
            lignes.append((client, p))
        lignes.sort(key=lambda l: not l[1].prioritaire)
        sortie.append(AvisAnnote(avis, lignes))
    return sortie


# ---------- Filtres de l'écran Veille ----------
FILTRES_DEFAUT = {"delai": "10", "type": "", "client": "", "secteur": "", "source": "", "mot": "", "prio": ""}
CLE_SESSION = "filtres_veille"
DELAIS = [("0", "Toutes les dates"), ("10", "Au moins 10 jours"), ("15", "Au moins 15 jours"),
          ("20", "Au moins 20 jours"), ("30", "Au moins 30 jours")]


def lire_filtres(request) -> dict:
    """Filtres choisis dans le formulaire, sinon ceux gardés en mémoire, sinon « au moins 10 jours »."""
    if "raz" in request.GET:
        filtres = dict(FILTRES_DEFAUT, delai="0")
    elif "applique" in request.GET:
        filtres = {k: request.GET.get(k, "").strip() for k in FILTRES_DEFAUT}
    else:
        filtres = dict(FILTRES_DEFAUT, **request.session.get(CLE_SESSION, {}))
    request.session[CLE_SESSION] = filtres
    return filtres


def filtres_actifs(filtres: dict) -> bool:
    return any(v for k, v in filtres.items() if k != "delai") or filtres.get("delai") not in ("", "0")


def appliquer(avis_qs, filtres: dict, aujourd_hui: date | None = None) -> list[AvisAnnote]:
    from datetime import timedelta

    from django.db.models import Q

    aujourd_hui = aujourd_hui or date.today()
    qs = avis_qs
    delai = int(filtres.get("delai") or 0) if str(filtres.get("delai") or "0").isdigit() else 0
    if delai:  # ne masque que les avis encore « Nouveau » : un avis retenu reste visible
        qs = qs.filter(~Q(statut="Nouveau") | Q(date_limite__isnull=True) |
                       Q(date_limite__gte=aujourd_hui + timedelta(days=delai)))
    if filtres.get("type"):
        qs = qs.filter(type_marche=filtres["type"])
    if filtres.get("source"):
        qs = qs.filter(source=filtres["source"])
    client = filtres.get("client")
    if client == "avec":
        qs = qs.filter(clients_rapproches__isnull=False)
    elif client == "sans":
        qs = qs.filter(clients_rapproches__isnull=True)
    elif client and client.isdigit():
        qs = qs.filter(clients_rapproches__pk=int(client))
    if filtres.get("secteur"):
        qs = qs.filter(clients_rapproches__secteur=filtres["secteur"])
    annotes = annoter(qs.distinct(), aujourd_hui)
    if filtres.get("mot"):  # recherche sans tenir compte des accents ni des majuscules
        mot = regles.normaliser(filtres["mot"]).strip()
        annotes = [a for a in annotes if mot in regles.normaliser(f"{a.avis.titre} {a.avis.acheteur} {a.avis.texte}")]
    if filtres.get("prio"):
        annotes = [a for a in annotes if a.prioritaire]
    return sorted(annotes, key=lambda a: (not a.prioritaire, a.avis.date_limite or date.max))
