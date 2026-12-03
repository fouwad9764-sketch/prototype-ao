"""Mails relevés dans la boîte du pôle (lecture seule), rattachés aux dossiers et clients."""

from django.conf import settings
from django.db import models

from noyau.chiffrement import TexteChiffre


class Mail(models.Model):
    A_TRAITER, TRAITE, IGNORE = "À traiter", "Traité", "Ignoré"
    STATUTS = [(s, s) for s in (A_TRAITER, TRAITE, IGNORE)]

    message_id = models.CharField(max_length=300, unique=True)
    boite = models.CharField(max_length=200, blank=True)
    expediteur_nom = models.CharField(max_length=200, blank=True)
    expediteur = models.CharField("adresse de l'expéditeur", max_length=200, blank=True, db_index=True)
    objet = TexteChiffre(blank=True)
    corps = TexteChiffre(blank=True)
    recu_le = models.DateTimeField(db_index=True)
    dossier = models.ForeignKey("marches.Dossier", on_delete=models.SET_NULL, null=True, blank=True, related_name="mails")
    client = models.ForeignKey("clients.Client", on_delete=models.SET_NULL, null=True, blank=True, related_name="mails")
    categorie = models.CharField("catégorie", max_length=60, blank=True)
    action_proposee = models.CharField("action proposée", max_length=300, blank=True)
    echeance_proposee = models.DateField("échéance proposée", null=True, blank=True)
    echeance_a_verifier = models.BooleanField(default=False, help_text="Aucun délai écrit dans le mail.")
    raison = models.CharField("pourquoi ce mail est gardé", max_length=300, blank=True)
    statut = models.CharField(max_length=20, choices=STATUTS, default=A_TRAITER, db_index=True)
    traite_le = models.DateTimeField(null=True, blank=True)
    traite_par = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        ordering = ["-recu_le"]

    def __str__(self):
        return f"{self.expediteur} – {self.objet[:60]}"

    @property
    def extrait(self) -> str:
        return " ".join(self.corps.split())[:280]


def chemin_pj(instance, nom):
    return f"courrier/{instance.mail_id}/{nom}"


class PieceJointe(models.Model):
    mail = models.ForeignKey(Mail, on_delete=models.CASCADE, related_name="pieces_jointes")
    nom = models.CharField(max_length=255)
    fichier = models.FileField(upload_to=chemin_pj)
    taille = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["nom"]


class EtatBoite(models.Model):
    """Où en est la lecture de la boîte : dernier message lu, dernière erreur."""

    boite = models.CharField(max_length=200, unique=True)
    uidvalidity = models.CharField(max_length=40, blank=True)
    dernier_uid = models.PositiveBigIntegerField(default=0)
    derniere_lecture = models.DateTimeField(null=True, blank=True)
    derniere_erreur = models.TextField(blank=True)
    nb_gardes = models.PositiveIntegerField(default=0, help_text="Mails gardés lors de la dernière lecture.")
