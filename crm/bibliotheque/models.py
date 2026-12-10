"""La Bibliothèque du pôle Marchés publics : ce que le pôle a déjà produit et appris.

Trois sortes de fiches, reliées au reste du CRM :
- Réponse type : un morceau de mémoire technique réutilisable (↔ clients, dossiers) ;
- Fiche acheteur : ce qu'on sait d'un acheteur public (↔ avis, dossiers, retours) ;
- Retour d'expérience : la leçon d'un dossier terminé (↔ dossier, et par lui client et acheteur).

Les textes qui peuvent contenir des informations de clients sont chiffrés (TexteChiffre).
Le journal (Modification) garde qui a créé, modifié ou supprimé chaque fiche.
"""

import re
import unicodedata

from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.core.validators import MaxValueValidator
from django.db import models

from noyau.chiffrement import TexteChiffre


def normaliser(nom) -> str:
    """« Commune de DZAOUDZI-Labattoir » et « commune de dzaoudzi labattoir » donnent la même clé."""
    t = unicodedata.normalize("NFKD", str(nom or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


SECTEURS = ["BTP", "Électricité", "Restauration", "Commerce", "Services", "Autre"]


class AvecEmpreinte(models.Model):
    """Fiche dont le texte a une « empreinte de sens » Mistral (embedding), pour la recherche par le sens.

    L'empreinte est chiffrée comme le texte ; `empreinte_cle` dit de quel texte elle vient, pour savoir
    quand la recalculer (voir sens.py)."""

    empreinte = TexteChiffre(blank=True, editable=False)
    empreinte_cle = models.CharField(max_length=64, blank=True, editable=False)

    class Meta:
        abstract = True

    def texte_sens(self) -> str:
        raise NotImplementedError


class Acheteur(AvecEmpreinte):
    """Fiche acheteur : un acheteur public et ce qu'on a appris de lui."""

    TYPES = ["Commune", "Intercommunalité", "Département", "État", "Établissement public", "Entreprise publique"]

    nom = models.CharField(max_length=300)
    nom_normalise = models.CharField(max_length=300, unique=True, editable=False)
    type = models.CharField(max_length=30, blank=True, choices=[(t, t) for t in TYPES])
    ponderation_prix = models.PositiveSmallIntegerField("pondération prix (%)", null=True, blank=True,
                                                        validators=[MaxValueValidator(100)])
    ponderation_technique = models.PositiveSmallIntegerField("pondération technique (%)", null=True, blank=True,
                                                             validators=[MaxValueValidator(100)])
    pieces_exigees = TexteChiffre("pièces souvent exigées", blank=True)
    plateforme = models.CharField("plateforme de dépôt", max_length=200, blank=True)
    notes = TexteChiffre("notes (exigences, pièges habituels)", blank=True)
    cree_le = models.DateTimeField(auto_now_add=True)
    maj_le = models.DateTimeField(auto_now=True)
    cree_par = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name="+")

    class Meta:
        ordering = ["nom"]
        verbose_name = "fiche acheteur"
        verbose_name_plural = "fiches acheteur"

    def __str__(self):
        return self.nom

    def save(self, *args, **kwargs):
        self.nom = self.nom.strip()
        self.nom_normalise = normaliser(self.nom)
        super().save(*args, **kwargs)
        self.rattacher_orphelins()

    def texte_sens(self):
        return "\n".join(x for x in (self.nom, self.type, self.plateforme, self.pieces_exigees, self.notes) if x)

    @classmethod
    def trouver(cls, nom):
        cle = normaliser(nom)
        return cls.objects.filter(nom_normalise=cle).first() if cle else None

    def rattacher_orphelins(self) -> int:
        """Relie à cette fiche les avis et dossiers sans fiche dont l'acheteur porte le même nom."""
        from marches.models import Avis, Dossier

        n = 0
        for modele in (Avis, Dossier):
            ids = [pk for pk, nom in modele.objects.filter(fiche_acheteur__isnull=True).exclude(acheteur="")
                   .values_list("pk", "acheteur") if normaliser(nom) == self.nom_normalise]
            if ids:
                n += modele.objects.filter(pk__in=ids).update(fiche_acheteur=self)
        return n

    def historique(self):
        """Les dossiers du pôle chez cet acheteur, du plus récent au plus ancien, avec leur statut."""
        return self.dossiers.select_related("client").order_by("-cree_le")

    def retours(self):
        return RetourExperience.objects.filter(dossier__fiche_acheteur=self).select_related("dossier")


class ReponseType(AvecEmpreinte):
    """Un morceau de mémoire technique réutilisable."""

    RUBRIQUES = ["Moyens humains", "Moyens matériels", "Méthodologie", "Planning", "Sécurité", "Environnement",
                 "Références", "Autre"]

    titre = models.CharField(max_length=300)
    texte = TexteChiffre()
    rubrique = models.CharField("rubrique du mémoire", max_length=30, choices=[(r, r) for r in RUBRIQUES])
    secteur = models.CharField(max_length=30, choices=[(s, s) for s in SECTEURS])
    clients = models.ManyToManyField("clients.Client", blank=True, related_name="reponses_types",
                                     verbose_name="client(s) d'origine")
    dossiers = models.ManyToManyField("marches.Dossier", blank=True, related_name="reponses_types",
                                      verbose_name="dossier(s) où elle a servi")
    nb_utilisations = models.PositiveIntegerField("utilisations", default=0, editable=False)
    cree_le = models.DateTimeField(auto_now_add=True)
    maj_le = models.DateTimeField("dernière mise à jour", auto_now=True)
    cree_par = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name="+")

    class Meta:
        ordering = ["-maj_le"]
        verbose_name = "réponse type"
        verbose_name_plural = "réponses types"

    def __str__(self):
        return self.titre

    def texte_sens(self):
        return f"{self.titre}\nRubrique : {self.rubrique}. Secteur : {self.secteur}.\n{self.texte}"


class RetourExperience(AvecEmpreinte):
    """La leçon d'un dossier terminé. Une seule par dossier ; elle reste si le dossier est supprimé."""

    GAGNE, PERDU, SANS_SUITE, NO_GO = "Gagné", "Perdu", "Sans suite", "No-go"
    RESULTATS = [GAGNE, PERDU, SANS_SUITE, NO_GO]
    RAISONS = ["Prix", "Note technique", "Pièce manquante", "Délai", "Autre"]

    dossier = models.OneToOneField("marches.Dossier", on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="retour_experience")
    dossier_nom = models.CharField("dossier", max_length=300, editable=False,
                                   help_text="Copie du nom, gardée si le dossier est supprimé.")
    resultat = models.CharField("résultat", max_length=20, choices=[(r, r) for r in RESULTATS])
    raison = models.CharField("raison principale", max_length=30, blank=True, choices=[(r, r) for r in RAISONS])
    raison_precision = models.CharField("précision", max_length=300, blank=True)
    note = models.CharField("note obtenue", max_length=40, blank=True, help_text="Par exemple 14/20.")
    rang = models.PositiveSmallIntegerField(null=True, blank=True)
    lecon = TexteChiffre("leçon à retenir", blank=True)
    cree_le = models.DateTimeField(auto_now_add=True)
    maj_le = models.DateTimeField(auto_now=True)
    cree_par = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name="+")

    class Meta:
        ordering = ["-cree_le"]
        verbose_name = "retour d'expérience"
        verbose_name_plural = "retours d'expérience"

    def __str__(self):
        return f"{self.dossier_nom} · {self.resultat}"

    def save(self, *args, **kwargs):
        if self.dossier_id:
            self.dossier_nom = self.dossier.nom[:300]
        super().save(*args, **kwargs)

    def texte_sens(self):
        parties = [self.dossier_nom, f"Résultat : {self.resultat}", self.raison, self.raison_precision, self.lecon]
        return "\n".join(x for x in parties if x)

    @property
    def client(self):
        return self.dossier.client if self.dossier_id else None

    @property
    def acheteur(self):
        return self.dossier.fiche_acheteur if self.dossier_id else None

    @classmethod
    def resultat_depuis_statut(cls, statut: str) -> str:
        """Le résultat proposé d'après le statut du dossier (« Abandonné » devient « Sans suite »)."""
        return {"Gagné": cls.GAGNE, "Perdu": cls.PERDU, "No-go": cls.NO_GO}.get(statut, cls.SANS_SUITE)


class Modification(models.Model):
    """Journal commun aux fiches de la Bibliothèque : qui a fait quoi, et quand."""

    CREATION, MODIFICATION, SUPPRESSION = "Création", "Modification", "Suppression"

    type_fiche = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    fiche_id = models.PositiveBigIntegerField()
    fiche = GenericForeignKey("type_fiche", "fiche_id")
    libelle = models.CharField("fiche", max_length=300, help_text="Copie du titre, gardée après suppression.")
    action = models.CharField(max_length=20)
    detail = models.CharField(max_length=500, blank=True)
    quand = models.DateTimeField(auto_now_add=True)
    par = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                            related_name="+")

    class Meta:
        ordering = ["-quand", "-pk"]
        indexes = [models.Index(fields=["type_fiche", "fiche_id"])]

    def __str__(self):
        return f"{self.action} · {self.libelle}"

    @classmethod
    def de(cls, fiche):
        return cls.objects.filter(type_fiche=ContentType.objects.get_for_model(fiche), fiche_id=fiche.pk)
