from django.conf import settings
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
    """Une personne de SOLA. Elle ne voit que les pôles cochés pour elle (un administrateur voit tout)."""

    poles = models.ManyToManyField(Pole, blank=True, related_name="membres")
    doit_changer_mdp = models.BooleanField(
        "doit changer son mot de passe", default=False,
        help_text="Mot de passe provisoire donné par un administrateur : à changer à la prochaine connexion.")

    def __str__(self):
        return self.get_full_name() or self.username

    @property
    def prenom(self):
        return self.first_name or self.username

    def codes_poles(self) -> set[str]:
        """Codes des pôles que la personne peut ouvrir (tous pour un administrateur). Gardé en mémoire le temps
        d'une page."""
        if not hasattr(self, "_codes_poles"):
            qs = Pole.objects.all() if self.is_superuser else self.poles.all()
            self._codes_poles = set(qs.values_list("code", flat=True))
        return self._codes_poles

    def a_acces(self, code: str) -> bool:
        return code in self.codes_poles()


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


class Retour(models.Model):
    """Une idée ou un souci signalé par quelqu'un de l'équipe (bouton présent sur toutes les pages)."""

    NOUVEAU, TRAITE = "Nouveau", "Traité"

    cree_le = models.DateTimeField(auto_now_add=True)
    par = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    page = models.CharField("page", max_length=300, blank=True)
    texte = TexteChiffre("idée ou souci")
    statut = models.CharField(max_length=20, default=NOUVEAU, choices=[(NOUVEAU, NOUVEAU), (TRAITE, TRAITE)])
    traite_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-cree_le"]
        verbose_name = "idée ou souci"
        verbose_name_plural = "idées et soucis"
