from django.contrib.auth.models import AbstractUser
from django.db import models

from .chiffrement import TexteChiffre


class Pole(models.Model):
    """Un pôle de SOLA CONSEILS (Marchés publics, RH, Juridique, Compta).

    Un pôle « inactif » apparaît dans le menu avec la mention « bientôt ».
    """

    code = models.SlugField(unique=True)
    nom = models.CharField(max_length=60)
    actif = models.BooleanField(default=False)
    ordre = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["ordre", "nom"]
        verbose_name = "pôle"

    def __str__(self):
        return self.nom


class Utilisateur(AbstractUser):
    """Une personne de SOLA. Les pôles servent plus tard aux droits par pôle."""

    poles = models.ManyToManyField(Pole, blank=True, related_name="membres")

    def __str__(self):
        return self.get_full_name() or self.username

    @property
    def prenom(self):
        return self.first_name or self.username


class ParametreRepris(models.Model):
    """Réglages de l'ancienne appli (catalogue de prestations, infos du devis…), gardés tels quels (chiffrés)
    pour être réutilisés au lot 3."""

    cle = models.CharField(max_length=120, unique=True)
    contenu = TexteChiffre()
    repris_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "paramètre repris"
        verbose_name_plural = "paramètres repris"

    def __str__(self):
        return self.cle


class FichierStocke(models.Model):
    """Un fichier (document du coffre, pièce de dossier, journal FMM…) rangé dans la base, chiffré.

    Voir noyau/stockage.py : c'est le stockage par défaut, gratuit et hébergé en France avec la base.
    """

    nom = models.CharField(max_length=500, unique=True)
    contenu = models.BinaryField()
    taille = models.PositiveBigIntegerField(default=0, help_text="Taille d'origine, en octets.")
    cree_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "fichier stocké"
        verbose_name_plural = "fichiers stockés"

    def __str__(self):
        return self.nom
