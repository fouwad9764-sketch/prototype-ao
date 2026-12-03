"""Actions sur un mail : toujours déclenchées par une personne (validation humaine)."""

from datetime import date

from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from marches.models import Evenement, Piece

from .models import Mail

TYPE_EVENEMENT = {"Offre non retenue": "Résultat", "Attribution": "Résultat",
                  "Demande de complément": "Demande de complément", "Attestations demandées": "Demande de complément"}


def _journal(mail: Mail, dossier, user) -> None:
    type_ev = TYPE_EVENEMENT.get(mail.categorie) or (
        "Échange avec le client" if mail.client and dossier.client_id == mail.client_id and not mail.categorie
        else "Échange avec l'acheteur")
    texte = (f"Mail de {mail.expediteur_nom or mail.expediteur} <{mail.expediteur}> "
             f"reçu le {timezone.localtime(mail.recu_le):%d/%m/%Y à %H:%M}\nObjet : {mail.objet}\n\n{mail.corps[:4000]}")
    Evenement.objects.create(dossier=dossier, date=timezone.localtime(mail.recu_le).date(), type=type_ev, texte=texte,
                             par=user)
    for pj in mail.pieces_jointes.all():
        pj.fichier.open("rb")
        piece = Piece(dossier=dossier, categorie="Courriers et échanges", nom=pj.nom, ajoute_par=user)
        piece.fichier.save(pj.nom[:120], ContentFile(pj.fichier.read()), save=False)
        pj.fichier.close()
        piece.save()


@transaction.atomic
def traiter(mail: Mail, user, *, dossier=None, action: str = "", echeance: date | None = None) -> None:
    """Range le mail dans le journal du dossier (pièces jointes comprises) et, si demandé, fixe la prochaine action."""
    if dossier is not None:
        _journal(mail, dossier, user)
        if action:
            dossier.prochaine_action = action[:300]
            dossier.echeance_action = echeance
            dossier.save(update_fields=["prochaine_action", "echeance_action", "maj_le"])
        mail.dossier = dossier
        mail.client = mail.client or dossier.client
    mail.statut, mail.traite_le, mail.traite_par = Mail.TRAITE, timezone.now(), user
    mail.save()


def ignorer(mail: Mail, user) -> None:
    mail.statut, mail.traite_le, mail.traite_par = Mail.IGNORE, timezone.now(), user
    mail.save(update_fields=["statut", "traite_le", "traite_par"])


def remettre(mail: Mail) -> None:
    mail.statut, mail.traite_le, mail.traite_par = Mail.A_TRAITER, None, None
    mail.save(update_fields=["statut", "traite_le", "traite_par"])
