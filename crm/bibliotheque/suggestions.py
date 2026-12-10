"""Le bloc « Suggestions de la Bibliothèque » affiché sur un avis ou un dossier :
les réponses types les plus proches, la fiche de l'acheteur, et les retours d'expérience de marchés proches."""

from noyau import ia

from . import sens
from .models import ReponseType, RetourExperience


def texte_avis(avis) -> str:
    return "\n".join(x for x in (avis.titre, f"Acheteur : {avis.acheteur}" if avis.acheteur else "", avis.texte) if x)


def texte_dossier(dossier) -> str:
    parties = [dossier.nom, f"Acheteur : {dossier.acheteur}" if dossier.acheteur else ""]
    if dossier.avis_id:
        parties += [dossier.avis.titre, dossier.avis.texte]
    return "\n".join(x for x in parties if x)


def calculer(texte: str, *, fiche_acheteur=None, nom_acheteur: str = "", dossier=None) -> dict:
    """Tout ce qu'il faut pour le bloc. Si Mistral ne répond pas, `erreur` le dit et les listes sont vides."""
    res = {"reponses": [], "retours": [], "acheteur": fiche_acheteur, "nom_acheteur": nom_acheteur,
           "dossier": dossier, "erreur": "", "vide": False}
    reponses = list(ReponseType.objects.all())
    retours = list(RetourExperience.objects.select_related("dossier__client", "dossier__fiche_acheteur")
                   .exclude(dossier=dossier) if dossier else RetourExperience.objects.select_related("dossier__client"))
    if reponses or retours:
        try:
            res["reponses"] = sens.proches(texte, reponses, n=5) if reponses else []
            res["retours"] = sens.proches(texte, retours, n=3) if retours else []
        except ia.IAErreur as exc:
            res["erreur"] = str(exc)
    else:
        res["vide"] = True
    # Les leçons apprises chez le même acheteur comptent même si le sujet diffère.
    if fiche_acheteur:
        deja = {r.pk for r, _ in res["retours"]}
        res["retours"] += [(r, None) for r in fiche_acheteur.retours() if r.pk not in deja and r.dossier_id != getattr(dossier, "pk", None)][:3]
    return res
