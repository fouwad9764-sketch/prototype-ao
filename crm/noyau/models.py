from django.contrib.auth.models import AbstractUser
from django.db import models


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
