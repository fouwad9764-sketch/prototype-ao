from datetime import date

from django.conf import settings
from django.db import models

from noyau.chiffrement import TexteChiffre

# Étapes du mois de paie d'un client, dans l'ordre.
ETAPES = [
    ("elements", "Éléments de paie reçus"),
    ("bulletins", "Bulletins faits dans Cegid"),
    ("envoi", "Bulletins envoyés au client"),
    ("dsn", "DSN envoyée"),
    ("urssaf", "Compte URSSAF relevé"),
    ("facture", "Facturé"),
]
LIBELLES = dict(ETAPES)
COURTS = {"elements": "Éléments reçus", "bulletins": "Bulletins Cegid", "envoi": "Bulletins envoyés",
          "dsn": "DSN", "urssaf": "URSSAF", "facture": "Facturé"}


class CalendrierRH(models.Model):
    """Les dates limites du pôle RH (une seule ligne, réglable dans Réglages)."""

    jour_elements = models.PositiveSmallIntegerField(
        "jour limite des éléments de paie (dans le mois)", default=25,
        help_text="Les clients envoient leurs éléments avant ce jour du mois. [À VALIDER]")
    jour_dsn = models.PositiveSmallIntegerField(
        "jour limite de la DSN (mois suivant)", default=15,
        help_text="15 pour les entreprises de moins de 50 salariés, 5 au-delà. [À VALIDER]")
    relance_jours = models.PositiveSmallIntegerField(
        "relancer après (jours de retard)", default=3,
        help_text="Nombre de jours de retard avant de proposer une relance.")

    class Meta:
        verbose_name = "calendrier RH"

    @classmethod
    def actuel(cls) -> "CalendrierRH":
        return cls.objects.first() or cls.objects.create()


class MoisPaie(models.Model):
    """Le mois de paie d'un client : les étapes cochées, par qui et quand."""

    prestation = models.ForeignKey("clients.Prestation", on_delete=models.CASCADE, related_name="mois_paie")
    mois = models.DateField(help_text="Le 1er du mois.")
    faits = models.JSONField(default=dict, blank=True,
                             help_text="Étape -> {« le » : date ISO, « par » : prénom}.")
    elements_resume = TexteChiffre("éléments de paie du mois", blank=True)
    cree_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-mois", "prestation__client__nom"]
        constraints = [models.UniqueConstraint(fields=["prestation", "mois"], name="un_mois_par_prestation")]
        verbose_name = "mois de paie"
        verbose_name_plural = "mois de paie"

    def __str__(self):
        return f"{self.prestation} · {self.mois:%m/%Y}"

    def fait(self, etape: str) -> bool:
        return etape in self.faits


class ReleveUrssaf(models.Model):
    """La situation du compte URSSAF d'un client à une date (saisie, ou lue dans le relevé PDF par Mistral)."""

    SITUATIONS = [(t, t) for t in ("À jour", "Débiteur", "Créditeur", "À vérifier")]

    client = models.ForeignKey("clients.Client", on_delete=models.CASCADE, related_name="releves_urssaf")
    date_releve = models.DateField("date du relevé", default=date.today)
    situation = models.CharField(max_length=20, choices=SITUATIONS, default="À vérifier")
    montant_du = models.DecimalField("montant dû (€)", max_digits=12, decimal_places=2, null=True, blank=True)
    actions = TexteChiffre("actions à faire", blank=True)
    fichier = models.FileField(upload_to="rh/urssaf/", blank=True)
    lu_par_ia = models.BooleanField(default=False)
    saisi_par = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    saisi_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date_releve", "-saisi_le"]
        verbose_name = "relevé URSSAF"

    def __str__(self):
        return f"{self.client} · URSSAF {self.date_releve:%d/%m/%Y}"

    @property
    def a_surveiller(self) -> bool:
        return self.situation in ("Débiteur", "À vérifier") or bool((self.actions or "").strip())


class Salarie(models.Model):
    """Un salarié d'un client (pour les contrats, les embauches et les départs)."""

    CONTRATS = [(t, t) for t in ("CDI", "CDD", "Apprentissage", "Autre")]

    client = models.ForeignKey("clients.Client", on_delete=models.CASCADE, related_name="salaries")
    nom = TexteChiffre("nom et prénom")
    poste = models.CharField(max_length=120, blank=True)
    contrat = models.CharField(max_length=20, choices=CONTRATS, default="CDI")
    date_entree = models.DateField("date d'entrée", null=True, blank=True)
    date_fin_prevue = models.DateField("fin prévue (CDD)", null=True, blank=True)
    date_sortie = models.DateField("date de sortie", null=True, blank=True)
    ajoute_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["date_sortie", "date_entree", "pk"]
        verbose_name = "salarié"

    def __str__(self):
        return self.nom

    @property
    def present(self) -> bool:
        return self.date_sortie is None or self.date_sortie >= date.today()

    def fin_proche(self, aujourd_hui: date | None = None, jours: int = 30) -> bool:
        aujourd_hui = aujourd_hui or date.today()
        return bool(self.present and self.date_fin_prevue
                    and 0 <= (self.date_fin_prevue - aujourd_hui).days <= jours)


class EvenementRH(models.Model):
    """Le journal RH d'un client : ce qui a été fait, par qui, quand."""

    client = models.ForeignKey("clients.Client", on_delete=models.CASCADE, related_name="journal_rh")
    quand = models.DateTimeField(auto_now_add=True)
    par = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    texte = TexteChiffre()

    class Meta:
        ordering = ["-quand", "-pk"]
        verbose_name = "événement RH"
