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
            p = regles.priorite(avis.date_limite, avis.montant, client.statut_coffre(aujourd_hui),
                                client.ca_reference(), delai_min=settings.DELAI_MIN_JOURS,
                                ratio=settings.RATIO_MONTANT_ABSORBABLE, aujourd_hui=aujourd_hui)
            lignes.append((client, p))
        lignes.sort(key=lambda l: not l[1].prioritaire)
        sortie.append(AvisAnnote(avis, lignes))
    return sortie
