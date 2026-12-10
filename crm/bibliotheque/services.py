"""Actions sur les fiches de la Bibliothèque. Chacune laisse une trace dans le journal (Modification)."""

from django.db import transaction

from .models import Modification


def _noter(fiche, action, par, detail=""):
    Modification.objects.create(fiche=fiche, libelle=str(fiche)[:300], action=action, detail=detail[:500],
                                par=par if getattr(par, "is_authenticated", False) else None)


@transaction.atomic
def enregistrer(fiche, par=None, champs: list[str] | None = None, detail: str = ""):
    """Crée ou met à jour une fiche, et le note au journal (avec les champs changés, si on les connaît)."""
    nouvelle = fiche.pk is None
    if nouvelle and hasattr(fiche, "cree_par_id") and not fiche.cree_par_id and getattr(par, "is_authenticated", False):
        fiche.cree_par = par
    fiche.save()
    if nouvelle:
        _noter(fiche, Modification.CREATION, par, detail)
    else:
        _noter(fiche, Modification.MODIFICATION, par, ("Modifié : " + ", ".join(champs)) if champs else "")
    return fiche


@transaction.atomic
def supprimer(fiche, par=None):
    """Supprime une fiche. Le journal la garde (titre, date, auteur)."""
    _noter(fiche, Modification.SUPPRESSION, par)
    fiche.delete()
