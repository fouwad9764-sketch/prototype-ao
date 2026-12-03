"""Enregistrement des avis venus des sources (BOAMP, TED, journal FMM)."""

import threading
from dataclasses import dataclass

from django.conf import settings
from django.db import close_old_connections, transaction

from . import regles
from .models import Avis, LectureJournal
from .sources import boamp, fmm, ted
from .sources.commun import AvisSource, SourceErreur


@dataclass
class Bilan:
    nouveaux: int = 0
    deja_connus: int = 0
    doublons: int = 0

    def __str__(self):
        texte = f"{self.nouveaux} nouvel avis" if self.nouveaux == 1 else f"{self.nouveaux} nouveaux avis"
        return f"{texte} ({self.deja_connus} déjà connus, {self.doublons} en double entre sources)"


@transaction.atomic
def definir_type(avis, donne: str = "", *, certain: bool = True) -> None:
    """Type donné par la source (BOAMP, TED) = sûr ; sinon deviné et marqué « à vérifier »."""
    t = regles.type_marche(donne)
    if t:
        avis.type_marche, avis.type_a_verifier = t, not certain
    else:
        avis.type_marche = regles.deviner_type(f"{avis.titre} {avis.texte}")
        avis.type_a_verifier = bool(avis.type_marche)


def enregistrer(liste: list[AvisSource]) -> Bilan:
    """Ajoute les avis inconnus et les rapproche des clients. Ne modifie jamais un avis déjà traité."""
    bilan = Bilan()
    for a in liste:
        if Avis.objects.filter(source=a.source, reference=a.reference).exists():
            bilan.deja_connus += 1
            continue
        avis = Avis(source=a.source, reference=a.reference[:200], titre=a.titre[:500], acheteur=a.acheteur[:300],
                    date_limite=a.date_limite, montant=a.montant, lien=a.lien[:500], texte=a.texte,
                    publie_le=a.publie_le)
        definir_type(avis, a.type_marche, certain=a.source in ("BOAMP", "TED"))
        avis.cle_doublon = regles.cle_doublon(avis.titre, avis.date_limite)[:80]
        if Avis.objects.filter(cle_doublon=avis.cle_doublon).exclude(source=a.source).exists():
            bilan.doublons += 1
            continue
        avis.save()
        avis.rapprocher()
        bilan.nouveaux += 1
    return bilan


def actualiser_en_ligne() -> tuple[Bilan, list[str]]:
    """Interroge BOAMP puis TED. Une source en panne n'empêche pas l'autre."""
    bilan, erreurs = Bilan(), []
    for nom, module in (("BOAMP", boamp), ("TED", ted)):
        try:
            b = enregistrer(module.recuperer())
        except SourceErreur as exc:
            erreurs.append(str(exc))
            continue
        bilan.nouveaux += b.nouveaux
        bilan.deja_connus += b.deja_connus
        bilan.doublons += b.doublons
    return bilan, erreurs


def lire_journal(lecture_id: int) -> None:
    """Lit un journal FMM (appelé en arrière-plan). L'état est enregistré au fur et à mesure."""
    close_old_connections()
    lecture = LectureJournal.objects.get(pk=lecture_id)
    try:
        lecture.statut = LectureJournal.EN_COURS
        lecture.avancement = "Recherche des pages d'annonces…"
        lecture.save(update_fields=["statut", "avancement"])

        def avancement(fait, total):
            LectureJournal.objects.filter(pk=lecture_id).update(avancement=f"Lecture par l'IA : {fait} / {total}")

        with lecture.fichier.open("rb") as f:
            avis = fmm.extraire(f, numero_journal=lecture.nom.rsplit(".", 1)[0][:80], avancement=avancement)
        bilan = enregistrer(avis)
        lecture.statut, lecture.nb_nouveaux = LectureJournal.TERMINEE, bilan.nouveaux
        lecture.message = f"{len(avis)} avis trouvés dans le journal : {bilan}."
        lecture.avancement = ""
    except Exception as exc:  # noqa: BLE001 — on garde la trace lisible de toute erreur pour l'afficher
        lecture.statut = LectureJournal.ERREUR
        lecture.message = f"La lecture a échoué : {exc}"
    lecture.save()
    close_old_connections()


def lancer_lecture(lecture: LectureJournal) -> None:
    """Lance la lecture sans faire attendre la page (en arrière-plan), sauf pendant les tests."""
    if getattr(settings, "VEILLE_SYNCHRONE", False):
        lire_journal(lecture.pk)
        return
    transaction.on_commit(lambda: threading.Thread(target=lire_journal, args=(lecture.pk,), daemon=True).start())
