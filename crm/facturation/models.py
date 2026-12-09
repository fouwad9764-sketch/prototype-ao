"""Pôle Facturation : les factures de SOLA CONSEILS à ses clients, leurs paiements et leurs relances."""
from datetime import date, timedelta
from decimal import Decimal

from django.conf import settings
from django.db import models

from noyau.chiffrement import TexteChiffre


class ReglagesFacturation(models.Model):
    """Les informations de SOLA CONSEILS imprimées sur les factures (une seule ligne, réglable par l'équipe)."""

    APRES_DSN, DEBUT_MOIS = "apres_dsn", "debut_mois"

    raison_sociale = models.CharField(max_length=120, default="SOLA CONSEILS")
    forme = models.CharField("forme juridique", max_length=60, blank=True)
    capital = models.CharField("capital social (€)", max_length=40, blank=True)
    adresse = models.TextField(blank=True)
    siren = models.CharField("SIREN", max_length=20, blank=True)
    rcs = models.CharField("RCS (ville)", max_length=80, blank=True)
    telephone = models.CharField("téléphone", max_length=40, blank=True)
    email = models.EmailField("e-mail de facturation", blank=True)
    iban = TexteChiffre("IBAN", blank=True)
    bic = models.CharField("BIC", max_length=20, blank=True)
    mention_tva = models.CharField(
        "mention TVA", max_length=200, default="TVA non applicable, article 294 du CGI",
        help_text="[À VALIDER] par Ambdil-Bari : Mayotte est hors du champ de la TVA.")
    delai_paiement = models.PositiveSmallIntegerField("délai de paiement (jours)", default=30)
    penalites = models.CharField(
        "pénalités de retard", max_length=200, blank=True,
        help_text="Ex. « trois fois le taux d'intérêt légal ». [À VALIDER] par Ambdil-Bari.")
    annee_compteur = models.PositiveSmallIntegerField("année du compteur", default=2026)
    prochain_numero = models.PositiveIntegerField(
        "prochain numéro de facture", default=1,
        help_text="Mets le numéro qui suit ta dernière facture de l'année, pour que la suite n'ait pas de trou.")
    moment_paie = models.CharField(
        "quand facturer la paie", max_length=20, default=APRES_DSN,
        choices=[(APRES_DSN, "Quand la DSN du mois est envoyée"), (DEBUT_MOIS, "Dès le début du mois")])
    relance1_jours = models.PositiveSmallIntegerField("1re relance après (jours de retard)", default=7)
    relance2_jours = models.PositiveSmallIntegerField("2e relance après (jours de retard)", default=30)

    class Meta:
        verbose_name = "réglages de facturation"
        verbose_name_plural = "réglages de facturation"

    @classmethod
    def actuels(cls) -> "ReglagesFacturation":
        obj = cls.objects.order_by("pk").first()
        return obj or cls.objects.create()

    def manquants(self) -> list[str]:
        """Ce qui doit être rempli avant de valider une facture."""
        champs = [("forme", "forme juridique"), ("adresse", "adresse"), ("siren", "SIREN"),
                  ("rcs", "RCS"), ("iban", "IBAN"), ("penalites", "pénalités de retard")]
        return [libelle for champ, libelle in champs if not str(getattr(self, champ) or "").strip()]


class Facture(models.Model):
    FACTURE, AVOIR = "Facture", "Avoir"
    BROUILLON, VALIDEE, ENVOYEE, PAYEE = "Brouillon", "Validée", "Envoyée", "Payée"
    STATUTS = [(s, s) for s in (BROUILLON, VALIDEE, ENVOYEE, PAYEE)]

    type = models.CharField(max_length=10, default=FACTURE, choices=[(FACTURE, FACTURE), (AVOIR, AVOIR)])
    client = models.ForeignKey("clients.Client", on_delete=models.PROTECT, related_name="factures")
    numero = models.CharField("numéro", max_length=30, blank=True, db_index=True)
    statut = models.CharField(max_length=20, default=BROUILLON, choices=STATUTS)
    mois = models.DateField("mois facturé", null=True, blank=True)
    date_facture = models.DateField("date de la facture", null=True, blank=True)
    date_echeance = models.DateField("échéance", null=True, blank=True)
    avoir_de = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="avoirs")
    note = models.CharField("note imprimée", max_length=300, blank=True)
    cree_le = models.DateTimeField(auto_now_add=True)
    cree_par = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name="+")
    valide_par = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")
    envoyee_le = models.DateField("envoyée le", null=True, blank=True)
    payee_le = models.DateField("payée le", null=True, blank=True)
    derniere_relance = models.DateField(null=True, blank=True)
    nb_relances = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["-date_facture", "-pk"]
        constraints = [models.UniqueConstraint(fields=["numero"], condition=~models.Q(numero=""),
                                               name="numero_facture_unique")]

    def __str__(self):
        return f"{self.type} {self.numero or '(brouillon)'} – {self.client}"

    @property
    def total(self) -> Decimal:
        return sum((l.montant for l in self.lignes.all()), Decimal("0.00"))

    @property
    def modifiable(self) -> bool:
        return self.statut == self.BROUILLON

    @property
    def a_encaisser(self) -> bool:
        return self.type == self.FACTURE and self.statut in (self.VALIDEE, self.ENVOYEE)

    def jours_de_retard(self, aujourd_hui: date | None = None) -> int:
        if not self.a_encaisser or not self.date_echeance:
            return 0
        return max(0, ((aujourd_hui or date.today()) - self.date_echeance).days)


class LigneFacture(models.Model):
    facture = models.ForeignKey(Facture, on_delete=models.CASCADE, related_name="lignes")
    ordre = models.PositiveSmallIntegerField(default=0)
    designation = models.CharField("désignation", max_length=300)
    periode = models.CharField("période", max_length=60, blank=True)
    quantite = models.DecimalField("quantité", max_digits=8, decimal_places=2, default=Decimal("1"))
    prix_unitaire = models.DecimalField("prix unitaire (€)", max_digits=12, decimal_places=2, default=Decimal("0"))
    # D'où vient la ligne (pour ne pas facturer deux fois la même chose)
    prestation = models.ForeignKey("clients.Prestation", on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="lignes_facture")
    mois_paie = models.ForeignKey("rh.MoisPaie", on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name="lignes_facture")
    dossier = models.ForeignKey("marches.Dossier", on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="lignes_facture")
    mois = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["ordre", "pk"]

    @property
    def montant(self) -> Decimal:
        return (self.quantite * self.prix_unitaire).quantize(Decimal("0.01"))


class Paiement(models.Model):
    """Un virement reçu, saisi à la main ou proposé par Mistral à partir d'un relevé bancaire."""

    facture = models.ForeignKey(Facture, on_delete=models.CASCADE, related_name="paiements")
    date = models.DateField()
    montant = models.DecimalField(max_digits=12, decimal_places=2)
    libelle = models.CharField("libellé du relevé", max_length=300, blank=True)
    confirme = models.BooleanField(default=True)
    saisi_par = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    saisi_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date"]


def echeance(date_facture: date, delai: int) -> date:
    return date_facture + timedelta(days=delai)
